"""巡检新增 ClickHouse / MySQL 慢查询：映射、明细顺序、窗口/阈值、错误隔离、报告与文档。"""
import os
import unittest
from unittest import mock

import server
import report_render


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = {"id": "env-slow", "name": "Slow Env"}


def _finding(level, category, brief, advice="建议"):
    return {"level": level, "category": category, "title": brief,
            "brief": brief, "detail": brief + "详情", "advice": advice}


def _ck_pattern(i, slow=True, fail=False, sql=None):
    return {
        "hash": "h%d" % i, "sql": sql or "SELECT * FROM t%d WHERE id = ?" % i,
        "calls": 100 + i, "slow_calls": 20 if slow else 0,
        "failed_calls": 2 if fail else 0, "avg_ms": 2500 + i, "p95_ms": 4000 + i,
        "max_ms": 8000 + i, "total_ms": 500000 - i * 1000,
        "time_share_pct": 20.0 - i, "is_slow": slow, "has_failure": fail,
        "flags": ["slow"], "database": "default",
    }


def _ck_res(status="risk", source_available=True, total=1000, slow=100, failed=5,
            degraded=False, errors=None, patterns=None, active=None, findings=None,
            log_queries=True, logging_filtered=False):
    if findings is None:
        if status == "risk":
            findings = [_finding("risk", "slow", "慢查询 100 次（占已记录查询 10.0%）"),
                        _finding("warn", "tail", "P95 4.00 s / 最大 8.00 s"),
                        _finding("warn", "failure", "失败 5 次（0.50%）")]
        elif status == "warn":
            findings = [_finding("warn", "config", "query_log 不可用"),
                        _finding("ok", "active", "当前无运行中的慢查询")]
        elif status == "ok":
            findings = [_finding("ok", "slow", "未发现超阈值慢查询"),
                        _finding("ok", "active", "当前无运行中的慢查询")]
        else:
            findings = [_finding("info", "slow", "窗口内无查询记录")]
    if patterns is None:
        patterns = [_ck_pattern(i) for i in range(6)]
    if active is None:
        active = [
            {"user": "u1", "node": "n1", "elapsed_s": 12.5,
             "query": "SELECT sleep(13)"},
            {"user": "u2", "node": "n2", "elapsed_s": 1.0,
             "query": "SELECT 1"},
        ]
    return {
        "ok": True, "configured": True, "available": source_available,
        "degraded": degraded, "elapsed_ms": 120,
        "source": {"available": source_available,
                   "reason": "" if source_available else "未发现 system.query_log 表"},
        "window": {"minutes": 60},
        "meta": {"minutes": 60, "log_queries": log_queries,
                 "logging_filtered": logging_filtered},
        "summary": {
            "status": status, "risks": 1 if status == "risk" else 0,
            "warns": 2 if status == "risk" else (1 if status == "warn" else 0),
            "headline": ("慢查询 100 次（占已记录查询 10.0%）；P95 4.00 s / 最大 8.00 s；"
                         "失败 5 次（0.50%）") if status == "risk" else (
                             "query_log 不可用" if status == "warn" else (
                                 "未发现超阈值慢查询" if status == "ok" else "窗口内无查询记录")),
            "total_queries": total, "slow_queries": slow, "failed_queries": failed,
            "slow_ratio_pct": 10.0, "failed_ratio_pct": 0.5,
            "ratio_reliable": not logging_filtered,
            "avg_ms": 1200.0, "p95_ms": 4000.0, "p99_ms": 6000.0, "max_ms": 8000.0,
        },
        "findings": findings, "patterns": patterns, "active": active,
        "errors": errors or [],
    }


def _ms_pattern(i, slow=True, flags=None, sql=None):
    return {
        "digest": "d%d" % i, "sql": sql or "SELECT * FROM orders WHERE uid = ?",
        "calls": 500 + i, "avg_ms": 1800 + i, "max_ms": 6000 + i,
        "total_ms": 900000 - i * 1000, "time_share_pct": 25.0 - i,
        "is_slow": slow, "flags": flags or ["slow", "full_scan"],
        "no_index_used": 1, "full_scan": 1, "tmp_disk_tables": 0,
        "sort_merge_passes": 0, "lock_time_ms": 0.0, "errors": 0,
    }


