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

    def test_three_pages_reuse_shared_tab_component(self):
        for name, page in (("inspection", self.insp), ("component-monitor", self.cm),
                           ("ops-storage", self.ck)):
            with self.subTest(page=name):
                self.assertIn('class="df-tabbar', page)
                self.assertIn('class="df-tabs"', page)
                self.assertIn('class="df-tab', page)
                self.assertIn("df-pane", page)
                self.assertIn('role="tablist"', page)
                self.assertIn('role="tab"', page)
                self.assertIn('role="tabpanel"', page)
                self.assertIn("hashchange", page if name != "ops-storage" else self.ck_js + page)
        # 平台使用统计已在 0.342 回退为原单页 + 报表推送弹窗，不使用共享标签组件
        self.assertNotIn("df-tabbar", self.ops)
        self.assertNotIn("df-pane", self.ops)

    # ---------- inspection ----------
    def test_inspection_tabs_and_actions(self):
        page = self.insp
        for val in ("result", "history", "settings"):
            with self.subTest(tab=val):
                self.assertIn('data-ins-tab="%s"' % val, page)
                self.assertIn('data-ins-pane="%s"' % val, page)
        # 总览 / 明细 / 服务器巡检合并为「巡检结果」，设置改为页面标签页
        for old in ('data-ins-tab="overview"', 'data-ins-tab="details"',
                    'data-ins-tab="server"', 'id="insTabOverview"',
                    'id="insTabDetails"', 'id="insTabServer"',
                    'id="insPaneOverview"', 'id="insPaneDetails"',
                    'id="insPaneServer"', 'id="insDetailsBtn"',
                    'id="scheduleModal"', 'id="inspectionModal"',
                    'id="scheduleCfgBtn"', 'id="inspectionCfgBtn"'):
            with self.subTest(old=old):
                self.assertNotIn(old, page)
        for dom_id in ("insTabResult", "insTabHistory", "insTabSettings",
                       "insPaneResult", "insPaneHistory", "insPaneSettings",
                       "evInspectionCard", "insServerCard", "insHistoryCard",
                       "insOverviewCard", "insTable", "insServer", "insHistory",
                       "insSearch", "insExportBtn", "insRunBtn",
                       "inspectionForm", "setTabSchedule", "setTabServer",
                       "setTabKube", "setTabThresholds", "setSchedulePane",
                       "setServerPane", "setKubePane", "setThresholdsPane",
                       "insThresholdList", "insThresholdResetBtn", "insCfgMsg",
                       "insEnabled", "insWindow", "insScheduleMode",
                       "insInterval", "insWeekday", "insTime", "insNextRun",
                       "insSettingsCard", "insSettingsSummary"):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(page.count('id="%s"' % dom_id), 1, "缺少或重复 ID：" + dom_id)
        # 立即巡检 / 导出报告常驻在标签栏动作区，不随标签隐藏
        bar = page[page.index('class="df-tabbar'):page.index('id="insPaneResult"')]
        self.assertIn('class="df-tab-actions', bar)
        self.assertIn('id="insExportBtn"', bar)
        self.assertIn('id="insRunBtn"', bar)
        # 总览 / 明细 / 服务器巡检不再是独立标签页或折叠 <details>
        self.assertNotIn('<details class="ev-card ev-fold-card" id="evInspectionCard"', page)
        self.assertNotIn('<details class="ev-card ev-fold-card" id="insServerCard"', page)
        self.assertNotIn('<details class="ev-card ev-fold-card" id="insHistoryCard"', page)
        result = page[page.index('id="insPaneResult"'):page.index('id="insPaneHistory"')]
        self.assertIn('id="insOverviewCard"', result)
        self.assertIn('id="insServer"', result)
        st_start = page.index('id="insPaneSettings"')
        settings = page[st_start:page.index('<div class="ev-foot"', st_start)]
        self.assertIn('id="setSchedulePane"', settings)
        self.assertIn('id="setThresholdsPane"', settings)
        self.assertIn('id="insThresholdList"', settings)
        # 0.415 起移除「巡检项执行」逐项执行设置
        for removed in ('setTabChecks', 'setChecksPane', 'insCheckList',
                        'insHostOptions', '巡检项执行'):
            with self.subTest(removed=removed):
                self.assertNotIn(removed, settings)
        # 设置表单使用页面内的独立字段样式，不能复用只作用于 .modal 的 row1/row2
        for snippet in ('class="ev-field-grid', 'class="ev-field ev-check"',
                        'class="ev-settings-lead"', 'class="ev-settings-note"',
                        'class="ev-settings-desc"'):
            with self.subTest(settings_snippet=snippet):
                self.assertIn(snippet, settings)
        self.assertIn('ev-checkcfg-group', page)
        for snippet in ('.ev-field-grid', '.ev-field.ev-check',
                        '.ev-field-grid[hidden]'):
            with self.subTest(settings_css=snippet):
                self.assertIn(snippet, page)
        self.assertNotIn('class="row2"', settings)
        self.assertNotIn('class="row1"', settings)
        # 标签/hash 逻辑
        for snippet in ("function insTabFromHash", "function setInsTab", "insTabFromHash()",
                        "history.replaceState", "hashchange", "state.insTab",
                        "INS_TAB_ALIAS", "function renderThresholdSettings",
                        "function collectCheckThresholds", "check_thresholds",
                        "/api/env-inspection/checks", "check_results"):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in page, "巡检页缺少：" + snippet)
        # 异常芯片 / 历史查看仍定位到合并后的巡检结果
        self.assertIn("openInspectionDetails", page)
        self.assertIn("setInsTab(\"result\"", page)

    # ---------- operations (0.342 reverted to single page + report modal) ----------
    def test_operations_reverted_to_single_page_and_modal(self):
        page = self.ops
        # 不再有 0.341 的页面内标签结构
        for gone in ("df-tabbar", "df-tabs", "df-pane", "data-ops-tab", "opsPane", "opsTabs",
                     "opsRefreshBtn", "selectOpsTab", "opsSetGoReport"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, page)
        # 恢复 0.340 的单页 + 报表明细弹窗结构
        for dom_id in ("opsSetBtn", "opsSetModal", "opsSetClose", "rptForm", "rptEnv", "rptSave",
                       "rptTest", "rptMsg", "kpis", "userList", "moduleList", "apiCard",
                       "exportCard", "envSel", "rangeBtns", "opsError", "opsFoot"):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(page.count('id="%s"' % dom_id), 1, "缺少或重复 ID：" + dom_id)
        # 环境 / 时间 / KPI / 各分析卡片同页；rptForm 在 opsSetModal 内
        self.assertLess(page.index('id="kpis"'), page.index('class="ops-grid"'))
        modal_at = page.index('id="opsSetModal"')
        self.assertGreater(page.index('id="rptForm"'), modal_at)
        # 顶部按钮打开弹窗（不是切标签）
        self.assertIn('$("opsSetBtn").addEventListener("click", () => showOpsSet(true))', page)
        self.assertIn("function showOpsSet(show)", page)
        self.assertIn('$("rptForm").addEventListener("submit"', page)
        self.assertIn("moduleUserSel", page)
        self.assertIn("apiUserSel", page)

    # ---------- component monitor ----------
    def test_component_monitor_tabs(self):
        page = self.cm
        for dom_id in ("cmTabbar", "cmTabs", "cmPaneOverview", "cmPaneConfig",
                       "cmPanes", "cmGoConfig", "cmKpis", "cmEnvSel", "cmConnTable",
                       "cmAccessSave", "cmAccessConnLink", "cmAccessConnSummary",
                       "cmKubeSummary", "cmKubeConnLink", "cmKubeTestBtn", "cmKubeMsg",
                       "cmPromSummary", "cmPromConnLink", "cmPromTest", "cmPromSave",
                       "cmPromMsg", "cmPromFields",
                       "cmConfigModal", "cmOutputModal", "cmCollectAll", "cmRefresh"):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(page.count('id="%s"' % dom_id), 1, "缺少或重复 ID：" + dom_id)
        # 总览 / 每个组件独立标签页 / 配置；KPI 在总览里，组件面板由脚本按发现结果生成
        self.assertLess(page.index('class="df-tabbar'), page.index('id="cmPaneOverview"'))
        overview_at = page.index('id="cmPaneOverview"')
        config_at = page.index('id="cmPaneConfig"')
        self.assertGreater(page.index('id="cmKpis"'), overview_at)
        self.assertLess(page.index('id="cmKpis"'), config_at)
        self.assertGreater(page.index('id="cmConnTable"'), config_at)
        for dom_id in ("cmKubeSummary", "cmKubeConnLink", "cmKubeTestBtn",
                       "cmPromSummary", "cmPromConnLink", "cmPromTest",
                       "cmPromSave", "cmAccessConnLink", "cmAutoEnabled",
                       "cmInterval", "cmAccessSave"):
            with self.subTest(config_field=dom_id):
                self.assertGreater(page.index('id="%s"' % dom_id), config_at)
        # 常驻动作在标签外（标签栏右侧）
        self.assertLess(page.index('id="cmCollectAll"'), page.index('id="cmPaneOverview"'))
        self.assertLess(page.index('id="cmRefresh"'), page.index('id="cmPaneOverview"'))
        for snippet in ("function selectTab", "syncTabFromHash", "hashchange", "replaceState",
                        "function tabList", "function buildTabs", "function ensureTabs",
                        '"overview"', 'tabKeyForComponent', "data-cm-open",
                        "data-cm-config", "data-cm-collect", "cmTabOverview",
                        'raw === "status"', "function renderKube", "function testKube",
                        "function renderAccess", "function saveAccessWith",
                        "function syncMetricSourceFields", "function testProm",
                        "CENTRAL_CONN_KEYS", "cmCentralConnNote", "connLink(",
                        "/api/env-inspection/kube/test", "/api/component-monitor/prometheus/test",
                        "与自动定时巡检共用"):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in page, "组件监控页缺少：" + snippet)
        # Kubernetes 配置不再在组件监控里维护第二份；字段只来自自动定时巡检
        for old_id in ("cmKubectl", "cmKubeconfig", "cmContext"):
            with self.subTest(old_id=old_id):
                self.assertNotIn('id="%s"' % old_id, page)
        for old_id in ("cmSshHost", "cmKubeEnabled", "cmKubeHost", "cmKubectlPath",
                       "cmKubeconfigPath", "cmKubeContext", "cmKubeSave",
                       "cmPromUrl", "cmPromUser", "cmPromPassword", "cmPromToken",
                       "cmPromVerify", "cmPromClearPassword", "cmPromClearToken",
                       "saveKube"):
            with self.subTest(old_id=old_id):
                self.assertNotIn(old_id, page)

    # ---------- ClickHouse storage ----------
    def test_clickhouse_tabs_and_actions(self):
        page = self.ck
        for val in ("overview", "tables", "config"):
            with self.subTest(tab=val):
                self.assertIn('data-ck-tab="%s"' % val, page)
                self.assertIn('data-ck-pane="%s"' % val, page)
        # 0.347：节点并入容量总览，分区信息改为库表排行弹窗
        for gone in ("ckTabNodes", "ckTabPartitions", "ckPaneNodes", "ckPanePartitions",
                     "data-ck-tab=\"nodes\"", "data-ck-pane=\"partitions\"", "ckGoTables"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, page)
        for dom_id in ("ckTabs", "ckTabOverview", "ckTabTables", "ckTabConfig",
                       "ckPaneOverview", "ckPaneTables", "ckPaneConfig",
                       "ckRunBtn", "ckRefreshBtn",
                       "ckGoConfig", "ckEmpty", "ckResult", "ckTrendWrap",
                       "ckNodeTable", "ckTable", "ckPartitionCard", "ckCfgCard",
                       "ckCap", "ckCapBar", "ckCapLegend", "ckNodesCard",
                       "ckHeroValue", "ckHeroSub", "ckHeroChips",
                       "ckPartModal", "ckPartitionTitle", "ckPartitionBody",
                       "ckPartitionChart", "ckPartitionTable", "ckPartitionByDay",
                       "ckPartitionClose",
                       "ckConnNote", "ckIncludeSystem", "ckSaveBtn", "ckTestBtn",
                       "ckSchedule", "ckScheduleMode", "ckInterval", "ckTime",
                       "ckWeekdays", "ckWeekdaysWrap", "ckIntervalWrap", "ckTimeWrap",
                       "ckRetention", "ckTestResult"):
            with self.subTest(dom_id=dom_id):
                self.assertEqual(page.count('id="%s"' % dom_id), 1, "缺少或重复 ID：" + dom_id)
        for gone_id in ("ckKpis", "ckDiagDetails", "ckInsights", "ckWarnings",
                        "ckUser", "ckPass", "ckInsecure", "ckNodes", "ckAddNodeBtn"):
            with self.subTest(gone_id=gone_id):
                self.assertNotIn('id="%s"' % gone_id, page)
        # 立即采集 / 刷新常驻在标签栏动作区；配置卡在 config pane；空态 / 节点表在 overview pane
        bar = page[page.index('class="df-tabbar'):page.index('id="ckPaneOverview"')]
        self.assertIn('class="df-tab-actions', bar)
        self.assertIn('id="ckRunBtn"', bar)
        self.assertIn('id="ckRefreshBtn"', bar)
        overview_at = page.index('id="ckPaneOverview"')
        tables_at = page.index('id="ckPaneTables"')
        config_at = page.index('id="ckPaneConfig"')
        self.assertGreater(page.index('id="ckEmpty"'), overview_at)
        self.assertLess(page.index('id="ckEmpty"'), config_at)
        self.assertGreater(page.index('id="ckCfgCard"'), config_at)
        self.assertGreater(page.index('id="ckNodeTable"'), overview_at)
        self.assertLess(page.index('id="ckNodeTable"'), tables_at)
        # 分区信息放在独立弹窗，保持在三个标签页之外
        modal_at = page.index('id="ckPartModal"')
        self.assertGreater(page.index('id="ckPartitionCard"'), modal_at)
        self.assertGreater(page.index('id="ckPartitionTable"'), modal_at)
        self.assertGreater(modal_at, config_at)
        for snippet in ("function ckTabFromHash", "function selectCkTab", "selectCkTab(",
                        "hashchange", "replaceState", "state.ckTab", "ckGoConfig",
                        "CK_TAB_ALIASES", "openCkPartitionModal", "closeCkPartitionModal"):
            with self.subTest(snippet=snippet):
                self.assertTrue(snippet in page or snippet in self.ck_js, "ClickHouse 页缺少：" + snippet)
        # 库表行的分区按钮在弹窗内展示，不再切换标签页
        self.assertNotIn('selectCkTab("partitions")', self.ck_js)
        self.assertIn("loadCkPartitions(btn.dataset.db, btn.dataset.table)", self.ck_js)
        # 旧聚合页/独立安装页不受 storage tab 影响
        self.assertIn('window.OPS_PAGE_TOOL = "storage"', page)
        for snippet in ('if (PAGE_TOOL === "install")', "selectInstallTab", "pageJobKinds"):
            with self.subTest(shared_js=snippet):
                self.assertIn(snippet, self.ck_js)

    def test_clickhouse_table_name_column_has_width_cap(self):
        # 表明细第一列限制宽度，长表名省略并提供完整 title，避免把其他列挤到最右。
        self.assertIn(".ck-table th:nth-child(1), .ck-table td:nth-child(1) { width: 340px; max-width: 340px; }", self.ck_css)
        self.assertIn(".ck-table th:last-child, .ck-table td:last-child { width: 64px; min-width: 64px; }", self.ck_css)
        self.assertIn(".ck-tbl-name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }", self.ck_css)
        self.assertIn("<td class=\"name\" title=\"' + esc(t.key)", self.ck_js)

    # ---------- docs ----------
    def test_docs_describe_new_tabs(self):
        for text in (
            "巡检结果", "巡检明细", "服务器命令巡检", "巡检历史", "巡检设置", "阈值设置",
            "用户活跃度", "功能使用", "API 调用 Top", "数据输出", "报表推送",
            "组件标签页", "Kubernetes 配置", "SSH 直连", "容量总览", "节点", "库表排行", "分区分布", "采集配置",
            "URL hash", "默认", "0.342 回退", "运营总览页右上角「报表推送」按钮",
        ):
            with self.subTest(where="help", text=text):
                self.assertTrue(text in self.help, "帮助缺少：" + text)
        for text in (
            "巡检结果", "巡检明细", "服务器命令巡检", "巡检历史", "巡检设置", "阈值设置",
            "用户活跃度", "功能使用", "API 调用 Top", "数据输出", "报表推送",
            "组件标签页", "Kubernetes 配置", "SSH 直连", "容量总览", "库表排行", "分区分布", "采集配置",
            ".df-tabbar", "df-tabs", "0.342", "验证要点", "平台使用统计已回退单页",
        ):
            with self.subTest(where="skill", text=text):
                self.assertTrue(text in self.skill, "SKILL 缺少：" + text)
        # 运营页已回退：SKILL / help 不应再残留五标签页的当前态描述
        for token in ("#opsTabs", "#opsRefreshBtn", "#opsPaneReport", "#opsPaneUsers",
                      "本次标签页：", "报表推送设置内联"):
            with self.subTest(stale_ops=token):
                self.assertNotIn(token, self.skill)
                self.assertNotIn(token, self.help)
        # 旧"折叠/首屏配置"描述不应再作为当前行为出现
        for stale in ("明细、服务器命令巡检、巡检历史默认收起",
                      "访问配置（SSH / kubectl）在页面顶部",
                      "采集配置卡在最前"):
            with self.subTest(stale=stale):
                self.assertNotIn(stale, self.help)


if __name__ == "__main__":
    unittest.main()
