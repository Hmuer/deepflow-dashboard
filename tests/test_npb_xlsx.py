"""NPB Excel workbook (Plan B: one .xlsx, one sheet per resource type) tests."""

import base64
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

if "DF_DATA_DIR" not in os.environ:
    _TMP = tempfile.mkdtemp(prefix="df-npb-xlsx-test-")
    os.environ["DF_DATA_DIR"] = _TMP
else:
    _TMP = None

import server  # noqa: E402


def tearDownModule():
    if _TMP:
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

TYPE_HEADERS = {
    "工作负载": ["策略名称", "容器集群", "命名空间", "工作负载", "对端类型",
                 "对端资源", "协议", "端口", "对端端口", "分发点", "流量标签"],
    "云主机": ["策略名称", "VPC", "云主机", "对端类型", "对端资源", "协议",
               "端口", "对端端口", "分发点", "流量标签"],
    "IP地址": ["策略名称", "IP", "对端类型", "对端资源", "协议", "端口",
               "对端端口", "分发点", "流量标签"],
    "子网": ["策略名称", "VPC", "子网", "对端类型", "对端资源", "协议", "端口",
             "对端端口", "分发点", "流量标签"],
    "容器服务": ["策略名称", "容器集群", "命名空间", "容器服务", "对端类型",
                 "对端资源", "协议", "端口", "对端端口", "分发点", "流量标签"],
    "容器POD": ["策略名称", "容器集群", "命名空间", "Pod", "对端类型",
                "对端资源", "协议", "端口", "对端端口", "分发点", "流量标签"],
}
ADV_HEADERS = ["策略名称", "流量方向", "流量处理", "状态", "采集器类型", "采集器",
               "采集器组", "Payload截断(字节)", "网络位置", "团队ID", "业务ID"]


def make_workbook(type_rows=None, adv_rows=None, prefill=False, entries=ENTRIES):
    return server._opt_npb_xlsx_build_workbook(
        env=None, entries=entries, type_rows=type_rows or {},
        adv_rows=adv_rows or [], prefill=prefill)


def row_for(sheet, **kw):
    base = {h: "" for h in TYPE_HEADERS[sheet]}
    base.update(kw)
    return base


def parse_records(data, tap_types=None):
    return server._opt_npb_xlsx_records(
        data, tap_types=tap_types if tap_types is not None else ENTRIES.get("tap_types"))


