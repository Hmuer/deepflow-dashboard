"""Static regression guards for collector batch install (non-container, SSH)."""

import os
import re
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


class AgentInstallStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = read("static/ops-tools.js")
        cls.html = read("static/ops-tools.html") + "\n" + cls.js
        cls.server = read("server.py")
        cls.help = read("static/help-content.html")
        cls.skill = read("skills/SKILL.md")
        cls.index = read("static/index.html")
        cls.landing = read("static/landing.html")
        cls.gitignore = read(".gitignore")

    def test_page_states_non_container_scope_and_fields(self):
        html = self.html
        for text in (
            "采集器安装（仅非容器主机）",
            "只支持非容器类型",
            "不支持容器 / K8s / Docker 类型采集器",
            "安装包管理",
            "目标节点（仅非容器主机）",
            "sudo 密码（可选）",
            "解析并添加节点",
            "检测目标节点",
            "开始安装",
            "生成手动安装脚本",
            "版本标签（人工填写）",
            "目标主机必须能访问所填控制器地址与端口",
        ):
            with self.subTest(text=text):
                self.assertIn(text, html)

    def test_page_has_required_install_ids(self):
        html = self.html
        for dom_id in (
            "installVersion", "installGroup", "installPort", "installControllers",
            "installControllerInfo", "installForce", "installOverwrite",
            "installCoverageHint", "installEnvHint", "installCapHint",
            "installCheckBtn", "installRunBtn", "installMsg",
            "installPkgFile", "installPkgVersion", "installPkgUpload",
            "installPkgProgress", "installPkgProgressBar", "installPkgProgressText",
            "installPkgMsg", "installPkgSummary", "installPkgTable",
            "installTargetText", "installTargetPort", "installTargetUser",
            "installTargetPassword", "installTargetSudo", "installTargetAdd",
            "installApplyDefaults", "installClearPasswords", "installClearTargets",
            "installTargetCount", "installTargetMsg", "installTargetTable",
            "installManualCard", "installGenBtn", "installResult", "installYaml",
            "installScript", "installDownload", "installNotes", "installScriptMsg",
        ):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(html.count('id="%s"' % dom_id), 1,
                                 "缺少或重复的页面 ID：%s" % dom_id)

    def test_page_wires_backend_endpoints_and_job_kind(self):
        html = self.html
        for snippet in (
            'agent_install: "采集器安装"',
            "function isInstallJob",
            "function applyInstallJob",
            "/api/ops-tools/agent-packages",
            "/api/ops-tools/agent-packages/upload?version=",
            "/api/ops-tools/agent-packages/delete",
            "/api/ops-tools/agents/install/check",
            "/api/ops-tools/agents/install/run",
            "XMLHttpRequest",
            "xhr.upload.onprogress",
            "installPort",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)
        # 默认控制器端口改为 Agent 默认 30035（旧 20035 只应作为可手改的示例出现，不应再是默认值）
        self.assertIn('id="installPort" min="1" max="65535" value="30035"', html)
        self.assertNotIn("20035", html)
        self.assertIn("INSTALL_PORT_DEFAULT = 30035", html)

    def test_page_password_handling_has_no_native_dialog_or_storage(self):
        html = self.html
        self.assertIsNone(re.search(r"\b(alert|confirm|prompt)\s*\(", html))
        self.assertNotIn("localStorage.setItem(\"df_install", html)
        self.assertNotIn("sessionStorage", html)
        self.assertIn('id="installTargetPassword" autocomplete="new-password"', html)
        self.assertIn('id="installTargetSudo" autocomplete="new-password"', html)
        self.assertIn("clearInstallSecrets", html)
        self.assertIn("pagehide", html)
        # 安全说明必须如实提到一次性 askpass 文件，不能声称绝对不写磁盘
        self.assertIn("askpass", html)
        self.assertNotIn("平台不写入磁盘", html)

    def test_page_upload_uses_raw_binary_and_refreshes(self):
        html = self.html
        self.assertIn('setRequestHeader("Content-Type", "application/octet-stream")', html)
        self.assertIn("xhr.send(file)", html)
        self.assertIn("data-pkg-delete", html)
        self.assertIn("已上传 ", html)

    def test_server_routes_and_helpers(self):
        src = self.server
        for snippet in (
            'path == "/api/ops-tools/agent-packages"',
            'path == "/api/ops-tools/agent-packages/upload"',
            'path == "/api/ops-tools/agent-packages/delete"',
            'path == "/api/ops-tools/agent-packages/rename"',
            '"/api/ops-tools/agents/install/check"',
            '"/api/ops-tools/agents/install/run"',
            "def _opt_pkg_upload",
            "def _opt_pkg_inspect_file",
            "def _opt_pkg_parse_rpm",
            "def _opt_pkg_parse_deb",
            "def _opt_pkg_extract_zip",
            "def _opt_ssh_run",
            "def _opt_install_start",
            "def _opt_agent_install_worker",
            "def _opt_build_remote_install_script",
            "def _opt_install_config",
            "_OPT_CONTROLLER_PORT_DEFAULT = 30035",
            "_OPT_INSTALL_PROBE_SCRIPT",
            "systemd-detect-virt",
            "SSH_ASKPASS",
            "SSH_ASKPASS_REQUIRE",
            "StrictHostKeyChecking=accept-new",
            "agent_install",
            "未提供 sudo 密码",
            "缺少版本",
            "仅支持非容器",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, src)
        # 上传路由必须在 _json_body() 之前处理原始二进制，否则大文件会被当成 JSON 读取
        post_at = src.index("def do_POST(self):")
        upload_at = src.index('if path == "/api/ops-tools/agent-packages/upload":', post_at)
        body_at = src.index("body = self._json_body()", post_at)
        self.assertLess(upload_at, body_at)

    def test_server_does_not_persist_passwords_in_job_meta(self):
        src = self.server
        # 任务 meta 只包含版本 / 包 ID / 目标数量 / 开关 / 模式 / 告警，不含 targets 或密码。
        start = src.index("def _opt_install_start(")
        end = src.index("\n_opt_pkg_init()", start)
        block = src[start:end]
        meta_start = block.index("meta = {")
        meta_end = block.index("}", meta_start)
        meta = block[meta_start:meta_end]
        self.assertNotIn("password", meta)
        self.assertNotIn('"targets":', meta)
        self.assertNotIn("host", meta)
        self.assertNotIn("sudo", meta)
        # 安装包与 known_hosts 是运行时数据，不提交
        self.assertIn("agent_packages/", self.gitignore)
        self.assertIn("agent_install_known_hosts", self.gitignore)

    def test_docs_cover_scope_packages_and_security(self):
        for text in (
            "只支持物理机 / 虚拟机等非容器主机",
            "DATA_DIR/agent_packages/",
            "30035",
            "askpass",
            "缺少版本",
            "不支持二进制 tar.gz",
            "agent_install",
            "agent_install_known_hosts",
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.help)
        for text in (
            "采集器批量安装（仅非容器主机，SSH 密码登录）",
            "agent_install",
            "agent_packages/",
            "agent_install_known_hosts",
            "30035",
            "只支持非容器",
            "askpass",
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.skill)
        for doc, name in ((self.index, "index.html"), (self.landing, "landing.html")):
            with self.subTest(doc=name):
                self.assertIn("SSH 批量安装", doc)
                self.assertIn("非容器主机", doc)
        self.assertNotIn("20035", self.help)
        self.assertNotIn("只生成脚本与配置", self.help)
        self.assertNotIn("不会自动登录目标主机执行安装", self.help)


if __name__ == "__main__":
    unittest.main()
