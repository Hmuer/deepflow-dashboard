"""Regression tests for the 流量分发分析 overview tab / API (0.361 / 0.367)."""

import atexit
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-npb-overview-test-")
os.environ.setdefault("DF_DATA_DIR", _TMP)
atexit.register(lambda: shutil.rmtree(_TMP, ignore_errors=True))

import server  # noqa: E402


ENV = {"id": "demo", "name": "DeepFlow Demo"}
END = 2000000000
START = END - 3600
LB_START = END - 7 * 86400
PREV_START = START - 3600

POLICIES = [
    {"ID": 1, "NAME": "p1", "STATE": 1, "VALID": 1, "DISTRIBUTE": 1, "NPB_TUNNEL_ID": 1,
     "SRC_POD_GROUP_NAME": ["web-shop"]},
    {"ID": 2, "NAME": "p2", "STATE": 1, "VALID": 1, "DISTRIBUTE": 1, "NPB_TUNNEL_ID": 2},
    {"ID": 3, "NAME": "p3", "STATE": 1, "VALID": 0, "DISTRIBUTE": 1, "NPB_TUNNEL_ID": 1,
     "INVALID_DESCRIPTION": "规则无效"},
    {"ID": 4, "NAME": "p4", "STATE": 1, "VALID": 1, "DISTRIBUTE": 1, "NPB_TUNNEL_ID": 99},
    {"ID": 5, "NAME": "p5", "STATE": 0, "VALID": 1, "DISTRIBUTE": 1, "NPB_TUNNEL_ID": 1},
]
TUNNELS = [
    {"ID": 1, "NAME": "t1", "IP": "10.0.0.1", "TYPE": 0},
    {"ID": 2, "NAME": "t2", "IP": "10.0.0.2", "TYPE": 1},
]
VTAPS = [
    {"NAME": "agentA", "CTRL_IP": "10.1.0.1", "STATE": 1, "ENABLE": 1},
    {"NAME": "agentB", "CTRL_IP": "10.1.0.2", "STATE": 0, "ENABLE": 1},
]
CUR_ROWS = [
    {"policy_id": 1, "policy": "p1", "npb_tunnel": "t1", "pkt": 100, "byt": 1000},
    {"policy_id": 33, "policy": "old", "npb_tunnel": "", "pkt": 30, "byt": 300},
    # 与已配置策略同名但 ID 不同：不能按名称并入 p1
    {"policy_id": 99, "policy": "p1", "npb_tunnel": "", "pkt": 20, "byt": 200},
]
PREV_ROWS = [
    {"policy_id": 1, "policy": "p1", "pkt": 80, "byt": 800},
    {"policy_id": 2, "policy": "p2", "pkt": 50, "byt": 500},
    {"policy_id": 33, "policy": "old", "pkt": 10, "byt": 100},
    {"policy_id": 99, "policy": "p1", "pkt": 10, "byt": 100},
]
LB_ROWS = [
    {"policy_id": 1, "policy": "p1", "pkt": 500, "byt": 5000},
    {"policy_id": 2, "policy": "p2", "pkt": 200, "byt": 2000},
    {"policy_id": 33, "policy": "old", "pkt": 100, "byt": 1000},
    {"policy_id": 99, "policy": "p1", "pkt": 100, "byt": 1000},
]
AGENT_ROWS = [
    {"policy_id": 1, "policy": "p1", "agent": "agentA", "pkt": 80, "byt": 800},
    {"policy_id": 2, "policy": "p2", "agent": "agentB", "pkt": 20, "byt": 200},
    {"policy_id": 33, "policy": "old", "agent": "agentA", "pkt": 100, "byt": 1000},
]
SENDER_ROWS = [
    {"tag.host": "agentA", "tx": 100, "tx_bytes": 1000, "tx_dropped": 5},
    {"tag.host": "agentB", "tx": 0, "tx_bytes": 0, "tx_dropped": 0},
]


def fake_data(env, path):
    if "npb-policies" in path:
        return POLICIES
    if "npb-tunnels" in path:
        return TUNNELS
    if "vtaps" in path:
        return VTAPS
    raise AssertionError(path)


def make_fake_top(fallback=False, lookback_error=False):
    def fake_top(env, db, table, metrics, group, where, start, end, interval,
                 top="20000", data_source=None):
        if group == "`tag.host`":
            return SENDER_ROWS
        if isinstance(group, str):
            group = [group]
        group = list(group)
        if "npb_tunnel" in group:
            if fallback:
                raise Exception("Unknown expression identifier `npb_tunnel`")
            return CUR_ROWS
        if "agent" in group:
            return AGENT_ROWS
        if start == START and end == END:
            return CUR_ROWS
        if start == PREV_START and end == START:
            return PREV_ROWS
        if start == LB_START and end == END:
            if lookback_error:
                raise Exception("lookback query failed")
            return LB_ROWS
        raise AssertionError((group, start, end))
    return fake_top


