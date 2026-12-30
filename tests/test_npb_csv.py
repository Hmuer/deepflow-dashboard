"""NPB policy CSV export / import regression tests (stdlib only)."""

import csv
import io
import json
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
    "pod_clusters": [{"id": 11, "name": "prod"}, {"id": 12, "name": "staging"}],
    "pod_namespaces": [
        {"id": 21, "name": "default", "cluster": "prod"},
        {"id": 22, "name": "prod", "cluster": "staging"},
    ],
    "pod_groups": [
        {"id": 31, "name": "web", "cluster": "prod", "namespace": "default"},
        {"id": 32, "name": "web", "cluster": "staging", "namespace": "prod"},
    ],
    "pod_services": [
        {"id": 33, "name": "web-svc", "cluster": "prod", "namespace": "default"},
    ],
    "pods": [
        {"id": 34, "name": "web-0", "cluster": "prod", "namespace": "default"},
    ],
    "vms": [
        {"id": 41, "name": "vm1", "epc": "vpc1", "az": "az1"},
        {"id": 42, "name": "vm2", "epc": "vpc1", "az": "az1"},
        {"id": 43, "name": "vm1", "epc": "vpc2", "az": "az2"},
    ],
    "epcs": [{"id": 51, "name": "vpc1"}, {"id": 52, "name": "vpc2"}],
    "vl2s": [
        {"id": 61, "name": "sub1", "epc": "vpc1", "az": "az1"},
        {"id": 62, "name": "sub1", "epc": "vpc2", "az": "az2"},
    ],
    "tunnels": [{"id": 81, "name": "tun1"}, {"id": 82, "name": "tun2"}],
    "vtaps": [{"id": 91, "name": "agent1"}, {"id": 92, "name": "agent2"}],
    "vtap_groups": [{"id": 95, "name": "group1"}, {"id": 96, "name": "group2"}],
    "tap_types": [{"id": 3, "name": "云网络"}, {"id": 66, "name": "waf"}],
}

TEMPLATE_ENTRIES = {
    "pod_clusters": [{"id": 1, "name": "集群名称"}],
    "pod_namespaces": [{"id": 2, "name": "命名空间名称", "cluster": "集群名称"}],
    "pod_groups": [{"id": 3, "name": "工作负载名称", "cluster": "集群名称",
                    "namespace": "命名空间名称"}],
    "epcs": [{"id": 4, "name": "VPC名称"}],
    "vms": [{"id": 5, "name": "云主机1", "epc": "VPC名称"},
            {"id": 6, "name": "云主机2", "epc": "VPC名称"}],
    "tunnels": [{"id": 7, "name": "分发点名称"}],
}

OLD_COLUMNS = [
    "策略名称", "源类型", "目的类型", "源子类型", "目的子类型", "协议",
    "源端口", "目的端口", "源IP", "目的IP", "源VPC", "目的VPC",
    "源云主机", "目的云主机", "源子网", "目的子网", "源容器集群",
    "目的容器集群", "源命名空间", "目的命名空间", "源工作负载",
    "目的工作负载", "源工作负载名称", "目的工作负载名称", "源服务",
    "目的服务", "源服务名称", "目的服务名称", "源Pod", "目的Pod",
    "采集器", "采集器组", "采集器类型", "分发开关", "负载切片", "分发点",
    "团队ID", "方向", "TAP类型", "业务ID", "流量标签", "状态",
]


