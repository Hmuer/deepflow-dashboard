"""NPB simplified Excel workbook (one .xlsx, one sheet per resource type) tests."""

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
    "工作负载": ["策略名称", "容器集群", "命名空间", "工作负载", "协议", "端口",
                 "分发点", "流量标签"],
    "云主机": ["策略名称", "VPC", "云主机", "协议", "端口", "分发点", "流量标签"],
    "IP地址": ["策略名称", "IP", "协议", "端口", "分发点", "流量标签"],
    "子网": ["策略名称", "VPC", "子网", "协议", "端口", "分发点", "流量标签"],
    "容器服务": ["策略名称", "容器集群", "命名空间", "容器服务", "协议", "端口",
                 "分发点", "流量标签"],
    "容器POD": ["策略名称", "容器集群", "命名空间", "Pod", "协议", "端口",
                "分发点", "流量标签"],
}
SHEETS = ["说明", "工作负载", "云主机", "IP地址", "子网", "容器服务", "容器POD",
          "示例", "候选项"]
CAND_HEADERS = ["集群", "命名空间", "工作负载", "VPC", "云主机", "子网",
                "容器服务", "Pod", "分发点"]


def make_workbook(type_rows=None, entries=None):
    return server._opt_npb_xlsx_build_workbook(
        env=None, entries=entries if entries is not None else ENTRIES,
        type_rows=type_rows or {})


def row_for(sheet, **kw):
    base = dict((h, "") for h in TYPE_HEADERS[sheet])
    base.update(kw)
    return base


def parse_records(data, tap_types=None):
    return server._opt_npb_xlsx_records(
        data, tap_types=tap_types if tap_types is not None else ENTRIES.get("tap_types"))


def sheet_xml(data, name):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        by_id = dict((r.get("Id"), r.get("Target")) for r in rels)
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


def sheet_names(data):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        return [(s.get("name"), s.get("state")) for s in wb.iter()
                if s.tag.endswith("}sheet")]


