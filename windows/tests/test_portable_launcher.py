"""Unit tests for windows/portable_launcher.py (stdlib unittest only).

Run with any Python 3.7+:
    python -m unittest discover -s windows/tests -p "test_*.py" -v
The shipped embedded Python 3.12 also runs them from a source checkout.
"""

import contextlib
import http.server
import importlib.util
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import unittest
from unittest import mock


HERE = os.path.dirname(os.path.abspath(__file__))
MODULE_PATH = os.path.join(os.path.dirname(HERE), "portable_launcher.py")
SPEC = importlib.util.spec_from_file_location("portable_launcher", MODULE_PATH)
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


class _LandingHandler(http.server.BaseHTTPRequestHandler):
    payload = None
    status = 200

    def log_message(self, *args):
        pass

    def do_GET(self):
        body = json.dumps(self.payload).encode("utf-8") if self.payload is not None else b"nope"
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextlib.contextmanager
def serve_http(payload, status=200):
    handler = type("LandingHandler", (_LandingHandler,), {"payload": payload, "status": status})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


class PortableLauncherUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="df-launcher-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parse_port_default_and_valid(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(launcher.parse_port(), 8787)
        self.assertEqual(launcher.parse_port(""), 8787)
        self.assertEqual(launcher.parse_port(" 8788 "), 8788)
        self.assertEqual(launcher.parse_port("1"), 1)
        self.assertEqual(launcher.parse_port("65535"), 65535)
        self.assertEqual(launcher.parse_port("008787"), 8787)

    def test_parse_port_rejects_invalid_before_spawning(self):
        for value in ("0", "65536", "-1", "abc", "87.87", "12x", "١٢"):
            with self.subTest(value=value):
                with self.assertRaises(launcher.LauncherError):
                    launcher.parse_port(value)

    def test_host_validation(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(launcher.get_host(), "127.0.0.1")
        with mock.patch.dict(os.environ, {"HOST": " 0.0.0.0 "}):
            self.assertEqual(launcher.get_host(), "0.0.0.0")
        for value in ("127.0.0.1 --flag", "a\nb", "a\tb"):
            with self.subTest(value=value):
                with mock.patch.dict(os.environ, {"HOST": value}):
                    with self.assertRaises(launcher.LauncherError):
                        launcher.get_host()

    def test_data_dir_default_and_override(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(launcher.get_data_dir(self.tmp), os.path.join(self.tmp, "data"))
        with mock.patch.dict(os.environ, {"DF_DATA_DIR": os.path.join(self.tmp, "custom")}):
            self.assertEqual(launcher.get_data_dir(self.tmp), os.path.join(self.tmp, "custom"))

    def test_ensure_data_dir_creates_valid_defaults(self):
        data = os.path.join(self.tmp, "nested", "data")
        created = launcher.ensure_data_dir(data)
        self.assertEqual(set(created), {"settings.json", "environments.json"})
        with open(os.path.join(data, "settings.json"), encoding="utf-8") as fh:
            settings = json.load(fh)
        with open(os.path.join(data, "environments.json"), encoding="utf-8") as fh:
            environments = json.load(fh)
        self.assertEqual(settings["exclude_services"], ["kube*", "*dns*"])
        self.assertEqual(environments, {"envs": [], "active": None})
        self.assertEqual([n for n in os.listdir(data) if n.endswith(".tmp")], [])
        self.assertEqual(launcher.ensure_data_dir(data), [])

    def test_ensure_data_dir_never_overwrites_existing_or_corrupt_files(self):
        settings = os.path.join(self.tmp, "settings.json")
        envs = os.path.join(self.tmp, "environments.json")
        with open(settings, "w", encoding="utf-8") as fh:
            fh.write('{"custom": "keep"}')
        with open(envs, "w", encoding="utf-8") as fh:
            fh.write("{broken")
        self.assertEqual(launcher.ensure_data_dir(self.tmp), [])
        with open(settings, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), '{"custom": "keep"}')
        with open(envs, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "{broken")

    def test_ensure_data_dir_reports_unusable_path(self):
        blocker = os.path.join(self.tmp, "not-a-directory")
        with open(blocker, "w", encoding="utf-8") as fh:
            fh.write("x")
        with self.assertRaises(launcher.LauncherError):
            launcher.ensure_data_dir(os.path.join(blocker, "data"))

    def test_landing_info_recognizes_only_deepflow_json(self):
        with serve_http({"app": "DeepFlow Dashboard", "version": "9.9"}) as port:
            self.assertEqual(launcher.landing_info("127.0.0.1", port)["version"], "9.9")
        with serve_http({"app": "Other", "version": "9.9"}) as port:
            self.assertIsNone(launcher.landing_info("127.0.0.1", port))
        with serve_http({"app": "DeepFlow Dashboard"}, status=503) as port:
            self.assertIsNone(launcher.landing_info("127.0.0.1", port))
        with serve_http(None, status=404) as port:
            self.assertIsNone(launcher.landing_info("127.0.0.1", port))

    def test_port_is_open_and_closed(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        try:
            self.assertTrue(launcher.port_is_open("127.0.0.1", port))
        finally:
            listener.close()
        self.assertFalse(launcher.port_is_open("127.0.0.1", port))

    def test_run_rejects_raw_foreign_listener_before_creating_state(self):
        with open(os.path.join(self.tmp, "server.py"), "w", encoding="utf-8") as fh:
            fh.write("# dummy; must not be executed\n")
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        data_dir = os.path.join(self.tmp, "data")
        env = {"PORT": str(port), "DF_DATA_DIR": data_dir}
        try:
            with mock.patch.dict(os.environ, env, clear=True):
                with self.assertRaises(launcher.LauncherError) as caught:
                    launcher.run(root=self.tmp, browser=False)
            self.assertIn("already in use by another program", str(caught.exception))
            self.assertFalse(os.path.exists(data_dir), "failed preflight must not create config")
            self.assertFalse(os.path.exists(os.path.join(self.tmp, launcher.RUNTIME_FILE)))
        finally:
            listener.close()

    def test_runtime_file_lifecycle(self):
        self.assertIsNone(launcher.read_runtime(self.tmp))
        self.assertTrue(launcher.write_runtime(self.tmp, 18888, "http://127.0.0.1:18888/", "1.2.3", 1234))
        data = launcher.read_runtime(self.tmp)
        self.assertEqual(data["pid"], os.getpid())
        self.assertEqual(data["child_pid"], 1234)
        self.assertEqual(data["port"], 18888)
        with open(os.path.join(self.tmp, launcher.RUNTIME_PORT_FILE), encoding="ascii") as fh:
            self.assertEqual(fh.read().strip(), "18888")
        self.assertTrue(all(not n.endswith(".tmp") for n in os.listdir(self.tmp)))
        launcher.remove_runtime(self.tmp)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, launcher.RUNTIME_FILE)))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, launcher.RUNTIME_PORT_FILE)))

    @unittest.skipUnless(os.name == "nt", "Windows named mutex test")
    def test_named_mutex_is_per_target_directory(self):
        first = launcher.InstanceMutex(self.tmp)
        second = launcher.InstanceMutex(self.tmp)
        other = launcher.InstanceMutex(self.tmp + "-other")
        try:
            self.assertFalse(first.already_exists)
            self.assertTrue(second.already_exists)
            self.assertFalse(other.already_exists)
        finally:
            second.close()
            other.close()
            first.close()
        after = launcher.InstanceMutex(self.tmp)
        try:
            self.assertFalse(after.already_exists)
        finally:
            after.close()

    def test_app_version_reads_version_file(self):
        with open(os.path.join(self.tmp, "VERSION"), "w", encoding="utf-8") as fh:
            fh.write("0.309\n")
        self.assertEqual(launcher.app_version(self.tmp), "0.309")
        self.assertEqual(launcher.app_version(os.path.join(self.tmp, "absent")), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
