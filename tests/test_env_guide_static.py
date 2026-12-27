"""Static regression guards for the no-environment onboarding UI (stdlib only)."""

import os
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "static")
FEATURE_PAGES = [
    "business-wall.html", "dashboard.html", "probe.html", "operations.html", "environment.html",
    "resource.html", "npb-check.html", "inspection.html", "changes.html", "service-wall.html",
    "ops-tools.html", "ops-npb.html", "ops-cloud.html", "ops-agents.html",
    "ops-install.html", "ops-storage.html", "ops-key.html", "component-monitor.html",
]


def read_static(name, mode="r"):
    with open(os.path.join(STATIC, name), mode, **({} if "b" in mode else {"encoding": "utf-8"})) as fh:
        return fh.read()


class EnvGuideStaticTests(unittest.TestCase):
    def test_guide_loaded_once_on_home_and_every_feature_page(self):
        for name in ["index.html"] + FEATURE_PAGES:
            with self.subTest(page=name):
                html = read_static(name)
                self.assertEqual(html.count('src="/static/env-guide.js"'), 1)
                self.assertIn("/static/style.css", html)
                self.assertIn("/static/version.js", html)

    def test_guide_not_loaded_on_public_or_fragment_pages(self):
        for name in ("landing.html", "help-content.html"):
            with self.subTest(page=name):
                self.assertNotIn("/static/env-guide.js", read_static(name))

    def test_home_has_dedicated_guide_host_before_feature_cards(self):
        html = read_static("index.html")
        guide = html.index('id="homeEnvGuide"')
        cards = html.index('<div class="home-cols">')
        self.assertLess(html.index('class="home-head"'), guide)
        self.assertLess(guide, cards)
        self.assertIn('class="env-guide env-guide-home" hidden', html)
        self.assertNotIn('fetch("/api/envs"', html)  # shared script owns count + guide refresh

    def test_feature_breadcrumbs_use_workbench_label(self):
        for name in FEATURE_PAGES:
            with self.subTest(page=name):
                self.assertIn('class="crumb-home" href="/" title="返回工作台">工作台</a>', read_static(name))

    def test_guide_copy_explains_where_how_and_how_to_get_credentials(self):
        js = read_static("env-guide.js")
        for phrase in (
            "还没有配置 DeepFlow 环境", "系统设置", "环境管理", "去添加环境", "查看帮助手册",
            "V7.x.x", "V6.6.9", "API Key", "账号密码", "保存并测试连接", "从哪里获取",
            "先接入 DeepFlow 环境，再看这里的数据", "去创建环境", "/?setup=env",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, js)
        self.assertIn('if (!envs.length) renderGate();', js)
        self.assertIn("if (host) host.hidden = envs.length !== 0;", js)
        self.assertIn("if (j && Array.isArray(j.envs)) apply(j.envs);", js)

    def test_home_settings_exports_setup_and_notifies_environment_changes(self):
        js = read_static("home-settings.js")
        for snippet in (
            'window.DFHomeSettings = { openEnvSetup };',
            'new CustomEvent("df:envs-changed"',
            'get("setup") === "env"',
            'history.replaceState(null, "", location.pathname)',
            'first.focus({ preventScroll: true })',
            'if (loaded) notifyEnvsChanged();',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, js)
        # The event must be emitted both when the modal loads and after saving.
        self.assertGreaterEqual(js.count("notifyEnvsChanged();"), 2)

    def test_guide_styles_have_gate_home_responsive_and_reduced_motion(self):
        css = read_static("style.css")
        for snippet in (
            ".env-guide-home {", ".env-guide-mask {", ".env-guide-gate {",
            "z-index: 45;", ".env-guide-steps {", "grid-template-columns: repeat(3, minmax(0, 1fr));",
            "grid-template-columns: 1fr;", "prefers-reduced-motion: reduce", "body.env-guide-open { overflow: hidden; }",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, css)
        self.assertEqual(css.count("{"), css.count("}"), "style.css braces must stay balanced")

    def test_help_manual_documents_onboarding(self):
        help_html = read_static("help-content.html")
        self.assertIn("首次使用 · 还没有环境", help_html)
        self.assertIn("env-guide.js", help_html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
