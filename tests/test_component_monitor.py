"""Unit tests for the standalone DeepFlow component monitor."""

import os
import shutil
import sys
import tempfile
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
        self.view_patch = mock.patch.object(
            server, "build_env_dependencies", return_value=(SNAP, False))
        self.view_patch.start()

    def tearDown(self):
        self.view_patch.stop()
        try:
            os.remove(os.path.join(_TMP, "component_monitor.json"))
        except OSError:
            pass

    def test_view_has_auto_discovered_pods_and_editable_defaults(self):
        view = server._cm_view(ENV)
        by_key = {c["key"]: c for c in view["components"]}
        self.assertEqual(by_key["mysql"]["pod_state"], "ok")
        self.assertEqual(by_key["mysql"]["config"]["mode"], "kubectl_exec")
        self.assertEqual(by_key["mysql"]["config"]["pod_auto"], "mysql-0")
        self.assertEqual(by_key["kubernetes"]["config"]["mode"], "kubectl")
        self.assertIn("get nodes -o wide", by_key["kubernetes"]["config"]["command"])
        self.assertEqual(view["access"]["ssh_host"], "10.0.0.10")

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
        self.assertEqual(ssh.call_count, 1)

    def test_access_validation_and_unknown_component(self):
        with self.assertRaises(server.ApiError):
            server._cm_save_access(ENV, {"kubeconfig": "relative/path"})
        with self.assertRaises(server.ApiError):
            server._cm_save_component(ENV, "not-a-component", {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
