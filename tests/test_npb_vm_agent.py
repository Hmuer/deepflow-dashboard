"""Regression tests for 流量分发「分发链路诊断」云主机 / IP 采集器定位。"""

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

_TMP = tempfile.mkdtemp(prefix="df-npb-vm-agent-test-")
os.environ.setdefault("DF_DATA_DIR", _TMP)
atexit.register(lambda: shutil.rmtree(_TMP, ignore_errors=True))

import server  # noqa: E402


ENV = {"id": "test", "name": "Test"}
END = 2000000000
START = END - 3600

VTAPS = [
    {"ID": 1, "NAME": "vm-agent", "TYPE": 3, "TEAM_ID": 1, "STATE": 1, "ENABLE": 1,
     "LAUNCH_SERVER": "10.0.0.10", "LAUNCH_SERVER_ID": 10, "CTRL_IP": "10.0.0.10"},
    {"ID": 2, "NAME": "kvm-agent", "TYPE": 1, "TEAM_ID": 1, "STATE": 1, "ENABLE": 1,
     "LAUNCH_SERVER": "10.0.0.77", "LAUNCH_SERVER_ID": 77, "CTRL_IP": "10.0.0.77"},
    {"ID": 3, "NAME": "other-agent", "TYPE": 3, "TEAM_ID": 1, "STATE": 1, "ENABLE": 1,
     "LAUNCH_SERVER": "10.0.0.20", "LAUNCH_SERVER_ID": 999, "CTRL_IP": "10.0.0.20"},
]
TUNNELS = [{"ID": 1, "NAME": "t1", "IP": "10.9.9.9", "TYPE": 0}]
VMS = [
    {"ID": 10, "NAME": "vm-inside", "IP": "10.0.0.10", "ALL_IPS": ["10.0.0.10"],
     "VTAP_ID": 1, "VTAP_NAME": "vm-agent", "VTAP_TYPE": 3, "HOST_ID": 0, "STATE": 4},
    {"ID": 20, "NAME": "vm-kvm", "IP": "10.0.0.30", "ALL_IPS": ["10.0.0.30"],
     "VTAP_ID": 0, "VTAP_NAME": "", "VTAP_TYPE": 0, "HOST_ID": 77,
     "HOST_NAME": "kvm-host", "STATE": 4},
    {"ID": 30, "NAME": "vm-no-agent", "IP": "10.0.0.40", "ALL_IPS": ["10.0.0.40"],
     "VTAP_ID": 0, "VTAP_NAME": "", "VTAP_TYPE": 0, "HOST_ID": 0, "STATE": 4},
]


def make_policy(**kw):
    p = {
        "ID": 1, "NAME": "p1", "STATE": 1, "VALID": 1, "DISTRIBUTE": 1,
        "NPB_TUNNEL_ID": 1, "TEAM_ID": 1, "VTAP_TYPE": 1, "VTAP_IDS": [],
        "VTAP_GROUP_IDS": [], "SRC_IP": [], "DST_IP": [],
        "SRC_VM_ID": [], "DST_VM_ID": [],
        "SRC_POD_ID": [], "DST_POD_ID": [], "SRC_POD_GROUP_ID": [], "DST_POD_GROUP_ID": [],
        "SRC_POD_SERVICE_ID": [], "DST_POD_SERVICE_ID": [],
        "SRC_POD_NAMESPACE_ID": [], "DST_POD_NAMESPACE_ID": [],
        "SRC_POD_CLUSTER_ID": [], "DST_POD_CLUSTER_ID": [],
    }
    p.update(kw)
    return p


def make_fake_data(policy, vms):
    def fake_data(env, path):
        if "npb-policies" in path:
            return [policy]
        if "npb-tunnels" in path:
            return TUNNELS
        if "vtaps" in path:
            return VTAPS
        if path.endswith("/vms"):
            return vms
        if path.endswith("/domains"):
            return []
        raise AssertionError(path)
    return fake_data


def make_fake_top(business_agent="other-agent"):
    def fake_top(env, db, table, metrics, group, where, start, end, interval,
                 top="20000", data_source=None):
        if table == "network":
            return [{"agent": business_agent, "pkt": 100, "byt": 1000}]
        if table == "traffic_policy":
            return []
        return []
    return fake_top


