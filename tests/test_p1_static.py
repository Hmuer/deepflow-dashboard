"""Static regression guards for 0.344 P1 fixes (security hardening, install defaults, P1 UI fixes, docs)."""

import os
import re
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


class P1BackendInstallStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = read("server.py")
        cls.install = read("install.sh")
        cls.gitignore = read(".gitignore")

    def test_http_hardening_constants_and_helpers(self):
        for snippet in (
            "timeout = 15",
            "_JSON_BODY_MAX = 32 * 1024 * 1024",
            "_HTTP_MAX_CONNECTIONS = max(8, int(os.environ.get(\"DF_MAX_CONNECTIONS\") or 64))",
            "_LOGIN_MAX_FAILS = 8", "_LOGIN_WINDOW = 600", "_LOGIN_BLOCK = 300",
            "def _client_ip_for_limit", "def _login_blocked", "def _login_fail",
            "def _login_success", "def _csrf_reason", "def _request_is_https",
            "def _build_http_server", "def _chmod_private", "def _harden_data_perms",
            "class _BodyError", "def _json_body",
            "X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy",
            "Content-Length 无效", "请求体过大", "读取请求体超时",
            "登录尝试过于频繁", "Retry-After", "跨站请求被拒绝",
            "Origin 与 Host 不一致", "Origin 与 Host 端口不一致",
            "X-Forwarded-Proto", "X-Real-IP", "X-Forwarded-For",
            "recipient_mode", "请至少选择一个接收人",
            "_build_http_server((HOST, PORT), Handler)",
            "_harden_data_perms()",
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in self.server, "缺少：" + snippet)
        # 未登录 POST 在读取 body 前先 401（除 login/logout/原始流上传）
        post = self.server[self.server.index("    def do_POST(self):"):self.server.index("    def do_DELETE(self):")]
        self.assertLess(post.index('if path not in ("/api/login", "/api/logout"):'),
                        post.index("body = self._json_body()"))
        self.assertIn('if _csrf:\n            self._send(403', post)
        # 登录限速在读 body 前检查
        self.assertLess(post.index("wait = _login_blocked(login_key)"),
                        post.index("body = self._json_body()"))
        # 文件写入收紧为 0600
        for target in ("SETTINGS_FILE", "ENV_FILE", "AUTH_SESSION_FILE", "_OPT_FILE",
                       "_PROBE_FILE", "INSPECTION_FILE", "CHANGE_FILE",
                       "UPGRADE_COMPARE_FILE", "_CM_FILE", "_OPT_INSTALL_RECORD_DIR"):
            with self.subTest(target=target):
                self.assertIn(target, self.server)
        self.assertGreaterEqual(self.server.count("_chmod_private(tmp)"), 8)
        # 旧 API 兼容：未传 recipient_mode 时仍按旧语义
        self.assertIn('if "recipient_ids" in body:\n            new["recipient_mode"] = "selected" if new.get("recipient_ids") else "all"',
                      self.server)

    def test_install_sh_secure_defaults(self):
        self.assertIn('HOST="${HOST:-127.0.0.1}"', self.install)
        self.assertNotIn('HOST="${HOST:-0.0.0.0}"', self.install)
        self.assertNotIn("Yunshan@3302", self.install)
        self.assertIn('chmod 700 "$APP_DIR"', self.install)
        self.assertIn('chmod 600 "$APP_DIR/settings.json" "$APP_DIR/environments.json"', self.install)
        self.assertIn("HOST=0.0.0.0", self.install)

    def test_gitignore_ignores_tmp_atomic_files(self):
        lines = [x.strip() for x in self.gitignore.splitlines()]
        self.assertIn("*.tmp", lines)
        for name in ("settings.json.tmp", "probe.json.tmp", "ops_tools.json.tmp",
                     "sessions.json.tmp"):
            self.fnmatch_ignore(name)

    def fnmatch_ignore(self, name):
        import fnmatch
        pats = [x.strip() for x in self.gitignore.splitlines()
                if x.strip() and not x.strip().startswith("#")]
        self.assertTrue(any(fnmatch.fnmatch(name, p) for p in pats), name)


