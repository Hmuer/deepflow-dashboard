"""NPB policy CSV export / import regression tests (stdlib only)."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-npb-csv-test-")
os.environ["DF_DATA_DIR"] = _TMP

import server  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


ENTRIES = {
    "pod_clusters": [{"id": 11, "name": "prod"}],
    "pod_namespaces": [{"id": 21, "name": "default", "cluster": "prod"}],
    "pod_groups": [{"id": 31, "name": "web", "cluster": "prod",
                    "namespace": "default"}],
    "pod_services": [],
    "pods": [],
    "vms": [{"id": 41, "name": "vm1", "epc": "vpc1", "az": "az1"},
            {"id": 42, "name": "vm2", "epc": "vpc1", "az": "az1"}],
    "epcs": [{"id": 51, "name": "vpc1"}],
    "vl2s": [{"id": 61, "name": "sub1", "epc": "vpc1", "az": "az1"}],
    "tunnels": [{"id": 81, "name": "tun1"}],
    "vtaps": [{"id": 91, "name": "agent1"}],
    "vtap_groups": [{"id": 95, "name": "group1"}],
}


class NpbCsvTests(unittest.TestCase):
    def test_pod_policy_round_trip(self):
        item = {
            "NAME": "policy-pod",
            "SRC_TYPE": 3, "SRC_SUB_TYPE": 32, "SRC_PORTS": "80,443",
            "SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
            "SRC_POD_GROUP_ID": [31],
            "DISTRIBUTE": 1, "NPB_TUNNEL_ID": 81, "TEAM_ID": 1,
            "DIRECTION": 1, "TAP_TYPE": 3, "VTAP_IDS": [91],
            "VTAP_GROUP_IDS": [95], "BUSINESS_ID": 1, "VNI": "5",
            "STATE": 1,
            "ref_names": {
                "SRC_POD_CLUSTER_ID": "prod",
                "SRC_POD_NAMESPACE_ID": {"name": "default", "cluster": "prod"},
                "SRC_POD_GROUP_ID": [{"name": "web", "cluster": "prod",
                                      "namespace": "default"}],
                "NPB_TUNNEL_ID": "tun1",
                "VTAP_IDS": ["agent1"],
                "VTAP_GROUP_IDS": ["group1"],
            },
        }
        text = server._opt_npb_csv_text([item])
        self.assertTrue(text.startswith("\ufeff"))
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(fmt, "csv")
        payload = server._opt_npb_resolve_policy(items[0], ENTRIES)
        self.assertEqual(payload["NAME"], "policy-pod")
        self.assertEqual(payload["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(payload["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(payload["NPB_TUNNEL_ID"], 81)
        self.assertEqual(payload["VTAP_IDS"], [91])
        self.assertEqual(payload["VTAP_GROUP_IDS"], [95])
        self.assertEqual(payload["VNI"], "5")

    def test_vm_policy_round_trip(self):
        item = {
            "NAME": "policy-vm",
            "SRC_TYPE": 1, "SRC_SUB_TYPE": 11, "SRC_PORTS": "80",
            "SRC_EPC_ID": 51, "SRC_VM_ID": [41, 42],
            "NPB_TUNNEL_ID": 81, "VNI": "6", "DISTRIBUTE": 1, "STATE": 1,
            "ref_names": {
                "SRC_EPC_ID": "vpc1",
                "SRC_VM_ID": [
                    {"name": "vm1", "epc": "vpc1", "az": "az1"},
                    {"name": "vm2", "epc": "vpc1", "az": "az1"},
                ],
                "NPB_TUNNEL_ID": "tun1",
            },
        }
        fmt, items = server._opt_npb_import_payloads(
            server._opt_npb_csv_text([item]))
        self.assertEqual(fmt, "csv")
        payload = server._opt_npb_resolve_policy(items[0], ENTRIES)
        self.assertEqual(payload["SRC_VM_ID"], [41, 42])
        self.assertEqual(payload["SRC_EPC_ID"], 51)

    def test_export_uses_resource_names(self):
        policies = [{
            "NAME": "p1", "SRC_POD_CLUSTER_ID": 11,
            "SRC_POD_NAMESPACE_ID": 21, "SRC_POD_GROUP_ID": [31],
            "NPB_TUNNEL_ID": 81, "VNI": "1",
        }]
        with mock.patch.object(server, "_npb_data", return_value=policies), \
                mock.patch.object(server, "_opt_npb_fetch_resources",
                                  return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries",
                                  return_value=ENTRIES):
            text = server._opt_npb_export_csv({"id": "e1"})
        self.assertIn("web (集群=prod / 命名空间=default)", text)
        self.assertIn("default (集群=prod)", text)
        self.assertIn("tun1", text)
        fmt, items = server._opt_npb_import_payloads(text)
        payload = server._opt_npb_resolve_policy(items[0], ENTRIES)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])

    def test_template_is_csv_and_parses(self):
        text = server._opt_npb_template_csv()
        self.assertTrue(text.startswith("\ufeff"))
        self.assertTrue(text.startswith("\ufeff策略名称,"))
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(fmt, "csv")
        self.assertEqual([i["NAME"] for i in items],
                         ["示例-工作负载分发", "示例-云主机分发"])

    def test_legacy_four_column_csv_still_supported(self):
        text = ("\ufeff名称,采集点过滤规则,分发点,流量标签\n"
                "旧策略,\"端口：80 集群：prod 工作负载：web(default)\",tun1,9\n")
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(fmt, "legacy")
        payload = server._opt_npb_csv_payload(items[0], ENTRIES)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(payload["VNI"], "9")

    def test_json_content_is_rejected(self):
        with self.assertRaises(server.ApiError):
            server._opt_npb_import_payloads('{"policies": []}')

    def test_unresolved_id_marker_is_rejected(self):
        text = "\ufeff策略名称,分发点,流量标签\np,ID:123,1\n"
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(text)
        self.assertIn("ID:123", str(ctx.exception))

    def test_unknown_columns_are_rejected(self):
        text = "\ufeff策略名称,源端口号,分发点,流量标签\np,80,tun1,1\n"
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(text)
        self.assertIn("源端口号", str(ctx.exception))

    def test_duplicate_alias_columns_are_rejected(self):
        text = "\ufeff策略名称,NAME,分发点,流量标签\np,p2,tun1,1\n"
        with self.assertRaises(server.ApiError):
            server._opt_npb_import_payloads(text)

    def test_invalid_vni_is_rejected(self):
        text = "\ufeff策略名称,分发点,流量标签\np,tun1,16777216\n"
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(text)
        self.assertIn("流量标签", str(ctx.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
