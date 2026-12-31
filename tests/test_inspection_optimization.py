"""System inspection optimizations (local MySQL backup, time sync, K8s, severities, memory window)."""

import datetime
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

_TMP = tempfile.mkdtemp(prefix="df-inspection-opt-test-")
os.environ.setdefault("DF_DATA_DIR", _TMP)

import server  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def _raw_empty():
    return ({"DATA": []}, None)


class InspectionCommandDefaultsTests(unittest.TestCase):
    def test_default_commands_include_portable_time_sync_and_k8s_basics(self):
        cmds = {c["name"]: c["command"] for c in server.DEFAULT_INSPECTION_SSH_COMMANDS}
        ts = cmds.get("时间同步") or ""
        for snippet in ("timedatectl show", "timedatectl status",
                        "chronyc tracking", "ntpstat", "ntpq -pn"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, ts)
        self.assertNotIn("grep -qx yes", ts)
        self.assertEqual(server.INSPECTION_K8S_NODE_SERVICE_NAME, "K8S 基础服务")
        self.assertEqual(server.INSPECTION_K8S_CLUSTER_SERVICE_NAME, "K8S 集群健康")
        node = cmds.get(server.INSPECTION_K8S_NODE_SERVICE_NAME) or ""
        cluster = cmds.get(server.INSPECTION_K8S_CLUSTER_SERVICE_NAME) or ""
        for snippet in ("systemctl is-active kubelet", "containerd docker crio",
                        "kube-apiserver kube-controller-manager kube-scheduler etcd kube-proxy"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, node)
        for snippet in ("kubectl get --raw=/readyz", "get nodes --no-headers",
                        "get componentstatuses --no-headers"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, cluster)
        all_cmds = " ".join(cmds.values())
        self.assertNotIn("systemctl is-active deepflow-server", all_cmds)
        self.assertNotIn("DeepFlow pods Running and Ready", all_cmds)
        self.assertNotIn("DeepFlow K8s 服务", cmds)
        self.assertNotIn("系统负载", cmds)
        self.assertIn("根分区使用率", cmds)
        for name, cmd in cmds.items():
            self.assertLessEqual(len(cmd), 1000, name)

    def test_legacy_default_commands_migrated_and_expanded(self):
        env = {"ssh_commands": [
            {"name": "时间同步",
             "command": "timedatectl show -p NTPSynchronized --value 2>/dev/null | grep -qx yes"},
            {"name": "DeepFlow 服务", "command": "systemctl is-active deepflow-server"},
            {"name": "DeepFlow K8s 服务",
             "command": server._LEGACY_INSPECTION_K8S_0393_COMMAND},
            {"name": "系统负载",
             "command": "awk -v c=\"$(nproc)\" '{print $1 \"/\" c; exit ($1 < c*0.8 ? 0 : 1)}' /proc/loadavg"},
            {"name": "自定义负载",
             "command": "awk '{print $1; exit ($1 > 100 ? 1 : 0)}' /proc/loadavg"},
            {"name": "自定义检查", "command": "echo custom"},
        ]}
        cfg = server._inspection_normalize(env)
        names = [c["name"] for c in cfg["ssh_commands"]]
        self.assertEqual(names.count(server.INSPECTION_K8S_NODE_SERVICE_NAME), 1)
        self.assertEqual(names.count(server.INSPECTION_K8S_CLUSTER_SERVICE_NAME), 1)
        got = {c["name"]: c["command"] for c in cfg["ssh_commands"]}
        self.assertEqual(got.get("时间同步"), server.INSPECTION_TIME_SYNC_COMMAND)
        self.assertEqual(got.get(server.INSPECTION_K8S_NODE_SERVICE_NAME),
                         server.INSPECTION_K8S_NODE_SERVICE_COMMAND)
        self.assertEqual(got.get(server.INSPECTION_K8S_CLUSTER_SERVICE_NAME),
                         server.INSPECTION_K8S_CLUSTER_SERVICE_COMMAND)
        self.assertNotIn("系统负载", got)
        self.assertEqual(got.get("自定义负载"),
                         "awk '{print $1; exit ($1 > 100 ? 1 : 0)}' /proc/loadavg")
        self.assertEqual(got.get("自定义检查"), "echo custom")
        self.assertNotIn("DeepFlow 服务", got)
        self.assertNotIn("DeepFlow K8s 服务", got)

    def test_empty_ssh_commands_kept_empty(self):
        cfg = server._inspection_normalize({"ssh_commands": []})
        self.assertEqual(cfg["ssh_commands"], [])

    def test_missing_ssh_commands_use_new_defaults(self):
        cfg = server._inspection_normalize({})
        names = [c["name"] for c in cfg["ssh_commands"]]
        self.assertIn("时间同步", names)
        self.assertIn(server.INSPECTION_K8S_NODE_SERVICE_NAME, names)
        self.assertIn(server.INSPECTION_K8S_CLUSTER_SERVICE_NAME, names)
        self.assertNotIn("系统负载", names)


def _write_exe(path, body):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("#!/bin/sh\n" + body + "\n")
    os.chmod(path, 0o755)


@unittest.skipIf(os.name == "nt", "POSIX shell behavior")
class InspectionK8sNodeCommandTests(unittest.TestCase):
    def _run(self, states=None, exists=(), with_systemctl=True):
        tmp = tempfile.mkdtemp(prefix="df-fake-systemctl-")
        try:
            if with_systemctl:
                st = {"kubelet": "active", "containerd": "active",
                      "docker": "inactive", "crio": "inactive"}
                st.update(states or {})
                parts = []
                if exists:
                    parts.append('if [ "$1" = cat ]; then case "$2" in %s) exit 0;; *) exit 1;; esac; fi' %
                                 "|".join(exists))
                else:
                    parts.append('if [ "$1" = cat ]; then exit 1; fi')
                cases = " ".join(
                    "%s) echo %s; %s;;" % (u, s, "exit 0" if s == "active" else "exit 3")
                    for u, s in st.items())
                parts.append('if [ "$1" = is-active ]; then case "$2" in %s *) echo inactive; exit 3;; esac; fi' % cases)
                parts.append("exit 1")
                _write_exe(os.path.join(tmp, "systemctl"), "\n".join(parts))
                path = tmp + os.pathsep + os.environ.get("PATH", "")
            else:
                path = tmp
            with mock.patch.dict(os.environ, {"PATH": path}):
                return server._local_exec(server.INSPECTION_K8S_NODE_SERVICE_COMMAND)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_kubelet_and_containerd_ok(self):
        res = self._run()
        self.assertTrue(res["ok"], res)
        self.assertIn("OK: kubelet=active runtime=containerd", res["stdout"])

    def test_docker_runtime_fallback(self):
        res = self._run({"containerd": "inactive", "docker": "active"})
        self.assertTrue(res["ok"], res)
        self.assertIn("runtime=docker", res["stdout"])

    def test_kubelet_inactive_fails(self):
        res = self._run({"kubelet": "failed"})
        self.assertFalse(res["ok"])
        self.assertIn("kubelet=failed", res["stdout"])

    def test_no_runtime_active_fails(self):
        res = self._run({"containerd": "inactive", "docker": "inactive",
                         "crio": "inactive"})
        self.assertFalse(res["ok"])
        self.assertIn("runtime=none-active", res["stdout"])

    def test_optional_etcd_unit_checked(self):
        res = self._run({"etcd": "active"}, exists=("etcd",))
        self.assertTrue(res["ok"], res)
        self.assertIn("etcd=active", res["stdout"])
        res = self._run({"etcd": "inactive"}, exists=("etcd",))
        self.assertFalse(res["ok"])
        self.assertIn("etcd=inactive", res["stdout"])

    def test_missing_systemctl_fails(self):
        res = self._run(with_systemctl=False)
        self.assertFalse(res["ok"])
        self.assertIn("systemctl not found", res["stdout"])


@unittest.skipIf(os.name == "nt", "POSIX shell behavior")
class InspectionK8sClusterCommandTests(unittest.TestCase):
    def _run(self, readyz="ok", readyz_rc=0, nodes=None, nodes_rc=0,
             cs=None, cs_rc=0, with_kubectl=True):
        tmp = tempfile.mkdtemp(prefix="df-fake-kubectl2-")
        try:
            if nodes is None:
                nodes = "n1 Ready <none> 1d v1.24\nn2 Ready <none> 1d v1.24"
            if cs is None:
                cs = "etcd-0 Healthy\nscheduler Healthy"
            if with_kubectl:
                body = (
                    'if [ "$1" = "get" ] && [ "$2" = "--raw=/readyz" ]; then printf \'%s\\n\' "$READYZ"; exit "$READYZ_RC"; fi\n'
                    'if [ "$1" = "get" ] && [ "$2" = "nodes" ]; then printf \'%s\\n\' "$NODES"; exit "$NODES_RC"; fi\n'
                    'if [ "$1" = "get" ] && [ "$2" = "componentstatuses" ]; then printf \'%s\\n\' "$CS"; exit "$CS_RC"; fi\n'
                    'echo "unexpected kubectl args: $*" >&2; exit 1')
                _write_exe(os.path.join(tmp, "kubectl"), body)
                path = tmp + os.pathsep + os.environ.get("PATH", "")
            else:
                path = tmp
            env = {"PATH": path, "READYZ": readyz, "READYZ_RC": str(readyz_rc),
                   "NODES": nodes, "NODES_RC": str(nodes_rc),
                   "CS": cs, "CS_RC": str(cs_rc)}
            with mock.patch.dict(os.environ, env):
                return server._local_exec(server.INSPECTION_K8S_CLUSTER_SERVICE_COMMAND)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_cluster_healthy(self):
        res = self._run()
        self.assertTrue(res["ok"], res)
        self.assertIn("OK: apiserver readyz=ok; nodes=2/2 Ready; componentstatuses=healthy",
                      res["stdout"])

    def test_componentstatuses_skipped_when_empty(self):
        res = self._run(cs="")
        self.assertTrue(res["ok"], res)
        self.assertIn("componentstatuses=skipped", res["stdout"])

    def test_not_ready_node_fails(self):
        res = self._run(nodes="n1 Ready <none> 1d v1.24\nn2 NotReady <none> 1d v1.24")
        self.assertFalse(res["ok"])
        self.assertIn("nodes not Ready: n2", res["stdout"])

    def test_no_nodes_fails(self):
        res = self._run(nodes="")
        self.assertFalse(res["ok"])
        self.assertIn("no nodes found", res["stdout"])

    def test_readyz_not_ok_fails(self):
        res = self._run(readyz="not ok")
        self.assertFalse(res["ok"])
        self.assertIn("apiserver readyz: not ok", res["stdout"])

    def test_readyz_command_error_fails(self):
        res = self._run(readyz="connection refused", readyz_rc=1)
        self.assertFalse(res["ok"])
        self.assertIn("apiserver readyz: connection refused", res["stdout"])

    def test_unhealthy_component_fails(self):
        res = self._run(cs="etcd-0 Healthy\nscheduler Unhealthy")
        self.assertFalse(res["ok"])
        self.assertIn("control plane unhealthy: scheduler=Unhealthy", res["stdout"])

    def test_missing_kubectl_fails(self):
        res = self._run(with_kubectl=False)
        self.assertFalse(res["ok"])
        self.assertIn("kubectl not found", res["stdout"])


class InspectionMysqlBackupTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="df-mysql-backup-")
        self.now = time.mktime((2026, 12, 30, 15, 0, 0, 0, 0, -1))
        self.today = datetime.date(2026, 12, 30)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write_day(self, day, size=2 * 1024 * 1024, prefix="backup-deepflow-",
                  mtime=None):
        path = os.path.join(self.dir, "%s%s.sql.gz" % (prefix, day.isoformat()))
        with open(path, "wb") as fh:
            fh.truncate(size)
        if mtime is None:
            mtime = time.mktime((day.year, day.month, day.day, 0, 0, 56,
                                 0, 0, -1))
        os.utime(path, (mtime, mtime))
        return path

    def write_days(self, count=7, end=None, **kw):
        end = end or self.today
        return [self.write_day(end - datetime.timedelta(days=i), **kw)
                for i in range(count)]

    def check(self, now=None):
        return server._inspection_mysql_backup_check(
            self.dir, now_ts=self.now if now is None else now)

    def test_valid_daily_7day_backups_is_ok(self):
        self.write_days(7)
        r = self.check()
        self.assertEqual(r["state"], "ok", r)
        self.assertIn("最近 7 天（2026-12-24 ~ 2026-12-30）每日均有 >1MB 主库备份",
                      r["detail"])

    def test_missing_today_is_bad(self):
        self.write_days(7, end=self.today - datetime.timedelta(days=1))
        r = self.check()
        self.assertEqual(r["state"], "bad")
        self.assertEqual(r["missing_dates"], ["2026-12-30"])
        self.assertIn("缺少备份的日期：2026-12-30", r["detail"])

    def test_missing_middle_day_is_bad(self):
        for i in range(7):
            day = self.today - datetime.timedelta(days=i)
            if day == datetime.date(2026, 12, 27):
                continue
            self.write_day(day)
        r = self.check()
        self.assertEqual(r["state"], "bad")
        self.assertEqual(r["missing_dates"], ["2026-12-27"])

    def test_early_morning_grace_checks_previous_7_days(self):
        self.write_days(7, end=self.today - datetime.timedelta(days=1))
        early = time.mktime((2026, 12, 30, 0, 30, 0, 0, 0, -1))
        r = self.check(now=early)
        self.assertEqual(r["state"], "ok", r)
        self.assertIn("2026-12-23 ~ 2026-12-29", r["detail"])

    def test_after_grace_missing_today_is_bad(self):
        self.write_days(7, end=self.today - datetime.timedelta(days=1))
        after = time.mktime((2026, 12, 30, 2, 30, 0, 0, 0, -1))
        r = self.check(now=after)
        self.assertEqual(r["state"], "bad")
        self.assertIn("2026-12-30", r["detail"])

    def test_size_threshold_strictly_greater_than_1mb(self):
        self.write_days(7, size=1024 * 1024)
        r = self.check()
        self.assertEqual(r["state"], "bad")
        self.assertIn("未发现大于 1MB 的主库备份", r["detail"])
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir, exist_ok=True)
        self.write_days(7, size=1024 * 1024 + 1)
        r = self.check()
        self.assertEqual(r["state"], "ok", r)

    def test_only_tiny_files_is_bad(self):
        self.write_days(7, size=20, prefix="backup-0002_deepflow-")
        r = self.check()
        self.assertEqual(r["state"], "bad")
        self.assertIn("未发现大于 1MB 的主库备份", r["detail"])

    def test_mixed_valid_tiny_and_old_valid_reports_hints(self):
        self.write_days(9)
        self.write_days(7, size=20, prefix="backup-0002_deepflow-")
        r = self.check()
        self.assertEqual(r["state"], "ok", r)
        self.assertIn("另有 2 个早于保留窗口", r["detail"])
        self.assertIn("另有 7 个不大于 1MB 的文件", r["detail"])

    def test_old_valid_files_do_not_replace_missing_day(self):
        self.write_days(7)  # Dec24-30
        os.remove(os.path.join(self.dir, "backup-deepflow-2026-12-27.sql.gz"))
        self.write_day(datetime.date(2026, 12, 23))
        r = self.check()
        self.assertEqual(r["state"], "bad")
        self.assertEqual(r["missing_dates"], ["2026-12-27"])
        self.assertIn("2026-12-23", r["detail"])

    def test_main_backup_not_masked_by_secondary(self):
        for i in range(7):
            day = self.today - datetime.timedelta(days=i)
            if day == datetime.date(2026, 12, 29):
                continue
            self.write_day(day)
        # 分库备份即使 >1MB 也不能替代主库缺失
        self.write_day(datetime.date(2026, 12, 29), prefix="backup-0002_deepflow-")
        r = self.check()
        self.assertEqual(r["state"], "bad")
        self.assertEqual(r["missing_dates"], ["2026-12-29"])

    def test_stale_newest_backup_is_bad(self):
        self.write_days(7)
        stale = self.now - 30 * 3600
        for name in os.listdir(self.dir):
            os.utime(os.path.join(self.dir, name), (stale, stale))
        r = self.check()
        self.assertEqual(r["state"], "bad")
        self.assertIn("超过每日备份 26 小时时效", r["detail"])

    def test_old_backup_only_is_bad(self):
        self.write_days(7, end=self.today - datetime.timedelta(days=8))
        r = self.check()
        self.assertEqual(r["state"], "bad")
        self.assertIn("缺少备份的日期", r["detail"])

    def test_missing_directory_is_bad(self):
        missing = os.path.join(self.dir, "not-exist")
        r = server._inspection_mysql_backup_check(missing, now_ts=self.now)
        self.assertEqual(r["state"], "bad")
        self.assertIn("不存在", r["detail"])

    def test_non_directory_path_is_bad(self):
        path = os.path.join(self.dir, "a-file")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("x")
        r = server._inspection_mysql_backup_check(path, now_ts=self.now)
        self.assertEqual(r["state"], "bad")
        self.assertIn("不是目录", r["detail"])

    def test_hidden_files_ignored(self):
        self.write_days(7, prefix=".backup-deepflow-")
        r = self.check()
        self.assertEqual(r["state"], "bad")
        self.assertIn("目录内没有可用备份文件", r["detail"])

    def test_windows_host_reports_unknown_instead_of_bad(self):
        self.write_days(7)
        with mock.patch.object(server.os, "name", "nt"):
            r = server._inspection_mysql_backup_check(self.dir, now_ts=self.now)
        self.assertEqual(r["state"], "unknown")
        self.assertIn("Windows", r["detail"])


@unittest.skipIf(os.name == "nt", "POSIX shell behavior")
class InspectionTimeSyncCommandTests(unittest.TestCase):
    def _run(self, tools):
        """tools: name -> shell body; PATH contains only fake tools + grep."""
        tmp = tempfile.mkdtemp(prefix="df-fake-ntp-")
        try:
            for name, body in tools.items():
                path = os.path.join(tmp, name)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("#!/bin/sh\n" + body + "\n")
                os.chmod(path, 0o755)
            grep = shutil.which("grep")
            if grep:
                os.symlink(grep, os.path.join(tmp, "grep"))
            with mock.patch.dict(os.environ, {"PATH": tmp}):
                return server._local_exec(server.INSPECTION_TIME_SYNC_COMMAND)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_new_systemd_show_yes(self):
        res = self._run({"timedatectl": 'if [ "$1" = show ]; then echo yes; exit 0; fi; exit 1'})
        self.assertTrue(res["ok"], res)
        self.assertIn("timedatectl show", res["stdout"])

    def test_old_systemd_status_fallback(self):
        res = self._run({"timedatectl": (
            'if [ "$1" = show ]; then echo "timedatectl: invalid option -- \'p\'" >&2; exit 1; fi; '
            'echo "      NTP synchronized: yes"; exit 0')})
        self.assertTrue(res["ok"], res)
        self.assertIn("timedatectl status", res["stdout"])

    def test_chronyc_fallback(self):
        res = self._run({"chronyc": 'echo "Leap status     : Normal"'})
        self.assertTrue(res["ok"], res)
        self.assertIn("chronyc tracking", res["stdout"])

    def test_ntpstat_fallback(self):
        res = self._run({"ntpstat": "exit 0"})
        self.assertTrue(res["ok"], res)
        self.assertIn("ntpstat", res["stdout"])

    def test_ntpq_fallback(self):
        res = self._run({"ntpq": 'echo "* 10.0.0.1 2 u 1 64 0 0.1 0.2 0.3"'})
        self.assertTrue(res["ok"], res)
        self.assertIn("ntpq -pn", res["stdout"])

    def test_all_unsynchronized_reports_failure(self):
        res = self._run({
            "timedatectl": 'if [ "$1" = show ]; then echo no; exit 0; fi; echo "NTP synchronized: no"; exit 0',
            "chronyc": 'echo "Leap status : Not synchronised"',
            "ntpstat": "exit 1",
            "ntpq": 'echo " 10.0.0.1 2 u 1 64 0 0.1 0.2 0.3"',
        })
        self.assertFalse(res["ok"])
        self.assertEqual(res["exit_code"], 1)
        self.assertIn("NTP not synchronized", res["stdout"])


class InspectionCheckBehaviorTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="df-mysql-backup-")
        self.now = time.time()
        today = datetime.date.fromtimestamp(self.now)
        for i in range(server.INSPECTION_MYSQL_BACKUP_DAYS):
            day = today - datetime.timedelta(days=i)
            path = os.path.join(
                self.dir, "backup-deepflow-%s.sql.gz" % day.isoformat())
            with open(path, "wb") as fh:
                fh.truncate(2 * 1024 * 1024)
            ts = time.mktime((day.year, day.month, day.day, 0, 0, 56,
                              0, 0, -1))
            os.utime(path, (ts, ts))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _agent(self, **kw):
        base = {
            "host": "agent-a", "ip": "10.0.0.1", "cpu": 5.0, "mem_gb": 1.2,
            "mem_delta_gb": 0.2, "mem_delta_pct": 20.0,
            "mem_recent_avg_gb": 1.2, "mem_prev_avg_gb": 1.0,
            "mem_short_ready": True, "mem_short_grow": False,
            "mem_short_delta_gb": 0.0, "mem_short_pct": 0.0,
            "mem_restarted_3h": False,
            "mem_limit_ratio": 0.5, "cpu_limit_ratio": 0.1,
            "nic_count": 1, "nic_drop_total": 0, "internal_drops": [],
            "internal_drop_count": 0, "restarted": False,
        }
        base.update(kw)
        return base

    def _agent_health(self):
        return {
            "memory": {
                "available": True, "total_gb": 1.2,
                "delta_gb": 0.2, "pct": 20.0,
                "recent_avg_gb": 1.2, "prev_avg_gb": 1.0,
                "top": [{"host": "agent-a", "mem_delta_gb": 0.2,
                         "mem_delta_pct": 20.0}],
                "top_count": 1,
                "comparison": {"ready": True, "min_buckets": 12,
                               "recent_points": 24, "prev_points": 24},
            },
            "restarts": {"available": False},
            "kernels": {"available": False},
            "drops": {
                "nic_available": True, "nic_agents": [], "nic_agent_count": 0,
                "internal": [{"group": "agent",
                              "name": "dispatcher.metrics.kernel_drops",
                              "value": 10, "hosts": 1}],
                "internal_count": 1,
            },
            "circuit_breakers": {"available": True, "agents": [],
                                 "count": 0, "mem_limit_count": 0},
        }

    def _build(self, alerts=None, agent_health=None, agents=None):
        alerts = alerts or {"server": [], "agent": [
            {"name": "dispatcher.metrics.kernel_drops", "value": 10,
             "nonzero": True, "hosts": 1}]}
        agents = agents if agents is not None else [self._agent()]
        ah = agent_health if agent_health is not None else self._agent_health()
        raw = _raw_empty()
        return server._build_env_inspection(
            [], agents, alerts,
            raw, raw, raw, raw, raw, raw, raw, raw, raw, ah, raw,
            include_checks=True)

    def test_mysql_check_uses_local_directory(self):
        with mock.patch.object(server, "INSPECTION_MYSQL_BACKUP_DIR", self.dir):
            ins = self._build()
        mysql = [c for c in ins["checks"]
                 if c["name"] == "MySQL数据库备份是否正常"][0]
        self.assertEqual(mysql["method"], "local")
        self.assertEqual(mysql["state"], "ok")
        self.assertIn("每日均有 >1MB 主库备份", mysql["detail"])
        self.assertEqual(len(ins["checks"]), 24)

    def test_data_loss_and_alert_metrics_are_warn(self):
        with mock.patch.object(server, "INSPECTION_MYSQL_BACKUP_DIR", self.dir):
            ins = self._build()
        by_name = {c["name"]: c for c in ins["checks"]}
        self.assertEqual(by_name["数据丢包"]["state"], "warn")
        self.assertEqual(by_name["告警指标"]["state"], "warn")
        self.assertEqual(by_name["采集丢包"]["state"], "ok")

    def test_memory_growth_detail_uses_day_over_day_window(self):
        with mock.patch.object(server, "INSPECTION_MYSQL_BACKUP_DIR", self.dir):
            ins = self._build()
        mem = [c for c in ins["checks"] if c["name"] == "采集器内存增长"][0]
        self.assertEqual(mem["state"], "warn")
        self.assertIn("最近 24h 均值 1.20GB 较前 24h 均值 1.00GB", mem["detail"])
        self.assertIn("日环比", mem["detail"])
        self.assertNotIn("窗口增长", mem["detail"])

    def test_memory_growth_notes_48h_restarts(self):
        agents = [self._agent(mem_restarted_48h=True)]
        with mock.patch.object(server, "INSPECTION_MYSQL_BACKUP_DIR", self.dir):
            ins = self._build(agents=agents)
        mem = [c for c in ins["checks"] if c["name"] == "采集器内存增长"][0]
        self.assertEqual(mem["state"], "warn")
        self.assertIn("近 48h 内有重启 1 个（agent-a）", mem["detail"])
        self.assertIn("均值可能被拉低", mem["detail"])

    def test_memory_growth_unknown_when_samples_insufficient(self):
        ah = self._agent_health()
        ah["memory"].update({
            "delta_gb": None, "pct": None, "recent_avg_gb": None,
            "prev_avg_gb": None, "top": [], "top_count": 0,
            "comparison": {"ready": False, "min_buckets": 12,
                           "recent_points": 3, "prev_points": 0},
        })
        agents = [self._agent(mem_delta_gb=None, mem_delta_pct=None,
                              mem_recent_avg_gb=None, mem_prev_avg_gb=None)]
        with mock.patch.object(server, "INSPECTION_MYSQL_BACKUP_DIR", self.dir):
            ins = self._build(agent_health=ah, agents=agents)
        mem = [c for c in ins["checks"] if c["name"] == "采集器内存增长"][0]
        self.assertEqual(mem["state"], "unknown")
        self.assertIn("样本不足", mem["detail"])
        self.assertIn("至少各需 12 桶", mem["detail"])

    def test_memory_short_growth_marks_bad(self):
        agents = [self._agent(
            mem_delta_gb=0.0, mem_delta_pct=0.0,
            mem_short_grow=True, mem_short_ready=True,
            mem_short_delta_gb=0.03, mem_short_pct=2.5)]
        with mock.patch.object(server, "INSPECTION_MYSQL_BACKUP_DIR", self.dir):
            ins = self._build(agents=agents)
        mem = [c for c in ins["checks"] if c["name"] == "采集器内存增长"][0]
        self.assertEqual(mem["state"], "bad")
        self.assertIn("近 3 小时连续增长", mem["detail"])
        self.assertIn("agent-a", mem["detail"])

    def test_memory_short_missing_all_is_unknown(self):
        agents = [self._agent(
            mem_delta_gb=0.0, mem_delta_pct=0.0, mem_short_ready=False)]
        with mock.patch.object(server, "INSPECTION_MYSQL_BACKUP_DIR", self.dir):
            ins = self._build(agents=agents)
        mem = [c for c in ins["checks"] if c["name"] == "采集器内存增长"][0]
        self.assertEqual(mem["state"], "unknown")
        self.assertIn("近 3 小时样本不足", mem["detail"])

    def test_memory_short_partial_missing_does_not_hide_available_data(self):
        agents = [
            self._agent(),
            self._agent(host="agent-b", ip="10.0.0.2",
                        mem_delta_gb=0.0, mem_delta_pct=0.0,
                        mem_short_ready=False),
        ]
        ah = self._agent_health()
        ah["memory"]["comparison"]["agents_partial"] = 0
        with mock.patch.object(server, "INSPECTION_MYSQL_BACKUP_DIR", self.dir):
            ins = self._build(agents=agents, agent_health=ah)
        mem = [c for c in ins["checks"] if c["name"] == "采集器内存增长"][0]
        # agent-a 的日环比增长仍触发提醒，短时未知只作为说明。
        self.assertEqual(mem["state"], "warn")
        self.assertIn("无法判断 1 个", mem["detail"])
        self.assertIn("agent-b", mem["detail"])

    def test_time_sync_still_mapped_from_server_command(self):
        checks = [
            {"kind": "系统", "name": "时间同步", "state": "manual",
             "detail": "平台不采集", "action": "", "method": "manual"},
            {"kind": "系统", "name": "MySQL数据库备份是否正常", "state": "ok",
             "detail": "本机有效备份", "action": "", "method": "local"},
        ]
        server_res = {"hosts": [{
            "host": "10.0.0.9", "status": "ok", "error": "",
            "commands": [
                {"name": "时间同步", "command": "ts", "ok": True,
                 "exit_code": 0, "stdout": "NTP synchronized: yes", "stderr": ""},
                {"name": "MySQL 备份", "command": "mysql", "ok": True,
                 "exit_code": 0, "stdout": "ok", "stderr": ""},
            ],
        }]}
        out = server._inspection_apply_server_checks(checks, server_res)
        self.assertEqual(out[0]["state"], "ok")
        self.assertEqual(out[0]["method"], "ssh")
        # MySQL 已固定本机检查，不再被全局同名服务器命令覆盖。
        self.assertEqual(out[1]["state"], "ok")
        self.assertEqual(out[1]["method"], "local")
        self.assertEqual(out[1]["detail"], "本机有效备份")
        # 旧记录的检查方式仍按历史口径推断。
        self.assertEqual(server._inspection_infer_method(
            "MySQL数据库备份是否正常", server_res), "ssh")
        self.assertEqual(server._inspection_infer_method(
            "MySQL数据库备份是否正常", {"hosts": []}), "manual")

    def test_server_command_failure_detail_includes_output(self):
        checks = [{"kind": "系统", "name": "时间同步", "state": "manual",
                   "detail": "平台不采集", "action": "", "method": "manual"}]
        server_res = {"hosts": [{
            "host": "10.0.0.9", "status": "bad", "error": "",
            "commands": [{
                "name": "时间同步", "command": "ts", "ok": False,
                "exit_code": 1, "stdout": "",
                "stderr": "NTP not synchronized (timedatectl/chronyc/ntpd 未确认)",
            }],
        }]}
        out = server._inspection_apply_server_checks(checks, server_res)
        self.assertEqual(out[0]["state"], "bad")
        self.assertIn("退出码 1", out[0]["detail"])
        self.assertIn("NTP not synchronized", out[0]["detail"])


