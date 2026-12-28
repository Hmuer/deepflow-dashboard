"""DeepFlow 下钻链接：后端按环境版本生成路径，前端补当前地址与时间窗口。"""

import json
import os
import shutil
import sys
import tempfile
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-deepflow-link-test-")
os.environ["DF_DATA_DIR"] = _TMP

import server  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


ENV6 = {"id": "demo", "name": "Demo", "version": "v6"}
ENV7 = {"id": "cloud", "name": "Cloud", "version": "v7"}
BIZ = "0ba989c8-de7d-4ee1-bd44-186d1934f747"


class DeepFlowLinkUnitTests(unittest.TestCase):
    def test_business_link_uses_version_specific_deepflow_page(self):
        l6 = server._df_map_link(ENV6, BIZ)
        self.assertEqual(l6["path"], "/universal-map/service-list")
        self.assertEqual(l6["params"], {"lcuuid": BIZ})
        self.assertEqual(l6["label"], "服务监控")
        l7 = server._df_map_link(ENV7, BIZ)
        self.assertEqual(l7["path"], "/universal-map/service-map")
        self.assertEqual(l7["params"], {"id": BIZ})
        self.assertEqual(l7["label"], "全景拓扑")
        self.assertIsNone(server._df_map_link(ENV6, "__unassigned__"))
        self.assertIsNone(server._df_map_link(ENV6, ""))

    def test_trace_link_shape(self):
        conds = server._df_service_ids_conditions([10])
        link = server._df_trace_link(conds)
        self.assertEqual(link["path"], "/traces/span-list")
        self.assertEqual(link["label"], "调用链追踪")
        params = link["params"]
        self.assertEqual(params["db"], "flow_log")
        self.assertEqual(params["table"], "l7_flow_log")
        self.assertEqual(params["statisticsType"], "app_link_trace")
        self.assertEqual(params["forceSearch"], "true")
        payload = json.loads(params["condition"])
        self.assertEqual(payload["condition"][0]["key"], "auto_service")
        self.assertEqual(payload["condition"][0]["val"], [10])
        self.assertIsNone(server._df_trace_link([]))

    def test_service_ids_condition_merges_and_dedupes_ids(self):
        conds = server._df_service_ids_conditions([10, "10", 5, None, "bad"])
        self.assertEqual(conds, [{"type": "tag", "key": "auto_service",
                                  "op": "=", "val": [10, 5]}])
        self.assertIsNone(server._df_service_ids_conditions([]))

    def test_instance_condition_appends_auto_instance(self):
        base = server._df_service_ids_conditions([10])
        conds = server._df_instance_conditions(base, "67977")
        self.assertEqual(conds[-1], {"type": "tag", "key": "auto_instance",
                                     "op": "=", "val": [67977]})
        self.assertEqual(len(conds), 2)
        self.assertIsNone(server._df_instance_conditions(base, None))

    def test_v6_service_conditions_follow_dashboard_where_rules(self):
        sp = {
            "c": [{"condition": []}],
            "s": [{"condition": []}],
            "dual": [{"condition": [
                {"op": "=", "key": "pod_cluster", "val": [35]},
                {"op": "LIKE", "key": "pod_service", "val": ["*redis*"],
                 "rsType": "input", "isForbidden": True},
                {"op": "=", "key": "pod", "val": [67977]},
            ]}],
        }
        conds = server._v6_df_service_conditions(sp)
        self.assertEqual([c["key"] for c in conds],
                         ["pod_cluster", "pod_service", "pod"])
        self.assertEqual(conds[1]["op"], "LIKE")
        self.assertNotIn("isForbidden", conds[1])
        # s 存在时只用 s；只有 c / IP / 只按 pod_cluster 的服务不生成链接。
        s_sp = {"s": [{"condition": [{"op": "=", "key": "pod", "val": [1]}]}],
                "dual": [{"condition": [{"op": "=", "key": "pod", "val": [2]}]}]}
        self.assertEqual(server._v6_df_service_conditions(s_sp)[0]["val"], [1])
        self.assertIsNone(server._v6_df_service_conditions(
            {"c": [{"condition": [{"op": "=", "key": "pod", "val": [1]}]}]}))
        self.assertIsNone(server._v6_df_service_conditions(
            {"s": [{"condition": [{"op": "=", "key": "pod_node_ip", "val": ["1.1.1.1"]}]}]}))
        self.assertIsNone(server._v6_df_service_conditions(
            {"s": [{"condition": [{"op": "=", "key": "pod_cluster", "val": [1]}]}]}))


class DeepFlowLinkStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = read("server.py")
        cls.app = read("static/app.js")
        cls.dashboard = read("static/dashboard.html")
        cls.bwall = read("static/business-wall.html")
        cls.swall = read("static/service-wall.html")
        cls.helper = read("static/deepflow-link.js")
        cls.css = read("static/style.css")
        cls.help = read("static/help-content.html")

    def test_backend_emits_links_for_all_scopes(self):
        for snippet in (
            "def _df_map_link(env, biz_lcuuid)",
            "def _df_trace_link(conds)",
            "def _df_service_ids_conditions(ids)",
            "def _df_instance_conditions(base_conds, instance_id)",
            "def _v6_df_service_conditions(sp)",
            '"service_deepflow": service_deepflow',
            'item["deepflow"] = link',
            'tile["deepflow"] = _dfl',
            '"deepflow": (row or {}).get("deepflow")',
            '"deepflow": it.get("deepflow")',
            'it["deepflow"] = _lk',
        ):
            self.assertIn(snippet, self.server, snippet)

    def test_frontend_loads_shared_helper_before_page_code(self):
        for html, page_script in ((self.dashboard, "app.js"),
                                  (self.bwall, "(() => {"),
                                  (self.swall, "(() => {")):
            helper_at = html.index("/static/deepflow-link.js")
            page_at = html.index(page_script)
            self.assertLess(helper_at, page_at, html[:40])
        self.assertIn("window.DFDeepFlowLink", self.helper)
        self.assertIn("startTimeStr", self.helper)
        self.assertIn("isAutoInterval", self.helper)

    def test_dashboard_has_header_and_row_links(self):
        self.assertIn('id="dfAnalyzeBtn"', self.dashboard)
        self.assertIn('$("dfAnalyzeBtn")', self.app)
        self.assertIn("updateDeepFlowButton(d)", self.app)
        self.assertIn("deepflowJumpHtml(d, s.deepflow,", self.app)
        self.assertIn("deepflowJumpHtml(d, i.deepflow", self.app)
        self.assertIn('if (e.target.closest(".df-jump")) return;', self.app)
        self.assertIn('window.open(u, "_blank", "noopener")', self.app)

    def test_walls_keep_card_click_and_add_deepflow_link(self):
        for html in (self.bwall, self.swall):
            self.assertIn('class="bw-df"', html)
            self.assertIn('class="bw-tile-hit"', html)
            self.assertIn(".bw-tile.has-hit:hover", html)
            self.assertIn(".bw-df {", html)
        self.assertIn('id="swDfLink"', self.swall)
        self.assertIn('.df-jump {', self.css)
        self.assertIn("DFDeepFlowLink.url", self.app)
        self.assertIn("dfLink.hidden = true;", self.swall)

    def test_links_are_opened_in_new_tab_without_nesting_issue_click(self):
        self.assertIn('target="_blank" rel="noopener noreferrer"', self.helper + self.bwall + self.swall + self.app)
        self.assertIn('title="在 DeepFlow 中查看该业务"', self.swall)

    def test_help_has_deepflow_drilldown_section(self):
        self.assertIn('<h3 data-group="guide">DeepFlow 下钻</h3>', self.help)
        self.assertIn("auto_service", self.help)
        self.assertIn("auto_instance", self.help)


if __name__ == "__main__":
    unittest.main()
