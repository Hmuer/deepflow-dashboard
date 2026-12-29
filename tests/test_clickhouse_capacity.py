"""ClickHouse cluster capacity backend tests (stdlib only, fake HTTP nodes)."""

import base64
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-ck-capacity-test-")
os.environ["DF_DATA_DIR"] = _TMP

import server  # noqa: E402


ENV = {"id": "demo", "name": "DeepFlow Demo"}
NOW = int(time.time())
PARTS_COLS = [
    "active", "database", "table", "engine", "bytes_on_disk", "rows", "partition",
    "disk_name",
    "min_time", "max_time", "min_date", "max_date", "delete_ttl_info_min",
    "delete_ttl_info_max", "data_compressed_bytes", "data_uncompressed_bytes",
]
TABLES_COLS = [
    "database", "name", "engine", "engine_full", "create_table_query",
    "partition_key", "sorting_key", "storage_policy",
]
DISKS_COLS = ["name", "path", "free_space", "total_space", "unreserved_space",
              "keep_free_space", "type"]


def iso(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def part_row(db, table, nbytes, rows=10, parts=1, pc=1, min_ts=None, max_ts=None,
             engine="MergeTree", del_min_ts=0, del_max_ts=0, bytes_24h=0,
             bytes_7d=0):
    min_ts = NOW - 2 * 86400 if min_ts is None else min_ts
    max_ts = NOW if max_ts is None else max_ts
    return {
        "database": db, "table": table, "engine": engine,
        "bytes": str(nbytes), "rows": str(rows), "parts": str(parts),
        "partition_count": str(pc),
        "compressed_bytes": str(max(1, nbytes // 3)),
        "uncompressed_bytes": str(nbytes),
        "min_partition": time.strftime("%Y%m%d", time.localtime(min_ts)),
        "max_partition": time.strftime("%Y%m%d", time.localtime(max_ts)),
        "range_min_time": iso(min_ts), "range_min_ts": str(int(min_ts)),
        "range_max_time": iso(max_ts), "range_max_ts": str(int(max_ts)),
        "range_min_date": "1970-01-01", "range_min_date_ts": "0",
        "range_max_date": "1970-01-01", "range_max_date_ts": "0",
        "delete_ttl_min": iso(del_min_ts) if del_min_ts else "1970-01-01 00:00:00",
        "delete_ttl_min_ts": str(int(del_min_ts or 0)),
        "delete_ttl_max": iso(del_max_ts) if del_max_ts else "1970-01-01 00:00:00",
        "delete_ttl_max_ts": str(int(del_max_ts or 0)),
        "bytes_24h": str(bytes_24h), "bytes_7d": str(bytes_7d),
    }


def table_row(db, name, engine="MergeTree", partition_key="toYYYYMMDD(time)",
              ttl="", extra_settings=""):
    ddl = ("CREATE TABLE %s.%s (`time` DateTime, `src` String, `bytes` UInt64) "
           "ENGINE = %s PARTITION BY %s ORDER BY (time, src) %s SETTINGS "
           "index_granularity = 8192%s" % (
               db, name, engine, partition_key, ttl, extra_settings))
    return {
        "database": db, "name": name, "engine": engine,
        "engine_full": "%s PARTITION BY %s ORDER BY (time, src) %s SETTINGS storage_policy = 'default'%s" % (
            engine, partition_key, ttl, extra_settings),
        "create_table_query": ddl, "partition_key": partition_key,
        "sorting_key": "time, src", "storage_policy": "default",
    }


def disk_row(total=10 * 1024 ** 3, free=2 * 1024 ** 3, name="default", dtype="Local"):
    return {"name": name, "path": "/var/lib/clickhouse/", "free_space": str(free),
            "total_space": str(total), "unreserved_space": str(free),
            "keep_free_space": "0", "type": dtype}


def make_dataset(hostname="ck-1", tables=None, parts=None, disks=None,
                 partitions=None, macros=None, clusters=None):
    return {
        "hostname": hostname, "version": "24.8.1.1", "timezone": "UTC",
        "tables": tables or [], "parts": parts or [], "disks": disks if disks is not None else [disk_row()],
        "partitions": partitions or [], "macros": macros or {}, "clusters": clusters or [],
        "disk_usage": [],
        "columns": {"parts": PARTS_COLS, "tables": TABLES_COLS, "disks": DISKS_COLS},
    }


class _FakeCHHandler(BaseHTTPRequestHandler):
    owner = None

    def log_message(self, *args):
        pass

    def _reply(self, code, body, ctype="application/json; charset=utf-8"):
        raw = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        owner = self.owner
        length = int(self.headers.get("Content-Length") or 0)
        sql = self.rfile.read(length).decode("utf-8", "replace")
        expected = "Basic " + base64.b64encode(
            (owner.username + ":" + owner.password).encode("utf-8")).decode("ascii")
        if (self.headers.get("Authorization") or "") != expected:
            self._reply(403, "Code: 516. DB::Exception: Authentication failed: password is incorrect, "
                             "or there is no user with such name. (AUTHENTICATION_FAILED) (version 24.8.1)",
                        "text/plain; charset=utf-8")
            return
        ds = owner.dataset
        data = []
        if "system.columns" in sql:
            for tbl, cols in ds["columns"].items():
                for name in cols:
                    data.append({"table": tbl, "name": name})
        elif "system.disks" in sql:
            data = ds["disks"]
        elif "system.tables" in sql:
            data = ds["tables"]
            if "database NOT IN" in sql:
                data = [x for x in data if x.get("database") not in ("system", "information_schema", "INFORMATION_SCHEMA")]
        elif "system.macros" in sql:
            data = [{"macro": k, "substitution": v} for k, v in (ds["macros"] or {}).items()]
        elif "system.clusters" in sql:
            data = ds["clusters"]
        elif "system.parts" in sql:
            if "GROUP BY disk_name" in sql:
                data = ds.get("disk_usage") or []
            else:
                qs = parse_qs(urlparse(self.path).query)
                if "param_database" in qs:
                    db = qs.get("param_database", [""])[0]
                    tbl = qs.get("param_table", [""])[0]
                    data = [p for p in ds["partitions"] if p.get("database") == db and p.get("table") == tbl]
                else:
                    data = ds["parts"]
                    if "database NOT IN" in sql:
                        data = [x for x in data if x.get("database") not in ("system", "information_schema", "INFORMATION_SCHEMA")]
        elif "version()" in sql:
            data = [{"version": ds["version"], "hostname": ds["hostname"],
                     "timezone": ds["timezone"]}]
        owner.requests.append(sql)
        self._reply(200, json.dumps({"meta": [], "data": data, "rows": len(data)},
                                    ensure_ascii=False))


class FakeCH:
    def __init__(self, dataset, username="dfcap", password="pw"):
        self.dataset = dataset
        self.username = username
        self.password = password
        self.requests = []
        handler = type("_Handler", (_FakeCHHandler,), {"owner": self})
        self.httpd = HTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever)
        self.thread.daemon = True
        self.thread.start()

    def stop(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass

    def node(self, name=None, scheme="http"):
        return {"name": name or self.dataset["hostname"], "scheme": scheme,
                "host": "127.0.0.1", "port": self.port}


def cfg_body(fakes, **extra):
    body = {"username": "dfcap", "password": "pw",
            "nodes": [f.node() for f in fakes],
            "include_system": False, "schedule_enabled": False,
            "interval_minutes": 60, "retention_days": 30}
    body.update(extra)
    return body


def cfg_for(fakes, **extra):
    return server._ck_config_from_body(ENV, cfg_body(fakes, **extra))


def save_cfg(fakes, **extra):
    return server._opt_ck_config_save(ENV, cfg_body(fakes, **extra))


class ClickHouseClusterModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="df-ck-cluster-")
        self._old_ck_file = server._CK_FILE
        self._old_ck_store = server._CK_STORE
        self._old_cm_file = server._CM_FILE
        self._old_cm_store = server._CM_STORE
        server._CK_FILE = os.path.join(self.tmp, "clickhouse_capacity.json")
        server._CK_STORE = None
        server._CM_FILE = os.path.join(self.tmp, "component_monitor.json")
        server._CM_STORE = {"envs": {}, "results": {}}

    def tearDown(self):
        server._CK_FILE = self._old_ck_file
        server._CK_STORE = self._old_ck_store
        server._CM_FILE = self._old_cm_file
        server._CM_STORE = self._old_cm_store
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_cluster_sql_wrapper_and_query_route(self):
        wrapped = server._ck_cluster_wrap_sql(
            "SELECT count() FROM system.parts WHERE active FORMAT JSON",
            "df_cluster", 2)
        self.assertIn("FROM (SELECT * FROM cluster('df_cluster', system.parts) "
                      "WHERE shardNum() = 2)", wrapped)
        self.assertIn("FORMAT JSON", wrapped)
        info = server._ck_cluster_wrap_sql(
            "SELECT version() AS version, hostName() AS hostname, timezone() AS timezone FORMAT JSON",
            "df_cluster", 1)
        self.assertIn("FROM cluster('df_cluster', system.one) WHERE shardNum() = 1", info)
        with self.assertRaises(server.ApiError):
            server._ck_cluster_wrap_sql("SELECT 1", "df_cluster", 1)
        seen = []

        def fake_run(ctx, sql, params=None):
            seen.append((sql, params))
            return {"data": [{"n": "1"}]}

        with mock.patch.object(server, "_ck_cluster_run", side_effect=fake_run):
            j = server._ck_query(
                {}, {"_ck_cluster": {"ctx": {"x": 1}, "cluster": "df_cluster", "shard": 2}},
                "SELECT count() AS n FROM system.parts FORMAT JSON",
                params={"database": "flow_log"})
        self.assertEqual(j["data"][0]["n"], "1")
        self.assertIn("cluster('df_cluster', system.parts)", seen[0][0])
        self.assertEqual(seen[0][1], {"database": "flow_log"})

    def test_cluster_config_mode_drops_connection_fields(self):
        cfg = server._ck_config_from_body(ENV, {
            "access_mode": "cluster", "include_system": True,
            "schedule_enabled": False, "interval_minutes": 30,
            "nodes": ["http://10.0.0.9:8123"], "username": "ignored",
            "password": "ignored-secret",
        })
        self.assertEqual(cfg["access_mode"], "cluster")
        self.assertTrue(cfg["include_system"])
        self.assertEqual(cfg["interval_minutes"], 30)
        self.assertNotIn("nodes", cfg)
        self.assertNotIn("username", cfg)
        self.assertNotIn("password", cfg)
        pub = server._ck_public_config(cfg)
        self.assertEqual(pub["access_mode"], "cluster")
        self.assertNotIn("nodes", pub)
        self.assertNotIn("password_set", pub)
        self.assertNotIn("ignored-secret", json.dumps(pub, ensure_ascii=False))

    def test_cluster_meta_discovers_shards(self):
        rows = [
            {"cluster": "df_cluster", "shard_num": 1, "replica_num": 2,
             "host_name": "ck-0.svc", "host_address": "10.0.0.1", "port": 9000},
            {"cluster": "df_cluster", "shard_num": 1, "replica_num": 1,
             "host_name": "ck-0b.svc", "host_address": "10.0.0.2", "port": 9000},
            {"cluster": "df_cluster", "shard_num": 2, "replica_num": 1,
             "host_name": "ck-1.svc", "host_address": "10.0.0.3", "port": 9000},
        ]
        ctx = {"cfg": {"pod": "ck-0.svc"}, "conn": {"host": "127.0.0.1"}}
        with mock.patch.object(server, "_ck_cluster_run", return_value={"data": rows}):
            meta = server._ck_cluster_meta(ctx)
        self.assertEqual(meta["cluster"], "df_cluster")
        self.assertEqual([s["shard"] for s in meta["shards"]], [1, 2])
        self.assertEqual(meta["shards"][0]["host_name"], "ck-0b.svc")
        self.assertEqual(meta["shards"][0]["replica"], 1)

    def test_cluster_collect_uses_cluster_shards(self):
        calls = []

        def fake_collect(node, cfg):
            calls.append((node, cfg))
            return {
                "key": node["key"], "name": node["name"], "scheme": node["scheme"],
                "host": node["host"], "port": node["port"], "ok": True,
                "error": "", "version": "23.8", "hostname": "h",
                "timezone": "UTC", "disks": [], "disk_error": "",
                "tables": [], "tables_meta_error": "", "macros": {},
                "cluster": None, "elapsed_ms": 1,
            }

        meta = {"cluster": "df_cluster", "shards": [
            {"shard": 1, "replica": 1, "host_name": "ck-0.svc",
             "host_address": "10.0.0.1", "port": 9000},
            {"shard": 2, "replica": 1, "host_name": "ck-1.svc",
             "host_address": "10.0.0.3", "port": 9000},
        ]}
        with mock.patch.object(server, "_ck_cluster_context", return_value={"mode": "ssh"}), \
                mock.patch.object(server, "_ck_cluster_meta", return_value=meta), \
                mock.patch.object(server, "_ck_collect_node", side_effect=fake_collect):
            result = server._ck_collect_cluster(ENV, {"access_mode": "cluster"})
        self.assertEqual(result["access_mode"], "cluster")
        self.assertEqual(result["cluster"], "df_cluster")
        self.assertEqual(result["node_count"], 2)
        self.assertEqual([n["key"] for n in result["nodes"]],
                         ["cluster:df_cluster:shard:1", "cluster:df_cluster:shard:2"])
        self.assertEqual([c[1]["_ck_cluster"]["shard"] for c in calls], [1, 2])
        self.assertEqual(result["nodes"][0]["cluster"]["shard_num"], 1)

    def test_capacity_view_uses_component_connection(self):
        server._cm_save_component(ENV, "clickhouse", {
            "mode": "kubectl_exec", "namespace": "deepflow", "pod": "ck-0",
            "conn_host": "127.0.0.1", "conn_port": "9000",
            "conn_user": "reader", "conn_password": "secret",
        })
        server._opt_ck_config_save(ENV, {
            "access_mode": "cluster", "schedule_enabled": False,
            "interval_minutes": 60,
        })
        view = server._opt_ck_view(ENV)
        self.assertTrue(view["configured"])
        self.assertEqual(view["access_mode"], "cluster")
        self.assertTrue(view["connection"]["configured"])
        self.assertEqual(view["connection"]["mode"], "kubectl_exec")
        self.assertEqual(view["connection"]["pod"], "ck-0")
        self.assertEqual(view["config"]["access_mode"], "cluster")
        self.assertNotIn("nodes", view["config"])
        self.assertNotIn("secret", json.dumps(view, ensure_ascii=False))

    def test_cluster_test_endpoint_uses_shards(self):
        calls = []

        def fake_test_node(node, cfg):
            calls.append((node, cfg))
            return {
                "key": node["key"], "name": node["name"], "scheme": node["scheme"],
                "host": node["host"], "port": node["port"], "ok": True,
                "error": "", "version": "23.8", "hostname": "h",
                "timezone": "UTC", "disk_total_bytes": 0,
                "disk_free_bytes": 0, "disk_used_bytes": 0,
                "disk_use_pct": None, "elapsed_ms": 1,
            }

        meta = {"cluster": "df_cluster", "shards": [
            {"shard": 1, "replica": 1, "host_name": "ck-0.svc",
             "host_address": "10.0.0.1", "port": 9000},
            {"shard": 2, "replica": 1, "host_name": "ck-1.svc",
             "host_address": "10.0.0.3", "port": 9000},
        ]}
        with mock.patch.object(server, "_ck_cluster_context", return_value={"mode": "ssh"}), \
                mock.patch.object(server, "_ck_cluster_meta", return_value=meta), \
                mock.patch.object(server, "_ck_test_node", side_effect=fake_test_node):
            out = server._opt_ck_test(ENV, {"access_mode": "cluster"})
        self.assertTrue(out["ok"])
        self.assertEqual(out["access_mode"], "cluster")
        self.assertEqual(out["cluster"], "df_cluster")
        self.assertEqual(len(out["nodes"]), 2)
        self.assertEqual([c[1]["_ck_cluster"]["shard"] for c in calls], [1, 2])

    def test_cluster_partitions_use_shards(self):
        server._opt_ck_config_save(ENV, {
            "access_mode": "cluster", "schedule_enabled": False,
        })
        meta = {"cluster": "df_cluster", "shards": [
            {"shard": 1, "replica": 1, "host_name": "ck-0.svc",
             "host_address": "10.0.0.1", "port": 9000},
            {"shard": 2, "replica": 1, "host_name": "ck-1.svc",
             "host_address": "10.0.0.3", "port": 9000},
        ]}
        seen = []

        def fake_query(node, cfg, sql, params=None, timeout=None):
            seen.append((node, cfg, sql, params))
            return {"data": [{"partition": "20261229", "bytes": "100",
                              "rows": "10", "parts": "1"}]}

        with mock.patch.object(server, "_ck_cluster_context", return_value={"mode": "ssh"}), \
                mock.patch.object(server, "_ck_cluster_meta", return_value=meta), \
                mock.patch.object(server, "_ck_available_columns",
                                  return_value={"parts": {"partition", "bytes_on_disk", "rows"}}), \
                mock.patch.object(server, "_ck_query", side_effect=fake_query):
            out = server._opt_ck_partitions(ENV, "flow_log", "l7_packet_local")
        self.assertEqual(len(out["nodes"]), 2)
        self.assertEqual(len(out["partitions"]), 1)
        self.assertEqual(out["partitions"][0]["bytes"], 200)
        self.assertEqual([p[1]["_ck_cluster"]["shard"] for p in seen], [1, 2])
        self.assertEqual(seen[0][3], {"database": "flow_log", "table": "l7_packet_local"})


class ClickHouseCapacityUnitTests(unittest.TestCase):
    def setUp(self):
        self._old_file = server._CK_FILE
        self._old_store = server._CK_STORE
        self._old_store_data = server._CK_STORE
        self.tmp = tempfile.mkdtemp(prefix="df-ck-cap-")
        server._CK_FILE = os.path.join(self.tmp, "clickhouse_capacity.json")
        server._CK_STORE = None
        self.fakes = []

    def tearDown(self):
        for f in self.fakes:
            f.stop()
        server._CK_FILE = self._old_file
        server._CK_STORE = self._old_store_data
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fake(self, dataset, **kw):
        f = FakeCH(dataset, **kw)
        self.fakes.append(f)
        return f

    # ---------------- config / parsing ----------------
    def test_public_config_never_exposes_password(self):
        cfg = server._ck_config_from_body(ENV, {
            "username": "reader", "password": "s3cret",
            "nodes": [{"name": "ck-0", "host": "10.0.0.1"}],
            "schedule_enabled": False,
        })
        self.assertEqual(cfg["password"], "s3cret")
        self.assertEqual(cfg["nodes"][0]["key"], "10.0.0.1:8123")
        pub = server._ck_public_config(cfg)
        self.assertNotIn("password", pub)
        self.assertTrue(pub["password_set"])
        self.assertEqual(pub["nodes"][0]["key"], "10.0.0.1:8123")
        saved = server._opt_ck_config_save(ENV, {
            "username": "reader", "password": "s3cret",
            "nodes": [{"name": "ck-0", "host": "10.0.0.1"}],
            "schedule_enabled": False,
        })
        self.assertEqual(saved["password"], "s3cret")
        view = server._opt_ck_view(ENV)
        self.assertNotIn("s3cret", json.dumps(view, ensure_ascii=False))
        # 留空密码保留旧值
        kept = server._opt_ck_config_save(ENV, {"nodes": [{"host": "10.0.0.1"}]})
        self.assertEqual(kept["password"], "s3cret")
        # 显式清除
        cleared = server._opt_ck_config_save(ENV, {"clear_password": True})
        self.assertEqual(cleared["password"], "")
        self.assertFalse(server._ck_public_config(cleared)["password_set"])

    def test_node_parsing_and_validation(self):
        nodes = server._ck_parse_nodes([
            "10.0.0.1:8123",
            "https://ck.example.com",
            "http://[fd00::1]:18123",
            {"name": "local", "host": "127.0.0.1", "port": 8124},
        ])
        self.assertEqual([n["key"] for n in nodes],
                         ["10.0.0.1:8123", "ck.example.com:8443", "[fd00::1]:18123", "127.0.0.1:8124"])
        self.assertEqual(nodes[1]["scheme"], "https")
        with self.assertRaises(server.ApiError):
            server._ck_parse_nodes(["10.0.0.1:8123", "10.0.0.1:8123"])
        with self.assertRaises(server.ApiError):
            server._ck_parse_nodes([{"host": "10.0.0.1", "port": 70000}])
        with self.assertRaises(server.ApiError):
            server._ck_parse_nodes([{"host": "10.0.0.1", "scheme": "ftp"}])
        with self.assertRaises(server.ApiError):
            server._ck_config_from_body(ENV, {"nodes": []})
        with self.assertRaises(server.ApiError):
            server._ck_config_from_body(ENV, {"nodes": ["10.0.0.1"], "interval_minutes": 1})
        with self.assertRaises(server.ApiError):
            server._ck_config_from_body(ENV, {"nodes": ["10.0.0.1"], "retention_days": 0})

    def test_ttl_parser_handles_deepflow_ttl_and_actions(self):
        ddl = ("CREATE TABLE deepflow.`flow_log_local` (`time` DateTime) ENGINE = "
               "ReplicatedMergeTree('/clickhouse/tables/{shard}/deepflow/flow_log_local', '{replica}') "
               "PARTITION BY toStartOfHour(time) ORDER BY (time) "
               "TTL time +  toIntervalHour(168), time + toIntervalHour(24) TO DISK 'cold' "
               "SETTINGS storage_policy = 'df', ttl_only_drop_parts = 1")
        ttl = server._ck_parse_ttl(ddl)
        self.assertTrue(ttl["has_ttl"])
        self.assertTrue(ttl["has_delete"])
        self.assertEqual(ttl["delete_hours"], 168.0)
        self.assertEqual(ttl["delete_days"], 7.0)
        self.assertTrue(ttl["has_move"])
        self.assertEqual(ttl["move_hours"], 24.0)
        self.assertEqual(ttl["move_to"], "cold")
        self.assertTrue(ttl["only_drop_parts"])
        self.assertEqual(len(ttl["rules"]), 2)
        self.assertEqual(ttl["rules"][0]["action"], "DELETE")
        self.assertEqual(ttl["rules"][1]["action"], "MOVE")
        ttl = server._ck_parse_ttl(
            "CREATE TABLE x (time DateTime) ENGINE=MergeTree ORDER BY time "
            "TTL toDateTime(time) + toIntervalDay(30) SETTINGS index_granularity=8192")
        self.assertEqual(ttl["delete_hours"], 720.0)
        ttl = server._ck_parse_ttl(
            "CREATE TABLE x (time DateTime) ENGINE=MergeTree ORDER BY time TTL time + INTERVAL 7 DAY DELETE")
        self.assertTrue(ttl["has_delete"])
        self.assertEqual(ttl["delete_hours"], 168.0)
        ttl = server._ck_parse_ttl("CREATE TABLE x (time DateTime) ENGINE=MergeTree ORDER BY time")
        self.assertFalse(ttl["has_ttl"])
        self.assertFalse(ttl["has_delete"])

    def test_partition_time_parsing(self):
        for text in ("20261227", "202612", "2026-12-27 06:00:00", "2026-12-27", "2026"):
            self.assertIsNotNone(server._ck_parse_partition_time(text), text)
        self.assertIsNone(server._ck_parse_partition_time(""))
        self.assertIsNone(server._ck_parse_partition_time("not-a-date"))
        self.assertEqual(server._ck_partition_granularity("toStartOfHour(time)"), "fine")
        self.assertEqual(server._ck_partition_granularity("toYYYYMM(time)"), "month")
        self.assertEqual(server._ck_partition_granularity(""), "none")

    # ---------------- collection / aggregation ----------------
    def _standard_dataset(self, hostname="ck-1"):
        tables = [
            table_row("deepflow", "flow_log", ttl="TTL time + toIntervalHour(168)",
                      partition_key="toStartOfHour(time)", extra_settings=", ttl_only_drop_parts = 1"),
            table_row("deepflow", "l7_flow_log", ttl="TTL toDateTime(time) + toIntervalDay(30)"),
            table_row("other", "events"),
        ]
        parts = [
            part_row("deepflow", "flow_log", 1000, rows=100, parts=3, pc=3,
                     del_min_ts=NOW + 5 * 86400, del_max_ts=NOW + 6 * 86400,
                     bytes_24h=200, bytes_7d=1000),
            part_row("deepflow", "l7_flow_log", 500, rows=50, parts=2, pc=2,
                     del_min_ts=NOW + 10 * 86400, del_max_ts=NOW + 20 * 86400,
                     bytes_24h=100, bytes_7d=500),
            part_row("other", "events", 50, rows=5),
        ]
        return make_dataset(hostname=hostname, tables=tables, parts=parts,
                            disks=[disk_row(total=10 * 1024 ** 3, free=2 * 1024 ** 3)])

    def test_collect_aggregates_tables_ttl_disks_and_warnings(self):
        fake = self.fake(self._standard_dataset())
        cfg = save_cfg([fake])
        res = server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        self.assertTrue(res["ok"])
        self.assertFalse(res["partial"])
        self.assertEqual(res["errors"], [])
        s = res["summary"]
        self.assertEqual(s["total_bytes"], 1550)
        self.assertEqual(s["total_rows"], 155)
        self.assertEqual(s["table_count"], 3)
        self.assertEqual(s["database_count"], 2)
        self.assertEqual(s["ok_node_count"], 1)
        self.assertEqual(s["disk_total_bytes"], 10 * 1024 ** 3)
        self.assertEqual(s["disk_use_pct"], 80.0)
        self.assertEqual(s["ttl_table_count"], 2)
        self.assertEqual(s["no_ttl_table_count"], 1)
        self.assertEqual(s["no_ttl_bytes"], 50)
        self.assertEqual(s["top_table"]["key"], "deepflow.flow_log")
        self.assertEqual(s["top_table"]["share"], round(1000 * 100.0 / 1550, 2))
        by_key = {t["key"]: t for t in res["tables"]}
        flow = by_key["deepflow.flow_log"]
        self.assertEqual(flow["bytes"], 1000)
        self.assertEqual(flow["ttl"]["delete_hours"], 168.0)
        self.assertEqual(flow["retention_days"], 7.0)
        self.assertEqual(flow["ttl_status"], "ok")
        self.assertTrue(flow["ttl"]["only_drop_parts"])
        self.assertEqual(flow["node_bytes"], {"127.0.0.1:%d" % fake.port: 1000})
        # bytes_7d / 已观察天数（约 2 天）→ 日均估算；稳态估算 = 日均 × 保留 7 天
        self.assertIsNotNone(flow["est_daily_bytes"])
        self.assertGreater(flow["est_daily_bytes"], 0)
        self.assertEqual(flow["steady_bytes_est"], round(flow["est_daily_bytes"] * 7.0))
        events = by_key["other.events"]
        self.assertEqual(events["ttl_status"], "none")
        self.assertEqual(events["ttl_known"], True)
        joined = "\n".join(res["warnings"])
        self.assertIn("未设置 TTL", joined)
        self.assertIn("磁盘使用率 80.0%", joined)
        # 保存的 latest 与历史快照
        view = server._opt_ck_view(ENV)
        self.assertTrue(view["configured"])
        self.assertNotIn("pw", json.dumps(view, ensure_ascii=False))
        self.assertEqual(view["history"]["count"], 1)
        self.assertEqual(view["latest"]["summary"]["total_bytes"], 1550)
        self.assertTrue(view["insights"])
        self.assertIn("有效节点 1/1", "\n".join(i["text"] for i in view["insights"]))

    def test_include_system_toggle_and_ttl_unknown(self):
        ds = self._standard_dataset()
        ds["tables"].append(table_row("system", "query_log"))
        ds["parts"].append(part_row("system", "query_log", 300, rows=30))
        fake = self.fake(ds)
        cfg = save_cfg([fake], include_system=False)
        res = server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        self.assertNotIn("system.query_log", [t["key"] for t in res["tables"]])
        cfg = server._opt_ck_config_save(ENV, {"include_system": True})
        res = server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        self.assertIn("system.query_log", [t["key"] for t in res["tables"]])
        # 元数据缺失时 TTL 标记为未知，而不是“未设置 TTL”
        ds2 = self._standard_dataset()
        ds2["tables"] = []
        fake2 = self.fake(ds2)
        cfg2 = save_cfg([fake2], include_system=False)
        res2 = server._opt_ck_collect_and_store(ENV, cfg2, trigger="manual")
        self.assertTrue(res2["tables"])
        self.assertTrue(all(t["ttl_status"] == "unknown" for t in res2["tables"]))
        self.assertGreater(res2["summary"]["ttl_unknown_table_count"], 0)
        self.assertNotIn("未设置 TTL", "\n".join(res2["warnings"]))

    def test_disk_total_dedupes_same_filesystem(self):
        total = 200 * 1024 ** 3
        free = 50 * 1024 ** 3
        d1 = disk_row(total=total, free=free, name="default")
        d2 = disk_row(total=total, free=free, name="path_0")
        d2["path"] = "/var/lib/clickhouse_storage/"
        ds = self._standard_dataset()
        ds["disks"] = [d1, d2]
        fake = self.fake(ds)
        cfg = save_cfg([fake])
        res = server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        s = res["summary"]
        # 同一文件系统上的两个 ClickHouse disk 只计一次容量
        self.assertEqual(s["disk_total_bytes"], total)
        self.assertEqual(s["disk_free_bytes"], free)
        self.assertEqual(s["disk_used_bytes"], total - free)
        self.assertEqual(s["disk_count"], 2)
        self.assertEqual(s["disk_fs_count"], 1)
        self.assertEqual(s["disk_merged_count"], 1)
        node = res["nodes"][0]
        self.assertEqual(node["disk_total_bytes"], total)
        self.assertEqual(node["disk_merged_count"], 1)
        self.assertEqual(node["disks"][1]["duplicate_of"], "default")
        self.assertIn("共用同一文件系统", "\n".join(res["warnings"] + [
            i["text"] for i in server._opt_ck_view(ENV)["insights"]]))

        # 不同文件系统（容量 / 剩余不同）仍应相加
        ds["disks"] = [d1, disk_row(total=100 * 1024 ** 3, free=20 * 1024 ** 3,
                                    name="path_0")]
        res = server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        self.assertEqual(res["summary"]["disk_total_bytes"], total + 100 * 1024 ** 3)
        self.assertEqual(res["summary"]["disk_merged_count"], 0)

    def test_view_recomputes_legacy_duplicate_disk_total(self):
        ds = self._standard_dataset()
        total = 200 * 1024 ** 3
        free = 50 * 1024 ** 3
        ds["disks"] = [disk_row(total=total, free=free, name="default"),
                       disk_row(total=total, free=free, name="path_0")]
        fake = self.fake(ds)
        cfg = save_cfg([fake])
        server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        # 模拟升级前保存的 latest：磁盘容量 / 剩余被重复相加
        with server._CK_LOCK:
            st = server._ck_store_ensure()
            latest = st["latest"][ENV["id"]]
            latest["summary"]["disk_total_bytes"] = total * 2
            latest["summary"]["disk_free_bytes"] = free * 2
            latest["summary"]["disk_used_bytes"] = (total - free) * 2
            latest["summary"]["disk_use_pct"] = round((total - free) * 100.0 / total, 2)
            for n in latest["nodes"]:
                n["disk_total_bytes"] = total * 2
                n["disk_free_bytes"] = free * 2
                for d in n.get("disks") or []:
                    d.pop("duplicate_of", None)
        view = server._opt_ck_view(ENV)
        self.assertEqual(view["latest"]["summary"]["disk_total_bytes"], total)
        self.assertEqual(view["latest"]["summary"]["disk_merged_count"], 1)
        self.assertEqual(view["latest"]["nodes"][0]["disk_total_bytes"], total)

    def test_disk_scope_uses_monitoring_data_disk(self):
        total_default = 100 * 1024 ** 3
        total_data = 200 * 1024 ** 3
        d1 = disk_row(total=total_default, free=20 * 1024 ** 3, name="default")
        d2 = disk_row(total=total_data, free=50 * 1024 ** 3, name="path_0")
        d2["path"] = "/var/lib/clickhouse_storage/"
        ds = self._standard_dataset()
        ds["disks"] = [d1, d2]
        # default 只存 system 库；监控数据都在 path_0。
        ds["disk_usage"] = [
            {"disk_name": "default", "bytes": str(1600 * 1024 * 1024), "data_bytes": "0"},
            {"disk_name": "path_0", "bytes": "1550", "data_bytes": "1550"},
        ]
        fake = self.fake(ds)
        cfg = save_cfg([fake])
        res = server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        s = res["summary"]
        # 容量只取监控数据所在磁盘（path_0），不把只存 system 库的 default 根分区算进来
        self.assertEqual(s["disk_total_bytes"], total_data)
        self.assertEqual(s["disk_free_bytes"], 50 * 1024 ** 3)
        self.assertEqual(s["disk_scope"], "monitor")
        self.assertEqual(s["disk_selected_count"], 1)
        self.assertEqual(s["disk_excluded_count"], 1)
        self.assertEqual(s["disk_fs_count"], 1)
        self.assertEqual(s["disk_merged_count"], 0)
        self.assertEqual(s["disk_data_bytes"], 1550)
        node = res["nodes"][0]
        self.assertEqual(node["disk_total_bytes"], total_data)
        self.assertFalse(node["disks"][0]["capacity_selected"])
        self.assertTrue(node["disks"][1]["capacity_selected"])
        ins = "\n".join(i["text"] for i in server._opt_ck_view(ENV)["insights"])
        self.assertIn("未存放监控数据的磁盘", ins)

        # 两个不同文件系统都有实质监控数据时都计入容量
        ds["disk_usage"] = [
            {"disk_name": "default", "bytes": str(1600 * 1024 * 1024), "data_bytes": "500"},
            {"disk_name": "path_0", "bytes": "1050", "data_bytes": "1050"},
        ]
        res = server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        self.assertEqual(res["summary"]["disk_total_bytes"], total_default + total_data)
        self.assertEqual(res["summary"]["disk_scope"], "monitor")
        self.assertEqual(res["summary"]["disk_excluded_count"], 0)
        self.assertEqual(res["summary"]["disk_selected_count"], 2)

    def test_auth_failure_and_test_endpoint(self):
        fake = self.fake(self._standard_dataset(), username="dfcap", password="other")
        cfg = cfg_for([fake])
        t = server._opt_ck_test(ENV, {"username": "dfcap", "password": "pw",
                                      "nodes": [fake.node()]})
        self.assertFalse(t["ok"])
        self.assertIn("认证失败", t["nodes"][0]["error"])
        res = server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        self.assertFalse(res["ok"])
        self.assertIn("认证失败", res["nodes"][0]["error"])
        view = server._opt_ck_view(ENV)
        self.assertIsNone(view["latest"])
        self.assertEqual(view["meta"]["snapshot_count"], 0)
        self.assertIn("认证失败", view["meta"]["last_error"])
        # 正确密码的 test 接口
        fake2 = self.fake(self._standard_dataset())
        ok = server._opt_ck_test(ENV, {"username": "dfcap", "password": "pw",
                                       "nodes": [fake2.node()]})
        self.assertTrue(ok["ok"])
        ts = ok["nodes"][0]
        self.assertEqual(ts["version"], "24.8.1.1")
        self.assertEqual(ts["hostname"], "ck-1")
        self.assertEqual(ts["disk_use_pct"], 80.0)
        self.assertNotIn("pw", json.dumps(ok, ensure_ascii=False))

    def test_multi_node_aggregation_and_replica_warnings(self):
        ds1 = self._standard_dataset("ck-1")
        ds2 = make_dataset(
            hostname="ck-2",
            tables=[table_row("deepflow", "flow_log", ttl="TTL time + toIntervalHour(168)",
                              partition_key="toStartOfHour(time)")],
            parts=[part_row("deepflow", "flow_log", 400, rows=40, bytes_24h=50, bytes_7d=400)],
            disks=[disk_row(total=10 * 1024 ** 3, free=8 * 1024 ** 3)],
        )
        f1, f2 = self.fake(ds1), self.fake(ds2)
        cfg = save_cfg([f1, f2])
        res = server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        self.assertTrue(res["ok"])
        self.assertEqual(res["summary"]["ok_node_count"], 2)
        self.assertEqual(res["summary"]["total_bytes"], 1950)
        flow = [t for t in res["tables"] if t["key"] == "deepflow.flow_log"][0]
        self.assertEqual(flow["bytes"], 1400)
        self.assertEqual(flow["node_bytes"], {"127.0.0.1:%d" % f1.port: 1000,
                                              "127.0.0.1:%d" % f2.port: 400})
        self.assertAlmostEqual(flow["node_share"]["127.0.0.1:%d" % f1.port], 71.43, places=2)
        self.assertFalse(any("属于同一分片" in w for w in res["warnings"]))
        # 两节点 macros 同一 shard → 疑似副本
        ds1["macros"] = {"shard": "1", "replica": "1"}
        ds2["macros"] = {"shard": "1", "replica": "2"}
        res = server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        self.assertTrue(any("属于同一分片" in w for w in res["warnings"]))
        # 不同 shard + Replicated 引擎 → 不报同一分片，但提示 Replicated 副本风险
        ds2["macros"] = {"shard": "2", "replica": "1"}
        ds1["parts"][0]["engine"] = "ReplicatedMergeTree"
        ds2["parts"][0]["engine"] = "ReplicatedMergeTree"
        res = server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        self.assertFalse(any("属于同一分片" in w for w in res["warnings"]))
        self.assertTrue(any("Replicated" in w for w in res["warnings"]))
        # 节点数据完全一致（同一份 dataset）且无 macros → 疑似副本
        f3, f4 = self.fake(self._standard_dataset("ck-3")), self.fake(self._standard_dataset("ck-4"))
        save_cfg([f3, f4])
        res2 = server._opt_ck_collect_and_store(ENV, server._opt_ck_stored_config(ENV), trigger="manual")
        self.assertTrue(any("表数据完全一致" in w for w in res2["warnings"]))

    # ---------------- history / growth / partitions ----------------
    def _seed_history(self, fake):
        cfg = save_cfg([fake])
        res = server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        self.assertTrue(res["ok"])
        with server._CK_LOCK:
            st = server._ck_store_ensure()
            eid = ENV["id"]
            latest = st["snapshots"][eid][-1]
            base = json.loads(json.dumps(latest))
            s7 = json.loads(json.dumps(base))
            s7["ts"] = latest["ts"] - 7 * 86400 * 1000
            s7["total_bytes"] = latest["total_bytes"] - 700
            s7["disk_free_bytes"] = latest["disk_free_bytes"] + 700
            s7["tables"]["deepflow.flow_log"]["bytes"] = 300
            s7["tables"]["other.events"]["bytes"] = 0
            s1 = json.loads(json.dumps(base))
            s1["ts"] = latest["ts"] - 86400 * 1000
            s1["total_bytes"] = latest["total_bytes"] - 100
            s1["disk_free_bytes"] = latest["disk_free_bytes"] + 100
            s1["tables"]["deepflow.flow_log"]["bytes"] = 900
            st["snapshots"][eid] = [s7, s1, latest]
        return cfg

    def test_history_growth_and_view(self):
        fake = self.fake(self._standard_dataset())
        self._seed_history(fake)
        view = server._opt_ck_view(ENV)
        g = view["latest"]["growth"]
        self.assertEqual(g["delta_24h"], 100)
        self.assertEqual(g["delta_7d"], 700)
        self.assertEqual(g["avg_daily"], 100.0)
        self.assertEqual(g["basis"], "7d")
        self.assertEqual(g["days_left"], round((2 * 1024 ** 3) / 100.0, 1))
        flow = [t for t in view["latest"]["tables"] if t["key"] == "deepflow.flow_log"][0]
        self.assertEqual(flow["growth"]["delta_24h"], 100)
        self.assertEqual(flow["growth"]["delta_7d"], 700)
        self.assertEqual(view["history"]["count"], 3)
        self.assertEqual(view["history"]["total_count"], 3)
        self.assertEqual(len(view["history"]["points"]), 3)
        self.assertEqual(view["history"]["tables"][0], "deepflow.flow_log")
        self.assertEqual(view["history"]["points"][0]["tables"]["deepflow.flow_log"], 300)
        self.assertIn("近 24h 净变化", "\n".join(i["text"] for i in view["insights"]))

    def test_partial_snapshot_not_used_for_growth_and_config_change_resets(self):
        fake = self.fake(self._standard_dataset())
        self._seed_history(fake)
        with server._CK_LOCK:
            st = server._ck_store_ensure()
            eid = ENV["id"]
            latest = st["snapshots"][eid][-1]
            partial = json.loads(json.dumps(latest))
            partial["ts"] = latest["ts"] - 2 * 86400 * 1000
            partial["complete"] = False
            partial["total_bytes"] = 1
            st["snapshots"][eid].append(partial)
            st["snapshots"][eid].sort(key=lambda x: x["ts"])
        view = server._opt_ck_view(ENV)
        self.assertEqual(view["latest"]["growth"]["delta_7d"], 700)
        # 节点配置变更后，latest 标记 stale，匹配历史为空
        server._opt_ck_config_save(ENV, {"nodes": [fake.node(), {"host": "10.9.9.9", "port": 8123}]})
        view = server._opt_ck_view(ENV)
        self.assertTrue(view["latest"].get("config_stale"))
        self.assertEqual(view["history"]["count"], 0)
        self.assertIn("节点配置已变更", "\n".join(i["text"] for i in view["insights"]))

    def test_history_downsample(self):
        snaps = [{"ts": 1000000 + i * 60000, "total_bytes": i, "tables": {}} for i in range(300)]
        out, down = server._ck_downsample(snaps, 240)
        self.assertTrue(down)
        self.assertLessEqual(len(out), 240)
        self.assertEqual(out[-1]["ts"], snaps[-1]["ts"])

    def test_partitions_endpoint_aggregates_nodes(self):
        ds1 = self._standard_dataset("ck-1")
        ds2 = self._standard_dataset("ck-2")
        for ds, mult in ((ds1, 1), (ds2, 2)):
            ds["partitions"] = [
                {"database": "deepflow", "table": "flow_log", "partition": "20261226",
                 "bytes": str(300 * mult), "rows": str(30 * mult), "parts": "1",
                 "range_min_time": "2026-12-26 00:00:00", "range_min_ts": "1798214400",
                 "range_max_time": "2026-12-26 23:00:00", "range_max_ts": "1798297200",
                 "range_min_date": "1970-01-01", "range_min_date_ts": "0",
                 "range_max_date": "1970-01-01", "range_max_date_ts": "0"},
                {"database": "deepflow", "table": "flow_log", "partition": "20261227",
                 "bytes": str(200 * mult), "rows": str(20 * mult), "parts": "1",
                 "range_min_time": "2026-12-27 00:00:00", "range_min_ts": "1798300800",
                 "range_max_time": "2026-12-27 06:00:00", "range_max_ts": "1798322400",
                 "range_min_date": "1970-01-01", "range_min_date_ts": "0",
                 "range_max_date": "1970-01-01", "range_max_date_ts": "0"},
            ]
        f1, f2 = self.fake(ds1), self.fake(ds2)
        cfg = cfg_for([f1, f2])
        server._opt_ck_config_save(ENV, {"username": "dfcap", "password": "pw",
                                         "nodes": [f1.node(), f2.node()], "schedule_enabled": False})
        server._opt_ck_collect_and_store(ENV, cfg, trigger="manual")
        parts = server._opt_ck_partitions(ENV, "deepflow", "flow_log")
        self.assertTrue(parts["ok"])
        self.assertFalse(parts["partial"])
        self.assertEqual(parts["partition_count"], 2)
        self.assertEqual(parts["total_bytes"], 1500)
        self.assertEqual(parts["total_rows"], 150)
        p0 = parts["partitions"][0]
        self.assertEqual(p0["partition"], "20261226")
        self.assertEqual(p0["bytes"], 900)
        self.assertEqual(len(p0["node_bytes"]), 2)
        self.assertEqual(len(parts["days"]), 2)
        self.assertEqual(parts["days"][0]["date"], "2026-12-26")
        self.assertEqual(parts["days"][0]["bytes"], 900)
        self.assertEqual(parts["table_meta"]["key"], "deepflow.flow_log")
        self.assertEqual(parts["table_meta"]["ttl"]["delete_hours"], 168.0)
        # 一个节点认证失败时返回部分结果 + 错误
        f2.password = "changed"
        parts = server._opt_ck_partitions(ENV, "deepflow", "flow_log")
        self.assertTrue(parts["ok"])
        self.assertTrue(parts["partial"])
        self.assertEqual(parts["total_bytes"], 500)
        errs = [n for n in parts["nodes"] if not n["ok"]]
        self.assertEqual(len(errs), 1)
        with self.assertRaises(server.ApiError):
            server._opt_ck_partitions(ENV, "", "flow_log")

    def test_scheduler_tick_collects_and_skips_interval(self):
        fake = self.fake(self._standard_dataset())
        old_store = server.STORE
        server.STORE = {"envs": [ENV], "active": ENV["id"]}
        self.addCleanup(lambda: setattr(server, "STORE", old_store))
        server._opt_ck_config_save(ENV, {
            "username": "dfcap", "password": "pw", "nodes": [fake.node()],
            "schedule_enabled": True, "interval_minutes": 60,
        })
        server._ck_scheduler_tick()
        view = server._opt_ck_view(ENV)
        self.assertEqual(view["meta"]["snapshot_count"], 1)
        self.assertTrue(view["meta"]["last_collect_at"] > 0)
        server._ck_scheduler_tick()
        self.assertEqual(server._opt_ck_view(ENV)["meta"]["snapshot_count"], 1)
        # 模拟 61 分钟后到期（同时把上一快照时间调早，避免 1 秒内同 ts 覆盖）
        with server._CK_LOCK:
            st = server._ck_store_ensure()
            st["meta"][ENV["id"]]["last_attempt_at"] = 0
            st["snapshots"][ENV["id"]][-1]["ts"] -= 120000
        server._ck_scheduler_tick()
        self.assertEqual(server._opt_ck_view(ENV)["meta"]["snapshot_count"], 2)

    def test_schedule_mode_config_and_due_logic(self):
        cfg = server._ck_config_from_body(ENV, {
            "nodes": ["10.0.0.1"],
            "schedule_mode": "daily", "schedule_time": "03:30",
            "schedule_weekdays": [2, 0, 2],
        })
        self.assertEqual(cfg["schedule_mode"], "daily")
        self.assertEqual(cfg["schedule_time"], "03:30")
        self.assertEqual(cfg["schedule_weekdays"], [0, 2])
        pub = server._ck_public_config(cfg)
        self.assertEqual(pub["schedule_mode"], "daily")
        self.assertEqual(pub["schedule_time"], "03:30")
        self.assertEqual(pub["schedule_weekdays"], [0, 2])
        cfg2 = server._ck_config_from_body(ENV, {"nodes": ["10.0.0.1"], "schedule_time": "3:05"})
        self.assertEqual(cfg2["schedule_mode"], "interval")
        self.assertEqual(cfg2["schedule_time"], "03:05")
        with self.assertRaises(server.ApiError):
            server._ck_config_from_body(ENV, {"nodes": ["10.0.0.1"], "schedule_mode": "bogus"})
        with self.assertRaises(server.ApiError):
            server._ck_config_from_body(ENV, {"nodes": ["10.0.0.1"], "schedule_time": "25:00"})
        with self.assertRaises(server.ApiError):
            server._ck_config_from_body(ENV, {
                "nodes": ["10.0.0.1"], "schedule_mode": "weekly", "schedule_weekdays": []})

        def ts(y, m, d, hh, mm):
            return time.mktime(time.strptime(
                "%04d-%02d-%02d %02d:%02d:00" % (y, m, d, hh, mm), "%Y-%m-%d %H:%M:%S"))

        base = ts(2026, 12, 28, 11, 59)
        day = time.localtime(base).tm_wday
        daily = {"schedule_mode": "daily", "schedule_time": "12:00"}
        self.assertFalse(server._ck_schedule_due(daily, 0, base))
        self.assertTrue(server._ck_schedule_due(daily, 0, ts(2026, 12, 28, 12, 1)))
        self.assertFalse(server._ck_schedule_due(
            daily, ts(2026, 12, 28, 12, 0), ts(2026, 12, 28, 12, 1)))
        weekly = {"schedule_mode": "weekly", "schedule_time": "12:00",
                  "schedule_weekdays": [day]}
        self.assertTrue(server._ck_schedule_due(weekly, 0, ts(2026, 12, 28, 12, 1)))
        weekly2 = dict(weekly, schedule_weekdays=[(day + 1) % 7])
        self.assertFalse(server._ck_schedule_due(weekly2, 0, ts(2026, 12, 28, 12, 1)))
        interval = {"schedule_mode": "interval", "interval_minutes": 60}
        self.assertFalse(server._ck_schedule_due(
            interval, ts(2026, 12, 28, 11, 0), ts(2026, 12, 28, 11, 30)))
        self.assertTrue(server._ck_schedule_due(
            interval, ts(2026, 12, 28, 11, 0), ts(2026, 12, 28, 12, 5)))

    def test_scheduler_daily_and_weekly_modes(self):
        fake = self.fake(self._standard_dataset())
        old_store = server.STORE
        server.STORE = {"envs": [ENV], "active": ENV["id"]}
        self.addCleanup(lambda: setattr(server, "STORE", old_store))
        today = time.localtime().tm_wday
        base_cfg = {
            "username": "dfcap", "password": "pw", "nodes": [fake.node()],
            "schedule_enabled": True, "schedule_mode": "daily",
            "schedule_time": "00:00", "interval_minutes": 60,
        }
        server._opt_ck_config_save(ENV, base_cfg)
        server._ck_scheduler_tick()
        self.assertEqual(server._opt_ck_view(ENV)["meta"]["snapshot_count"], 1)
        server._ck_scheduler_tick()
        self.assertEqual(server._opt_ck_view(ENV)["meta"]["snapshot_count"], 1)
        with server._CK_LOCK:
            st = server._ck_store_ensure()
            st["meta"][ENV["id"]]["last_attempt_at"] = 0
            st["snapshots"][ENV["id"]][-1]["ts"] -= 120000
        server._opt_ck_config_save(ENV, dict(
            base_cfg, schedule_mode="weekly", schedule_weekdays=[today]))
        server._ck_scheduler_tick()
        self.assertEqual(server._opt_ck_view(ENV)["meta"]["snapshot_count"], 2)
        with server._CK_LOCK:
            st = server._ck_store_ensure()
            st["meta"][ENV["id"]]["last_attempt_at"] = 0
            st["snapshots"][ENV["id"]][-1]["ts"] -= 120000
        server._opt_ck_config_save(ENV, dict(
            base_cfg, schedule_mode="weekly", schedule_weekdays=[(today + 1) % 7]))
        server._ck_scheduler_tick()
        self.assertEqual(server._opt_ck_view(ENV)["meta"]["snapshot_count"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