def _ms_res(status="risk", digest_available=True, performance_schema=True,
            slow_query_log=False, degraded=False, errors=None, patterns=None,
            active=None, findings=None, slow=12):
    if findings is None:
        if status == "risk":
            findings = [_finding("risk", "slow", "慢 SQL 模式 6 个（占累计执行耗时 60.0%）"),
                        _finding("warn", "scan", "无索引 20 次 / 全表扫描 30 次")]
        elif status == "warn":
            findings = [_finding("warn", "slow", "慢 SQL 模式 2 个（占累计执行耗时 10.0%）"),
                        _finding("ok", "scan", "无全表扫描压力")]
        elif status == "ok":
            findings = [_finding("ok", "slow", "未发现 ≥ 1.00 s 的慢 SQL 模式"),
                        _finding("info", "config", "慢查询日志未开启")]
        else:
            findings = [_finding("warn", "config", "performance_schema 未开启，无法统计 SQL 模式")]
    if patterns is None:
        n_pat = 6 if status == "risk" else (2 if status == "warn" else 0)
        patterns = [_ms_pattern(i) for i in range(n_pat)]
    if active is None:
        active = [
            {"user": "app", "host": "10.0.0.1:3306", "time_s": 8,
             "query": "SELECT * FROM orders WHERE uid = 1"},
            {"user": "app", "host": "10.0.0.2:3306", "time_s": 1,
             "query": "SELECT 1"},
        ]
    return {
        "ok": True, "configured": True, "degraded": degraded,
        "meta": {"slow_query_log": slow_query_log, "performance_schema": performance_schema,
                 "long_query_time_s": 1.0, "version": "8.0.39"},
        "summary": {
            "status": status, "risks": 1 if status == "risk" else 0,
            "warns": 1 if status in ("risk", "warn") else 0,
            "headline": ("慢 SQL 模式 6 个（占累计执行耗时 60.0%）；"
                         "无索引 20 次 / 全表扫描 30 次") if status == "risk" else (
                             "慢 SQL 模式 2 个（占累计执行耗时 10.0%）" if status == "warn" else (
                                 "未发现 ≥ 1.00 s 的慢 SQL 模式" if status == "ok"
                                 else "performance_schema 未开启")),
            "digest_available": digest_available, "digest_patterns": 50,
            "digest_calls": 10000, "digest_total_ms": 1200000.0,
            "slow_patterns": 6 if status == "risk" else (2 if status == "warn" else 0),
            "slow_pattern_time_share_pct": 60.0 if status == "risk" else 10.0,
            "slow_queries": slow, "slow_queries_per_hour": 0.5,
            "long_query_time_s": 1.0, "slow_query_log": slow_query_log,
            "performance_schema": performance_schema,
            "uptime_seconds": 30 * 86400, "qps": 12.5,
            "threads_connected": 10, "max_connections": 151,
            "connection_usage_pct": 6.6, "active_queries": 2,
            "slow_active_queries": 1, "longest_active_seconds": 8.0,
        },
        "findings": findings, "patterns": patterns, "active": active,
        "errors": errors or [],
    }