class MemoryDayOverDayTests(unittest.TestCase):
    def test_day_compare_splits_recent_and_previous_24h(self):
        end_h = 1798606800  # 整点（3600 的倍数）
        raw_end = end_h + 123
        pts = []
        for i in range(48):
            toi = end_h - 48 * 3600 + i * 3600
            val = 100.0 if i < 24 else 120.0
            pts.append((toi, val))
        # 端点桶 / 未完成小时桶（toi == end_h）不应计入任何一段
        pts.append((end_h, 0.0001))
        out = server._ev_mem_day_compare(pts, raw_end)
        self.assertEqual(out["recent_n"], 24)
        self.assertEqual(out["prev_n"], 24)
        self.assertEqual(out["recent_avg"], 120.0)
        self.assertEqual(out["prev_avg"], 100.0)
        self.assertEqual(out["delta"], 20.0)
        self.assertAlmostEqual(out["pct"], 20.0)
        self.assertTrue(out["ready"])
        self.assertEqual(out["end"], end_h)
        self.assertEqual(out["raw_end"], raw_end)

    def test_day_compare_missing_window_does_not_fake_growth(self):
        end_h = 1798606800
        pts = [(end_h - i * 3600, 100.0) for i in range(1, 24)]
        out = server._ev_mem_day_compare(pts, end_h + 123)
        self.assertEqual(out["recent_n"], 23)
        self.assertEqual(out["prev_n"], 0)
        self.assertIsNone(out["delta"])
        self.assertIsNone(out["pct"])
        self.assertFalse(out["ready"])

    def test_day_compare_requires_min_buckets_in_both_windows(self):
        end_h = 1798606800
        pts = []
        for i in range(48):
            toi = end_h - 48 * 3600 + i * 3600
            pts.append((toi, 100.0))
        # 前 24h 只有 6 桶（不足 12），不应计算日环比
        sparse = pts[:6] + pts[30:]
        out = server._ev_mem_day_compare(sparse, end_h)
        self.assertEqual(out["recent_n"], 18)
        self.assertEqual(out["prev_n"], 6)
        self.assertIsNone(out["delta"])
        self.assertFalse(out["ready"])

    def test_ev_mem_points_sorted_and_filters_zero(self):
        pts = server._ev_mem_points([
            {"toi": 300, "c": 30}, {"toi": 100, "c": 10},
            {"toi": 200, "c": 0}, {"toi": 400},
        ])
        self.assertEqual(pts, [(100, 10.0), (300, 30.0)])

    def test_agent_health_memory_uses_day_compare(self):
        end_h = 1798606800
        total_series = []
        for i in range(48):
            toi = end_h - 48 * 3600 + i * 3600
            gb = 1.5 if i < 24 else 1.6
            total_series.append({"t": toi * 1000, "gb": gb})
        agents = [
            {"host": "a", "ip": "1", "mem_gb": 1.2, "mem_delta_gb": 0.2,
             "mem_delta_pct": 20.0, "mem_recent_avg_gb": 1.2,
             "mem_prev_avg_gb": 1.0, "_mem_series": [1.0, 1.2]},
            {"host": "b", "ip": "2", "mem_gb": 0.4, "mem_delta_gb": -0.1,
             "mem_delta_pct": -20.0, "mem_recent_avg_gb": 0.4,
             "mem_prev_avg_gb": 0.5, "_mem_series": [0.5, 0.4]},
        ]
        ah = server._build_agent_health(agents, [], [], total_series,
                                        memory_end=end_h + 123)
        memory = ah["memory"]
        self.assertEqual(memory["delta_gb"], 0.1)
        self.assertAlmostEqual(memory["pct"], 6.7, places=1)
        self.assertEqual(memory["recent_avg_gb"], 1.6)
        self.assertEqual(memory["prev_avg_gb"], 1.5)
        self.assertEqual(memory["total_gb"], 1.6)
        self.assertEqual(memory["top_count"], 1)
        self.assertEqual(memory["comparison"]["basis"], "last_24h_vs_prev_24h")
        self.assertTrue(memory["comparison"]["ready"])
        self.assertEqual(memory["comparison"]["end"], end_h)
        self.assertEqual(memory["comparison"]["recent_points"], 24)
        self.assertEqual(memory["comparison"]["prev_points"], 24)
        self.assertEqual(memory["top"][0]["host"], "a")

    def test_build_env_overview_queries_fixed_48h_memory_window(self):
        end_h = 1798606800
        end = end_h + 123  # 非整点 end：应锚定到最近完整小时 end_h
        start = end - 3600
        calls = []

        def fake_ev_top(env, db, table, metric, group, top="50", where=None,
                        start=None, end=None, interval=60,
                        include_history=True):
            calls.append({"metric": metric, "start": start, "end": end,
                          "interval": interval,
                          "include_history": include_history})
            if table == "deepflow_agent_dispatcher" and "kernel_drops" in metric:
                return [{"tag.host": "agent-a", "c": 3.0,
                         "HISTORY": [{"toi": end, "c": 3.0}]}]
            if table != "deepflow_agent_monitor":
                return []
            if metric == "Avg(`metrics.memory`)" and include_history:
                rows = []
                for host, ip, prev_b, recent_b in (
                        ("a", "10.0.0.1", 1.0, 1.2),
                        ("b", "10.0.0.2", 0.5, 0.4)):
                    hist = []
                    for i in range(49):
                        toi = end_h - 48 * 3600 + i * 3600
                        if i == 48:
                            val = 0.0001 * (1024 ** 3)  # 端点 / 未完成桶，应忽略
                        else:
                            val = (recent_b if i >= 24 else prev_b) * (1024 ** 3)
                        hist.append({"toi": toi, "c": val})
                    rows.append({"tag.host": host, "tag.ip": ip,
                                 "HISTORY": hist})
                return rows
            if metric == "Max(`metrics.memory`)" and include_history:
                rows = []
                for host, ip, value_gb in (
                        ("a", "10.0.0.1", 1.2),
                        ("b", "10.0.0.2", 0.4)):
                    hist = []
                    for i in range(3):
                        hist.append({
                            "toi": end_h - (3 - i) * 3600,
                            "c": value_gb * (1024 ** 3),
                        })
                    # 未完成小时桶应被过滤掉。
                    hist.append({"toi": end_h,
                                 "c": 0.0001 * (1024 ** 3)})
                    rows.append({"tag.host": host, "tag.ip": ip,
                                 "HISTORY": hist})
                return rows
            if metric == "Last(`metrics.memory`)":
                return [
                    {"tag.host": "a", "tag.ip": "10.0.0.1",
                     "c": 1.2 * (1024 ** 3)},
                    {"tag.host": "b", "tag.ip": "10.0.0.2",
                     "c": 0.4 * (1024 ** 3)},
                ]
            return []

        def fake_env_request(env, path, body=None):
            if path == "/api/statistics/v1/stats/querier/Top":
                return {"OPT_STATUS": "SUCCESS", "DATA": [{"c": 1}]}
            return {"OPT_STATUS": "SUCCESS", "DATA": []}

        mysql_dir = tempfile.mkdtemp(prefix="df-mysql-backup-")
        after = {}
        try:
            today = datetime.date.today()
            for i in range(server.INSPECTION_MYSQL_BACKUP_DAYS):
                day = today - datetime.timedelta(days=i)
                path = os.path.join(
                    mysql_dir, "backup-deepflow-%s.sql.gz" % day.isoformat())
                with open(path, "wb") as fh:
                    fh.truncate(2 * 1024 * 1024)
                ts = time.mktime((day.year, day.month, day.day, 0, 0, 56,
                                  0, 0, -1))
                os.utime(path, (ts, ts))
            with mock.patch.object(server, "_ev_top", side_effect=fake_ev_top), \
                    mock.patch.object(server, "_ev_top_multi", return_value=[]), \
                    mock.patch.object(server, "env_request", side_effect=fake_env_request), \
                    mock.patch.object(server, "INSPECTION_MYSQL_BACKUP_DIR", mysql_dir):
                out = server.build_env_overview(
                    {"id": "demo", "name": "demo", "host": "demo.invalid",
                     "scheme": "https", "port": "", "authType": "apikey",
                     "apiKey": "x"},
                    60, start_ts=start, end_ts=end, include_checks=True)
                after = out
        finally:
            shutil.rmtree(mysql_dir, ignore_errors=True)

        mem_calls = [c for c in calls
                     if c["metric"] == "Avg(`metrics.memory`)"]
        self.assertEqual(len(mem_calls), 1)
        self.assertEqual(mem_calls[0]["start"], end_h - 49 * 3600)
        self.assertEqual(mem_calls[0]["end"], end_h)
        self.assertEqual(mem_calls[0]["interval"], 3600)
        self.assertTrue(mem_calls[0]["include_history"])
        short_calls = [c for c in calls
                       if c["metric"] == "Max(`metrics.memory`)"]
        self.assertEqual(len(short_calls), 1)
        self.assertEqual(short_calls[0]["start"], end_h - 3 * 3600)
        self.assertEqual(short_calls[0]["end"], end_h)
        self.assertEqual(short_calls[0]["interval"], 3600)
        self.assertTrue(short_calls[0]["include_history"])

        agents = {a["host"]: a for a in after["agents"]}
        self.assertEqual(agents["a"]["mem_delta_gb"], 0.2)
        self.assertEqual(agents["a"]["mem_delta_pct"], 20.0)
        self.assertEqual(agents["b"]["mem_delta_gb"], -0.1)
        self.assertEqual(agents["a"]["mem_recent_avg_gb"], 1.2)
        self.assertEqual(agents["a"]["mem_prev_avg_gb"], 1.0)
        self.assertTrue(agents["a"]["mem_short_ready"])
        self.assertFalse(agents["a"]["mem_short_grow"])
        self.assertEqual(agents["a"]["mem_short_delta_gb"], 0.0)
        self.assertEqual(agents["a"]["mem_short_pct"], 0.0)
        self.assertTrue(agents["b"]["mem_short_ready"])

        memory = after["inspection"]["agent_health"]["memory"]
        self.assertEqual(memory["delta_gb"], 0.1)
        self.assertEqual(memory["recent_avg_gb"], 1.6)
        self.assertEqual(memory["prev_avg_gb"], 1.5)
        self.assertEqual(memory["comparison"]["basis"],
                         "last_24h_vs_prev_24h")
        self.assertTrue(memory["comparison"]["ready"])
        self.assertEqual(memory["comparison"]["end"], end_h)
        self.assertEqual(memory["comparison"]["agents_compared"], 2)
        self.assertEqual(memory["comparison"]["agents_partial"], 0)

        checks = {c["name"]: c for c in after["inspection"]["checks"]}
        self.assertEqual(checks["MySQL数据库备份是否正常"]["method"], "local")
        self.assertEqual(checks["MySQL数据库备份是否正常"]["state"], "ok")
        mem_chk = checks["采集器内存增长"]
        self.assertIn("最近 24h 均值", mem_chk["detail"])
        self.assertEqual(mem_chk["state"], "warn")
        self.assertEqual(checks["数据丢包"]["state"], "warn")
        self.assertEqual(checks["告警指标"]["state"], "warn")

        findings = after.get("findings") or []
        loss_find = [f for f in findings if "数据丢包" in f.get("text", "")]
        alert_find = [f for f in findings if "告警指标" in f.get("text", "")]
        self.assertTrue(loss_find)
        self.assertTrue(alert_find)
        self.assertTrue(all(f.get("level") == "warn"
                            for f in loss_find + alert_find))


