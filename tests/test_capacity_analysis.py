"""Server / MySQL capacity analysis backend tests (no external network)."""

import os
import sys
import tempfile
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-capacity-test-")
os.environ["DF_DATA_DIR"] = _TMP

import server  # noqa: E402


ENV = {"id": "demo", "name": "DeepFlow Demo"}
GB = 1024 ** 3

MYSQL_SAMPLE = "\n".join([
    "@@CM_SECTION:meta",
    "8.0.39\tmaster-controller\t30130",
    "@@CM_SECTION:databases",
    "deepflow\t2\t150\t3000\t500\t100",
    "grafana\t1\t10\t1000\t200\t0",
    "@@CM_SECTION:tables",
    "deepflow\tbig\tInnoDB\t100\t2000\t400\t50\tutf8mb4_general_ci",
    "deepflow\tsmall\tInnoDB\t50\t1000\t100\t50\tutf8mb4_general_ci",
    "grafana\tdash\tMyISAM\t10\t1000\t200\t0\tutf8mb4_general_ci",
]) + "\n"


def _server_rows():
    """Fixture rows keyed by monitoring virtual table name."""
    return {
        "deepflow_server_monitor": [
            {"tag.host_ip": "10.0.0.11", "tag.host": "node-a", "c": 90.8,
             "cpu_avg": 6.8, "mem_max": 3.72 * GB, "mem_avg": 3.43 * GB,
             "load_max": 2.82, "load_avg": 0.87, "lpc_max": 0.35, "lpc_avg": 0.11},
            {"tag.host_ip": "10.0.0.12", "tag.host": "node-b", "c": 11.2,
             "cpu_avg": 3.6, "mem_max": 2.09 * GB, "mem_avg": 2.02 * GB,
             "load_max": 5.50, "load_avg": 1.93, "lpc_max": 0.69, "lpc_avg": 0.24},
        ],
        "deepflow_server_monitor_disk": [
            {"tag.host_ip": "10.0.0.11", "tag.host": "node-a", "tag.path": "/mnt",
             "c": 79.4, "used_max": 149.7 * GB},
            {"tag.host_ip": "10.0.0.12", "tag.host": "node-b", "tag.path": "/",
             "c": 79.1, "used_max": 149.1 * GB},
        ],
        "deepflow_agent_monitor": [
            {"tag.host": "node-a-V1", "tag.ip": "10.0.0.11", "c": 44.9},
            {"tag.host": "node-b-V1", "tag.ip": "10.0.0.12", "c": 34.3},
        ],
        "deepflow_server_ingester_queue": [
            {"tag.host": "node-a", "tag.module": "flow_log-l4_packet_local-l4_packet",
             "tag.index": "1", "c": 3338, "pending_avg": 469.3,
             "in_sum": 200331, "out_sum": 200331, "ov_sum": 0},
        ],
        "deepflow_server_queue": [
            {"tag.host": "node-a", "tag.module": "controller-to-ingester-resource_event",
             "c": 2, "pending_avg": 1.0, "in_sum": 1150, "out_sum": 1150, "ov_sum": 0},
        ],
        "deepflow_server_ingester_decoder": [
            {"tag.host": "node-a", "c": 0, "err": 0, "cnt": 1000},
            {"tag.host": "node-b", "c": 0, "err": 0, "cnt": 2000},
        ],
        "deepflow_server_ingester_ckwriter": [
            {"tag.host": "node-a", "c": 0, "ok": 5000, "retry": 0,
             "retry_failed": 0, "invalid": 0},
            {"tag.host": "node-b", "c": 0, "ok": 6000, "retry": 0,
             "retry_failed": 0, "invalid": 0},
        ],
        "deepflow_server_ingester_unmarshaller": [
            {"tag.host": "node-a", "c": 0, "docs": 700, "err": 0,
             "expired": 0, "max_delay": 325},
            {"tag.host": "node-b", "c": 0, "docs": 800, "err": 0,
             "expired": 0, "max_delay": 334},
        ],
        "deepflow_server_ingester_recviver": [
            {"tag.host": "node-a", "c": 0, "rx": 17838, "invalid": 0,
             "disorder": 0, "max_delay": 0},
            {"tag.host": "node-b", "c": 0, "rx": 94396, "invalid": 0,
             "disorder": 0, "max_delay": 0},
        ],
        "deepflow_server_querier_querier_count": [
            {"tag.host": "node-a", "c": 1.0e9, "qcnt": 3374, "qavg": 23.1e6,
             "amax": 1.1e9, "acnt": 2457},
            {"tag.host": "node-b", "c": 580.0e6, "qcnt": 3791, "qavg": 37.1e6,
             "amax": 580.0e6, "acnt": 2790},
        ],
        "deepflow_server_ingester_pool": [
            {"tag.host": "node-a", "c": 3245272, "objs": 4974},
            {"tag.host": "node-b", "c": 2343864, "objs": 4352},
        ],
    }


