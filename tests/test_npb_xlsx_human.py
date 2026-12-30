"""Black-box acceptance tests for Plan B NPB Excel (.xlsx) template/import/export.

Stdlib only: the generated workbooks are inspected with zipfile + ElementTree
(independent of server internals), and mutated with a tiny inline-xlsx writer so
that import/error scenarios can be exercised without third-party libraries.
CSV compatibility is smoke-checked here and fully covered by the existing CSV
test modules.
"""

import base64
import csv
import http.client
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
import xml.etree.ElementTree as ET
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-npb-xlsx-human-test-")
os.environ["DF_DATA_DIR"] = _TMP

import server  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


# Plan B workbook contract: exact type-sheet headers (sheet name implies the
# collector-filter resource type, so no source type/sub-type columns).
TYPE_SHEET_HEADERS = {
    "工作负载": (
        "策略名称", "容器集群", "命名空间", "工作负载", "对端类型",
        "对端资源", "协议", "端口", "对端端口", "分发点", "流量标签",
    ),
    "云主机": (
        "策略名称", "VPC", "云主机", "对端类型", "对端资源", "协议",
        "端口", "对端端口", "分发点", "流量标签",
    ),
    "IP地址": (
        "策略名称", "IP", "对端类型", "对端资源", "协议", "端口",
        "对端端口", "分发点", "流量标签",
    ),
    "子网": (
        "策略名称", "VPC", "子网", "对端类型", "对端资源", "协议",
        "端口", "对端端口", "分发点", "流量标签",
    ),
    "容器服务": (
        "策略名称", "容器集群", "命名空间", "容器服务", "对端类型",
        "对端资源", "协议", "端口", "对端端口", "分发点", "流量标签",
    ),
    "容器POD": (
        "策略名称", "容器集群", "命名空间", "Pod", "对端类型",
        "对端资源", "协议", "端口", "对端端口", "分发点", "流量标签",
    ),
}
TYPE_SHEETS = tuple(TYPE_SHEET_HEADERS.keys())
ADVANCED_SHEET = "高级设置"
ADVANCED_HEADERS = (
    "策略名称", "流量方向", "流量处理", "状态", "采集器类型", "采集器",
    "采集器组", "Payload截断(字节)", "网络位置", "团队ID", "业务ID",
)
REQUIRED_VISIBLE_SHEETS = TYPE_SHEETS + (ADVANCED_SHEET, "示例", "说明")

# 0.404 baseline accepted values/defaults from the CSV contract.
DEFAULT_DIRECTION = "双方向"
DEFAULT_ACTION = "分发"
DEFAULT_STATE = "启用"
DEFAULT_COLLECTOR_TYPE = "采集器"
DEFAULT_COLLECTOR = "全部"
DEFAULT_NETWORK_LOCATION = "云网络"
DEFAULT_TEAM_ID = "1"
DEFAULT_BUSINESS_ID = "1"
DEFAULT_PEER_TYPE = "不限"
DEFAULT_VNI = "0"