class InspectionSlowQueryTests(unittest.TestCase):
    def test_clickhouse_risk_detail_important_first(self):
        res = _ck_res("risk")
        with mock.patch.object(server, "_cap_ck_slow_run", return_value=res) as run:
            chk = server._inspection_clickhouse_slow_check(
                ENV, 60, thresholds={"ClickHouse 慢查询": {"threshold_ms": 2000}})
        run.assert_called_once_with(ENV, {"minutes": 60, "threshold_ms": 2000})
        self.assertEqual(chk["state"], "bad")
        self.assertEqual(chk["method"], "api")
        d = chk["detail"]
        self.assertTrue(d.startswith("ClickHouse 慢查询异常（风险 1 项 / 提醒 2 项）："), d)
        self.assertLess(d.index("慢查询 100 次"), d.index("Top 慢 SQL"))
        self.assertLess(d.index("Top 慢 SQL"), d.index("当前运行慢查询"))
        self.assertLess(d.index("当前运行慢查询"), d.index("背景："))
        self.assertIn("Top 慢 SQL（共 6 个慢模式）", d)
        self.assertIn("SELECT * FROM t0 WHERE id = ?", d)
        self.assertNotIn("t3 WHERE", d)   # 只列前 3 个模式
        self.assertIn("另有 3 个", d)
        self.assertIn("u1@n1 12.5s SELECT sleep(13)", d)
        self.assertIn("统计窗口 最近 1 小时", d)
        self.assertIn("query_log 共 1,000 次查询", d)
        self.assertIn("P95 4.00 s / P99 6.00 s / 最大 8.00 s", d)
        self.assertLess(len(d), 2500)
        self.assertIn("平台容量分析 → ClickHouse 慢查询", chk["action"])
        self.assertIn("Top 慢 SQL", chk["action"])

    def test_clickhouse_window_mapping_and_states(self):
        ok = _ck_res("ok", total=500, slow=0, failed=0,
                     patterns=[], active=[], findings=[_finding("ok", "slow", "正常")])
        calls = []

        def fake(env, body):
            calls.append(body)
            return ok
        with mock.patch.object(server, "_cap_ck_slow_run", side_effect=fake):
            for mins, want in ((30, 60), (60, 60), (180, 360), (360, 360),
                               (720, 1440), (10080, 1440)):
                chk = server._inspection_clickhouse_slow_check(ENV, mins, thresholds={})
                self.assertEqual(chk["state"], "ok")
                self.assertIn("ClickHouse 慢查询正常", chk["detail"])
                self.assertEqual(calls[-1], {"minutes": want, "threshold_ms": 1000})
                self.assertEqual(calls[-1]["minutes"], want)
        # warn：query_log 不可用
        warn = _ck_res("warn", source_available=False, total=0, slow=0, failed=0,
                       patterns=[], active=[])
        with mock.patch.object(server, "_cap_ck_slow_run", return_value=warn):
            chk = server._inspection_clickhouse_slow_check(ENV, 60, thresholds={})
        self.assertEqual(chk["state"], "warn")
        self.assertIn("query_log 不可用", chk["detail"])
        self.assertIn("system.query_log 不可用", chk["detail"])
        self.assertIn("query_log / log_queries 配置", chk["action"])
        # unknown：窗口内无查询
        unknown = _ck_res("unknown", total=0, slow=0, failed=0,
                          patterns=[], active=[],
                          findings=[_finding("info", "slow", "窗口内无查询记录")])
        with mock.patch.object(server, "_cap_ck_slow_run", return_value=unknown):
            chk = server._inspection_clickhouse_slow_check(ENV, 60, thresholds={})
        self.assertEqual(chk["state"], "unknown")
        self.assertIn("没有查询记录", chk["detail"])
        # degraded 但 status=ok → unknown
        degraded = _ck_res("ok", total=100, slow=0, failed=0, patterns=[], active=[],
                           degraded=True, errors=["trend：timeout"],
                           findings=[_finding("ok", "slow", "正常")])
        with mock.patch.object(server, "_cap_ck_slow_run", return_value=degraded):
            chk = server._inspection_clickhouse_slow_check(ENV, 60, thresholds={})
        self.assertEqual(chk["state"], "unknown")
        self.assertIn("部分统计查询失败", chk["detail"])
        # 未配置 → na；已配置但失败 → unknown；异常 → unknown
        with mock.patch.object(server, "_cap_ck_slow_run",
                               return_value={"ok": False, "configured": False,
                                             "error": "未配置 ClickHouse 连接"}):
            chk = server._inspection_clickhouse_slow_check(ENV, 60, thresholds={})
        self.assertEqual(chk["state"], "na")
        self.assertIn("未配置", chk["detail"])
        with mock.patch.object(server, "_cap_ck_slow_run",
                               return_value={"ok": False, "configured": True,
                                             "error": "kubectl 未启用"}):
            chk = server._inspection_clickhouse_slow_check(ENV, 60, thresholds={})
        self.assertEqual(chk["state"], "unknown")
        self.assertIn("kubectl 未启用", chk["detail"])
        with mock.patch.object(server, "_cap_ck_slow_run", side_effect=RuntimeError("boom")):
            chk = server._inspection_clickhouse_slow_check(ENV, 60, thresholds={})
        self.assertEqual(chk["state"], "unknown")
        self.assertIn("boom", chk["detail"])

    def test_mysql_risk_detail_and_cumulative_background(self):
        res = _ms_res("risk", slow_query_log=False)
        with mock.patch.object(server, "_cap_mysql_slow_run", return_value=res) as run:
            chk = server._inspection_mysql_slow_check(
                ENV, thresholds={"MySQL 慢查询": {"threshold_ms": 1500}})
        run.assert_called_once_with(ENV, {"threshold_ms": 1500})
        self.assertEqual(chk["state"], "bad")
        d = chk["detail"]
        self.assertTrue(d.startswith("MySQL 慢查询异常（风险 1 项 / 提醒 1 项）："), d)
        self.assertLess(d.index("慢 SQL 模式 6 个"), d.index("Top 慢 SQL"))
        self.assertLess(d.index("Top 慢 SQL"), d.index("当前运行慢查询"))
        self.assertLess(d.index("当前运行慢查询"), d.index("背景："))
        self.assertIn("Top 慢 SQL（共 6 个慢模式）", d)
        self.assertIn("另有 3 个", d)
        self.assertIn("SELECT * FROM orders WHERE uid = ?", d)
        self.assertIn("全表扫描", d)
        self.assertIn("app@10.0.0.1:3306 8s SELECT * FROM orders", d)
        self.assertIn("累计统计（实例运行 30 天）", d)
        self.assertIn("Slow_queries 累计 12 次（约 0.50 次/小时，long_query_time=1s）", d)
        self.assertIn("slow_query_log 未开启", d)
        self.assertIn("当前连接 10/151（6.6%）", d)
        self.assertLess(len(d), 2500)
        self.assertIn("平台容量分析 → MySQL 慢查询", chk["action"])

    def test_mysql_states_and_errors(self):
        ok = _ms_res("ok", slow=0, slow_query_log=False, patterns=[], active=[
            {"user": "app", "host": "h", "time_s": 0, "query": "SELECT 1"}])
        with mock.patch.object(server, "_cap_mysql_slow_run", return_value=ok):
            chk = server._inspection_mysql_slow_check(ENV, thresholds={})
        self.assertEqual(chk["state"], "ok")
        self.assertIn("MySQL 慢查询正常", chk["detail"])
        self.assertIn("slow_query_log 未开启", chk["detail"])
        self.assertIn("slow_query_log", chk["action"])
        warn = _ms_res("warn", slow_query_log=True)
        with mock.patch.object(server, "_cap_mysql_slow_run", return_value=warn):
            chk = server._inspection_mysql_slow_check(ENV, thresholds={})
        self.assertEqual(chk["state"], "warn")
        self.assertIn("MySQL 慢查询提醒", chk["detail"])
        unknown = _ms_res("unknown", digest_available=False, performance_schema=False,
                          slow_query_log=False, patterns=[], active=[])
        with mock.patch.object(server, "_cap_mysql_slow_run", return_value=unknown):
            chk = server._inspection_mysql_slow_check(ENV, thresholds={})
        self.assertEqual(chk["state"], "unknown")
        self.assertIn("performance_schema 未开启", chk["detail"])
        self.assertIn("performance_schema=ON", chk["action"])
        degraded = _ms_res("ok", slow=0, slow_query_log=True, patterns=[], active=[],
                           degraded=True, errors=["by_user：timeout"])
        with mock.patch.object(server, "_cap_mysql_slow_run", return_value=degraded):
            chk = server._inspection_mysql_slow_check(ENV, thresholds={})
        self.assertEqual(chk["state"], "unknown")
        self.assertIn("部分查询失败", chk["detail"])
        with mock.patch.object(server, "_cap_mysql_slow_run",
                               return_value={"ok": False, "configured": False,
                                             "error": "未找到 MySQL 组件配置"}):
            chk = server._inspection_mysql_slow_check(ENV, thresholds={})
        self.assertEqual(chk["state"], "na")
        with mock.patch.object(server, "_cap_mysql_slow_run",
                               return_value={"ok": False, "configured": True,
                                             "error": "Access denied"}):
            chk = server._inspection_mysql_slow_check(ENV, thresholds={})
        self.assertEqual(chk["state"], "unknown")
        self.assertIn("Access denied", chk["detail"])
        with mock.patch.object(server, "_cap_mysql_slow_run", side_effect=RuntimeError("boom")):
            chk = server._inspection_mysql_slow_check(ENV, thresholds={})
        self.assertEqual(chk["state"], "unknown")
        self.assertIn("boom", chk["detail"])

    def test_registry_thresholds_and_platform_task_order(self):
        self.assertEqual(len(server.INSPECTION_CHECK_NAMES), 30)
        self.assertIn(("web", "ClickHouse 慢查询"), server.INSPECTION_CHECK_ITEMS)
        self.assertIn(("web", "MySQL 慢查询"), server.INSPECTION_CHECK_ITEMS)
        self.assertEqual(
            [n for n, _ in server._INSPECTION_PLATFORM_TASK_DEFS],
            ["流量分发策略健康", "ClickHouse 容量与保留", "ClickHouse 慢查询",
             "开源组件运行状态", "MySQL 慢查询", "Server 队列与查询延迟"])
        view = server._inspection_threshold_items_view()
        self.assertEqual(len(view), 30)
        self.assertEqual([x["name"] for x in view if not x["fields"]], ["时间同步"])
        by = {x["name"]: x for x in view}
        for name in ("ClickHouse 慢查询", "MySQL 慢查询"):
            f = by[name]["fields"][0]
            self.assertEqual(f["key"], "threshold_ms")
            self.assertEqual(f["default"], 1000)
            self.assertEqual(f["unit"], "ms")
        # 阈值校验支持覆盖
        f, err = server._inspection_threshold_fields(
            {"check_thresholds": {"ClickHouse 慢查询": {"threshold_ms": 2000},
                                  "MySQL 慢查询": {"threshold_ms": 1500}}}, ENV)
        self.assertIsNone(err)
        self.assertEqual(f["checkThresholds"],
                         {"ClickHouse 慢查询": {"threshold_ms": 2000},
                          "MySQL 慢查询": {"threshold_ms": 1500}})
        _, err2 = server._inspection_threshold_fields(
            {"check_thresholds": {"ClickHouse 慢查询": {"threshold_ms": 99}}}, ENV)
        self.assertIsNotNone(err2)

    def test_platform_checks_include_slow_and_isolate_failures(self):
        names = ["流量分发策略健康", "ClickHouse 容量与保留", "ClickHouse 慢查询",
                 "开源组件运行状态", "MySQL 慢查询", "Server 队列与查询延迟"]
        dummies = {n: server._insp_check("web", n, "ok", "x") for n in names}
        dummies["MySQL 慢查询"] = server._insp_check("web", "MySQL 慢查询", "warn", "mysql warn")
        with mock.patch.object(server, "_inspection_npb_health_check",
                               return_value=dummies["流量分发策略健康"]), \
                mock.patch.object(server, "_inspection_clickhouse_check",
                                  return_value=dummies["ClickHouse 容量与保留"]), \
                mock.patch.object(server, "_inspection_clickhouse_slow_check",
                                  return_value=dummies["ClickHouse 慢查询"]), \
                mock.patch.object(server, "_inspection_component_check",
                                  side_effect=RuntimeError("boom")), \
                mock.patch.object(server, "_inspection_mysql_slow_check",
                                  return_value=dummies["MySQL 慢查询"]), \
                mock.patch.object(server, "_inspection_server_queue_check",
                                  return_value=dummies["Server 队列与查询延迟"]):
            out = server._run_platform_checks(ENV, 60)
        self.assertEqual([x["name"] for x in out], names)
        comp = [x for x in out if x["name"] == "开源组件运行状态"][0]
        self.assertEqual(comp["state"], "unknown")
        self.assertIn("boom", comp["detail"])
        self.assertEqual([x for x in out if x["name"] == "MySQL 慢查询"][0]["state"], "warn")
        self.assertEqual([x for x in out if x["name"] == "ClickHouse 慢查询"][0]["state"], "ok")

    def test_report_and_docs_cover_30_checks(self):
        run = {
            "id": "run_x", "env_id": "e", "env_name": "Env", "generated_at": 1798676026228,
            "version": "0.423", "trigger": "manual", "minutes": 60,
            "checks": [
                {"kind": "web", "name": "ClickHouse 慢查询", "state": "bad",
                 "detail": "ClickHouse 慢查询异常（风险 1 项 / 提醒 0 项）：慢查询 10 次；背景：统计窗口 最近 1 小时。",
                 "action": "完整 SQL 见平台容量分析 → ClickHouse 慢查询。", "method": "api"},
                {"kind": "web", "name": "MySQL 慢查询", "state": "warn",
                 "detail": "MySQL 慢查询提醒（风险 0 项 / 提醒 1 项）：慢 SQL 模式 2 个；背景：累计统计。",
                 "action": "完整 SQL 见平台容量分析 → MySQL 慢查询。", "method": "api"},
            ],
            "summary": {"total": 2, "counts": {"bad": 1, "warn": 1, "ok": 0, "manual": 0,
                                               "unknown": 0, "na": 0},
                        "conclusion": {"level": "bad", "text": "发现异常"}},
            "server": {"enabled": False},
        }
        html = report_render.render_inspection_html(run)
        self.assertIn("ClickHouse 慢查询", html)
        self.assertIn("MySQL 慢查询", html)
        self.assertIn("0.423 起新增 ClickHouse / MySQL 慢查询后为 30 项", html)
        with open(os.path.join(ROOT, "static", "inspection.html"), encoding="utf-8") as fh:
            insp = fh.read()
        self.assertIn("30 项明细", insp)
        with open(os.path.join(ROOT, "static", "help-content.html"), encoding="utf-8") as fh:
            help_html = fh.read()
        for snippet in ("数据库慢查询巡检（0.423 起）", "ClickHouse 慢查询", "MySQL 慢查询",
                        "共 30 项", "其余 29 项均可设置"):
            self.assertIn(snippet, help_html)
        for path in ("static/index.html", "static/landing.html"):
            with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
                self.assertIn("30 项", fh.read())


if __name__ == "__main__":
    unittest.main(verbosity=2)
