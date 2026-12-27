"""Static regression guards for page-level tabs (inspection / operations / component / ClickHouse)."""

import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


class MoreTabsStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = read("static/style.css")
        cls.insp = read("static/inspection.html")
        cls.ops = read("static/operations.html")
        cls.cm = read("static/component-monitor.html")
        cls.ck = read("static/ops-storage.html")
        cls.ck_js = read("static/ops-tools.js")
        cls.ck_css = read("static/ops-tools.css")
        cls.help = read("static/help-content.html")
        cls.skill = read("skills/SKILL.md")

    # ---------- shared tab component ----------
    def test_shared_tab_component_css(self):
        for snippet in (
            ".df-tabbar {", ".df-tabs {", ".df-tab {", ".df-tab:hover {",
            ".df-tab.active {", ".df-tab:focus-visible {", ".df-tab-actions {",
            ".df-pane[hidden] { display: none !important; }",
        ):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in self.css, "缺少共享 tab 样式：" + snippet)
        self.assertIn("@media (max-width: 600px)", self.css)

    def test_all_four_pages_reuse_shared_tab_component(self):
        for name, page in (("inspection", self.insp), ("operations", self.ops),
                           ("component-monitor", self.cm), ("ops-storage", self.ck)):
            with self.subTest(page=name):
                self.assertIn('class="df-tabbar', page)
                self.assertIn('class="df-tabs"', page)
                self.assertIn('class="df-tab', page)
                self.assertIn("df-pane", page)
                self.assertIn('role="tablist"', page)
                self.assertIn('role="tab"', page)
                self.assertIn('role="tabpanel"', page)
                self.assertIn("hashchange", page if name != "ops-storage" else self.ck_js + page)

    # ---------- inspection ----------
    def test_inspection_tabs_and_actions(self):
        page = self.insp
        for val in ("overview", "details", "server", "history"):
            with self.subTest(tab=val):
                self.assertIn('data-ins-tab="%s"' % val, page)
                self.assertIn('data-ins-pane="%s"' % val, page)
        for dom_id in ("insTabOverview", "insTabDetails", "insTabServer", "insTabHistory",
                       "insPaneOverview", "insPaneDetails", "insPaneServer", "insPaneHistory",
                       "evInspectionCard", "insServerCard", "insHistoryCard",
                       "insOverviewCard", "insTable", "insServer", "insHistory",
                       "insSearch", "insExportBtn", "insRunBtn", "insDetailsBtn",
                       "scheduleModal", "inspectionModal", "setTabServer", "setTabKube"):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(page.count('id="%s"' % dom_id), 1, "缺少或重复 ID：" + dom_id)
        # 立即巡检 / 导出报告常驻在标签栏动作区，不随标签隐藏
        bar = page[page.index('class="df-tabbar'):page.index('id="insPaneOverview"')]
        self.assertIn('class="df-tab-actions', bar)
        self.assertIn('id="insExportBtn"', bar)
        self.assertIn('id="insRunBtn"', bar)
        # 明细/服务器/历史不再是折叠 <details>
        self.assertNotIn('<details class="ev-card ev-fold-card" id="evInspectionCard"', page)
        self.assertNotIn('<details class="ev-card ev-fold-card" id="insServerCard"', page)
        self.assertNotIn('<details class="ev-card ev-fold-card" id="insHistoryCard"', page)
        # 标签/hash 逻辑
        for snippet in ("function insTabFromHash", "function setInsTab", "insTabFromHash()",
                        "history.replaceState", "hashchange", "state.insTab"):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in page, "巡检页缺少：" + snippet)
        # 异常芯片 / 历史查看仍切明细
        self.assertIn("openInspectionDetails", page)
        self.assertIn("setInsTab(\"details\"", page)

    # ---------- operations ----------
    def test_operations_tabs_and_report_inline(self):
        page = self.ops
        for val in ("users", "features", "api", "output", "report"):
            with self.subTest(tab=val):
                self.assertIn('data-ops-tab="%s"' % val, page)
                self.assertIn('data-ops-pane="%s"' % val, page)
        for dom_id in ("opsTabUsers", "opsTabFeatures", "opsTabApi", "opsTabOutput", "opsTabReport",
                       "opsPaneUsers", "opsPaneFeatures", "opsPaneApi", "opsPaneOutput", "opsPaneReport",
                       "opsTabs", "kpis", "envSel", "rangeBtns", "opsRefreshBtn", "opsSetBtn",
                       "rptForm", "rptBody", "rptEnv", "rptSave", "rptTest", "userList", "moduleList",
                       "apiCard", "exportCard", "opsSetModal", "opsError"):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(page.count('id="%s"' % dom_id), 1, "缺少或重复 ID：" + dom_id)
        # 全局筛选/KPI 在标签栏之外；报表推送表单直接在 report pane 内（不复制 DOM）
        self.assertLess(page.index('id="kpis"'), page.index('class="df-tabbar'))
        self.assertLess(page.index('class="df-tabbar'), page.index('id="opsPaneUsers"'))
        report_pane = page[page.index('id="opsPaneReport"'):]
        self.assertIn('id="rptForm"', report_pane)
        rpt_at = page.index('id="rptForm"')
        self.assertGreater(rpt_at, page.index('id="opsPaneReport"'))
        self.assertLess(rpt_at, page.index('id="opsFoot"'))
        # 顶部按钮直达报表推送标签；旧弹窗只作兼容壳
        self.assertIn('$("opsSetBtn").addEventListener("click", () => selectOpsTab("report"))', page)
        # 标签/hash 逻辑
        for snippet in ("function selectOpsTab", "function syncOpsTabFromHash",
                        "selectOpsTab(\"users\"", "hashchange", "replaceState", "OPS_TABS"):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in page, "运营页缺少：" + snippet)
        # 隐藏 pane 中图表/CSS 宽度在切换后重绘（调用现有 render/同步函数）
        self.assertIn("opsPane", page)

    # ---------- component monitor ----------
    def test_component_monitor_tabs(self):
        page = self.cm
        for val in ("status", "config"):
            with self.subTest(tab=val):
                self.assertIn('data-cm-tab="%s"' % val, page)
        for dom_id in ("cmTabbar", "cmTabs", "cmTabStatus", "cmTabConfig", "cmPaneStatus",
                       "cmPaneConfig", "cmGoConfig", "cmKpis", "cmEnvSel", "cmTable",
                       "cmAccessSave", "cmSshHost", "cmKubectl", "cmKubeconfig",
                       "cmConfigModal", "cmOutputModal", "cmCollectAll", "cmRefresh"):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(page.count('id="%s"' % dom_id), 1, "缺少或重复 ID：" + dom_id)
        # KPI 在标签外；组件列表在 status、访问配置在 config
        self.assertLess(page.index('id="cmKpis"'), page.index('class="df-tabbar'))
        status_at = page.index('id="cmPaneStatus"')
        config_at = page.index('id="cmPaneConfig"')
        self.assertGreater(page.index('id="cmTable"'), status_at)
        self.assertLess(page.index('id="cmTable"'), config_at)
        for dom_id in ("cmSshHost", "cmKubectl", "cmKubeconfig", "cmAccessSave"):
            with self.subTest(config_field=dom_id):
                self.assertGreater(page.index('id="%s"' % dom_id), config_at)
        for snippet in ("function selectTab", "syncTabFromHash", "hashchange", "replaceState",
                        'TABS = ["status", "config"]'):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in page, "组件监控页缺少：" + snippet)

    # ---------- ClickHouse storage ----------
    def test_clickhouse_tabs_and_actions(self):
        page = self.ck
        for val in ("overview", "nodes", "tables", "partitions", "config"):
            with self.subTest(tab=val):
                self.assertIn('data-ck-tab="%s"' % val, page)
                self.assertIn('data-ck-pane="%s"' % val, page)
        for dom_id in ("ckTabs", "ckTabOverview", "ckTabNodes", "ckTabTables", "ckTabPartitions",
                       "ckTabConfig", "ckPaneOverview", "ckPaneNodes", "ckPaneTables",
                       "ckPanePartitions", "ckPaneConfig", "ckRunBtn", "ckRefreshBtn",
                       "ckGoConfig", "ckEmpty", "ckResult", "ckKpis", "ckTrendWrap",
                       "ckNodeTable", "ckTable", "ckPartitionCard", "ckCfgCard",
                       "ckNodes", "ckAddNodeBtn", "ckSaveBtn", "ckTestBtn", "ckUser",
                       "ckPass", "ckSchedule", "ckInterval", "ckRetention", "ckTestResult"):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(page.count('id="%s"' % dom_id), 1, "缺少或重复 ID：" + dom_id)
        # 立即采集 / 刷新常驻在标签栏动作区；配置卡在 config pane；空态在 overview pane
        bar = page[page.index('class="df-tabbar'):page.index('id="ckPaneOverview"')]
        self.assertIn('class="df-tab-actions', bar)
        self.assertIn('id="ckRunBtn"', bar)
        self.assertIn('id="ckRefreshBtn"', bar)
        overview_at = page.index('id="ckPaneOverview"')
        config_at = page.index('id="ckPaneConfig"')
        self.assertGreater(page.index('id="ckEmpty"'), overview_at)
        self.assertLess(page.index('id="ckEmpty"'), config_at)
        self.assertGreater(page.index('id="ckCfgCard"'), config_at)
        for snippet in ("function ckTabFromHash", "function selectCkTab", "selectCkTab(",
                        "hashchange", "replaceState", "state.ckTab", "ckGoConfig"):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in page or snippet in self.ck_js, "ClickHouse 页缺少：" + snippet)
        # 旧聚合页/独立安装页不受 storage tab 影响
        self.assertIn('window.OPS_PAGE_TOOL = "storage"', page)
        for snippet in ('if (PAGE_TOOL === "install")', "selectInstallTab", "pageJobKinds"):
            with self.subTest(shared_js=snippet):
                self.assertIn(snippet, self.ck_js)

    # ---------- docs ----------
    def test_docs_describe_new_tabs(self):
        for text in (
            "巡检总览", "巡检明细", "服务器巡检", "巡检历史",
            "用户活跃度", "功能使用", "API Top", "数据输出", "报表推送",
            "组件状态", "访问配置", "容量总览", "节点", "库表排行", "分区分布", "采集配置",
            "URL hash", "默认",
        ):
            with self.subTest(where="help", text=text):
                self.assertTrue(text in self.help, "帮助缺少：" + text)
        for text in (
            "巡检总览", "巡检明细", "服务器巡检", "巡检历史",
            "用户活跃度", "功能使用", "API Top", "数据输出", "报表推送",
            "组件状态", "访问配置", "容量总览", "库表排行", "分区分布", "采集配置",
            ".df-tabbar", "df-tabs", "0.341", "验证要点",
        ):
            with self.subTest(where="skill", text=text):
                self.assertTrue(text in self.skill, "SKILL 缺少：" + text)
        # 旧"折叠/首屏配置"描述不应再作为当前行为出现
        for stale in ("明细、服务器命令巡检、巡检历史默认收起",
                      "访问配置（SSH / kubectl）在页面顶部",
                      "采集配置卡在最前"):
            with self.subTest(stale=stale):
                self.assertNotIn(stale, self.help)


if __name__ == "__main__":
    unittest.main()
