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
        self.assertEqual(fields["kubeconfigPath"], "")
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
        self.assertIn("kubectl -n deepflow exec mysql-0 -- sh -c", cmd)
        self.assertNotIn("--kubeconfig", cmd)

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
        self.assertIn("kubectl get nodes -o name", local_exec.call_args[0][0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
