"""Unified environment connection entry tests (0.378)."""

import json
import os
import shutil
import tempfile
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-env-conn-test-")
os.environ.setdefault("DF_DATA_DIR", _TMP)

import server  # noqa: E402


ENV = {
    "id": "demo",
    "name": "Demo",
    "sshEnabled": True,
    "sshUser": "root",
    "sshPort": "2222",
    "sshHosts": "10.0.0.1",
    "kubeEnabled": True,
    "kubeHost": "10.0.0.10",
    "kubectlPath": "kubectl",
    "kubeconfigPath": "/root/.kube/config",
    "kubeContext": "",
}


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


class EnvConnectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="df-env-conn-")
        self._old_env_file = server.ENV_FILE
        self._old_store = server.STORE
        self._old_cm_file = server._CM_FILE
        self._old_cm_store = server._CM_STORE
        self._old_ck_file = server._CK_FILE
        self._old_ck_store = server._CK_STORE
        server.ENV_FILE = os.path.join(self.tmp, "environments.json")
        server.STORE = {"envs": [dict(ENV)], "active": "demo"}
        server._CM_FILE = os.path.join(self.tmp, "component_monitor.json")
        server._CM_STORE = {"envs": {}, "results": {}}
        server._CK_FILE = os.path.join(self.tmp, "clickhouse_capacity.json")
        server._CK_STORE = None
        server._cm_prom_cache_clear()

    def tearDown(self):
        server.ENV_FILE = self._old_env_file
        server.STORE = self._old_store
        server._CM_FILE = self._old_cm_file
        server._CM_STORE = self._old_cm_store
        server._CK_FILE = self._old_ck_file
        server._CK_STORE = self._old_ck_store
        shutil.rmtree(self.tmp, ignore_errors=True)

    def env(self):
        return server.STORE["envs"][0]

    def test_view_aggregates_sources_and_never_exposes_secrets(self):
        env = self.env()
        server._cm_save_access(env, {
            "ssh_host": "10.0.0.11", "ssh_user": "ops", "ssh_port": 2222,
            "prom_url": "http://prom:9090", "prom_user": "prom",
            "prom_password": "prom-secret", "prom_token": "prom-token",
        })
        server._cm_save_component(env, "mysql", {
            "mode": "kubectl_exec", "namespace": "deepflow", "pod": "mysql-0",
            "conn_host": "127.0.0.1", "conn_port": "3306", "conn_user": "root",
            "conn_password": "mysql-secret", "command": "echo hi",
        })
        server._cm_save_component(env, "redis", {
            "mode": "ssh", "conn_host": "127.0.0.1", "conn_port": "6379",
            "conn_user": "default", "conn_password": "redis-secret", "conn_db": "0",
        })
        server._cm_save_component(env, "clickhouse", {
            "mode": "ssh", "conn_host": "127.0.0.1", "conn_port": "9000",
            "conn_user": "default", "conn_password": "ck-secret", "conn_db": "default",
        })
        view = server._env_connections_view(env)
        blob = json.dumps(view, ensure_ascii=False)
        for secret in ("prom-secret", "prom-token", "mysql-secret",
                       "redis-secret", "ck-secret"):
            self.assertNotIn(secret, blob)

        self.assertEqual(view["env"]["id"], "demo")
        self.assertEqual(view["ssh"]["user"], "root")
        self.assertEqual(view["ssh"]["component"]["host"], "10.0.0.11")
        self.assertEqual(view["ssh"]["component"]["port"], "2222")
        self.assertEqual(view["kube"]["host"], "10.0.0.10")
        self.assertEqual(set(view["components"]), {"mysql", "redis", "clickhouse"})
        self.assertTrue(view["components"]["mysql"]["conn"]["password_set"])
        self.assertTrue(view["components"]["redis"]["conn"]["password_set"])
        self.assertTrue(view["components"]["clickhouse"]["conn"]["password_set"])
        self.assertTrue(view["prometheus"]["password_set"])
        self.assertTrue(view["prometheus"]["token_set"])
        self.assertNotIn("clickhouse_capacity", view)
        self.assertEqual([m["id"] for m in view["modes"]], list(server._CM_MODES))

    def test_ssh_save_updates_both_stores_and_blank_port_inherits_env(self):
        env = self.env()
        server._cm_save_access(env, {
            "ssh_host": "10.0.0.11", "ssh_user": "ops", "ssh_port": 2222,
            "prom_url": "http://prom:9090", "prom_password": "keep",
        })
        view = server._env_connections_save(env, {
            "section": "ssh",
            "ssh": {"enabled": True, "user": "admin", "port": "2200",
                    "hosts": "10.0.1.1"},
            "component_ssh": {"host": "", "user": "", "port": ""},
        })
        self.assertEqual(env["sshUser"], "admin")
        self.assertEqual(env["sshPort"], "2200")
        self.assertEqual(env["sshHosts"], "10.0.1.1")
        self.assertEqual(view["ssh"]["component"]["host"], "")
        self.assertEqual(view["ssh"]["component"]["port"], "")
        self.assertEqual(view["ssh"]["component"]["default_port"], 2200)
        rec = server._cm_env_record("demo")
        self.assertEqual(rec["access"]["ssh_port"], None)
        access = server._cm_access_view(env)
        self.assertEqual(access["ssh_user"], "admin")
        self.assertEqual(access["ssh_port"], 2200)
        self.assertEqual(access["prom_url"], "http://prom:9090")
        self.assertTrue(access["prom_password_set"])

    def test_component_save_preserves_feature_fields_and_clear_password(self):
        env = self.env()
        server._cm_save_component(env, "mysql", {
            "mode": "kubectl_exec", "enabled": False, "auto_refresh": False,
            "refresh_interval": 120, "command": "custom-command",
            "namespace": "deepflow", "pod": "mysql-0",
            "conn_host": "127.0.0.1", "conn_password": "old-password",
        })
        view = server._env_connections_save(env, {
            "section": "component", "key": "mysql",
            "component": {
                "mode": "ssh", "command": "must-not-apply", "enabled": True,
                "auto_refresh": True, "refresh_interval": 30,
                "conn_host": "10.0.0.5", "conn_port": "3307",
                "conn_user": "reader", "conn_password": "new-password",
                "ssh_host": "10.0.0.6", "ssh_user": "ops", "ssh_port": "2201",
            },
        })
        raw = server._cm_env_record("demo")["components"]["mysql"]
        self.assertEqual(raw["command"], "custom-command")
        self.assertFalse(raw["enabled"])
        self.assertFalse(raw["auto_refresh"])
        self.assertEqual(raw["refresh_interval"], 120)
        self.assertEqual(raw["mode"], "ssh")
        self.assertEqual(raw["conn_host"], "10.0.0.5")
        self.assertEqual(raw["conn_port"], "3307")
        self.assertEqual(raw["conn_user"], "reader")
        self.assertEqual(raw["conn_password"], "new-password")
        self.assertEqual(raw["ssh_host"], "10.0.0.6")
        self.assertEqual(raw["ssh_port"], 2201)
        self.assertTrue(view["components"]["mysql"]["configured"])
        self.assertTrue(view["components"]["mysql"]["conn"]["password_set"])
        self.assertNotIn("new-password", json.dumps(view, ensure_ascii=False))

        view2 = server._env_connections_save(env, {
            "section": "component", "key": "mysql",
            "component": {"clear_password": True},
        })
        self.assertEqual(server._cm_env_record("demo")["components"]["mysql"]["conn_password"], "")
        self.assertFalse(view2["components"]["mysql"]["conn"]["password_set"])
        self.assertEqual(server._cm_env_record("demo")["components"]["mysql"]["command"],
                         "custom-command")

    def test_clickhouse_capacity_connection_section_is_removed(self):
        env = self.env()
        server._cm_save_component(env, "clickhouse", {
            "mode": "kubectl_exec", "namespace": "deepflow",
            "pod": "clickhouse-0", "conn_user": "reader",
            "conn_password": "component-secret", "conn_host": "127.0.0.1",
        })
        src = server._ck_component_source_view(env)
        self.assertTrue(src["configured"])
        self.assertEqual(src["mode"], "kubectl_exec")
        self.assertEqual(src["pod"], "clickhouse-0")
        self.assertTrue(src["conn"]["password_set"])
        self.assertNotIn("component-secret", json.dumps(src, ensure_ascii=False))
        with self.assertRaises(server.ApiError):
            server._env_connections_save(env, {
                "section": "clickhouse_capacity",
                "capacity": {"nodes": ["http://10.0.0.2:8123"]},
            })

    def test_kube_and_prometheus_sections_validate_and_merge(self):
        env = self.env()
        view = server._env_connections_save(env, {
            "section": "kube",
            "kube": {
                "enabled": True, "host": "10.0.0.99",
                "kubectl": "/usr/bin/kubectl",
                "kubeconfig": "/tmp/kubeconfig", "context": "ctx",
            },
        })
        self.assertTrue(env["kubeEnabled"])
        self.assertEqual(env["kubeHost"], "10.0.0.99")
        self.assertEqual(env["kubeconfigPath"], "/tmp/kubeconfig")
        self.assertEqual(view["kube"]["context"], "ctx")
        view_local = server._env_connections_save(env, {
            "section": "kube",
            "kube": {"enabled": True, "host": "", "kubeconfig": ""},
        })
        self.assertEqual(env["kubeHost"], "")
        self.assertEqual(env["kubeconfigPath"], server._default_kubeconfig_path())
        self.assertEqual(view_local["kube"]["host"], "")
        self.assertEqual(view_local["kube"]["kubeconfig"],
                         server._default_kubeconfig_path())
        with self.assertRaises(server.ApiError):
            server._env_connections_save(env, {
                "section": "kube", "kube": {"kubeconfig": "relative/path"},
            })

        server._cm_save_access(env, {"ssh_host": "10.0.0.11"})
        view2 = server._env_connections_save(env, {
            "section": "prometheus",
            "prometheus": {
                "prom_url": "http://prom:9090/", "prom_user": "prom",
                "prom_password": "prom-secret", "prom_token": "prom-token",
                "prom_verify_tls": False,
            },
        })
        access = server._cm_access_view(env)
        self.assertEqual(access["prom_url"], "http://prom:9090")
        self.assertEqual(access["prom_user"], "prom")
        self.assertTrue(access["prom_password_set"])
        self.assertTrue(access["prom_token_set"])
        self.assertFalse(access["prom_verify_tls"])
        self.assertEqual(access["ssh_host"], "10.0.0.11")
        self.assertNotIn("prom-secret", json.dumps(view2, ensure_ascii=False))
        self.assertNotIn("prom-token", json.dumps(view2, ensure_ascii=False))

        server._env_connections_save(env, {
            "section": "prometheus",
            "prometheus": {"clear_prom_password": True},
        })
        access2 = server._cm_access_view(env)
        self.assertFalse(access2["prom_password_set"])
        self.assertTrue(access2["prom_token_set"])

    def test_blank_kubeconfig_uses_root_default_in_views(self):
        env = self.env()
        env["kubeconfigPath"] = ""
        expected = server._default_kubeconfig_path()
        self.assertEqual(server.public_env(env)["kubeconfigPath"], expected)
        self.assertEqual(server._env_connections_view(env)["kube"]["kubeconfig"],
                         expected)
        self.assertEqual(server._inspection_kube_config(env)["kubeconfig"], expected)

    def test_invalid_section_and_unsupported_component(self):
        env = self.env()
        with self.assertRaises(server.ApiError):
            server._env_connections_save(env, {"section": "unknown"})
        with self.assertRaises(server.ApiError):
            server._env_connections_save(env, {
                "section": "component", "key": "rabbitmq",
                "component": {"mode": "ssh"},
            })


class EnvConnectionsStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def read(rel):
            with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
                return fh.read()

        cls.html = read("static/index.html")
        cls.js = read("static/home-settings.js")
        cls.cm = read("static/component-monitor.html")
        cls.insp = read("static/inspection.html")
        cls.css = read("static/style.css")
        cls.server = read("server.py")

    def test_environment_management_has_connection_tab_and_entry(self):
        for needle in (
            'data-tab="conn"', '>连接管理</button>',
            'data-pane="conn"', 'id="envConnEnv"',
            'id="envConnTabs"', 'id="envConnLoading"', 'id="envConnBody"',
            'data-econn-tab="ssh"', 'data-econn-tab="kube"',
            'data-econn-tab="mysql"', 'data-econn-tab="redis"',
            'data-econn-tab="clickhouse"', 'data-econn-tab="prometheus"',
            'id="ecMysqlForm"', 'id="ecRedisForm"', 'id="ecCkForm"',
            'id="ecPromForm"',
            'id="ecMysqlPass"', 'id="ecPromToken"',
            'id="ecSshComponentHost"', 'id="ecSshLegacyHint"',
            '<label>执行方式<select id="ecMysqlMode">',
            "远程执行主机（可选；留空=本机）",
            "远程执行节点（可选；留空=本机）",
            "kubeconfig 路径（Linux 留空=/root/.kube/config）",
            "「连接管理」标签页",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.html)
        # 连接管理紧挨着环境管理，位于其他系统设置页签之前
        self.assertLess(self.html.index('data-tab="env"'),
                        self.html.index('data-tab="conn"'))
        self.assertLess(self.html.index('data-tab="conn"'),
                        self.html.index('data-tab="theme"'))
        self.assertNotIn('id="envConnModal"', self.html)
        self.assertNotIn('id="ecCmSshForm"', self.html)
        self.assertNotIn('id="ecCmSshHost"', self.html)

    def test_connection_js_uses_unified_api_and_keeps_feature_config_separate(self):
        for needle in (
            "openEnvConnectionsFor", "populateConnEnvSelect",
            "ensureConnectionsLoaded", 'data-act="conn"',
            "/api/env-connections", "saveConn(",
            "componentPayload(",
            "prometheusPayload(", "snapshotOtherFormFields(",
            '$(prefix + "Clear")',
            "openUrlDeepLink", "connShowTab(tab)",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.js)
        self.assertNotIn("console.log", self.js)
        self.assertIn("component_ssh", self.js)
        self.assertNotIn("ecCmSshForm", self.js)
        self.assertNotIn("clickhouseCapacityPayload", self.js)
        self.assertNotIn("ecCkCapForm", self.html)
        self.assertNotIn("ecCmSshUser", self.js)
        self.assertNotIn("ecCmSshPort", self.js)
        # 组件监控页的连接表单已收口，只读摘要 + 跳转连接管理
        self.assertIn('id="cmAccessConnLink"', self.cm)
        self.assertIn("settings=conn", self.cm)
        self.assertIn('id="cmCentralConnNote"', self.cm)
        self.assertNotIn('id="cmSshHost"', self.cm)
        self.assertNotIn('id="cmSshUser"', self.cm)
        self.assertNotIn('id="cmSshPort"', self.cm)

    def test_feature_pages_use_readonly_connection_summaries_and_central_links(self):
        for needle in ("insSshSummary", "insSshConnLink", "insKubeSummary",
                       "insKubeConnLink", "insKubeTestBtn", "settings=conn"):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.insp)
        for gone in ("sshEnabled", "sshUser", "sshPort", "sshHosts",
                     "insKubeEnabled", "insKubeHost", "insKubectlPath",
                     "insKubeconfigPath", "insKubeContext"):
            with self.subTest(gone=gone):
                self.assertNotIn('id="%s"' % gone, self.insp)
        self.assertIn("function openUrlDeepLink", self.js)
        self.assertIn('params.get("settings") !== "conn"', self.js)

    def test_unified_connection_api_routes_and_helpers_exist(self):
        for needle in (
            'if path == "/api/env-connections":',
            "def _env_connections_view",
            "def _env_connections_save",
            "_ENV_CONN_COMPONENTS",
            "SSH 直连主机格式无效",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.server)
        self.assertGreaterEqual(self.server.count('if path == "/api/env-connections":'), 2)

    def test_connection_styles(self):
        for needle in (
            ".modal.conn-wide", ".econn-env-picker", ".econn-subtabs",
            ".econn-row", ".econn-check", ".econn-sub",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, self.css)


if __name__ == "__main__":
    unittest.main(verbosity=2)