class MemoryShortWindowTests(unittest.TestCase):
    MIB = 1024 * 1024

    def _points(self, vals, end_h):
        m = self.MIB
        return [(end_h - (len(vals) - i) * 3600, v * m)
                for i, v in enumerate(vals)]

    def test_short_compare_requires_three_rising_hours_and_min_increase(self):
        end_h = 1798606800
        pts = self._points([1000, 1005, 1012], end_h)
        out = server._ev_mem_short_compare(pts, end_h + 123)
        self.assertTrue(out["ready"])
        self.assertTrue(out["grow"])
        self.assertEqual(out["delta"], 12 * self.MIB)
        self.assertAlmostEqual(out["pct"], 1.2)
        self.assertEqual(out["threshold"], 10 * self.MIB)
        self.assertEqual(len(out["values"]), 3)

    def test_short_compare_rejects_flat_and_missing_hours(self):
        end_h = 1798606800
        flat = self._points([1000, 1005, 1005], end_h)
        out = server._ev_mem_short_compare(flat, end_h)
        self.assertTrue(out["ready"])
        self.assertFalse(out["grow"])
        missing = self._points([1000, 1005], end_h)
        out = server._ev_mem_short_compare(missing, end_h)
        self.assertFalse(out["ready"])
        self.assertFalse(out["grow"])
        self.assertEqual(out["missing"], 1)
        self.assertIsNone(out["delta"])

    def test_short_compare_large_baseline_uses_percent_threshold(self):
        end_h = 1798606800
        # 4GiB 起点的 1% 是 40MiB，高于固定的 10MiB。
        below = self._points([4000, 4010, 4030], end_h)
        out = server._ev_mem_short_compare(below, end_h)
        self.assertTrue(out["ready"])
        self.assertFalse(out["grow"])
        above = self._points([4000, 4010, 4040], end_h)
        out = server._ev_mem_short_compare(above, end_h)
        self.assertTrue(out["ready"])
        self.assertTrue(out["grow"])
        self.assertEqual(out["threshold"], 40 * self.MIB)

    def test_short_compare_ignores_current_endpoint_bucket(self):
        end_h = 1798606800
        pts = self._points([1000, 1005, 1012], end_h)
        pts.append((end_h, 1))
        out = server._ev_mem_short_compare(pts, end_h + 123)
        self.assertTrue(out["ready"])
        self.assertTrue(out["grow"])
        self.assertEqual(out["values"][-1], 1012 * self.MIB)

    def test_restart_within_three_hours_suppresses_short_growth(self):
        end_h = 1798606800
        end = end_h + 123
        calls = []

        def fake_ev_top(env, db, table, metric, group, top="50", where=None,
                        start=None, end=None, interval=60,
                        include_history=True):
            calls.append(metric)
            if table != "deepflow_agent_monitor":
                return []
            if metric == "Max(`metrics.memory`)" and include_history:
                hist = []
                for i, val in enumerate((100, 110, 120)):
                    hist.append({"toi": end_h - (3 - i) * 3600,
                                 "c": val * (1024 ** 2)})
                return [{"tag.host": "a", "tag.ip": "10.0.0.1",
                         "HISTORY": hist}]
            return []

        def fake_ev_top_multi(env, db, table, metrics, group, top="60",
                              where=None, start=None, end=None, interval=60,
                              include_history=False):
            if (table == "deepflow_agent_monitor" and metrics
                    and metrics[0].startswith(
                        "Max(`metrics.max_memory_ratio`)")):
                return [{
                    "tag.host": "a", "tag.ip": "10.0.0.1",
                    "c": 0.5, "c2": 0.1, "c3": 0.0, "c5": 0.0,
                    "c6": 1, "c8": int((end_h - 1.5 * 3600) * 1000),
                    "c10": 0.0,
                }]
            return []

        def fake_env_request(env, path, body=None):
            return {"OPT_STATUS": "SUCCESS", "DATA": []}

        tmp = tempfile.mkdtemp(prefix="df-mysql-empty-")
        try:
            with mock.patch.object(server, "_ev_top", side_effect=fake_ev_top), \
                    mock.patch.object(server, "_ev_top_multi",
                                      side_effect=fake_ev_top_multi), \
                    mock.patch.object(server, "env_request",
                                      side_effect=fake_env_request), \
                    mock.patch.object(server, "INSPECTION_MYSQL_BACKUP_DIR",
                                      tmp):
                out = server.build_env_overview(
                    {"id": "demo", "name": "demo", "host": "demo.invalid",
                     "scheme": "https", "port": "", "authType": "apikey",
                     "apiKey": "x"},
                    60, start_ts=end - 3600, end_ts=end,
                    include_checks=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertIn("Max(`metrics.memory`)", calls)
        agents = {a["host"]: a for a in out["agents"]}
        self.assertTrue(agents["a"]["mem_restarted_3h"])
        self.assertFalse(agents["a"]["mem_short_ready"])
        self.assertFalse(agents["a"]["mem_short_grow"])


class InspectionReportTests(unittest.TestCase):
    def test_report_renders_local_method_warn_state_and_new_footnotes(self):
        from report_render import render_inspection_html
        run = {
            "id": "run_test", "env_id": "demo", "env_name": "Demo",
            "version": "0.403", "generated_at": 1798610000000,
            "trigger": "manual", "minutes": 60,
            "window": {"start": 1798606400000, "end": 1798610000000},
            "summary": {"counts": {"ok": 1, "warn": 1, "bad": 0},
                        "conclusion": {"level": "warn", "text": "提醒"}},
            "checks": [
                {"kind": "系统", "name": "MySQL数据库备份是否正常",
                 "state": "ok", "method": "local",
                 "detail": "本机最近 7 天每日均有 >1MB 主库备份。", "action": ""},
                {"kind": "监控", "name": "数据丢包", "state": "warn",
                 "method": "api", "detail": "提醒级别", "action": ""},
            ],
            "server": {"enabled": True, "attempted": True, "reason": "",
                       "hosts": [{
                           "host": "10.0.0.1", "status": "bad", "error": "",
                           "user": "root", "port": 22,
                           "commands": [
                               {"name": "时间同步", "command": "ts", "ok": True,
                                "exit_code": 0, "stdout": "OK", "stderr": ""},
                               {"name": "根分区使用率", "command": "df",
                                "ok": False, "exit_code": 1, "stdout": "95%",
                                "stderr": ""},
                           ],
                       }], "ok_hosts": 0, "failed_hosts": 1,
                       "skipped_hosts": 0},
        }
        html = render_inspection_html(run)
        self.assertIn("本机检查", html)
        self.assertIn("本机检查（Dashboard 运行节点，不走 SSH）", html)
        self.assertIn("提醒", html)
        self.assertIn("/usr/local/deepflow/mysql/", html)
        self.assertIn("每日备份、保留最近 7 天", html)
        self.assertIn("主库备份每份需大于 1MB", html)
        self.assertIn("数据丢包、告警指标为提醒级别", html)
        self.assertIn("最近 24 小时均值较前 24 小时均值", html)
        self.assertIn("检查未通过", html)
        self.assertIn("系统负载 / 磁盘使用率以巡检明细对应项", html)
        self.assertIn("平台运行环境扩展项", html)


class InspectionUiTextTests(unittest.TestCase):
    def test_inspection_page_local_checks_and_failure_labels(self):
        with open(os.path.join(ROOT, "static", "inspection.html"),
                  encoding="utf-8") as fh:
            html = fh.read()
        for snippet in (
                "本机检查（Dashboard 运行节点，不走 SSH）",
                "检查未通过",
                "系统负载由上方巡检明细",
                "结果见本卡片「本机检查」区",
                "不再默认在服务器命令中瞬时检查 load1"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)
        self.assertNotIn("台命令失败", html)

    def test_manual_run_uses_settings_window_and_range_filters_history(self):
        with open(os.path.join(ROOT, "static", "inspection.html"),
                  encoding="utf-8") as fh:
            html = fh.read()
        for snippet in (
                "按当前环境和巡检数据窗口立即巡检",
                "巡检数据窗口同时用于定时巡检与「立即巡检」",
                "const winMinutes = Math.max(1, Number((state.insConfig || {}).window_minutes || 60));",
                "const body = { env: envId, minutes: winMinutes };",
                "function viewRange()",
                "function historyInRange(history)",
                "refreshForViewRange()",
                "筛选查看巡检历史 / 结果的时间范围",
                "所选时间范围内暂无巡检记录",
                "范围内 ${visible.length} 条",
                "点击右上角「立即巡检」按当前环境和巡检数据窗口生成一次巡检"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)
        self.assertNotIn("body.start = Math.floor(state.custom.start / 1000)", html)

    def test_inspection_result_summary_and_compact_rows(self):
        with open(os.path.join(ROOT, "static", "inspection.html"),
                  encoding="utf-8") as fh:
            html = fh.read()
        for snippet in (
                "巡检结论",
                "ev-summary",
                "ev-sum-chip",
                "function insBrief(",
                "function insHeadline(",
                "function insPriorityText(",
                "ev-check-toggle",
                'data-more aria-expanded="false"',
                '<div class="ev-check-body" hidden>',
                'id="insServerCard"',
                'class="ev-evidence"',
                "function evidenceShouldOpen(",
                "function evidenceSummaryTxt(",
                "执行证据"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)
        self.assertNotIn("ev-ov-card result", html)
        self.assertNotIn('id="insConclusion"><span class="txt"', html)

    def test_inspection_defaults_to_all_and_switch_hint(self):
        with open(os.path.join(ROOT, "static", "inspection.html"),
                  encoding="utf-8") as fh:
            html = fh.read()
        for snippet in (
                "点击状态数字切换下方明细",
                'class="ev-summary-chips-hint"',
                "默认显示全部；点击上方状态数字筛选",
                'state.insFilter = "all";'):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)
        self.assertNotIn('insIssueCount(c) ? "issues" : "all"', html)

    def test_inspection_threshold_settings_ui(self):
        with open(os.path.join(ROOT, "static", "inspection.html"),
                  encoding="utf-8") as fh:
            html = fh.read()
        for snippet in (
                'id="setTabThresholds"',
                'id="setThresholdsPane"',
                'id="insThresholdList"',
                'id="insThresholdResetBtn"',
                "阈值设置",
                "function renderThresholdSettings(",
                "function collectCheckThresholds(",
                "function refreshThresholdRow(",
                "function resetThresholdRow(",
                "data-thr-key",
                "data-thr-reset",
                "check_thresholds: thrs.thresholds",
                'thresholds: "setThresholdsPane"'):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)