class NpbVmAgentTests(unittest.TestCase):
    def run_check(self, policy, vms=VMS, top=None):
        with mock.patch.object(server, "_npb_data", side_effect=make_fake_data(policy, vms)), \
                mock.patch.object(server, "_npb_top", side_effect=top or make_fake_top()):
            return server.build_npb_check(
                ENV, policy_id=policy["ID"], minutes=60, start_ts=START, end_ts=END)

    def agent_names(self, d):
        return [a.get("name") for a in d.get("agents") or []]

    def test_vm_uses_in_vm_agent_not_all_team_agents(self):
        policy = make_policy(SRC_VM_ID=[10])
        d = self.run_check(policy)
        self.assertEqual(self.agent_names(d), ["vm-agent"])
        self.assertEqual(d["policy"]["agent_selected"], 1)
        self.assertIn("云主机", d["policy"]["agent_scope"])
        row = d["resources"]["vm_mapping"][0]
        self.assertEqual(row["agent"], "vm-agent")
        self.assertEqual(row["agent_via"], "虚拟机内采集器")
        self.assertTrue(row["in_scope"])

    def test_vm_uses_kvm_host_agent_when_vm_has_no_in_vm_agent(self):
        policy = make_policy(SRC_VM_ID=[20])
        d = self.run_check(policy)
        self.assertEqual(self.agent_names(d), ["kvm-agent"])
        row = d["resources"]["vm_mapping"][0]
        self.assertEqual(row["agent"], "kvm-agent")
        self.assertEqual(row["agent_via"], "KVM 宿主机采集器")

    def test_vm_with_in_vm_and_kvm_agents_uses_scope_to_pick_correct_one(self):
        vm = {
            "ID": 40, "NAME": "vm-both", "IP": "10.0.0.50", "ALL_IPS": ["10.0.0.50"],
            "VTAP_ID": 1, "VTAP_NAME": "vm-agent", "VTAP_TYPE": 3,
            "HOST_ID": 77, "HOST_NAME": "kvm-host", "STATE": 4,
        }
        # 显式采集器范围只选了宿主机采集器时，不能因为云主机记录优先关联虚拟机内采集器就判成找不到。
        policy = make_policy(SRC_VM_ID=[40], VTAP_IDS=[2])
        d = self.run_check(policy, vms=[vm])
        self.assertEqual(self.agent_names(d), ["kvm-agent"])
        row = d["resources"]["vm_mapping"][0]
        self.assertEqual(sorted(x["name"] for x in row["agents"]), ["kvm-agent", "vm-agent"])
        self.assertTrue(row["in_scope"])
        self.assertEqual(d["policy"]["agent_scope"], "采集点云主机所在采集器（按云主机筛选）")

    def test_vm_with_both_agents_keeps_both_when_policy_scope_is_all(self):
        vm = {
            "ID": 40, "NAME": "vm-both", "IP": "10.0.0.50", "ALL_IPS": ["10.0.0.50"],
            "VTAP_ID": 1, "VTAP_NAME": "vm-agent", "VTAP_TYPE": 3,
            "HOST_ID": 77, "HOST_NAME": "kvm-host", "STATE": 4,
        }
        policy = make_policy(SRC_VM_ID=[40])
        d = self.run_check(policy, vms=[vm])
        self.assertEqual(sorted(self.agent_names(d)), ["kvm-agent", "vm-agent"])

    def test_vm_without_any_agent_is_reported_instead_of_selecting_all(self):
        policy = make_policy(SRC_VM_ID=[30])
        d = self.run_check(policy)
        self.assertEqual(self.agent_names(d), [])
        self.assertEqual(d["policy"]["agent_selected"], 0)
        self.assertIn("vm-no-agent", d["resources"]["vm_no_agent"])
        self.assertTrue(any("没有可检查的采集器" in c["detail"] or "未关联采集器" in c["detail"]
                            for c in d["checks"]))
        checks = {c["key"]: c for c in d["checks"]}
        self.assertEqual(checks["agents_selected"]["status"], "bad")

    def test_source_ip_maps_to_vm_and_ignores_wrong_business_agent(self):
        policy = make_policy(SRC_IP=["10.0.0.10"])
        d = self.run_check(policy)
        self.assertEqual(self.agent_names(d), ["vm-agent"])
        self.assertTrue(d["resources"]["vm_scope"])
        self.assertEqual(d["resources"]["vm_mapping"][0]["via"], "IP 10.0.0.10")
        self.assertNotIn("other-agent", self.agent_names(d))

    def test_source_cidr_maps_to_vm_agents(self):
        policy = make_policy(SRC_IP=["10.0.0.0/24"])
        d = self.run_check(policy)
        # 10.0.0.10 与 10.0.0.30 在网段内，后者走 KVM 宿主机采集器；10.0.0.40 无采集器
        self.assertEqual(sorted(self.agent_names(d)), ["kvm-agent", "vm-agent"])
        self.assertNotIn("other-agent", self.agent_names(d))
        self.assertEqual(d["resources"]["ip_unmatched"], [])

    def test_unmatched_source_ip_falls_back_to_business_traffic(self):
        policy = make_policy(SRC_IP=["10.0.0.99"])
        d = self.run_check(policy)
        self.assertEqual(self.agent_names(d), ["other-agent"])
        self.assertFalse(d["resources"]["vm_scope"])
        self.assertEqual(d["resources"]["ip_unmatched"], ["10.0.0.99"])

    def test_any_ip_does_not_narrow_to_all_vms(self):
        policy = make_policy(SRC_IP=["0.0.0.0/0"])
        d = self.run_check(policy)
        self.assertTrue(d["resources"]["ip_unrestricted"])
        self.assertFalse(d["resources"]["vm_scope"])
        self.assertEqual(d["resources"]["vm_mapping"], [])

    def test_destination_vm_does_not_narrow_capture_agent_scope(self):
        policy = make_policy(DST_VM_ID=[10])
        d = self.run_check(policy)
        self.assertEqual(sorted(self.agent_names(d)), ["kvm-agent", "other-agent", "vm-agent"])
        self.assertFalse(d["resources"]["vm_scope"])
        self.assertEqual(d["resources"]["vm_mapping"][0]["side"], "对端")

    def test_vm_agent_outside_explicit_policy_scope_is_flagged(self):
        policy = make_policy(SRC_VM_ID=[10], VTAP_IDS=[3])
        d = self.run_check(policy)
        self.assertEqual(self.agent_names(d), [])
        self.assertIn("vm-inside", d["resources"]["vm_unselected_agent"])
        checks = {c["key"]: c for c in d["checks"]}
        self.assertEqual(checks["agents_selected"]["status"], "bad")
        self.assertIn("不在策略采集器范围", checks["agents_selected"]["detail"])

    def test_vm_list_failure_does_not_fall_back_to_all_agents(self):
        policy = make_policy(SRC_VM_ID=[10])

        def fake_data(env, path):
            if "npb-policies" in path:
                return [policy]
            if "npb-tunnels" in path:
                return TUNNELS
            if "vtaps" in path:
                return VTAPS
            if path.endswith("/vms"):
                raise Exception("vms API failed")
            if path.endswith("/domains"):
                return []
            raise AssertionError(path)

        with mock.patch.object(server, "_npb_data", side_effect=fake_data), \
                mock.patch.object(server, "_npb_top", side_effect=make_fake_top()):
            d = server.build_npb_check(
                ENV, policy_id=policy["ID"], minutes=60, start_ts=START, end_ts=END)
        self.assertEqual(self.agent_names(d), [])
        self.assertTrue(d["resources"]["vm_lookup_failed"])
        checks = {c["key"]: c for c in d["checks"]}
        self.assertEqual(checks["agents_selected"]["status"], "unknown")
        self.assertIn("云主机资源未取到", checks["agents_selected"]["detail"])

    def test_ip_helpers_handle_cidr_range_and_unrestricted(self):
        vm = {"IP": "10.0.0.10", "ALL_IPS": ["10.0.0.10", "192.168.1.5"]}
        self.assertTrue(server._npb_ip_token_matches("10.0.0.0/24", "10.0.0.10"))
        self.assertTrue(server._npb_ip_token_matches("10.0.0.1-10.0.0.20", "10.0.0.10"))
        self.assertTrue(server._npb_ip_token_matches("192.168.1.5", "192.168.1.5"))
        self.assertFalse(server._npb_ip_token_matches("10.0.0.0/25", "10.0.0.200"))
        self.assertTrue(server._npb_ip_is_any("0.0.0.0/0"))
        self.assertEqual(server._npb_vm_matches_ip_tokens(vm, ["10.0.0.0/24"]), ["10.0.0.0/24"])


class NpbVmAgentStaticTests(unittest.TestCase):
    def test_page_exposes_vm_mapping_and_issue_fields(self):
        html = open(os.path.join(ROOT, "static", "npb-check.html"), encoding="utf-8").read()
        self.assertIn('id="npbVmMappingCard"', html)
        self.assertIn('id="npbVmMapping"', html)
        self.assertIn("renderVmMapping", html)
        self.assertIn("云主机 / IP", html)
        self.assertIn("vm_mapping", html)
        self.assertIn("vm_no_agent", html)
        self.assertIn("vm_unknown_agent", html)
        self.assertIn("vm_unselected_agent", html)
        self.assertIn("KVM 宿主机", html)


if __name__ == "__main__":
    unittest.main()
