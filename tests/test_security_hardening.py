"""Security hardening regression tests (0.344): CSRF, login rate limit, body caps, permissions, report mail modes."""

import http.client
import json
import os
import socket
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="df-security-test-")
os.environ.setdefault("DF_DATA_DIR", _TMP)

import server  # noqa: E402


def _temp_data_guard(testcase):
    real = os.path.realpath(server.DATA_DIR)
    if not real.startswith(os.path.realpath(tempfile.gettempdir())):
        raise unittest.SkipTest("refuse to run security tests against non-temp DATA_DIR: " + real)


class CSRFAndRateLimitUnitTests(unittest.TestCase):
    def setUp(self):
        _temp_data_guard(self)
        server._LOGIN_FAILS.clear()

    def tearDown(self):
        server._LOGIN_FAILS.clear()

    def test_csrf_reason(self):
        host = "df.example.test"
        # 无 Origin / Sec-Fetch-Site 的 CLI/API 请求放行
        self.assertEqual(server._csrf_reason("10.0.0.1", {}), "")
        self.assertEqual(server._csrf_reason("10.0.0.1", {"Host": host}), "")
        # 同源 / 默认端口 / Sec-Fetch-Site: same-origin 放行
        for headers in (
            {"Host": host, "Origin": "http://df.example.test"},
            {"Host": host, "Origin": "https://df.example.test"},
            {"Host": host + ":80", "Origin": "http://df.example.test"},
            {"Host": host, "Origin": "http://df.example.test:80"},
            {"Host": "127.0.0.1:18573", "Origin": "http://127.0.0.1:18573"},
            {"Host": host, "Origin": "http://df.example.test", "Sec-Fetch-Site": "same-origin"},
            {"Host": host, "Sec-Fetch-Site": "none"},
        ):
            with self.subTest(headers=headers):
                self.assertEqual(server._csrf_reason("10.0.0.1", headers), "")
        # 跨站 / 同站子域 / Origin Host 不一致 / 端口不一致 / null → 拒绝
        for headers in (
            {"Host": host, "Origin": "http://evil.example"},
            {"Host": host, "Origin": "http://evil.df.example.test"},
            {"Host": host, "Origin": "http://df.example.test:8080"},
            {"Host": host, "Origin": "null"},
            {"Host": host, "Origin": "http://df.example.test", "Sec-Fetch-Site": "cross-site"},
            {"Host": host, "Origin": "http://df.example.test", "Sec-Fetch-Site": "same-site"},
            {"Host": host, "Origin": "javascript:alert(1)"},
            {"Origin": "http://df.example.test"},
        ):
            with self.subTest(headers=headers):
                self.assertTrue(server._csrf_reason("10.0.0.1", headers), headers)
        # 端口不匹配
        self.assertTrue(server._csrf_reason("10.0.0.1", {
            "Host": "127.0.0.1:18573", "Origin": "http://127.0.0.1:18574"}))

    def test_client_ip_for_limit_trusts_proxy_headers_only_from_loopback(self):
        self.assertEqual(server._client_ip_for_limit("203.0.113.5", {"X-Forwarded-For": "1.2.3.4"}), "203.0.113.5")
        self.assertEqual(server._client_ip_for_limit("127.0.0.1", {"X-Forwarded-For": "1.2.3.4, 10.0.0.1"}), "10.0.0.1")
        self.assertEqual(server._client_ip_for_limit("127.0.0.1", {"X-Real-IP": "5.6.7.8", "X-Forwarded-For": "1.2.3.4"}), "5.6.7.8")
        self.assertEqual(server._client_ip_for_limit("::1", {"X-Real-IP": "5.6.7.8"}), "5.6.7.8")
        self.assertEqual(server._client_ip_for_limit("127.0.0.1", {}), "127.0.0.1")

    def test_login_rate_limit_helpers(self):
        key = "198.51.100.9"
        self.assertEqual(server._login_blocked(key, 1000), 0)
        for i in range(server._LOGIN_MAX_FAILS - 1):
            server._login_fail(key, 1000 + i)
            self.assertEqual(server._login_blocked(key, 1000 + i), 0)
        server._login_fail(key, 1010)
        wait = server._login_blocked(key, 1011)
        self.assertGreater(wait, 0)
        self.assertLessEqual(wait, server._LOGIN_BLOCK + 1)
        # 过期后恢复
        self.assertEqual(server._login_blocked(key, 2000), 0)
        # 成功登录清零
        server._login_fail("198.51.100.10", 1000)
        server._login_success("198.51.100.10")
        self.assertEqual(server._login_blocked("198.51.100.10", 1001), 0)


