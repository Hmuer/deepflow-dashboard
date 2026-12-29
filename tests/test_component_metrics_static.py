"""Static guards for the Grafana-style component monitoring dashboards."""

import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


class ComponentMetricsStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = read("static/component-monitor.html")
        cls.server = read("server.py")
        cls.gitignore = read(".gitignore")
        cls.skill = read("skills/SKILL.md")

    def test_page_has_grafana_style_panel_ui(self):
        for snippet in (
            'id="cmRangeSel"', 'id="cmRefreshSel"',
            'id="cmPromSummary"', 'id="cmPromConnLink"', 'id="cmPromSave"',
            'id="cmPromTest"', 'id="cmPromMsg"', "data-cm-metrics",
            "function paintMetrics", "function loadMetrics",
            "function chartSvg", "function bindChart", "function chartGeometry",
            "function panelHtml", "function gaugeHtml", "function statHtml",
            "/api/component-monitor/metrics",
            "/api/component-monitor/prometheus/test",
            "Grafana 官方模板", 'id="cmMetricSource"',
            "指标来源（默认命令采集；Prometheus 可选）",
            "metrics_source", "syncMetricSourceFields",
            "命令采集（默认，不依赖 Prometheus）",
            'id="cmPromFields"',
            'id="cmCompAutoRefresh"', 'id="cmCompInterval"',
            "启用后台自动采集（总开关）", "默认刷新间隔（秒）",
            "Kubernetes / Views / Global",
            "Redis Dashboard（763）", "RabbitMQ-Overview（10991）",
            "MySQL Overview（7362）",
            "settings=conn", "connLink(",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.page)
        # 组件标签页同时包含指标面板与采集状态，指标面板在前
        self.assertIn("指标面板", self.page)
        self.assertIn("采集状态与容量", self.page)
        self.assertLess(self.page.index("data-cm-metrics"), self.page.index("采集状态与容量"))

    def test_page_has_responsive_panel_grid(self):
        for snippet in (
            ".cm-dash {", "grid-template-columns: repeat(12",
            ".cm-panel.span-2", ".cm-panel.span-3", ".cm-panel.span-6",
            ".cm-panel.span-12", ".cm-chart-tip", ".cm-legend",
            "@media (max-width: 760px)",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.page)
        # 600px 下单列，不保留 12 列固定宽度
        self.assertIn("grid-column: 1 / -1", self.page)

    def test_page_has_unified_console_layout(self):
        for snippet in (
            '<style id="cm-unified">', 'class="cm-opsbar',
            'class="cm-comp-card', 'class="cm-kms', 'class="cm-km',
            'class="cm-glyph', 'class="cm-km-spark', 'class="cm-ops-dot',
            'class="cm-tab-dot', 'class="cm-meta-item"',
            'class="cm-notes-panel"', "data-cm-analysis",
            "function glyphHtml", "function tabState",
            "function overallStateFromKpis", "function keyMetricsHtml",
            "function componentKeyMetrics", "function miniSparkSvg",
            "function sparkGeometry", "key_metrics_updated_at",
            "function sparklineSvg", "cm-stat-spark", "cm-detail-kms",
            "cm-chart-axis", "analysisOpen", "cm-badge",
            ".cm-tabbar .df-tab", ".cm-opsbar.ok { box-shadow: inset 3px 0 0 var(--green); }",
            ".cm-comp-card {", ".cm-km {", "background: var(--panel);",
            "font-family: var(--mono);", "border-radius: 50%",
            "--cm-chart-1", "grid-column: 1 / -1",
            ".cm-ov-cards { display: flex; flex-direction: column; gap: 8px; }",
            "grid-template-columns: minmax(240px, 320px) minmax(0, 1fr) auto;",
            ".cm-comp-alerts {", ".cm-comp-alert-label", ".cm-comp-alert-text",
            "@media (max-width: 1199px)", "@media (max-width: 759px)",
            "function componentCard(c, alerts)", "alertMap",
            "componentCard(c, alertMap[c.key] || [])",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.page)
        # 0.387 起移除 0.373 的独立圆角皮肤，回归全站方正工业风；
        # 保留紧凑状态条、每组件 4 项当前指标卡片和组件标签功能。
        self.assertNotIn('<style id="cm-redesign">', self.page)
        self.assertNotIn("backdrop-filter", self.page)
        self.assertNotIn("radial-gradient(", self.page)
        self.assertNotIn("--cm-radius:", self.page)
        self.assertNotIn("font-family: var(--sans);", self.page)
        # 0.389：总览改为每个组件一个全宽列表模块；异常提示只出现在模块内部，
        # 不再有模块外的总览告警列表，也不再使用 5 组件网格 / data-count 排布。
        self.assertNotIn("cmOverviewAlerts", self.page)
        self.assertNotIn(".cm-alert-list", self.page)
        self.assertNotIn(".cm-alert-item", self.page)
        self.assertNotIn('[data-count="5"]', self.page)
        self.assertNotIn("dataset.count", self.page)
        self.assertNotIn("grid-template-columns: repeat(6", self.page)
        # 总览现在由紧凑状态条 + 每个组件 4 个关键指标卡片组成；
        # 旧单行列表、旧健康 Hero、旧 KPI 卡片与旧上下文条均已退出。
        self.assertNotIn('id="cmContext"', self.page)
        self.assertNotIn('id="cmMetaStrip"', self.page)
        self.assertNotIn('class="cm-comp-row"', self.page)
        self.assertNotIn('class="cm-health', self.page)
        self.assertNotIn('class="cm-ov-card"', self.page)
        self.assertNotIn("command_display.slice(0, 220)", self.page)

    def test_server_has_metrics_history_and_prometheus_endpoints(self):
        for snippet in (
            "_CM_METRICS_FILE", "component_metrics.json",
            "def _cm_metrics_record", "def _cm_metrics_for",
            "def _cm_history_rows", "def _cm_metrics_view",
            "def _cm_prom_request", "def _cm_prom_request_range",
            "def _cm_prom_panel", "def _cm_prom_rows_k8s",
            "def _cm_prom_rows_ksm", "def _cm_prom_rows_resource",
            "def _cm_prom_rows_mysql", "def _cm_prom_rows_redis",
            "def _cm_prom_rows_rabbitmq", "def _cm_prom_rows_grafana",
            "def _cm_collect_kube_metrics", "def _cm_kube_node_summary",
            "def _cm_kube_exec", "/proxy/stats/summary", "metrics_source",
            "def _cm_ensure_env_record", "def _cm_component_configs",
            "auto_refresh", "refresh_interval",
            '"auto_enabled": True', "def _cm_default_enabled",
            "_CM_KEY_METRICS", "def _cm_key_metrics_for",
            "key_metrics_updated_at",
            'path == "/api/component-monitor/metrics"',
            'path == "/api/component-monitor/prometheus/test"',
            "_cm_metrics_record(env_id, key, result)",
            "_cm_metrics_save_locked", "_chmod_private(_CM_METRICS_FILE)",
            "_CM_METRICS_FILE, _CK_FILE, _OPT_INSTALL_KNOWN_HOSTS",
            "Kubernetes / Views / Global", "_CM_EXCLUDED_COMPONENTS",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.server)
        self.assertIn("component_metrics.json", self.gitignore)

    def test_command_mode_defaults_and_ui_switch(self):
        self.assertIn('"metrics_source": "command"', self.server)
        self.assertIn("metrics_source", self.server)
        self.assertIn("cmPromFields", self.page)
        self.assertIn("syncMetricSourceFields", self.page)
        self.assertIn("命令采集模式", self.server)

    def test_prometheus_secret_is_write_only_in_access_api(self):
        for snippet in (
            "prom_password_set", "prom_token_set",
            "prom_url", "prom_verify_tls",
            '"clear_" + sname',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.server)
        # 视图只返回 *_set，不直接返回密码 / Token 字段
        self.assertIn('out.pop("prom_password", None)', self.server)
        self.assertIn('out.pop("prom_token", None)', self.server)

    def test_docs_cover_metrics_history_file(self):
        self.assertIn("component_metrics.json", self.skill)
        self.assertIn("component_metrics.json", read("install_README.md"))
        self.assertIn("component_metrics.json", read("online-install.sh"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
