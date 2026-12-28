"""Regression tests for the Linux online install / upgrade bootstrap (0.360)."""

import hashlib
import http.server
import io
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


class OnlineInstallStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.install = read("online-install.sh")
        cls.local_install = read("install.sh")
        cls.server = read("server.py")
        cls.landing = read("static/landing.html")
        cls.index = read("static/index.html")
        cls.home_js = read("static/home-download.js")
        cls.readme = read("install_README.md")
        cls.help = read("static/help-content.html")
        cls.skill = read("skills/SKILL.md")
        cls.root_readme = read("README.md")
        cls.deploy = read("DEPLOY.md")

    def test_script_is_shell_valid_and_exposes_force(self):
        self.assertTrue(os.access(os.path.join(ROOT, "online-install.sh"), os.X_OK))
        proc = subprocess.run(
            ["bash", "-n", os.path.join(ROOT, "online-install.sh")],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = subprocess.run(
            ["bash", os.path.join(ROOT, "online-install.sh"), "--help"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--force", proc.stdout)
        self.assertIn("DF_BACKUP_DIR", proc.stdout)

    def test_script_has_safe_install_and_upgrade_flow(self):
        for snippet in (
            "__DF_ONLINE_INSTALL_BASE__",
            "upgrade_existing()",
            'stop_service "$mode" "$app" "$service"',
            'backup_existing "$app" "$unit_file" "$new_version"',
            'copy_new_code "$app" "$new"',
            'restore_code "$app" "$BACKUP_PATH"',
            "runtime-data.tar.gz",
            "code.tar.gz",
            "systemctl daemon-reload",
            "systemctl --user daemon-reload",
            "systemctl restart",
            "systemctl --user restart",
            "DF_BACKUP_DIR",
            "df-online-install",
            "SHA256",
            "不会改写 systemd unit",
            'bash "$new/install.sh"',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.install)
        # 升级时不能在 systemd 模式覆盖 unit，只能重启现有 unit
        start = self.install[self.install.index("start_service()"):self.install.index("print_diagnostics()")]
        self.assertNotIn("write_unit", start)
        self.assertNotIn("systemctl enable --now", start)
        # 服务归属校验：避免 root 直接改写其他用户的安装目录
        self.assertIn("stat -c '%u'", self.install)
        self.assertIn("不要加 sudo", self.install)

    def test_install_sh_copies_online_bootstrap(self):
        self.assertIn('if [ -f "$HERE/online-install.sh" ]; then cp -a "$HERE/online-install.sh" "$APP_DIR/"; fi',
                      self.local_install)

    def test_server_serves_public_script(self):
        for snippet in (
            '_ONLINE_INSTALL_FILE = os.path.join(ROOT, "online-install.sh")',
            '_ONLINE_INSTALL_BASE_TOKEN = "__DF_ONLINE_INSTALL_BASE__"',
            "def _online_install_base_url(",
            "def _online_install_script(",
            'if path == "/install.sh":',
            "text/x-shellscript",
            'or path in ("/api/landing", "/api/download-package", "/api/online", "/install.sh")',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.server)
        # 非法 Host 不能直接拼进会执行的 shell 脚本
        self.assertIn("_ONLINE_INSTALL_HOST_RE", self.server)
        self.assertIn('host = "127.0.0.1:%d" % PORT', self.server)

    def test_download_ui_offers_copyable_command(self):
        for snippet in (
            'id="lpOnlineCmd"', 'id="lpOnlineCopy"',
            "curl -fsSL &lt;本系统地址&gt;/install.sh | sudo bash",
            'window.location.origin + "/install.sh | sudo bash"',
            "navigator.clipboard.writeText",
            "fallbackCopy",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.landing)
        self.assertIn('id="homeOnlineCmd"', self.index)
        self.assertIn('id="homeOnlineCopy"', self.index)
        self.assertIn("curl -fsSL &lt;本系统地址&gt;/install.sh | sudo bash", self.index)
        self.assertIn("fallbackCopy", self.home_js)
        self.assertIn("onlineCopyBtn.focus()", self.home_js)
        self.assertIn("Math.min(340", self.home_js)

    def test_docs_describe_online_command(self):
        for doc, name in ((self.readme, "install_README.md"), (self.help, "help-content.html"),
                          (self.skill, "skills/SKILL.md"), (self.root_readme, "README.md"),
                          (self.deploy, "DEPLOY.md")):
            with self.subTest(doc=name):
                self.assertIn("/install.sh", doc)
                self.assertIn("curl -fsSL", doc)


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("bash") and shutil.which("tar")
                     and (shutil.which("curl") or shutil.which("wget")),
                     "Linux + bash + tar + curl/wget required for online install integration test")
class OnlineInstallIntegrationTests(unittest.TestCase):
    """Run the real bootstrap against a fake background installation and local HTTP origin."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="df-online-install-test-")
        self.addCleanup(self._cleanup)
        self.old_pid = None
        self.new_process_pid = None
        self.httpd = None
        self.http_thread = None
        self.app = os.path.join(self.tmp, "DeepFlow-dashboard")
        os.makedirs(os.path.join(self.app, "static"), exist_ok=True)
        self.old_version = "0.900.1"
        self.new_version = "0.900.2"
        self.service = "df-online-test-%d" % os.getpid()
        self._write(self.app, "VERSION", self.old_version)
        self._write(self.app, "server.py", "import time\nwhile True:\n    time.sleep(1)\n")
        self._write(self.app, "report_render.py", "# fake\n")
        self._write(self.app, "static/index.html", "old\n")
        self._write(self.app, "install.sh", "#!/usr/bin/env bash\n")
        self._write(self.app, "online-install.sh", read("online-install.sh"))
        marker = {"marker": "keep-me", "auth": {"username": "admin", "password": "secret"}}
        self._write(self.app, "settings.json", json.dumps(marker))
        self.settings_before = marker

        # 用双层 shell 启动后台进程，使其脱离测试进程（避免僵尸导致脚本等待 10 秒）。
        env = dict(os.environ)
        env.update({"HOST": "127.0.0.1", "PORT": "18573"})
        cmd = "nohup %s %s >/dev/null 2>&1 & echo $!" % (
            shlex.quote(sys.executable), shlex.quote(os.path.join(self.app, "server.py")))
        out = subprocess.check_output(["bash", "-c", cmd], env=env, universal_newlines=True)
        self.old_pid = int(out.strip())
        self._write(self.app, "deepflow-dashboard.pid", str(self.old_pid))
        time.sleep(0.3)

        tar_bytes = self._build_package()
        self.landing = {
            "app": "DeepFlow Dashboard",
            "version": self.new_version,
            "packages": {
                "linux": {
                    "platform": "linux",
                    "file": "deepflow-dashboard.tar.gz",
                    "url": "/api/download-package?platform=linux",
                    "available": True,
                    "size": len(tar_bytes),
                    "sha256": hashlib.sha256(tar_bytes).hexdigest(),
                    "updated": "2026-12-28 00:00",
                }
            },
        }
        payload = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                path = self.path.split("?", 1)[0]
                if path == "/api/landing":
                    body = json.dumps(payload.landing).encode("utf-8")
                    ctype = "application/json; charset=utf-8"
                elif path == "/api/download-package":
                    body = tar_bytes
                    ctype = "application/gzip"
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, fmt, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http_thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.http_thread.start()
        self.base_url = "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def _write(self, base, name, text):
        path = os.path.join(base, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def _build_package(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            files = {
                "VERSION": self.new_version + "\n",
                "server.py": "import time\nwhile True:\n    time.sleep(1)\n",
                "report_render.py": "# new\n",
                "static/index.html": "new\n",
                "install.sh": "#!/usr/bin/env bash\n",
                "online-install.sh": read("online-install.sh"),
            }
            for name, text in files.items():
                info = tarfile.TarInfo("deepflow-dashboard/" + name)
                data = text.encode("utf-8")
                info.size = len(data)
                info.mode = 0o755 if name.endswith(".sh") else 0o644
                tf.addfile(info, io.BytesIO(data))
        return buf.getvalue()

    def _cleanup(self):
        for pid in (self.new_process_pid, self.old_pid):
            if not pid:
                continue
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError:
                pass
        try:
            pid_file = os.path.join(self.app, "deepflow-dashboard.pid")
            if os.path.isfile(pid_file):
                with open(pid_file, encoding="utf-8") as fh:
                    pid = int(fh.read().strip())
                if pid != os.getpid():
                    try:
                        os.kill(pid, signal.SIGTERM)
                    except OSError:
                        pass
        except Exception:
            pass
        if self.httpd is not None:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_existing_background_install_upgrades_and_preserves_data(self):
        backup_dir = os.path.join(self.tmp, "backup")
        env = dict(os.environ)
        env.update({
            "HOME": self.tmp,
            "XDG_DATA_HOME": os.path.join(self.tmp, "xdg-data"),
            "DF_BACKUP_DIR": backup_dir,
            "TMPDIR": self.tmp,
        })
        proc = subprocess.run(
            [
                "bash", os.path.join(ROOT, "online-install.sh"),
                "--base-url", self.base_url,
                "--app-dir", self.app,
                "--service-name", self.service,
                "--python-bin", sys.executable,
            ],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
            env=env, timeout=90)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("升级完成", proc.stdout)
        with open(os.path.join(self.app, "VERSION"), encoding="utf-8") as fh:
            self.assertEqual(fh.read().strip(), self.new_version)
        with open(os.path.join(self.app, "settings.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), self.settings_before)
        self.assertTrue(os.path.isfile(os.path.join(backup_dir, "runtime-data.tar.gz")))
        self.assertTrue(os.path.isfile(os.path.join(backup_dir, "code.tar.gz")))
        # 旧后台进程被停止，新进程存活。
        for _ in range(20):
            if not os.path.exists("/proc/%d" % self.old_pid):
                break
            time.sleep(0.1)
        self.assertFalse(os.path.exists("/proc/%d" % self.old_pid), "旧后台进程应已被停止")
        pid_file = os.path.join(self.app, "deepflow-dashboard.pid")
        with open(pid_file, encoding="utf-8") as fh:
            self.new_process_pid = int(fh.read().strip())
        time.sleep(0.3)
        try:
            os.kill(self.new_process_pid, 0)
        except OSError:
            self.fail("升级后新后台进程不在运行")


if __name__ == "__main__":
    unittest.main()
