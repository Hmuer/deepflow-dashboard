"""Static regression guards for the platform operations toolbox (stdlib only)."""

import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "static")


def read_static(name):
    with open(os.path.join(STATIC, name), "r", encoding="utf-8") as fh:
        return fh.read()


class OpsToolsStaticTests(unittest.TestCase):
    def test_toolbox_page_has_seven_tabs_and_shared_scripts(self):
        html = read_static("ops-tools.html")
        for label in (
            "分发策略导入导出", "云资源录入", "采集器批量升级", "采集器安装",
            "开源组件监控", "数据盘 / 库表容量", "云平台密钥解密",
        ):
            with self.subTest(label=label):
                self.assertIn(label, html)
        for snippet in (
            'class="feature-title" data-feature-nav',
            'id="readmeBtn"', "data-logout", 'src="/static/feature-nav.js"',
            'src="/static/help.js"', 'src="/static/search-select.js"',
            'src="/static/env-guide.js"', 'src="/static/version.js"',
            'class="js-app-version"',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)

    def test_home_navigation_landing_and_help_list_the_toolbox(self):
        self.assertIn('href="/ops-tools.html"', read_static("index.html"))
        self.assertIn("共 10 项", read_static("index.html"))
        self.assertIn("平台运维工具箱", read_static("index.html"))
        self.assertIn('href: "/ops-tools.html"', read_static("feature-nav.js"))
        self.assertIn("平台运维工具箱", read_static("landing.html"))
        self.assertIn("平台运维工具箱", read_static("help-content.html"))
        self.assertIn("共 10 项功能", read_static("landing.html"))

    def test_toolbox_api_routes_exist(self):
        with open(os.path.join(ROOT, "server.py"), "r", encoding="utf-8") as fh:
            src = fh.read()
        for route in (
            "/api/ops-tools/npb/export", "/api/ops-tools/npb/template",
            "/api/ops-tools/npb/import", "/api/ops-tools/cloud-options",
            "/api/ops-tools/cloud/import", "/api/ops-tools/agents",
            "/api/ops-tools/agents/upgrade", "/api/ops-tools/agents/install",
            "/api/ops-tools/components", "/api/ops-tools/storage",
            "/api/ops-tools/cloud-key", "/api/ops-tools/jobs",
        ):
            with self.subTest(route=route):
                self.assertIn(route, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