class InspectionExpansionInternalTests(unittest.TestCase):
    def _build(self, servers=None, agents=None, vtaps=None, resource_rows=None):
        raw = _raw_empty()
        vt = ({"DATA": vtaps or []}, None)
        with mock.patch.object(
                server, "_inspection_mysql_backup_check",
                return_value={"state": "ok", "detail": "mock", "action": ""}):
            return server._build_env_inspection(
                servers or [], agents or [], {"server": [], "agent": []},
                raw, raw, vt, raw, raw, raw, raw, raw, raw, None, raw,
                include_checks=True, resource_rows=resource_rows)

    def test_internal_builder_adds_new_checks_and_orders_by_check_items(self):
        ins = self._build(
            servers=[{"host": "n1", "host_mem_avail_pct": 45.0}],
            agents=[{"host": "agent-a", "ip": "10.0.0.1",
                     "free_disk_pct": 50.0, "load15_ratio": 0.2,
                     "sys_avail_pct": 50.0, "exceptions": []}],
            vtaps=[{"NAME": "agent-a", "STATE": 1}])
        names = [c["name"] for c in ins["checks"]]
        self.assertEqual(len(ins["checks"]), 24)
        for name in ("主机可用内存", "采集器主机资源", "资源采集覆盖",
                     "采集器监控覆盖", "采集器异常状态"):
            self.assertIn(name, names)
        ordered = server._inspection_sort_checks(ins["checks"])
        want = [name for _, name in server.INSPECTION_CHECK_ITEMS
                if name in {c["name"] for c in ins["checks"]}]
        self.assertEqual([c["name"] for c in ordered], want)

    def test_host_memory_thresholds(self):
        self.assertEqual(server._inspection_host_memory_check(
            [{"host": "a", "host_mem_avail_pct": 8}])[0], "bad")
        self.assertEqual(server._inspection_host_memory_check(
            [{"host": "a", "host_mem_avail_pct": 15}])[0], "warn")
        self.assertEqual(server._inspection_host_memory_check(
            [{"host": "a", "host_mem_avail_pct": 40}])[0], "ok")
        self.assertEqual(server._inspection_host_memory_check(
            [{"host": "a"}])[0], "unknown")
        st, detail, _ = server._inspection_host_memory_check(
            [{"host": "a", "host_mem_avail_pct": 40}, {"host": "b"}])
        self.assertEqual(st, "ok")
        self.assertIn("缺少", detail)

    def test_collector_host_resources(self):
        self.assertEqual(server._inspection_agent_host_resources_check(
            [{"host": "a", "free_disk_pct": 5, "load15_ratio": 0.2,
              "sys_avail_pct": 50}])[0], "bad")
        self.assertEqual(server._inspection_agent_host_resources_check(
            [{"host": "a", "free_disk_pct": 50, "load15_ratio": 0.6,
              "sys_avail_pct": 50}])[0], "warn")
        self.assertEqual(server._inspection_agent_host_resources_check(
            [{"host": "a", "free_disk_pct": 50, "load15_ratio": 0.2,
              "sys_avail_pct": 50}])[0], "ok")
        self.assertEqual(server._inspection_agent_host_resources_check(
            [{"host": "a"}])[0], "unknown")

    def test_collector_monitor_coverage(self):
        vt = [{"NAME": "agent-a", "STATE": 1, "POD_IP": "10.0.0.1"}]
        ag = [{"host": "agent-a", "ip": "10.0.0.1"}]
        self.assertEqual(
            server._inspection_agent_monitor_coverage_check(vt, ag)[0], "ok")
        st, detail, _ = server._inspection_agent_monitor_coverage_check(
            [{"NAME": "agent-b", "STATE": 1}], ag)
        self.assertEqual(st, "warn")
        self.assertIn("agent-b", detail)
        self.assertEqual(
            server._inspection_agent_monitor_coverage_check([], ag)[0],
            "unknown")

    def test_collector_exception_bits(self):
        vt = [{"NAME": "agent-a", "STATE": 1}]
        st, detail, _ = server._inspection_agent_exception_check(
            vt, [{"host": "agent-a", "exceptions": [4096]}])
        self.assertEqual(st, "warn")
        self.assertIn("策略数过多", detail)
        self.assertEqual(server._inspection_agent_exception_check(
            vt, [{"host": "agent-a", "exceptions": [8, 8388608]}])[0], "ok")
        self.assertEqual(server._inspection_agent_exception_check(
            [], [{"host": "agent-a"}])[0], "unknown")

    def test_resource_coverage(self):
        def rows(items):
            return ({"DATA": items}, None)
        empty = rows([])
        base = {
            "vms": rows([{"VTAP_LCUUID": "x", "VTAP_STATE": 1}]),
            "hosts": empty,
            "pods": rows([{"VTAP_LCUUID": "a", "VTAP_STATE": 1},
                          {"VTAP_LCUUID": "b", "VTAP_STATE": 1}]),
            "pod_nodes": rows([{"VTAP_LCUUID": "n", "VTAP_STATE": 1}]),
        }
        st, detail, _ = server._inspection_resource_coverage_check(base)
        self.assertEqual(st, "ok")
        self.assertIn("Pod 2/2", detail)
        lost = dict(base)
        lost["pods"] = rows([{"VTAP_LCUUID": "a", "VTAP_STATE": 0},
                             {"VTAP_LCUUID": "b", "VTAP_STATE": 1}])
        self.assertEqual(
            server._inspection_resource_coverage_check(lost)[0], "warn")
        err = dict(base)
        err["pods"] = (None, "boom")
        st, detail, _ = server._inspection_resource_coverage_check(err)
        self.assertEqual(st, "unknown")
        self.assertIn("boom", detail)
        all_empty = {"vms": empty, "hosts": empty, "pods": empty,
                     "pod_nodes": empty}
        self.assertEqual(
            server._inspection_resource_coverage_check(all_empty)[0], "na")
        no_pods = dict(base)
        no_pods["pods"] = rows([{"VTAP_LCUUID": "", "VTAP_STATE": 0}])
        self.assertEqual(
            server._inspection_resource_coverage_check(no_pods)[0], "warn")

    def test_all_na_summary_not_ok(self):
        out = server._inspection_summary([{"state": "na"}, {"state": "na"}])
        self.assertEqual(out["conclusion"]["level"], "manual")
        self.assertIn("不适用", out["conclusion"]["text"])