class NpbXlsxTemplateTests(unittest.TestCase):
    def test_sheet_order_headers_and_hidden_candidate(self):
        data = server._opt_npb_template_xlsx()
        self.assertTrue(data.startswith(b"PK\x03\x04"))
        self.assertEqual([x[0] for x in sheet_names(data)], SHEETS)
        self.assertEqual(dict(sheet_names(data))["候选项"], "hidden")
        parsed = server._opt_npb_xlsx_parse_workbook(data)
        by = dict((s["name"], s) for s in parsed)
        for name, headers in TYPE_HEADERS.items():
            self.assertEqual(by[name]["rows"][0][1], headers, name)
        self.assertEqual(by["候选项"]["rows"][0][1], CAND_HEADERS)
        for absent in ("高级设置", "对端类型", "对端资源", "对端端口"):
            self.assertNotIn(absent, [h for h in TYPE_HEADERS["工作负载"]])
        self.assertNotIn("高级设置", [x[0] for x in sheet_names(data)])

    def test_type_sheets_start_blank_without_prefill(self):
        data = server._opt_npb_template_xlsx()
        parsed = server._opt_npb_xlsx_parse_workbook(data)
        by = dict((s["name"], s) for s in parsed)
        for name, headers in TYPE_HEADERS.items():
            rows = by[name]["rows"]
            # 类型 Sheet 只有表头，第 2 行起为空；不再预填 流量标签=0。
            self.assertEqual(len(rows), 1, name)
            self.assertEqual(rows[0][1], headers)
        example = by["示例"]["rows"]
        self.assertEqual(len(example), 8)  # 表头 + 6 示例 + 1 说明行
        self.assertIn("不支持对端过滤与高级设置", example[-1][1][2])
        guide = "\n".join(c[0] for _r, c in by["说明"]["rows"])
        self.assertIn("从第 2 行开始填写", guide)
        self.assertIn("流量标签留空=0", guide)
        self.assertNotIn("前 100 行", guide)
        self.assertNotIn("预填", guide)

    def test_static_and_env_validations(self):
        data = server._opt_npb_template_xlsx()
        root = sheet_xml(data, "工作负载")
        dvs = dict((d.get("sqref").split(":")[0][0], d) for d in root.iter()
                   if d.tag.endswith("}dataValidation"))
        self.assertEqual(len(dvs), len(TYPE_HEADERS["工作负载"]))
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        self.assertEqual(dvs["E"].find(ns + "formula1").text,
                         '"TCP,UDP,ICMP,GRE,ESP,AH,ICMPv6,SCTP,IPv6,非IP,任意"')
        self.assertEqual(dvs["E"].get("errorStyle"), "warning")
        self.assertEqual(dvs["A"].get("type"), "none")
        self.assertTrue(dvs["A"].get("promptTitle"))
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            wb = ET.fromstring(zf.read("xl/workbook.xml"))
            dns = [d.get("name") for d in wb.iter()
                   if d.tag.endswith("}definedName")]
            cand = ET.fromstring(zf.read("xl/worksheets/sheet9.xml"))
        # 静态模板无环境资源候选，只有协议固定下拉，无命名区域。
        self.assertEqual(dns, [])
        spar = server._opt_npb_xlsx_parse_workbook(data)
        sc = [x for x in spar if x["name"] == "候选项"][0]
        self.assertEqual(sc["rows"][0][1], CAND_HEADERS)
        self.assertEqual(len(sc["rows"]), 1)  # 静态模板无环境资源候选，仅表头

        env = {"id": "demo", "name": "Demo 环境"}
        with mock.patch.object(server, "_opt_npb_fetch_resources",
                               return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries", return_value=ENTRIES):
            edata = server._opt_npb_template_xlsx(env)
        with zipfile.ZipFile(io.BytesIO(edata)) as zf:
            wb = ET.fromstring(zf.read("xl/workbook.xml"))
            dns = dict((d.get("name"), d.text) for d in wb.iter()
                       if d.tag.endswith("}definedName"))
            cand = ET.fromstring(zf.read("xl/worksheets/sheet9.xml"))
        self.assertEqual(sorted(dns), sorted([
            "npb_clusters", "npb_namespaces", "npb_workloads", "npb_vpcs",
            "npb_vms", "npb_subnets", "npb_services", "npb_pods", "npb_tunnels"]))
        self.assertNotIn("npb_collectors", dns)
        self.assertNotIn("npb_tap_types", dns)
        flat = [t.text for t in cand.iter() if t.tag.endswith("}t")]
        for expected in ("prod", "default", "web", "vpc1", "vm1", "sub1",
                         "web-svc", "web-0", "tun1"):
            self.assertIn(expected, flat)
        root = sheet_xml(edata, "工作负载")
        dvs = dict((d.get("sqref").split(":")[0][0], d) for d in root.iter()
                   if d.tag.endswith("}dataValidation"))
        self.assertEqual(dvs["B"].find(ns + "formula1").text, "npb_clusters")
        self.assertEqual(dvs["G"].find(ns + "formula1").text, "npb_tunnels")
        parsed = server._opt_npb_xlsx_parse_workbook(edata)
        guide = [s for s in parsed if s["name"] == "说明"][0]
        text = "\n".join(c[0] for _r, c in guide["rows"])
        self.assertIn("Demo 环境", text)
        self.assertIn("不支持对端过滤", text)
        self.assertIn("高级设置", text)

    def test_guide_and_example_content(self):
        data = server._opt_npb_template_xlsx()
        parsed = server._opt_npb_xlsx_parse_workbook(data)
        by = dict((s["name"], s) for s in parsed)
        gtext = "\n".join(c[0] for _r, c in by["说明"]["rows"])
        for phrase in ("批量创建", "不支持对端过滤", "没有「高级设置」", "默认值",
                       "CSV 38 列", "500 行", "旧版 0.404"):
            self.assertIn(phrase, gtext)
        etext = "\n".join(" ".join(c) for _r, c in by["示例"]["rows"])
        for phrase in ("示例-工作负载分发", "示例-IP分发", "不支持对端过滤与高级设置"):
            self.assertIn(phrase, etext)
        for absent in ("示例-IP丢弃", "高级设置示例", "对端类型", "对端资源"):
            self.assertNotIn(absent, etext)


class NpbXlsxImportTests(unittest.TestCase):
    def test_import_all_six_type_sheets_and_defaults(self):
        rows = {
            "工作负载": [row_for("工作负载", 策略名称="wl-1", 容器集群="prod",
                               命名空间="default", 工作负载="web", 协议="TCP",
                               端口="80", 分发点="tun1", 流量标签="1")],
            "云主机": [row_for("云主机", 策略名称="vm-1", VPC="vpc1", 云主机="vm1",
                              协议="UDP", 端口="53", 分发点="tun1", 流量标签="2")],
            "IP地址": [row_for("IP地址", 策略名称="ip-1", IP="10.0.0.1; 10.0.0.2",
                             分发点="tun1")],
            "子网": [row_for("子网", 策略名称="sub-1", VPC="vpc1", 子网="sub1",
                           分发点="tun1")],
            "容器服务": [row_for("容器服务", 策略名称="svc-1", 容器集群="prod",
                              命名空间="default", 容器服务="web-svc",
                              分发点="tun1")],
            "容器POD": [row_for("容器POD", 策略名称="pod-1", 容器集群="prod",
                              命名空间="default", Pod="web-0", 分发点="tun1")],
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
        self.assertEqual(ok["vm-1"]["PROTOCOL"], 17)
        self.assertEqual(ok["wl-1"]["VNI"], "1")
        for name in ok:
            it = ok[name]
            # 批量创建不写对端、方向/处理/状态/采集器/网络位置等使用默认值。
            self.assertIsNone(it.get("DST_TYPE"))
            self.assertIsNone(it.get("DST_SUB_TYPE"))
            self.assertEqual(it["DIRECTION"], 1)
            self.assertEqual(it["DISTRIBUTE"], 1)
            self.assertEqual(it["STATE"], 1)
            self.assertEqual(it["VTAP_TYPE"], 1)
            self.assertEqual(it["TAP_TYPE"], 3)
            self.assertEqual(it["TEAM_ID"], 1)
            self.assertEqual(it["BUSINESS_ID"], 1)
            self.assertIsNone(it.get("PAYLOAD_SLICE"))
            rec = [r for r in records if r.get("name") == name][0]
            self.assertIn("工作表「", rec["location"])

    def test_multi_values_and_contexts(self):
        rows = {
            "工作负载": [row_for("工作负载", 策略名称="wl-multi",
                                容器集群="prod", 命名空间="default",
                                工作负载="web; web", 端口="80,443",
                                分发点="tun1", 流量标签="7")],
            "IP地址": [row_for("IP地址", 策略名称="ip-multi",
                              IP="192.168.0.0/16; 10.0.0.1", 分发点="tun1")],
        }
        records = parse_records(make_workbook(rows))
        by = dict((r["name"], r["item"]) for r in records if r.get("item"))
        self.assertEqual(len(by["wl-multi"]["ref_names"]["SRC_POD_GROUP_ID"]), 2)
        self.assertEqual(by["wl-multi"]["SRC_PORTS"], "80,443")
        self.assertEqual(by["wl-multi"]["ref_names"]["NPB_TUNNEL_ID"],
                         {"name": "tun1"})
        self.assertEqual(by["ip-multi"]["SRC_IP"], ["192.168.0.0/16", "10.0.0.1"])

    def test_blank_and_default_only_rows_are_skipped(self):
        default = row_for("工作负载", 流量标签="0")
        good = row_for("工作负载", 策略名称="only-row", 容器集群="prod",
                       命名空间="default", 工作负载="web", 分发点="tun1")
        rows = {"工作负载": [dict(default), good, dict(default)]}
        records = parse_records(make_workbook(rows))
        self.assertEqual([r["name"] for r in records], ["only-row"])
        self.assertEqual(records[0]["location"], "工作表「工作负载」第 3 行")
        with self.assertRaises(server.ApiError) as ctx:
            parse_records(server._opt_npb_template_xlsx())
        self.assertIn("没有可导入的数据行", str(ctx.exception))

    def test_row_errors_include_sheet_and_excel_row(self):
        default = row_for("工作负载", 流量标签="0")
        rows = {
            "工作负载": [
                dict(default),
                row_for("工作负载", 策略名称="", 容器集群="prod", 命名空间="default",
                        工作负载="web", 分发点="tun1"),
                row_for("工作负载", 策略名称="bad-tunnel", 容器集群="prod",
                        命名空间="default", 工作负载="web", 分发点=""),
                row_for("工作负载", 策略名称="missing-cluster", 容器集群="",
                        命名空间="", 工作负载="web", 分发点="tun1"),
            ],
            "云主机": [
                row_for("云主机", 策略名称="vm-no-vpc", VPC="", 云主机="vm1",
                        分发点="tun1"),
            ],
            "子网": [
                row_for("子网", 策略名称="sub-no-res", VPC="vpc1",
                        子网="", 分发点="tun1"),
            ],
        }
        records = parse_records(make_workbook(rows))
        errs = dict((r.get("location"), r.get("error")) for r in records if r.get("error"))
        self.assertEqual(len(errs), 5)
        self.assertIn("策略名称不能为空", errs["工作表「工作负载」第 3 行"])
        self.assertIn("分发点不能为空", errs["工作表「工作负载」第 4 行"])
        self.assertIn("容器集群", errs["工作表「工作负载」第 5 行"])
        self.assertIn("VPC", errs["工作表「云主机」第 2 行"])
        self.assertIn("子网", errs["工作表「子网」第 2 行"])

    def test_duplicate_names_rejected(self):
        rows = {
            "工作负载": [
                row_for("工作负载", 策略名称="same", 容器集群="prod",
                        命名空间="default", 工作负载="web", 分发点="tun1"),
                row_for("工作负载", 策略名称="same", 容器集群="prod",
                        命名空间="default", 工作负载="web", 分发点="tun1"),
            ],
            "云主机": [
                row_for("云主机", 策略名称="same", VPC="vpc1", 云主机="vm1",
                        分发点="tun1"),
            ],
        }
        records = parse_records(make_workbook(rows))
        valid = [r["name"] for r in records if r.get("item")]
        errs = [r for r in records if r.get("error")]
        self.assertEqual(valid, ["same"])
        self.assertEqual(len(errs), 2)
        self.assertTrue(all("策略名称重复" in r["error"] for r in errs))

    def test_header_aliases_and_reordered_columns(self):
        rows = {"工作负载": [row_for(
            "工作负载", 策略名称="alias-1", 容器集群="prod", 命名空间="default",
            工作负载="web", 协议="", 端口="80,443", 分发点="tun1", 流量标签="0")]}
        src = make_workbook(rows)
        repl = {"策略名称": "名称", "容器集群": "集群",
                "工作负载": "采集点过滤工作负载"}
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
        self.assertEqual(it["SRC_PORTS"], "80,443")
        self.assertIsNone(it.get("PROTOCOL"))

    def test_old_peer_columns_and_advanced_sheet_rejected(self):
        src = make_workbook({"工作负载": [
            row_for("工作负载", 策略名称="old", 容器集群="prod", 命名空间="default",
                    工作负载="web", 协议="TCP", 端口="80", 分发点="tun1",
                    流量标签="0")]})
        # 把协议/端口/分发点表头替换为旧对端列，模拟 0.404 模板
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(src)) as zin, \
                zipfile.ZipFile(buf, "w") as zout:
            for info in zin.infolist():
                content = zin.read(info.filename)
                if info.filename == "xl/worksheets/sheet2.xml":
                    text = content.decode("utf-8")
                    text = text.replace(">协议<", ">对端类型<")
                    text = text.replace(">端口<", ">对端资源<")
                    text = text.replace(">分发点<", ">对端端口<")
                    content = text.encode("utf-8")
                zout.writestr(info, content)
        with self.assertRaises(server.ApiError) as ctx:
            parse_records(buf.getvalue())
        self.assertIn("对端", str(ctx.exception))
        self.assertIn("不支持对端过滤", str(ctx.exception))

        # 把 示例 sheet 改名为 高级设置，模拟 0.404 高级设置 Sheet
        buf2 = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(src)) as zin, \
                zipfile.ZipFile(buf2, "w") as zout:
            for info in zin.infolist():
                content = zin.read(info.filename)
                if info.filename == "xl/workbook.xml":
                    content = content.replace("示例".encode("utf-8"),
                                              "高级设置".encode("utf-8"))
                zout.writestr(info, content)
        with self.assertRaises(server.ApiError) as ctx:
            parse_records(buf2.getvalue())
        self.assertIn("高级设置", str(ctx.exception))

    def test_bad_headers_unknown_sheet_and_missing_header(self):
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_xlsx_parse_table(
                "工作负载", [(1, ["策略名称", "容器集群", "未知列"])],
                TYPE_HEADERS["工作负载"])
        self.assertIn("无法识别的列", str(ctx.exception))
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_xlsx_parse_table(
                "工作负载", [(1, ["策略名称", "容器集群", "集群", "命名空间",
                                 "工作负载", "分发点"])], TYPE_HEADERS["工作负载"])
        self.assertIn("表头重复", str(ctx.exception))
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_xlsx_parse_table(
                "工作负载", [(1, ["随便", "写点"]), (2, ["a", "b"])],
                TYPE_HEADERS["工作负载"])
        self.assertIn("未找到有效表头", str(ctx.exception))
        src = make_workbook({"工作负载": [
            row_for("工作负载", 策略名称="x", 容器集群="prod", 命名空间="default",
                    工作负载="web", 分发点="tun1")]})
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

    def test_formula_cells_rejected(self):
        src = make_workbook({"IP地址": [
            row_for("IP地址", 策略名称="f-1", IP="10.0.0.1", 分发点="tun1")]})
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