class NpbOverviewBackendTests(unittest.TestCase):
    def run_overview(self, top):
        with mock.patch.object(server, "_npb_data", side_effect=fake_data), \
                mock.patch.object(server, "_npb_top", side_effect=top):
            return server.build_npb_overview(
                ENV, minutes=60, start_ts=START, end_ts=END)

    def test_overview_summary_top_and_alerts(self):
        d = self.run_overview(make_fake_top())
        s = d["summary"]
        self.assertEqual(s["policy_total"], 5)
        self.assertEqual(s["policy_enabled"], 4)
        self.assertEqual(s["policy_disabled"], 1)
        self.assertEqual(s["policy_valid"], 3)
        self.assertEqual(s["policy_distribute"], 4)
        self.assertEqual(s["tunnel_total"], 2)
        self.assertEqual(s["tunnel_referenced"], 2)
        self.assertEqual(s["traffic_packets"], 100)
        self.assertEqual(s["traffic_bytes"], 1000)
        self.assertEqual(s["unknown_packets"], 50)
        self.assertEqual(s["prev_packets"], 130)
        self.assertEqual(s["tunnel_traffic_packets"], 100)
        self.assertEqual(s["unassigned_packets"], 0)
        self.assertEqual(s["matched_agent_packets"], 100)
        self.assertEqual(s["matched_agent_bytes"], 1000)
        self.assertEqual(s["matched_agent_active"], 2)
        self.assertEqual(s["sender_packets"], 100)
        self.assertEqual(s["sender_active"], 1)
        self.assertEqual(s["agent_total"], 2)
        self.assertEqual(s["tunnel_traffic_source"], "tag")
        self.assertEqual(s["policy_group_source"], "id")
        self.assertEqual(s["issue_counts"],
                         {"no_traffic": 2, "dropped_to_zero": 1,
                          "invalid": 1, "tunnel_missing": 1})
        self.assertEqual([x["name"] for x in d["top_policies"]], ["p1"])
        self.assertEqual(d["top_policies"][0]["share"], 1.0)
        self.assertIn("工作负载 web-shop", d["top_policies"][0]["scope"])
        self.assertEqual([x["name"] for x in d["top_tunnels"]], ["t1"])
        self.assertEqual(d["top_tunnels"][0]["ip"], "10.0.0.1")
        agents = {x["name"]: x for x in d["top_agents"]}
        self.assertEqual(sorted(agents), ["agentA", "agentB"])
        self.assertEqual(agents["agentA"]["state"], "ok")
        self.assertEqual(agents["agentA"]["matched_packets"], 80)
        self.assertEqual(agents["agentA"]["sender_packets"], 100)
        self.assertEqual(agents["agentB"]["matched_packets"], 20)
        self.assertEqual(agents["agentB"]["sender_packets"], 0)
        self.assertEqual(sorted(x["name"] for x in d["no_traffic"]), ["p3", "p4"])
        self.assertTrue(all(x["lookback_packets"] == 0 for x in d["no_traffic"]))
        self.assertEqual([x["name"] for x in d["dropped_to_zero"]], ["p2"])
        self.assertEqual(d["dropped_to_zero"][0]["prev_packets"], 50)
        self.assertEqual(
            sorted(x["type"] for x in d["config_issues"]),
            ["invalid", "tunnel_missing"])
        self.assertEqual(d["unknown_traffic_total"], 2)
        self.assertEqual([(x["id"], x["name"]) for x in d["unknown_traffic"]],
                         [("33", "old"), ("99", "p1")])
        self.assertEqual(s["unknown_packets"], 50)
        self.assertEqual(d["metric_errors"], {})
        self.assertEqual(d["resource_errors"], {})

    def test_npb_tunnel_tag_falls_back_to_policy_configuration(self):
        d = self.run_overview(make_fake_top(fallback=True))
        s = d["summary"]
        self.assertEqual(s["tunnel_traffic_source"], "policy")
        self.assertEqual(s["traffic_packets"], 100)
        self.assertEqual(s["tunnel_traffic_packets"], 100)
        self.assertEqual([x["name"] for x in d["top_tunnels"]], ["t1"])
        self.assertEqual(d["top_tunnels"][0]["packets"], 100)
        self.assertEqual(d["metric_errors"], {})
        self.assertTrue(any("npb_tunnel" in n for n in d["notes"]))

    def test_failed_lookback_is_not_treated_as_zero_traffic(self):
        d = self.run_overview(make_fake_top(lookback_error=True))
        self.assertEqual(d["no_traffic"], [])
        self.assertIn("lookback", d["metric_errors"])
        # 掉 0 仍可由当前窗口与上一窗口判断
        self.assertEqual([x["name"] for x in d["dropped_to_zero"]], ["p2"])

    def test_policy_api_failure_raises_clear_error(self):
        with mock.patch.object(server, "_npb_data", side_effect=Exception("boom")):
            with self.assertRaises(server.ApiError) as cm:
                server.build_npb_overview(ENV, minutes=60)
        self.assertIn("读取 DeepFlow 流量分发策略失败", str(cm.exception))

    def test_sortable_top_union_keeps_high_byte_policy(self):
        # 60 条策略：按包量 1 排第 60，但流量最高；按流量排序时必须仍在候选里
        policies = [
            {"ID": i, "NAME": "p%d" % i, "STATE": 1, "VALID": 1,
             "DISTRIBUTE": 1, "NPB_TUNNEL_ID": 1}
            for i in range(1, 61)
        ]
        rows = [
            {"policy_id": i, "policy": "p%d" % i, "npb_tunnel": "t1",
             "pkt": i, "byt": 1000000 if i == 1 else i}
            for i in range(1, 61)
        ]

        def fake_data_id(env, path):
            if "npb-policies" in path:
                return policies
            if "npb-tunnels" in path:
                return [{"ID": 1, "NAME": "t1", "IP": "10.0.0.1", "TYPE": 0}]
            if "vtaps" in path:
                return []
            raise AssertionError(path)

        def fake_top_id(env, db, table, metrics, group, where, start, end, interval,
                        top="20000", data_source=None):
            if group == "`tag.host`":
                return []
            if isinstance(group, str):
                group = [group]
            if "npb_tunnel" in group:
                return rows
            return []

        with mock.patch.object(server, "_npb_data", side_effect=fake_data_id), \
                mock.patch.object(server, "_npb_top", side_effect=fake_top_id):
            d = server.build_npb_overview(
                ENV, minutes=60, start_ts=START, end_ts=END)

        ids = [x["id"] for x in d["top_policies"]]
        self.assertIn(1, ids)
        self.assertGreater(len(ids), 50)


