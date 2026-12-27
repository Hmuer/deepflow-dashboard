"""Static regression guards for collector install (tabs, node groups, live logs, reports)."""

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
    def test_page_has_four_independent_tabs(self):
        for text in (
            "节点", "安装", "报告", "脚本",
            "先创建节点组", "节点组只保存 IP / 端口 / 用户名",
            "不保存登录密码与 sudo 密码",
            "实时安装日志", "安装报告", "永久保存",
            "生成手动安装脚本", "Default（默认组）",
            "本次凭据", "askpass", "不写入平台数据",
            "仅支持密码认证，不支持 SSH 私钥 / 跳板机",
            "仅支持非容器 systemd 主机（rpm / dpkg）",
        ):
            with self.subTest(text=text):
                self.assertTrue(text in self.page, "缺少：%s" % text)
        for itab in ("nodes", "install", "reports", "scripts"):
            with self.subTest(itab=itab):
                self.assertIn('id="instTab%s"' % itab.capitalize(), self.page)
                self.assertIn('data-itab="%s"' % itab, self.page)
                self.assertIn('data-ipane="%s"' % itab, self.page)
                self.assertIn('id="instPane%s"' % itab.capitalize(), self.page)
        self.assertIn('id="instTabs"', self.page)
        self.assertEqual(self.page.count('class="ot-pane"'), 4)
        self.assertEqual(self.page.count('class="inst-sym"'), 4)
        self.assertNotIn('id="jobCard"', self.page)
        self.assertNotIn('id="otTabs"', self.page)

    def test_page_removed_old_target_and_manual_script_dom(self):
        for old in (
            'id="installTargetList"', 'id="installTargetText"',
            'id="installTargetAdd"', 'id="installTargetCount"',
            'id="installTargetTable"', 'id="installTargetsCard"',
            'id="installManualCard"', 'id="installGenBtn"',
            'id="installYaml"', 'id="installScript"', 'id="installDownload"',
            'id="installNotes"', 'id="installResult"', 'id="installActionSummary"',
            'id="installVersion"', 'id="installPkgVersion"',
            'id="installPkgUpload"', 'id="installPkgCard"',
            'id="installApplyDefaults"', 'id="installClearPasswords"',
            'id="installClearTargets"', 'id="installResultSummary"',
        ):
            with self.subTest(old=old):
                self.assertTrue(old not in self.page, "不应存在：%s" % old)
        for old_text in ("版本标签（人工填写）", "安装包版本（人工指定）",
                         "不指定（不自动入组）", "20035"):
            with self.subTest(old_text=old_text):
                self.assertNotIn(old_text, self.page)

    def test_page_node_tab_ids(self):
        for dom_id in (
            "instTabNodes", "instPaneNodes", "nodeGroupsCard", "nodeGroupName",
            "nodeGroupCreate", "nodeGroupMsg", "nodeGroupList", "nodeDetailCard",
            "nodeCount", "nodeSaveState", "nodeEmpty", "nodeEditor", "nodeGroupTitle",
            "nodeBulkText", "nodeDefaultPort", "nodeDefaultUser", "nodeBulkAdd",
            "nodeBulkMsg", "nodeMsg", "nodeList",
        ):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(self.page.count('id="%s"' % dom_id), 1,
                                 "缺少或重复的页面 ID：%s" % dom_id)
        self.assertNotIn('id="nodePassword"', self.page)
        self.assertNotIn("nodeTargetPassword", self.page)

    def test_page_install_tab_and_live_log_ids(self):
        for dom_id in (
            "instTabInstall", "instPaneInstall", "installCfgCard",
            "installNodeGroup", "installNoGroupHint", "installGoNodes",
            "installNodeGroupInfo", "installPackage", "installPkgManageBtn",
            "installGroup", "installPort", "installControllers",
            "installControllerInfo", "installForce", "installOverwrite",
            "installPassword", "installSudoPassword", "installCoverageHint",
            "installEnvHint", "installCapHint", "installLockHint",
            "installCheckBtn", "installRunBtn", "installMsg",
            "installLogCard", "installLogStatus", "installLogMeta",
            "installLogBar", "installLogCounts", "installLogList",
            "installLogNew", "installLogSummary", "installReportBtn",
        ):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(self.page.count('id="%s"' % dom_id), 1,
                                 "缺少或重复的页面 ID：%s" % dom_id)
        self.assertIn(">检测节点组</button>", self.page)
        self.assertIn(">开始安装</button>", self.page)
        self.assertIn('id="installPort" min="1" max="65535" value="30035"', self.page)
        self.assertIn('id="installPassword" autocomplete="new-password"', self.page)
        self.assertIn('id="installSudoPassword" autocomplete="new-password"', self.page)
        self.assertIn("不保存登录密码与 sudo 密码", self.page)
        self.assertIn("只用于本次检测 / 安装，不保存", self.page)

    def test_page_report_tab_ids(self):
        for dom_id in (
            "instTabReports", "instPaneReports", "reportListCard", "reportCount",
            "reportRefreshBtn", "reportMsg", "reportList", "reportDetailCard",
            "reportDetailRefresh", "reportCopyBtn", "reportDownloadBtn",
            "reportEmpty", "reportDetail", "reportTitle", "reportStatus",
            "reportMeta", "reportOverview", "reportResultsTable",
            "reportLogsWrap", "reportLogsSummary", "reportLogs",
        ):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(self.page.count('id="%s"' % dom_id), 1,
                                 "缺少或重复的页面 ID：%s" % dom_id)
        for text in ("永久保存", "不含密码", "下载 JSON", "复制摘要", "逐节点结果", "安装日志"):
            with self.subTest(text=text):
                self.assertTrue(text in self.page, "缺少：%s" % text)

    def test_page_script_tab_ids(self):
        for dom_id in (
            "instTabScripts", "instPaneScripts", "scriptCfgCard", "scriptGroup",
            "scriptControllers", "scriptPort", "scriptGenBtn", "scriptMsg",
            "scriptResultCard", "scriptEmpty", "scriptActions", "scriptResult",
            "scriptYaml", "scriptContent", "scriptNotes", "scriptCopyYaml",
            "scriptCopyBtn", "scriptDownloadBtn",
        ):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(self.page.count('id="%s"' % dom_id), 1,
                                 "缺少或重复的页面 ID：%s" % dom_id)
        self.assertIn('id="scriptPort" min="1" max="65535" value="30035"', self.page)
        self.assertIn("不读取节点组与安装包", self.page)
        self.assertIn("生成手动安装脚本", self.page)

    def test_package_modal_preserved_before_confirm_modal(self):
        self.assertIn('id="installPkgModal"', self.page)
        self.assertIn('id="installPkgDrop"', self.page)
        self.assertIn('id="installPkgFile" accept=".rpm,.deb,.zip" multiple hidden', self.page)
        self.assertNotIn('id="installPkgVersion"', self.page)
        self.assertLess(self.page.index('id="installPkgModal"'),
                        self.page.index('id="otModal"'))
        self.assertIn('id="installPkgTable"', self.page)
        self.assertIn('id="installPkgModalClose"', self.page)
        self.assertIn('id="installPkgProgress"', self.page)

    # ---------- JS wiring ----------
    def test_js_tabs_nodes_and_install_wiring(self):
        js = self.js
        for snippet in (
            "/api/ops-tools/install-node-groups",
            "/api/ops-tools/install-node-groups/save",
            "/api/ops-tools/install-node-groups/delete",
            "/api/ops-tools/install-records",
            "/api/ops-tools/agents/install/",
            'dry ? "check" : "run"',
            "selectInstallTab",
            "loadNodeGroups", "renderNodeGroups", "createNodeGroup",
            "saveNodeGroup", "deleteNodeGroup", "renderNodes",
            "openNodeEdit", "finishNodeEdit", "flushNodeEdit",
            "addNodesBulk", "removeNode",
            "loadInstall", "fillInstallNodeGroupOptions",
            "renderInstallNodeGroupInfo", "installLockReason",
            "updateInstallButtons", "installSubmit", "refreshInstallJob",
            "applyInstallJob", "renderInstallLogView", "renderInstallLogs",
            "handleInstallFinished", "resetInstallLogView",
            "loadInstallReports", "renderInstallReportList",
            "loadInstallReportDetail", "renderInstallReportDetail",
            "selectInstallReport", "installReportStatus",
            "installReportResultRows", "installReportSummaryText",
            "resetInstallReportView", "generateScript", "renderScriptResult",
            "bindInstallEvents",
            "logs", "node_group", "password", "sudo_password",
            "data-ng-pick", "data-ng-delete",
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in js, "缺少：%s" % snippet)
        # 挂载/任务守卫
        self.assertIn("function applyInstallJob", js)
        self.assertIn("state.jobDone", js)
        self.assertIn("refreshInstallJob", js)
        self.assertIn("hashchange", js)
        for old in ("installTargetList", "installTargetText", "installManualCard",
                    "installGenBtn", "installApplyDefaults", "installClearPasswords",
                    "syncInstallJobCard", "installJobUsesTargetList"):
            with self.subTest(old=old):
                self.assertTrue(old not in js, "不应存在：%s" % old)

    def test_js_report_download_copy_and_logs(self):
        js = self.js
        for snippet in (
            "install-report-", "Blob", "download",
            "navigator.clipboard", "installReportStatus",
            "logs_truncated", "reportLogs", "reportDownloadBtn",
            "reportCopyBtn", "reportRefreshBtn",
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in js, "缺少：%s" % snippet)

    def test_js_upload_and_security(self):
        html = self.html
        self.assertIsNone(re.search(r"\b(alert|confirm|prompt)\s*\(", html))
        self.assertNotIn("sessionStorage", html)
        self.assertIn('setRequestHeader("Content-Type", "application/octet-stream")', self.js)
        self.assertIn("xhr.send(file)", self.js)
        self.assertIn("upload?filename=", self.js)
        self.assertNotIn("upload?version=", self.js)
        self.assertNotIn("agent-packages/rename", self.js)
        self.assertIn("pagehide", self.js)
        self.assertIn("clearInstallSecrets", self.js)
        self.assertNotIn("localStorage.setItem(\"df_install", html)
        self.assertNotIn("平台不写入磁盘", html)
        self.assertIn("不写入平台数据、任务记录与日志", self.page)

    def test_js_render_job_null_safe_and_install_page_job_kinds(self):
        js = self.js
        self.assertIn('const card = $("jobCard");', js)
        self.assertIn("if (!card) return;", js)
        # 安装页不再由 resumeRunningJob 恢复任务（改由 refreshInstallJob）
        self.assertIn('if (PAGE_TOOL === "install") return [];', js)

    def test_css_symmetric_layout_and_log_styles(self):
        css = self.css
        for snippet in (
            ".inst-sym", "grid-template-columns: repeat(2, minmax(0, 1fr))",
            ".inst-log-list", ".inst-log-line", ".report-list", ".report-item",
            ".node-group-list", ".node-group-item", ".node-list", ".node-item",
            ".inst-status", ".inst-card-foot",
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in css, "缺少：%s" % snippet)
        self.assertIn("@media (max-width: 1100px)", css)
        self.assertIn(".install-pkg-modal", css)
        self.assertIn(".ot-upload {", css)

    # ---------- backend ----------
    def test_server_routes_helpers(self):
        src = self.server
        for snippet in (
            '"/api/ops-tools/install-node-groups"',
            '"/api/ops-tools/install-node-groups/save"',
            '"/api/ops-tools/install-node-groups/delete"',
            '"/api/ops-tools/install-records"',
            '"/api/ops-tools/agent-packages"',
            '"/api/ops-tools/agent-packages/upload"',
            '"/api/ops-tools/agent-packages/delete"',
            '"/api/ops-tools/agents/install/check"',
            '"/api/ops-tools/agents/install/run"',
            "def _opt_node_group_save", "def _opt_node_group_delete",
            "def _opt_node_group_clean", "def _opt_node_group_node_clean",
            "def _opt_record_create", "def _opt_record_save",
            "def _opt_record_sync", "def _opt_record_finalize",
            "def _opt_record_init", "def _opt_record_list", "def _opt_record_get",
            "def _opt_install_log", "def _opt_install_redact",
            "def _opt_agent_install_worker", "def _opt_install_start",
            "def _opt_ssh_run",
            "_OPT_INSTALL_RECORD_DIR", "_OPT_INSTALL_RECORD_LOG_KEEP = 8000",
            "_OPT_INSTALL_LOG_KEEP = 3000", "_OPT_INSTALL_RECORD_LIST_LIMIT = 200",
            "_OPT_NODE_GROUP_MAX = 200",
            'body.get("node_group")',
            "请填写本次安装的登录密码（节点组不保存密码）",
            "节点组不存在或已被删除，请重新选择",
            "还没有节点，请先在「节点」页添加节点",
            "该节点组正在被安装 / 检测任务使用，请等待任务结束",
            "on_line=on_line",
            "meta[\"node_group\"]",
            "install_node_groups", "_opt_record_init()",
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in src, "缺少：%s" % snippet)
        # 版本标签 / rename 已移除
        self.assertNotIn("_opt_pkg_rename", src)
        self.assertNotIn("/api/ops-tools/agent-packages/rename", src)
        self.assertNotIn("_OPT_PKG_VERSION_RE", src)
        # 原始二进制上传必须在 _json_body() 之前处理
        post_at = src.index("def do_POST(self):")
        upload_at = src.index('if path == "/api/ops-tools/agent-packages/upload":', post_at)
        body_at = src.index("body = self._json_body()", post_at)
        self.assertLess(upload_at, body_at)

    def test_server_logs_and_records_do_not_persist_passwords(self):
        src = self.server
        for snippet in (
            "def _opt_install_log", "def _opt_record_save",
            "install_records/", "_opt_install_redact",
            "logs_truncated", '"status": "running"', "interrupted",
            "\"jobs\": [dict(j, logs=[]) for j in _OPT_JOBS.values()]",
            '"install_node_groups": _OPT_STORE.get("install_node_groups") or []',
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in src, "缺少：%s" % snippet)
        # 节点组与记录不写密码字段
        ng_save = src[src.index("def _opt_node_group_save"):src.index("def _opt_node_group_delete")]
        self.assertNotIn("password", ng_save)
        rec_create = src[src.index("def _opt_record_create"):src.index("def _opt_record_counts_from_job")]
        self.assertNotIn("password", rec_create)
        self.assertIn('"targets"', rec_create)
        self.assertIn('"node_group": ng', rec_create)
        # 日志默认不保存到 ops_tools.json，记录目录已 gitignore
        self.assertIn("install_records/", self.gitignore)
        # 节点组删除保护 / 记录中断标记
        self.assertIn("meta", src[src.index("def _opt_node_group_delete"):src.index("# ---- 永久安装记录")])
        init_block = src[src.index("def _opt_record_init"):src.index("def _opt_record_summary")]
        self.assertIn('rec["status"] = "interrupted"', init_block)

    def test_server_install_start_uses_node_group_and_shared_password(self):
        src = self.server
        block = src[src.index("def _opt_install_start("):src.index("\n_opt_pkg_init()\n")]
        for snippet in (
            "ng = _opt_node_group_find(ng_id)",
            "pw = body.get(\"password\")",
            "sudo_pw = body.get(\"sudo_password\")",
            '"nodes": [{"host": t["host"], "port": t["port"], "user": t["user"]}',
            "检测节点组 %s",
            "批量安装采集器 %s · %s",
            "meta[\"node_group\"]",
            "_opt_install_targets_clean(body.get(\"targets\"))",
            "targets = []",
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in block, "缺少：%s" % snippet)
        meta_block = block[block.index("meta = {"):block.index('job = _opt_job_start("agent_install"')]
        self.assertNotIn("password", meta_block)
        self.assertNotIn('"targets"', meta_block)

    # ---------- legacy aggregator page ----------
    def test_legacy_ops_tools_has_no_install_tab(self):
        html = self.legacy
        self.assertNotIn('data-tab="install"', html)
        self.assertNotIn('id="pane-install"', html)
        self.assertNotIn("installVersion", html)
        self.assertIn("四个工具", html)
        self.assertIn('href="/ops-install.html"', html)
        for tab in ("npb", "cloud", "agents", "key"):
            self.assertIn('data-tab="%s"' % tab, html)
        js = self.js
        self.assertIn('location.href = "/ops-install.html"', js)
        self.assertIn('PAGE_TOOL === "install"', js)

    # ---------- docs ----------
    def test_docs_cover_tabs_node_groups_logs_reports(self):
        for text in (
            "节点 / 安装 / 报告 / 脚本", "四个标签页", "节点组",
            "实时安装日志", "安装报告", "永久", "install_records",
            "install-node-groups", "不保存登录密码",
            "Default（默认组）", "自动切到「报告」", "askpass",
            "agent_install_known_hosts", "四个工具",
        ):
            with self.subTest(where="help", text=text):
                self.assertTrue(text in self.help, "缺少：%s" % text)
        for text in (
            "四标签页", "节点组", "实时日志", "永久安装记录",
            "install_records", "install-node-groups", "install-records",
            "不保存登录密码", "installReportStatus", "clearInstallSecrets",
            "node_group", "light=1", "interrupted", "logs_truncated",
        ):
            with self.subTest(where="skill", text=text):
                self.assertTrue(text in self.skill, "缺少：%s" % text)
        for doc, name in ((self.index, "index.html"), (self.landing, "landing.html")):
            with self.subTest(doc=name):
                self.assertIn("节点组", doc)
                self.assertIn("安装报告", doc)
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
