"""System inspection optimizations (local MySQL backup, time sync, K8s, severities, memory window)."""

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
    def test_default_commands_portable_time_sync_and_k8s(self):
        cmds = {c["name"]: c["command"] for c in server.DEFAULT_INSPECTION_SSH_COMMANDS}
        ts = cmds.get("时间同步") or ""
        for snippet in ("timedatectl show", "timedatectl status",
                        "chronyc tracking", "ntpstat", "ntpq -pn"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, ts)
        self.assertNotIn("grep -qx yes", ts)
        self.assertNotIn("systemctl is-active deepflow-server",
                         " ".join(cmds.values()))
        k8s = cmds.get(server.INSPECTION_K8S_SERVICE_NAME) or ""
        self.assertIn("kubectl -n deepflow get pods", k8s)
        for name, cmd in cmds.items():
            self.assertLessEqual(len(cmd), 1000, name)

    def test_legacy_default_commands_migrated_custom_preserved(self):
        env = {"ssh_commands": [
            {"name": "时间同步",
             "command": "timedatectl show -p NTPSynchronized --value 2>/dev/null | grep -qx yes"},
            {"name": "DeepFlow 服务", "command": "systemctl is-active deepflow-server"},
            {"name": "自定义检查", "command": "echo custom"},
        ]}
        cfg = server._inspection_normalize(env)
        got = {c["name"]: c["command"] for c in cfg["ssh_commands"]}
        self.assertEqual(got.get("时间同步"), server.INSPECTION_TIME_SYNC_COMMAND)
        self.assertEqual(got.get(server.INSPECTION_K8S_SERVICE_NAME),
                         server.INSPECTION_K8S_SERVICE_COMMAND)
        self.assertEqual(got.get("自定义检查"), "echo custom")
        self.assertNotIn("DeepFlow 服务", got)

    def test_empty_ssh_commands_kept_empty(self):
        cfg = server._inspection_normalize({"ssh_commands": []})
        self.assertEqual(cfg["ssh_commands"], [])

    def test_missing_ssh_commands_use_new_defaults(self):
        cfg = server._inspection_normalize({})
        names = [c["name"] for c in cfg["ssh_commands"]]
        self.assertIn("时间同步", names)
        self.assertIn(server.INSPECTION_K8S_SERVICE_NAME, names)

    @unittest.skipIf(os.name == "nt", "POSIX shell behavior")
    def test_k8s_command_fake_kubectl(self):
        tmp = tempfile.mkdtemp(prefix="df-fake-kubectl-")
        try:
            def run_with(output, rc=0):
                fake = os.path.join(tmp, "kubectl")
                with open(fake, "w", encoding="utf-8") as fh:
                    fh.write("#!/bin/sh\ncat <<'OUT'\n%s\nOUT\nexit %d\n" % (output, rc))
                os.chmod(fake, 0o755)
                with mock.patch.dict(os.environ, {"PATH": tmp + os.pathsep + os.environ.get("PATH", "")}):
                    return server._local_exec(server.INSPECTION_K8S_SERVICE_COMMAND)

            res = run_with("a 1/1 Running 0 1d\nb 2/2 Running 0 1d")
            self.assertTrue(res["ok"], res)
            self.assertIn("OK: 2/2 DeepFlow pods Running and Ready", res["stdout"])

            # Completed/Succeeded Pod（Job）忽略，不计入未就绪。
            res = run_with("a 1/1 Running 0 1d\njob 0/1 Completed 0 1m")
            self.assertTrue(res["ok"], res)
            self.assertIn("OK: 1/1 DeepFlow pods Running and Ready", res["stdout"])

            res = run_with("a 1/1 Running 0 1d\nb 0/1 Pending 0 1m")
            self.assertFalse(res["ok"])
            self.assertIn("BAD pod", res["stdout"])

            res = run_with("a 1/1 Running 0 1d\nb 0/1 Running 0 1m")
            self.assertFalse(res["ok"])
            self.assertIn("NOT READY pod", res["stdout"])

            res = run_with("")
            self.assertFalse(res["ok"])
            self.assertIn("no active DeepFlow pods", res["stdout"])

            res = run_with("The connection to the server was refused", rc=1)
            self.assertFalse(res["ok"])
            self.assertEqual(res["exit_code"], 1)
            self.assertIn("connection to the server was refused", res["stdout"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class InspectionMysqlBackupTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="df-mysql-backup-")
        self.now = 1798610000.0

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, size, age_sec=3600):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as fh:
            fh.write(b"x" * size)
        t = self.now - age_sec
        os.utime(path, (t, t))
        return path

    def test_valid_recent_backup_is_ok(self):
        self.write("backup-deepflow-2026-12-30.sql.gz", 2048)
        r = server._inspection_mysql_backup_check(self.dir, now_ts=self.now)
        self.assertEqual(r["state"], "ok")
        self.assertIn("大于 1KB", r["detail"])

    def test_only_tiny_recent_files_is_bad(self):
        self.write("backup-0002_deepflow-2026-12-30.sql.gz", 20)
        r = server._inspection_mysql_backup_check(self.dir, now_ts=self.now)
        self.assertEqual(r["state"], "bad")
        self.assertIn("均不大于 1KB", r["detail"])

    def test_mixed_valid_and_tiny_is_ok_with_hint(self):
        self.write("backup-deepflow-2026-12-30.sql.gz", 4096)
        self.write("backup-0002_deepflow-2026-12-30.sql.gz", 20)
        r = server._inspection_mysql_backup_check(self.dir, now_ts=self.now)
        self.assertEqual(r["state"], "ok")
        self.assertIn("另有 1 个不大于 1KB", r["detail"])

    def test_size_threshold_strictly_greater_than_1kb(self):
        self.write("exact-1kb.sql.gz", 1024)
        r = server._inspection_mysql_backup_check(self.dir, now_ts=self.now)
        self.assertEqual(r["state"], "bad")
        os.remove(os.path.join(self.dir, "exact-1kb.sql.gz"))
        self.write("over-1kb.sql.gz", 1025)
        r = server._inspection_mysql_backup_check(self.dir, now_ts=self.now)
        self.assertEqual(r["state"], "ok")

    def test_old_backup_outside_7_days_is_bad(self):
        self.write("backup-deepflow-old.sql.gz", 4096, age_sec=8 * 86400)
        r = server._inspection_mysql_backup_check(self.dir, now_ts=self.now)
        self.assertEqual(r["state"], "bad")
        self.assertIn("最近 7 天未发现备份文件", r["detail"])

    def test_missing_directory_is_bad(self):
        missing = os.path.join(self.dir, "not-exist")
        r = server._inspection_mysql_backup_check(missing, now_ts=self.now)
        self.assertEqual(r["state"], "bad")
        self.assertIn("不存在", r["detail"])

    def test_hidden_files_ignored(self):
        self.write(".keep", 4096)
        r = server._inspection_mysql_backup_check(self.dir, now_ts=self.now)
        self.assertEqual(r["state"], "bad")

    def test_non_directory_path_is_bad(self):
        path = os.path.join(self.dir, "a-file")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("x")
        r = server._inspection_mysql_backup_check(path, now_ts=self.now)
        self.assertEqual(r["state"], "bad")
        self.assertIn("不是目录", r["detail"])

    def test_windows_host_reports_unknown_instead_of_bad(self):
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
        with open(os.path.join(self.dir, "backup-deepflow.sql.gz"), "wb") as fh:
            fh.write(b"x" * 2048)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _agent(self, **kw):
        base = {
            "host": "agent-a", "ip": "10.0.0.1", "cpu": 5.0, "mem_gb": 1.2,
            "mem_delta_gb": 0.2, "mem_delta_pct": 20.0,
            "mem_recent_avg_gb": 1.2, "mem_prev_avg_gb": 1.0,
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
        self.assertIn("大于 1KB", mysql["detail"])
        self.assertEqual(len(ins["checks"]), 23)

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
            with open(os.path.join(mysql_dir, "backup-deepflow.sql.gz"), "wb") as fh:
                fh.write(b"x" * 2048)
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

        agents = {a["host"]: a for a in after["agents"]}
        self.assertEqual(agents["a"]["mem_delta_gb"], 0.2)
        self.assertEqual(agents["a"]["mem_delta_pct"], 20.0)
        self.assertEqual(agents["b"]["mem_delta_gb"], -0.1)
        self.assertEqual(agents["a"]["mem_recent_avg_gb"], 1.2)
        self.assertEqual(agents["a"]["mem_prev_avg_gb"], 1.0)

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


class InspectionReportTests(unittest.TestCase):
    def test_report_renders_local_method_warn_state_and_new_footnotes(self):
        from report_render import render_inspection_html
        run = {
            "id": "run_test", "env_id": "demo", "env_name": "Demo",
            "version": "0.393", "generated_at": 1798610000000,
            "trigger": "manual", "minutes": 60,
            "window": {"start": 1798606400000, "end": 1798610000000},
            "summary": {"counts": {"ok": 1, "warn": 1, "bad": 0},
                        "conclusion": {"level": "warn", "text": "提醒"}},
            "checks": [
                {"kind": "系统", "name": "MySQL数据库备份是否正常",
                 "state": "ok", "method": "local",
                 "detail": "本机最近 7 天存在大于 1KB 的备份文件。", "action": ""},
                {"kind": "监控", "name": "数据丢包", "state": "warn",
                 "method": "api", "detail": "提醒级别", "action": ""},
            ],
            "server": {"enabled": True, "attempted": True, "reason": "",
                       "hosts": [], "ok_hosts": 0, "failed_hosts": 0,
                       "skipped_hosts": 0},
        }
        html = render_inspection_html(run)
        self.assertIn("本机检查", html)
        self.assertIn("提醒", html)
        self.assertIn("/usr/local/deepflow/mysql/", html)
        self.assertIn("数据丢包、告警指标为提醒级别", html)
        self.assertIn("最近 24 小时均值较前 24 小时均值", html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
