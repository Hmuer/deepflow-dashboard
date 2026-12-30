"""Local-by-default execution tests for component monitor / Kubernetes."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-local-exec-test-")
os.environ.setdefault("DF_DATA_DIR", _TMP)

import server  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def ok_result(stdout="ok\n"):
    return {"ok": True, "exit_code": 0, "stdout": stdout, "stderr": "",
            "elapsed_ms": 2, "truncated": False}


class LocalExecutionTests(unittest.TestCase):
    def test_kube_fields_allow_local_and_default_kubeconfig(self):
        fields, err = server._kube_env_fields({
            "kubeEnabled": True, "kubeHost": "", "kubectlPath": "",
            "kubeconfigPath": "", "kubeContext": "",
        }, None, require=True)
        self.assertIsNone(err)
        self.assertEqual(fields["kubeHost"], "")
        self.assertEqual(fields["kubeconfigPath"], server._default_kubeconfig_path())
        _, err = server._kube_env_fields(
            {"kubeconfigPath": "relative/path"}, None, require=True)
        self.assertIsNotNone(err)

    def test_component_monitor_ssh_default_is_local(self):
        env = {
            "sshEnabled": True, "sshUser": "root", "sshPort": 22,
            "kubeEnabled": True, "kubeHost": "10.0.0.10",
            "sshHosts": "10.0.0.11",
        }
        defaults = server._cm_access_defaults(env)
        self.assertEqual(defaults["ssh_host"], "")
        for mode in ("kubectl_exec", "kubectl", "ssh"):
            self.assertIn("本机", server._CM_MODE_LABELS[mode])

    def test_cm_execute_ssh_mode_defaults_to_local(self):
        env = {"id": "demo", "kubeEnabled": False}
        cfg = {
            "mode": "ssh", "command": "echo local", "exec_command": "echo local",
            "command_display": "echo local", "ssh_host": "",
            "ssh_user": "root", "ssh_port": None,
        }
        with mock.patch.object(server, "_local_exec",
                               return_value=ok_result("local\n")) as local_exec, \
                mock.patch.object(server, "_inspection_ssh_exec",
                                  side_effect=AssertionError("must not SSH")):
            result = server._cm_execute(env, "mysql", {}, cfg, {}, "manual")
        self.assertTrue(result["ok"])
        self.assertEqual(result["target"], "本机")
        self.assertEqual(result["stdout"], "local\n")
        local_exec.assert_called_once()

    def test_cm_execute_kubectl_mode_defaults_to_local(self):
        env = {
            "id": "demo", "kubeEnabled": True, "kubeHost": "",
            "kubectlPath": "kubectl", "kubeconfigPath": "", "kubeContext": "",
        }
        cfg = {
            "mode": "kubectl_exec", "command": "SELECT 1",
            "exec_command": "SELECT 1", "command_display": "SELECT 1",
            "namespace": "deepflow", "pod": "mysql-0", "container": "",
            "ssh_host": "", "ssh_user": "", "ssh_port": None,
        }
        with mock.patch.object(server, "_local_exec",
                               return_value=ok_result()) as local_exec, \
                mock.patch.object(server, "_inspection_ssh_exec",
                                  side_effect=AssertionError("must not SSH")):
            result = server._cm_execute(env, "mysql", {}, cfg, {}, "manual")
        self.assertTrue(result["ok"])
        self.assertIn("本机", result["target"])
        cmd = local_exec.call_args[0][0]
        self.assertIn("kubectl", cmd)
        self.assertIn("-n deepflow exec mysql-0 -- sh -c", cmd)
        default = server._default_kubeconfig_path()
        if default:
            self.assertIn("--kubeconfig " + default, cmd)

    def test_empty_kubeconfig_uses_explicit_default(self):
        cfg = server._inspection_kube_config({"kubeconfigPath": ""})
        default = server._default_kubeconfig_path()
        self.assertEqual(cfg["kubeconfig"], default)
        cmd = server._inspection_kube_command(cfg, ["get", "nodes"])
        if default:
            self.assertIn("--kubeconfig " + default, cmd)
        else:
            self.assertNotIn("--kubeconfig", cmd)

    def test_service_missing_home_is_filled_for_subprocesses(self):
        if os.name == "nt":
            self.skipTest("HOME fallback is Unix-only")
        with mock.patch.dict(os.environ, {"HOME": ""}, clear=False):
            home = server._ensure_service_home()
            self.assertTrue(home)
            self.assertEqual(os.environ.get("HOME"), home)
            result = server._local_exec('printf %s "$HOME"')
            self.assertTrue(result["ok"])
            self.assertEqual(result["stdout"], home)

    def test_kubectl_missing_kubeconfig_gets_actionable_hint(self):
        env = {
            "id": "demo", "kubeEnabled": True, "kubeHost": "",
            "kubectlPath": "kubectl", "kubeconfigPath": "", "kubeContext": "",
        }
        cfg = {
            "mode": "kubectl_exec", "command": "SELECT 1",
            "exec_command": "SELECT 1", "command_display": "SELECT 1",
            "namespace": "deepflow", "pod": "mysql-0",
        }
        fake = {
            "ok": False, "exit_code": 1, "stdout": "",
            "stderr": "The connection to the server localhost:8080 was refused - "
                      "did you specify the right host or port?\n",
            "elapsed_ms": 3, "truncated": False,
        }
        with mock.patch.object(server, "_local_exec", return_value=fake):
            result = server._cm_execute(env, "mysql", {}, cfg, {}, "manual")
        self.assertFalse(result["ok"])
        self.assertIn("localhost:8080", result["error"])
        self.assertIn("kubeconfig", result["error"])
        self.assertIn("连接管理", result["error"])

    def test_kube_test_and_inspection_run_locally(self):
        kube = {
            "enabled": True, "host": "", "kubectl": "kubectl",
            "kubeconfig": "", "context": "",
        }
        with mock.patch.object(server, "_local_exec",
                               return_value=ok_result()) as local_exec, \
                mock.patch.object(server, "_inspection_ssh_exec",
                                  side_effect=AssertionError("must not SSH")):
            tested = server._inspection_kube_test(kube, "root", 22)
        self.assertTrue(tested["ok"])
        self.assertEqual(local_exec.call_count, 3)

        nodes = json.dumps({"items": [{
            "metadata": {"name": "node-1"},
            "status": {
                "conditions": [{"type": "Ready", "status": "True"}],
                "nodeInfo": {"kubeletVersion": "v1.30.0"},
            },
        }]})
        pods = json.dumps({"items": []})
        env = {"id": "demo", "sshUser": "root", "sshPort": 22}
        with mock.patch.object(server, "_local_exec",
                               side_effect=[ok_result(nodes), ok_result(pods)]) as local_exec, \
                mock.patch.object(server, "_inspection_ssh_exec",
                                  side_effect=AssertionError("must not SSH")):
            run = server._run_kube_inspection(env, kube)
        self.assertTrue(run["attempted"])
        self.assertEqual(run["nodes"]["state"], "ok")
        self.assertEqual(run["pods"]["state"], "unknown")
        self.assertEqual(local_exec.call_count, 2)

    def test_cm_kube_exec_runs_commands_locally(self):
        env = {
            "id": "demo", "kubeEnabled": True, "kubeHost": "",
            "kubectlPath": "kubectl", "kubeconfigPath": "", "kubeContext": "",
        }
        with mock.patch.object(server, "_local_exec",
                               return_value=ok_result()) as local_exec, \
                mock.patch.object(server, "_inspection_ssh_exec",
                                  side_effect=AssertionError("must not SSH")):
            result = server._cm_kube_exec(env, ["get", "nodes", "-o", "name"])
        self.assertTrue(result["ok"])
        cmd = local_exec.call_args[0][0]
        self.assertIn("kubectl", cmd)
        self.assertIn("get nodes -o name", cmd)
        default = server._default_kubeconfig_path()
        if default:
            self.assertIn("--kubeconfig " + default, cmd)


class LegacySSHHostMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="df-cm-migrate-")
        self._old_file = server._CM_FILE
        self._old_store = server._CM_STORE
        server._CM_FILE = os.path.join(self.tmp, "component_monitor.json")
        server._CM_STORE = {
            "version": 1,
            "envs": {
                "demo": {
                    "access": {
                        "ssh_host": "10.0.0.12", "ssh_user": "ops",
                        "ssh_port": 2222, "auto_enabled": False,
                        "interval_seconds": 60,
                    },
                    "components": {
                        "redis": {"mode": "ssh", "ssh_host": "",
                                  "ssh_user": "", "ssh_port": None},
                        "mysql": {"mode": "kubectl_exec", "ssh_host": ""},
                        "clickhouse": {"mode": "", "ssh_host": ""},
                        "rabbitmq": {"mode": "ssh", "ssh_host": "10.9.9.9",
                                     "ssh_user": "keep"},
                    },
                },
                "empty": {
                    "access": {"ssh_host": "", "ssh_user": "", "ssh_port": None},
                    "components": {},
                },
            },
            "results": {},
            "migrations": {},
        }

    def tearDown(self):
        server._CM_FILE = self._old_file
        server._CM_STORE = self._old_store
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_migrates_legacy_host_and_marks_once(self):
        moved = server._cm_migrate_legacy_ssh_host()
        self.assertEqual(moved, 2)
        rec = server._CM_STORE["envs"]["demo"]
        access = rec["access"]
        self.assertEqual(access["ssh_host"], "")
        self.assertEqual(access["ssh_user"], "")
        self.assertIsNone(access["ssh_port"])
        comps = rec["components"]
        self.assertEqual(comps["redis"]["ssh_host"], "10.0.0.12")
        self.assertEqual(comps["redis"]["ssh_user"], "ops")
        self.assertEqual(comps["redis"]["ssh_port"], 2222)
        self.assertEqual(comps["clickhouse"]["ssh_host"], "10.0.0.12")
        self.assertEqual(comps["mysql"].get("ssh_host", ""), "")
        self.assertEqual(comps["rabbitmq"]["ssh_host"], "10.9.9.9")
        self.assertEqual(comps["rabbitmq"]["ssh_user"], "keep")
        self.assertTrue(server._CM_STORE["migrations"]["ssh_host_local"])
        with open(server._CM_FILE, encoding="utf-8") as fh:
            on_disk = json.load(fh)
        self.assertTrue(on_disk["migrations"]["ssh_host_local"])

        # An explicitly set host after the one-time migration is left alone.
        access["ssh_host"] = "10.0.0.99"
        server._cm_migrate_legacy_ssh_host()
        self.assertEqual(access["ssh_host"], "10.0.0.99")


if __name__ == "__main__":
    unittest.main(verbosity=2)