def read(rel):
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


class NpbOverviewStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = read("static/npb-check.html")
        cls.help = read("static/help-content.html")
        cls.index = read("static/index.html")
        cls.landing = read("static/landing.html")
        cls.nav = read("static/feature-nav.js")
        cls.server = read("server.py")
        cls.skill = read("skills/SKILL.md")

    def test_two_tabs_and_shared_tab_component(self):
        for token in (
            'class="df-tabbar npb-tabbar"',
            'class="df-tabs"', 'role="tablist"',
            'data-npb-tab="overview"', 'data-npb-tab="diag"',
            'data-npb-pane="overview"', 'data-npb-pane="diag"',
            'id="npbPaneOverview"', 'id="npbPaneDiag"',
            'id="npbTabOverview"', 'id="npbTabDiag"',
            "hashchange", "npbTabFromHash", "check",
        ):
            with self.subTest(token=token):
                self.assertIn(token, self.page)
        self.assertIn("tab: \"overview\"", self.page)
        self.assertIn("df-pane", self.page)
        self.assertIn("npb-ov-table", self.page)

    def test_overview_sections_and_api(self):
        for token in (
            "流量分发总览", "分发链路诊断",
            "npbOvKpis", "npbOvTopPolicy", "npbOvTopTunnel",
            "npbOvTopAgent", "npbOvNoTraffic", "npbOvDrop",
            "持续无流量分发数据的策略", "流量突然掉 0 的分发策略",
            "采集器分发流量 / 包量 Top",
            "data-ov-agent-sort", "npbOvAgentSort", "ovAgentSort",
            "npb-problem-grid", "data-npb-topn", "npbTopNGroup", "ovTopN",
            "npb-prob-list",
            "npb-sortable", "data-ov-sort-table", "ovSortRows", "ovToggleSort",
            "策略匹配包量", "分发发送包量",
            "/api/npb-overview", "/api/npb-check",
            "data-npb-diagnose",
        ):
            with self.subTest(token=token):
                self.assertIn(token, self.page)
        self.assertIn("def build_npb_overview", self.server)
        self.assertIn('"/api/npb-overview"', self.server)

    def test_diagnosis_does_not_auto_run(self):
        # 进入页面默认总览；诊断自检仍只在点击按钮 / 总览「诊断」后被调用
        self.assertIn('id="npbRun"', self.page)
        self.assertIn('$("npbRun").addEventListener("click", load)', self.page)
        self.assertIn("setNpbTab(npbTabFromHash(), { writeHash: false, load: false });", self.page)
        self.assertNotIn("load();\n  })();", self.page)

    def test_feature_name_renamed_across_entries(self):
        self.assertIn("<title>DeepFlow · 流量分发分析</title>", self.page)
        self.assertIn(">流量分发分析</h1>", self.page)
        self.assertIn("<h4>流量分发分析</h4>", self.index)
        self.assertIn('t: "流量分发分析"', self.landing)
        self.assertIn('label: "流量分发分析"', self.nav)
        self.assertIn("<h3 data-group=\"guide\">流量分发分析</h3>", self.help)
        self.assertIn("/api/npb-overview", self.help)
        self.assertIn("流量分发总览", self.skill)
        self.assertNotIn("| 分发链路诊断 |", self.skill)


if __name__ == "__main__":
    unittest.main()
