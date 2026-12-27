"""Static regression guards for collector batch install (non-container, SSH, redesigned UX)."""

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
        cls.page = read("static/ops-install.html")
        cls.js = read("static/ops-tools.js")
        cls.html = cls.page + "\n" + cls.js
        cls.css = read("static/ops-tools.css")
        cls.legacy = read("static/ops-tools.html")
        cls.server = read("server.py")
        cls.help = read("static/help-content.html")
        cls.skill = read("skills/SKILL.md")
        cls.index = read("static/index.html")
        cls.landing = read("static/landing.html")
        cls.gitignore = read(".gitignore")

    # ---------- page / UX ----------
    def test_page_states_non_container_scope_and_new_flow(self):
        for text in (
            "采集器安装（仅非容器主机）",
            "仅非容器 · systemd · rpm / deb",
            "不支持容器 / K8s / Docker",
            "按目标架构与包管理器自动匹配同一构建的安装包",
            "Default（默认组）",
            "拖拽安装包到此处，或点击选择文件",
            "支持多选",
            "粘贴目标 IP",
            "解析并添加节点",
            "将默认凭据应用到全部",
            "清空密码",
            "清空列表",
            "检测目标节点",
            "开始安装",
            "无法通过 SSH 直连时：生成手动安装脚本",
            "askpass",
            "不写入平台数据文件、任务记录与日志",
            "目标主机需能访问控制器地址与端口",
            "仅支持密码认证，不支持 SSH 私钥 / 跳板机",
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.page)

    def test_page_removed_version_label_and_old_table(self):
        page = self.page
        for old in (
            "版本标签（人工填写）",
            "安装包版本（人工指定）",
            "不指定（不自动入组）",
            "id=\"installPkgVersion\"",
            "id=\"installVersion\"",
            "id=\"installPkgUpload\"",
            "id=\"installPkgCard\"",
            "id=\"installTargetTable\"",
        ):
            with self.subTest(old=old):
                self.assertNotIn(old, page)
        self.assertNotIn("20035", page)

    def test_page_has_required_install_ids(self):
        for dom_id in (
            "installCfgCard", "installPackage", "installPkgManageBtn", "installGroup",
            "installPort", "installControllers", "installControllerInfo",
            "installForce", "installOverwrite", "installCoverageHint", "installEnvHint",
            "installTargetsCard", "installTargetCount", "installResultSummary",
            "installTargetText", "installTargetUser", "installTargetPort",
            "installTargetPassword", "installTargetSudo", "installTargetAdd",
            "installApplyDefaults", "installClearPasswords", "installClearTargets",
            "installTargetMsg", "installTargetList", "installActionSummary",
            "installCapHint", "installCheckBtn", "installRunBtn", "installMsg",
            "installManualCard", "installGenBtn", "installScriptMsg", "installResult",
            "installYaml", "installScript", "installDownload", "installNotes",
            "installPkgModal", "installPkgModalTitle", "installPkgModalX",
            "installPkgModalClose", "installPkgDrop", "installPkgFile",
            "installPkgProgress", "installPkgProgressBar", "installPkgProgressText",
            "installPkgMsg", "installPkgSummary", "installPkgTable",
        ):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(self.page.count('id="%s"' % dom_id), 1,
                                 "缺少或重复的页面 ID：%s" % dom_id)

    def test_page_upload_and_target_interactions(self):
        html = self.html
        for snippet in (
            'id="installPkgFile" accept=".rpm,.deb,.zip" multiple hidden',
            'setRequestHeader("Content-Type", "application/octet-stream")',
            "xhr.send(file)",
            '/api/ops-tools/agent-packages/upload?filename=',
            "data-pkg-delete",
            "data-target-edit",
            "data-target-remove",
            "data-target-done",
            "install-target",  # 新列表类名前缀
            "dragenter",
            "drop",
            'state.installEditing',
            "installJobUsesTargetList",
            "function applyInstallJob",
            'agent_install: "采集器安装"',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)
        # 上传 URL 不能再带 version 查询参数
        self.assertNotIn("upload?version=", html)
        self.assertNotIn("agent-packages/rename", html)
        self.assertIn("/api/ops-tools/agent-packages/delete", html)
        self.assertIn("/api/ops-tools/agents/install/check", html)
        self.assertIn("/api/ops-tools/agents/install/run", html)

    def test_page_build_selection_and_default_group(self):
        html = self.html
        for snippet in (
            "Default（默认组）",
            "installGroupDisplay",
            "function renderInstallBuilds",
            "function installBuildOptionText",
            "builds",
            "const build = cur.build",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)
        self.assertIn("group,", self.js)
        self.assertIn("Default 组", self.page)
        self.assertIn("deepflow-agent", self.js)
        # 控制器端口默认仍为 30035
        self.assertIn('id="installPort" min="1" max="65535" value="30035"', self.page)
        self.assertIn("INSTALL_PORT_DEFAULT = 30035", self.js)
        self.assertNotIn("不自动入组", self.page)

    def test_page_password_handling_has_no_native_dialog_or_storage(self):
        html = self.html
        self.assertIsNone(re.search(r"\b(alert|confirm|prompt)\s*\(", html))
        self.assertNotIn("localStorage.setItem(\"df_install", html)
        self.assertNotIn("sessionStorage", html)
        self.assertIn('id="installTargetPassword" autocomplete="new-password"', self.page)
        self.assertIn('id="installTargetSudo" autocomplete="new-password"', self.page)
        self.assertIn("clearInstallSecrets", html)
        self.assertIn("pagehide", html)
        self.assertIn("askpass", html)
        self.assertNotIn("平台不写入磁盘", html)
        self.assertNotIn("不会自动登录目标主机执行安装", self.page)

    def test_new_styles_exist(self):
        for css in (
            ".install-cfg", ".install-bulk", ".install-node", ".install-action-bar",
            ".install-pkg-modal", ".install-pkg-drop",
        ):
            with self.subTest(css=css):
                self.assertIn(css, self.css)

    # ---------- backend ----------
    def test_server_routes_and_helpers(self):
        src = self.server
        for snippet in (
            'path == "/api/ops-tools/agent-packages"',
            'path == "/api/ops-tools/agent-packages/upload"',
            'path == "/api/ops-tools/agent-packages/delete"',
            '"/api/ops-tools/agents/install/check"',
            '"/api/ops-tools/agents/install/run"',
            "def _opt_pkg_upload",
            "def _opt_pkg_inspect_file",
            "def _opt_pkg_parse_rpm",
            "def _opt_pkg_parse_deb",
            "def _opt_pkg_extract_zip",
            "def _opt_pkg_build_key",
            "def _opt_pkg_build_label",
            "def _opt_pkg_norm",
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
            "缺少目标架构",
            "仅支持非容器",
            "Default 采集器组",
            "group_is_default",
            'body.get("build")',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, src)
        # 版本标签 / rename 已移除
        self.assertNotIn("_opt_pkg_rename", src)
        self.assertNotIn("/api/ops-tools/agent-packages/rename", src)
        self.assertNotIn("_OPT_PKG_VERSION_RE", src)
        # 上传路由必须在 _json_body() 之前处理原始二进制，否则大文件会被当成 JSON 读取
        post_at = src.index("def do_POST(self):")
        upload_at = src.index('if path == "/api/ops-tools/agent-packages/upload":', post_at)
        body_at = src.index("body = self._json_body()", post_at)
        self.assertLess(upload_at, body_at)

    def test_server_does_not_persist_passwords_in_job_meta(self):
        src = self.server
        start = src.index("def _opt_install_start(")
        end = src.index("\n_opt_pkg_init()", start)
        block = src[start:end]
        meta_start = block.index("meta = {")
        meta_end = block.index("}", meta_start)
        meta = block[meta_start:meta_end]
        self.assertIn('"build": build', meta)
        self.assertIn('"label": build_label', meta)
        self.assertNotIn("password", meta)
        self.assertNotIn('"targets":', meta)
        self.assertNotIn("host", meta)
        self.assertNotIn("sudo", meta)
        # 任务结果消息对密码做替换脱敏（只替换 >=4 位，避免误伤 x86_64 等文本）
        self.assertIn("len(sec) >= 4", src)
        self.assertIn("agent_packages/", self.gitignore)
        self.assertIn("agent_install_known_hosts", self.gitignore)

    def test_config_default_group_and_build_selection_semantics(self):
        src = self.server
        # 未指定组 → name=default / ID=1；写入 SHORT_UUID；缺失时告警且不下发
        self.assertIn('strip().lower() == "default"', src)
        self.assertIn('str(cand.get("id") or "").strip() == "1"', src)
        self.assertIn('group_is_default = group is not None', src)
        self.assertIn("当前环境未找到 Default 采集器组", src)
        self.assertIn('if group and group.get("short_uuid"):', src)
        # build 选择未命中时不回退上传包；缺失提示明确列出当前构建包含的架构/格式
        self.assertIn("所选安装包不存在或已删除，请重新选择", src)
        self.assertIn("当前构建包含", src)

    # ---------- legacy aggregator page ----------
    def test_legacy_ops_tools_has_no_install_tab(self):
        html = self.legacy
        self.assertNotIn('data-tab="install"', html)
        self.assertNotIn('id="pane-install"', html)
        self.assertNotIn("installVersion", html)
        self.assertIn("四个工具", html)
        self.assertIn('href="/ops-install.html"', html)
        self.assertIn('data-tab="npb"', html)
        self.assertIn('data-tab="cloud"', html)
        self.assertIn('data-tab="agents"', html)
        self.assertIn('data-tab="key"', html)
        js = self.js
        self.assertIn('location.href = "/ops-install.html"', js)
        # install 专属事件只在独立安装页绑定
        self.assertIn('if (PAGE_TOOL === "install")', js)
        self.assertIn('if (PAGE_TOOL === "install" && state.installPkgModalOpen)', js)

    # ---------- docs ----------
    def test_docs_cover_new_model_default_group_and_ux(self):
        for text in (
            "直接选择安装包",
            "Default（默认组）",
            "无需填写版本标签",
            "安装包管理（弹窗）",
            "拖拽",
            "多选",
            "build",
            "缺少目标架构",
            "不高于 DeepFlow Server",
            "四个工具",
            "agent_install_known_hosts",
            "askpass",
        ):
            with self.subTest(where="help", text=text):
                self.assertIn(text, self.help)
        for text in (
            "直接选择安装包",
            "Default（默认组）",
            "build",
            "拖拽",
            "agent_install_known_hosts",
            "30035",
            "只支持非容器",
            "askpass",
        ):
            with self.subTest(where="skill", text=text):
                self.assertIn(text, self.skill)
        for doc, name in ((self.index, "index.html"), (self.landing, "landing.html")):
            with self.subTest(doc=name):
                self.assertIn("直接选择安装包", doc)
                self.assertIn("Default 组", doc)
                self.assertIn("非容器主机", doc)
        for stale in (
            "版本标签必须人工填写",
            "不指定（不自动入组）",
            "所选采集器版本高于环境配置版本",
            "20035",
        ):
            with self.subTest(stale=stale):
                self.assertNotIn(stale, self.help)
                self.assertNotIn(stale, self.skill)


if __name__ == "__main__":
    unittest.main()
