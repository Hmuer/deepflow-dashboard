"""OpenSSH client compatibility tests for inspection SSH commands."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-ssh-compat-test-")
os.environ["DF_DATA_DIR"] = _TMP

import server  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


class InspectionSshCompatibilityTests(unittest.TestCase):
    def _run(self, version, host_known):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append((list(cmd), kwargs))
            return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

        with mock.patch.object(server, "_opt_ssh_version",
                               return_value=version), \
                mock.patch.object(server, "_inspection_ssh_host_is_known",
                                  return_value=host_known), \
                mock.patch.object(server.subprocess, "run",
                                  side_effect=fake_run):
            result = server._inspection_ssh_exec(
                "10.1.21.69", "root", 22, "kubectl version --client",
                timeout=15)
        return result, calls

    def _headkey_option(self, calls):
        cmd = calls[0][0]
        return cmd[cmd.index("-o", cmd.index("ConnectTimeout=5") + 1) + 1]

    def test_modern_client_uses_accept_new(self):
        result, calls = self._run((8, 9), False)
        self.assertTrue(result["ok"])
        self.assertEqual(self._headkey_option(calls),
                         "StrictHostKeyChecking=accept-new")

    def test_old_client_unknown_host_uses_tofu_fallback(self):
        result, calls = self._run((7, 4), False)
        self.assertTrue(result["ok"])
        self.assertEqual(self._headkey_option(calls),
                         "StrictHostKeyChecking=no")
        self.assertIn("BatchMode=yes", calls[0][0])
        self.assertEqual(calls[0][0][-2:], ["root@10.1.21.69",
                                            "kubectl version --client"])

    def test_old_client_known_host_stays_strict(self):
        result, calls = self._run((7, 4), True)
        self.assertTrue(result["ok"])
        self.assertEqual(self._headkey_option(calls),
                         "StrictHostKeyChecking=yes")

    def test_unparseable_client_version_keeps_accept_new(self):
        result, calls = self._run(None, False)
        self.assertTrue(result["ok"])
        self.assertEqual(self._headkey_option(calls),
                         "StrictHostKeyChecking=accept-new")


if __name__ == "__main__":
    unittest.main()
