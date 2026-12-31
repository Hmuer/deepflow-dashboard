"""Static regression guards for the platform operations toolbox (stdlib only)."""

import os
import re
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "static")


def read_static(name):
    with open(os.path.join(STATIC, name), "r", encoding="utf-8") as fh:
        return fh.read()


class OpsToolsStaticTests(unittest.TestCase):
    def test_toolbox_page_has_four_legacy_tabs_and_shared_scripts(self):
        html = read_static("ops-tools.html")
        for label in (
            "分发策略导入导出", "云资源录入", "采集器批量升级", "云平台密钥解密",
        ):
            with self.subTest(label=label):
                self.assertIn(label, html)
        self.assertNotIn('data-tab="storage"', html)
        # 采集器安装已独立为 /ops-install.html，旧聚合页不再保留 install 页签 / pane；
        # 旧 #install 书签由 ops-tools.js 重定向到独立页面。
        self.assertNotIn('data-tab="install"', html)
        self.assertNotIn('id="pane-install"', html)
        self.assertNotIn("installVersion", html)
        self.assertIn("四个工具", html)
        self.assertIn('href="/ops-install.html"', html)
        js = read_static("ops-tools.js")
        self.assertIn('location.href = "/ops-install.html"', js)
        self.assertIn('href="/ops-storage.html"', html)
        for snippet in (
            'class="feature-title" data-feature-nav',
            'id="readmeBtn"', "data-logout", 'src="/static/feature-nav.js"',
            'src="/static/help.js"', 'src="/static/search-select.js"',
            'src="/static/env-guide.js"', 'src="/static/version.js"',
            'class="js-app-version"',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)
        self.assertNotIn('data-tab="components"', html)

    def test_component_monitor_is_its_own_feature(self):
        page = read_static("component-monitor.html")
        for text in (
            "开源组件监控", "cmKpis", "cmConfigModal", "cmOutputModal",
            "/api/component-monitor", "kubectl exec", "Shell 模式",
        ):
            with self.subTest(text=text):
                self.assertIn(text, page)
        env = read_static("environment.html")
        self.assertNotIn("evDepsCard", env)
        self.assertNotIn("/api/env-dependencies", env)
        with open(os.path.join(ROOT, "server.py"), "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('path == "/api/component-monitor"', src)
        self.assertIn('path == "/api/component-monitor/access"', src)
        self.assertIn('path == "/api/component-monitor/save"', src)
        self.assertIn('path == "/api/component-monitor/collect"', src)
        self.assertIn("def build_env_dependencies", src)

    def test_npb_policy_tool_supports_csv_and_excel(self):
        html = read_static("ops-tools.html")
        self.assertIn('href="/api/ops-tools/npb/template"', html)
        self.assertIn('href="/api/ops-tools/npb/template?format=xlsx"', html)
        self.assertIn(
            'accept=".csv,.xlsx,text/csv,'
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"', html)
        self.assertIn("Excel", html)
        self.assertIn("CSV", html)
        self.assertNotIn("format=json", html)
        self.assertNotIn("JSON 模板", html)
        help_html = read_static("help-content.html")
        self.assertIn("导出当前环境全部分发策略为 CSV", help_html)
        self.assertIn("Excel 工作簿模板（按类型分 Sheet）", help_html)
        self.assertNotIn("导出当前环境全部分发策略为 JSON", help_html)

    def test_npb_import_is_left_and_export_is_right(self):
        html = read_static("ops-tools.html") + "\n" + read_static("ops-tools.css")
        self.assertIn(".npb-layout", html)
        self.assertIn("grid-template-columns: repeat(2, minmax(0, 1fr))", html)
        self.assertIn(".npb-layout .ot-row { min-height: 30px; }", html)
        self.assertIn(".npb-layout .ot-note { margin-top: auto; min-height: 5.1em; }", html)
        self.assertIn(".key-layout { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr))", html)
        pane = html[html.index('id="pane-npb"'):html.index('id="pane-cloud"')]
        import_at = pane.index('class="ot-card npb-import"')
        export_at = pane.index('class="ot-card npb-export"')
        self.assertLess(import_at, export_at)
        self.assertLess(pane.index('id="npbImportBtn"'),
                        pane.index('id="npbExportLink"'))
        imp = pane[import_at:export_at]
        exp = pane[export_at:]
        self.assertEqual(imp.count('class="ot-row"'), exp.count('class="ot-row"'))
        self.assertEqual(imp.count('class="ot-note"'), exp.count('class="ot-note"'))

    def test_npb_import_is_file_only(self):
        html = read_static("ops-tools.html")
        pane = html[html.index('id="pane-npb"'):html.index('id="pane-cloud"')]
        self.assertIn('id="npbFile"', pane)
        self.assertNotIn('id="npbText"', pane)
        self.assertNotIn("粘贴", pane)
        self.assertNotIn("npbText", html)
        self.assertIn("上传 CSV 文件", pane)
        self.assertIn("Excel（.xlsx）", pane)

    def test_home_navigation_landing_and_help_list_the_new_features(self):
        for href in (
            "/ops-npb.html", "/ops-cloud.html", "/ops-agents.html",
            "/ops-install.html", "/ops-storage.html", "/ops-key.html",
        ):
            with self.subTest(href=href):
                self.assertIn('href="%s"' % href, read_static("index.html"))
                self.assertIn('href: "%s"' % href, read_static("feature-nav.js"))
        self.assertNotIn('href: "/ops-tools.html"', read_static("feature-nav.js"))
        self.assertIn('href="/component-monitor.html"', read_static("index.html"))
        self.assertIn("开源组件监控", read_static("index.html"))
        self.assertIn('href: "/component-monitor.html"', read_static("feature-nav.js"))
        self.assertIn("开源组件监控", read_static("landing.html"))
        self.assertIn("开源组件监控", read_static("help-content.html"))
        self.assertIn("共 16 项功能", read_static("landing.html"))
        # 数据盘 / 库表容量页面已升级为平台容量分析（Server / ClickHouse / MySQL）
        for text in ("平台容量分析",):
            self.assertIn(text, read_static("index.html"))
            self.assertIn(text, read_static("landing.html"))
            self.assertIn(text, read_static("help-content.html"))
            self.assertIn(text, read_static("feature-nav.js"))
            self.assertIn("ClickHouse", read_static("index.html"))
            self.assertIn("ClickHouse", read_static("landing.html"))
            self.assertIn("ClickHouse", read_static("help-content.html"))
            self.assertNotIn("数据盘 / 库表容量", read_static("index.html"))
            self.assertNotIn("数据盘 / 库表容量", read_static("feature-nav.js"))

    def test_six_tools_are_independent_pages(self):
        tools = [
            ("ops-npb.html", "分发策略导入导出", "npb"),
            ("ops-cloud.html", "云资源录入", "cloud"),
            ("ops-agents.html", "采集器批量升级", "agents"),
            ("ops-install.html", "采集器安装", "install"),
            ("ops-storage.html", "平台容量分析", "storage"),
            ("ops-key.html", "云平台密钥解密", "key"),
        ]
        for filename, title, tool in tools:
            page = read_static(filename)
            with self.subTest(page=filename):
                self.assertIn("<title>DeepFlow · %s</title>" % title, page)
                self.assertIn(">%s</h1>" % title, page)
                self.assertIn('window.OPS_PAGE_TOOL = "%s"' % tool, page)
                self.assertIn('src="/static/ops-tools.js"', page)
                self.assertIn('href="/static/ops-tools.css"', page)
                self.assertNotIn('id="otTabs"', page)
                if tool == "install":
                    # 采集器安装页内部有 节点 / 安装 / 报告 / 脚本 四个标签页（0.339 起）
                    self.assertIn('id="instTabs"', page)
                    self.assertEqual(page.count('class="ot-pane"'), 4)
                    for ipane in ("nodes", "install", "reports", "scripts"):
                        self.assertIn('data-ipane="%s"' % ipane, page)
                else:
                    self.assertIn('id="pane-%s"' % tool, page)
                    self.assertEqual(page.count('class="ot-pane"'), 1)
                    for other, _label, other_tool in tools:
                        if other_tool != tool:
                            self.assertNotIn('id="pane-%s"' % other_tool, page)
        self.assertTrue(read_static("ops-tools.js"))
        self.assertTrue(read_static("ops-tools.css"))

    def test_home_is_three_horizontal_rows(self):
        html = read_static("index.html")
        self.assertIn(".home-cols { display: flex; flex-direction: column;", html)
        self.assertIn(".home-col-list { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));", html)
        self.assertNotIn("home-col-desc", html)
        self.assertNotIn("home-count", html)
        self.assertNotIn("home-lead", html)
        self.assertNotIn("功能类型", html)
        # 0.417 起页脚统计新增「当前平台使用统计」入口（#homeUsage），共 4 项
        self.assertEqual(html.count('class="home-stat"') + html.count('class="home-stat '), 4)
        self.assertIn(".home-stat b { font-family: var(--display); font-size: 16px;", html)
        self.assertIn(".home-stat > span { display: inline-flex; align-items: center; gap: 5px; font-family: var(--mono); font-size: 10px;", html)
        self.assertIn('<h3 id="home-type-assure-title">运维工具</h3>', html)
        self.assertNotIn("home-hero", html)
        self.assertIn('<h1><span>工作台</span><span class="home-crumb-sep">/</span><span>功能首页</span></h1>', html)
        head = html[html.index('<div class="home-head">'):html.index('<div class="home-cols">')]
        self.assertNotIn("home-stats", head)
        self.assertIn('class="home-foot"', html)
        self.assertGreater(html.index('class="home-stats"'), html.index('class="home-foot"'))
        self.assertIn(".home-foot { margin-top: auto; padding-top: 14px; border-top: 1px solid var(--line); font-family: var(--mono); font-size: 10.5px; color: var(--dim); display: flex; align-items: center; justify-content: space-between;", html)
        nav = read_static("feature-nav.js")
        self.assertIn('group: "运维工具"', nav)
        self.assertNotIn('group: "平台运维"', nav)
        self.assertIn("运维工具三大类共 16 项功能", read_static("landing.html"))

    def test_home_and_nav_group_four_features_under_operations_observation(self):
        html = read_static("index.html")

        def section(section_id):
            start = html.index('id="%s"' % section_id)
            return html[start:html.index("</section>", start)]

        runtime = section("home-type-runtime")
        assure = section("home-type-assure")
        moved = ("流量分发分析", "平台容量分析", "自动定时巡检", "开源组件监控")
        for title in moved:
            with self.subTest(title=title):
                self.assertIn("<h4>%s</h4>" % title, runtime)
                self.assertNotIn("<h4>%s</h4>" % title, assure)
        self.assertEqual(runtime.count('class="home-tile"'), 7)
        self.assertEqual(assure.count('class="home-tile"'), 6)
        self.assertIn('<span class="home-col-count">7 项</span>', runtime)
        self.assertIn('<span class="home-col-count">6 项</span>', assure)

        nav = read_static("feature-nav.js")
        for title in moved:
            with self.subTest(nav=title):
                self.assertIn('label: "%s", group: "运营观测"' % title, nav)
        self.assertIn(
            '<b>运营观测</b>（流量分发分析、资源资产清单、平台容量分析、平台使用统计、平台运行状态、开源组件监控、自动定时巡检）',
            read_static("help-content.html"),
        )

    def test_home_and_nav_follow_configured_feature_order(self):
        html = read_static("index.html")

        def section(section_id):
            start = html.index('id="%s"' % section_id)
            return html[start:html.index("</section>", start)]

        runtime_order = [
            "流量分发分析", "资源资产清单", "平台容量分析", "平台使用统计",
            "平台运行状态", "开源组件监控", "自动定时巡检",
        ]
        assure_order = [
            "分发策略导入导出", "云资源录入", "云平台密钥解密",
            "采集器安装", "采集器批量升级", "版本变更比对",
        ]
        runtime = section("home-type-runtime")
        assure = section("home-type-assure")
        self.assertEqual(re.findall(r"<h4>([^<]+)</h4>", runtime), runtime_order)
        self.assertEqual(re.findall(r"<h4>([^<]+)</h4>", assure), assure_order)

        nav = read_static("feature-nav.js")
        self.assertEqual(
            re.findall(r'label: "([^"]+)", group: "运营观测"', nav), runtime_order)
        self.assertEqual(
            re.findall(r'label: "([^"]+)", group: "运维工具"', nav), assure_order)

    def test_upload_controls_share_custom_component(self):
        cases = [
            ("ops-npb.html", "npbFile",
             ".csv,.xlsx,text/csv,"
             "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            ("ops-cloud.html", "cloudCsvFile", ".csv,text/csv"),
            ("ops-key.html", "keyCaFile", ".crt,.pem,.txt"),
        ]
        for filename, input_id, accept in cases:
            page = read_static(filename)
            with self.subTest(page=filename):
                self.assertEqual(page.count('class="ot-upload"'), 1)
                self.assertIn('id="%s" class="ot-upload-input" accept="%s"' % (input_id, accept), page)
                self.assertIn('data-upload-name', page)
                self.assertIn('data-upload-empty=', page)
                self.assertIn('class="ot-upload-action"', page)
                self.assertNotIn('class="ot-input" style="max-width:340px"', page)
        # 采集器安装页改为多文件拖拽上传弹窗（安装包一次可多选），不走单文件 .ot-upload 组件；
        # 文件输入隐藏、保留 id/accept/multiple，由 #installPkgDrop 触发。
        install = read_static("ops-install.html")
        self.assertIn('id="installPkgDrop"', install)
        self.assertIn('id="installPkgFile"', install)
        self.assertIn('accept=".rpm,.deb,.zip" multiple hidden', install)
        self.assertNotIn('id="installPkgVersion"', install)
        legacy = read_static("ops-tools.html")
        self.assertEqual(legacy.count('class="ot-upload"'), 3)
        js = read_static("ops-tools.js")
        self.assertIn("function syncUploadDisplay(input)", js)
        self.assertIn("function initUploads()", js)
        self.assertIn("syncUploadDisplay($(\"keyCaFile\"));", js)
        css = read_static("ops-tools.css")
        self.assertIn(".ot-upload {", css)
        self.assertIn(".ot-upload-input {", css)

    def test_toolbox_api_routes_exist(self):
        with open(os.path.join(ROOT, "server.py"), "r", encoding="utf-8") as fh:
            src = fh.read()
        for route in (
            "/api/ops-tools/npb/export", "/api/ops-tools/npb/template",
            "/api/ops-tools/npb/import", "/api/ops-tools/cloud/template",
            "/api/ops-tools/cloud/import-csv", "/api/ops-tools/agents",
            "/api/ops-tools/agents/upgrade", "/api/ops-tools/agents/install",
            "/api/ops-tools/components", "/api/ops-tools/storage",
            "/api/ops-tools/clickhouse", "/api/ops-tools/clickhouse/save",
            "/api/ops-tools/clickhouse/test", "/api/ops-tools/clickhouse/run",
            "/api/ops-tools/clickhouse/partitions",
            "/api/ops-tools/cloud-key", "/api/ops-tools/jobs",
        ):
            with self.subTest(route=route):
                self.assertIn(route, src)

    def test_capacity_page_has_expected_ui_and_apis(self):
        page = read_static("ops-storage.html")
        for snippet in (
            "平台容量分析", "Server 容量分析", "ClickHouse 容量分析", "MySQL 容量分析",
            "capModes", "capPaneServer", "capPaneClickhouse", "capPaneMysql",
            "capModeServer", "capModeClickhouse", "capModeMysql",
            "capServerRunBtn", "capServerTable", "capIngesterQueueTable",
            "capServerQueueTable", "capPipelineTable", "capServerFindings",
            'data-cap-filter-table="ingesterQueues"', 'data-cap-filter-table="serverQueues"',
            'data-cap-filter-field="host"', 'data-cap-filter-field="module"',
            "cap-filter-btn", 'id="capFilterPop"', 'id="capFilterAll"', 'id="capFilterNone"',
            "capMysqlRunBtn", "capMysqlConfigLink", "capMysqlTable",
            "capMysqlDbTable", "capMysqlSearch", "capMysqlDbFilter",
            'data-cap-sort-table="server"', 'data-cap-sort-table="ingesterQueues"',
            'data-cap-sort-table="mysqlTable"', "cap-sort-btn",
            "ckConnNote", "ckSaveBtn",
            "ckTestBtn", "ckRunBtn", "ckHeroValue", "ckTrendWrap", "ckTable",
            "ckPartitionCard", "ckIncludeSystem", "ckSchedule", "ckInterval",
            "ckRetention", 'window.OPS_PAGE_TOOL = "storage"',
            'src="/static/ops-tools.js"', 'href="/static/ops-tools.css"',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, page)
        self.assertNotIn("stHost", page)
        self.assertNotIn("stMysqlCmd", page)
        self.assertNotIn("stClickhouseCmd", page)
        js = read_static("ops-tools.js")
        for snippet in (
            "/api/ops-tools/capacity/server?env=",
            "/api/ops-tools/capacity/mysql/run",
            "loadCapServer", "renderCapServer", "loadCapMysql", "renderCapMysql",
            "renderCapMysqlTables", "bindCapEvents", "capSelectMode",
            'CAP_DEFAULT_MODE = "server"',
            "capModeFromHash() || CAP_DEFAULT_MODE",
            "capSortedRows", "capSortToggle", "capUpdateSortHeaders", "aria-sort",
            "capQueueFilteredRows", "capQueueFilterOptions", "capQueueFilterButtonsSync",
            "capFilterPopOpen", "capFilterPopSetAll", "resetCapQueueFilters",
            'capSortedRows(tableKey, filtered).slice(0, 20)',
            "默认全选，可单选 / 多选",
            "/api/ops-tools/clickhouse?env=",
            "/api/ops-tools/clickhouse/save",
            "/api/ops-tools/clickhouse/test",
            "/api/ops-tools/clickhouse/run",
            "/api/ops-tools/clickhouse/partitions",
            "renderCkOverview", "renderCkTrend", "renderCkTables",
            "loadCkPartitions", "bindCkEvents",
        ):
            with self.subTest(js=snippet):
                self.assertIn(snippet, js)
        self.assertNotIn("loadStorage", js)
        self.assertNotIn("saveStorage", js)
        with open(os.path.join(ROOT, "server.py"), "r", encoding="utf-8") as fh:
            src = fh.read()
        for snippet in (
            "/api/ops-tools/capacity/server",
            "/api/ops-tools/capacity/mysql/run",
            "def _cap_server_run",
            "def _cap_mysql_run",
            "deepflow_server_ingester_queue",
            "information_schema.tables",
        ):
            with self.subTest(server=snippet):
                self.assertIn(snippet, src)

    def test_queue_overwritten_is_labeled_as_drop(self):
        page = read_static("ops-storage.html")
        self.assertEqual(page.count('data-cap-sort-key="overwritten"'), 2)
        self.assertEqual(page.count(">丢弃（覆盖）overwritten <span"), 2)
        self.assertEqual(
            page.count(
                'data-cap-sort-key="overwritten" title="队列满时覆盖旧数据，即队列级丢弃数据；'
                'DeepFlow 队列指标只上报 in / out / overwritten / pending"'
            ),
            2,
        )
        self.assertIn("没有单独的 drop 字段", page)
        self.assertIn("解码 / 解包 / 接收丢弃在下方「数据管道与查询」表按主机展示", page)
        js = read_static("ops-tools.js")
        self.assertIn("队列丢弃（覆盖）", js)
        self.assertIn("丢弃（覆盖） ", js)
        help_page = read_static("help-content.html")
        self.assertIn("丢弃（覆盖）overwritten", help_page)
        self.assertIn("队列级丢弃只有 overwritten", help_page)

    def test_queue_table_server_module_filters(self):
        page = read_static("ops-storage.html")
        # Ingester / Server 两个队列表的 Server 与队列 module 列头各有 1 个筛选按钮。
        self.assertEqual(page.count('class="cap-filter-btn"'), 4)
        for table_key in ("ingesterQueues", "serverQueues"):
            for field in ("host", "module"):
                with self.subTest(table=table_key, field=field):
                    self.assertIn(
                        'data-cap-filter-table="%s" data-cap-filter-field="%s"' % (table_key, field),
                        page,
                    )
        for snippet in (
            "默认全选", "可单选 / 多选", "全不选",
            'id="capFilterPop"', 'id="capFilterAll"', 'id="capFilterNone"',
            'id="capFilterSearch"', 'id="capFilterList"',
        ):
            with self.subTest(page=snippet):
                self.assertIn(snippet, page)
        js = read_static("ops-tools.js")
        for snippet in (
            "capQueueFilters: {",
            "ingesterQueues: { host: new Set(), module: new Set() }",
            "serverQueues: { host: new Set(), module: new Set() }",
            "function capQueueFilterExcluded(",
            "function capQueueFilterOptions(",
            "function capQueueFilteredRows(",
            "function capQueueFilterButtonSync(",
            "function capQueueFilterButtonsSync(",
            "function capFilterPopStatus(",
            "function capFilterPopRenderList(",
            "function capFilterPopOpen(",
            "function capFilterPopSetAll(",
            "function resetCapQueueFilters(",
            "capQueueFilteredRows(tableKey, all)",
            "capSortedRows(tableKey, filtered).slice(0, 20)",
            "当前筛选没有队列",
            "当前筛选 Ingester ",
            "resetCapQueueFilters();",
            "capFilterPopClose();",
            "window.addEventListener(\"resize\", capFilterPopClose)",
        ):
            with self.subTest(js=snippet):
                self.assertIn(snippet, js)
        css = read_static("ops-tools.css")
        for snippet in (
            ".cap-filter-btn", ".cap-filter-count", ".cap-filter-pop",
            ".cap-filter-item", ".cap-filter-list",
        ):
            with self.subTest(css=snippet):
                self.assertIn(snippet, css)

    def test_capacity_defaults_to_server_mode(self):
        page = read_static("ops-storage.html")
        server_btn = next(line for line in page.splitlines() if 'id="capModeServer"' in line)
        self.assertIn("active", server_btn)
        self.assertIn('aria-selected="true"', server_btn)
        ck_btn = next(line for line in page.splitlines() if 'id="capModeClickhouse"' in line)
        self.assertNotIn("active", ck_btn)
        self.assertIn('aria-selected="false"', ck_btn)
        server_pane = next(line for line in page.splitlines() if 'id="capPaneServer"' in line)
        self.assertNotIn(" hidden", server_pane)
        ck_pane = next(line for line in page.splitlines() if 'id="capPaneClickhouse"' in line)
        self.assertIn(" hidden", ck_pane)
        js = read_static("ops-tools.js")
        self.assertIn('const CAP_DEFAULT_MODE = "server";', js)
        self.assertIn("const mode = capModeFromHash() || CAP_DEFAULT_MODE;", js)
        self.assertIn("if (!CAP_MODE_PANES[mode]) mode = CAP_DEFAULT_MODE;", js)
        # 清空 hash 时回默认 Server，而不是停留在 ClickHouse。
        self.assertIn("if (state.capMode !== CAP_DEFAULT_MODE) {\n          capSelectMode(CAP_DEFAULT_MODE", js)

    # ---------------- ClickHouse 表级配置 / 实际保存时长（契约：/tmp/ck_retention_spec.md） ----------------
    def test_clickhouse_retention_table_columns_and_sort_options(self):
        page = read_static("ops-storage.html")
        # 库表排行仍是 8 列，不新增列；第 5 列表头改为「保存时长（配置 / 实际）」
        table_at = page.index('id="ckTable"')
        thead = page[table_at:page.index("</thead>", table_at)]
        self.assertEqual(len(re.findall(r"<th[\s>]", thead)), 8)
        self.assertIn("分区 / 数据时间范围", thead)
        self.assertIn("保存时长（配置 / 实际）", thead)
        self.assertNotIn("TTL 老化策略", thead)
        # 第 4、5 列表头带 title 说明口径
        self.assertGreaterEqual(thead.count('title="'), 2)

        # 排序下拉：ttl 文案改为「按配置保存时长升序」，新增 actual「按实际保存时长降序」
        sort_at = page.index('id="ckTableSort"')
        sort_block = page[sort_at:page.index("</select>", sort_at)]
        for value in ("size", "growth", "ttl", "actual", "name"):
            with self.subTest(value=value):
                self.assertIn('value="%s"' % value, sort_block)
        self.assertIn("按配置保存时长升序", sort_block)
        self.assertIn("按实际保存时长降序", sort_block)
        self.assertNotIn("按 TTL 保留天数升序", sort_block)
        self.assertLess(sort_block.index('value="ttl"'), sort_block.index('value="actual"'))
        self.assertLess(sort_block.index('value="actual"'), sort_block.index('value="name"'))

    def test_clickhouse_retention_page_explanations_and_empty_state(self):
        page = read_static("ops-storage.html")
        # 空态文案更新：明确说明配置 / 实际保存时长
        empty_at = page.index('id="ckTablesEmpty"')
        empty = page[empty_at:page.index("</div>", empty_at)]
        for text in ("保存时长", "配置", "实际"):
            with self.subTest(empty=text):
                self.assertIn(text, empty)
        # 表下说明写清：配置保存时长来自 DDL TTL；实际保存时长 = 采集时间 − 最早数据时间；
        # 数据跨度 = 最晚 − 最早；未配置 TTL 仍显示实际保存时长。
        note_at = page.index('class="ot-note"', page.index('id="ckTable"'))
        note = page[note_at:]
        note = note[:note.index("</div>")]
        for text in ("配置保存时长", "实际保存时长", "数据跨度", "最早数据时间",
                     "最晚数据时间", "采集时间", "DDL", "未配置 TTL"):
            with self.subTest(note=text):
                self.assertIn(text, note)

    def test_clickhouse_retention_js_rendering_and_sorting(self):
        js = read_static("ops-tools.js")
        # 时长格式化函数 ckDurationText：< 1 小时显示分钟、< 24 小时显示小时、>= 24 小时显示天
        m = re.search(
            r"(?:function\s+ckDurationText\s*\([^)]*\)\s*\{|"
            r"ckDurationText\s*=\s*(?:function\s*)?\([^)]*\)\s*(?:=>)?\s*\{)", js)
        self.assertIsNotNone(m, "ops-tools.js 未定义 ckDurationText")
        fn_body = js[m.end():m.end() + 1000]
        for unit in ("分钟", "小时", "天"):
            with self.subTest(unit=unit):
                self.assertIn(unit, fn_body, "ckDurationText 缺少单位：%s" % unit)

        for snippet in (
            "ck-keep-actual",
            "ck-keep-delta",
            "实际保存 ",
            "实际保存 —",
            "配置 ",
            "未配置 TTL",
            "TTL 未知",
            "仅迁移冷存",
            "超出保留期",
            "TTL 清理滞后",
            "与配置基本一致",
            "较配置",
            "数据跨度",
            'sort === "actual"',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, js)
        # 保存时长字段与排序：actual 按实际保存时长降序，ttl 按配置保存时长升序
        self.assertIn("actual_retention_hours", js)
        self.assertIn("configured_retention_hours", js)
        # 筛选「仅看无 TTL / TTL 异常」保持 ttl_status in [none, stale, overdue, unknown]
        self.assertIn('["none", "stale", "overdue", "unknown"].includes(t.ttl_status)', js)

        # 分区弹窗 meta：配置保存 / 实际保存 / 数据跨度，原始 TTL 放到 title
        part_start = js.index("function renderCkPartitions(")
        part_fn = js[part_start:js.index("function ckBarChart", part_start)]
        for snippet in ("配置保存", "实际保存", "数据跨度", "未配置 TTL",
                        "仅迁移冷存", "TTL 未知", "ckPartitionMeta", "title"):
            with self.subTest(part_meta=snippet):
                self.assertIn(snippet, part_fn)

    def test_clickhouse_retention_styles(self):
        css = read_static("ops-tools.css")
        for snippet in (".ck-keep-actual", ".ck-keep-delta",
                        ".ck-keep-delta.is-ok", ".ck-keep-delta.is-dim", ".ck-keep-delta.is-bad"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, css)


if __name__ == "__main__":
    unittest.main(verbosity=2)