class ReportMailModeTests(unittest.TestCase):
    def setUp(self):
        _temp_data_guard(self)
        self._old_rm = json.loads(json.dumps(server.SETTINGS.get("report_mail") or {}))
        self.recs = [
            {"id": "r1", "name": "One", "email": "one@example.test", "enabled": True},
            {"id": "r2", "name": "Two", "email": "two@example.test", "enabled": True},
            {"id": "r3", "name": "Off", "email": "off@example.test", "enabled": False},
        ]

    def tearDown(self):
        server.SETTINGS["report_mail"] = self._old_rm
        try:
            server.save_settings()
        except Exception:
            pass

    def _targets(self, cfg):
        with mock.patch.object(server, "_alert_push_config", return_value={"smtp": {}, "recipients": self.recs}):
            return [r["id"] for r in server._report_mail_targets(cfg)]

    def test_targets_modes(self):
        self.assertEqual(self._targets({"recipient_mode": "all", "recipient_ids": []}), ["r1", "r2"])
        self.assertEqual(self._targets({"recipient_mode": "all", "recipient_ids": ["r1"]}), ["r1", "r2"])
        self.assertEqual(self._targets({"recipient_mode": "selected", "recipient_ids": ["r1"]}), ["r1"])
        self.assertEqual(self._targets({"recipient_mode": "selected", "recipient_ids": []}), [])
        self.assertEqual(self._targets({"recipient_mode": "selected", "recipient_ids": ["r1", "r3"]}), ["r1"])
        # 旧配置兼容：无 recipient_mode 时，空 ids=全部，非空=指定
        self.assertEqual(self._targets({"recipient_ids": []}), ["r1", "r2"])
        self.assertEqual(self._targets({"recipient_ids": ["r2"]}), ["r2"])

    def test_save_modes_and_validation(self):
        with mock.patch.object(server, "_alert_push_config", return_value={"smtp": {}, "recipients": self.recs}):
            # 显式 selected 且启用但无有效接收人 → 400
            with self.assertRaises(server.ApiError) as ctx:
                server._report_mail_save({"enabled": True, "recipient_mode": "selected", "recipient_ids": []})
            self.assertIn("请至少选择一个接收人", str(ctx.exception))
            # 显式 selected 且禁用 → 允许
            out = server._report_mail_save({"enabled": False, "recipient_mode": "selected", "recipient_ids": []})
            self.assertEqual(out["recipient_mode"], "selected")
            self.assertEqual(out["recipient_ids"], [])
            # 显式 selected + 有效 ids + 启用 → ok；禁用接收人被过滤
            out = server._report_mail_save({"enabled": True, "recipient_mode": "selected",
                                            "recipient_ids": ["r2", "r3", "ghost"]})
            self.assertEqual(out["recipient_mode"], "selected")
            self.assertEqual(out["recipient_ids"], ["r2"])
            # all 模式忽略 ids
            out = server._report_mail_save({"enabled": True, "recipient_mode": "all", "recipient_ids": ["r1"]})
            self.assertEqual(out["recipient_mode"], "all")
            self.assertEqual(out["recipient_ids"], ["r1"])
            # 非法 mode
            with self.assertRaises(server.ApiError):
                server._report_mail_save({"recipient_mode": "bogus"})
            # 旧请求兼容（不传 recipient_mode）：ids 空=all，非空=selected
            out = server._report_mail_save({"enabled": True, "recipient_ids": []})
            self.assertEqual(out["recipient_mode"], "all")
            out = server._report_mail_save({"enabled": True, "recipient_ids": ["r1"]})
            self.assertEqual(out["recipient_mode"], "selected")
        # state/public 暴露 recipient_mode
        pub = server._report_mail_public()
        self.assertIn("recipient_mode", pub["config"])


class HTTPHardeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _temp_data_guard(cls)
        cls.httpd = server._build_http_server(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever)
        cls.thread.daemon = True
        cls.thread.start()
        auth = server._auth_cfg()
        cls.username = auth.get("username") or "admin"
        cls.password = auth.get("password") or ""

    @classmethod
    def tearDownClass(cls):
        try:
            cls.httpd.shutdown()
            cls.httpd.server_close()
        except Exception:
            pass

    def setUp(self):
        server._LOGIN_FAILS.clear()

    def tearDown(self):
        server._LOGIN_FAILS.clear()

    def _req(self, method, path, body=None, headers=None, timeout=8):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        h = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            h.setdefault("Content-Type", "application/json")
        try:
            conn.request(method, path, body=data, headers=h)
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, dict(resp.getheaders()), raw
        finally:
            conn.close()

    def _login(self, xff="203.0.113.10", extra=None):
        h = {"X-Forwarded-For": xff}
        h.update(extra or {})
        code, hdrs, raw = self._req("POST", "/api/login",
                                    {"username": self.username, "password": self.password}, h)
        return code, hdrs, raw

    def _raw(self, payload):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            s.sendall(payload)
            s.settimeout(5)
            chunks = []
            while True:
                try:
                    b = s.recv(4096)
                except socket.timeout:
                    break
                if not b:
                    break
                chunks.append(b)
                if b"\r\n\r\n" in b"".join(chunks) and len(b"".join(chunks)) > 32:
                    # 响应头已到；继续短暂读取 body 后退出
                    s.settimeout(0.2)
            return b"".join(chunks)
        finally:
            try:
                s.close()
            except Exception:
                pass

    def test_security_headers_and_public_landing(self):
        code, hdrs, _ = self._req("GET", "/api/landing")
        self.assertEqual(code, 200)
        low = {k.lower(): v for k, v in hdrs.items()}
        self.assertEqual(low.get("x-content-type-options"), "nosniff")
        self.assertEqual(low.get("x-frame-options"), "SAMEORIGIN")
        self.assertEqual(low.get("referrer-policy"), "same-origin")

    def test_online_install_script_is_public_but_apis_still_require_login(self):
        code, hdrs, raw = self._req("GET", "/install.sh")
        self.assertEqual(code, 200)
        self.assertEqual(hdrs.get("Content-Type"), "text/x-shellscript; charset=utf-8")
        self.assertIn(b"DEFAULT_BASE_URL=http://127.0.0.1:", raw)
        self.assertNotIn(b"DEFAULT_BASE_URL=__DF_ONLINE_INSTALL_BASE__", raw)
        code, _, _ = self._req("GET", "/api/envs")
        self.assertEqual(code, 401)

    def test_login_cookie_secure_only_behind_https_proxy(self):
        code, hdrs, _ = self._login(xff="203.0.113.11")
        self.assertEqual(code, 200)
        self.assertNotIn("Secure", hdrs.get("Set-Cookie", ""))
        code, hdrs, _ = self._req("POST", "/api/login",
                                  {"username": self.username, "password": self.password},
                                  {"X-Forwarded-For": "203.0.113.12",
                                   "X-Forwarded-Proto": "https"})
        self.assertEqual(code, 200)
        self.assertIn("Secure", hdrs.get("Set-Cookie", ""))
        self.assertIn("HttpOnly", hdrs.get("Set-Cookie", ""))
        self.assertIn("SameSite=Lax", hdrs.get("Set-Cookie", ""))

    def test_login_rate_limit_and_success_reset(self):
        ip = "203.0.113.20"
        for i in range(server._LOGIN_MAX_FAILS - 1):
            code, _, _ = self._req("POST", "/api/login",
                                   {"username": self.username, "password": "wrong-password"},
                                   {"X-Forwarded-For": ip})
            self.assertEqual(code, 401, "第 %d 次失败应为 401" % (i + 1))
        code, hdrs, raw = self._req("POST", "/api/login",
                                    {"username": self.username, "password": "wrong-password"},
                                    {"X-Forwarded-For": ip})
        self.assertEqual(code, 429)
        self.assertIn("Retry-After", hdrs)
        self.assertIn("频繁", raw.decode("utf-8", "replace"))
        # 被锁期间即使密码正确也返回 429
        code, _, _ = self._req("POST", "/api/login",
                               {"username": self.username, "password": self.password},
                               {"X-Forwarded-For": ip})
        self.assertEqual(code, 429)
        # 其它来源 IP 不受影响；成功登录后该 IP 计数清零
        ip2 = "203.0.113.21"
        for _ in range(2):
            code, _, _ = self._req("POST", "/api/login",
                                   {"username": self.username, "password": "wrong-password"},
                                   {"X-Forwarded-For": ip2})
            self.assertEqual(code, 401)
        code, _, _ = self._req("POST", "/api/login",
                               {"username": self.username, "password": self.password},
                               {"X-Forwarded-For": ip2})
        self.assertEqual(code, 200)
        self.assertEqual(server._login_blocked(ip2), 0)

    def test_csrf_rejects_cross_site_cookie_post(self):
        code, hdrs, _ = self._login(xff="203.0.113.30")
        self.assertEqual(code, 200)
        cookie = hdrs.get("Set-Cookie", "").split(";", 1)[0]
        old_rm = json.loads(json.dumps(server.SETTINGS.get("report_mail") or {}))
        try:
            for headers in (
                {"Cookie": cookie, "Origin": "http://evil.example"},
                {"Cookie": cookie, "Sec-Fetch-Site": "cross-site"},
                {"Cookie": cookie, "Sec-Fetch-Site": "same-site"},
                {"Cookie": cookie, "Origin": "http://127.0.0.1:1"},
            ):
                code, _, raw = self._req("POST", "/api/report-mail", {"enabled": False}, headers)
                self.assertEqual(code, 403, headers)
                self.assertIn("跨站", raw.decode("utf-8", "replace"))
            # 同源 Origin 放行
            same = {"Cookie": cookie, "Origin": "http://127.0.0.1:%d" % self.port}
            code, _, _ = self._req("POST", "/api/report-mail", {"enabled": False}, same)
            self.assertEqual(code, 200)
            # 无 Origin/Sec-Fetch 的 CLI/API 请求放行
            code, _, _ = self._req("POST", "/api/report-mail", {"enabled": False}, {"Cookie": cookie})
            self.assertEqual(code, 200)
        finally:
            server.SETTINGS["report_mail"] = old_rm
            try:
                server.save_settings()
            except Exception:
                pass

    def test_login_csrf_rejected(self):
        code, _, _ = self._req("POST", "/api/login",
                               {"username": self.username, "password": self.password},
                               {"Origin": "http://evil.example", "X-Forwarded-For": "203.0.113.31"})
        self.assertEqual(code, 403)

    def test_large_body_negative_length_and_early_auth(self):
        host = "127.0.0.1:%d" % self.port
        # 未登录 + 超大 body：先 401，不读取 body
        out = self._raw(("POST /api/settings HTTP/1.1\r\nHost: %s\r\n"
                         "Content-Length: 40000000\r\nConnection: close\r\n\r\n" % host).encode())
        self.assertIn(b" 401 ", out.split(b"\r\n", 1)[0] + b" ")
        # 登录接口超大 body → 413（不读取）
        out = self._raw(("POST /api/login HTTP/1.1\r\nHost: %s\r\n"
                         "Content-Length: 40000000\r\nConnection: close\r\n\r\n" % host).encode())
        self.assertIn(b" 413 ", out.split(b"\r\n", 1)[0] + b" ")
        # 负 Content-Length → 400
        out = self._raw(("POST /api/login HTTP/1.1\r\nHost: %s\r\n"
                         "Content-Length: -1\r\nConnection: close\r\n\r\n" % host).encode())
        self.assertIn(b" 400 ", out.split(b"\r\n", 1)[0] + b" ")

    def test_sensitive_file_mode_is_0600(self):
        server.save_settings()
        server.save_store(server.STORE)
        tok = server._auth_new_session("admin")
        try:
            for p in (server.SETTINGS_FILE, server.ENV_FILE, server.AUTH_SESSION_FILE,
                      server._OPT_FILE):
                if os.path.exists(p):
                    mode = stat.S_IMODE(os.stat(p).st_mode)
                    self.assertEqual(mode, 0o600, "%s 应为 0600，实际 %o" % (p, mode))
            # 启动收紧：把已有文件改回 644 后再执行 hardening
            os.chmod(server.SETTINGS_FILE, 0o644)
            server._harden_data_perms()
            self.assertEqual(stat.S_IMODE(os.stat(server.SETTINGS_FILE).st_mode), 0o600)
        finally:
            with server._AUTH_LOCK:
                server._AUTH_SESSIONS.pop(tok, None)
            try:
                server._auth_sessions_save()
            except Exception:
                pass

    def test_connection_limit_returns_503(self):
        old = server._HTTP_MAX_CONNECTIONS
        server._HTTP_MAX_CONNECTIONS = 1
        srv = None
        sock_a = sock_b = None
        try:
            srv = server._build_http_server(("127.0.0.1", 0), server.Handler)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever)
            th.daemon = True
            th.start()
            sock_a = socket.create_connection(("127.0.0.1", port), timeout=5)
            # 不发请求，占用唯一连接槽；短暂等待 accept/占用
            time.sleep(0.35)
            sock_b = socket.create_connection(("127.0.0.1", port), timeout=3)
            sock_b.settimeout(3)
            data = b""
            while True:
                try:
                    chunk = sock_b.recv(4096)
                except socket.timeout:
                    break
                if not chunk:
                    break
                data += chunk
            self.assertIn(b"503", data.split(b"\r\n", 1)[0])
            self.assertIn(b"Service Unavailable", data)
        finally:
            for s in (sock_a, sock_b):
                try:
                    if s:
                        s.close()
                except Exception:
                    pass
            if srv is not None:
                try:
                    srv.shutdown()
                    srv.server_close()
                except Exception:
                    pass
            server._HTTP_MAX_CONNECTIONS = old


if __name__ == "__main__":
    unittest.main()