class CapServerTests(unittest.TestCase):
    def _run(self, rows):
        def fake_admin_top(env, table, metrics, group, top="20", where=None,
                           start=None, end=None, interval=60,
                           include_history=True, db="deepflow_admin"):
            return list(rows.get(table, []))

        with mock.patch.object(server, "_has_admin_ds", return_value=True), \
                mock.patch.object(server, "_admin_top", side_effect=fake_admin_top):
            return server._cap_server_run(ENV, 60)

    def test_server_capacity_detects_peak_and_near_disk(self):
        data = self._run(_server_rows())
        self.assertTrue(data["ok"])
        self.assertEqual(data["summary"]["servers"], 2)
        self.assertEqual(data["summary"]["max_cpu"], 90.8)
        self.assertEqual(data["summary"]["max_cpu_host"], "node-a")
        self.assertEqual(data["summary"]["status"], "warn")
        self.assertEqual(data["queue_summary"]["overwritten"], 0)
        self.assertEqual(data["queue_summary"]["max_pending"], 3338)
        self.assertEqual(data["ingester_queues"][0]["pending_max"], 3338)
        self.assertTrue(data["advice"])
        titles = [(f["level"], f["title"]) for f in data["findings"]]
        self.assertIn(("warn", "进程 CPU 峰值偏高"), titles)
        self.assertIn(("info", "磁盘接近预警线"), titles)
        self.assertIn(("ok", "队列无覆盖，pending 未触发阈值"), titles)
        self.assertIn(("ok", "数据管道无丢弃 / 写入失败"), titles)
        self.assertIn(("ok", "内存未触发瓶颈阈值"), titles)
        self.assertNotIn("risk", [f["level"] for f in data["findings"]])
        # agent_memory 主机名带后缀时仍按 IP 匹配
        servers = {s["host"]: s for s in data["servers"]}
        self.assertEqual(servers["node-a"]["host_mem_avail_pct"], 44.9)
        self.assertEqual(servers["node-a"]["cores"], 8)
        self.assertEqual(data["pipeline"][0]["host"], "node-a")

    def test_server_capacity_reports_risk_on_overwritten_and_pipeline_errors(self):
        rows = _server_rows()
        rows["deepflow_server_monitor_disk"][0]["c"] = 95.0
        rows["deepflow_agent_monitor"][0]["c"] = 5.0
        rows["deepflow_server_ingester_queue"][0]["ov_sum"] = 5
        rows["deepflow_server_ingester_ckwriter"][0].update(
            {"c": 2, "retry": 3, "retry_failed": 1, "invalid": 1})
        rows["deepflow_server_ingester_decoder"][0].update({"c": 4, "err": 1})
        rows["deepflow_server_ingester_recviver"][0].update({"c": 7, "invalid": 2})
        data = self._run(rows)
        self.assertEqual(data["summary"]["status"], "risk")
        self.assertGreaterEqual(data["summary"]["risks"], 5)
        self.assertTrue(any("overwritten" in f["title"] for f in data["findings"]))
        self.assertTrue(any("解码出现丢弃或错误" in f["title"] for f in data["findings"]))
        self.assertTrue(any("磁盘使用率过高" in f["title"] for f in data["findings"]))
        self.assertTrue(any("主机可用内存不足" in f["title"] for f in data["findings"]))
        self.assertTrue(any("扩容" in x or "排查" in x or "检查" in x for x in data["advice"]))
        self.assertTrue(data["errors"] == [])

    def test_server_capacity_returns_all_queues_for_client_sorting(self):
        rows = _server_rows()
        rows["deepflow_server_ingester_queue"] = [
            {"tag.host": "node-a", "tag.module": "q-%02d" % i,
             "tag.index": "0", "c": i, "pending_avg": float(i) / 2,
             "in_sum": 100 + i, "out_sum": 100 + i, "ov_sum": 0}
            for i in range(40)
        ]
        data = self._run(rows)
        self.assertEqual(len(data["ingester_queues"]), 40)
        self.assertEqual(data["queue_summary"]["total"], 41)
        self.assertEqual(data["queue_summary"]["max_pending"], 39)


