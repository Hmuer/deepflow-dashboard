"""Unit tests for the standalone DeepFlow component monitor."""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-component-monitor-test-")
os.environ["DF_DATA_DIR"] = _TMP

import server  # noqa: E402

server._CM_FILE = os.path.join(_TMP, "component_monitor.json")


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


ENV = {
    "id": "demo", "name": "Demo",
    "sshEnabled": True, "sshUser": "root", "sshPort": 22,
    "kubeEnabled": True, "kubeHost": "10.0.0.10",
    "kubectlPath": "kubectl", "kubeconfigPath": "/root/.kube/config",
    "kubeContext": "",
}
SNAP = {
    "management": {"clusters": ["DF-DEMO"], "namespaces": ["deepflow"]},
    "kubernetes": {
        "state": "ok", "detail": "节点 2/2 Ready，Pod 2 个运行中",
        "clusters": ["DF-DEMO"], "versions": ["Kubernetes v1.30.0"],
        "nodes": {"total": 2, "ready": 2, "not_ready": []},
        "pods": {"total": 2, "running": 2, "abnormal": 0},
    },
    "components": [
        {
            "key": "mysql", "label": "MySQL", "state": "ok",
            "pod_total": 1, "pod_ok": 1, "pod_bad": 0, "detail": "1 个 Pod 运行中",
            "pods": [{
                "name": "mysql-0", "namespace": "deepflow", "cluster": "DF-DEMO",
                "node": "node-1", "state": 1, "state_label": "运行",
            }],
        },
        {
            "key": "redis", "label": "Redis", "state": "ok",
            "pod_total": 1, "pod_ok": 1, "pod_bad": 0, "detail": "1 个 Pod 运行中",
            "pods": [{
                "name": "redis-0", "namespace": "deepflow", "cluster": "DF-DEMO",
                "node": "node-1", "state": 1, "state_label": "运行",
            }],
        },
    ],
    "errors": [],
}