class InspectionExpansionExternalTests(unittest.TestCase):
    ENV = {"id": "demo", "name": "demo"}

    def _fake_admin(self, exp_rows=None, que_rows=None, qry_rows=None):
        def fn(env, table, metrics, group, top="20", where=None, start=None,
               end=None, interval=60, include_history=True, db="deepflow_admin"):
            if table == "deepflow_server_ingester_exporter":
                return exp_rows or []
            if table == "deepflow_server_ingester_queue":
                return que_rows or []
            if table == "deepflow_server_querier_querier_count":
                return qry_rows or []
            return []
        return fn

    def test_npb_health_states(self):
        base = {"summary": {"policy_total": 3, "policy_enabled": 2,
                            "policy_valid": 2, "policy_distribute": 2,
                            "tunnel_total": 2, "tunnel_referenced": 2,
                            "issue_counts": {"invalid": 0, "tunnel_missing": 0,
                                             "no_traffic": 1, "dropped_to_zero": 0},
                            "unknown_packets": 0, "unknown_bytes": 0,
                            "matched_agent_packets": 10, "matched_agent_active": 1,
                            "sender_packets": 10},
                "config_issues": [], "no_traffic": [{"name": "p1"}],
                "dropped_to_zero": [], "metric_errors": {},
                "resource_errors": {}}
        with mock.patch.object(server, "build_npb_overview", return_value=base):
            c = server._inspection_npb_health_check(self.ENV, 60)
        self.assertEqual(c["state"], "warn")
        self.assertIn("持续无流量", c["detail"])
        bad = dict(base)
        bad["summary"] = dict(base["summary"])
        bad["summary"]["issue_counts"] = dict(base["summary"]["issue_counts"])
        bad["summary"]["issue_counts"]["invalid"] = 1
        bad["config_issues"] = [{"name": "bad-p", "type": "invalid"}]
        with mock.patch.object(server, "build_npb_overview", return_value=bad):
            c = server._inspection_npb_health_check(self.ENV, 60)
        self.assertEqual(c["state"], "bad")
        self.assertIn("bad-p", c["detail"])
        na = {"summary": {"policy_total": 0}}
        with mock.patch.object(server, "build_npb_overview", return_value=na):
            c = server._inspection_npb_health_check(self.ENV, 60)
        self.assertEqual(c["state"], "na")
        with mock.patch.object(server, "build_npb_overview",
                               side_effect=server.ApiError("无权限")):
            c = server._inspection_npb_health_check(self.ENV, 60)
        self.assertEqual(c["state"], "unknown")

    def _ck_view(self, **kw):
        now_ms = int(time.time() * 1000)
        s = {"node_count": 2, "ok_node_count": 2, "failed_node_count": 0,
             "disk_use_pct": 79.4, "disk_used_bytes": 100 * 1024 ** 3,
             "disk_total_bytes": 200 * 1024 ** 3,
             "disk_free_bytes": 100 * 1024 ** 3,
             "total_bytes": 50 * 1024 ** 3, "ttl_table_count": 10,
             "no_ttl_table_count": 0, "no_ttl_bytes": 0,
             "ttl_overdue_count": 0, "ttl_stale_count": 0,
             "ttl_unknown_table_count": 0, "days_left": None}
        s.update(kw.pop("summary", {}))
        latest = {"ok": True, "partial": False,
                  "nodes": [{"ok": True}, {"ok": True}],
                  "summary": s, "errors": [], "warnings": []}
        latest.update(kw.pop("latest", {}))
        out = {"configured": True, "latest": latest,
               "meta": {"last_collect_at": now_ms - 60000, "last_error": ""}}
        out.update(kw)
        return out

    def test_clickhouse_capacity_states(self):
        with mock.patch.object(server, "_opt_ck_view", return_value=self._ck_view()):
            c = server._inspection_clickhouse_check(self.ENV)
        self.assertEqual(c["state"], "ok")
        with mock.patch.object(server, "_opt_ck_view", return_value=self._ck_view(
                summary={"ttl_overdue_count": 2})):
            c = server._inspection_clickhouse_check(self.ENV)
        self.assertEqual(c["state"], "warn")
        self.assertIn("到期未清理", c["detail"])
        with mock.patch.object(server, "_opt_ck_view", return_value=self._ck_view(
                summary={"disk_use_pct": 95.0})):
            c = server._inspection_clickhouse_check(self.ENV)
        self.assertEqual(c["state"], "bad")
        with mock.patch.object(server, "_opt_ck_view", return_value={"configured": False}):
            c = server._inspection_clickhouse_check(self.ENV)
        self.assertEqual(c["state"], "na")
        with mock.patch.object(server, "_opt_ck_view", return_value={
                "configured": True, "latest": None,
                "meta": {"last_error": ""}}):
            c = server._inspection_clickhouse_check(self.ENV)
        self.assertEqual(c["state"], "unknown")

    def test_component_states(self):
        ok = {"key": "mysql", "label": "MySQL", "overall_state": "ok",
              "pod_state": "ok", "result": {"ok": True},
              "analysis": {"status": "ok", "summary": "MySQL 8"}}
        warn = {"key": "clickhouse", "label": "ClickHouse",
                "overall_state": "warn", "pod_state": "ok",
                "result": {"ok": True},
                "analysis": {"status": "warn", "summary": "磁盘 85%"}}
        bad = {"key": "redis", "label": "Redis", "overall_state": "bad",
               "pod_state": "bad", "result": {"ok": True},
               "analysis": {"status": "bad", "summary": "连接失败"}}
        unmon = {"key": "rabbitmq", "label": "RabbitMQ",
                 "overall_state": "unknown", "pod_state": "ok",
                 "result": None,
                 "analysis": {"status": "unmonitored", "summary": ""}}
        fail = {"key": "mysql", "label": "MySQL", "overall_state": "bad",
                "pod_state": "ok", "result": {"ok": False},
                "analysis": {"status": "bad", "summary": "命令失败"}}
        with mock.patch.object(server, "_cm_view", return_value={
                "components": [ok, warn], "kpis": {}, "dependency_errors": []}):
            c = server._inspection_component_check(self.ENV)
        self.assertEqual(c["state"], "warn")
        self.assertIn("ClickHouse", c["detail"])
        with mock.patch.object(server, "_cm_view", return_value={
                "components": [ok, bad], "kpis": {}, "dependency_errors": []}):
            c = server._inspection_component_check(self.ENV)
        self.assertEqual(c["state"], "bad")
        with mock.patch.object(server, "_cm_view", return_value={
                "components": [fail], "kpis": {}, "dependency_errors": []}):
            c = server._inspection_component_check(self.ENV)
        self.assertEqual(c["state"], "unknown")
        with mock.patch.object(server, "_cm_view", return_value={
                "components": [unmon], "kpis": {}, "dependency_errors": []}):
            c = server._inspection_component_check(self.ENV)
        self.assertEqual(c["state"], "manual")
        with mock.patch.object(server, "_cm_view", return_value={
                "components": [], "kpis": {}, "dependency_errors": []}):
            c = server._inspection_component_check(self.ENV)
        self.assertEqual(c["state"], "na")

    def test_server_queue_and_query_latency(self):
        ing = [{"tag.host": "h1", "tag.module": "flow_log",
                "tag.index": "0", "c": 6000.0, "ov": 0.0}]
        qry = [{"tag.host": "h1", "c": 800.0, "qavg": 250.0, "amax": 300.0}]
        with mock.patch.object(server, "_admin_top",
                               side_effect=self._fake_admin(que_rows=ing, qry_rows=qry)):
            c = server._inspection_server_queue_check(self.ENV, 60)
        self.assertEqual(c["state"], "warn")
        self.assertIn("pending", c["detail"])
        ing_bad = [{"tag.host": "h1", "tag.module": "flow_log",
                    "tag.index": "0", "c": 6000.0, "ov": 1.0}]
        with mock.patch.object(server, "_admin_top",
                               side_effect=self._fake_admin(que_rows=ing_bad, qry_rows=qry)):
            c = server._inspection_server_queue_check(self.ENV, 60)
        self.assertEqual(c["state"], "bad")
        with mock.patch.object(server, "_admin_top", side_effect=self._fake_admin()):
            c = server._inspection_server_queue_check(self.ENV, 60)
        self.assertEqual(c["state"], "unknown")

    def test_platform_checks_error_isolation(self):
        checks = [
            ("流量分发策略健康", "web"), ("ClickHouse 容量与保留", "web"),
            ("ClickHouse 慢查询", "web"), ("开源组件运行状态", "web"),
            ("MySQL 慢查询", "web"), ("Server 队列与查询延迟", "监控"),
        ]
        with mock.patch.object(server, "_inspection_npb_health_check",
                               return_value=server._insp_check("web", "流量分发策略健康", "bad", "x")), \
                mock.patch.object(server, "_inspection_clickhouse_check",
                                  return_value=server._insp_check("web", "ClickHouse 容量与保留", "warn", "x")), \
                mock.patch.object(server, "_inspection_clickhouse_slow_check",
                                  return_value=server._insp_check("web", "ClickHouse 慢查询", "ok", "x")), \
                mock.patch.object(server, "_inspection_component_check",
                                  side_effect=RuntimeError("boom")), \
                mock.patch.object(server, "_inspection_mysql_slow_check",
                                  return_value=server._insp_check("web", "MySQL 慢查询", "ok", "x")), \
                mock.patch.object(server, "_inspection_server_queue_check",
                                  return_value=server._insp_check("监控", "Server 队列与查询延迟", "ok", "x")):
            out = server._run_platform_checks(self.ENV, 60)
        self.assertEqual([x["name"] for x in out], [n for n, _ in checks])
        comp = [x for x in out if x["name"] == "开源组件运行状态"][0]
        self.assertEqual(comp["state"], "unknown")
        self.assertIn("boom", comp["detail"])

    def test_removed_checks_absent_from_current_list(self):
        removed = {
            "网络观测", "应用观测", "流量分发",
            "使用统计数据源", "数据输出（Exporter / 队列）",
            "eBPF 与内核版本",
        }
        self.assertEqual(len(server.INSPECTION_CHECK_NAMES), 30)
        self.assertFalse(removed & set(server.INSPECTION_CHECK_NAMES))
        self.assertEqual(
            [n for n, _ in server._INSPECTION_PLATFORM_TASK_DEFS],
            ["流量分发策略健康", "ClickHouse 容量与保留", "ClickHouse 慢查询",
             "开源组件运行状态", "MySQL 慢查询", "Server 队列与查询延迟"])

    def test_manual_run_merges_platform_checks_and_sorts(self):
        base_checks = [
            {"kind": "系统", "name": "主机可用内存", "state": "ok",
             "detail": "x", "action": "", "method": "api"},
        ]
        platform = [server._insp_check("web", "流量分发策略健康", "warn", "x"),
                    server._insp_check("系统", "资源采集覆盖", "ok", "x"),
                    server._insp_check("web", "ClickHouse 容量与保留", "ok", "x"),
                    server._insp_check("web", "ClickHouse 慢查询", "ok", "x"),
                    server._insp_check("web", "开源组件运行状态", "ok", "x"),
                    server._insp_check("web", "MySQL 慢查询", "ok", "x"),
                    server._insp_check("监控", "采集器监控覆盖", "ok", "x"),
                    server._insp_check("监控", "采集器异常状态", "ok", "x"),
                    server._insp_check("监控", "Server 队列与查询延迟", "ok", "x")]
        overview = {
            "servers": [], "window": {"start": 1798600000000, "end": 1798603600000},
            "range_minutes": 60,
            "inspection": {"checks": base_checks, "_platform_ready": True},
        }
        env = {"id": "env-x", "name": "x"}
        with mock.patch.object(server, "build_env_overview", return_value=overview), \
                mock.patch.object(server, "_run_platform_checks", return_value=platform) as pchk, \
                mock.patch.object(server, "_inspection_config", return_value={"ssh_commands": []}), \
                mock.patch.object(server, "_inspection_ssh_hosts", return_value=[]), \
                mock.patch.object(server, "_run_ssh_inspection", return_value={
                    "enabled": False, "attempted": False, "reason": "",
                    "hosts": [], "ok_hosts": 0, "failed_hosts": 0,
                    "skipped_hosts": 0}), \
                mock.patch.object(server, "_run_kube_inspection", return_value={
                    "enabled": False}), \
                mock.patch.object(server, "_inspection_apply_server_checks", side_effect=lambda c, s: c), \
                mock.patch.object(server, "_inspection_apply_kube_checks", side_effect=lambda c, k: c), \
                mock.patch.object(server, "_inspection_check_settings", return_value={}), \
                mock.patch.object(server, "_inspection_apply_check_settings",
                                  side_effect=lambda c, e, o, s: (c, {})), \
                mock.patch.object(server, "_inspection_put_run", return_value=True):
            run = server._run_env_inspection(env, 60, trigger="manual")
        self.assertEqual(pchk.call_count, 1)
        names = [c["name"] for c in run["checks"]]
        self.assertEqual(len(names), 10)
        self.assertIn("ClickHouse 慢查询", names)
        self.assertIn("MySQL 慢查询", names)
        order = [n for _, n in server.INSPECTION_CHECK_ITEMS if n in set(names)]
        self.assertEqual(names, order)
        self.assertEqual(run["checks"][-1]["name"], "Server 队列与查询延迟")