class CapMysqlTests(unittest.TestCase):
    def test_parse_mysql_capacity_output(self):
        parsed = server._cap_mysql_parse({"stdout": MYSQL_SAMPLE})
        self.assertEqual(parsed["meta"], {
            "version": "8.0.39", "hostname": "master-controller", "port": "30130"})
        s = parsed["summary"]
        self.assertEqual(s["databases"], 2)
        self.assertEqual(s["tables"], 3)
        self.assertEqual(s["rows"], 160)
        self.assertEqual(s["data_bytes"], 4000)
        self.assertEqual(s["index_bytes"], 700)
        self.assertEqual(s["total_bytes"], 4700)
        self.assertEqual(s["top_database"], "deepflow")
        self.assertEqual(s["top_database_bytes"], 3500)
        self.assertEqual(s["top_table"], "deepflow.big")
        self.assertEqual(s["top_table_bytes"], 2400)
        self.assertFalse(parsed["tables_truncated"])
        self.assertEqual([d["name"] for d in parsed["databases"]], ["deepflow", "grafana"])
        self.assertEqual(parsed["databases"][0]["share_pct"], 74.47)
        self.assertEqual(parsed["tables"][0]["database"], "deepflow")
        self.assertEqual(parsed["tables"][0]["table"], "big")

    def test_parse_mysql_truncated_and_fallback_db_summary(self):
        stdout = "\n".join([
            "@@CM_SECTION:meta",
            "8.0.39\tmaster\t30130",
            "@@CM_SECTION:databases",
            "deepflow\t5\t100\t3000\t500\t100",
            "@@CM_SECTION:tables",
            "deepflow\tbig\tInnoDB\t100\t2000\t400\t50\tutf8mb4",
        ])
        parsed = server._cap_mysql_parse({"stdout": stdout})
        self.assertTrue(parsed["tables_truncated"])
        self.assertTrue(parsed["summary"]["tables_truncated"])
        # 数据库段缺失时，用表明细回退汇总
        stdout2 = "\n".join([
            "@@CM_SECTION:meta",
            "8.0.39\tmaster\t30130",
            "@@CM_SECTION:tables",
            "deepflow\ta\tInnoDB\t10\t100\t20\t0\tutf8mb4",
            "grafana\tb\tInnoDB\t5\t50\t10\t0\tutf8mb4",
        ])
        parsed2 = server._cap_mysql_parse({"stdout": stdout2})
        self.assertEqual(parsed2["summary"]["databases"], 2)
        self.assertEqual(parsed2["summary"]["tables"], 2)
        self.assertEqual(parsed2["summary"]["total_bytes"], 180)

    def test_mysql_run_reuses_component_config_without_leaking_password(self):
        captured = {}

        def fake_execute(env, key, dep, cfg, access, source, max_stdout=60000, output_limit=None):
            captured.update({"cfg": cfg, "max_stdout": max_stdout, "output_limit": output_limit})
            return {"ok": True, "stdout": MYSQL_SAMPLE, "stderr": "", "exit_code": 0,
                    "elapsed_ms": 123, "target": "deepflow/mysql-0 @ 10.0.0.1",
                    "truncated": False, "error": "", "mode": "kubectl_exec"}

        stored = {"mysql": {"mode": "kubectl_exec", "pod": "mysql-0",
                            "conn_host": "127.0.0.1", "conn_port": "30130",
                            "conn_user": "root", "conn_password": "super-secret"}}
        cfg = {"mode": "kubectl_exec", "pod": "mysql-0", "namespace": "deepflow"}
        with mock.patch.object(server, "build_env_dependencies", return_value=({}, None)), \
                mock.patch.object(server, "_cm_env_record", return_value={"components": stored}), \
                mock.patch.object(server, "_cm_access_view", return_value={}), \
                mock.patch.object(server, "_cm_component_configs",
                                  return_value=[("mysql", {}, cfg)]), \
                mock.patch.object(server, "_cm_execute", side_effect=fake_execute):
            out = server._cap_mysql_run(ENV)
        self.assertTrue(out["ok"])
        self.assertTrue(out["configured"])
        self.assertEqual(out["summary"]["databases"], 2)
        self.assertEqual(out["connection"]["host"], "127.0.0.1")
        self.assertEqual(out["connection"]["port"], "30130")
        self.assertNotIn("password", out["connection"])
        self.assertNotIn("super-secret", str(out))
        self.assertNotIn("command", out)
        self.assertEqual(captured["cfg"]["mode"], "kubectl_exec")
        self.assertEqual(captured["max_stdout"], 4 * 1024 * 1024)
        self.assertEqual(captured["output_limit"], 4 * 1024 * 1024)
        self.assertIn("super-secret", captured["cfg"]["exec_command"])
        self.assertIn("@@CM_SECTION:tables", captured["cfg"]["exec_command"])
        self.assertNotIn("super-secret", captured["cfg"]["command_display"])

    def test_mysql_missing_config_and_failure(self):
        with mock.patch.object(server, "build_env_dependencies", return_value=({}, None)), \
                mock.patch.object(server, "_cm_env_record", return_value={"components": {}}), \
                mock.patch.object(server, "_cm_access_view", return_value={}), \
                mock.patch.object(server, "_cm_component_configs", return_value=[]):
            out = server._cap_mysql_run(ENV)
        self.assertFalse(out["ok"])
        self.assertFalse(out["configured"])
        self.assertIn("未找到 MySQL", out["error"])

        cfg = {"mode": "kubectl_exec", "pod": "mysql-0", "namespace": "deepflow"}
        with mock.patch.object(server, "build_env_dependencies", return_value=({}, None)), \
                mock.patch.object(server, "_cm_env_record", return_value={"components": {}}), \
                mock.patch.object(server, "_cm_access_view", return_value={}), \
                mock.patch.object(server, "_cm_component_configs",
                                  return_value=[("mysql", {}, cfg)]), \
                mock.patch.object(server, "_cm_execute", return_value={
                    "ok": False, "stdout": "", "stderr": "Access denied for user 'root'",
                    "exit_code": 1, "elapsed_ms": 50, "target": "pod", "truncated": False,
                    "error": "Access denied for user 'root'", "mode": "kubectl_exec"}):
            out2 = server._cap_mysql_run(ENV)
        self.assertFalse(out2["ok"])
        self.assertTrue(out2["configured"])
        self.assertIn("Access denied", out2["error"])
        self.assertNotIn("super-secret", str(out2))


if __name__ == "__main__":
    unittest.main(verbosity=2)