class ComponentMonitorTests(unittest.TestCase):
    def setUp(self):
        with server._CM_LOCK:
            server._CM_STORE["envs"] = {}
            server._CM_STORE["results"] = {}
        with server._CM_METRICS_LOCK:
            server._CM_METRICS["envs"] = {}
        server._cm_prom_cache_clear()
        self.view_patch = mock.patch.object(
            server, "build_env_dependencies", return_value=(SNAP, False))
        self.view_patch.start()

    def tearDown(self):
        self.view_patch.stop()
        try:
            os.remove(os.path.join(_TMP, "component_monitor.json"))
        except OSError:
            pass
        try:
            os.remove(os.path.join(_TMP, "component_metrics.json"))
        except OSError:
            pass

    def test_view_has_auto_discovered_pods_and_editable_defaults(self):
        view = server._cm_view(ENV)
        by_key = {c["key"]: c for c in view["components"]}
        self.assertEqual(by_key["mysql"]["pod_state"], "ok")
        self.assertEqual(by_key["mysql"]["config"]["mode"], "kubectl_exec")
        self.assertEqual(by_key["mysql"]["config"]["pod_auto"], "mysql-0")
        self.assertEqual(by_key["kubernetes"]["config"]["mode"], "kubectl")
        self.assertIn("get nodes -o", by_key["kubernetes"]["config"]["command"])
        self.assertIn("jsonpath=", by_key["kubernetes"]["config"]["command"])
        # 0.381 起默认本机执行，不再隐式回退到 kubeHost
        self.assertEqual(view["access"]["ssh_host"], "")

    def test_access_save_and_component_save_merge_overrides(self):
        server._cm_save_access(ENV, {
            "ssh_host": "10.0.0.11", "ssh_user": "ops", "ssh_port": 2222,
            "auto_enabled": True, "interval_seconds": 120,
        })
        server._cm_save_component(ENV, "mysql", {
            "mode": "kubectl_exec", "enabled": True,
            "namespace": "deepflow", "pod": "mysql-0", "container": "",
            "command": "mysql -e 'select 1'",
        })
        view = server._cm_view(ENV)
        mysql = [c for c in view["components"] if c["key"] == "mysql"][0]
        self.assertEqual(view["access"]["ssh_host"], "10.0.0.11")
        self.assertEqual(view["access"]["ssh_user"], "ops")
        self.assertEqual(view["access"]["ssh_port"], 2222)
        self.assertTrue(view["auto"]["enabled"])
        self.assertEqual(mysql["config"]["command"], "mysql -e 'select 1'")
        self.assertTrue(mysql["config"]["configured"])
        self.assertEqual(mysql["config"]["ssh_host"], "10.0.0.11")

    def test_partial_saves_preserve_connection_fields(self):
        server._cm_save_access(ENV, {
            "ssh_host": "10.0.0.11",
            "prom_url": "http://prom:9090", "prom_user": "reader",
            "prom_password": "prom-secret", "prom_token": "prom-token",
        })
        server._cm_save_component(ENV, "mysql", {
            "mode": "kubectl_exec", "namespace": "deepflow", "pod": "mysql-0",
            "conn_host": "10.0.0.5", "conn_user": "root",
            "conn_password": "mysql-secret",
        })
        # 功能页只提交后台采集 / 采集命令时，连接字段由服务端保留。
        server._cm_save_access(ENV, {
            "auto_enabled": True, "interval_seconds": 90,
            "metrics_source": "prometheus",
        })
        server._cm_save_component(ENV, "mysql", {
            "enabled": True, "auto_refresh": True, "refresh_interval": 90,
            "command": "mysql -e 'select 1'",
        })
        view = server._cm_view(ENV)
        self.assertEqual(view["access"]["ssh_host"], "10.0.0.11")
        self.assertEqual(view["access"]["prom_url"], "http://prom:9090")
        self.assertTrue(view["access"]["prom_password_set"])
        self.assertTrue(view["access"]["prom_token_set"])
        mysql = [c for c in view["components"] if c["key"] == "mysql"][0]
        self.assertEqual(mysql["config"]["mode"], "kubectl_exec")
        self.assertEqual(mysql["config"]["namespace"], "deepflow")
        self.assertEqual(mysql["config"]["pod"], "mysql-0")
        self.assertEqual(mysql["config"]["conn"]["host"], "10.0.0.5")
        self.assertEqual(mysql["config"]["conn"]["user"], "root")
        self.assertTrue(mysql["config"]["conn"]["password_set"])
        self.assertEqual(mysql["config"]["command"], "mysql -e 'select 1'")
        self.assertEqual(mysql["config"]["refresh_interval"], 90)

    def test_kubectl_exec_builds_remote_command_and_stores_result(self):
        server._cm_save_component(ENV, "mysql", {
            "mode": "kubectl_exec", "enabled": True,
            "pod": "", "namespace": "", "command": "echo mysql-ok",
        })
        fake = {"ok": True, "exit_code": 0, "stdout": "mysql-ok\n",
                "stderr": "", "elapsed_ms": 12, "truncated": False}
        with mock.patch.object(server, "_inspection_ssh_exec", return_value=fake) as ssh:
            results = server._cm_collect_env(ENV, ["mysql"], source="manual")
        self.assertTrue(results["mysql"]["ok"])
        self.assertEqual(results["mysql"]["stdout"], "mysql-ok\n")
        args = ssh.call_args[0]
        self.assertEqual(args[0], "10.0.0.10")
        self.assertEqual(args[1], "root")
        self.assertEqual(args[2], 22)
        self.assertIn("exec", args[3])
        self.assertIn("mysql-0", args[3])
        self.assertIn("sh -c", args[3])
        self.assertIn("echo mysql-ok", args[3])
        self.assertEqual(server._cm_get_result("demo", "mysql")["exit_code"], 0)

    def test_kubectl_and_ssh_modes_and_disabled_auto(self):
        server._cm_save_component(ENV, "kubernetes", {
            "mode": "kubectl", "enabled": False, "command": "get nodes -o wide",
        })
        server._cm_save_component(ENV, "mysql", {
            "mode": "ssh", "enabled": True, "ssh_host": "10.0.0.20",
            "command": "mysql -V",
        })
        fake = {"ok": True, "exit_code": 0, "stdout": "ok", "stderr": "",
                "elapsed_ms": 5, "truncated": False}
        with mock.patch.object(server, "_inspection_ssh_exec", return_value=fake) as ssh:
            results = server._cm_collect_env(ENV, ["kubernetes", "mysql"], source="manual")
            args_k = [c[0][3] for c in ssh.call_args_list if "get nodes" in c[0][3]]
            args_s = [c[0] for c in ssh.call_args_list if c[0][3] == "mysql -V"]
        self.assertTrue(results["kubernetes"]["ok"])
        self.assertTrue(results["mysql"]["ok"])
        self.assertTrue(args_k and "kubectl" in args_k[0])
        self.assertTrue(args_s and args_s[0][0] == "10.0.0.20")
        with mock.patch.object(server, "_inspection_ssh_exec", return_value=fake) as ssh:
            auto_results = server._cm_collect_env(ENV, None, source="auto")
        self.assertIn("mysql", auto_results)
        self.assertNotIn("kubernetes", auto_results)
        # 新语义：发现的组件默认启用采集与自动刷新（KSM 除外），
        # 因此 Redis 也会自动采集；Kubernetes 显式关闭后不采集。
        self.assertIn("redis", auto_results)
        self.assertEqual(ssh.call_count, 2)

    def test_access_validation_and_unknown_component(self):
        with self.assertRaises(server.ApiError):
            server._cm_save_access(ENV, {"ssh_host": "bad host"})
        with self.assertRaises(server.ApiError):
            server._cm_save_component(ENV, "not-a-component", {})

    def test_access_drops_legacy_kube_fields_because_kube_is_shared(self):
        server._cm_save_access(ENV, {
            "ssh_host": "10.0.0.11",
            "kubectl": "/usr/local/bin/kubectl",
            "kubeconfig": "/tmp/old.kubeconfig",
            "context": "old-context",
        })
        access = server._cm_access_view(ENV)
        self.assertEqual(access["ssh_host"], "10.0.0.11")
        self.assertNotIn("kubectl", access)
        self.assertNotIn("kubeconfig", access)
        self.assertNotIn("context", access)

    def test_view_exposes_shared_kube_config_and_env_ssh(self):
        view = server._cm_view(ENV)
        self.assertTrue(view["kube"]["enabled"])
        self.assertEqual(view["kube"]["host"], "10.0.0.10")
        self.assertEqual(view["kube"]["kubectl"], "kubectl")
        self.assertEqual(view["kube"]["kubeconfig"], "/root/.kube/config")
        self.assertEqual(view["env_ssh"]["user"], "root")
        self.assertEqual(view["env_ssh"]["port"], 22)

    def test_kubectl_exec_uses_shared_kube_config_and_env_ssh_identity(self):
        env2 = dict(ENV)
        env2.update({
            "kubeHost": "10.0.0.99",
            "kubeconfigPath": "/tmp/shared.kubeconfig",
            "kubeContext": "shared-ctx",
            "sshUser": "ops", "sshPort": 2222,
        })
        server._cm_save_component(env2, "mysql", {
            "mode": "kubectl_exec", "enabled": True,
            "ssh_host": "10.0.0.20", "ssh_user": "other", "ssh_port": 2200,
            "namespace": "deepflow", "pod": "mysql-0",
            "command": "echo ok",
        })
        fake = {"ok": True, "exit_code": 0, "stdout": "ok", "stderr": "",
                "elapsed_ms": 5, "truncated": False}
        with mock.patch.object(server, "_inspection_ssh_exec", return_value=fake) as ssh:
            server._cm_collect_env(env2, ["mysql"], source="manual")
        args = ssh.call_args[0]
        self.assertEqual(args[0], "10.0.0.99")
        self.assertEqual(args[1], "ops")
        self.assertEqual(args[2], 2222)
        self.assertIn("--kubeconfig", args[3])
        self.assertIn("/tmp/shared.kubeconfig", args[3])
        self.assertIn("--context", args[3])
        self.assertIn("shared-ctx", args[3])
        self.assertIn("mysql-0", args[3])

    def test_kubectl_modes_require_shared_kube_enabled(self):
        env2 = dict(ENV)
        env2["kubeEnabled"] = False
        server._cm_save_component(env2, "mysql", {
            "mode": "kubectl_exec", "enabled": True,
            "namespace": "deepflow", "pod": "mysql-0",
            "command": "echo ok",
        })
        with mock.patch.object(server, "_inspection_ssh_exec") as ssh:
            results = server._cm_collect_env(env2, ["mysql"], source="manual")
        self.assertFalse(results["mysql"]["ok"])
        self.assertIn("未启用 DeepFlow 集群 kubectl", results["mysql"]["error"])
        self.assertEqual(ssh.call_count, 0)

    def test_connection_settings_are_masked_and_password_is_write_only(self):
        server._cm_save_component(ENV, "mysql", {
            "mode": "kubectl_exec", "enabled": True,
            "conn_host": "10.0.0.30", "conn_port": "3307",
            "conn_user": "deepflow", "conn_password": "Sup3r-secret!",
        })
        view = server._cm_view(ENV)
        mysql = [c for c in view["components"] if c["key"] == "mysql"][0]
        cfg = mysql["config"]
        self.assertTrue(cfg["conn"]["password_set"])
        self.assertNotIn("conn_password", cfg["conn"])
        self.assertNotIn("exec_command", cfg)
        self.assertNotIn("Sup3r-secret!", repr(view))
        self.assertIn("***", cfg["command_display"])
        self.assertIn("--host=10.0.0.30", cfg["command_display"])
        stored = ((server._cm_env_record("demo").get("components") or {})
                  .get("mysql") or {})
        conn = server._cm_conn_values(stored, "mysql")
        effective = server._cm_component_effective(
            ENV, "mysql",
            (SNAP.get("components") or [{}])[0], stored, server._cm_access_view(ENV))
        self.assertIn("--host=10.0.0.30", effective["exec_command"])
        self.assertNotIn("Sup3r-secret!", cfg["command"])
        self.assertEqual(conn.get("password"), "Sup3r-secret!")

        # 不提交密码 = 保持原密码；显式 clear_password 才清空。
        server._cm_save_component(ENV, "mysql", {"mode": "kubectl_exec"})
        cfg2 = [c for c in server._cm_view(ENV)["components"]
                if c["key"] == "mysql"][0]["config"]
        self.assertTrue(cfg2["conn"]["password_set"])
        server._cm_save_component(ENV, "mysql", {"clear_password": True})
        cfg3 = [c for c in server._cm_view(ENV)["components"]
                if c["key"] == "mysql"][0]["config"]
        self.assertFalse(cfg3["conn"]["password_set"])

    def test_legacy_default_command_is_upgraded_only_when_unchanged(self):
        old = server._CM_LEGACY_DEFAULT_COMMANDS["redis"]["kubectl_exec"]
        server._cm_save_component(ENV, "redis", {
            "mode": "kubectl_exec", "command": old,
        })
        redis = [c for c in server._cm_view(ENV)["components"]
                 if c["key"] == "redis"][0]
        self.assertTrue(redis["config"]["command_is_default"])
        self.assertEqual(redis["config"]["command"],
                         server._CM_DEFAULT_COMMANDS["redis"]["kubectl_exec"])
        server._cm_save_component(ENV, "redis", {
            "mode": "kubectl_exec", "command": "redis-cli --version",
        })
        redis2 = [c for c in server._cm_view(ENV)["components"]
                  if c["key"] == "redis"][0]
        self.assertFalse(redis2["config"]["command_is_default"])
        self.assertEqual(redis2["config"]["command"], "redis-cli --version")

    def test_connection_validation(self):
        for body in (
            {"conn_port": "70000"},
            {"conn_url": "127.0.0.1:3000"},
            {"conn_data_dir": "var/lib/mysql"},
            {"conn_host": "bad host"},
        ):
            with self.subTest(body=body):
                with self.assertRaises(server.ApiError):
                    server._cm_save_component(ENV, "mysql", body)

    def test_mysql_default_password_falls_back_to_pod_env_only_for_kubectl_exec(self):
        dep = SNAP["components"][0]
        access = server._cm_access_view(ENV)
        kubectl = server._cm_component_effective(
            ENV, "mysql", dep, {"mode": "kubectl_exec"}, access)
        self.assertIn("MYSQL_ROOT_PASSWORD", kubectl["exec_command"])
        ssh = server._cm_component_effective(
            ENV, "mysql", dep, {"mode": "ssh"}, access)
        self.assertNotIn("MYSQL_ROOT_PASSWORD", ssh["exec_command"])
        self.assertIn("MYSQL_PWD=''; export MYSQL_PWD", ssh["exec_command"])

    def test_mysql_analysis_reports_capacity_and_replication(self):
        stdout = (
            "version\t8.0.36\nhost\tmysql-0\nUptime\t3600\nThreads_connected\t10\n"
            "max_connections\t151\nread_only\t0\ndata_size_bytes\t1073741824\n"
            "table_count\t42\nschemas\tdeepflow:1024.0|other:12.5\n"
            "@@CM_SECTION:replica\nSlave_IO_Running: Yes\n"
            "Slave_SQL_Running: Yes\nMaster_Host: 10.0.0.2\n"
            "Seconds_Behind_Master: 3\n@@CM_SECTION:disk\n"
            "Filesystem 1024-blocks Used Available Capacity Mounted on\n"
            "/dev/sda1 1000000 600000 400000 60% /var/lib/mysql\n"
        )
        result = {"ok": True, "exit_code": 0, "stdout": stdout, "stderr": "",
                  "elapsed_ms": 8, "target": "deepflow/mysql-0"}
        analysis = server._cm_analyze("mysql", result, {})
        labels = {g["label"] for g in analysis["groups"]}
        self.assertEqual(labels, {"运行状态", "容量", "高可用"})
        flat = {it["label"]: it for g in analysis["groups"] for it in g["items"]}
        self.assertEqual(analysis["status"], "ok")
        self.assertEqual(flat["业务数据量"]["value"], "1.0 GB")
        self.assertEqual(flat["库容量 Top"]["value"], "deepflow 1024.0 MB、other 12.5 MB")
        self.assertIn("60%", flat["数据盘使用率"]["value"])
        self.assertEqual(flat["复制线程"]["status"], "ok")
        self.assertEqual(flat["复制延迟"]["value"], "3 秒")
        self.assertEqual(flat["主库地址"]["value"], "10.0.0.2:—")

    def test_analysis_marks_capacity_and_ha_problems(self):
        stdout = (
            "version\t8.0.36\nthreads_connected\t150\nmax_connections\t151\n"
            "read_only\t1\ndata_size_bytes\t1024\ntable_count\t1\n"
            "@@CM_SECTION:replica\nSlave_IO_Running: No\n"
            "Slave_SQL_Running: No\nMaster_Host: 10.0.0.2\n"
            "Seconds_Behind_Master: 600\n@@CM_SECTION:disk\n"
            "Filesystem 1024-blocks Used Available Capacity Mounted on\n"
            "/dev/sda1 1000000 950000 50000 95% /var/lib/mysql\n"
        )
        analysis = server._cm_analyze("mysql", {
            "ok": True, "exit_code": 0, "stdout": stdout, "stderr": "",
            "elapsed_ms": 5, "target": "x"}, {})
        flat = {it["label"]: it for g in analysis["groups"] for it in g["items"]}
        self.assertEqual(analysis["status"], "bad")
        self.assertEqual(flat["连接数"]["status"], "bad")
        self.assertEqual(flat["数据盘使用率"]["status"], "bad")
        self.assertEqual(flat["复制线程"]["status"], "bad")
        self.assertEqual(flat["复制延迟"]["status"], "bad")
        self.assertTrue(analysis["alerts"])

    def test_mysql_master_reports_connected_replicas(self):
        stdout = (
            "version\t8.0.36\nread_only\t0\n"
            "@@CM_SECTION:replica\n@@CM_SECTION:slaves\n"
            "*************************** 1. row ***************************\n"
            "Server_Id: 2\nHost: 10.0.0.3\nPort: 3306\n"
            "*************************** 2. row ***************************\n"
            "Server_Id: 3\nHost: 10.0.0.4\nPort: 3306\n"
        )
        analysis = server._cm_analyze("mysql", {
            "ok": True, "exit_code": 0, "stdout": stdout, "stderr": "",
            "elapsed_ms": 5, "target": "x"}, {})
        flat = {it["label"]: it for g in analysis["groups"] for it in g["items"]}
        self.assertEqual(analysis["status"], "ok")
        self.assertIn("已连接 2 个", flat["从节点"]["value"])
        self.assertIn("10.0.0.3", flat["从节点"]["value"])
        self.assertIn("主节点（2 从节点）", analysis["summary"])
        self.assertNotIn("未配置（单节点）",
                         [it["value"] for g in analysis["groups"]
                          for it in g["items"]])

    def test_redis_analysis_reports_memory_and_replication_problem(self):
        stdout = (
            "# Server\nredis_version:7.0.1\nuptime_in_seconds:3600\n"
            "connected_clients:50\nmaxclients:100\n"
            "# Memory\nused_memory:1048576\nmaxmemory:1073741824\n"
            "# Replication\nrole:slave\nmaster_host:10.0.0.1\n"
            "master_port:6379\nmaster_link_status:down\n"
            "master_last_io_seconds_ago:5\n"
            "# Persistence\nrdb_last_bgsave_status:ok\n"
            "# Keyspace\ndb0:keys=100,expires=0,avg_ttl=0\n"
        )
        analysis = server._cm_analyze("redis", {
            "ok": True, "exit_code": 0, "stdout": stdout, "stderr": "",
            "elapsed_ms": 3, "target": "x"}, {})
        flat = {it["label"]: it for g in analysis["groups"] for it in g["items"]}
        self.assertEqual(analysis["status"], "bad")
        self.assertIn("1.0 MB / 1.0 GB", flat["内存使用"]["value"])
        self.assertEqual(flat["键数量"]["value"], "100（1 个 DB）")
        self.assertEqual(flat["主从复制"]["status"], "bad")
        self.assertEqual(flat["实例角色"]["value"], "从节点（slave）")

    def test_clickhouse_analysis_reports_capacity_and_replication_backlog(self):
        stdout = (
            "version\t23.8.1\nuptime_seconds\t3600\nactive_queries\t2\n"
            "databases\t5\ndata_size_bytes\t1099511627776\npart_count\t10\n"
            "disks\tdefault:2000000000:1000000000\n"
            "replica_count\t2\nreplica_readonly\t1\n"
            "replica_max_delay\t600\nreplication_queue\t2000\n"
            "top_tables\tdeepflow.flow_log:500000000\n"
        )
        analysis = server._cm_analyze("clickhouse", {
            "ok": True, "exit_code": 0, "stdout": stdout, "stderr": "",
            "elapsed_ms": 3, "target": "x"}, {})
        flat = {it["label"]: it for g in analysis["groups"] for it in g["items"]}
        self.assertEqual(analysis["status"], "bad")
        self.assertEqual(flat["活跃数据量"]["value"], "1.0 TB")
        self.assertIn("50%", flat["磁盘使用率"]["value"])
        self.assertEqual(flat["复制副本"]["value"], "2 个")
        self.assertEqual(flat["最大复制延迟"]["status"], "bad")
        self.assertEqual(flat["复制队列"]["status"], "bad")
        self.assertEqual(flat["只读副本"]["value"], "1 个")

    def test_rabbitmq_analysis_reports_queues_nodes_and_alarms(self):
        stdout = (
            "ping_exit 0\n@@CM_SECTION:version\n3.11.4\n"
            "@@CM_SECTION:alarms\nNo alarms currently set.\n"
            "@@CM_SECTION:queues\nname\tmessages\tmessages_ready\t"
            "messages_unacknowledged\tconsumers\nq1\t100\t90\t10\t1\n"
            "@@CM_SECTION:cluster\nRunning Nodes\nrabbit@n1\nrabbit@n2\n\n"
            "Versions\nrabbit@n1: 3.11.4\n"
            "@@CM_SECTION:status\nUptime (seconds): 5000\n"
            "RabbitMQ version: 3.11.4\n"
        )
        analysis = server._cm_analyze("rabbitmq", {
            "ok": True, "exit_code": 0, "stdout": stdout, "stderr": "",
            "elapsed_ms": 3, "target": "x"}, {})
        flat = {it["label"]: it for g in analysis["groups"] for it in g["items"]}
        self.assertEqual(analysis["status"], "ok")
        self.assertEqual(flat["版本"]["value"], "3.11.4")
        self.assertIn("1 个 / 100 条", flat["队列 / 消息"]["value"])
        self.assertEqual(flat["集群节点"]["value"], "2 个（rabbit@n1、rabbit@n2）")
        self.assertEqual(flat["资源告警"]["value"], "无")

    def test_kubernetes_analysis_reports_nodes_capacity_and_control_plane(self):
        def node(name, ready, role):
            labels = {"node-role.kubernetes.io/control-plane": ""} if role else {}
            return {
                "metadata": {"name": name, "labels": labels},
                "status": {
                    "conditions": [{"type": "Ready", "status": "True" if ready else "False"}],
                    "capacity": {"cpu": "4", "memory": "16Gi", "pods": "110"},
                    "allocatable": {"cpu": "3800m", "memory": "15Gi", "pods": "110"},
                    "nodeInfo": {"kubeletVersion": "v1.30.0"},
                },
            }
        stdout = json.dumps({"items": [node("n1", True, True), node("n2", True, False)]})
        analysis = server._cm_analyze("kubernetes", {
            "ok": True, "exit_code": 0, "stdout": stdout, "stderr": "",
            "elapsed_ms": 3, "target": "x"}, {})
        flat = {it["label"]: it for g in analysis["groups"] for it in g["items"]}
        self.assertEqual(analysis["status"], "ok")
        self.assertEqual(flat["节点 Ready"]["value"], "2 / 2")
        self.assertIn("8.0 核", flat["CPU 容量"]["value"])
        self.assertIn("32.0 GB", flat["内存容量"]["value"])
        self.assertEqual(flat["控制面节点"]["value"], "1 个")

    def test_partial_parse_with_command_failure_is_not_healthy(self):
        analysis = server._cm_analyze("mysql", {
            "ok": False, "exit_code": 1, "stdout": "version\t8.0.36\n",
            "stderr": "access denied", "error": "access denied",
            "elapsed_ms": 3, "target": "x"}, {})
        self.assertEqual(analysis["status"], "bad")
        self.assertIn("采集命令", [g["label"] for g in analysis["groups"]])
        self.assertTrue(any("退出码" in a["text"] for a in analysis["alerts"]))

    def test_view_analysis_overview_and_unknown_defaults(self):
        stdout = "version\t8.0.36\nthreads_connected\t2\nmax_connections\t151\n"
        with server._CM_LOCK:
            server._CM_STORE.setdefault("results", {}).setdefault("demo", {})[
                "mysql"] = {
                "ok": True, "exit_code": 0, "stdout": stdout, "stderr": "",
                "elapsed_ms": 3, "target": "x", "at": 1,
            }
        view = server._cm_view(ENV)
        by_key = {c["key"]: c for c in view["components"]}
        self.assertEqual(by_key["mysql"]["analysis"]["status"], "ok")
        self.assertEqual(by_key["redis"]["analysis"]["status"], "unmonitored")
        self.assertEqual(by_key["redis"]["overall_state"], "unknown")
        self.assertEqual(by_key["mysql"]["overall_state"], "ok")
        self.assertEqual(view["kpis"]["ok"], 1)
        self.assertEqual(view["kpis"]["unknown"], 2)
        self.assertIn("components", view["overview"])
        self.assertIn("alerts", view["overview"])

    def test_external_component_without_pod_can_still_be_healthy(self):
        # Grafana 已不再纳入组件监控；用仍纳管的 etcd 验证集群外实例的健康判定。
        server._cm_save_component(ENV, "etcd", {"mode": "ssh"})
        with server._CM_LOCK:
            server._CM_STORE.setdefault("results", {}).setdefault("demo", {})[
                "etcd"] = {
                "ok": True, "exit_code": 0,
                "stdout": "https://127.0.0.1:2379 is healthy: successfully committed proposal",
                "stderr": "", "elapsed_ms": 3, "target": "10.0.0.20",
                "at": 1,
            }
        etcd = [c for c in server._cm_view(ENV)["components"]
                if c["key"] == "etcd"][0]
        self.assertEqual(etcd["pod_state"], "na")
        self.assertEqual(etcd["analysis"]["status"], "ok")
        self.assertEqual(etcd["overall_state"], "ok")

    def test_compact_kubernetes_output_is_analyzed_and_recorded(self):
        stdout = (
            "node-a|True|8|32Gi|110|v1.30.0|False|False|False|7800m|30Gi|110\n"
            "node-b|False|4|16Gi|110|v1.30.0|True|False|False|3800m|15Gi|110\n"
        )
        result = {"ok": True, "exit_code": 0, "stdout": stdout,
                  "stderr": "", "elapsed_ms": 10, "target": "kubectl"}
        analysis = server._cm_analyze("kubernetes", result, {})
        flat = {it["label"]: it for g in analysis["groups"] for it in g["items"]}
        self.assertEqual(analysis["status"], "bad")
        self.assertEqual(flat["节点 Ready"]["value"], "1 / 2")
        self.assertEqual(flat["节点压力"]["status"], "bad")
        self.assertIn("12.0 核", flat["CPU 容量"]["value"])
        self.assertIn("48.0 GB", flat["内存容量"]["value"])
        snap = server._cm_metrics_snapshot("kubernetes", result)
        self.assertEqual(snap["nodes_total"], 2.0)
        self.assertEqual(snap["nodes_ready"], 1.0)
        self.assertEqual(snap["nodes_pressure"], 1.0)
        self.assertEqual(snap["cpu_capacity_cores"], 12.0)

    def test_metrics_history_records_and_builds_rate_panels(self):
        base = int(time.time() * 1000)
        now = [base - 60000]
        stdout = (
            "version\t8.0.36\nthreads_connected\t10\nmax_connections\t100\n"
            "threads_running\t2\nquestions\t1000\nslow_queries\t3\n"
            "bytes_received\t10000\nbytes_sent\t20000\n"
            "data_size_bytes\t1048576\ndisk_use_pct\t50\n"
            "@@CM_SECTION:disk\n"
            "Filesystem 1024-blocks Used Available Capacity Mounted on\n"
            "/dev/sda1 1000000 600000 400000 60% /var/lib/mysql\n"
        )
        result = {"ok": True, "exit_code": 0, "stdout": stdout,
                  "stderr": "", "elapsed_ms": 5, "target": "x"}
        with mock.patch.object(server, "_opt_now_ms",
                               side_effect=lambda: now[0]):
            server._cm_metrics_record("demo", "mysql", result)
            now[0] = base
            # 第二次采集：查询计数增长，便于计算 QPS
            result2 = dict(result)
            result2["stdout"] = stdout.replace("questions\t1000",
                                               "questions\t1300")
            server._cm_metrics_record("demo", "mysql", result2)
        hist = server._cm_metrics_for("demo", "mysql")
        self.assertEqual(len(hist["threads_connected"]), 2)
        rows = server._cm_history_rows("demo", "mysql", 3600)
        titles = [r["title"] for r in rows]
        self.assertIn("连接与查询", titles)
        panels = {p["title"]: p for r in rows for p in r["panels"]}
        self.assertIn("连接数", panels)
        self.assertIn("QPS", panels)
        qps = [s for s in panels["QPS"]["series"] if s["name"] == "查询/秒"][0]
        self.assertEqual(len(qps["points"]), 1)
        self.assertAlmostEqual(qps["points"][0][1], 5.0, places=3)

    def test_key_metrics_map_builds_glanceable_overview_readings(self):
        now = int(time.time() * 1000)
        with server._CM_METRICS_LOCK:
            server._CM_METRICS["envs"] = {"demo": {"series": {
                "mysql": {
                    "questions": [[now - 60000, 1000], [now, 4600]],
                    "max_connections": [[now, 1000]],
                    "threads_connected": [[now, 164]],
                    "slow_queries": [[now - 60000, 0], [now, 0]],
                    "disk_use_pct": [[now, 79]],
                },
                "clickhouse": {
                    "select_queries": [[now - 60000, 100], [now, 400]],
                    "insert_queries": [[now - 60000, 200], [now, 500]],
                    "failed_queries": [[now - 60000, 0], [now, 0]],
                    "active_queries": [[now, 1]],
                    "tcp_connections": [[now, 99]],
                    "memory_resident": [[now, 9000000000]],
                    "disk_use_pct": [[now, 79]],
                },
                "kube-state-metrics": {
                    "kube_pod_info": [[now, 78]],
                    "deployments_available": [[now, 53]],
                    "deployments_desired": [[now, 53]],
                    "daemonsets_ready": [[now, 18]],
                    "daemonsets_desired": [[now, 20]],
                    "pvc_bound": [[now, 15]],
                    "pvc_unbound": [[now, 0]],
                },
                "kubernetes": {
                    "node_cpu_use_pct": [[now - 60000, 10], [now, 12.5]],
                    "node_memory_use_pct": [[now - 60000, 88], [now, 89]],
                    "node_disk_use_pct": [[now, 75]],
                    "nodes_ready": [[now, 2]],
                    "nodes_total": [[now, 2]],
                },
            }}}
        mysql = {m["label"]: m for m in server._cm_key_metrics_for("demo", "mysql")}
        self.assertAlmostEqual(mysql["QPS"]["value"], 60.0, places=2)
        self.assertEqual(mysql["连接"]["value"], 164)
        self.assertEqual(mysql["连接"]["sub_label"], "上限")
        self.assertEqual(mysql["连接"]["sub_value"], 1000)
        self.assertEqual(mysql["慢查询 / 秒"]["value"], 0)
        self.assertEqual(mysql["数据盘"]["value"], 79)
        self.assertGreater(mysql["QPS"]["updated_at"], 0)
        ch = {m["label"]: m for m in server._cm_key_metrics_for("demo", "clickhouse")}
        self.assertAlmostEqual(ch["QPS"]["value"], 10.0, places=2)
        self.assertEqual(ch["QPS"]["sub_label"], "Failed")
        self.assertAlmostEqual(ch["QPS"]["sub_value"], 0.0, places=2)
        self.assertEqual(ch["活跃查询"]["value"], 1)
        self.assertEqual(ch["活跃查询"]["sub_value"], 99)
        self.assertEqual(ch["内存"]["value"], 9000000000)
        ksm = {m["label"]: m for m in server._cm_key_metrics_for(
            "demo", "kube-state-metrics")}
        self.assertEqual(ksm["Pod 对象"]["value"], 78)
        self.assertEqual(ksm["Deployment"]["text"], "53 / 53")
        self.assertEqual(ksm["Deployment"]["sub_text"], "可用 / 期望")
        self.assertEqual(ksm["DaemonSet"]["text"], "18 / 20")
        self.assertEqual(ksm["PVC"]["value"], 15)
        self.assertEqual(ksm["PVC"]["sub_value"], 0)
        k8s = {m["label"]: m for m in server._cm_key_metrics_for("demo", "kubernetes")}
        self.assertEqual(k8s["节点 Ready"]["text"], "2 / 2")
        self.assertEqual(k8s["节点 CPU"]["value"], 12.5)
        self.assertEqual(len(k8s["节点内存"]["points"]), 2)
        # 主视图把同一份 key_metrics 挂到组件上，供总览卡片与组件页顶部共用。
        view = server._cm_view(ENV)
        mysql_view = [c for c in view["components"] if c["key"] == "mysql"][0]
        self.assertEqual(len(mysql_view["key_metrics"]), 4)
        self.assertGreater(mysql_view["key_metrics_updated_at"], 0)

    def test_rabbitmq_json_sections_are_supported(self):
        stdout = (
            "ping_exit 0\n"
            "@@CM_SECTION:version\n3.12.14\n"
            "@@CM_SECTION:alarms\n[]\n"
            "@@CM_SECTION:queues\n"
            '[{"name":"q1","messages":10,"messages_ready":8,'
            '"messages_unacknowledged":2,"consumers":1}]\n'
            "@@CM_SECTION:cluster\nRunning Nodes\nrabbit@n1\n\n"
            "@@CM_SECTION:status\n"
            '{"rabbitmq_version":"3.12.14","uptime":3600,"alarms":[],'
            '"memory":{"total":{"rss":1048576,"allocated":2097152}},'
            '"disk_free":100000,"totals":{"connection_count":5,"queue_count":1}}'
        )
        result = {"ok": True, "exit_code": 0, "stdout": stdout,
                  "stderr": "", "elapsed_ms": 3, "target": "x"}
        analysis = server._cm_analyze("rabbitmq", result, {})
        flat = {it["label"]: it for g in analysis["groups"] for it in g["items"]}
        self.assertEqual(analysis["status"], "ok")
        self.assertIn("1 个 / 10 条", flat["队列 / 消息"]["value"])
        self.assertEqual(flat["版本"]["value"], "3.12.14")
        self.assertEqual(flat["运行时长"]["value"], "1.0 小时")
        self.assertEqual(flat["资源告警"]["value"], "无")
        snap = server._cm_metrics_snapshot("rabbitmq", result)
        self.assertEqual(snap["queues"], 1.0)
        self.assertEqual(snap["messages"], 10.0)
        self.assertEqual(snap["connections"], 5.0)
        self.assertEqual(snap["alarms"], 0.0)

    def test_prometheus_panel_builder_shapes_series(self):
        cfg = {"env_id": "demo", "url": "http://prom", "user": "",
               "password": "", "token": "", "verify_tls": True}
        fake = [{"metric": {"namespace": "deepflow"},
                 "points": [[1000, 1.0], [2000, 2.0]]}]
        with mock.patch.object(server, "_cm_prom_request_range",
                               return_value=fake):
            panel, errors = server._cm_prom_panel(
                "demo", cfg, "p1", "CPU", "timeseries", "cores",
                [{"name": "CPU", "expr": "up"}], 1, 2, 15, span=6)
        self.assertEqual(errors, [])
        self.assertEqual(panel["id"], "p1")
        self.assertEqual(panel["source"], "prometheus")
        self.assertEqual(panel["span"], 6)
        self.assertEqual(panel["series"][0]["name"], "CPU · namespace=deepflow")
        self.assertEqual(panel["series"][0]["points"][-1][1], 2.0)

    def test_prometheus_access_config_is_write_only(self):
        server._cm_save_access(ENV, {
            "prom_url": "http://prom:9090", "prom_user": "reader",
            "prom_password": "prom-secret", "prom_token": "prom-token",
            "prom_verify_tls": False,
        })
        access = server._cm_access_view(ENV)
        self.assertEqual(access["prom_url"], "http://prom:9090")
        self.assertEqual(access["prom_user"], "reader")
        self.assertFalse(access["prom_verify_tls"])
        self.assertTrue(access["prom_password_set"])
        self.assertTrue(access["prom_token_set"])
        self.assertNotIn("prom-secret", repr(access))
        self.assertNotIn("prom-token", repr(access))
        server._cm_save_access(ENV, {
            "clear_prom_password": True, "clear_prom_token": True,
        })
        access2 = server._cm_access_view(ENV)
        self.assertFalse(access2["prom_password_set"])
        self.assertFalse(access2["prom_token_set"])
        with self.assertRaises(server.ApiError):
            server._cm_save_access(ENV, {"prom_url": "ftp://prom"})

    def test_metrics_source_defaults_to_command_and_validates(self):
        self.assertEqual(
            server._cm_access_view(ENV).get("metrics_source"), "command")
        server._cm_save_access(ENV, {"metrics_source": "prometheus"})
        self.assertEqual(
            server._cm_access_view(ENV).get("metrics_source"), "prometheus")
        with self.assertRaises(server.ApiError):
            server._cm_save_access(ENV, {"metrics_source": "other"})

    def test_grafana_and_kube_state_metrics_are_not_monitored(self):
        server._cm_save_component(ENV, "grafana", {"mode": "ssh"})
        server._cm_save_component(ENV, "kube-state-metrics", {"mode": "kubectl_exec"})
        view = server._cm_view(ENV)
        keys = [c["key"] for c in view["components"]]
        self.assertNotIn("grafana", keys)
        self.assertNotIn("kube-state-metrics", keys)
        # 显式采集请求也会被过滤，不再执行已退出监控的组件命令。
        with mock.patch.object(server, "_inspection_ssh_exec") as ssh:
            self.assertEqual(
                server._cm_collect_env(ENV, ["grafana", "kube-state-metrics"]), {})
            ssh.assert_not_called()

    def test_default_auto_refresh_settings_and_component_overrides(self):
        access = server._cm_access_view(ENV)
        self.assertTrue(access["auto_enabled"])
        self.assertEqual(access["interval_seconds"], 60)
        mysql = [c for c in server._cm_view(ENV)["components"]
                 if c["key"] == "mysql"][0]
        self.assertTrue(mysql["config"]["enabled"])
        self.assertTrue(mysql["config"]["auto_refresh"])
        self.assertEqual(mysql["config"]["refresh_interval"], 60)
        ksm_cfg = server._cm_component_effective(
            ENV, "kube-state-metrics", {}, {}, access)
        # KSM 默认不由组件命令直接采集（镜像无 shell），但仍默认启用自动刷新。
        self.assertFalse(ksm_cfg["enabled"])
        self.assertTrue(ksm_cfg["auto_refresh"])
        self.assertEqual(ksm_cfg["refresh_interval"], 60)
        server._cm_save_component(ENV, "mysql", {
            "mode": "kubectl_exec", "enabled": True,
            "auto_refresh": False, "refresh_interval": 120,
        })
        mysql2 = [c for c in server._cm_view(ENV)["components"]
                  if c["key"] == "mysql"][0]
        self.assertFalse(mysql2["config"]["auto_refresh"])
        self.assertEqual(mysql2["config"]["refresh_interval"], 120)
        server._cm_save_component(ENV, "mysql", {"refresh_interval": 5})
        mysql3 = [c for c in server._cm_view(ENV)["components"]
                  if c["key"] == "mysql"][0]
        self.assertEqual(mysql3["config"]["refresh_interval"], 30)

    def test_new_environment_gets_default_auto_refresh_record(self):
        server._cm_ensure_env_record(ENV)
        access = server._cm_access_view(ENV)
        self.assertTrue(access["auto_enabled"])
        self.assertEqual(access["interval_seconds"], 60)
        self.assertEqual(access["metrics_source"], "command")

    def test_metrics_view_command_mode_skips_prometheus(self):
        view = {
            "environment": {"id": "demo", "name": "Demo"},
            "access": {"metrics_source": "command"},
            "components": [{
                "key": "mysql", "label": "MySQL", "pods": [], "config": {},
            }],
        }
        with mock.patch.object(server, "_cm_view", return_value=view), \
                mock.patch.object(server, "_cm_prom_rows",
                                  side_effect=AssertionError("prometheus rows called")), \
                mock.patch.object(server, "_cm_prom_config",
                                  side_effect=AssertionError("prometheus config called")):
            out = server._cm_metrics_view(ENV, 3600, ["mysql"])
        self.assertEqual(out["metrics_source"], "command")
        self.assertEqual(out["prometheus"]["source"], "command")
        self.assertFalse(out["prometheus"]["configured"])
        self.assertIn("mysql", out["components"])

    def test_metrics_view_prometheus_mode_uses_prometheus(self):
        view = {
            "environment": {"id": "demo", "name": "Demo"},
            "access": {"metrics_source": "prometheus"},
            "components": [{
                "key": "mysql", "label": "MySQL", "pods": [], "config": {},
            }],
        }
        cfg = {"env_id": "demo", "url": "http://prom", "user": "",
               "password": "", "token": "", "verify_tls": True}
        fake_rows = [{"title": "Prometheus 面板", "panels": [
            {"id": "p", "source": "prometheus", "title": "CPU", "series": []}]}]
        tested = {"configured": True, "reachable": True, "url": "http://prom",
                  "version": "2.41.0", "error": ""}
        with mock.patch.object(server, "_cm_view", return_value=view), \
                mock.patch.object(server, "_cm_prom_config", return_value=cfg), \
                mock.patch.object(server, "_cm_prom_rows",
                                  return_value=(fake_rows, [], tested)), \
                mock.patch.object(server, "_cm_prom_metric_present",
                                  return_value=False):
            out = server._cm_metrics_view(ENV, 3600, ["mysql"])
        self.assertEqual(out["metrics_source"], "prometheus")
        self.assertTrue(out["prometheus"]["configured"])
        self.assertTrue(out["prometheus"]["reachable"])
        self.assertEqual(out["components"]["mysql"]["rows"][0]["title"],
                         "Prometheus 面板")

    def test_command_metrics_collector_builds_history_mapping(self):
        node_line = (
            "node-a|True|8|32Gi|110|v1.30.0|False|False|False|"
            "7800m|30Gi|110\n"
        )
        summary = {
            "node": {
                "nodeName": "node-a",
                "cpu": {"usageNanoCores": 1000000000},
                "memory": {"usageBytes": 4 * 1024 ** 3,
                           "workingSetBytes": 3 * 1024 ** 3},
                "fs": {"usedBytes": 10, "capacityBytes": 100},
                "network": {"rxBytes": 1000, "txBytes": 2000},
            },
            "pods": [
                {"podRef": {"namespace": "deepflow", "name": "mysql-0"},
                 "cpu": {"usageNanoCores": 200000000},
                 "memory": {"workingSetBytes": 1234},
                 "network": {"rxBytes": 5000, "txBytes": 6000}},
                {"podRef": {"namespace": "deepflow", "name": "ksm-0"},
                 "cpu": {"usageNanoCores": 100000000},
                 "memory": {"workingSetBytes": 2000},
                 "network": {"rxBytes": 7000, "txBytes": 8000}},
            ],
        }
        phases = {
            ("deepflow", "mysql-0"): {"phase": "Running", "restarts": 2},
            ("deepflow", "ksm-0"): {"phase": "Running", "restarts": 1},
        }

        def fake_exec(env, args, timeout=15, max_stdout=0):
            if len(args) > 1 and args[1] == "nodes":
                return {"ok": True, "stdout": node_line, "truncated": False}
            if len(args) > 1 and args[1] == "deploy":
                return {"ok": True, "stdout": "2|2|0\n", "truncated": False}
            if len(args) > 1 and args[1] == "sts":
                return {"ok": True, "stdout": "1|1\n", "truncated": False}
            if len(args) > 1 and args[1] == "ds":
                return {"ok": True, "stdout": "2|1\n", "truncated": False}
            if len(args) > 1 and args[1] == "pvc":
                return {"ok": True, "stdout": "Bound\nPending\n",
                        "truncated": False}
            return {"ok": True, "stdout": "", "truncated": False}

        dep = {"components": [
            {"key": "mysql", "pods": [
                {"name": "mysql-0", "namespace": "deepflow"}]},
            {"key": "kube-state-metrics", "pods": [
                {"name": "ksm-0", "namespace": "deepflow"}]},
        ]}
        captured = {}

        def capture(env_id, mapping, now=None):
            captured.update(mapping)

        with mock.patch.object(
                server, "_cm_access_view",
                return_value={"metrics_source": "command"}), \
                mock.patch.object(server, "_cm_kube_exec",
                                  side_effect=fake_exec), \
                mock.patch.object(server, "_cm_kube_node_summary",
                                  return_value=summary), \
                mock.patch.object(server, "_cm_kube_pod_phases",
                                  return_value=phases), \
                mock.patch.object(server, "_cm_metrics_append_many",
                                  side_effect=capture):
            server._cm_collect_kube_metrics(ENV, dep)
        self.assertIn("kubernetes", captured)
        # KSM 已退出监控，kubectl 对象采样和 Pod 资源映射都不再写入 KSM。
        self.assertNotIn("kube-state-metrics", captured)
        self.assertIn("mysql", captured)
        k8s = captured["kubernetes"]
        self.assertAlmostEqual(k8s["node_cpu_use_pct"], 12.5, places=3)
        self.assertAlmostEqual(k8s["node_memory_use_pct"], 12.5, places=3)
        self.assertAlmostEqual(k8s["node_disk_use_pct"], 10.0, places=3)
        self.assertAlmostEqual(k8s["pods_cpu_cores"], 0.3, places=6)
        self.assertEqual(k8s["pods_total"], 2.0)
        self.assertEqual(captured["mysql"]["pod_cpu_cores"], 0.2)
        self.assertEqual(captured["mysql"]["pod_restarts"], 2.0)
    def test_history_rows_include_command_resource_row(self):
        base = int(time.time() * 1000)
        hist = {
            "pod_cpu_cores": [[base - 60000, 0.1], [base, 0.2]],
            "pod_memory_bytes": [[base - 60000, 100], [base, 200]],
            "pod_network_rx_bytes": [[base - 60000, 1000], [base, 2000]],
            "pod_network_tx_bytes": [[base - 60000, 2000], [base, 3000]],
            "pod_restarts": [[base - 60000, 0], [base, 1]],
            "pod_count": [[base - 60000, 1], [base, 1]],
        }
        with mock.patch.object(server, "_cm_metrics_for", return_value=hist):
            rows = server._cm_history_rows("demo", "mysql", 3600)
        titles = [r["title"] for r in rows]
        self.assertIn("容器资源（kubectl / kubelet summary）", titles)


if __name__ == "__main__":
    unittest.main(verbosity=2)
