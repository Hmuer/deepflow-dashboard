"""Regression tests for the help manual directory / chapter views and changelog."""

import os
import re
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


class HelpManualStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = read("static/help.js")
        cls.css = read("static/style.css")
        cls.server = read("server.py")
        cls.content = read("static/help-content.html")
        cls.changelog = read("CHANGELOG.md")
        cls.version = read("VERSION").strip()

    def test_help_opens_directory_and_shows_single_chapter(self):
        for snippet in (
            'id="helpHome"',
            'id="helpResults"',
            'title.textContent = "目录"',
            "function showHome(",
            "function activateChapter(",
            "items.forEach((it) => {",
            "it.el.hidden = it !== item;",
            "function showResults(",
            "function openChapter(",
            'back.textContent = "← 目录";',
            "chapterNavButton(items[i - 1], \"prev\")",
            "chapterNavButton(items[i + 1], \"next\")",
            'className = "help-home-group"',
            'className = "help-home-item"',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.js)
        # 不再按滚动把所有章节堆在一个长页里
        self.assertNotIn("function sectionTop", self.js)
        self.assertNotIn("it.el.hidden = !found", self.js)

    def test_help_search_is_a_results_page(self):
        for snippet in (
            'className = "help-result"',
            "buildResults(raw, searchResults, total, visible)",
            "function nextHit(",
            'fetch("/api/help-changelog"',
            "if (payload && payload.chapter) html += ",
            "details.open = true",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.js)

    def test_help_css_has_directory_chapter_and_changelog_views(self):
        for snippet in (
            ".help-home[hidden], .help-results[hidden], .help-sections[hidden] { display: none !important; }",
            ".help-home-group {",
            ".help-home-item {",
            ".help-home-latest {",
            ".help-chapter-bar {",
            ".help-chapter-nav {",
            ".help-result {",
            ".help-release > summary {",
            ".help-section .help-release-list {",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.css)

    def test_content_sections_have_known_groups(self):
        groups = re.findall(r'<h3 data-group="([^"]+)">', self.content)
        self.assertGreater(len(groups), 30)
        self.assertTrue(set(groups) <= {"start", "guide", "setup", "ops", "other"})
        self.assertEqual(len(groups), len(re.findall(r"<h3 ", self.content)))

    def test_changelog_is_read_by_help_api_and_route_is_public(self):
        for snippet in (
            "def _help_changelog_payload",
            'if path == "/api/help-changelog":',
            '"/api/help-changelog"',
            "def _parse_help_changelog",
            "def _help_changelog_chapter",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.server)
        self.assertIn('data-help-release="open"', self.server)
        self.assertIn("CHANGELOG.md", self.server)


class HelpChangelogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import server  # noqa: E402

        cls.server = server
        cls.version = read("VERSION").strip()
        cls.payload = server._help_changelog_payload()
        cls.entries = server._parse_help_changelog(read("CHANGELOG.md"))

    def test_latest_changelog_entry_matches_version_with_datetime(self):
        self.assertTrue(self.payload.get("available"))
        self.assertGreater(self.payload.get("total"), 100)
        self.assertEqual(self.entries[0]["version"], self.version)
        self.assertEqual(self.payload["latest"]["version"], self.version)
        self.assertRegex(self.entries[0]["date"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        self.assertEqual(self.payload["current"], self.version)

    def test_every_version_entry_has_a_release_date(self):
        for entry in self.entries:
            if entry["version"].lower().startswith("v"):
                continue
            with self.subTest(version=entry["version"]):
                self.assertRegex(entry["date"], r"^\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?$")

    def test_parse_changelog_accepts_release_datetime(self):
        entries = self.server._parse_help_changelog(
            "## 0.999 (2026-12-31 00:31)\n- 新功能\n"
            "## 0.998 (2026-12-30)\n- 历史版本\n")
        self.assertEqual(entries[0]["date"], "2026-12-31 00:31")
        self.assertEqual(entries[1]["date"], "2026-12-30")

    def test_changelog_chapter_has_groups_release_tools_and_entries(self):
        chapter = self.payload["chapter"]
        for snippet in (
            '<h3 data-group="changelog">版本更新说明</h3>',
            'data-help-release="open"',
            'data-help-release="close"',
            '<details class="help-release"',
            "展开全部版本",
            "收起全部版本",
            "共 " + str(self.payload["total"]) + " 个版本",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, chapter)
        self.assertEqual(chapter.count('<details class="help-release"'), self.payload["total"])
        self.assertIn("发布时间未记录", chapter)  # v1 基线没有日期，不编造日期
        self.assertIn(self.payload["latest"]["date"], chapter)
        self.assertIn("发布时间（本地时间，精确到分钟）", chapter)

    def test_changelog_markdown_inline_is_escaped_and_formatted(self):
        value = self.server._help_md_inline("**粗体 `code`** <tag>")
        self.assertEqual(value, "<strong>粗体 <code>code</code></strong> &lt;tag&gt;")
        chapter = self.payload["chapter"]
        self.assertNotIn("**", chapter)
        self.assertNotIn("<760px", chapter)
        self.assertNotIn("\x00", chapter)


if __name__ == "__main__":
    unittest.main()