class NpbXlsxExportTests(unittest.TestCase):
    def _items(self):
        rows = {
            "工作负载": [row_for("工作负载", 策略名称="exp-wl", 容器集群="prod",
                                命名空间="default", 工作负载="web", 协议="TCP",
                                端口="80", 分发点="tun1", 流量标签="5")],
            "云主机": [row_for("云主机", 策略名称="exp-vm", VPC="vpc1", 云主机="vm1",
                              分发点="tun2", 流量标签="6")],
        }
        items = [r["item"] for r in parse_records(make_workbook(rows)) if r.get("item")]
        # 人为加上对端与高级字段，验证 Excel 导出会丢弃（仅基础字段）
        for it in items:
            if it["NAME"] == "exp-wl":
                it["DIRECTION"] = 2
                it["DISTRIBUTE"] = 0
                it["STATE"] = 0
                it["VTAP_TYPE"] = 2
                it["PAYLOAD_SLICE"] = 128
                it["ref_names"]["DST_POD_GROUP_ID"] = [
                    {"name": "web", "cluster": "protocol", "namespace": "default"}]
                it["ref_names"]["VTAP_GROUP_IDS"] = [{"name": "group1"}]
        return items

    def test_export_base_fields_only_and_reimport_defaults(self):
        items = self._items()
        with mock.patch.object(server, "_opt_npb_export",
                               return_value=(items, [], ENTRIES)):
            data = server._opt_npb_export_xlsx({"id": "demo", "name": "Demo"})
        parsed = server._opt_npb_xlsx_parse_workbook(data)
        by = dict((s["name"], s) for s in parsed)
        self.assertEqual([r[1][0] for r in by["工作负载"]["rows"][1:]], ["exp-wl"])
        self.assertEqual([r[1][0] for r in by["云主机"]["rows"][1:]], ["exp-vm"])
        wl_row = by["工作负载"]["rows"][1][1]
        self.assertEqual(wl_row, ["exp-wl", "prod", "default", "web", "TCP", "80",
                                  "tun1", "5"])
        vm_row = by["云主机"]["rows"][1][1]
        self.assertEqual(vm_row, ["exp-vm", "vpc1", "vm1", "", "", "tun2", "6"])
        self.assertNotIn("高级设置", [s for s, _st in sheet_names(data)])
        guide = "\n".join(c[0] for _r, c in by["说明"]["rows"])
        self.assertIn("基础字段", guide)
        self.assertIn("仅包含基础字段", guide)
        self.assertIn("导出当前环境策略（CSV）", guide)
        self.assertIn("不含对端过滤", guide)
        # 再导入只恢复基础字段，其余为默认值
        recs = parse_records(data)
        by2 = dict((r["name"], r["item"]) for r in recs if r.get("item"))
        self.assertIsNone(by2["exp-wl"].get("DST_TYPE"))
        self.assertEqual(by2["exp-wl"]["DIRECTION"], 1)
        self.assertEqual(by2["exp-wl"]["DISTRIBUTE"], 1)
        self.assertEqual(by2["exp-wl"]["STATE"], 1)
        self.assertEqual(by2["exp-wl"]["VTAP_TYPE"], 1)
        self.assertIsNone(by2["exp-wl"].get("PAYLOAD_SLICE"))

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

    def test_worker_xlsx_dry_run_skip_ok_fail_with_sheet_row(self):
        rows = {
            "工作负载": [
                row_for("工作负载", 策略名称="existing", 容器集群="prod",
                        命名空间="default", 工作负载="web", 分发点="tun1"),
                row_for("工作负载", 策略名称="new-1", 容器集群="prod",
                        命名空间="default", 工作负载="web", 分发点="tun1"),
                row_for("工作负载", 策略名称="missing-tunnel", 容器集群="prod",
                        命名空间="default", 工作负载="web", 分发点="missing"),
                row_for("工作负载", 策略名称="", 容器集群="prod",
                        命名空间="default", 工作负载="web", 分发点="tun1"),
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

    def test_worker_xlsx_create_path_defaults(self):
        rows = {"IP地址": [row_for("IP地址", 策略名称="new-ip",
                                   IP="10.1.2.3/32", 分发点="tun1")]}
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
        self.assertEqual(payload["DIRECTION"], 1)
        self.assertEqual(payload["DISTRIBUTE"], 1)
        self.assertEqual(payload["STATE"], 1)
        self.assertIsNone(payload.get("DST_TYPE"))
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

    def test_export_route_defaults_to_csv_and_xlsx_is_base_only(self):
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
        sent = self._get("/api/ops-tools/npb/export?env=ghost")
        self.assertEqual(sent[0][0], 400)
        self.assertIn("环境不存在", json.loads(sent[0][1])["error"])

    def test_import_route_accepts_xlsx_base64_and_csv(self):
        data = make_workbook({"IP地址": [
            row_for("IP地址", 策略名称="r-1", IP="10.0.0.1", 分发点="tun1")]})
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
        with mock.patch.object(server, "_opt_npb_import_worker") as worker2, \
                mock.patch.object(server, "_opt_job_start",
                                  side_effect=fake_start):
            sent = self._post({"env": "demo", "data": "a,b\n1,2\n",
                               "dry_run": True, "delay_seconds": 0})
        self.assertEqual(sent[0][0], 200)
        self.assertIsInstance(worker2.call_args[0][2], str)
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


class NpbXlsxCsvCompatTests(unittest.TestCase):
    def test_csv_template_and_peer_import_still_supported(self):
        csv_text = server._opt_npb_template_csv()
        self.assertIn("对端过滤类型", csv_text)
        self.assertIn("流量处理", csv_text)
        text = (
            "策略名称,采集点过滤子类型,采集点过滤容器集群,采集点过滤命名空间,"
            "采集点过滤工作负载,对端过滤子类型,对端过滤IP,分发点,流量处理,状态\n"
            "csv-peer,工作负载,prod,default,web,IP地址,10.0.0.0/8,tun1,丢弃,禁用\n"
        )
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(fmt, "csv")
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual(it["NAME"], "csv-peer")
        self.assertEqual(it["DISTRIBUTE"], 0)
        self.assertEqual(it["STATE"], 0)
        self.assertEqual(it["DST_IP"], ["10.0.0.0/8"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