class P1FrontendStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = read("static/ops-tools.css")
        cls.style = read("static/style.css")
        cls.ops = read("static/operations.html")
        cls.cm = read("static/component-monitor.html")
        cls.insp = read("static/inspection.html")

    def test_install_modal_above_env_guide_below_confirm(self):
        m = re.search(r"#installPkgModal\s*\{[^}]*z-index:\s*(\d+)", self.css)
        self.assertIsNotNone(m, "未找到 #installPkgModal z-index")
        self.assertEqual(int(m.group(1)), 48)
        m2 = re.search(r"\.env-guide-mask\s*\{[^}]*z-index:\s*(\d+)", self.style)
        self.assertIsNotNone(m2)
        self.assertLess(int(m2.group(1)), 48)
        m3 = re.search(r"\.modal-mask\s*\{[^}]*z-index:\s*(\d+)", self.style)
        self.assertIsNotNone(m3)
        self.assertGreater(int(m3.group(1)), 48)
        self.assertIn('id="otModal"', read("static/ops-install.html"))
        env_guide = read("static/env-guide.js")
        self.assertIn("data-env-guide-install-pkgs", env_guide)
        self.assertIn('getElementById("installPkgManageBtn")', env_guide)

    def test_operations_report_recipient_mode_and_error_cleanup(self):
        for snippet in (
            'id="rptAllRcpts"', "recipient_mode", "rptTargets", "rptTargetsInvalid",
            "请至少选择一个接收人，或勾选「发送给全部启用的接收人」。",
            'function rptTargets()', 'targets.mode', 'recipient_ids: targets.ids',
            'rptRcpts").classList.toggle("is-all"', 'x.disabled = all',
            '$("searchSummary").innerHTML = ""',
            '$("searchNotes").innerHTML = ""',
            '$("apiMeta").innerHTML = ""',
            '$("userUsageErr").textContent = ""',
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in self.ops, "缺少：" + snippet)
        # 保存与测试发送都必须走校验（全不选不能群发；关闭报表时允许不选接收人保存）
        self.assertIn("if (rptTargetsInvalid(targets, false)) return;", self.ops)
        self.assertIn("if (rptTargetsInvalid(targets, true)) return;", self.ops)
        self.assertIn('if (!forTest && $("rptEnabled").value !== "1") return false;', self.ops)
        # 旧 0.342 回退版没有这些清理（P1-5 回归）
        self.assertIn('id="searchSummary"', self.ops)
        self.assertIn('id="apiMeta"', self.ops)
        self.assertIn('id="userUsageErr"', self.ops)

    def test_component_copy_fallback_and_env_switch_cleanup(self):
        for snippet in (
            "function copyTextSafe(", "execCommand(\"copy\")", "navigator.clipboard",
            'id="cmOutputMsg"', "setMsg(\"cmOutputMsg\"",
            ".catch(() =>", "复制失败，请手动选择文本复制。",
            "function clearComponentView(", "clearComponentView(\"加载失败\"",
            "clearComponentView(\"正在加载当前环境…\"",
            'setMsg("cmMsg", "")', "state.data = null",
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in self.cm, "缺少：" + snippet)
        # load() 开始时清错，成功时清错，失败时清空旧数据
        load_fn = self.cm[self.cm.index("  async function load(force) {"):]
        load_fn = load_fn[:load_fn.index("  async function saveAccess()")]
        self.assertIn('setMsg("cmMsg", "")', load_fn)
        self.assertIn("clearComponentView(", load_fn)
        self.assertIn("state.data = null", load_fn)

    def test_inspection_load_error_visible_and_export_disabled(self):
        for snippet in (
            'id="insLoadError"', 'role="alert"', "function setInsLoadError(",
            'setInsLoadError("巡检记录加载失败：" + msg)',
            'state.selectedId = ""', "renderRun(null);",
            'setInsLoadError("")',
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in self.insp, "缺少：" + snippet)
        # 错误条位于标签栏之后、pane 之前，任意标签均可见
        self.assertLess(self.insp.index('id="insLoadError"'), self.insp.index('id="insPaneResult"'))
        self.assertLess(self.insp.index('class="df-tabbar ev-tabbar"'), self.insp.index('id="insLoadError"'))
        # renderRun(null) 禁用导出
        self.assertIn('$("insExportBtn").disabled = !run;', self.insp)
        load_fn = self.insp[self.insp.index("  async function loadInspection() {"):]
        load_fn = load_fn[:load_fn.index("  async function selectRun(id) {")]
        self.assertIn("renderRun(null);", load_fn)
        self.assertIn("setInsLoadError(", load_fn)


class P1DocsStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.install_readme = read("install_README.md")
        cls.skill = read("skills/SKILL.md")
        cls.help = read("static/help-content.html")
        cls.readme = read("README.md")
        cls.deploy = read("DEPLOY.md")
        cls.version = read("VERSION").strip()

    def test_install_readme_upgrade_backup_rollback_security(self):
        for snippet in (
            "HOST=127.0.0.1", "HOST=0.0.0.0", "0700", "0600",
            "登录限速", "CSRF", "Retry-After", "32 MB", "请求体过大",
            "备份", "回滚", "升级", "恢复", "保留上一版", "卸载",
            "发送给全部启用的接收人", "recipient_mode", "insLoadError",
            "安装包", "首次登录后请立即修改",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.install_readme)
        self.assertNotIn("升级：解压新包，`sudo bash install.sh` 即可", self.install_readme)
        self.assertNotIn("服务默认监听 `0.0.0.0:18573`", self.install_readme)
        self.assertNotIn("文件权限已设 600", self.install_readme)

    def test_skill_version_and_security_backup_docs(self):
        ver = self.version
        for snippet in (
            "当前 `%s`" % ver, "v%s" % ver, "HOST=127.0.0.1",
            "_LOGIN_MAX_FAILS = 8", "_JSON_BODY_MAX", "32MB",
            "CSRF", "_csrf_reason", "接收人", "recipient_mode",
            "备份", "回滚", "保留最近 3 个", "0600",
            "安装包管理", "insLoadError", "复制", "搜索",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.skill)
        self.assertNotIn("--version 0.318", self.skill)
        self.assertNotIn("server.py ~3000 行", self.skill)
        self.assertNotIn("#opsTabs", self.skill)

    def test_help_security_and_p1_behaviour(self):
        for snippet in (
            "0.346", "登录限速", "CSRF", "Retry-After", "Secure",
            "发送给全部启用的接收人", "recipient_mode", "insLoadError",
            "备份", "回滚", "HOST", "首次登录后请立即修改",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.help)
        self.assertNotIn("#opsTabs", self.help)

    def test_readme_deploy_updated(self):
        self.assertIn("0.344", self.readme)
        self.assertIn("0.344", self.deploy)
        self.assertIn("install_README.md", self.deploy)
        self.assertIn("HOST=127.0.0.1", self.deploy)
        self.assertIn("备份", self.deploy)
        self.assertIn("回滚", self.deploy)


if __name__ == "__main__":
    unittest.main()