def make_csv(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for row in rows:
        if isinstance(row, dict):
            w.writerow([row.get(h, "") for h in header])
        else:
            w.writerow(row)
    return "\ufeff" + buf.getvalue()


def old_csv(rows):
    return make_csv(OLD_COLUMNS, rows)


def resolve(text, tap_types=None):
    fmt, items = server._opt_npb_import_payloads(text, tap_types=tap_types)
    assert fmt == "csv"
    return [server._opt_npb_resolve_policy(i, ENTRIES) for i in items]


class NpbCsvTests(unittest.TestCase):
    # ---------------- export / round-trip ----------------

    def test_pod_policy_round_trip(self):
        item = {
            "NAME": "policy-pod",
            "SRC_TYPE": 3, "SRC_SUB_TYPE": 32, "PROTOCOL": 6,
            "SRC_PORTS": "80,443", "DISTRIBUTE": 1, "NPB_TUNNEL_ID": 81,
            "TEAM_ID": 1, "DIRECTION": 1, "TAP_TYPE": 3, "VTAP_TYPE": 1,
            "VTAP_IDS": [91], "BUSINESS_ID": 1, "VNI": "5", "STATE": 1,
            "ref_names": {
                "SRC_POD_CLUSTER_ID": "prod",
                "SRC_POD_NAMESPACE_ID": {"name": "default", "cluster": "prod"},
                "SRC_POD_GROUP_ID": [{"name": "web", "cluster": "prod",
                                      "namespace": "default"}],
                "NPB_TUNNEL_ID": "tun1",
                "VTAP_IDS": ["agent1"],
            },
        }
        text = server._opt_npb_csv_text([item])
        self.assertTrue(text.startswith("\ufeff策略名称,采集点过滤类型"))
        # 上下文写名称但不再重复同侧列已经提供的 集群/命名空间；类型/协议/方向写中文。
        self.assertIn("容器资源,工作负载", text)
        self.assertIn("web", text)
        self.assertNotIn("web (集群=prod / 命名空间=default)", text)
        self.assertIn("TCP", text)
        self.assertIn("双方向,分发", text)
        self.assertIn("启用,云网络", text)
        self.assertIn("采集器,agent1", text)
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(fmt, "csv")
        payload = server._opt_npb_resolve_policy(items[0], ENTRIES)
        self.assertEqual(payload["NAME"], "policy-pod")
        self.assertEqual(payload["SRC_TYPE"], 3)
        self.assertEqual(payload["SRC_SUB_TYPE"], 32)
        self.assertEqual(payload["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(payload["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(payload["SRC_POD_GROUP_NAME"], ["web"])
        self.assertEqual(payload["NPB_TUNNEL_ID"], 81)
        self.assertEqual(payload["VTAP_IDS"], [91])
        self.assertEqual(payload["VTAP_TYPE"], 1)
        self.assertEqual(payload["VNI"], "5")
        self.assertEqual(payload["PROTOCOL"], 6)
        self.assertEqual(payload["SRC_PORTS"], "80,443")
        self.assertEqual(payload["DIRECTION"], 1)
        self.assertEqual(payload["DISTRIBUTE"], 1)
        self.assertEqual(payload["STATE"], 1)
        self.assertEqual(payload["TAP_TYPE"], 3)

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
        text = server._opt_npb_csv_text([item])
        self.assertIn("计算资源,云主机", text)
        self.assertIn("vpc1", text)
        # 同侧 VPC 列已提供 VPC 上下文，云主机只保留可用区。
        self.assertIn("vm1 (可用区=az1); vm2 (可用区=az1)", text)
        fmt, items = server._opt_npb_import_payloads(text)
        payload = server._opt_npb_resolve_policy(items[0], ENTRIES)
        self.assertEqual(payload["SRC_VM_ID"], [41, 42])
        self.assertEqual(payload["SRC_EPC_ID"], 51)
        self.assertEqual(payload["SRC_TYPE"], 1)
        self.assertEqual(payload["SRC_SUB_TYPE"], 11)
        # 未填的可选列使用默认值。
        self.assertEqual(payload["DIRECTION"], 1)
        self.assertEqual(payload["TAP_TYPE"], 3)
        self.assertEqual(payload["VTAP_TYPE"], 1)
        self.assertEqual(payload["VTAP_IDS"], [])

    def test_export_csv_has_comments_and_readable_values(self):
        policies = [{
            "NAME": "p-ip", "SRC_TYPE": 2, "SRC_SUB_TYPE": 22,
            "SRC_IP": ["10.0.0.0/8"], "DST_TYPE": 2, "DST_SUB_TYPE": 22,
            "DST_IP": ["10.1.0.0/16"], "PROTOCOL": 17, "DIRECTION": 2,
            "DISTRIBUTE": 0, "STATE": 0, "TAP_TYPE": 66, "VTAP_TYPE": 2,
            "VTAP_GROUP_IDS": [95], "NPB_TUNNEL_ID": 81, "VNI": 12,
            "TEAM_ID": 1, "BUSINESS_ID": 1,
        }]
        with mock.patch.object(server, "_npb_data", return_value=policies), \
                mock.patch.object(server, "_opt_npb_fetch_resources",
                                  return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries",
                                  return_value=ENTRIES):
            text = server._opt_npb_export_csv({"id": "e1", "name": "测试环境"})
        self.assertTrue(text.startswith("\ufeff# DeepFlow 分发策略导出"))
        self.assertIn("采集点过滤 = 部署采集器的云内服务（DeepFlow 的采集点）", text)
        self.assertIn("# 以 # 开头的行是注释", text)
        headers, rows = server._opt_npb_csv_read(text)
        self.assertEqual(len(headers), 38)
        self.assertNotIn("源类型", headers)
        self.assertIn("采集点过滤类型", headers)
        row = rows[0]
        self.assertEqual(row["采集点过滤类型"], "网络资源")
        self.assertEqual(row["采集点过滤子类型"], "IP地址")
        self.assertEqual(row["对端过滤类型"], "网络资源")
        self.assertEqual(row["对端过滤子类型"], "IP地址")
        self.assertEqual(row["采集点过滤IP"], "10.0.0.0/8")
        self.assertEqual(row["对端过滤IP"], "10.1.0.0/16")
        self.assertEqual(row["协议"], "UDP")
        self.assertEqual(row["流量方向"], "采集点→对端")
        self.assertEqual(row["流量处理"], "丢弃")
        self.assertEqual(row["状态"], "禁用")
        self.assertEqual(row["网络位置"], "waf")
        self.assertEqual(row["采集器类型"], "采集器组")
        self.assertEqual(row["采集器组"], "group1")
        self.assertEqual(row["分发点"], "tun1")
        self.assertEqual(row["团队ID"], "1")
        self.assertEqual(row["业务ID"], "1")
        payload = server._opt_npb_resolve_policy(
            server._opt_npb_import_payloads(text, tap_types=ENTRIES["tap_types"])[1][0],
            ENTRIES)
        self.assertEqual(payload["PROTOCOL"], 17)
        self.assertEqual(payload["DIRECTION"], 2)
        self.assertEqual(payload["DISTRIBUTE"], 0)
        self.assertEqual(payload["STATE"], 0)
        self.assertEqual(payload["TAP_TYPE"], 66)
        self.assertEqual(payload["VTAP_TYPE"], 2)
        self.assertEqual(payload["VTAP_GROUP_IDS"], [95])

    def test_export_infers_type_and_omits_redundant_context(self):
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
        headers, rows = server._opt_npb_csv_read(text)
        row = rows[0]
        self.assertEqual(row["采集点过滤类型"], "容器资源")
        self.assertEqual(row["采集点过滤子类型"], "工作负载")
        self.assertEqual(row["采集点过滤容器集群"], "prod")
        self.assertEqual(row["采集点过滤命名空间"], "default")
        self.assertEqual(row["采集点过滤工作负载"], "web")
        payload = resolve(text)[0]
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(payload["SRC_POD_GROUP_NAME"], ["web"])
        self.assertEqual(payload["VTAP_IDS"], [])
        self.assertEqual(payload["VTAP_TYPE"], 1)

    def test_custom_tap_type_round_trip(self):
        item = {
            "NAME": "tap-policy", "SRC_TYPE": 2, "SRC_SUB_TYPE": 22,
            "SRC_IP": ["1.1.1.1"], "TAP_TYPE": 66, "NPB_TUNNEL_ID": 81,
            "ref_names": {"NPB_TUNNEL_ID": "tun1"},
        }
        text = server._opt_npb_csv_text([item], tap_types=ENTRIES["tap_types"])
        self.assertIn("waf", text)
        fmt, items = server._opt_npb_import_payloads(
            text, tap_types=ENTRIES["tap_types"])
        payload = server._opt_npb_resolve_policy(items[0], ENTRIES)
        self.assertEqual(payload["TAP_TYPE"], 66)
        # 单参数解析时先保留网络位置名称，解析阶段再用目标环境列表映射。
        fmt, items = server._opt_npb_import_payloads(text)
        payload = server._opt_npb_resolve_policy(items[0], ENTRIES)
        self.assertEqual(payload["TAP_TYPE"], 66)
        no_taps = dict(ENTRIES)
        no_taps["tap_types"] = []
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_resolve_policy(items[0], no_taps)
        self.assertIn("waf", str(ctx.exception))
        # 没有网络位置列表时仍可填数字值。
        numeric = make_csv(
            ["策略名称", "采集点过滤IP", "分发点", "网络位置"],
            [["p", "1.1.1.1", "tun1", "66"]])
        self.assertEqual(resolve(numeric)[0]["TAP_TYPE"], 66)

    def test_export_old_headers_absent(self):
        text = server._opt_npb_template_csv()
        headers, _rows = server._opt_npb_csv_read(text)
        for old in ("源类型", "目的类型", "源IP", "目的IP", "分发开关", "负载切片",
                    "方向", "TAP类型", "源工作负载名称", "目的服务名称",
                    "本端类型", "本端IP", "本端容器集群", "对端类型",
                    "对端云主机"):
            self.assertNotIn(old, headers)
        self.assertEqual(len(headers), 38)
        self.assertEqual(headers[0], "策略名称")
        self.assertIn("采集点过滤IP", headers)
        self.assertIn("对端过滤云主机", headers)
        self.assertIn("网络位置", headers)

    # ---------------- template ----------------

    def test_template_has_comments_hints_examples_and_parses(self):
        text = server._opt_npb_template_csv()
        self.assertTrue(text.startswith("\ufeff# DeepFlow 分发策略导入模板"))
        self.assertIn("#填写说明", text)
        self.assertIn("采集点过滤 = 部署采集器的云内服务", text)
        self.assertIn("以 # 开头的整行是注释", text)
        headers, rows = server._opt_npb_csv_read(text)
        self.assertEqual(len(headers), 38)
        # 表头下第一行是逐列填写提示（以 # 开头，导入时跳过），其余是 3 条示例。
        self.assertEqual(len(rows), 3)
        self.assertTrue(text.splitlines()[0].lstrip("\ufeff").startswith("#"))
        # 逐列提示行必须与 38 列表头逐列对齐（首格兼作 # 注释标记与策略名称提示）。
        hint_line = next(line for line in text.splitlines()
                         if line.lstrip("\ufeff").startswith("#填写说明"))
        hint_cells = next(csv.reader([hint_line]))
        self.assertEqual(len(hint_cells), 38)
        self.assertIn("策略名称", hint_cells[0])
        self.assertEqual(hint_cells[1], "计算资源 / 网络资源 / 容器资源")
        self.assertTrue(hint_cells[12].startswith("可选；计算资源"))
        self.assertEqual(hint_cells[-1], "默认 1")
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(fmt, "csv")
        self.assertEqual([i["NAME"] for i in items],
                         ["示例-工作负载分发", "示例-云主机分发", "示例-IP丢弃"])
        pod, vm, ip = items
        self.assertEqual((pod["SRC_TYPE"], pod["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual((vm["SRC_TYPE"], vm["SRC_SUB_TYPE"]), (1, 11))
        self.assertEqual((vm["DST_TYPE"], vm["DST_SUB_TYPE"]), (2, 22))
        self.assertEqual((ip["SRC_TYPE"], ip["SRC_SUB_TYPE"]), (2, 22))
        self.assertEqual(ip["DIRECTION"], 2)
        self.assertEqual(ip["DISTRIBUTE"], 0)
        self.assertEqual(ip["STATE"], 0)
        self.assertEqual(pod["VTAP_TYPE"], 1)
        self.assertEqual(pod["VTAP_IDS"], [])
        self.assertEqual(pod["TAP_TYPE"], 3)
        # 每条示例在占位资源齐备时都能解析通过。
        for item in items:
            payload = server._opt_npb_resolve_policy(item, TEMPLATE_ENTRIES)
            self.assertEqual(payload["NPB_TUNNEL_ID"], 7)
        payloads = [server._opt_npb_resolve_policy(i, TEMPLATE_ENTRIES) for i in items]
        self.assertEqual(payloads[0]["SRC_POD_GROUP_ID"], [3])
        self.assertEqual(payloads[0]["SRC_POD_GROUP_NAME"], ["工作负载名称"])
        self.assertEqual(payloads[1]["SRC_EPC_ID"], 4)
        self.assertEqual(payloads[1]["SRC_VM_ID"], [5, 6])
        self.assertEqual(payloads[1]["DST_IP"], ["10.0.0.0/8"])
        self.assertEqual(payloads[2]["SRC_IP"],
                         ["192.168.1.10", "192.168.1.11"])
        self.assertEqual(payloads[2]["DST_IP"], ["10.0.0.0/8"])

    # ---------------- comments / flexible input ----------------

    def test_comments_are_ignored_anywhere(self):
        text = (
            "\ufeff# 顶部注释\n"
            "# 带逗号的注释, 仍然忽略\n"
            "\n"
            "策略名称,采集点过滤子类型,采集点过滤容器集群,采集点过滤命名空间,采集点过滤工作负载,分发点,协议\n"
            "# 表头后的注释\n"
            "策略A,工作负载,prod,default,web,tun1,TCP\n"
            "\n"
            "# 数据之间的注释\n"
            "策略B,工作负载,prod,default,web,tun1,udp\n"
            "# 尾部注释\n"
        )
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(fmt, "csv")
        self.assertEqual([i["NAME"] for i in items], ["策略A", "策略B"])
        self.assertEqual(items[0]["PROTOCOL"], 6)
        self.assertEqual(items[1]["PROTOCOL"], 17)

    def test_hint_row_like_comments_are_skipped(self):
        text = (
            "\ufeff# DeepFlow 分发策略导入模板\n"
            "策略名称,采集点过滤子类型,采集点过滤容器集群,采集点过滤命名空间,采集点过滤工作负载,分发点\n"
            "#填写说明,示例说明,必填,必填,必填,必填\n"
            "策略A,工作负载,prod,default,web,tun1\n"
        )
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual([i["NAME"] for i in items], ["策略A"])

    # ---------------- human enum / defaults / inference ----------------

    def test_human_enum_values_import_to_payload(self):
        text = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
             "采集点过滤工作负载", "协议", "采集点过滤端口", "流量方向", "流量处理",
             "分发点", "流量标签", "采集器类型", "采集器", "状态", "网络位置"],
            [["p", "工作负载", "prod", "default", "web", "TCP", "80,443",
              "双方向", "分发", "tun1", "9", "采集器", "agent1", "启用", "云网络"]])
        item = server._opt_npb_import_payloads(text)[1][0]
        self.assertEqual(item["SRC_TYPE"], 3)
        self.assertEqual(item["SRC_SUB_TYPE"], 32)
        self.assertEqual(item["PROTOCOL"], 6)
        self.assertEqual(item["DIRECTION"], 1)
        self.assertEqual(item["DISTRIBUTE"], 1)
        self.assertEqual(item["VTAP_TYPE"], 1)
        self.assertEqual(item["STATE"], 1)
        self.assertEqual(item["TAP_TYPE"], 3)
        payload = server._opt_npb_resolve_policy(item, ENTRIES)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(payload["SRC_POD_GROUP_NAME"], ["web"])
        self.assertEqual(payload["VTAP_IDS"], [91])
        self.assertEqual(payload["VNI"], "9")

    def test_defaults_for_minimal_row(self):
        text = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
             "采集点过滤工作负载", "分发点"],
            [["p", "工作负载", "prod", "default", "web", "tun1"]])
        item = server._opt_npb_import_payloads(text)[1][0]
        for field, expected in (
            ("DIRECTION", 1), ("DISTRIBUTE", 1), ("STATE", 1),
            ("VTAP_TYPE", 1), ("TAP_TYPE", 3), ("TEAM_ID", 1),
            ("BUSINESS_ID", 1), ("VNI", "0"),
        ):
            self.assertEqual(item.get(field), expected, field)
        payload = server._opt_npb_resolve_policy(item, ENTRIES)
        self.assertEqual(payload["VTAP_IDS"], [])
        self.assertEqual(payload["VTAP_GROUP_IDS"], [])
        self.assertNotIn("PROTOCOL", payload)
        self.assertNotIn("PAYLOAD_SLICE", payload)

    def test_type_inferred_from_resource_columns(self):
        text = make_csv(
            ["策略名称", "采集点过滤容器集群", "采集点过滤命名空间", "采集点过滤工作负载",
             "对端过滤IP", "分发点"],
            [["p", "prod", "default", "web", "10.0.0.0/8", "tun1"]])
        item = server._opt_npb_import_payloads(text)[1][0]
        self.assertEqual((item["SRC_TYPE"], item["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual((item["DST_TYPE"], item["DST_SUB_TYPE"]), (2, 22))
        payload = server._opt_npb_resolve_policy(item, ENTRIES)
        self.assertEqual(payload["DST_IP"], ["10.0.0.0/8"])
        # 采集点过滤类型直接写具体类型（云主机）也可识别，类型由子类型推导。
        text2 = make_csv(
            ["策略名称", "采集点过滤类型", "采集点过滤VPC", "采集点过滤云主机", "分发点"],
            [["p2", "云主机", "vpc1", "vm1", "tun1"]])
        payload2 = resolve(text2)[0]
        self.assertEqual((payload2["SRC_TYPE"], payload2["SRC_SUB_TYPE"]), (1, 11))
        self.assertEqual(payload2["SRC_VM_ID"], [41])

    def test_type_mismatch_and_multiple_resources_rejected(self):
        mismatch = make_csv(
            ["策略名称", "采集点过滤类型", "采集点过滤子类型", "采集点过滤容器集群",
             "采集点过滤命名空间", "采集点过滤工作负载", "分发点"],
            [["p", "计算资源", "工作负载", "prod", "default", "web", "tun1"]])
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(mismatch)
        self.assertIn("不匹配", str(ctx.exception))
        multi = make_csv(
            ["策略名称", "采集点过滤IP", "采集点过滤VPC", "采集点过滤云主机", "分发点"],
            [["p", "1.1.1.1", "vpc1", "vm1", "tun1"]])
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(multi)
        self.assertIn("多种资源", str(ctx.exception))

    def test_container_context_autofill_and_conflict(self):
        # 容器集群/命名空间列自动作为工作负载上下文，工作负载列只写名称。
        text = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
             "采集点过滤工作负载", "分发点"],
            [["p", "工作负载", "prod", "default", "web", "tun1"]])
        payload = resolve(text)[0]
        self.assertEqual(payload["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(payload["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        # 只在工作负载单元格写上下文（全角括号 + 中文逗号）也能解析并回填同侧列。
        text2 = make_csv(
            ["策略名称", "采集点过滤工作负载", "分发点"],
            [["p", "web（集群=prod，命名空间=default）", "tun1"]])
        payload2 = resolve(text2)[0]
        self.assertEqual(payload2["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(payload2["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(payload2["SRC_POD_GROUP_ID"], [31])
        # 单元格上下文与列冲突时报错。
        conflict = make_csv(
            ["策略名称", "采集点过滤容器集群", "采集点过滤命名空间", "采集点过滤工作负载", "分发点"],
            [["p", "prod", "default", "web (集群=staging)", "tun1"]])
        with self.assertRaises(server.ApiError) as ctx:
            resolve(conflict)
        self.assertIn("不一致", str(ctx.exception))
        # 容器资源缺集群/命名空间时报错。
        missing = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤工作负载", "分发点"],
            [["p", "工作负载", "web", "tun1"]])
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(missing)
        self.assertIn("容器集群", str(ctx.exception))
        # 容器资源不能使用 VPC。
        bad_vpc = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
             "采集点过滤工作负载", "采集点过滤VPC", "分发点"],
            [["p", "工作负载", "prod", "default", "web", "vpc1", "tun1"]])
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(bad_vpc)
        self.assertIn("VPC", str(ctx.exception))

    def test_vm_vpc_context_and_requirement(self):
        text = make_csv(
            ["策略名称", "采集点过滤VPC", "采集点过滤云主机", "分发点"],
            [["p", "vpc1", "vm1", "tun1"]])
        payload = resolve(text)[0]
        self.assertEqual(payload["SRC_EPC_ID"], 51)
        self.assertEqual(payload["SRC_VM_ID"], [41])
        # 只在云主机单元格写 VPC 上下文时，回填采集点过滤VPC 并解析。
        text2 = make_csv(
            ["策略名称", "采集点过滤云主机", "分发点"],
            [["p", "vm1 (VPC=vpc2 / 可用区=az2)", "tun1"]])
        payload2 = resolve(text2)[0]
        self.assertEqual(payload2["SRC_EPC_ID"], 52)
        self.assertEqual(payload2["SRC_VM_ID"], [43])
        # 云主机缺少 VPC 时报错（与 DeepFlow 分发策略页面一致）。
        missing = make_csv(
            ["策略名称", "采集点过滤云主机", "分发点"],
            [["p", "vm1", "tun1"]])
        with self.assertRaises(server.ApiError) as ctx:
            resolve(missing)
        self.assertIn("VPC", str(ctx.exception))
        # 列里的 VPC 与云主机上下文冲突。
        conflict = make_csv(
            ["策略名称", "采集点过滤VPC", "采集点过滤云主机", "分发点"],
            [["p", "vpc1", "vm1 (VPC=vpc2 / 可用区=az2)", "tun1"]])
        with self.assertRaises(server.ApiError) as ctx:
            resolve(conflict)
        self.assertIn("不一致", str(ctx.exception))

    def test_container_service_and_pod_names_autofill(self):
        svc = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
             "采集点过滤服务", "分发点"],
            [["p-svc", "容器服务", "prod", "default", "web-svc", "tun1"]])
        p_svc = resolve(svc)[0]
        self.assertEqual(p_svc["SRC_SUB_TYPE"], 31)
        self.assertEqual(p_svc["SRC_POD_SERVICE_ID"], [33])
        self.assertEqual(p_svc["SRC_POD_SERVICE_NAME"], ["web-svc"])
        pod = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
             "采集点过滤Pod", "分发点"],
            [["p-pod", "容器POD", "prod", "default", "web-0", "tun1"]])
        p_pod = resolve(pod)[0]
        self.assertEqual(p_pod["SRC_SUB_TYPE"], 33)
        self.assertEqual(p_pod["SRC_POD_ID"], [34])
        self.assertEqual(p_pod["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(p_pod["SRC_POD_NAMESPACE_ID"], 21)

    # ---------------- collector scope / protocol / ports ----------------

    def test_collector_scope_all_names_groups(self):
        base = ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
                "采集点过滤工作负载", "分发点"]
        # 留空 / 全部 = 全部采集器
        for extra_header, extra in (
            ([], []),
            (["采集器"], ["全部"]),
            (["采集器类型", "采集器"], ["采集器", "全部"]),
        ):
            text = make_csv(base + extra_header,
                            [["p", "工作负载", "prod", "default", "web", "tun1"] + extra])
            payload = resolve(text)[0]
            self.assertEqual(payload["VTAP_TYPE"], 1)
            self.assertEqual(payload["VTAP_IDS"], [])
        # 指定采集器
        text = make_csv(base + ["采集器"], [["p", "工作负载", "prod", "default",
                                             "web", "tun1", "agent1; agent2"]])
        payload = resolve(text)[0]
        self.assertEqual(payload["VTAP_TYPE"], 1)
        self.assertEqual(payload["VTAP_IDS"], [91, 92])
        # 采集器组（类型可省略，由采集器组列推断）
        text = make_csv(base + ["采集器组"],
                        [["p", "工作负载", "prod", "default", "web", "tun1",
                          "group1; group2"]])
        payload = resolve(text)[0]
        self.assertEqual(payload["VTAP_TYPE"], 2)
        self.assertEqual(payload["VTAP_GROUP_IDS"], [95, 96])
        self.assertEqual(payload["VTAP_IDS"], [])
        # 采集器组「全部」
        text = make_csv(base + ["采集器类型", "采集器组"],
                        [["p", "工作负载", "prod", "default", "web", "tun1",
                          "采集器组", "全部"]])
        payload = resolve(text)[0]
        self.assertEqual(payload["VTAP_TYPE"], 2)
        self.assertEqual(payload["VTAP_GROUP_IDS"], [])
        # 冲突：采集器与采集器组同时填 / 类型不匹配
        for header, row, needle in (
            (base + ["采集器", "采集器组"],
             ["p", "工作负载", "prod", "default", "web", "tun1", "agent1", "group1"],
             "采集器类型"),
            (base + ["采集器类型", "采集器组"],
             ["p", "工作负载", "prod", "default", "web", "tun1", "采集器", "group1"],
             "采集器组"),
            (base + ["采集器类型", "采集器"],
             ["p", "工作负载", "prod", "default", "web", "tun1", "采集器组", "agent1"],
             "采集器"),
            (base + ["采集器", "采集器组"],
             ["p", "工作负载", "prod", "default", "web", "tun1", "全部", "全部"],
             "全部"),
        ):
            with self.subTest(needle=needle):
                with self.assertRaises(server.ApiError) as ctx:
                    server._opt_npb_import_payloads(make_csv(header, [row]))
                self.assertIn(needle, str(ctx.exception))

    def test_protocol_names_and_aliases(self):
        base = ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
                "采集点过滤工作负载", "分发点", "协议"]
        cases = [
            ("TCP", 6), ("tcp", 6), ("6 TCP", 6), ("UDP", 17),
            ("ICMP", 1), ("GRE", 47), ("ICMPv6", 58), ("非IP", 0),
            ("6", 6), ("17", 17),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                text = make_csv(base, [["p", "工作负载", "prod", "default",
                                        "web", "tun1", raw]])
                payload = resolve(text)[0]
                self.assertEqual(payload.get("PROTOCOL"), expected)
        # 留空 / 任意 = 任意协议（payload 不带具体协议号）
        for raw in ("", "任意", "all"):
            with self.subTest(raw=raw):
                text = make_csv(base, [["p", "工作负载", "prod", "default",
                                        "web", "tun1", raw]])
                payload = resolve(text)[0]
                self.assertIn(payload.get("PROTOCOL"), (None,))
        for raw in ("NOPE", "256"):
            with self.subTest(raw=raw):
                with self.assertRaises(server.ApiError):
                    server._opt_npb_import_payloads(make_csv(
                        base, [["p", "工作负载", "prod", "default",
                                "web", "tun1", raw]]))

    def test_port_ranges_and_validation(self):
        base = ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
                "采集点过滤工作负载", "分发点", "采集点过滤端口"]
        text = make_csv(base, [["p", "工作负载", "prod", "default", "web",
                                "tun1", "80,443 8000-8080"]])
        self.assertEqual(resolve(text)[0]["SRC_PORTS"], "80,443,8000-8080")
        for raw in ("8000-7000", "65536", "abc", "80-"):
            with self.subTest(raw=raw):
                with self.assertRaises(server.ApiError):
                    server._opt_npb_import_payloads(make_csv(
                        base, [["p", "工作负载", "prod", "default",
                                "web", "tun1", raw]]))

    def test_int_ranges_for_payload_and_ids(self):
        base = ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
                "采集点过滤工作负载", "分发点"]
        text = make_csv(base + ["Payload截断(字节)", "流量标签", "团队ID", "业务ID"],
                        [["p", "工作负载", "prod", "default", "web", "tun1",
                          "100", "16777215", "1", "1"]])
        payload = resolve(text)[0]
        self.assertEqual(payload["PAYLOAD_SLICE"], 100)
        self.assertEqual(payload["VNI"], "16777215")
        for field, val in (("Payload截断(字节)", "65536"), ("流量标签", "16777216"),
                           ("团队ID", "0"), ("业务ID", "0")):
            with self.subTest(field=field, val=val):
                with self.assertRaises(server.ApiError):
                    server._opt_npb_import_payloads(make_csv(
                        base + [field],
                        [["p", "工作负载", "prod", "default", "web", "tun1", val]]))

    # ---------------- backward compatibility ----------------

    def test_old_42_column_csv_is_still_supported(self):
        pod = {
            "策略名称": "旧策略", "源类型": "3", "源子类型": "32", "协议": "6",
            "源端口": "80", "源容器集群": "prod",
            "源命名空间": "default (集群=prod)",
            "源工作负载": "web (集群=prod / 命名空间=default)",
            "源工作负载名称": "web", "采集器类型": "1", "采集器": "agent1",
            "分发开关": "1", "分发点": "tun1", "团队ID": "1", "方向": "1",
            "TAP类型": "3", "业务ID": "1", "流量标签": "9", "状态": "1",
        }
        vm = {
            "策略名称": "旧云主机", "源类型": "1", "源子类型": "11",
            "源端口": "80", "源VPC": "vpc1",
            "源云主机": "vm1 (VPC=vpc1 / 可用区=az1); vm2 (VPC=vpc1 / 可用区=az1)",
            "采集器类型": "1", "采集器": "agent1", "分发开关": "1",
            "分发点": "tun1", "团队ID": "1", "方向": "1", "TAP类型": "3",
            "业务ID": "1", "流量标签": "2", "状态": "1",
        }
        fmt, items = server._opt_npb_import_payloads(old_csv([pod, vm]))
        self.assertEqual(fmt, "csv")
        self.assertEqual([i["NAME"] for i in items], ["旧策略", "旧云主机"])
        p_pod = server._opt_npb_resolve_policy(items[0], ENTRIES)
        self.assertEqual((p_pod["SRC_TYPE"], p_pod["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(p_pod["SRC_POD_GROUP_ID"], [31])
        # 旧文件的「源工作负载名称」列不再主导名称，按解析出的资源名回填。
        self.assertEqual(p_pod["SRC_POD_GROUP_NAME"], ["web"])
        self.assertEqual(p_pod["VTAP_IDS"], [91])
        self.assertEqual(p_pod["VNI"], "9")
        self.assertEqual(p_pod["DIRECTION"], 1)
        self.assertEqual(p_pod["DISTRIBUTE"], 1)
        p_vm = server._opt_npb_resolve_policy(items[1], ENTRIES)
        self.assertEqual((p_vm["SRC_TYPE"], p_vm["SRC_SUB_TYPE"]), (1, 11))
        self.assertEqual(p_vm["SRC_EPC_ID"], 51)
        self.assertEqual(p_vm["SRC_VM_ID"], [41, 42])

    def test_legacy_four_column_csv_still_supported(self):
        text = ("\ufeff# 旧版四列规则仍兼容\n"
                "名称,采集点过滤规则,分发点,流量标签\n"
                "旧策略,\"端口：80 集群：prod 工作负载：web(default)\",tun1,9\n")
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(fmt, "legacy")
        payload = server._opt_npb_csv_payload(items[0], ENTRIES)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(payload["VNI"], "9")

    def test_old_name_only_columns_also_resolve(self):
        # 兼容旧版 42 列里只填「源工作负载名称 / 源服务名称」、没填对应资源列的情况。
        pod = make_csv(
            ["策略名称", "源工作负载名称", "源容器集群", "源命名空间", "分发点"],
            [["p", "web", "prod", "default", "tun1"]])
        payload = resolve(pod)[0]
        self.assertEqual((payload["SRC_TYPE"], payload["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(payload["SRC_POD_GROUP_NAME"], ["web"])
        svc = make_csv(
            ["策略名称", "源服务名称", "源容器集群", "源命名空间", "分发点"],
            [["p", "web-svc", "prod", "default", "tun1"]])
        payload2 = resolve(svc)[0]
        self.assertEqual((payload2["SRC_TYPE"], payload2["SRC_SUB_TYPE"]), (3, 31))
        self.assertEqual(payload2["SRC_POD_SERVICE_ID"], [33])
        self.assertEqual(payload2["SRC_POD_SERVICE_NAME"], ["web-svc"])
        new_name = make_csv(
            ["策略名称", "采集点过滤工作负载名称", "采集点过滤容器集群",
             "采集点过滤命名空间", "分发点"],
            [["p-new", "web", "prod", "default", "tun1"]])
        payload3 = resolve(new_name)[0]
        self.assertEqual(payload3["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(payload3["SRC_POD_GROUP_NAME"], ["web"])

    def test_old_039_endpoint_headers_still_import(self):
        # 0.399 的表头是「本端/对端」，0.400 起作为兼容别名继续可导入。
        text = make_csv(
            ["策略名称", "本端类型", "本端子类型", "本端容器集群", "本端命名空间",
             "本端工作负载", "对端类型", "对端IP", "本端端口", "流量方向",
             "分发点", "网络位置"],
            [["p-old399", "容器资源", "工作负载", "prod", "default", "web",
              "网络资源", "10.0.0.0/8", "80", "本端→对端", "tun1", "云网络"]])
        payload = resolve(text)[0]
        self.assertEqual((payload["SRC_TYPE"], payload["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(payload["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(payload["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual((payload["DST_TYPE"], payload["DST_SUB_TYPE"]), (2, 22))
        self.assertEqual(payload["DST_IP"], ["10.0.0.0/8"])
        self.assertEqual(payload["DIRECTION"], 2)
        self.assertEqual(payload["SRC_PORTS"], "80")
        self.assertEqual(payload["TAP_TYPE"], 3)

    def test_shorthand_endpoint_headers_still_import(self):
        # 省略「过滤」的简写「采集点/对端」也作为兼容别名接受。
        text = make_csv(
            ["策略名称", "采集点类型", "采集点子类型", "采集点容器集群",
             "采集点命名空间", "采集点工作负载", "对端类型", "对端IP",
             "采集点端口", "流量方向", "分发点"],
            [["p-short", "容器资源", "工作负载", "prod", "default", "web",
              "网络资源", "10.0.0.0/8", "80", "采集点->对端", "tun1"]])
        payload = resolve(text)[0]
        self.assertEqual((payload["SRC_TYPE"], payload["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual((payload["DST_TYPE"], payload["DST_SUB_TYPE"]), (2, 22))
        self.assertEqual(payload["DST_IP"], ["10.0.0.0/8"])
        self.assertEqual(payload["DIRECTION"], 2)
        self.assertEqual(payload["SRC_PORTS"], "80")

    def test_unresolved_id_marker_fails_per_row(self):
        text = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
             "采集点过滤工作负载", "分发点"],
            [["p", "工作负载", "prod", "default", "web", "ID:123"]])
        # 解析阶段不阻断整批，解析引用时才报明确错误。
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(len(items), 1)
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_resolve_policy(items[0], ENTRIES)
        self.assertIn("ID:123", str(ctx.exception))
        # 采集器 ID 占位同理。
        text2 = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
             "采集点过滤工作负载", "分发点", "采集器"],
            [["p", "工作负载", "prod", "default", "web", "tun1", "ID:1773"]])
        fmt, items2 = server._opt_npb_import_payloads(text2)
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_resolve_policy(items2[0], ENTRIES)
        self.assertIn("ID:1773", str(ctx.exception))

    # ---------------- rejection / parsing errors ----------------

    def test_json_content_is_rejected(self):
        with self.assertRaises(server.ApiError):
            server._opt_npb_import_payloads('{"policies": []}')

    def test_empty_and_comment_only_inputs_rejected(self):
        for text in ("", "   \n", "\ufeff# 只有注释\n# 第二行\n", "策略名称,分发点\n"):
            with self.subTest(text=text[:12]):
                with self.assertRaises(server.ApiError):
                    server._opt_npb_import_payloads(text)

    def test_unknown_columns_are_rejected(self):
        text = "\ufeff策略名称,源端口号,分发点,流量标签\np,80,tun1,1\n"
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(text)
        self.assertIn("源端口号", str(ctx.exception))
        self.assertIn("无法识别", str(ctx.exception))

    def test_duplicate_alias_columns_are_rejected(self):
        text = "\ufeff策略名称,NAME,分发点,流量标签\np,p2,tun1,1\n"
        with self.assertRaises(server.ApiError):
            server._opt_npb_import_payloads(text)
        # 新旧列名同时出现也按重复列处理。
        text2 = "\ufeff策略名称,采集点过滤子类型,源子类型,分发点\np,工作负载,工作负载,tun1\n"
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(text2)
        self.assertIn("重复", str(ctx.exception))

    def test_invalid_vni_is_rejected(self):
        text = "\ufeff策略名称,采集点过滤子类型,采集点过滤容器集群,采集点过滤命名空间,采集点过滤工作负载,分发点,流量标签\np,工作负载,prod,default,web,tun1,16777216\n"
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(text)
        self.assertIn("流量标签", str(ctx.exception))

    def test_extra_cells_error_hints_unquoted_comma(self):
        text = ("\ufeff策略名称,采集点过滤子类型,采集点过滤容器集群,采集点过滤命名空间,采集点过滤工作负载,分发点\n"
                "p,工作负载,prod,default,web (集群=prod, 命名空间=default),tun1\n")
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(text)
        self.assertIn("多于表头", str(ctx.exception))

    def test_missing_tunnel_or_name_rejected(self):
        no_tunnel = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
             "采集点过滤工作负载"],
            [["p", "工作负载", "prod", "default", "web"]])
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(no_tunnel)
        self.assertIn("分发点", str(ctx.exception))
        no_name = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
             "采集点过滤工作负载", "分发点"],
            [["", "工作负载", "prod", "default", "web", "tun1"]])
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_import_payloads(no_name)
        self.assertIn("策略名称", str(ctx.exception))

    def test_missing_context_asks_for_vpc_or_namespace(self):
        text = make_csv(
            ["策略名称", "采集点过滤云主机", "分发点"],
            [["p", "vm1", "tun1"]])
        # 未填 VPC 且同名云主机在多个 VPC，需补充上下文。
        with self.assertRaises(server.ApiError) as ctx:
            resolve(text)
        self.assertIn("VPC", str(ctx.exception))
        # 工作负载只写集群、不写命名空间时也提示补充上下文。
        text2 = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤工作负载", "分发点"],
            [["p", "工作负载", "web (集群=prod)", "tun1"]])
        with self.assertRaises(server.ApiError) as ctx:
            resolve(text2)
        self.assertIn("命名空间", str(ctx.exception))
        # 集群 + 命名空间上下文完整时可以解析。
        text3 = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤工作负载", "分发点"],
            [["p", "工作负载", "web (集群=prod / 命名空间=default)", "tun1"]])
        payload = resolve(text3)[0]
        self.assertEqual(payload["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(payload["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])

    def test_import_worker_dry_run_handles_skip_ok_fail_and_tap_names(self):
        text = make_csv(
            ["策略名称", "采集点过滤子类型", "采集点过滤容器集群", "采集点过滤命名空间",
             "采集点过滤工作负载", "分发点", "网络位置"],
            [
                ["existing", "工作负载", "prod", "default", "web", "tun1", "云网络"],
                ["new1", "工作负载", "prod", "default", "web", "tun1", "waf"],
                ["bad-tunnel", "工作负载", "prod", "default", "web", "missing", "云网络"],
                ["bad-id", "工作负载", "prod", "default", "web", "ID:123", "云网络"],
            ])
        events = []
        with mock.patch.object(server, "_opt_npb_fetch_resources",
                               return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries",
                                  return_value=ENTRIES), \
                mock.patch.object(server, "_opt_npb_policies",
                                  return_value=[{"NAME": "existing"}]), \
                mock.patch.object(server, "_opt_npb_create") as create_mock, \
                mock.patch.object(server, "_opt_job_set",
                                  side_effect=lambda *a, **k: events.append(("set", k))), \
                mock.patch.object(server, "_opt_job_add",
                                  side_effect=lambda *a, **k: events.append(("add", a, k))):
            server._opt_npb_import_worker("jid", {"id": "e1"}, text,
                                          dry_run=True, delay=0)
        create_mock.assert_not_called()
        additions = [(e[1][1], e[1][2], e[1][3] if len(e[1]) > 3 else "")
                     for e in events if e[0] == "add"]
        self.assertEqual(len(additions), 4)
        self.assertEqual(additions[0], ("existing", "skip", "目标环境已存在同名策略，已跳过"))
        self.assertEqual(additions[1][0:2], ("new1", "ok"))
        self.assertEqual(additions[2][0:2], ("bad-tunnel", "fail"))
        self.assertIn("missing", additions[2][2])
        self.assertEqual(additions[3][0:2], ("bad-id", "fail"))
        self.assertIn("ID:123", additions[3][2])

    def test_upload_reader_decodes_excel_csv_encodings(self):
        with open(os.path.join(ROOT, "static", "ops-tools.js"),
                  encoding="utf-8") as fh:
            js = fh.read()
        self.assertIn("function decodeFileText", js)
        self.assertIn('new TextDecoder("gbk")', js)
        self.assertIn('new TextDecoder("utf-16le")', js)
        self.assertIn("readAsArrayBuffer(file)", js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