class InspectionThresholdTests(unittest.TestCase):
    def test_threshold_schema_covers_all_items(self):
        self.assertEqual(set(server.INSPECTION_THRESHOLD_DEFS),
                         set(server.INSPECTION_CHECK_NAMES))
        view = server._inspection_threshold_items_view()
        self.assertEqual(len(view), 30)
        self.assertEqual([x["name"] for x in view],
                         [n for _, n in server.INSPECTION_CHECK_ITEMS])
        self.assertEqual([x["name"] for x in view if not x["fields"]],
                         ["时间同步"])
        for name, fields in server.INSPECTION_THRESHOLD_DEFS.items():
            for f in fields:
                self.assertGreaterEqual(f["min"], 0)
                self.assertLessEqual(f["min"], f["default"])
                self.assertLessEqual(f["default"], f["max"])

    def test_threshold_validation_overrides_and_reset(self):
        env = {"id": "t"}
        f, err = server._inspection_threshold_fields(
            {"check_thresholds": {"磁盘使用率": {"warn_pct": 70, "bad_pct": 80}}}, env)
        self.assertIsNone(err)
        self.assertEqual(f["checkThresholds"],
                         {"磁盘使用率": {"warn_pct": 70, "bad_pct": 80}})
        f2, err2 = server._inspection_threshold_fields({
            "check_thresholds": {
                "磁盘使用率": {"warn_pct": 80, "bad_pct": 90},
                "主机可用内存": {"warn_pct": 25, "bad_pct": 10},
            }}, env)
        self.assertIsNone(err2)
        self.assertEqual(f2["checkThresholds"], {"主机可用内存": {"warn_pct": 25}})
        env.update(f2)
        eff = server._inspection_thresholds(env)
        self.assertEqual(eff["主机可用内存"]["warn_pct"], 25)
        self.assertEqual(eff["主机可用内存"]["bad_pct"], 10)
        self.assertEqual(eff["磁盘使用率"]["warn_pct"], 80)
        cases = [
            ({"磁盘使用率": {"warn_pct": 90, "bad_pct": 80}},
             "异常阈值需大于提醒阈值"),
            ({"主机可用内存": {"warn_pct": 10, "bad_pct": 20}},
             "异常阈值需小于提醒阈值"),
            ({"磁盘使用率": {"warn_pct": 80, "bad_pct": 90, "nope": 1}},
             "不支持阈值项"),
            ({"磁盘使用率": {"warn_pct": "x"}}, "必须为数字"),
            ({"K8S集群状态": {"bad_nodes": 1.5}}, "必须为整数"),
            ({"磁盘使用率": {"bad_pct": 100}}, "之间"),
        ]
        for raw, msg in cases:
            f3, err3 = server._inspection_threshold_fields(
                {"check_thresholds": raw}, env)
            self.assertIsNone(f3)
            self.assertIn(msg, err3)
        f4, err4 = server._inspection_threshold_fields(
            {"check_thresholds": {}}, env)
        self.assertIsNone(err4)
        self.assertEqual(f4["checkThresholds"], {})

    def test_thresholds_apply_to_disk_host_and_queue(self):
        raw = _raw_empty()
        vt = ({"DATA": []}, None)

        def build(thr):
            with mock.patch.object(
                    server, "_inspection_mysql_backup_check",
                    return_value={"state": "ok", "detail": "mock", "action": ""}):
                return server._build_env_inspection(
                    [{"host": "n1", "disk_pct": 85, "disk_pct_path": "/"}],
                    [], {"server": [], "agent": []},
                    raw, raw, vt, raw, raw, raw, raw, raw, raw, None, raw,
                    include_checks=True, thresholds=thr)

        by_name = {c["name"]: c for c in build(None)["checks"]}
        self.assertEqual(by_name["磁盘使用率"]["state"], "warn")
        by_name2 = {c["name"]: c for c in build(
            {"磁盘使用率": {"warn_pct": 70, "bad_pct": 80}})["checks"]}
        self.assertEqual(by_name2["磁盘使用率"]["state"], "bad")
        self.assertIn("≥80%", by_name2["磁盘使用率"]["detail"])

        c = server._inspection_host_memory_check(
            [{"host": "a", "host_mem_avail_pct": 18}],
            thresholds={"主机可用内存": {"warn_pct": 25, "bad_pct": 20}})
        self.assertEqual(c[0], "bad")
        self.assertIn("≤20%", c[1])

        ing = [{"tag.host": "h1", "tag.module": "flow_log",
                "tag.index": "0", "c": 6000.0, "ov": 0.0}]

        def fake(env, table, metrics, group, top="20", where=None, start=None,
                 end=None, interval=60, include_history=True, db="deepflow_admin"):
            return ing if table == "deepflow_server_ingester_queue" else []

        with mock.patch.object(server, "_admin_top", side_effect=fake):
            c = server._inspection_server_queue_check(
                {"id": "t"}, 60,
                thresholds={"Server 队列与查询延迟": {"pending_warn": 7000}})
        self.assertEqual(c["state"], "ok")

    def test_thresholds_apply_to_mysql_clickhouse_and_npb(self):
        tmp = tempfile.mkdtemp(prefix="df-mysql-thr-")
        try:
            now = time.time()
            today = datetime.date.fromtimestamp(now)
            for i in range(server.INSPECTION_MYSQL_BACKUP_DAYS):
                day = today - datetime.timedelta(days=i)
                path = os.path.join(
                    tmp, "backup-deepflow-%s.sql.gz" % day.isoformat())
                with open(path, "wb") as fh:
                    fh.truncate(2 * 1024 * 1024)
                ts = time.mktime((day.year, day.month, day.day, 0, 0, 56,
                                  0, 0, -1))
                os.utime(path, (ts, ts))
            ok = server._inspection_mysql_backup_check(tmp, now_ts=now)
            self.assertEqual(ok["state"], "ok")
            bad = server._inspection_mysql_backup_check(
                tmp, now_ts=now,
                thresholds={"MySQL数据库备份是否正常": {"min_size_mb": 3}})
            self.assertEqual(bad["state"], "bad")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

        now_ms = int(time.time() * 1000)
        ck = {"configured": True,
              "latest": {"ok": True, "partial": False,
                         "nodes": [{"ok": True}],
                         "summary": {
                             "node_count": 1, "ok_node_count": 1,
                             "failed_node_count": 0, "disk_use_pct": 79.4,
                             "days_left": None, "ttl_overdue_count": 0,
                             "ttl_stale_count": 0, "no_ttl_table_count": 0,
                             "no_ttl_bytes": 0, "ttl_unknown_table_count": 0},
                         "errors": [], "warnings": []},
              "meta": {"last_collect_at": now_ms - 60000, "last_error": ""}}
        with mock.patch.object(server, "_opt_ck_view", return_value=ck):
            c = server._inspection_clickhouse_check(
                {"id": "t"},
                thresholds={"ClickHouse 容量与保留": {
                    "disk_warn_pct": 70, "disk_bad_pct": 90}})
        self.assertEqual(c["state"], "warn")
        self.assertIn("≥70%", c["detail"])

        base = {
            "summary": {
                "policy_total": 3, "policy_enabled": 2, "policy_valid": 1,
                "policy_distribute": 1, "tunnel_total": 2,
                "tunnel_referenced": 2,
                "issue_counts": {"invalid": 1, "tunnel_missing": 0,
                                 "no_traffic": 0, "dropped_to_zero": 0},
                "unknown_packets": 0, "unknown_bytes": 0,
                "matched_agent_packets": 10, "matched_agent_active": 1,
                "sender_packets": 10},
            "config_issues": [{"name": "bad-p", "type": "invalid"}],
            "no_traffic": [], "dropped_to_zero": [],
            "metric_errors": {}, "resource_errors": {}}
        with mock.patch.object(server, "build_npb_overview", return_value=base):
            c0 = server._inspection_npb_health_check({"id": "t"}, 60)
            c2 = server._inspection_npb_health_check(
                {"id": "t"}, 60,
                thresholds={"流量分发策略健康": {"invalid_count": 2}})
        self.assertEqual(c0["state"], "bad")
        self.assertEqual(c2["state"], "ok")
