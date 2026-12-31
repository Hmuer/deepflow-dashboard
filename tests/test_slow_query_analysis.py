"""慢查询分析（ClickHouse / MySQL）后端与静态回归测试（无网络 / 无外部容器）。"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ["DF_DATA_DIR"] = tempfile.mkdtemp(prefix="df-slow-test-")

import server  # noqa: E402


def _read(path):
    with open(os.path.join(ROOT, path), "r", encoding="utf-8") as fh:
        return fh.read()


ENV = {"id": "demo", "name": "DeepFlow Demo"}

CK_QCOLS = (
    "event_date", "event_time", "type", "query_duration_ms", "is_initial_query",
    "normalized_query_hash", "query", "query_kind", "current_database", "user",
    "client_name", "read_rows", "read_bytes", "written_rows", "written_bytes",
    "result_rows", "memory_usage", "exception_code", "exception", "log_comment",
    "tables",
)
CK_PCOLS = (
    "is_initial_query", "user", "query_id", "client_name", "query_kind",
    "elapsed", "read_rows", "read_bytes", "memory_usage", "query",
)


def _ck_summary_row():
    return {
        "total_queries": "100", "slow_queries": "12", "very_slow_queries": "4",
        "extreme_queries": "1", "failed_queries": "2", "total_duration_ms": "50000",
        "slow_duration_ms": "30000", "avg_duration_ms": "500", "p50_ms": "100",
        "p95_ms": "1500", "p99_ms": "4000", "max_duration_ms": "4000",
        "timeout_queries": "1", "memory_limit_queries": "0",
        "concurrency_limit_queries": "0", "read_rows": "10000", "read_bytes": "1048576",
        "written_rows": "0", "written_bytes": "0", "result_rows": "100",
        "max_memory_bytes": str(2 * 1024 ** 3), "p95_memory_bytes": str(512 * 1024 ** 2),
        "high_memory_queries": "1", "users": "2", "clients": "2",
        "log_from": "2026-01-01 00:00:00", "log_to": "2026-01-01 12:00:00",
    }


def _ck_patterns_row():
    return {
        "hash": "123456789", "calls": "100", "slow_calls": "10", "failed_calls": "2",
        "total_ms": "30000", "avg_ms": "500", "p95_ms": "1500", "max_ms": "4000",
        "first_seen": "2026-01-01 00:00:00", "last_seen": "2026-01-01 12:00:00",
        "sample_query": "SELECT * FROM deepflow.flow_log WHERE time > now() - INTERVAL 1 HOUR",
        "query_kind": "Select", "database": "deepflow", "read_rows": "6000000",
        "read_bytes": str(3 * 1024 ** 3), "written_rows": "0", "written_bytes": "0",
        "result_rows": "600", "max_memory_bytes": str(2 * 1024 ** 3),
        "exc_code": "159", "exc_text": "Timeout exceeded",
        "users": "default, deepflow", "clients": "ClickHouse client, curl",
        "tables": "deepflow.flow_log, deepflow.flow_metrics",
    }


def _ck_dims_rows():
    base = {"slow_calls": "10", "failed_calls": "2", "total_ms": "30000",
            "avg_ms": "500", "p95_ms": "1500", "max_ms": "4000",
            "read_bytes": "1048576", "max_memory_bytes": "1048576"}
    return [
        dict(base, dim="kind", name="Select", calls="60"),
        dict(base, dim="kind", name="Insert", calls="40"),
        dict(base, dim="user", name="default", calls="80"),
        dict(base, dim="client", name="", calls="10"),
        dict(base, dim="database", name="", calls="5"),
        dict(base, dim="table", name="deepflow.flow_log", calls="70"),
        dict(base, dim="table", name="", calls="3"),
    ]


def _ck_trend_rows():
    return [
        {"bucket_ts": 1767225600, "total": "60", "slow": "10", "failed": "2",
         "avg_ms": "500", "p95_ms": "1500", "max_ms": "4000", "total_ms": "30000"},
        {"bucket_ts": 1767229200, "total": "40", "slow": "2", "failed": "0",
         "avg_ms": "300", "p95_ms": "800", "max_ms": "1000", "total_ms": "12000"},
    ]


def _ck_active_rows():
    return [{
        "node": "ck-0", "query_id": "q1", "user": "default",
        "client": "ClickHouse client", "query_kind": "Select", "elapsed_s": 12.3,
        "read_rows": "1000", "read_bytes": "1048576", "memory_bytes": "1048576",
        "query": "SELECT count() FROM deepflow.flow_log WHERE time > now() - INTERVAL 1 HOUR",
    }]


def _ck_run(overrides=None, qcols=CK_QCOLS, pcols=CK_PCOLS):
    """返回 mock 的 _ck_cluster_run；可覆盖某类查询的返回值/异常。"""
    overrides = overrides or {}

    def fake(ctx, sql, params=None):
        s = str(sql)
        if "FROM system.columns" in s and "query_log" in s:
            if overrides.get("qcols_error"):
                raise overrides["qcols_error"]
            return {"data": [{"name": c} for c in qcols]}
        if "FROM system.columns" in s and "processes" in s:
            return {"data": [{"name": c} for c in pcols]}
        if "FROM system.settings" in s:
            return {"data": [
                {"name": "log_queries", "value": overrides.get("log_queries", "1")},
                {"name": "log_queries_min_query_duration_ms",
                 "value": str(overrides.get("log_min_duration_ms", 0))},
                {"name": "log_queries_min_type", "value": "QUERY_START"},
            ]}
        if s.startswith("SELECT version()"):
            return {"data": [{"version": "24.8.14.39"}]}
        if "FROM clusterAllReplicas" in s and "system.processes" in s:
            if overrides.get("active_error"):
                raise overrides["active_error"]
            return {"data": overrides.get("active", _ck_active_rows())}
        if "count() AS total_queries" in s:
            return {"data": [overrides.get("summary", _ck_summary_row())]}
        if "GROUP BY normalized_query_hash" in s:
            return {"data": overrides.get("patterns", [_ck_patterns_row()])}
        if "UNION ALL" in s:
            return {"data": overrides.get("dims", _ck_dims_rows())}
        if "toStartOfInterval" in s:
            return {"data": overrides.get("trend", _ck_trend_rows())}
        if "system.query_log" in s and "WHERE 0" in s:
            raise server.ApiError("Code: 60. DB::Exception: Unknown table 'system.query_log'")
        raise AssertionError("unexpected CK SQL: " + s[:180])

    return fake


MYSQL_META = "8.0.39\tmysql-0\t3306\t1\t1\t1.000000\tFILE\t151\t134217728"
MYSQL_META_NOPS = "8.4.8\tmysql-0\t3306\t0\t0\t10.000000\tFILE\t151\t134217728"
MYSQL_DS = ("2\t100\t5000.000\t4000.000\t91000\t200\t10\t0\t12\t0\t2\t3\t1\t40.000\t2\t0\t"
            "2026-01-01 00:00:00\t2026-01-01 12:00:00")
MYSQL_DS_ZERO = ("0\t0\t0.000\t0.000\t0\t0\t0\t0\t0\t0\t0\t0\t0\t0.000\t0\t0\t\t")


def _digest_row(schema, digest, sql, calls, total, avg, max_ms, rows_ex, rows_sent,
                no_idx=0, tmp_disk=0, full_scan=0, sort_merge=0, lock_ms=0.0,
                errors=0):
    return "\t".join(str(x) for x in (
        schema, digest, sql, calls, total, avg, max_ms, rows_ex, rows_sent, 0,
        no_idx, 0, tmp_disk, 0, full_scan, 0, sort_merge, lock_ms, errors, 0,
        "2026-01-01 00:00:00", "2026-01-01 12:00:00"))


def _mysql_stdout(meta=MYSQL_META, ds=MYSQL_DS, digest_rows=None, q_rows=None,
                  active_rows=None, extra=None):
    digest_rows = digest_rows if digest_rows is not None else [
        _digest_row("deepflow", "d1", "SELECT * FROM t WHERE v = ?", 50, "3000.000",
                    "60.000", "4000.000", 90000, 100, no_idx=10, tmp_disk=2,
                    full_scan=12, sort_merge=1, lock_ms=40.0, errors=2),
        _digest_row("deepflow", "d2", "SELECT id FROM t WHERE id = ?", 50, "2000.000",
                    "40.000", "80.000", 1000, 100),
        # 本次分析查询自身，应被过滤
        _digest_row("deepflow", "self", "SELECT COUNT(*) AS df_slow_analysis_count "
                    "FROM performance_schema.events_statements_summary_by_digest",
                    9, "99.000", "11.000", "11.000", 9, 9),
    ]
    q_rows = q_rows if q_rows is not None else [
        "deepflow\td1\t1200.000\t3000.000", "deepflow\td2\t50.000\t70.000",
    ]
    active_rows = active_rows if active_rows is not None else [
        "7\troot\t10.0.0.1:3306\tdeepflow\tQuery\t8\tSending data\tSELECT * FROM t WHERE v = 1",
    ]
    sec = {
        "meta": [meta],
        "consumers": ["statements_digest\tYES"],
        "status": [
            "Uptime\t3600", "Questions\t36000", "Slow_queries\t5",
            "Threads_connected\t10", "Threads_running\t2", "Max_used_connections\t25",
            "Innodb_row_lock_waits\t0", "Innodb_row_lock_time_avg\t0",
            "Innodb_buffer_pool_read_requests\t100000", "Innodb_buffer_pool_reads\t500",
            "Aborted_clients\t0", "Aborted_connects\t0",
        ],
        "digest_summary": [ds],
        "digest": digest_rows,
        "digest_max": digest_rows,
        "digest_scan": digest_rows,
        "digest_q": q_rows,
        "by_schema": ["deepflow\t2\t100\t5000.000\t91000\t10\t40.000\t2"],
        "by_user": ["root\t100\t5000.000\t4000.000"],
        "processlist": active_rows,
    }
    if extra:
        sec.update(extra)
    lines = []
    for name, rows in sec.items():
        lines.append("@@CM_SECTION:" + name)
        lines.extend(rows)
    lines.append("@@CM_SECTION:done")
    return "\n".join(lines) + "\n"


class SlowThresholdTests(unittest.TestCase):
    def test_threshold_and_window_normalization(self):
        for bad in (1e999, float("inf"), float("-inf"), "inf", "nan", None, "abc", 50, 60001):
            self.assertEqual(server._cap_slow_threshold(bad), 1000, repr(bad))
            self.assertEqual(server._cap_slow_window(bad), 1440, repr(bad))
        self.assertEqual(server._cap_slow_threshold("500"), 500)
        self.assertEqual(server._cap_slow_threshold(60000), 60000)
        for minutes in (60, 360, 1440, 10080):
            self.assertEqual(server._cap_slow_window(minutes), minutes)
        self.assertEqual(server._cap_slow_window_label(1440), "最近 24 小时")


class ClickHouseSlowTests(unittest.TestCase):
    def test_summary_empty_and_patterns_dims_trend_active_parsers(self):
        self.assertEqual(server._ck_slow_summary_from_row({}, 1000)["log_from"], "")
        summary = server._ck_slow_summary_from_row(_ck_summary_row(), 1000)
        self.assertEqual(summary["total_queries"], 100)
        self.assertEqual(summary["slow_ratio_pct"], 12.0)
        self.assertEqual(summary["p95_ms"], 1500.0)
        self.assertEqual(summary["max_memory_bytes"], 2 * 1024 ** 3)

        patterns = server._ck_slow_parse_patterns({"data": [_ck_patterns_row()]}, summary, 1000)
        self.assertEqual(len(patterns), 1)
        p = patterns[0]
        self.assertTrue(p["is_slow"])
        self.assertTrue(p["has_failure"])
        self.assertEqual(p["time_share_pct"], 60.0)
        self.assertEqual(p["users"], ["default", "deepflow"])
        self.assertIn("heavy_read", p["flags"])
        self.assertIn("high_freq", p["flags"])
        self.assertIn("high_memory", p["flags"])
        self.assertIn("failed", p["flags"])

        dims = server._ck_slow_parse_dims({"data": _ck_dims_rows()}, summary)
        self.assertEqual(len(dims["table"]), 1)
        self.assertTrue(any(x["name"] == "（未识别）" for x in dims["client"]))
        self.assertTrue(any(x["name"] == "（未指定）" for x in dims["database"]))

        trend = server._ck_slow_parse_trend({"data": _ck_trend_rows()}, 5)
        self.assertEqual(len(trend), 13)
        self.assertTrue(trend[0]["label"])
        self.assertEqual(trend[1]["total"], 0)
        self.assertEqual(trend[0]["slow"], 10)

        active = server._ck_slow_parse_active({"data": _ck_active_rows()}, 1000)
        self.assertEqual(active[0]["elapsed_s"], 12.3)

    def test_findings_risk_warn_and_filtered(self):
        summary = server._ck_slow_summary_from_row(_ck_summary_row(), 1000)
        summary.update({"ratio_reliable": True, "total_queries": 100, "slow_queries": 12,
                        "slow_ratio_pct": 12.0, "slow_duration_ms": 30000.0,
                        "slow_duration_ratio_pct": 60.0, "failed_queries": 2,
                        "failed_ratio_pct": 2.0, "timeout_queries": 1,
                        "max_memory_bytes": 2 * 1024 ** 3, "high_memory_queries": 1,
                        "p95_ms": 1500.0, "max_ms": 4000.0, "active_queries": 1,
                        "slow_active_queries": 1, "longest_active_seconds": 12.3,
                        "very_slow_queries": 4, "extreme_queries": 1,
                        "total_duration_ms": 50000.0})
        patterns = server._ck_slow_parse_patterns({"data": [_ck_patterns_row()]}, summary, 1000)
        dims = {"kind": [], "user": [], "client": [], "database": [], "table": []}
        trend = server._ck_slow_parse_trend({"data": _ck_trend_rows()}, 60)
        active = server._ck_slow_parse_active({"data": _ck_active_rows()}, 1000)
        meta = {"log_queries": True, "log_min_duration_ms": 0, "log_min_type": "QUERY_START",
                "logging_filtered": False, "minutes": 1440}
        source = {"available": True, "reason": ""}
        findings = server._cap_ck_slow_findings(summary, patterns, dims, trend, active,
                                                meta, source, 1000, [])
        levels = {(f["level"], f["category"]) for f in findings}
        self.assertIn(("risk", "slow"), levels)
        self.assertIn(("warn", "active"), levels)
        self.assertIn(("warn", "memory"), levels)
        self.assertIn(("warn", "top"), levels)
        self.assertTrue(any(f["category"] == "peak" for f in findings))
        pack = server._cap_slow_pack_findings(findings, "fallback")
        self.assertEqual(pack["status"], "risk")
        self.assertTrue(pack["advice"])

        # 日志过滤时：占比不单独判 risk；extreme>=3 判 risk
        s2 = dict(summary)
        s2.update({"ratio_reliable": False, "slow_queries": 12, "extreme_queries": 0,
                   "slow_ratio_pct": 12.0, "failed_queries": 0, "active_queries": 0,
                   "slow_active_queries": 0, "high_memory_queries": 0,
                   "max_memory_bytes": 0, "p95_ms": 100.0, "max_ms": 200.0})
        meta2 = dict(meta, logging_filtered=True, log_min_duration_ms=500)
        f2 = server._cap_ck_slow_findings(s2, [], dims, [], [], meta2, source, 1000, [])
        slow2 = [f for f in f2 if f["category"] == "slow"][0]
        self.assertEqual(slow2["level"], "warn")
        s3 = dict(s2, extreme_queries=3)
        f3 = server._cap_ck_slow_findings(s3, [], dims, [], [], meta2, source, 1000, [])
        self.assertEqual([f for f in f3 if f["category"] == "slow"][0]["level"], "risk")

    def test_ck_run_success_and_sql_fragments(self):
        captured = []

        def fake(ctx, sql, params=None):
            captured.append(str(sql))
            return _ck_run()(ctx, sql, params)

        with mock.patch.object(server, "_ck_component_source_view",
                               return_value={"configured": True, "mode": "ssh"}), \
                mock.patch.object(server, "_ck_cluster_context",
                                  return_value={"env": ENV, "cfg": {"mode": "ssh"},
                                                "dep": {}, "access": {}, "mode": "ssh",
                                                "conn": {"host": "127.0.0.1"}}), \
                mock.patch.object(server, "_ck_cluster_meta",
                                  return_value={"cluster": "default",
                                                "shards": [{"shard": 1, "replica": 1}]}), \
                mock.patch.object(server, "_ck_cluster_run", side_effect=fake):
            out = server._cap_ck_slow_run(ENV, {"minutes": 1440, "threshold_ms": 1000})
        self.assertTrue(out["ok"])
        self.assertTrue(out["available"])
        self.assertFalse(out["degraded"])
        self.assertIsInstance(out["elapsed_ms"], int)
        self.assertGreaterEqual(out["elapsed_ms"], 0)
        self.assertEqual(out["summary"]["total_queries"], 100)
        self.assertEqual(len(out["patterns"]), 1)
        self.assertEqual(len(out["trend"]), 2)
        self.assertEqual(len(out["active"]), 1)
        self.assertEqual(out["mode"], "ssh")
        joined = "\n".join(captured)
        for snippet in ("clusterAllReplicas", "is_initial_query = 1",
                        "toString(type) IN", "log_comment", "normalized_query_hash",
                        "toStartOfInterval", "system.processes", "elapsed >= 0.2",
                        "is_initial_query = 1", "max_execution_time"):
            self.assertIn(snippet, joined)

    def test_ck_run_degraded_and_errors(self):
        with mock.patch.object(server, "_ck_component_source_view",
                               return_value={"configured": True, "mode": "ssh"}), \
                mock.patch.object(server, "_ck_cluster_context",
                                  return_value={"env": ENV, "cfg": {"mode": "ssh"},
                                                "dep": {}, "access": {}, "mode": "ssh",
                                                "conn": {"host": "127.0.0.1"}}), \
                mock.patch.object(server, "_ck_cluster_meta",
                                  return_value={"cluster": "default",
                                                "shards": [{"shard": 1, "replica": 1}]}), \
                mock.patch.object(server, "_ck_cluster_run",
                                  side_effect=_ck_run(qcols=())):
            out = server._cap_ck_slow_run(ENV, {"minutes": 60})
        self.assertTrue(out["ok"])
        self.assertFalse(out["available"])
        self.assertTrue(out["degraded"])
        self.assertEqual(out["summary"]["total_queries"], 0)
        self.assertEqual(len(out["active"]), 1)
        self.assertTrue(any(f["category"] == "config" for f in out["findings"]))

        with mock.patch.object(server, "_ck_component_source_view",
                               return_value={"configured": False}), \
                mock.patch.object(server, "_ck_cluster_context",
                                  side_effect=server.ApiError("未找到 ClickHouse 组件配置")):
            out2 = server._cap_ck_slow_run(ENV, {})
        self.assertFalse(out2["ok"])
        self.assertFalse(out2["configured"])
        self.assertIn("ClickHouse", out2["error"])
        self.assertNotIn("password", json.dumps(out2, ensure_ascii=False))


class MysqlSlowTests(unittest.TestCase):
    def test_parse_summary_findings_and_self_filter(self):
        parsed = server._cap_mysql_slow_parse(_mysql_stdout(), 1000)
        self.assertEqual(parsed["meta_error"], "")
        self.assertTrue(parsed["digest_available"])
        self.assertEqual(parsed["digest_summary"]["patterns"], 2)
        self.assertEqual(parsed["digest_summary"]["calls"], 100)
        self.assertEqual(len(parsed["patterns"]), 2)
        self.assertFalse(any(p["digest"] == "self" for p in parsed["patterns"]))
        p1 = next(p for p in parsed["patterns"] if p["digest"] == "d1")
        self.assertTrue(p1["is_slow"])
        self.assertIn("slow_p95", p1["flags"])
        self.assertIn("slow_max", p1["flags"])
        self.assertIn("slow_max", p1["flags"])
        self.assertIn("no_index", p1["flags"])
        self.assertIn("tmp_disk", p1["flags"])
        self.assertIn("full_scan", p1["flags"])
        self.assertLessEqual(p1["p95_ms"], p1["max_ms"])
        self.assertEqual(len(parsed["active"]), 1)
        self.assertEqual(parsed["active"][0]["time_s"], 8)

        summary = server._cap_mysql_slow_summary(parsed, 1000)
        self.assertEqual(summary["slow_queries"], 5)
        self.assertEqual(summary["slow_patterns"], 1)
        self.assertEqual(summary["slow_pattern_time_ms"], 3000.0)
        self.assertEqual(summary["connection_usage_pct"], 6.62)
        self.assertEqual(summary["buffer_pool_hit_pct"], 99.5)
        self.assertEqual(summary["rows_examined_per_sent"], 455.0)
        self.assertEqual(summary["active_queries"], 1)
        self.assertEqual(summary["slow_active_queries"], 1)
        findings = server._cap_mysql_slow_findings(parsed, summary, 1000)
        cats = {f["category"] for f in findings}
        self.assertIn("slow", cats)
        self.assertIn("scan", cats)
        self.assertIn("active", cats)
        self.assertNotIn("lock", cats)  # 微小锁耗不误报
        self.assertTrue(any(f["level"] == "warn" for f in findings))

    def test_ps_off_and_57_p95_note(self):
        parsed = server._cap_mysql_slow_parse(
            _mysql_stdout(meta=MYSQL_META_NOPS, ds=MYSQL_DS_ZERO, digest_rows=[],
                          q_rows=[], active_rows=[]), 1000)
        self.assertFalse(parsed["digest_available"])
        self.assertEqual(parsed["errors"], [])
        self.assertEqual(parsed["notes"], [])
        summary = server._cap_mysql_slow_summary(parsed, 1000)
        findings = server._cap_mysql_slow_findings(parsed, summary, 1000)
        self.assertTrue(any("performance_schema 未开启" in f["title"] for f in findings))

        parsed2 = server._cap_mysql_slow_parse(
            _mysql_stdout(extra={"digest_q": [
                "ERROR 1054 (42S22) at line 1: Unknown column 'QUANTILE_95' in 'field list'"]}),
            1000)
        self.assertFalse(parsed2["p95_available"])
        self.assertTrue(any("8.0.2+" in n for n in parsed2["notes"]))
        self.assertEqual(parsed2["errors"], [])

    def test_run_success_no_secret_and_max_output(self):
        captured = {}

        def fake_exec(env, key, dep, cfg, access, source, max_stdout=60000, output_limit=None):
            captured.update({"cfg": cfg, "max_stdout": max_stdout,
                             "output_limit": output_limit, "source": source})
            return {"ok": True, "stdout": _mysql_stdout(), "stderr": "", "exit_code": 0,
                    "elapsed_ms": 123, "target": "deepflow/mysql-0 @ 10.0.0.1",
                    "truncated": False, "error": "", "mode": "kubectl_exec"}

        stored = {"mysql": {"mode": "kubectl_exec", "pod": "mysql-0",
                            "conn_host": "127.0.0.1", "conn_port": "30130",
                            "conn_user": "root", "conn_password": "super-secret"}}
        cfg = {"mode": "kubectl_exec", "pod": "mysql-0", "namespace": "deepflow"}
        with mock.patch.object(server, "build_env_dependencies", return_value=({}, True)), \
                mock.patch.object(server, "_cm_env_record", return_value={"components": stored}), \
                mock.patch.object(server, "_cm_access_view", return_value={}), \
                mock.patch.object(server, "_cm_component_configs",
                                  return_value=[("mysql", {}, cfg)]), \
                mock.patch.object(server, "_cm_execute", side_effect=fake_exec):
            out = server._cap_mysql_slow_run(ENV, {"threshold_ms": 1000})
        self.assertTrue(out["ok"])
        self.assertTrue(out["available"])
        self.assertEqual(out["window"]["mode"], "cumulative")
        self.assertEqual(out["summary"]["slow_queries"], 5)
        self.assertEqual(out["mode"], "kubectl_exec")
        self.assertEqual(captured["max_stdout"], 8 * 1024 * 1024)
        self.assertEqual(captured["output_limit"], 8 * 1024 * 1024)
        self.assertIn("super-secret", captured["cfg"]["exec_command"])
        self.assertNotIn("super-secret", captured["cfg"]["command_display"])
        blob = json.dumps(out, ensure_ascii=False)
        self.assertNotIn("super-secret", blob)
        self.assertNotIn("command", out)

    def test_run_errors(self):
        with mock.patch.object(server, "build_env_dependencies", return_value=({}, True)), \
                mock.patch.object(server, "_cm_env_record", return_value={"components": {}}), \
                mock.patch.object(server, "_cm_access_view", return_value={}), \
                mock.patch.object(server, "_cm_component_configs", return_value=[]):
            out = server._cap_mysql_slow_run(ENV, {})
        self.assertFalse(out["ok"])
        self.assertFalse(out["configured"])
        self.assertIn("未找到 MySQL", out["error"])

        cfg = {"mode": "ssh"}
        with mock.patch.object(server, "build_env_dependencies", return_value=({}, True)), \
                mock.patch.object(server, "_cm_env_record",
                                  return_value={"components": {"mysql": {"conn_host": "127.0.0.1"}}}), \
                mock.patch.object(server, "_cm_access_view", return_value={}), \
                mock.patch.object(server, "_cm_component_configs",
                                  return_value=[("mysql", {}, cfg)]), \
                mock.patch.object(server, "_cm_execute", return_value={
                    "ok": True, "stdout": "@@CM_SECTION:meta\nERROR 1045 (28000): Access denied\n",
                    "stderr": "", "exit_code": 0, "elapsed_ms": 5, "target": "本机",
                    "truncated": False, "error": "", "mode": "ssh"}):
            out2 = server._cap_mysql_slow_run(ENV, {})
        self.assertFalse(out2["ok"])
        self.assertIn("Access denied", out2["error"])


class SlowStaticTests(unittest.TestCase):
    def test_routes_and_ui_contract(self):
        src = _read("server.py")
        for snippet in (
            'path == "/api/ops-tools/capacity/clickhouse/slow"',
            'path == "/api/ops-tools/capacity/mysql/slow"',
            "def _cap_ck_slow_run", "def _cap_mysql_slow_run",
            "def _cap_mysql_slow_parse", "def _cap_ck_slow_run",
            "clusterAllReplicas", "df_slow_query_analysis",
        ):
            self.assertIn(snippet, src)
        page = _read("static/ops-storage.html")
        ids = (
            "ckTabSlow", "ckPaneSlow", "ckSlowRange", "ckSlowThreshold", "ckSlowRunBtn",
            "ckSlowResult", "ckSlowKpis", "ckSlowFindings", "ckSlowAdvice",
            "ckSlowPatterns", "ckSlowSearch", "ckSlowTrendWrap", "ckSlowActiveTable",
            "ckSlowByKindTable", "ckSlowByUserTable", "ckSlowByClientTable",
            "ckSlowByDbTable", "ckSlowByTableTable", "ckSlowNotesBody",
            "capMysqlTabs", "capMysqlTabOverview", "capMysqlTabSlow",
            "capMysqlPaneOverview", "capMysqlPaneSlow", "capMysqlRunBtn",
            "capMysqlSlowThreshold", "capMysqlSlowRunBtn", "capMysqlSlowResult",
            "capMysqlSlowKpis", "capMysqlSlowFindings", "capMysqlSlowPatterns",
            "capMysqlSlowSearch", "capMysqlSlowSchemaTable", "capMysqlSlowUserTable",
            "capMysqlSlowActiveTable", "capMysqlSlowNotesBody",
            "ckRunBtn", "ckRefreshBtn", "ckTabs", "capMysqlConfigLink",
            "capMysqlConfigLink2",
        )
        for dom_id in ids:
            self.assertEqual(page.count('id="%s"' % dom_id), 1, dom_id)
        js = _read("static/ops-tools.js")
        for snippet in (
            "/api/ops-tools/capacity/clickhouse/slow",
            "/api/ops-tools/capacity/mysql/slow",
            'const CK_TABS = ["overview", "tables", "slow", "config"];',
            "mysql-slow", "mysql-overview", "function loadCkSlow", "function renderCkSlow",
            "function loadCapMysqlSlow", "function renderCapMysqlSlow",
            "function selectMysqlTab", "ckSlowPatterns", "mysqlSlowPatterns",
            "capSortValue", "capSortToggle", "capUpdateSortHeaders",
        ):
            self.assertIn(snippet, js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
