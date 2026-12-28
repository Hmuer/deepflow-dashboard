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

    def test_service_name_condition_uses_like_wildcards(self):
        self.assertEqual(
            server._df_service_name_condition("redis"),
            {"type": "tag", "key": "auto_service", "op": "LIKE",
             "val": ["*redis*"]})
        self.assertIsNone(server._df_service_name_condition(""))

    def test_service_link_prefers_id_then_v6_condition_then_name(self):
        id_link = server._df_service_trace_link("redis", [10])
        id_cond = json.loads(id_link["params"]["condition"])["condition"]
        self.assertEqual(id_cond, [{"type": "tag", "key": "auto_service",
                                    "op": "=", "val": [10]}])

        sp = {"dual": [{"condition": [
            {"op": "=", "key": "pod_cluster", "val": [35]},
            {"op": "LIKE", "key": "pod_service", "val": ["*redis*"],
             "rsType": "input", "isForbidden": True},
            {"op": "=", "key": "pod", "val": [67977]},
        ]}]}
        v6_link = server._df_service_trace_link("redis", None, sp)
        v6_cond = json.loads(v6_link["params"]["condition"])["condition"]
        self.assertEqual(v6_cond, [{"type": "tag", "key": "pod_service",
                                    "op": "LIKE", "val": ["*redis*"]}])

        name_link = server._df_service_trace_link("redis", None)
        name_cond = json.loads(name_link["params"]["condition"])["condition"]
        self.assertEqual(name_cond, [{"type": "tag", "key": "auto_service",
                                      "op": "LIKE", "val": ["*redis*"]}])

    def test_instance_name_condition_uses_pod_for_pods(self):
        self.assertEqual(
            server._df_instance_name_condition(
                "ticket-redis-798d58f98d-f6nvq", "pod"),
            {"type": "tag", "key": "pod", "op": "LIKE",
             "val": ["ticket-redis-798d58f98d-f6nvq"]})
        self.assertEqual(
            server._df_instance_name_condition("vm-1", "vm"),
            {"type": "tag", "key": "auto_instance", "op": "LIKE",
             "val": ["vm-1"]})
        self.assertEqual(
            server._df_instance_name_condition("pod-x", None),
            {"type": "tag", "key": "auto_instance", "op": "LIKE",
             "val": ["pod-x"]})
        self.assertIsNone(server._df_instance_name_condition(""))

    def test_v6_service_condition_is_single_and_follows_where_rules(self):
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
        cond = server._v6_df_service_condition(sp)
        self.assertEqual(cond, {"type": "tag", "key": "pod_service",
                                "op": "LIKE", "val": ["*redis*"]})
        self.assertNotIn("isForbidden", cond)
        # s 存在时只用 s；只有 c / IP / 只按 pod_cluster 的服务不生成链接。
        s_sp = {"s": [{"condition": [{"op": "=", "key": "pod", "val": [1]}]}],
                "dual": [{"condition": [{"op": "=", "key": "pod", "val": [2]}]}]}
        self.assertEqual(server._v6_df_service_condition(s_sp)["val"], [1])
        self.assertIsNone(server._v6_df_service_condition(
            {"c": [{"condition": [{"op": "=", "key": "pod", "val": [1]}]}]}))
        self.assertIsNone(server._v6_df_service_condition(
            {"s": [{"condition": [{"op": "=", "key": "pod_node_ip", "val": ["1.1.1.1"]}]}]}))
        self.assertIsNone(server._v6_df_service_condition(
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
            "def _df_service_name_condition(name)",
            "def _df_service_trace_link(name, ids=None, sp=None)",
            "def _df_instance_name_condition(name, node_type=None)",
            "def _v6_df_service_condition(sp)",
            'key = "pod" if str(node_type or "").lower() == "pod" else "auto_instance"',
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