def sheet_xml(data, name):
    """Return parsed worksheet XML for sheet name using workbook rels."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        by_id = {}
        for r in rels:
            by_id[r.get("Id")] = r.get("Target")
        for s in wb.iter():
            if s.tag.endswith("}sheet") and s.get("name") == name:
                rid = None
                for k, v in s.attrib.items():
                    if k.endswith("}id"):
                        rid = v
                target = by_id[rid].lstrip("/")
                if not target.startswith("xl/"):
                    target = "xl/" + target
                return ET.fromstring(zf.read(target))
        raise AssertionError("sheet not found: %s" % name)


class NpbXlsxTemplateTests(unittest.TestCase):
    def test_sheet_order_headers_and_hidden_candidate(self):
        data = server._opt_npb_template_xlsx()
        self.assertTrue(data.startswith(b"PK\x03\x04"))
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            wb = ET.fromstring(zf.read("xl/workbook.xml"))
            sheets = [(s.get("name"), s.get("state")) for s in wb.iter()
                      if s.tag.endswith("}sheet")]
        self.assertEqual([x[0] for x in sheets], [
            "说明", "工作负载", "云主机", "IP地址", "子网", "容器服务", "容器POD",
            "高级设置", "示例", "候选项"])
        self.assertEqual(dict(sheets)["候选项"], "hidden")
        for name, headers in TYPE_HEADERS.items():
            rows = server._opt_npb_xlsx_parse_workbook(data)
            sheet = [s for s in rows if s["name"] == name][0]
            self.assertEqual(sheet["rows"][0][1], headers, name)
        parsed = server._opt_npb_xlsx_parse_workbook(data)
        adv = [s for s in parsed if s["name"] == "高级设置"][0]
        self.assertEqual(adv["rows"][0][1], ADV_HEADERS)

    def test_prefilled_rows_and_defaults(self):
        data = server._opt_npb_template_xlsx()
        parsed = server._opt_npb_xlsx_parse_workbook(data)
        wl = [s for s in parsed if s["name"] == "工作负载"][0]
        self.assertEqual(len(wl["rows"]), 1 + server._OPT_NPB_XLSX_PREFILL_ROWS)
        for row_num, cells in wl["rows"][1:]:
            self.assertEqual(cells[4], "不限")
            self.assertEqual(cells[10], "0")
            self.assertEqual(cells[0], "")
            self.assertEqual(cells[9], "")
        adv = [s for s in parsed if s["name"] == "高级设置"][0]
        row2 = adv["rows"][1][1]
        self.assertEqual(row2[1:6], ["双方向", "分发", "启用", "", ""])
        self.assertEqual(row2[8:11], ["云网络", "1", "1"])
        self.assertEqual(row2[6], "")
        self.assertEqual(row2[7], "")

    def test_validations_and_defined_names(self):
        env = {"id": "demo", "name": "Demo"}
        with mock.patch.object(server, "_opt_npb_fetch_resources",
                               return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries", return_value=ENTRIES):
            data = server._opt_npb_template_xlsx(env)
        root = sheet_xml(data, "工作负载")
        dvs = [el for el in root.iter() if el.tag.endswith("}dataValidation")]
        self.assertEqual(len(dvs), len(TYPE_HEADERS["工作负载"]))
        by_col = dict((d.get("sqref").split(":")[0][0], d) for d in dvs)
        self.assertEqual(by_col["B"].find("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}formula1").text,
                         "npb_clusters")
        self.assertEqual(by_col["E"].find("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}formula1").text,
                         '"不限,云主机,IP地址,子网,工作负载,容器服务,容器POD"')
        self.assertEqual(by_col["E"].get("errorStyle"), "stop")
        self.assertEqual(by_col["G"].get("errorStyle"), "warning")
        self.assertEqual(by_col["A"].get("type"), "none")
        self.assertTrue(by_col["A"].get("promptTitle"))
        self.assertTrue(by_col["A"].get("prompt"))
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            wb = ET.fromstring(zf.read("xl/workbook.xml"))
            dns = dict((d.get("name"), d.text) for d in wb.iter()
                       if d.tag.endswith("}definedName"))
            cand = ET.fromstring(zf.read("xl/worksheets/sheet10.xml"))
        self.assertIn("npb_clusters", dns)
        self.assertIn("'候选项'!$A$2:$A$", dns["npb_clusters"])
        self.assertIn("npb_collectors", dns)
        self.assertIn("npb_tap_types", dns)
        # 候选项为隐藏 Sheet，含所有列表头与值
        headers = [el.text for el in cand.iter() if el.tag.endswith("}t")]
        self.assertIn("集群", headers)
        self.assertIn("采集器组", headers)

    def test_env_aware_template_candidates(self):
        env = {"id": "demo", "name": "Demo 环境"}
        with mock.patch.object(server, "_opt_npb_fetch_resources",
                               return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries", return_value=ENTRIES):
            data = server._opt_npb_template_xlsx(env)
        parsed = server._opt_npb_xlsx_parse_workbook(data)
        cand = [s for s in parsed if s["name"] == "候选项"][0]
        flat = [c for _r, cells in cand["rows"] for c in cells]
        for expected in ("prod", "staging", "default", "web", "vpc1", "vm1",
                         "sub1", "web-svc", "web-0", "tun1", "agent1",
                         "group1", "waf"):
            self.assertIn(expected, flat)
        # 候选区间来自隐藏页，且资源列有下拉公式
        root = sheet_xml(data, "云主机")
        dvs = dict((d.get("sqref").split(":")[0][0], d) for d in root.iter()
                   if d.tag.endswith("}dataValidation"))
        self.assertEqual(dvs["B"].find("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}formula1").text,
                         "npb_vpcs")
        self.assertEqual(dvs["C"].find("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}formula1").text,
                         "npb_vms")
        # 说明里应提到环境与候选
        guide = [s for s in parsed if s["name"] == "说明"][0]
        text = "\n".join(c[0] for _r, c in guide["rows"])
        self.assertIn("Demo 环境", text)
        self.assertIn("资源候选", text)

    def test_static_template_without_env_only_static_lists(self):
        data = server._opt_npb_template_xlsx(None)
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            wb = ET.fromstring(zf.read("xl/workbook.xml"))
            dns = [d.get("name") for d in wb.iter() if d.tag.endswith("}definedName")]
        self.assertNotIn("npb_clusters", dns)
        self.assertIn("npb_collectors", dns)
        self.assertIn("npb_tap_types", dns)
        root = sheet_xml(data, "工作负载")
        dvs = dict((d.get("sqref").split(":")[0][0], d) for d in root.iter()
                   if d.tag.endswith("}dataValidation"))
        self.assertEqual(dvs["B"].get("type"), "none")
        self.assertTrue(dvs["B"].get("prompt"))

    def test_guide_and_example_sheets(self):
        data = server._opt_npb_template_xlsx()
        parsed = server._opt_npb_xlsx_parse_workbook(data)
        guide = [s for s in parsed if s["name"] == "说明"][0]
        gtext = "\n".join(c[0] for _r, c in guide["rows"])
        for phrase in ("按采集点过滤类型选择对应 Sheet", "高级设置", "对端资源",
                       "CSV 宽表", "500 行"):
            self.assertIn(phrase, gtext)
        example = [s for s in parsed if s["name"] == "示例"][0]
        etext = "\n".join(" ".join(c) for _r, c in example["rows"])
        for phrase in ("示例-工作负载分发", "示例-IP丢弃", "高级设置示例"):
            self.assertIn(phrase, etext)


class NpbXlsxImportTests(unittest.TestCase):
    def test_import_all_six_type_sheets(self):
        rows = {
            "工作负载": [row_for("工作负载", 策略名称="wl-1", 容器集群="prod",
                               命名空间="default", 工作负载="web", 对端类型="不限",
                               对端资源="", 协议="TCP", 端口="80", 对端端口="443",
                               分发点="tun1", 流量标签="1")],
            "云主机": [row_for("云主机", 策略名称="vm-1", VPC="vpc1", 云主机="vm1",
                              对端类型="不限", 协议="UDP", 端口="53", 分发点="tun1",
                              流量标签="2")],
            "IP地址": [row_for("IP地址", 策略名称="ip-1", IP="10.0.0.1; 10.0.0.2",
                             对端类型="不限", 分发点="tun1")],
            "子网": [row_for("子网", 策略名称="sub-1", VPC="vpc1", 子网="sub1",
                           对端类型="不限", 分发点="tun1")],
            "容器服务": [row_for("容器服务", 策略名称="svc-1", 容器集群="prod",
                              命名空间="default", 容器服务="web-svc",
                              对端类型="不限", 分发点="tun1")],
            "容器POD": [row_for("容器POD", 策略名称="pod-1", 容器集群="prod",
                              命名空间="default", Pod="web-0", 对端类型="不限",
                              分发点="tun1")],
        }
        records = parse_records(make_workbook(rows))
        ok = dict((r["name"], r["item"]) for r in records if r.get("item"))
        self.assertEqual(set(ok), {"wl-1", "vm-1", "ip-1", "sub-1", "svc-1", "pod-1"})
        self.assertEqual((ok["wl-1"]["SRC_TYPE"], ok["wl-1"]["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual((ok["vm-1"]["SRC_TYPE"], ok["vm-1"]["SRC_SUB_TYPE"]), (1, 11))
        self.assertEqual((ok["ip-1"]["SRC_TYPE"], ok["ip-1"]["SRC_SUB_TYPE"]), (2, 22))
        self.assertEqual(ok["ip-1"]["SRC_IP"], ["10.0.0.1", "10.0.0.2"])
        self.assertEqual((ok["sub-1"]["SRC_TYPE"], ok["sub-1"]["SRC_SUB_TYPE"]), (2, 21))
        self.assertEqual((ok["svc-1"]["SRC_TYPE"], ok["svc-1"]["SRC_SUB_TYPE"]), (3, 31))
        self.assertEqual((ok["pod-1"]["SRC_TYPE"], ok["pod-1"]["SRC_SUB_TYPE"]), (3, 33))
        self.assertEqual(ok["wl-1"]["PROTOCOL"], 6)
        self.assertEqual(ok["wl-1"]["DST_PORTS"], "443")
        self.assertEqual(ok["vm-1"]["PROTOCOL"], 17)
        self.assertEqual(ok["ip-1"]["VNI"], "0")
        for name in ("wl-1", "vm-1", "ip-1", "sub-1", "svc-1", "pod-1"):
            self.assertIn("工作表「", records[[r.get("name") for r in records].index(name)]["location"])

    def test_import_peer_types_and_contexts(self):
        rows = {
            "工作负载": [
                row_for("工作负载", 策略名称="peer-ip", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="IP地址",
                        对端资源="10.0.0.0/8; 10.1.1.1", 分发点="tun1"),
                row_for("工作负载", 策略名称="peer-svc", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="容器服务",
                        对端资源="web-svc (集群=prod / 命名空间=default)", 分发点="tun1"),
                row_for("工作负载", 策略名称="peer-pod", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="容器POD",
                        对端资源="web-0 (集群=prod / 命名空间=default)", 分发点="tun1"),
            ],
            "云主机": [
                row_for("云主机", 策略名称="peer-sub", VPC="vpc1", 云主机="vm1",
                        对端类型="子网", 对端资源="sub1 (VPC=vpc1 / 可用区=az1)",
                        分发点="tun1"),
            ],
            "子网": [
                row_for("子网", 策略名称="peer-vm", VPC="vpc1", 子网="sub1",
                        对端类型="云主机",
                        对端资源="vm2 (VPC=vpc1 / 可用区=az1); vm1 (VPC=vpc1 / 可用区=az1)",
                        分发点="tun1"),
            ],
        }
        records = parse_records(make_workbook(rows))
        by = dict((r["name"], r["item"]) for r in records if r.get("item"))
        self.assertEqual(len(by), 5)
        self.assertEqual(by["peer-ip"]["DST_IP"], ["10.0.0.0/8", "10.1.1.1"])
        self.assertEqual((by["peer-svc"]["DST_TYPE"], by["peer-svc"]["DST_SUB_TYPE"]), (3, 31))
        self.assertEqual(by["peer-pod"]["ref_names"]["DST_POD_ID"][0]["cluster"], "prod")
        self.assertEqual(by["peer-sub"]["ref_names"]["DST_VL2_ID"][0]["epc"], "vpc1")
        self.assertEqual(len(by["peer-vm"]["ref_names"]["DST_VM_ID"]), 2)
        self.assertEqual(by["peer-vm"]["ref_names"]["DST_VM_ID"][1]["az"], "az1")

    def test_advanced_settings_merge_and_defaults(self):
        rows = {
            "工作负载": [
                row_for("工作负载", 策略名称="adv-1", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="不限",
                        分发点="tun1", 流量标签="7"),
                row_for("工作负载", 策略名称="default-1", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="不限",
                        分发点="tun1"),
            ],
        }
        adv = [{
            "策略名称": "adv-1", "流量方向": "采集点→对端", "流量处理": "丢弃",
            "状态": "禁用", "采集器类型": "采集器组", "采集器": "",
            "采集器组": "group1; group2", "Payload截断(字节)": "100",
            "网络位置": "waf", "团队ID": "2", "业务ID": "3",
        }]
        records = parse_records(make_workbook(rows, adv))
        by = dict((r["name"], r["item"]) for r in records if r.get("item"))
        it = by["adv-1"]
        self.assertEqual(it["DIRECTION"], 2)
        self.assertEqual(it["DISTRIBUTE"], 0)
        self.assertEqual(it["STATE"], 0)
        self.assertEqual(it["VTAP_TYPE"], 2)
        self.assertEqual(it["ref_names"]["VTAP_GROUP_IDS"],
                         [{"name": "group1"}, {"name": "group2"}])
        resolved = server._opt_npb_resolve_policy(it, ENTRIES)
        self.assertEqual(resolved["VTAP_GROUP_IDS"], [95, 96])
        self.assertEqual(it["PAYLOAD_SLICE"], 100)
        self.assertEqual(it["TAP_TYPE"], 66)
        self.assertEqual(it["TEAM_ID"], 2)
        self.assertEqual(it["BUSINESS_ID"], 3)
        d = by["default-1"]
        self.assertEqual(d["DIRECTION"], 1)
        self.assertEqual(d["DISTRIBUTE"], 1)
        self.assertEqual(d["STATE"], 1)
        self.assertEqual(d["VNI"], "0")
        self.assertEqual(d["TAP_TYPE"], 3)
        self.assertEqual(d["TEAM_ID"], 1)

    def test_blank_and_prefilled_rows_are_skipped(self):
        default = server._opt_npb_xlsx_default_type_row()
        good = row_for("工作负载", 策略名称="only-row", 容器集群="prod",
                       命名空间="default", 工作负载="web", 对端类型="不限",
                       分发点="tun1")
        rows = {"工作负载": [dict(default), good, dict(default)]}
        records = parse_records(make_workbook(rows))
        self.assertEqual([r["name"] for r in records], ["only-row"])
        # 空工作簿 / 未填写模板应给出明确错误
        with self.assertRaises(server.ApiError) as ctx:
            parse_records(server._opt_npb_template_xlsx())
        self.assertIn("没有可导入的数据行", str(ctx.exception))

    def test_row_errors_include_sheet_and_excel_row(self):
        default = server._opt_npb_xlsx_default_type_row()
        rows = {
            "工作负载": [
                dict(default),
                row_for("工作负载", 策略名称="", 容器集群="prod", 命名空间="default",
                        工作负载="web", 对端类型="不限", 分发点="tun1"),
                row_for("工作负载", 策略名称="bad-tunnel", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="不限",
                        分发点=""),
                row_for("工作负载", 策略名称="bad-peer", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="计算资源",
                        对端资源="x", 分发点="tun1"),
                row_for("工作负载", 策略名称="peer-missing", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="云主机",
                        对端资源="", 分发点="tun1"),
                row_for("工作负载", 策略名称="res-without-type", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="不限",
                        对端资源="vm1", 分发点="tun1"),
            ],
        }
        records = parse_records(make_workbook(rows))
        errs = dict((r.get("location"), r.get("error")) for r in records if r.get("error"))
        self.assertEqual(len(errs), 5)
        self.assertIn("工作表「工作负载」第 3 行", errs)
        self.assertIn("策略名称不能为空", errs["工作表「工作负载」第 3 行"])
        self.assertIn("第 4 行", "\n".join(errs))
        self.assertIn("分发点不能为空", errs["工作表「工作负载」第 4 行"])
        self.assertIn("对端类型", errs["工作表「工作负载」第 5 行"])
        self.assertIn("对端过滤云主机", errs["工作表「工作负载」第 6 行"])
        self.assertIn("对端类型", errs["工作表「工作负载」第 7 行"])

    def test_duplicate_names_and_advanced_errors(self):
        rows = {
            "工作负载": [
                row_for("工作负载", 策略名称="same", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="不限",
                        分发点="tun1"),
                row_for("工作负载", 策略名称="same", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="不限",
                        分发点="tun1"),
                row_for("工作负载", 策略名称="good", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="不限",
                        分发点="tun1"),
            ],
            "云主机": [
                row_for("云主机", 策略名称="same", VPC="vpc1", 云主机="vm1",
                        对端类型="不限", 分发点="tun1"),
            ],
        }
        adv = [
            {"策略名称": "ghost", "状态": "禁用"},
            {"策略名称": "good", "状态": "禁用"},
        ]
        records = parse_records(make_workbook(rows, adv))
        valid = [r["name"] for r in records if r.get("item")]
        self.assertEqual(valid, ["same", "good"])
        errs = [r for r in records if r.get("error")]
        self.assertTrue(any("策略名称重复" in r["error"] for r in errs))
        self.assertTrue(any("未在任意类型 Sheet 中找到" in r["error"] for r in errs))

    def test_header_aliases_optional_columns_and_multi_values(self):
        rows = {"工作负载": [row_for(
            "工作负载", 策略名称="alias-1", 容器集群="prod", 命名空间="default",
            工作负载="web; web", 对端类型="IP", 对端资源="192.168.0.0/16",
            协议="", 端口="80,443", 对端端口="", 分发点="tun1", 流量标签="0")]}
        src = make_workbook(rows)
        # 把表头替换为别名，验证导入仍识别；并删除协议列验证可选列缺失仍可导入
        repl = {
            "策略名称": "名称", "容器集群": "集群",
            "工作负载": "采集点过滤工作负载", "对端类型": "对端过滤类型",
            "对端资源": "对端过滤资源", "协议": "协议",
        }
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(src)) as zin, \
                zipfile.ZipFile(buf, "w") as zout:
            for info in zin.infolist():
                content = zin.read(info.filename)
                if info.filename == "xl/worksheets/sheet2.xml":
                    text = content.decode("utf-8")
                    for old, new in repl.items():
                        text = text.replace(">%s<" % old, ">%s<" % new)
                    content = text.encode("utf-8")
                zout.writestr(info, content)
        records = parse_records(buf.getvalue())
        self.assertEqual(len(records), 1)
        it = records[0]["item"]
        self.assertEqual(it["NAME"], "alias-1")
        self.assertEqual(it["ref_names"]["SRC_POD_GROUP_ID"][0]["name"], "web")
        self.assertEqual(it["DST_IP"], ["192.168.0.0/16"])
        self.assertEqual(it["SRC_PORTS"], "80,443")
        self.assertIsNone(it.get("PROTOCOL"))

    def test_bad_headers_and_unknown_sheet_are_rejected(self):
        # unknown column
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_xlsx_parse_table(
                "工作负载", [(1, ["策略名称", "容器集群", "未知列"])],
                TYPE_HEADERS["工作负载"])
        self.assertIn("无法识别的列", str(ctx.exception))
        # duplicate mapped column
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_xlsx_parse_table(
                "工作负载", [(1, ["策略名称", "容器集群", "集群", "命名空间",
                                 "工作负载", "分发点"])], TYPE_HEADERS["工作负载"])
        self.assertIn("表头重复", str(ctx.exception))
        # missing header row
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_xlsx_parse_table(
                "工作负载", [(1, ["随便", "写点"]), (2, ["a", "b"])],
                TYPE_HEADERS["工作负载"])
        self.assertIn("未找到有效表头", str(ctx.exception))
        # unknown visible sheet with rows -> rename sheet in workbook.xml only
        src = make_workbook({"工作负载": [
            row_for("工作负载", 策略名称="x", 容器集群="prod", 命名空间="default",
                    工作负载="web", 对端类型="不限", 分发点="tun1")]})
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(src)) as zin, \
                zipfile.ZipFile(buf, "w") as zout:
            for info in zin.infolist():
                content = zin.read(info.filename)
                if info.filename == "xl/workbook.xml":
                    content = content.replace("工作负载".encode("utf-8"),
                                              "未知表".encode("utf-8"))
                zout.writestr(info, content)
        with self.assertRaises(server.ApiError) as ctx:
            parse_records(buf.getvalue())
        self.assertIn("无法识别的工作表", str(ctx.exception))

    def test_bad_files_macros_and_dtd_rejected(self):
        for label, payload in (("empty", b""), ("not-zip", b"hello"),
                               ("csv-as-xlsx", b"a,b\n1,2\n")):
            with self.subTest(label=label):
                with self.assertRaises(server.ApiError):
                    parse_records(payload)
        src = server._opt_npb_template_xlsx()
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(src)) as zin, \
                zipfile.ZipFile(buf, "w") as zout:
            for info in zin.infolist():
                zout.writestr(info, zin.read(info.filename))
            zout.writestr("xl/vbaProject.bin", b"macro")
        with self.assertRaises(server.ApiError) as ctx:
            parse_records(buf.getvalue())
        self.assertIn("宏", str(ctx.exception))
        buf2 = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(src)) as zin, \
                zipfile.ZipFile(buf2, "w") as zout:
            for info in zin.infolist():
                content = zin.read(info.filename)
                if info.filename == "xl/workbook.xml":
                    content = (b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
                               + content)
                zout.writestr(info, content)
        with self.assertRaises(server.ApiError) as ctx:
            parse_records(buf2.getvalue())
        self.assertIn("DTD", str(ctx.exception))

    def test_formula_cells_are_rejected(self):
        # 含公式（<f>）的单元格不允许按缓存值导入，避免误用公式结果。
        src = make_workbook({"IP地址": [
            row_for("IP地址", 策略名称="f-1", IP="10.0.0.1", 对端类型="不限",
                    分发点="tun1")]})
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(src)) as zin, \
                zipfile.ZipFile(buf, "w") as zout:
            for info in zin.infolist():
                content = zin.read(info.filename)
                if info.filename == "xl/worksheets/sheet4.xml":
                    text = content.decode("utf-8")
                    text = text.replace(
                        '<c r="A2" s="2" t="inlineStr"><is><t xml:space="preserve">f-1</t></is></c>',
                        '<c r="A2" s="2"><f>1+1</f><v>2</v></c>')
                    content = text.encode("utf-8")
                zout.writestr(info, content)
        with self.assertRaises(server.ApiError) as ctx:
            parse_records(buf.getvalue())
        self.assertIn("公式", str(ctx.exception))
        self.assertIn("IP地址", str(ctx.exception))


class NpbXlsxExportTests(unittest.TestCase):
    def _items(self):
        rows = {
            "工作负载": [
                row_for("工作负载", 策略名称="exp-wl", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="工作负载",
                        对端资源="web (集群=staging / 命名空间=prod)", 协议="TCP",
                        端口="80", 对端端口="8080", 分发点="tun1", 流量标签="5"),
            ],
            "云主机": [
                row_for("云主机", 策略名称="exp-vm", VPC="vpc1", 云主机="vm1",
                        对端类型="云主机",
                        对端资源="vm2 (VPC=vpc1 / 可用区=az1)", 对端端口="443",
                        分发点="tun2", 流量标签="6"),
            ],
        }
        adv = [{
            "策略名称": "exp-wl", "流量方向": "采集点→对端", "流量处理": "丢弃",
            "状态": "禁用", "采集器类型": "采集器组", "采集器": "",
            "采集器组": "group1", "Payload截断(字节)": "128",
            "网络位置": "waf", "团队ID": "2", "业务ID": "3",
        }]
        records = parse_records(make_workbook(rows, adv))
        return [r["item"] for r in records if r.get("item")]

    def test_export_groups_by_type_and_roundtrips(self):
        items = self._items()
        env = {"id": "demo", "name": "Demo"}
        with mock.patch.object(server, "_opt_npb_export",
                               return_value=(items, [], ENTRIES)):
            data = server._opt_npb_export_xlsx(env)
        parsed = server._opt_npb_xlsx_parse_workbook(data)
        by_name = dict((s["name"], s) for s in parsed)
        self.assertEqual([r[1][0] for r in by_name["工作负载"]["rows"][1:]],
                         ["exp-wl"])
        self.assertEqual([r[1][0] for r in by_name["云主机"]["rows"][1:]],
                         ["exp-vm"])
        wl_row = by_name["工作负载"]["rows"][1][1]
        self.assertEqual(wl_row[4:6], [
            "工作负载", "web (集群=staging / 命名空间=prod)"])
        vm_row = by_name["云主机"]["rows"][1][1]
        self.assertEqual(vm_row[3:5], ["云主机", "vm2 (VPC=vpc1 / 可用区=az1)"])
        adv = by_name["高级设置"]["rows"][1][1]
        self.assertEqual(adv[0], "exp-wl")
        self.assertEqual(adv[1:9], ["采集点→对端", "丢弃", "禁用", "采集器组", "",
                                   "group1", "128", "waf"])
        # 导出结果可再次解析并解析为 payload
        items2 = [r["item"] for r in parse_records(data)]
        self.assertEqual(len(items2), 2)
        payloads = dict((it["NAME"], server._opt_npb_resolve_policy(it, ENTRIES))
                        for it in items2)
        self.assertEqual(payloads["exp-wl"]["DST_POD_GROUP_ID"], [32])
        self.assertEqual(payloads["exp-wl"]["DIRECTION"], 2)
        self.assertEqual(payloads["exp-wl"]["DISTRIBUTE"], 0)
        self.assertEqual(payloads["exp-wl"]["STATE"], 0)
        self.assertEqual(payloads["exp-wl"]["VTAP_TYPE"], 2)
        self.assertEqual(payloads["exp-wl"]["VTAP_GROUP_IDS"], [95])
        self.assertEqual(payloads["exp-wl"]["PAYLOAD_SLICE"], 128)
        self.assertEqual(payloads["exp-wl"]["TAP_TYPE"], 66)
        self.assertEqual(payloads["exp-wl"]["TEAM_ID"], 2)
        self.assertEqual(payloads["exp-wl"]["BUSINESS_ID"], 3)
        self.assertEqual(payloads["exp-wl"]["DST_PORTS"], "8080")
        self.assertEqual(payloads["exp-vm"]["DST_VM_ID"], [42])
        self.assertEqual(payloads["exp-vm"]["DST_EPC_ID"], 51)

    def test_export_unknown_source_type_raises(self):
        item = {"NAME": "bad", "ref_names": {"NPB_TUNNEL_ID": {"name": "tun1"}}}
        with mock.patch.object(server, "_opt_npb_export",
                               return_value=([item], [], ENTRIES)):
            with self.assertRaises(server.ApiError) as ctx:
                server._opt_npb_export_xlsx({"id": "demo"})
        self.assertIn("不能导出为 Excel", str(ctx.exception))


class NpbXlsxWorkerTests(unittest.TestCase):
    def _fake_jobs(self):
        events = {}

        def set_job(jid, **kw):
            events.setdefault(jid, {}).update(kw)

        def add_job(jid, name, status, msg, action=""):
            events.setdefault(jid, {}).setdefault("items", []).append(
                (name, status, msg))

        return events, set_job, add_job

    def test_worker_xlsx_dry_run_reports_skip_ok_fail_with_sheet_row(self):
        rows = {
            "工作负载": [
                row_for("工作负载", 策略名称="existing", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="不限",
                        分发点="tun1"),
                row_for("工作负载", 策略名称="new-1", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="不限",
                        分发点="tun1"),
                row_for("工作负载", 策略名称="missing-tunnel", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="不限",
                        分发点="missing"),
                row_for("工作负载", 策略名称="", 容器集群="prod",
                        命名空间="default", 工作负载="web", 对端类型="不限",
                        分发点="tun1"),
            ],
        }
        data = make_workbook(rows)
        events, set_job, add_job = self._fake_jobs()
        with mock.patch.object(server, "_opt_npb_fetch_resources",
                               return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries", return_value=ENTRIES), \
                mock.patch.object(server, "_opt_npb_policies",
                                  return_value=[{"NAME": "existing"}]), \
                mock.patch.object(server, "_opt_npb_create") as create_mock, \
                mock.patch.object(server, "_opt_job_set", side_effect=set_job), \
                mock.patch.object(server, "_opt_job_add", side_effect=add_job):
            server._opt_npb_import_worker("jid", {"id": "e1"}, data,
                                          dry_run=True, delay=0)
        create_mock.assert_not_called()
        self.assertEqual(events["jid"]["meta"]["format"], "xlsx")
        self.assertEqual(events["jid"]["total"], 4)
        got = dict((n, (s, m)) for n, s, m in events["jid"]["items"])
        self.assertEqual(got["existing"][0], "skip")
        self.assertEqual(got["new-1"][0], "ok")
        self.assertEqual(got["missing-tunnel"][0], "fail")
        self.assertIn("工作表「工作负载」第 4 行", got["missing-tunnel"][1])
        self.assertEqual(got["未命名策略"][0], "fail")
        self.assertIn("工作表「工作负载」第 5 行", got["未命名策略"][1])
        self.assertIn("策略名称不能为空", got["未命名策略"][1])

    def test_worker_xlsx_create_path(self):
        rows = {"IP地址": [row_for("IP地址", 策略名称="new-ip",
                                   IP="10.1.2.3/32", 对端类型="不限",
                                   分发点="tun1")]}
        data = make_workbook(rows)
        events, set_job, add_job = self._fake_jobs()
        with mock.patch.object(server, "_opt_npb_fetch_resources",
                               return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries", return_value=ENTRIES), \
                mock.patch.object(server, "_opt_npb_policies", return_value=[]), \
                mock.patch.object(server, "_opt_npb_create") as create_mock, \
                mock.patch.object(server, "_opt_job_set", side_effect=set_job), \
                mock.patch.object(server, "_opt_job_add", side_effect=add_job):
            server._opt_npb_import_worker("jid", {"id": "e1"}, data,
                                          dry_run=False, delay=0)
        create_mock.assert_called_once()
        payload = create_mock.call_args[0][1]
        self.assertEqual(payload["NAME"], "new-ip")
        self.assertEqual(payload["SRC_IP"], ["10.1.2.3/32"])
        self.assertEqual(events["jid"]["items"][0][1], "ok")


class NpbXlsxRouteTests(unittest.TestCase):
    def setUp(self):
        self.store = {
            "envs": [{"id": "demo", "name": "Demo", "host": "demo.example",
                      "scheme": "https", "port": ""}],
            "active": "demo",
        }
        self._p = mock.patch.object(server, "STORE", self.store)
        self._p.start()
        self.addCleanup(self._p.stop)

    def _get(self, path):
        sent = []

        def fake_send(code, data, ctype="application/json; charset=utf-8",
                      extra_headers=None):
            sent.append((code, data, ctype, extra_headers or {}))

        handler = server.Handler.__new__(server.Handler)
        handler.path = path
        with mock.patch.object(server.Handler, "_auth_user", return_value="admin"), \
                mock.patch.object(server.Handler, "_send", side_effect=fake_send):
            handler.do_GET()
        return sent

    def _post(self, body, path="/api/ops-tools/npb/import"):
        sent = []

        def fake_send(code, data, ctype="application/json; charset=utf-8",
                      extra_headers=None):
            sent.append((code, data, ctype, extra_headers or {}))

        handler = server.Handler.__new__(server.Handler)
        handler.path = path
        with mock.patch.object(server.Handler, "_auth_user", return_value="admin"), \
                mock.patch.object(server.Handler, "_json_body", return_value=body), \
                mock.patch.object(server.Handler, "_send", side_effect=fake_send):
            handler.do_POST()
        return sent

    def test_template_route_defaults_to_csv_and_supports_xlsx(self):
        sent = self._get("/api/ops-tools/npb/template")
        self.assertEqual(sent[0][0], 200)
        self.assertEqual(sent[0][2], "text/csv; charset=utf-8")
        self.assertEqual(sent[0][3]["Content-Disposition"],
                         'attachment; filename="npb-policies-template.csv"')
        sent = self._get("/api/ops-tools/npb/template?format=xlsx")
        self.assertEqual(sent[0][0], 200)
        self.assertEqual(sent[0][2], server._OPT_NPB_XLSX_MIME)
        self.assertTrue(sent[0][1].startswith(b"PK\x03\x04"))
        self.assertEqual(sent[0][3]["Content-Disposition"],
                         'attachment; filename="npb-policies-template.xlsx"')
        sent = self._get("/api/ops-tools/npb/template?format=xlsx&env=ghost")
        self.assertEqual(sent[0][0], 400)

    def test_export_route_defaults_to_csv_and_supports_xlsx(self):
        with mock.patch.object(server, "_opt_npb_export_csv",
                               return_value="a,b\n1,2\n"):
            sent = self._get("/api/ops-tools/npb/export?env=demo")
        self.assertEqual(sent[0][0], 200)
        self.assertEqual(sent[0][2], "text/csv; charset=utf-8")
        self.assertIn("npb-policies-demo-", sent[0][3]["Content-Disposition"])
        with mock.patch.object(server, "_opt_npb_export_xlsx",
                               return_value=b"PK\x03\x04abc"):
            sent = self._get("/api/ops-tools/npb/export?env=demo&format=xlsx")
        self.assertEqual(sent[0][0], 200)
        self.assertEqual(sent[0][2], server._OPT_NPB_XLSX_MIME)
        self.assertIn(".xlsx", sent[0][3]["Content-Disposition"])
        # 显式传入不存在的环境时不能回退到第一个环境
        sent = self._get("/api/ops-tools/npb/export?env=ghost")
        self.assertEqual(sent[0][0], 400)
        self.assertIn("环境不存在", json.loads(sent[0][1])["error"])

    def test_import_route_accepts_xlsx_base64_and_csv(self):
        data = make_workbook({"IP地址": [
            row_for("IP地址", 策略名称="r-1", IP="10.0.0.1", 对端类型="不限",
                    分发点="tun1")]})
        captured = {}

        def fake_start(kind, env, title, fn, dry_run=False):
            captured["kind"] = kind
            captured["dry_run"] = dry_run
            fn("jid")
            return {"id": "jid", "kind": kind}

        with mock.patch.object(server, "_opt_npb_import_worker") as worker, \
                mock.patch.object(server, "_opt_job_start",
                                  side_effect=fake_start):
            sent = self._post({
                "env": "demo",
                "data_base64": base64.b64encode(data).decode("ascii"),
                "file_name": "npb.xlsx", "dry_run": True,
                "delay_seconds": 0,
            })
        self.assertEqual(sent[0][0], 200)
        worker.assert_called_once()
        args = worker.call_args[0]
        self.assertEqual(args[0], "jid")
        self.assertEqual(args[1]["id"], "demo")
        self.assertIsInstance(args[2], bytes)
        self.assertTrue(args[2].startswith(b"PK\x03\x04"))
        self.assertEqual(captured["dry_run"], True)
        # CSV 仍走文本路径
        with mock.patch.object(server, "_opt_npb_import_worker") as worker2, \
                mock.patch.object(server, "_opt_job_start",
                                  side_effect=fake_start):
            sent = self._post({"env": "demo", "data": "a,b\n1,2\n",
                               "dry_run": True, "delay_seconds": 0})
        self.assertEqual(sent[0][0], 200)
        self.assertIsInstance(worker2.call_args[0][2], str)
        # 显式传入不存在的环境时不能回退到第一个环境
        with mock.patch.object(server, "_opt_job_start") as js:
            sent = self._post({"env": "ghost", "data": "a,b\n1,2\n"})
        self.assertEqual(sent[0][0], 400)
        self.assertIn("环境不存在", json.loads(sent[0][1])["error"])
        js.assert_not_called()

    def test_import_route_rejects_bad_xlsx_inputs(self):
        cases = [
            ({"env": "demo", "data_base64": "not-base64!!"}, "无效"),
            ({"env": "demo", "data_base64": base64.b64encode(b"hello").decode()},
             "不是有效的 .xlsx"),
            ({"env": "demo", "data_base64": base64.b64encode(b"PK\x03\x04x").decode(),
              "file_name": "a.xlsm"}, "不支持 .xls"),
            ({"env": "demo", "data_base64": base64.b64encode(b"PK\x03\x04x").decode(),
              "file_name": "a.xls"}, "不支持 .xls"),
        ]
        for body, expected in cases:
            with self.subTest(body=body):
                with mock.patch.object(server, "_opt_job_start") as js:
                    sent = self._post(body)
                self.assertEqual(sent[0][0], 400)
                payload = json.loads(sent[0][1])
                self.assertIn(expected, payload["error"])
                js.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