# Resource inventory used for env template/export/import tests.
ENTRIES = {
    "pod_clusters": [{"id": 11, "name": "prod"}, {"id": 12, "name": "prod2"}],
    "pod_namespaces": [
        {"id": 21, "name": "default", "cluster": "prod"},
        {"id": 23, "name": "ns2", "cluster": "prod"},
        {"id": 22, "name": "default", "cluster": "prod2"},
    ],
    "pod_groups": [
        {"id": 31, "name": "web", "cluster": "prod", "namespace": "default"},
        {"id": 33, "name": "web", "cluster": "prod", "namespace": "ns2"},
        {"id": 32, "name": "web", "cluster": "prod2", "namespace": "default"},
    ],
    "pod_services": [
        {"id": 35, "name": "svc1", "cluster": "prod", "namespace": "default"},
        {"id": 36, "name": "svc1", "cluster": "prod2", "namespace": "default"},
    ],
    "pods": [
        {"id": 37, "name": "pod1", "cluster": "prod", "namespace": "default"},
        {"id": 38, "name": "pod1", "cluster": "prod2", "namespace": "default"},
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
    "tunnels": [{"id": 81, "name": "tun1"}],
    "vtaps": [{"id": 91, "name": "agent1"}, {"id": 92, "name": "agent2"}],
    "vtap_groups": [{"id": 95, "name": "group1"}, {"id": 96, "name": "group2"}],
    "tap_types": [{"id": 3, "name": "云网络"}, {"id": 7, "name": "测试网络位置"}],
}
FAKE_ENV = {"id": "e1", "name": "测试环境"}


# ---------------------------------------------------------------------------
# Independent stdlib XLSX reader / mutator
# ---------------------------------------------------------------------------

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


def _q(ns, tag):
    return "{%s}%s" % (ns, tag)


def _col_to_num(col):
    n = 0
    for ch in col:
        if "A" <= ch <= "Z":
            n = n * 26 + (ord(ch) - 64)
    return n


def _num_to_col(n):
    s = ""
    while n:
        n, rem = divmod(n - 1, 26)
        s = chr(65 + rem) + s
    return s


def _split_ref(ref):
    m = re.match(r"^([A-Z]+)(\d+)$", ref or "")
    if not m:
        return None, None
    return int(m.group(2)), _col_to_num(m.group(1))


def _tokens(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(x).strip() for x in value if str(x).strip()]
    return [x for x in re.split(r"[;；,，\s]+", str(value)) if x]


def _parse_shared_strings(zf):
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    out = []
    for si in root.findall(_q(MAIN_NS, "si")):
        out.append("".join(t.text or "" for t in si.iter(_q(MAIN_NS, "t"))))
    return out


def _parse_workbook_sheets(zf):
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    rel_map = {}
    for rel in rels.findall(_q(PKG_REL_NS, "Relationship")):
        rel_map[rel.attrib.get("Id", "")] = rel.attrib.get("Target", "")
    sheets = []
    for sh in wb.findall(_q(MAIN_NS, "sheets") + "/" + _q(MAIN_NS, "sheet")):
        rid = sh.attrib.get(_q(REL_NS, "id"))
        target = rel_map.get(rid, "").lstrip("/")
        if target and not target.startswith("xl/"):
            target = "xl/" + target
        sheets.append({
            "name": sh.attrib.get("name", ""),
            "state": sh.attrib.get("state", "visible"),
            "rid": rid,
            "path": target,
        })
    defined = {}
    dn = wb.find(_q(MAIN_NS, "definedNames"))
    if dn is not None:
        for item in dn.findall(_q(MAIN_NS, "definedName")):
            defined[item.attrib.get("name", "")] = item.text or ""
    return sheets, defined


def _parse_sheet_xml(xml_bytes, shared):
    root = ET.fromstring(xml_bytes)
    cells = {}
    formulas = []
    max_row = 0
    max_col = 0
    for row_el in root.findall(
            ".//" + _q(MAIN_NS, "sheetData") + "/" + _q(MAIN_NS, "row")):
        row_num = int(row_el.attrib.get("r") or 0)
        fallback_col = 0
        for c in row_el.findall(_q(MAIN_NS, "c")):
            r, col = _split_ref(c.attrib.get("r", ""))
            if r is None:
                r, col = row_num, fallback_col + 1
            fallback_col = col
            t = c.attrib.get("t", "n")
            v_el = c.find(_q(MAIN_NS, "v"))
            f_el = c.find(_q(MAIN_NS, "f"))
            is_el = c.find(_q(MAIN_NS, "is"))
            if t == "s":
                value = None
                if v_el is not None and v_el.text is not None:
                    try:
                        value = shared[int(v_el.text)]
                    except Exception:
                        value = None
            elif t == "inlineStr":
                value = "".join(t_el.text or ""
                                for t_el in c.iter(_q(MAIN_NS, "t")))
            elif t == "b":
                value = "1" if (v_el is not None and v_el.text == "1") else "0"
            else:
                value = v_el.text if v_el is not None else ""
            cells[(r, col)] = value
            if f_el is not None:
                formulas.append({
                    "row": r, "col": col, "formula": f_el.text or "",
                    "value": value,
                })
            max_row = max(max_row, r)
            max_col = max(max_col, col)
    validations = []
    dv_root = root.find(_q(MAIN_NS, "dataValidations"))
    if dv_root is not None:
        for dv in dv_root.findall(_q(MAIN_NS, "dataValidation")):
            f1 = dv.find(_q(MAIN_NS, "formula1"))
            f2 = dv.find(_q(MAIN_NS, "formula2"))
            item = dict(dv.attrib)
            item["formula1"] = f1.text if f1 is not None else ""
            item["formula2"] = f2.text if f2 is not None else ""
            validations.append(item)
    return {
        "cells": cells,
        "formulas": formulas,
        "validations": validations,
        "max_row": max_row,
        "max_col": max_col,
    }


def read_xlsx(data):
    """Parse an xlsx byte string into plain Python structures."""
    if not isinstance(data, (bytes, bytearray)):
        raise AssertionError("xlsx data must be bytes, got %r" % type(data))
    zf = zipfile.ZipFile(io.BytesIO(bytes(data)))
    names = set(zf.namelist())
    shared = _parse_shared_strings(zf)
    sheets_meta, defined = _parse_workbook_sheets(zf)
    sheets = []
    for meta in sheets_meta:
        parsed = (_parse_sheet_xml(zf.read(meta["path"]), shared)
                  if meta["path"] in names else {
                      "cells": {}, "formulas": [], "validations": [],
                      "max_row": 0, "max_col": 0,
                  })
        info = dict(meta)
        info.update(parsed)
        sheets.append(info)
    return {
        "zip": zf,
        "names": names,
        "shared": shared,
        "sheets": sheets,
        "defined": defined,
        "content_types": zf.read("[Content_Types].xml").decode("utf-8", "replace"),
    }


def sheet_by_name(wb, name):
    for sh in wb["sheets"]:
        if sh["name"] == name:
            return sh
    raise AssertionError("sheet %r not found; sheets=%r"
                         % (name, [s["name"] for s in wb["sheets"]]))


def sheet_cell(sheet, row, col):
    return sheet["cells"].get((row, col), "")


def sheet_table(sheet, header_row=1):
    """Return (headers, [(row_number, {header: value}), ...])."""
    max_col = sheet["max_col"]
    headers = [sheet_cell(sheet, header_row, c)
               for c in range(1, max_col + 1)]
    rows = []
    for r in range(header_row + 1, sheet["max_row"] + 1):
        vals = {headers[c - 1]: sheet_cell(sheet, r, c)
                for c in range(1, len(headers) + 1)}
        if any(str(v).strip() for v in vals.values()):
            rows.append((r, vals))
    return headers, rows


def row_map(sheet, header_row=1, row=None):
    headers = [sheet_cell(sheet, header_row, c)
               for c in range(1, sheet["max_col"] + 1)]
    if row is None:
        row = header_row + 1
    return {headers[c - 1]: sheet_cell(sheet, row, c)
            for c in range(1, len(headers) + 1)}


def _update_sheet_xml(xml_bytes, updates):
    """Apply {(row, col): value} updates to a worksheet XML.

    String cells are written as inlineStr, so sharedStrings does not need to be
    touched.  A value of None removes the cell.
    """
    root = ET.fromstring(xml_bytes)
    sd = root.find(_q(MAIN_NS, "sheetData"))
    if sd is None:
        sd = ET.SubElement(root, _q(MAIN_NS, "sheetData"))
    row_map = {}
    for row in sd.findall(_q(MAIN_NS, "row")):
        try:
            row_map[int(row.attrib.get("r") or 0)] = row
        except Exception:
            pass

    def get_row(r):
        if r in row_map:
            return row_map[r]
        row = ET.SubElement(sd, _q(MAIN_NS, "row"))
        row.set("r", str(r))
        row_map[r] = row
        return row

    for (r, c), value in updates.items():
        row = get_row(r)
        ref = "%s%d" % (_num_to_col(c), r)
        old = None
        for cc in row.findall(_q(MAIN_NS, "c")):
            if cc.attrib.get("r") == ref:
                old = cc
                break
        if old is not None:
            row.remove(old)
        if value is None:
            continue
        cc = ET.SubElement(row, _q(MAIN_NS, "c"))
        cc.set("r", ref)
        if isinstance(value, dict) and "formula" in value:
            if value.get("ctype"):
                cc.set("t", str(value["ctype"]))
            f_el = ET.SubElement(cc, _q(MAIN_NS, "f"))
            f_el.text = str(value.get("formula") or "")
            cached = value.get("cached")
            if cached is not None:
                v_el = ET.SubElement(cc, _q(MAIN_NS, "v"))
                v_el.text = str(cached)
        elif isinstance(value, bool):
            cc.set("t", "b")
            v = ET.SubElement(cc, _q(MAIN_NS, "v"))
            v.text = "1" if value else "0"
        elif isinstance(value, (int, float)):
            v = ET.SubElement(cc, _q(MAIN_NS, "v"))
            v.text = str(value)
        else:
            cc.set("t", "inlineStr")
            is_el = ET.SubElement(cc, _q(MAIN_NS, "is"))
            t_el = ET.SubElement(is_el, _q(MAIN_NS, "t"))
            t_el.text = str(value)
    rows = list(sd.findall(_q(MAIN_NS, "row")))
    rows.sort(key=lambda x: int(x.attrib.get("r") or 0))
    for row in rows:
        sd.remove(row)
        sd.append(row)
    # Python 3.6 的 ElementTree.tostring 不支持 xml_declaration 参数；无声明也是合法 XML。
    return ET.tostring(root, encoding="utf-8")


def mutate_xlsx(data, sheet_updates=None, add_entries=None,
                remove_entries=None, replace_entries=None):
    """Return a copy of xlsx bytes with sheet cells / zip entries modified."""
    zin = zipfile.ZipFile(io.BytesIO(bytes(data)))
    info = read_xlsx(data)
    name_to_path = {s["name"]: s["path"] for s in info["sheets"]}
    path_updates = {}
    for name, updates in (sheet_updates or {}).items():
        if name not in name_to_path:
            raise AssertionError("sheet %r not in workbook %r"
                                 % (name, [s["name"] for s in info["sheets"]]))
        path_updates.setdefault(name_to_path[name], {}).update(updates)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if remove_entries and item.filename in remove_entries:
                continue
            if replace_entries and item.filename in replace_entries:
                payload = replace_entries[item.filename]
                if isinstance(payload, str):
                    payload = payload.encode("utf-8")
            else:
                payload = zin.read(item.filename)
            if item.filename in path_updates:
                payload = _update_sheet_xml(payload, path_updates[item.filename])
            zout.writestr(item, payload)
        for name, payload in (add_entries or {}).items():
            if isinstance(payload, str):
                payload = payload.encode("utf-8")
            zout.writestr(name, payload)
    return out.getvalue()


def build_policy_workbook(type_rows=None, adv_rows=None, template=None,
                          adv_start_row=2, type_start_row=2):
    """Build a test workbook from the template, writing row dicts by header.

    Cell values may be strings, None (clear prefilled default) or a dict
    {"formula": "...", "cached": "..."} to inject an Excel formula cell.
    """
    template = template or server._opt_npb_template_xlsx()
    wb = read_xlsx(template)
    updates = {}

    def add_rows(sheet_name, rows, start_row):
        sh = sheet_by_name(wb, sheet_name)
        headers = [sheet_cell(sh, 1, c)
                   for c in range(1, sh["max_col"] + 1)]
        col_of = {h: i + 1 for i, h in enumerate(headers)}
        for idx, values in enumerate(rows or []):
            row_num = start_row + idx
            for header, value in values.items():
                if header not in col_of:
                    raise AssertionError(
                        "unknown header %r for sheet %r (headers=%r)"
                        % (header, sheet_name, headers))
                updates.setdefault(sheet_name, {})[
                    (row_num, col_of[header])] = value

    for sheet_name, rows in (type_rows or {}).items():
        add_rows(sheet_name, rows, type_start_row)
    add_rows(ADVANCED_SHEET, adv_rows or [], adv_start_row)
    return mutate_xlsx(template, updates)


def put_rows(data, sheet_name, rows):
    """Write policy rows by header name into a sheet (rows = 1-based Excel rows
    starting at 2).  Unspecified headers keep existing template defaults."""
    wb = read_xlsx(data)
    sheet = sheet_by_name(wb, sheet_name)
    headers = [sheet_cell(sheet, 1, c)
               for c in range(1, sheet["max_col"] + 1)]
    col_of = {h: i + 1 for i, h in enumerate(headers)}
    updates = {}
    for idx, values in enumerate(rows):
        row_num = 2 + idx
        for header, value in values.items():
            if header not in col_of:
                raise AssertionError("unknown header %r for sheet %r (headers=%r)"
                                     % (header, sheet_name, headers))
            updates[(row_num, col_of[header])] = value
    return mutate_xlsx(data, {sheet_name: updates})


def xlsx_b64(data):
    return base64.b64encode(bytes(data)).decode("ascii")


def parse_sqref(sqref):
    """Return [(r1, c1, r2, c2), ...] for a worksheet sqref value."""
    out = []
    for part in str(sqref or "").split():
        m = re.match(r"^([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?$", part.strip())
        if not m:
            continue
        c1 = _col_to_num(m.group(1))
        r1 = int(m.group(2))
        c2 = _col_to_num(m.group(3) or m.group(1))
        r2 = int(m.group(4) or m.group(2))
        out.append((r1, c1, r2, c2))
    return out


def validation_covers(dv, row, col):
    for r1, c1, r2, c2 in parse_sqref(dv.get("sqref")):
        if r1 <= row <= r2 and c1 <= col <= c2:
            return True
    return False


def resolve_validation_values(wb, formula1):
    """Resolve an Excel list validation formula1 to its string values."""
    f = str(formula1 or "").strip()
    if not f:
        return []
    if f.startswith("="):
        f = f[1:].strip()
    if len(f) >= 2 and f[0] == '"' and f[-1] == '"':
        inner = f[1:-1]
        return [x.replace('""', '"').strip()
                for x in inner.split(",") if x.strip()]
    if f in wb["defined"]:
        return resolve_validation_values(wb, wb["defined"][f])
    m = re.match(r"^(?:'([^']+)'|([^!]+))!(.+)$", f)
    if not m:
        return []
    sheet_name = (m.group(1) or m.group(2)).strip()
    try:
        sheet = sheet_by_name(wb, sheet_name)
    except AssertionError:
        return []
    values = []
    for part in m.group(3).split(","):
        part = part.strip()
        m2 = re.match(
            r"^\$?([A-Z]+)\$?(\d+)(?::\$?([A-Z]+)\$?(\d+))?$", part)
        if m2:
            c1 = _col_to_num(m2.group(1))
            r1 = int(m2.group(2))
            c2 = _col_to_num(m2.group(3) or m2.group(1))
            r2 = int(m2.group(4) or m2.group(2))
        else:
            m3 = re.match(r"^\$?([A-Z]+):\$?([A-Z]+)$", part)
            if not m3:
                continue
            c1, c2 = _col_to_num(m3.group(1)), _col_to_num(m3.group(2))
            r1, r2 = 1, max(1, sheet["max_row"])
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                val = str(sheet_cell(sheet, r, c)).strip()
                if val:
                    values.append(val)
    return values


def column_of(sheet, header):
    headers = [sheet_cell(sheet, 1, c)
               for c in range(1, sheet["max_col"] + 1)]
    try:
        return headers.index(header) + 1
    except ValueError:
        raise AssertionError("header %r not found; headers=%r"
                             % (header, headers))


def validation_for_column(wb, sheet_name, header, row=2):
    sheet = sheet_by_name(wb, sheet_name)
    col = column_of(sheet, header)
    found = [dv for dv in sheet["validations"]
             if validation_covers(dv, row, col)]
    if not found:
        raise AssertionError(
            "no data validation for %s!%s (col %d, row %d); validations=%r"
            % (sheet_name, header, col, row,
               [(dv.get("sqref"), dv.get("formula1"))
                for dv in sheet["validations"]]))
    return found[0]


def manual_input_allowed(dv):
    """Data validation should offer a dropdown yet still allow typed values."""
    if str(dv.get("showDropDown", "")).strip().lower() in ("1", "true"):
        return False
    allow_blank = str(dv.get("allowBlank", "")).strip().lower()
    if allow_blank not in ("1", "true"):
        return False
    show_err = str(dv.get("showErrorMessage", "")).strip().lower()
    err_style = str(dv.get("errorStyle", "stop")).strip().lower()
    if show_err in ("1", "true") and err_style not in ("warning", "information"):
        return False
    return True


def dropdown_visible_and_blank_allowed(dv):
    """Dropdown arrow must be visible (OOXML showDropDown=1 actually hides it)."""
    if str(dv.get("showDropDown", "")).strip().lower() in ("1", "true"):
        return False
    return str(dv.get("allowBlank", "")).strip().lower() in ("1", "true")


def hidden_candidate_cells(wb):
    vals = []
    for sh in wb["sheets"]:
        if sh["state"] != "visible":
            vals.extend(str(v).strip() for v in sh["cells"].values()
                        if str(v).strip())
    return vals


# ---------------------------------------------------------------------------
# Base class with server helpers
# ---------------------------------------------------------------------------

class NpbXlsxHumanTestCase(unittest.TestCase):
    def _mock_env_resources(self):
        """Patch the resource fetch/entry helpers used by xlsx template/export."""
        return mock.patch.multiple(
            server,
            _opt_npb_fetch_resources=mock.Mock(return_value=({}, [])),
            _opt_npb_entries=mock.Mock(return_value=ENTRIES),
        )

    def _template_xlsx(self, env=None):
        return server._opt_npb_template_xlsx(env)

    def _env_template_xlsx(self):
        with mock.patch.object(server, "_npb_data", return_value=[]), \
                mock.patch.object(server, "_opt_npb_fetch_resources",
                                  return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries",
                                  return_value=ENTRIES):
            return server._opt_npb_template_xlsx(FAKE_ENV)

    def _export_xlsx(self, policies, entries=None):
        entries = entries or ENTRIES

        def fake_npb_data(env, path=None, *args, **kwargs):
            if path and "npb-policies" in str(path):
                return policies
            return []

        with mock.patch.object(server, "_npb_data", side_effect=fake_npb_data), \
                mock.patch.object(server, "_opt_npb_fetch_resources",
                                  return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries",
                                  return_value=entries):
            return server._opt_npb_export_xlsx(FAKE_ENV)

    def _records(self, data, entries=None):
        entries = entries or ENTRIES
        return server._opt_npb_xlsx_records(
            bytes(data), tap_types=entries.get("tap_types"))

    def _records_split(self, data, entries=None):
        recs = self._records(data, entries)
        return ([r for r in recs if not r.get("error")],
                [r for r in recs if r.get("error")])

    def _parse_error(self, data, entries=None, contains=None):
        with self.assertRaises(server.ApiError) as ctx:
            self._records(data, entries)
        message = str(ctx.exception)
        if contains is not None:
            self.assertIn(contains, message)
        return message

    def _assert_all_agents(self, payload):
        self.assertIn(payload.get("VTAP_TYPE"), (1, "1", None))
        ids = _tokens(payload.get("VTAP_IDS"))
        self.assertTrue(ids == [] or set(ids) <= {"-1"}, ids)
        groups = _tokens(payload.get("VTAP_GROUP_IDS"))
        self.assertTrue(groups == [] or set(groups) <= {"-1"}, groups)

    def _assert_peer_empty(self, payload):
        for key in ("DST_TYPE", "DST_SUB_TYPE", "DST_EPC_ID",
                    "DST_POD_CLUSTER_ID", "DST_POD_NAMESPACE_ID"):
            self.assertIn(payload.get(key), (None, "", 0, "0"), key)
        for key in ("DST_IP", "DST_VM_ID", "DST_VL2_ID", "DST_POD_GROUP_ID",
                    "DST_POD_SERVICE_ID", "DST_POD_ID", "DST_POD_GROUP_NAME",
                    "DST_POD_SERVICE_NAME"):
            self.assertEqual(_tokens(payload.get(key)), [], key)


class NpbXlsxCsvCompatSmokeTests(NpbXlsxHumanTestCase):
    def test_csv_template_still_38_collector_filter_columns(self):
        text = server._opt_npb_template_csv()
        self.assertTrue(text.startswith("\ufeff"))
        lines = [ln for ln in text.lstrip("\ufeff").splitlines()
                 if ln.strip() and not ln.startswith("#")]
        header = next(csv.reader([lines[0]]))
        self.assertEqual(len(header), 38)
        self.assertEqual(header[:4], ["策略名称", "采集点过滤类型",
                                      "采集点过滤子类型", "采集点过滤IP"])
        self.assertEqual(header[-4:], ["状态", "网络位置", "团队ID", "业务ID"])
        self.assertNotIn("本端类型", header)
        self.assertNotIn("对端类型", header)

    def test_old_42_column_and_four_column_csv_still_import(self):
        old_headers = (
            "策略名称", "源类型", "目的类型", "源子类型", "目的子类型",
            "协议", "源端口", "目的端口", "源IP", "目的IP", "源VPC",
            "目的VPC", "源云主机", "目的云主机", "源子网", "目的子网",
            "源容器集群", "目的容器集群", "源命名空间", "目的命名空间",
            "源工作负载", "目的工作负载", "源工作负载名称",
            "目的工作负载名称", "源服务", "目的服务", "源服务名称",
            "目的服务名称", "源Pod", "目的Pod", "采集器", "采集器组",
            "采集器类型", "分发开关", "负载切片", "分发点", "团队ID",
            "方向", "TAP类型", "业务ID", "流量标签", "状态",
        )
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(old_headers)
        w.writerow(["旧42列", "3", "", "32", "", "6", "80", "", "", "",
                    "", "", "", "", "", "", "prod", "", "default", "",
                    "web", "", "旧名", "", "", "", "", "", "", "", "agent1",
                    "", "1", "1", "", "tun1", "1", "1", "3", "1", "9", "1"])
        fmt, items = server._opt_npb_import_payloads("\ufeff" + buf.getvalue())
        self.assertEqual(fmt, "csv")
        payload = server._opt_npb_resolve_policy(items[0], ENTRIES)
        self.assertEqual((payload["SRC_TYPE"], payload["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(payload["SRC_POD_GROUP_NAME"], ["web"])

        legacy = ("\ufeff名称,采集点过滤规则,分发点,流量标签\n"
                  "旧策略,\"端口：80 集群：prod 工作负载：web(default)\","
                  "tun1,9\n")
        fmt, items = server._opt_npb_import_payloads(legacy)
        self.assertEqual(fmt, "legacy")
        payload = server._opt_npb_csv_payload(items[0], ENTRIES)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(str(payload["VNI"]), "9")


class NpbXlsxTemplateTests(NpbXlsxHumanTestCase):
    def _assert_shell(self, data):
        self.assertIsInstance(data, (bytes, bytearray))
        self.assertTrue(bytes(data).startswith(b"PK\x03\x04"),
                        "xlsx must start with ZIP local header")
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(bytes(data))))
        wb = read_xlsx(data)
        for required in ("[Content_Types].xml", "_rels/.rels",
                         "xl/workbook.xml", "xl/_rels/workbook.xml.rels"):
            self.assertIn(required, wb["names"])
        for name in wb["names"]:
            if name.endswith(".xml") or name.endswith(".rels"):
                ET.fromstring(wb["zip"].read(name))
        self.assertFalse(any("vba" in n.lower() for n in wb["names"]),
                         "template must not carry macros")
        self.assertNotIn("macroenabled", wb["content_types"].lower())
        for sh in wb["sheets"]:
            self.assertIn(sh["path"], wb["names"],
                          "sheet target missing: %s" % sh["path"])
        visible = [s["name"] for s in wb["sheets"] if s["state"] == "visible"]
        hidden = [s["name"] for s in wb["sheets"] if s["state"] != "visible"]
        self.assertEqual(set(visible), set(REQUIRED_VISIBLE_SHEETS))
        self.assertEqual([n for n in visible if n in TYPE_SHEETS],
                         list(TYPE_SHEETS))
        self.assertIn("候选项", hidden)
        self.assertNotIn("候选项", visible)
        return wb

    def test_static_template_workbook_structure_and_headers(self):
        wb = self._assert_shell(server._opt_npb_template_xlsx())
        for sheet_name, expected_headers in TYPE_SHEET_HEADERS.items():
            with self.subTest(sheet=sheet_name):
                sh = sheet_by_name(wb, sheet_name)
                headers = [sheet_cell(sh, 1, c)
                           for c in range(1, sh["max_col"] + 1)]
                self.assertEqual(headers, list(expected_headers))
        adv = sheet_by_name(wb, ADVANCED_SHEET)
        adv_headers = [sheet_cell(adv, 1, c)
                       for c in range(1, adv["max_col"] + 1)]
        self.assertEqual(adv_headers, list(ADVANCED_HEADERS))

    def test_template_prefills_first_100_rows_with_defaults(self):
        for label, data in (("static", server._opt_npb_template_xlsx()),
                            ("env", self._env_template_xlsx())):
            wb = read_xlsx(data)
            for sheet_name in TYPE_SHEETS:
                with self.subTest(variant=label, sheet=sheet_name):
                    sh = sheet_by_name(wb, sheet_name)
                    peer_col = column_of(sh, "对端类型")
                    vni_col = column_of(sh, "流量标签")
                    for row in range(2, 102):
                        self.assertEqual(sheet_cell(sh, row, peer_col), "不限",
                                         "row %d" % row)
                        self.assertEqual(str(sheet_cell(sh, row, vni_col)), "0",
                                         "row %d" % row)
            adv = sheet_by_name(wb, ADVANCED_SHEET)
            expected = {
                "流量方向": DEFAULT_DIRECTION,
                "流量处理": DEFAULT_ACTION,
                "状态": DEFAULT_STATE,
                "网络位置": DEFAULT_NETWORK_LOCATION,
                "团队ID": DEFAULT_TEAM_ID,
                "业务ID": DEFAULT_BUSINESS_ID,
            }
            cols = {h: column_of(adv, h) for h in expected}
            for row in range(2, 102):
                with self.subTest(variant=label, sheet=ADVANCED_SHEET, row=row):
                    for header, value in expected.items():
                        self.assertEqual(
                            str(sheet_cell(adv, row, cols[header])), value,
                            "%s row %d" % (header, row))
                    # 未预填的列在模板中保持空白，避免覆盖用户输入；
                    # 采集器类型 / 采集器 / 采集器组留空后由导入自动推断。
                    for blank in ("策略名称", "采集器类型", "采集器",
                                  "采集器组", "Payload截断(字节)"):
                        self.assertEqual(
                            str(sheet_cell(adv, row, column_of(adv, blank))),
                            "", "%s row %d" % (blank, row))

    def test_advanced_collector_columns_blank_and_group_only_import(self):
        # 最终设计：模板不预填 采集器类型 / 采集器 / 采集器组，避免
        # 只填 采集器组 时与预填的「采集器=全部」冲突；导入时自动推断。
        for label, data in (("static", server._opt_npb_template_xlsx()),
                            ("env", self._env_template_xlsx())):
            wb = read_xlsx(data)
            adv = sheet_by_name(wb, ADVANCED_SHEET)
            cols = {h: column_of(adv, h) for h in
                    ("采集器类型", "采集器", "采集器组", "Payload截断(字节)")}
            for row in range(2, 102):
                with self.subTest(variant=label, row=row):
                    for header, col in cols.items():
                        self.assertEqual(
                            str(sheet_cell(adv, row, col)), "",
                            "%s row %d" % (header, row))

        tpl = server._opt_npb_template_xlsx()
        row_base = {
            "策略名称": "group-only", "容器集群": "prod",
            "命名空间": "default", "工作负载": "web",
            "分发点": "tun1",
        }
        # 只填 采集器组：不填采集器类型/采集器，自动推断为采集器组。
        data = build_policy_workbook(
            {"工作负载": [row_base]},
            [{"策略名称": "group-only", "采集器组": "group1"}],
            template=tpl)
        recs = self._records(data)
        self.assertEqual([r.get("error") for r in recs if r.get("error")], [])
        payload = server._opt_npb_resolve_policy(recs[0]["item"], ENTRIES)
        self.assertEqual(payload["VTAP_TYPE"], 2)
        self.assertEqual(payload["VTAP_GROUP_IDS"], [95])
        self.assertTrue(_tokens(payload.get("VTAP_IDS")) in ([], ["-1"]))

        # 只填 采集器：按指定采集器。
        data2 = build_policy_workbook(
            {"工作负载": [dict(row_base, 策略名称="agent-only")]},
            [{"策略名称": "agent-only", "采集器": "agent1"}],
            template=tpl)
        recs2 = self._records(data2)
        payload2 = server._opt_npb_resolve_policy(recs2[0]["item"], ENTRIES)
        self.assertEqual(payload2["VTAP_TYPE"], 1)
        self.assertEqual(payload2["VTAP_IDS"], [91])
        self.assertEqual(_tokens(payload2.get("VTAP_GROUP_IDS")), [])

        # 两者都空：全部采集器。
        data3 = build_policy_workbook(
            {"工作负载": [dict(row_base, 策略名称="all-agents")]}, [],
            template=tpl)
        recs3 = self._records(data3)
        payload3 = server._opt_npb_resolve_policy(recs3[0]["item"], ENTRIES)
        self.assertEqual(payload3["VTAP_TYPE"], 1)
        self.assertTrue(_tokens(payload3.get("VTAP_IDS")) in ([], ["-1"]))

    def test_example_instruction_and_hidden_candidate_sheets(self):
        wb = read_xlsx(server._opt_npb_template_xlsx())
        examples = sheet_by_name(wb, "示例")
        ex_text = "\n".join(str(v) for v in examples["cells"].values()
                            if str(v).strip())
        self.assertTrue(ex_text.strip(), "示例 sheet should not be empty")
        self.assertIn("示例", ex_text)
        self.assertTrue(any(k in ex_text for k in
                            ("工作负载", "云主机", "IP地址", "子网",
                             "容器服务", "容器POD")))

        instr = sheet_by_name(wb, "说明")
        instr_text = "\n".join(str(v) for v in instr["cells"].values()
                               if str(v).strip())
        self.assertTrue(instr_text.strip(), "说明 sheet should not be empty")
        for keyword in ("采集点过滤", "对端类型", "对端资源", "不限",
                        "高级设置", "示例", "默认", "限制", "CSV"):
            self.assertIn(keyword, instr_text)

        cand = sheet_by_name(wb, "候选项")
        self.assertIn(cand["state"], ("hidden", "veryHidden"))
        self.assertTrue(any(str(v).strip() for v in cand["cells"].values()))

    def test_template_validation_dropdowns_allow_manual_input(self):
        wb = read_xlsx(server._opt_npb_template_xlsx())
        all_dvs = [(sh["name"], dv) for sh in wb["sheets"]
                   for dv in sh["validations"]]
        self.assertTrue(all_dvs, "template should contain data validations")
        expected_peer_types = ("不限", "云主机", "IP地址", "子网",
                               "工作负载", "容器服务", "容器POD")
        for sheet_name in TYPE_SHEETS:
            with self.subTest(sheet=sheet_name, column="对端类型"):
                sh = sheet_by_name(wb, sheet_name)
                col = column_of(sh, "对端类型")
                dv = validation_for_column(wb, sheet_name, "对端类型", row=2)
                self.assertEqual(str(dv.get("type", "")), "list")
                values = resolve_validation_values(wb, dv.get("formula1"))
                self.assertEqual(set(values), set(expected_peer_types))
                self.assertTrue(dropdown_visible_and_blank_allowed(dv), dv)
                self.assertTrue(validation_covers(dv, 500, col),
                                "data validation should cover row 500: %r"
                                % dv.get("sqref"))
            with self.subTest(sheet=sheet_name, column="协议"):
                dv = validation_for_column(wb, sheet_name, "协议", row=2)
                values = resolve_validation_values(wb, dv.get("formula1"))
                for proto in ("TCP", "UDP", "ICMP", "GRE"):
                    self.assertIn(proto, values)
                self.assertTrue(manual_input_allowed(dv), dv)

        for header, expected in (
            ("流量方向", {"双方向", "采集点→对端"}),
            ("流量处理", {"分发", "丢弃"}),
            ("状态", {"启用", "禁用"}),
            ("采集器类型", {"采集器", "采集器组"}),
        ):
            with self.subTest(sheet=ADVANCED_SHEET, column=header):
                dv = validation_for_column(wb, ADVANCED_SHEET, header, row=2)
                values = resolve_validation_values(wb, dv.get("formula1"))
                self.assertTrue(expected <= set(values), (header, values))
                self.assertTrue(dropdown_visible_and_blank_allowed(dv), dv)

        prompts = [dv.get("prompt") or dv.get("promptTitle")
                   for _sheet, dv in all_dvs]
        self.assertTrue(any(prompts),
                        "data validations should carry input prompts")

    def test_static_template_does_not_need_env_and_keeps_fixed_enums(self):
        def boom(*args, **kwargs):
            raise AssertionError("static template must work without env resources")

        with mock.patch.object(server, "_npb_data", side_effect=boom), \
                mock.patch.object(server, "_opt_npb_fetch_resources",
                                  side_effect=boom), \
                mock.patch.object(server, "_opt_npb_entries",
                                  side_effect=boom):
            data = server._opt_npb_template_xlsx()
        wb = read_xlsx(data)
        self.assertEqual(set(s["name"] for s in wb["sheets"]),
                         set(REQUIRED_VISIBLE_SHEETS) | {"候选项"})
        dv = validation_for_column(wb, "工作负载", "对端类型", row=2)
        values = resolve_validation_values(wb, dv.get("formula1"))
        self.assertIn("不限", values)
        self.assertIn("工作负载", values)
        self.assertTrue(dropdown_visible_and_blank_allowed(dv))

    def test_env_template_candidates_come_from_env_resources(self):
        data = self._env_template_xlsx()
        wb = read_xlsx(data)
        hidden_vals = hidden_candidate_cells(wb)
        hidden_text = "\n".join(hidden_vals)
        for candidate in ("prod", "prod2", "default", "ns2", "web",
                          "vpc1", "vpc2", "vm1", "vm2", "sub1", "svc1",
                          "pod1", "tun1", "agent1", "agent2", "group1",
                          "group2", "云网络", "测试网络位置"):
            self.assertIn(candidate, hidden_text)

        checks = [
            ("工作负载", "容器集群", "prod"),
            ("工作负载", "命名空间", "default"),
            ("工作负载", "工作负载", "web"),
            ("工作负载", "分发点", "tun1"),
            ("云主机", "VPC", "vpc1"),
            ("云主机", "云主机", "vm1"),
            ("IP地址", "分发点", "tun1"),
            ("子网", "VPC", "vpc1"),
            ("子网", "子网", "sub1"),
            ("容器服务", "容器集群", "prod"),
            ("容器服务", "命名空间", "default"),
            ("容器服务", "容器服务", "svc1"),
            ("容器POD", "容器集群", "prod"),
            ("容器POD", "命名空间", "default"),
            ("容器POD", "Pod", "pod1"),
            (ADVANCED_SHEET, "采集器", "agent1"),
            (ADVANCED_SHEET, "采集器组", "group1"),
            (ADVANCED_SHEET, "网络位置", "测试网络位置"),
        ]
        for sheet_name, header, needle in checks:
            with self.subTest(sheet=sheet_name, column=header):
                dv = validation_for_column(wb, sheet_name, header, row=2)
                values = resolve_validation_values(wb, dv.get("formula1"))
                self.assertTrue(
                    any(needle == v or needle in v for v in values),
                    "candidate %r missing from %s!%s: %r"
                    % (needle, sheet_name, header, values))
                self.assertTrue(manual_input_allowed(dv), dv)


class NpbXlsxImportTests(NpbXlsxHumanTestCase):
    def _assert_location(self, location, sheet, row):
        self.assertIn(sheet, str(location))
        self.assertRegex(str(location), r"第\s*%d\s*行" % row)

    def _six_sheet_rows(self):
        return {
            "工作负载": [
                {
                    "策略名称": "xlsx-工作负载",
                    "容器集群": "prod", "命名空间": "default",
                    "工作负载": "web",
                    "对端类型": "IP地址",
                    "对端资源": "10.0.0.9; 10.0.0.10",
                    "协议": "TCP", "端口": "80,443", "对端端口": "8080",
                    "分发点": "tun1", "流量标签": "9",
                },
                {
                    "策略名称": "xlsx-工作负载-对端POD",
                    "容器集群": "prod", "命名空间": "default",
                    "工作负载": "web",
                    "对端类型": "容器POD",
                    "对端资源": "pod1 (集群=prod2 / 命名空间=default)",
                    "分发点": "tun1",
                },
            ],
            "云主机": [
                {
                    "策略名称": "xlsx-云主机",
                    "VPC": "vpc1", "云主机": "vm1",
                    "对端类型": "云主机",
                    "对端资源": "vm1 (VPC=vpc2 / 可用区=az2)",
                    "协议": "UDP", "端口": "53",
                    "分发点": "tun1", "流量标签": "1",
                },
            ],
            "IP地址": [
                {
                    "策略名称": "xlsx-IP",
                    "IP": "10.1.1.1",
                    "对端类型": "IP地址", "对端资源": "10.2.0.0/16",
                    "分发点": "tun1",
                },
                {
                    "策略名称": "xlsx-IP-无对端",
                    "IP": "10.1.1.2",
                    "对端类型": "不限", "对端资源": None,
                    "分发点": "tun1",
                },
            ],
            "子网": [
                {
                    "策略名称": "xlsx-子网",
                    "VPC": "vpc1", "子网": "sub1",
                    "对端类型": "子网",
                    "对端资源": "sub1 (VPC=vpc2 / 可用区=az2)",
                    "分发点": "tun1",
                },
            ],
            "容器服务": [
                {
                    "策略名称": "xlsx-服务",
                    "容器集群": "prod", "命名空间": "default",
                    "容器服务": "svc1",
                    "对端类型": "工作负载",
                    "对端资源": "web (集群=prod2 / 命名空间=default)",
                    "分发点": "tun1",
                },
            ],
            "容器POD": [
                {
                    "策略名称": "xlsx-Pod",
                    "容器集群": "prod", "命名空间": "default",
                    "Pod": "pod1",
                    "对端类型": "容器服务",
                    "对端资源": "svc1 (集群=prod2 / 命名空间=default)",
                    "分发点": "tun1",
                },
            ],
        }

    def _six_sheet_adv(self):
        return [
            {
                "策略名称": "xlsx-工作负载",
                "流量方向": "采集点→对端", "流量处理": "丢弃",
                "状态": "禁用", "采集器类型": "采集器组",
                "采集器": None, "采集器组": "group1",
                "Payload截断(字节)": "128", "网络位置": "云网络",
                "团队ID": "2", "业务ID": "3",
            },
            {
                "策略名称": "xlsx-云主机",
                "采集器类型": "采集器", "采集器": "agent1",
                "采集器组": None,
            },
        ]

    def test_all_type_sheets_peer_resources_and_advanced_merge(self):
        data = build_policy_workbook(
            self._six_sheet_rows(), adv_rows=self._six_sheet_adv())
        records = self._records(data)
        errors = [r for r in records if r.get("error")]
        self.assertEqual(errors, [])
        self.assertEqual(len(records), 8)
        by_name = {r["name"]: r for r in records}
        self._assert_location(by_name["xlsx-工作负载"]["location"], "工作负载", 2)
        self._assert_location(by_name["xlsx-工作负载-对端POD"]["location"],
                              "工作负载", 3)
        self._assert_location(by_name["xlsx-云主机"]["location"], "云主机", 2)
        self._assert_location(by_name["xlsx-IP"]["location"], "IP地址", 2)
        self._assert_location(by_name["xlsx-IP-无对端"]["location"], "IP地址", 3)
        self._assert_location(by_name["xlsx-子网"]["location"], "子网", 2)
        self._assert_location(by_name["xlsx-服务"]["location"], "容器服务", 2)
        self._assert_location(by_name["xlsx-Pod"]["location"], "容器POD", 2)

        payloads = {r["name"]:
                    server._opt_npb_resolve_policy(r["item"], ENTRIES)
                    for r in records}

        wl = payloads["xlsx-工作负载"]
        self.assertEqual((wl["SRC_TYPE"], wl["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(wl["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(wl["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(wl["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(wl["SRC_POD_GROUP_NAME"], ["web"])
        self.assertEqual((wl["DST_TYPE"], wl["DST_SUB_TYPE"]), (2, 22))
        self.assertEqual(set(_tokens(wl["DST_IP"])), {"10.0.0.9", "10.0.0.10"})
        self.assertEqual(wl["PROTOCOL"], 6)
        self.assertEqual(set(_tokens(wl["SRC_PORTS"])), {"80", "443"})
        self.assertEqual(set(_tokens(wl["DST_PORTS"])), {"8080"})
        self.assertEqual(wl["DIRECTION"], 2)
        self.assertEqual(wl["DISTRIBUTE"], 0)
        self.assertEqual(wl["STATE"], 0)
        self.assertEqual(wl["VTAP_TYPE"], 2)
        self.assertEqual(wl["VTAP_GROUP_IDS"], [95])
        self.assertEqual(wl["PAYLOAD_SLICE"], 128)
        self.assertEqual(wl["TAP_TYPE"], 3)
        self.assertEqual(wl["TEAM_ID"], 2)
        self.assertEqual(wl["BUSINESS_ID"], 3)
        self.assertEqual(wl["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(wl["VNI"]), "9")

        wl_pod = payloads["xlsx-工作负载-对端POD"]
        self.assertEqual((wl_pod["SRC_TYPE"], wl_pod["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual((wl_pod["DST_TYPE"], wl_pod["DST_SUB_TYPE"]), (3, 33))
        self.assertEqual(wl_pod["DST_POD_CLUSTER_ID"], 12)
        self.assertEqual(wl_pod["DST_POD_NAMESPACE_ID"], 22)
        self.assertEqual(wl_pod["DST_POD_ID"], [38])
        self.assertEqual(wl_pod["DIRECTION"], 1)
        self.assertEqual(wl_pod["DISTRIBUTE"], 1)
        self.assertEqual(wl_pod["STATE"], 1)
        self.assertEqual(wl_pod["VTAP_TYPE"], 1)
        self._assert_all_agents(wl_pod)

        vm = payloads["xlsx-云主机"]
        self.assertEqual((vm["SRC_TYPE"], vm["SRC_SUB_TYPE"]), (1, 11))
        self.assertEqual(vm["SRC_EPC_ID"], 51)
        self.assertEqual(vm["SRC_VM_ID"], [41])
        self.assertEqual((vm["DST_TYPE"], vm["DST_SUB_TYPE"]), (1, 11))
        self.assertEqual(vm["DST_EPC_ID"], 52)
        self.assertEqual(vm["DST_VM_ID"], [43])
        self.assertEqual(vm["PROTOCOL"], 17)
        self.assertEqual(set(_tokens(vm["SRC_PORTS"])), {"53"})
        self.assertEqual(vm["DIRECTION"], 1)
        self.assertEqual(vm["DISTRIBUTE"], 1)
        self.assertEqual(vm["STATE"], 1)
        self.assertEqual(vm["VTAP_TYPE"], 1)
        self.assertEqual(vm["VTAP_IDS"], [91])
        self.assertEqual(vm["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(vm["VNI"]), "1")

        ip = payloads["xlsx-IP"]
        self.assertEqual((ip["SRC_TYPE"], ip["SRC_SUB_TYPE"]), (2, 22))
        self.assertEqual(set(_tokens(ip["SRC_IP"])), {"10.1.1.1"})
        self.assertEqual((ip["DST_TYPE"], ip["DST_SUB_TYPE"]), (2, 22))
        self.assertEqual(set(_tokens(ip["DST_IP"])), {"10.2.0.0/16"})
        self.assertEqual(ip["DIRECTION"], 1)
        self.assertEqual(ip["DISTRIBUTE"], 1)
        self.assertEqual(ip["STATE"], 1)
        self.assertEqual(str(ip["VNI"]), "0")

        ip2 = payloads["xlsx-IP-无对端"]
        self.assertEqual((ip2["SRC_TYPE"], ip2["SRC_SUB_TYPE"]), (2, 22))
        self.assertEqual(set(_tokens(ip2["SRC_IP"])), {"10.1.1.2"})
        self._assert_peer_empty(ip2)

        subnet = payloads["xlsx-子网"]
        self.assertEqual((subnet["SRC_TYPE"], subnet["SRC_SUB_TYPE"]), (2, 21))
        self.assertEqual(subnet["SRC_EPC_ID"], 51)
        self.assertEqual(subnet["SRC_VL2_ID"], [61])
        self.assertEqual((subnet["DST_TYPE"], subnet["DST_SUB_TYPE"]), (2, 21))
        self.assertEqual(subnet["DST_EPC_ID"], 52)
        self.assertEqual(subnet["DST_VL2_ID"], [62])

        svc = payloads["xlsx-服务"]
        self.assertEqual((svc["SRC_TYPE"], svc["SRC_SUB_TYPE"]), (3, 31))
        self.assertEqual(svc["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(svc["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(svc["SRC_POD_SERVICE_ID"], [35])
        self.assertEqual(svc["SRC_POD_SERVICE_NAME"], ["svc1"])
        self.assertEqual((svc["DST_TYPE"], svc["DST_SUB_TYPE"]), (3, 32))
        self.assertEqual(svc["DST_POD_CLUSTER_ID"], 12)
        self.assertEqual(svc["DST_POD_NAMESPACE_ID"], 22)
        self.assertEqual(svc["DST_POD_GROUP_ID"], [32])

        pod = payloads["xlsx-Pod"]
        self.assertEqual((pod["SRC_TYPE"], pod["SRC_SUB_TYPE"]), (3, 33))
        self.assertEqual(pod["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(pod["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(pod["SRC_POD_ID"], [37])
        self.assertEqual((pod["DST_TYPE"], pod["DST_SUB_TYPE"]), (3, 31))
        self.assertEqual(pod["DST_POD_CLUSTER_ID"], 12)
        self.assertEqual(pod["DST_POD_NAMESPACE_ID"], 22)
        self.assertEqual(pod["DST_POD_SERVICE_ID"], [36])

    def test_blank_and_default_rows_are_skipped(self):
        # 未填写的模板（类型 Sheet 2..101 全是默认值、高级设置也全是默认值）
        # 不应产生任何策略，也不应把默认行当作错误行。
        for label, data in (("static", server._opt_npb_template_xlsx()),
                            ("env", self._env_template_xlsx())):
            with self.subTest(variant=label):
                self._parse_error(data, contains="数据行")

        # 一条真实数据 + 其余 99 行默认值：只导入 1 条。
        data = build_policy_workbook({
            "工作负载": [{
                "策略名称": "唯一策略", "容器集群": "prod",
                "命名空间": "default", "工作负载": "web",
                "分发点": "tun1",
            }],
        }, [])
        records = self._records(data)
        self.assertEqual(len(records), 1)
        self.assertFalse(records[0].get("error"))
        self.assertEqual(records[0]["name"], "唯一策略")
        payload = server._opt_npb_resolve_policy(records[0]["item"], ENTRIES)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(payload["DIRECTION"], 1)
        self.assertEqual(payload["DISTRIBUTE"], 1)
        self.assertEqual(payload["STATE"], 1)
        self._assert_all_agents(payload)

    def test_row_errors_include_sheet_and_excel_row_number(self):
        data = build_policy_workbook({
            "工作负载": [
                {"策略名称": "ok-workload", "容器集群": "prod",
                 "命名空间": "default", "工作负载": "web",
                 "分发点": "tun1"},
                {"策略名称": "", "容器集群": "prod",
                 "命名空间": "default", "工作负载": "web",
                 "分发点": "tun1"},
                {"策略名称": "缺容器上下文", "工作负载": "web",
                 "分发点": "tun1"},
            ],
            "云主机": [
                {"策略名称": "缺VPC", "云主机": "vm1",
                 "分发点": "tun1"},
            ],
            "IP地址": [
                {"策略名称": "缺分发点", "IP": "10.1.1.1"},
            ],
        }, [])
        records = self._records(data)
        ok = [r for r in records if not r.get("error")]
        errors = [r for r in records if r.get("error")]
        self.assertEqual([r["name"] for r in ok], ["ok-workload"])
        self.assertEqual(len(errors), 4)

        def find_error(sheet, row, needle):
            matches = [r for r in errors
                       if sheet in str(r.get("location"))
                       and re.search(r"第\s*%d\s*行" % row,
                                     str(r.get("location")))
                       and needle in str(r.get("error"))]
            self.assertTrue(matches, "no error for %s row %d: %r"
                            % (sheet, row, errors))
            return matches[0]

        find_error("工作负载", 3, "策略名称")
        find_error("工作负载", 4, "容器集群")
        find_error("云主机", 2, "VPC")
        find_error("IP地址", 2, "分发点")

    def test_duplicate_policy_and_unknown_advanced_settings(self):
        data = build_policy_workbook({
            "工作负载": [
                {"策略名称": "dup-同表", "容器集群": "prod",
                 "命名空间": "default", "工作负载": "web",
                 "分发点": "tun1"},
                {"策略名称": "dup-同表", "容器集群": "prod",
                 "命名空间": "default", "工作负载": "web",
                 "分发点": "tun1"},
                {"策略名称": "dup-跨表", "容器集群": "prod",
                 "命名空间": "default", "工作负载": "web",
                 "分发点": "tun1"},
            ],
            "云主机": [
                {"策略名称": "dup-跨表", "VPC": "vpc1",
                 "云主机": "vm1", "分发点": "tun1"},
            ],
        }, [
            {"策略名称": "ghost-高级", "状态": "禁用"},
            {"策略名称": "dup-同表", "状态": "禁用"},
            {"策略名称": "dup-同表", "状态": "启用"},
            {"状态": "禁用"},
        ])
        records = self._records(data)
        ok = [r for r in records if not r.get("error")]
        errors = [r for r in records if r.get("error")]

        def check_error(sheet, row, needle):
            matches = [r for r in errors
                       if sheet in str(r.get("location"))
                       and re.search(r"第\s*%d\s*行" % row,
                                     str(r.get("location")))
                       and needle in str(r.get("error"))]
            self.assertTrue(matches, "missing error %s/%s/%s: %r"
                            % (sheet, row, needle, errors))
            return matches[0]

        check_error("工作负载", 3, "重复")
        check_error("云主机", 2, "重复")
        check_error("高级设置", 4, "重复")
        check_error("高级设置", 2, "未在任意类型 Sheet 中找到")
        check_error("高级设置", 5, "策略名称不能为空")

        ok_by_name = {r["name"]: r for r in ok}
        self.assertEqual(set(ok_by_name), {"dup-同表", "dup-跨表"})
        p_dup = server._opt_npb_resolve_policy(
            ok_by_name["dup-同表"]["item"], ENTRIES)
        # 高级设置第 3 行（首次出现，合法）合并生效；第 4 行重复设置被拒绝。
        self.assertEqual(p_dup["STATE"], 0)
        p_cross = server._opt_npb_resolve_policy(
            ok_by_name["dup-跨表"]["item"], ENTRIES)
        self.assertEqual(p_cross["STATE"], 1)

    def test_formula_cells_are_rejected(self):
        # 类型 Sheet 中的公式单元格（<f>）必须拒绝，不能按缓存值导入。
        data = build_policy_workbook({
            "工作负载": [{
                "策略名称": {"formula": "1+1", "cached": "2"},
                "容器集群": "prod", "命名空间": "default",
                "工作负载": "web", "分发点": "tun1",
            }],
        }, [])
        self._assert_formula_rejected(data)

        # 高级设置 Sheet 中的公式单元格同样拒绝。
        data2 = build_policy_workbook({
            "工作负载": [{
                "策略名称": "公式高级", "容器集群": "prod",
                "命名空间": "default", "工作负载": "web",
                "分发点": "tun1",
            }],
        }, [{"策略名称": "公式高级",
             "状态": {"formula": '"禁用"', "cached": "禁用"}}])
        self._assert_formula_rejected(data2)

    def _assert_formula_rejected(self, data):
        try:
            records = self._records(data)
        except server.ApiError as exc:
            message = str(exc)
            self.assertIn("公式", message)
            return
        errors = [r for r in records if r.get("error")]
        self.assertTrue(errors, "formula workbook must be rejected: %r" % records)
        self.assertTrue(any("公式" in str(r.get("error")) for r in errors),
                        "formula rejection should mention 公式: %r" % errors)


class NpbXlsxSecurityAndLimitTests(NpbXlsxHumanTestCase):
    def test_bad_files_macros_dtd_and_zip_slip_rejected(self):
        tpl = server._opt_npb_template_xlsx()
        wb = read_xlsx(tpl)
        wb_path = "xl/workbook.xml"
        sheet_path = sheet_by_name(wb, "工作负载")["path"]
        wb_xml = wb["zip"].read(wb_path).decode("utf-8")
        sheet_xml = wb["zip"].read(sheet_path).decode("utf-8")

        cases = [
            ("empty", b"", "xlsx"),
            ("not-xlsx", b"this is not an xlsx file", "xlsx"),
            ("broken-zip", b"PK\x03\x04broken", "损坏"),
            ("missing-workbook",
             mutate_xlsx(tpl, remove_entries={wb_path}), "工作簿"),
            ("corrupt-sheet",
             mutate_xlsx(tpl, replace_entries={
                 sheet_path: '<?xml version="1.0"?><worksheet><broken'}), "损坏"),
            ("macro-vba",
             mutate_xlsx(tpl, add_entries={"xl/vbaProject.bin": b"macro"}),
             "宏"),
            ("macro-sheet",
             mutate_xlsx(tpl, add_entries={
                 "xl/macrosheets/sheet1.xml": "<macrosheet/>"}), "宏"),
            ("zip-slip",
             mutate_xlsx(tpl, add_entries={"../escape.txt": b"x"}), "路径"),
        ]
        for label, data, needle in cases:
            with self.subTest(case=label):
                self._parse_error(data, contains=needle)

        # DTD / 实体注入（XXE）必须拒绝。
        dtd_xml = wb_xml.replace(
            "<workbook ",
            '<!DOCTYPE workbook [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><workbook ',
            1)
        self.assertIn("<!DOCTYPE", dtd_xml)
        self._parse_error(mutate_xlsx(tpl, replace_entries={wb_path: dtd_xml}),
                          contains="DTD")
        entity_xml = sheet_xml.replace(
            "<worksheet ",
            '<!DOCTYPE worksheet [<!ENTITY xxe "boom">]><worksheet ', 1)
        self._parse_error(
            mutate_xlsx(tpl, replace_entries={sheet_path: entity_xml}),
            contains="实体")

    def test_oversize_file_entries_and_rows_rejected(self):
        # 原始字节超过 10MB
        huge = b"PK\x03\x04" + b"0" * (10 * 1024 * 1024 + 1)
        self._parse_error(huge, contains="10MB")

        # zip 部件数超过 200
        tpl = server._opt_npb_template_xlsx()
        extra = {"xl/media/f%03d.bin" % i: b"x" for i in range(210)}
        many = mutate_xlsx(tpl, add_entries=extra)
        self._parse_error(many, contains="部件")

        # 内容行数超过约 5000 行上限
        pad = [{"对端类型": "不限", "流量标签": "0"} for _ in range(5500)]
        big_rows = build_policy_workbook(
            {"工作负载": pad}, [], template=tpl, type_start_row=102)
        self._parse_error(big_rows, contains="行数")

        # 解压后总大小超过 30MB
        bloated = mutate_xlsx(
            tpl, add_entries={"xl/media/big.bin": b"\0" * (31 * 1024 * 1024)})
        self._parse_error(bloated, contains="解压")

    def test_unknown_sheet_and_bad_headers_rejected(self):
        tpl = server._opt_npb_template_xlsx()
        wb = read_xlsx(tpl)
        wb_path = "xl/workbook.xml"
        wb_xml = wb["zip"].read(wb_path).decode("utf-8")
        renamed = wb_xml.replace('name="示例"', 'name="未知表"')
        self.assertIn("未知表", renamed)
        with self.assertRaises(server.ApiError) as ctx:
            self._records(mutate_xlsx(
                tpl, replace_entries={wb_path: renamed}))
        self.assertIn("未知表", str(ctx.exception))
        self.assertIn("无法识别", str(ctx.exception))

        # 未知列 / 重复别名列
        unknown_col = mutate_xlsx(
            tpl, {"工作负载": {(1, 12): "额外列"}})
        with self.assertRaises(server.ApiError) as ctx:
            self._records(unknown_col)
        self.assertIn("额外列", str(ctx.exception))
        self.assertIn("工作负载", str(ctx.exception))

        dup_col = mutate_xlsx(
            tpl, {"工作负载": {(1, 12): "采集点过滤工作负载"}})
        with self.assertRaises(server.ApiError) as ctx:
            self._records(dup_col)
        self.assertIn("重复", str(ctx.exception))
        self.assertIn("工作负载", str(ctx.exception))


class NpbXlsxExportTests(NpbXlsxHumanTestCase):
    def _policies(self):
        return [
            {
                "NAME": "导出-工作负载", "SRC_TYPE": 3, "SRC_SUB_TYPE": 32,
                "SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
                "SRC_POD_GROUP_ID": [31], "SRC_PORTS": "80,443",
                "DST_TYPE": 2, "DST_SUB_TYPE": 22, "DST_IP": ["10.0.0.9"],
                "DST_PORTS": "8080", "PROTOCOL": 6, "DIRECTION": 2,
                "DISTRIBUTE": 0, "NPB_TUNNEL_ID": 81, "VNI": "9",
                "VTAP_TYPE": 2, "VTAP_GROUP_IDS": [95],
                "PAYLOAD_SLICE": 128, "STATE": 0, "TAP_TYPE": 3,
                "TEAM_ID": 2, "BUSINESS_ID": 3,
            },
            {
                "NAME": "导出-云主机", "SRC_TYPE": 1, "SRC_SUB_TYPE": 11,
                "SRC_EPC_ID": 51, "SRC_VM_ID": [41, 42],
                "DST_TYPE": 1, "DST_SUB_TYPE": 11, "DST_EPC_ID": 52,
                "DST_VM_ID": [43], "PROTOCOL": 17,
                "NPB_TUNNEL_ID": 81, "VNI": "0",
            },
            {
                "NAME": "导出-IP", "SRC_TYPE": 2, "SRC_SUB_TYPE": 22,
                "SRC_IP": ["10.1.1.1", "10.1.1.2"],
                "DST_TYPE": 2, "DST_SUB_TYPE": 22,
                "DST_IP": ["10.2.0.0/16"], "PROTOCOL": 1,
                "DIRECTION": 2, "DISTRIBUTE": 0, "NPB_TUNNEL_ID": 81,
                "VTAP_TYPE": 1, "VTAP_IDS": [], "STATE": 0, "TAP_TYPE": 3,
                "VNI": "1", "TEAM_ID": 1, "BUSINESS_ID": 1,
            },
            {
                "NAME": "导出-子网", "SRC_TYPE": 2, "SRC_SUB_TYPE": 21,
                "SRC_EPC_ID": 51, "SRC_VL2_ID": [61],
                "DST_TYPE": 2, "DST_SUB_TYPE": 21, "DST_EPC_ID": 52,
                "DST_VL2_ID": [62], "NPB_TUNNEL_ID": 81,
            },
            {
                "NAME": "导出-服务", "SRC_TYPE": 3, "SRC_SUB_TYPE": 31,
                "SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
                "SRC_POD_SERVICE_ID": [35],
                "DST_TYPE": 3, "DST_SUB_TYPE": 32,
                "DST_POD_CLUSTER_ID": 12, "DST_POD_NAMESPACE_ID": 22,
                "DST_POD_GROUP_ID": [32],
                "VTAP_TYPE": 2, "VTAP_GROUP_IDS": [95],
                "NPB_TUNNEL_ID": 81,
            },
            {
                "NAME": "导出-Pod", "SRC_TYPE": 3, "SRC_SUB_TYPE": 33,
                "SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
                "SRC_POD_ID": [37],
                "DST_TYPE": 3, "DST_SUB_TYPE": 31,
                "DST_POD_CLUSTER_ID": 12, "DST_POD_NAMESPACE_ID": 22,
                "DST_POD_SERVICE_ID": [36],
                "NPB_TUNNEL_ID": 81,
            },
        ]

    def test_export_workbook_structure_and_round_trip(self):
        policies = self._policies()
        data = self._export_xlsx(policies)
        wb = read_xlsx(data)
        self.assertTrue(bytes(data).startswith(b"PK\x03\x04"))
        self.assertFalse(any("vba" in n.lower() for n in wb["names"]))
        visible = [s["name"] for s in wb["sheets"] if s["state"] == "visible"]
        self.assertEqual(set(visible), set(REQUIRED_VISIBLE_SHEETS))
        self.assertEqual([n for n in visible if n in TYPE_SHEETS],
                         list(TYPE_SHEETS))
        self.assertIn("候选项",
                      [s["name"] for s in wb["sheets"]
                       if s["state"] != "visible"])
        # 导出不写入公式
        self.assertFalse(any(sh["formulas"] for sh in wb["sheets"]))

        for sheet_name, expected_headers in TYPE_SHEET_HEADERS.items():
            with self.subTest(sheet=sheet_name):
                sh = sheet_by_name(wb, sheet_name)
                headers = [sheet_cell(sh, 1, c)
                           for c in range(1, sh["max_col"] + 1)]
                self.assertEqual(headers, list(expected_headers))
        adv = sheet_by_name(wb, ADVANCED_SHEET)
        self.assertEqual([sheet_cell(adv, 1, c)
                          for c in range(1, adv["max_col"] + 1)],
                         list(ADVANCED_HEADERS))

        # 每类一条数据，导出不保留模板的 100 行默认预填。
        for sheet_name in TYPE_SHEETS:
            sh = sheet_by_name(wb, sheet_name)
            _headers, rows = sheet_table(sh)
            self.assertEqual(len(rows), 1, sheet_name)
            self.assertEqual(sh["max_row"], 2, sheet_name)
        _adv_headers, adv_rows = sheet_table(adv)
        self.assertEqual(len(adv_rows), len(policies))
        self.assertEqual(adv["max_row"], 1 + len(policies))

        by_sheet = {}
        for sheet_name in TYPE_SHEETS:
            _h, rows = sheet_table(sheet_by_name(wb, sheet_name))
            by_sheet[sheet_name] = rows[0][1]

        pod = by_sheet["工作负载"]
        self.assertEqual(pod["策略名称"], "导出-工作负载")
        self.assertEqual(pod["容器集群"], "prod")
        self.assertEqual(pod["命名空间"], "default")
        self.assertEqual(pod["工作负载"], "web")
        self.assertEqual(pod["对端类型"], "IP地址")
        self.assertEqual(pod["对端资源"], "10.0.0.9")
        self.assertEqual(pod["协议"], "TCP")
        self.assertEqual(pod["端口"], "80,443")
        self.assertEqual(pod["对端端口"], "8080")
        self.assertEqual(pod["分发点"], "tun1")
        self.assertEqual(pod["流量标签"], "9")

        vm = by_sheet["云主机"]
        self.assertEqual(vm["VPC"], "vpc1")
        self.assertIn("vm1", vm["云主机"])
        self.assertIn("vm2", vm["云主机"])
        self.assertIn("可用区=az1", vm["云主机"])
        self.assertNotIn("VPC=", vm["云主机"])
        self.assertEqual(vm["对端类型"], "云主机")
        self.assertIn("vm1", vm["对端资源"])
        self.assertIn("VPC=vpc2", vm["对端资源"])
        self.assertIn("可用区=az2", vm["对端资源"])

        ip = by_sheet["IP地址"]
        self.assertEqual(set(_tokens(ip["IP"])), {"10.1.1.1", "10.1.1.2"})
        self.assertEqual(ip["对端类型"], "IP地址")
        self.assertEqual(ip["对端资源"], "10.2.0.0/16")
        self.assertEqual(ip["协议"], "ICMP")
        self.assertEqual(ip["分发点"], "tun1")

        subnet = by_sheet["子网"]
        self.assertEqual(subnet["VPC"], "vpc1")
        self.assertIn("sub1", subnet["子网"])
        self.assertNotIn("VPC=", subnet["子网"])
        self.assertEqual(subnet["对端类型"], "子网")
        self.assertIn("sub1", subnet["对端资源"])
        self.assertIn("VPC=vpc2", subnet["对端资源"])

        svc = by_sheet["容器服务"]
        self.assertEqual((svc["容器集群"], svc["命名空间"],
                          svc["容器服务"]), ("prod", "default", "svc1"))
        self.assertEqual(svc["对端类型"], "工作负载")
        self.assertIn("web", svc["对端资源"])
        self.assertIn("集群=prod2", svc["对端资源"])
        self.assertIn("命名空间=default", svc["对端资源"])

        cpod = by_sheet["容器POD"]
        self.assertEqual((cpod["容器集群"], cpod["命名空间"],
                          cpod["Pod"]), ("prod", "default", "pod1"))
        self.assertEqual(cpod["对端类型"], "容器服务")
        self.assertIn("svc1", cpod["对端资源"])
        self.assertIn("集群=prod2", cpod["对端资源"])

        adv_by_name = {r["策略名称"]: r for _row, r in adv_rows}
        wl_adv = adv_by_name["导出-工作负载"]
        self.assertEqual(wl_adv["流量方向"], "采集点→对端")
        self.assertEqual(wl_adv["流量处理"], "丢弃")
        self.assertEqual(wl_adv["状态"], "禁用")
        self.assertEqual(wl_adv["采集器类型"], "采集器组")
        self.assertEqual(wl_adv["采集器组"], "group1")
        self.assertEqual(wl_adv["Payload截断(字节)"], "128")
        self.assertEqual(wl_adv["网络位置"], "云网络")
        self.assertEqual(wl_adv["团队ID"], "2")
        self.assertEqual(wl_adv["业务ID"], "3")
        vm_adv = adv_by_name["导出-云主机"]
        self.assertEqual(vm_adv["流量方向"], "双方向")
        self.assertEqual(vm_adv["流量处理"], "分发")
        self.assertEqual(vm_adv["状态"], "启用")
        self.assertEqual(vm_adv["采集器类型"], "采集器")
        self.assertEqual(vm_adv["采集器"], "全部")

        # 导出 → 导入解析 → 解析资源 ID：6 条全部成功且关键字段往返一致。
        records = self._records(data)
        errors = [r for r in records if r.get("error")]
        self.assertEqual(errors, [])
        self.assertEqual(len(records), len(policies))
        payloads = {r["name"]:
                    server._opt_npb_resolve_policy(r["item"], ENTRIES)
                    for r in records}
        p = payloads["导出-工作负载"]
        self.assertEqual((p["SRC_TYPE"], p["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(p["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(p["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(p["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(p["SRC_POD_GROUP_NAME"], ["web"])
        self.assertEqual((p["DST_TYPE"], p["DST_SUB_TYPE"]), (2, 22))
        self.assertEqual(set(_tokens(p["DST_IP"])), {"10.0.0.9"})
        self.assertEqual(p["PROTOCOL"], 6)
        self.assertEqual(set(_tokens(p["SRC_PORTS"])), {"80", "443"})
        self.assertEqual(set(_tokens(p["DST_PORTS"])), {"8080"})
        self.assertEqual(p["DIRECTION"], 2)
        self.assertEqual(p["DISTRIBUTE"], 0)
        self.assertEqual(p["STATE"], 0)
        self.assertEqual(p["VTAP_TYPE"], 2)
        self.assertEqual(p["VTAP_GROUP_IDS"], [95])
        self.assertEqual(p["PAYLOAD_SLICE"], 128)
        self.assertEqual(p["TAP_TYPE"], 3)
        self.assertEqual(p["TEAM_ID"], 2)
        self.assertEqual(p["BUSINESS_ID"], 3)
        self.assertEqual(p["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(p["VNI"]), "9")

        p_vm = payloads["导出-云主机"]
        self.assertEqual((p_vm["SRC_TYPE"], p_vm["SRC_SUB_TYPE"]), (1, 11))
        self.assertEqual(p_vm["SRC_EPC_ID"], 51)
        self.assertEqual(p_vm["SRC_VM_ID"], [41, 42])
        self.assertEqual((p_vm["DST_TYPE"], p_vm["DST_SUB_TYPE"]), (1, 11))
        self.assertEqual(p_vm["DST_EPC_ID"], 52)
        self.assertEqual(p_vm["DST_VM_ID"], [43])
        self.assertEqual(p_vm["PROTOCOL"], 17)
        self.assertEqual(p_vm["DIRECTION"], 1)
        self.assertEqual(p_vm["DISTRIBUTE"], 1)
        self.assertEqual(p_vm["STATE"], 1)
        self._assert_all_agents(p_vm)

        p_ip = payloads["导出-IP"]
        self.assertEqual((p_ip["SRC_TYPE"], p_ip["SRC_SUB_TYPE"]), (2, 22))
        self.assertEqual(set(_tokens(p_ip["SRC_IP"])), {"10.1.1.1", "10.1.1.2"})
        self.assertEqual((p_ip["DST_TYPE"], p_ip["DST_SUB_TYPE"]), (2, 22))
        self.assertEqual(set(_tokens(p_ip["DST_IP"])), {"10.2.0.0/16"})
        self.assertEqual(p_ip["PROTOCOL"], 1)
        self.assertEqual(p_ip["DIRECTION"], 2)
        self.assertEqual(p_ip["DISTRIBUTE"], 0)
        self.assertEqual(p_ip["STATE"], 0)
        self.assertEqual(str(p_ip["VNI"]), "1")
        self._assert_all_agents(p_ip)

        p_sub = payloads["导出-子网"]
        self.assertEqual((p_sub["SRC_TYPE"], p_sub["SRC_SUB_TYPE"]), (2, 21))
        self.assertEqual(p_sub["SRC_EPC_ID"], 51)
        self.assertEqual(p_sub["SRC_VL2_ID"], [61])
        self.assertEqual((p_sub["DST_TYPE"], p_sub["DST_SUB_TYPE"]), (2, 21))
        self.assertEqual(p_sub["DST_EPC_ID"], 52)
        self.assertEqual(p_sub["DST_VL2_ID"], [62])

        p_svc = payloads["导出-服务"]
        self.assertEqual((p_svc["SRC_TYPE"], p_svc["SRC_SUB_TYPE"]), (3, 31))
        self.assertEqual(p_svc["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(p_svc["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(p_svc["SRC_POD_SERVICE_ID"], [35])
        self.assertEqual(p_svc["VTAP_TYPE"], 2)
        self.assertEqual(p_svc["VTAP_GROUP_IDS"], [95])
        self.assertEqual((p_svc["DST_TYPE"], p_svc["DST_SUB_TYPE"]), (3, 32))
        self.assertEqual(p_svc["DST_POD_CLUSTER_ID"], 12)
        self.assertEqual(p_svc["DST_POD_NAMESPACE_ID"], 22)
        self.assertEqual(p_svc["DST_POD_GROUP_ID"], [32])

        p_pod = payloads["导出-Pod"]
        self.assertEqual((p_pod["SRC_TYPE"], p_pod["SRC_SUB_TYPE"]), (3, 33))
        self.assertEqual(p_pod["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(p_pod["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(p_pod["SRC_POD_ID"], [37])
        self.assertEqual((p_pod["DST_TYPE"], p_pod["DST_SUB_TYPE"]), (3, 31))
        self.assertEqual(p_pod["DST_POD_CLUSTER_ID"], 12)
        self.assertEqual(p_pod["DST_POD_NAMESPACE_ID"], 22)
        self.assertEqual(p_pod["DST_POD_SERVICE_ID"], [36])

    def test_export_unresolved_reference_id_marker(self):
        data = self._export_xlsx([{
            "NAME": "导出-缺资源", "SRC_TYPE": 1, "SRC_SUB_TYPE": 11,
            "SRC_EPC_ID": 51, "SRC_VM_ID": [999], "NPB_TUNNEL_ID": 81,
            "TAP_TYPE": 3,
        }])
        wb = read_xlsx(data)
        _h, rows = sheet_table(sheet_by_name(wb, "云主机"))
        self.assertEqual(len(rows), 1)
        self.assertIn("ID:999", rows[0][1]["云主机"])
        records = self._records(data)
        self.assertEqual(len(records), 1)
        self.assertFalse(records[0].get("error"))
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_resolve_policy(records[0]["item"], ENTRIES)
        self.assertIn("ID:999", str(ctx.exception))


class NpbXlsxStaticTests(unittest.TestCase):
    def _read(self, rel):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            return fh.read()

    def test_pages_accept_xlsx_and_link_xlsx_template_export(self):
        for rel in ("static/ops-npb.html", "static/ops-tools.html"):
            with self.subTest(page=rel):
                html = self._read(rel)
                m = re.search(r'id="npbFile"[^>]*\baccept="([^"]+)"', html)
                self.assertIsNotNone(m, "npbFile accept missing in " + rel)
                accept = m.group(1)
                self.assertIn(".csv", accept)
                self.assertIn(".xlsx", accept)
                self.assertIn(
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    accept)
                self.assertIn('id="npbTemplateXlsxLink"', html)
                self.assertIn("format=xlsx", html)
                self.assertIn('id="npbExportXlsxLink"', html)
                for keyword in ("Excel", "高级设置", "示例", "说明", "候选项",
                                "对端类型", "对端资源"):
                    self.assertIn(keyword, html)
                # 旧 xls / xlsm 明确拒绝
                self.assertIn(".xlsm", html)

    def test_js_reads_xlsx_base64_and_builds_env_links(self):
        js = self._read("static/ops-tools.js")
        for snippet in (
            "readFileBase64", "readAsArrayBuffer", "btoa(",
            "data_base64", "file_name", "npbFileExt", ".xlsm",
            "npbExportXlsxLink", "npbTemplateXlsxLink",
            "npbUnsupportedExcelMsg",
            "/api/ops-tools/npb/export?env=",
            "&format=xlsx",
            "/api/ops-tools/npb/template?format=xlsx",
            "format=xlsx&env=",
            "data: text",
            "readFileText",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, js)

    def test_help_manual_mentions_excel_plan_b(self):
        html = self._read("static/help-content.html")
        for snippet in ("Excel 工作簿模板", "工作负载", "容器POD",
                        "高级设置", "示例", "候选项", "对端资源",
                        "不支持", ".xlsm", "format=xlsx"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)


class NpbXlsxRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        real = os.path.realpath(server.DATA_DIR)
        if not real.startswith(os.path.realpath(tempfile.gettempdir())):
            raise unittest.SkipTest(
                "refuse to run route tests against non-temp DATA_DIR: " + real)
        # 其他测试模块可能已在 tearDownModule 删除其临时 DATA_DIR；路由登录
        # 需要写 settings/sessions，因此在临时目录范围内按需重建。
        cls._recreated_data_dir = None
        if not os.path.isdir(server.DATA_DIR):
            os.makedirs(server.DATA_DIR, exist_ok=True)
            cls._recreated_data_dir = server.DATA_DIR
        cls.httpd = server._build_http_server(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever)
        cls.thread.daemon = True
        cls.thread.start()
        auth = server._auth_cfg()
        cls.username = auth.get("username") or "admin"
        cls.password = auth.get("password") or ""

    @classmethod
    def tearDownClass(cls):
        try:
            cls.httpd.shutdown()
            cls.httpd.server_close()
        except Exception:
            pass
        if getattr(cls, "_recreated_data_dir", None):
            shutil.rmtree(cls._recreated_data_dir, ignore_errors=True)

    def setUp(self):
        server._LOGIN_FAILS.clear()
        self.cookie = self._login()

    def tearDown(self):
        server._LOGIN_FAILS.clear()

    def _req(self, method, path, body=None, headers=None, timeout=20):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        h = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            h.setdefault("Content-Type", "application/json")
        try:
            conn.request(method, path, body=data, headers=h)
            resp = conn.getresponse()
            raw = resp.read()
            return (resp.status,
                    {k.lower(): v for k, v in resp.getheaders()},
                    raw)
        finally:
            conn.close()

    def _login(self):
        code, hdrs, raw = self._req(
            "POST", "/api/login",
            {"username": self.username, "password": self.password})
        self.assertEqual(code, 200, raw[:300])
        cookie = hdrs.get("set-cookie", "").split(";", 1)[0]
        self.assertTrue(cookie, "login did not return a session cookie")
        return cookie

    def _ajax(self, method, path, body=None):
        return self._req(method, path, body, {"Cookie": self.cookie})

    def _fake_find_env(self):
        return mock.patch.object(
            server, "find_env",
            side_effect=lambda env_id=None:
                FAKE_ENV if str(env_id or "") == "e1" else None)

    def _fake_job(self, captured):
        def fake_job_start(kind, env, title, worker, dry_run=False, meta=None):
            captured["kind"] = kind
            captured["env_id"] = env.get("id")
            captured["dry_run"] = dry_run
            worker("route-test-job")
            return {"id": "route-test-job", "kind": kind, "status": "done"}

        def fake_worker(jid, env, payload, dry_run=False, delay=0.2):
            captured["payload"] = payload
            captured["worker_env"] = env.get("id")
            captured["worker_dry_run"] = dry_run

        return (
            mock.patch.object(server, "_opt_job_start",
                              side_effect=fake_job_start),
            mock.patch.object(server, "_opt_npb_import_worker",
                              side_effect=fake_worker),
        )

    def test_template_route_default_csv_and_xlsx(self):
        # 默认仍是 CSV 模板
        code, hdrs, raw = self._ajax("GET", "/api/ops-tools/npb/template")
        self.assertEqual(code, 200)
        self.assertTrue(hdrs.get("content-type", "").startswith("text/csv"))
        self.assertIn("npb-policies-template.csv",
                      hdrs.get("content-disposition", ""))
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        text = raw.decode("utf-8-sig")
        self.assertIn("采集点过滤类型", text)
        self.assertIn("#填写说明", text)

        # format=xlsx：无 env 静态模板
        code, hdrs, raw = self._ajax(
            "GET", "/api/ops-tools/npb/template?format=xlsx")
        self.assertEqual(code, 200)
        self.assertEqual(hdrs.get("content-type"), server._OPT_NPB_XLSX_MIME)
        self.assertIn("npb-policies-template.xlsx",
                      hdrs.get("content-disposition", ""))
        wb = read_xlsx(raw)
        self.assertEqual(set(s["name"] for s in wb["sheets"]),
                         set(REQUIRED_VISIBLE_SHEETS) | {"候选项"})
        self.assertTrue(any(sh["validations"] for sh in wb["sheets"]
                            if sh["name"] in TYPE_SHEETS))

        # format=xlsx&env=<env>：下拉候选项来自当前环境
        with self._fake_find_env(), \
                mock.patch.object(server, "_opt_npb_fetch_resources",
                                  return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries",
                                  return_value=ENTRIES):
            code, hdrs, raw = self._ajax(
                "GET", "/api/ops-tools/npb/template?format=xlsx&env=e1")
        self.assertEqual(code, 200)
        self.assertEqual(hdrs.get("content-type"), server._OPT_NPB_XLSX_MIME)
        wb_env = read_xlsx(raw)
        hidden = "\n".join(hidden_candidate_cells(wb_env))
        self.assertIn("agent1", hidden)
        self.assertIn("prod2", hidden)

        # 显式 env 不存在时拒绝（400）
        with self._fake_find_env():
            code, hdrs, raw = self._ajax(
                "GET", "/api/ops-tools/npb/template?format=xlsx&env=ghost")
        self.assertEqual(code, 400)
        self.assertIn("环境", raw.decode("utf-8", "replace"))

    def test_export_route_default_csv_and_xlsx(self):
        policies = [{
            "NAME": "路由导出-工作负载", "SRC_TYPE": 3, "SRC_SUB_TYPE": 32,
            "SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
            "SRC_POD_GROUP_ID": [31], "NPB_TUNNEL_ID": 81,
            "TAP_TYPE": 3, "DIRECTION": 2, "STATE": 0,
        }]

        def fake_npb_data(env, path=None, *args, **kwargs):
            return policies if path and "npb-policies" in str(path) else []

        with self._fake_find_env(), \
                mock.patch.object(server, "_npb_data",
                                  side_effect=fake_npb_data), \
                mock.patch.object(server, "_opt_npb_fetch_resources",
                                  return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries",
                                  return_value=ENTRIES):
            code, hdrs, raw = self._ajax(
                "GET", "/api/ops-tools/npb/export?env=e1")
            self.assertEqual(code, 200)
            self.assertTrue(hdrs.get("content-type", "").startswith("text/csv"))
            self.assertIn("npb-policies-e1-", hdrs.get("content-disposition", ""))
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            self.assertIn("路由导出-工作负载", raw.decode("utf-8-sig"))

            code, hdrs, raw = self._ajax(
                "GET", "/api/ops-tools/npb/export?env=e1&format=xlsx")
            self.assertEqual(code, 200)
            self.assertEqual(hdrs.get("content-type"),
                             server._OPT_NPB_XLSX_MIME)
            self.assertIn(".xlsx", hdrs.get("content-disposition", ""))
            wb = read_xlsx(raw)
            _h, rows = sheet_table(sheet_by_name(wb, "工作负载"))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][1]["策略名称"], "路由导出-工作负载")
            _ah, adv_rows = sheet_table(sheet_by_name(wb, ADVANCED_SHEET))
            self.assertEqual(len(adv_rows), 1)
            self.assertEqual(adv_rows[0][1]["流量方向"], "采集点→对端")
            self.assertEqual(adv_rows[0][1]["状态"], "禁用")

        with self._fake_find_env():
            code, hdrs, raw = self._ajax(
                "GET", "/api/ops-tools/npb/export?env=ghost")
        self.assertEqual(code, 400)

    def test_import_route_xlsx_and_csv_payloads_and_rejections(self):
        xlsx_bytes = build_policy_workbook({
            "工作负载": [{
                "策略名称": "路由导入策略", "容器集群": "prod",
                "命名空间": "default", "工作负载": "web",
                "分发点": "tun1",
            }],
        }, [])
        b64 = xlsx_b64(xlsx_bytes)
        captured = {}
        p1, p2 = self._fake_job(captured)
        with self._fake_find_env(), p1, p2:
            code, hdrs, raw = self._ajax("POST", "/api/ops-tools/npb/import", {
                "env": "e1", "data_base64": b64,
                "file_name": "策略.xlsx", "dry_run": True,
                "delay_seconds": 0,
            })
        self.assertEqual(code, 200, raw[:300])
        result = json.loads(raw.decode("utf-8"))
        self.assertTrue(result.get("ok"))
        self.assertEqual(captured.get("kind"), "npb_import")
        self.assertEqual(captured.get("env_id"), "e1")
        self.assertTrue(captured.get("dry_run"))
        self.assertTrue(captured.get("worker_dry_run"))
        self.assertIsInstance(captured.get("payload"), (bytes, bytearray))
        self.assertEqual(bytes(captured["payload"]), bytes(xlsx_bytes))

        # CSV 仍走 data 文本路径
        csv_text = server._opt_npb_template_csv()
        captured2 = {}
        q1, q2 = self._fake_job(captured2)
        with self._fake_find_env(), q1, q2:
            code, hdrs, raw = self._ajax("POST", "/api/ops-tools/npb/import", {
                "env": "e1", "data": csv_text, "dry_run": True,
                "delay_seconds": 0,
            })
        self.assertEqual(code, 200, raw[:300])
        self.assertEqual(captured2.get("payload"), csv_text)
        self.assertIsInstance(captured2.get("payload"), str)

        # 拒绝场景：xls / xlsm / 坏 base64 / 非 xlsx 内容 / 空数据 / 缺 env
        bad_cases = [
            ("xlsm", {"env": "e1", "data_base64": b64,
                      "file_name": "策略.xlsm"}, "xlsm"),
            ("xls", {"env": "e1", "data_base64": b64,
                     "file_name": "策略.xls"}, "xls"),
            ("bad-base64", {"env": "e1", "data_base64": "@@@notbase64@@@",
                            "file_name": "a.xlsx"}, "无效"),
            ("not-xlsx", {"env": "e1",
                          "data_base64": base64.b64encode(b"plain text").decode(),
                          "file_name": "a.xlsx"}, "xlsx"),
            ("empty-b64", {"env": "e1", "data_base64": "",
                           "file_name": "a.xlsx"}, "xlsx"),
            ("dict-b64", {"env": "e1", "data_base64": {"x": 1},
                          "file_name": "a.xlsx"}, "无效"),
            ("missing-env", {"env": "ghost", "data_base64": b64,
                             "file_name": "a.xlsx"}, "环境"),
            ("missing-data", {"env": "e1", "file_name": "a.xlsx"}, "上传"),
        ]
        for label, body, needle in bad_cases:
            with self.subTest(case=label):
                called = {}
                r1, r2 = self._fake_job(called)
                with self._fake_find_env(), r1, r2:
                    code, hdrs, raw = self._ajax(
                        "POST", "/api/ops-tools/npb/import", body)
                self.assertEqual(code, 400, "%s -> %s" % (label, raw[:200]))
                self.assertIn(needle, raw.decode("utf-8", "replace").lower()
                              if needle == "xlsm" or needle == "xls"
                              else raw.decode("utf-8", "replace"))
                self.assertEqual(called, {}, "rejected payload must not start job")


if __name__ == "__main__":
    unittest.main(verbosity=2)
