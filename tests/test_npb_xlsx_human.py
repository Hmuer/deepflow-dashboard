"""Black-box acceptance tests for the simplified 0.406 NPB Excel workflow.

0.406 Excel workbooks are for simple batch creation of *basic fields* only:
9 sheets (说明 + six collector-filter type sheets + 示例 + hidden 候选项), no
「高级设置」sheet and no peer-filter columns.  CSV remains the full-featured
format (peer filtering, direction/action/state/collectors/etc.) and keeps its
legacy compatibility.  Tests use stdlib zipfile/ElementTree to inspect and
mutate workbooks independently of server internals; CSV compatibility is
smoke-checked here and fully covered by the existing CSV test modules.
"""

import base64
import csv
import html as html_lib
import http.client
import inspect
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


# 0.406 workbook contract: sheet names imply the collector-filter type and the
# type sheets only carry basic fields (no peer columns, no peer port).
TYPE_SHEET_HEADERS = {
    "工作负载": (
        "策略名称", "容器集群", "命名空间", "工作负载", "协议", "端口",
        "分发点", "流量标签",
    ),
    "云主机": (
        "策略名称", "VPC", "云主机", "协议", "端口", "分发点", "流量标签",
    ),
    "IP地址": (
        "策略名称", "IP", "协议", "端口", "分发点", "流量标签",
    ),
    "子网": (
        "策略名称", "VPC", "子网", "协议", "端口", "分发点", "流量标签",
    ),
    "容器服务": (
        "策略名称", "容器集群", "命名空间", "容器服务", "协议", "端口",
        "分发点", "流量标签",
    ),
    "容器POD": (
        "策略名称", "容器集群", "命名空间", "Pod", "协议", "端口",
        "分发点", "流量标签",
    ),
}
TYPE_SHEETS = tuple(TYPE_SHEET_HEADERS.keys())
REQUIRED_VISIBLE_SHEETS = ("说明",) + TYPE_SHEETS + ("示例",)
HIDDEN_SHEET = "候选项"
ALL_SHEETS = REQUIRED_VISIBLE_SHEETS + (HIDDEN_SHEET,)
REMOVED_ADV_SHEET = "高级设置"
CANDIDATE_HEADERS = (
    "集群", "命名空间", "工作负载", "VPC", "云主机", "子网", "容器服务",
    "Pod", "分发点",
)
PROTOCOL_VALUES = (
    "TCP", "UDP", "ICMP", "GRE", "ESP", "AH", "ICMPv6", "SCTP", "IPv6",
    "非IP", "任意",
)

# 0.404 legacy headers: every old type sheet had peer columns; old workbooks
# also carried a visible 「高级设置」sheet.
OLD_404_TYPE_HEADERS = {
    "工作负载": (
        "策略名称", "容器集群", "命名空间", "工作负载", "对端类型", "对端资源",
        "协议", "端口", "对端端口", "分发点", "流量标签",
    ),
    "云主机": (
        "策略名称", "VPC", "云主机", "对端类型", "对端资源", "协议", "端口",
        "对端端口", "分发点", "流量标签",
    ),
    "IP地址": (
        "策略名称", "IP", "对端类型", "对端资源", "协议", "端口", "对端端口",
        "分发点", "流量标签",
    ),
    "子网": (
        "策略名称", "VPC", "子网", "对端类型", "对端资源", "协议", "端口",
        "对端端口", "分发点", "流量标签",
    ),
    "容器服务": (
        "策略名称", "容器集群", "命名空间", "容器服务", "对端类型", "对端资源",
        "协议", "端口", "对端端口", "分发点", "流量标签",
    ),
    "容器POD": (
        "策略名称", "容器集群", "命名空间", "Pod", "对端类型", "对端资源",
        "协议", "端口", "对端端口", "分发点", "流量标签",
    ),
}

# Import-time defaults used when an Excel-created policy is resolved.
DEFAULT_DIRECTION = 1
DEFAULT_DISTRIBUTE = 1
DEFAULT_STATE = 1
DEFAULT_VTAP_TYPE = 1
DEFAULT_TAP_TYPE = 3
DEFAULT_TEAM_ID = 1
DEFAULT_BUSINESS_ID = 1
DEFAULT_VNI = "0"

# Resource inventory for env template/export/import tests.  Collector / network
# location entries are deliberately present to prove 0.406 ignores them.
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

_XLSX_RECORD_PARAMS = inspect.signature(
    server._opt_npb_xlsx_records).parameters


# ---------------------------------------------------------------------------
# Independent stdlib XLSX reader / mutator
# ---------------------------------------------------------------------------

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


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
    headers = [sheet_cell(sheet, header_row, c)
               for c in range(1, sheet["max_col"] + 1)]
    rows = []
    for r in range(header_row + 1, sheet["max_row"] + 1):
        vals = {headers[c - 1]: sheet_cell(sheet, r, c)
                for c in range(1, len(headers) + 1)}
        if any(str(v).strip() for v in vals.values()):
            rows.append((r, vals))
    return headers, rows


def column_of(sheet, header):
    headers = [sheet_cell(sheet, 1, c)
               for c in range(1, sheet["max_col"] + 1)]
    try:
        return headers.index(header) + 1
    except ValueError:
        raise AssertionError("header %r not found; headers=%r"
                             % (header, headers))


def _update_sheet_xml(xml_bytes, updates):
    """Apply {(row, col): value} updates to a worksheet XML.

    String cells are written as inlineStr.  A value of None removes the cell;
    a dict {"formula": ..., "cached": ...} writes an Excel formula cell.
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


def build_policy_workbook(type_rows=None, template=None, type_start_row=2):
    """Build a test workbook from the template, writing row dicts by header.

    Cell values may be strings, None (clear the prefilled 流量标签=0) or a dict
    {"formula": "...", "cached": "..."} to inject an Excel formula cell.
    """
    template = template or server._opt_npb_template_xlsx()
    wb = read_xlsx(template)
    updates = {}
    for sheet_name, rows in (type_rows or {}).items():
        sh = sheet_by_name(wb, sheet_name)
        headers = [sheet_cell(sh, 1, c)
                   for c in range(1, sh["max_col"] + 1)]
        col_of = {h: i + 1 for i, h in enumerate(headers)}
        for idx, values in enumerate(rows or []):
            row_num = type_start_row + idx
            for header, value in values.items():
                if header not in col_of:
                    raise AssertionError(
                        "unknown header %r for sheet %r (headers=%r)"
                        % (header, sheet_name, headers))
                updates.setdefault(sheet_name, {})[
                    (row_num, col_of[header])] = value
    return mutate_xlsx(template, updates)


def rename_sheet(data, old_name, new_name):
    wb = read_xlsx(data)
    path = "xl/workbook.xml"
    xml = wb["zip"].read(path).decode("utf-8")
    old = 'name="%s"' % old_name
    if old not in xml:
        raise AssertionError("sheet %r not found in workbook.xml" % old_name)
    return mutate_xlsx(data, replace_entries={
        path: xml.replace(old, 'name="%s"' % new_name, 1)})


def xlsx_b64(data):
    return base64.b64encode(bytes(data)).decode("ascii")


def _strip_tags_lines(fragment):
    """Return visible, non-empty text lines of an HTML fragment."""
    s = re.sub(r"<script.*?</script>", "", fragment, flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", "", s, flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html_lib.unescape(s)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in s.splitlines()]
    return [ln for ln in lines if ln]


def _npb_pane(html):
    """Slice the NPB pane out of ops-npb.html / ops-tools.html."""
    start = html.index('id="pane-npb"')
    ends = [p for p in (html.find('id="pane-', start + 10),
                        html.find('<div class="ot-foot"', start))
            if p > start]
    end = min(ends) if ends else len(html)
    return html[start:end]


def _npb_cards(pane):
    """Return (import_card, export_card) slices for minimal-layout checks."""
    idx_imp = pane.index('class="ot-card npb-import"')
    idx_exp = pane.index('class="ot-card npb-export"')
    return pane[idx_imp:idx_exp], pane[idx_exp:]


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def parse_sqref(sqref):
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
    f = str(formula1 or "").strip()
    if not f:
        return []
    if f.startswith("="):
        f = f[1:].strip()
    if len(f) >= 2 and f[0] == '"' and f[-1] == '"':
        return [x.replace('""', '"').strip()
                for x in f[1:-1].split(",") if x.strip()]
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
    """Dropdown arrow visible, blank allowed, typed values accepted."""
    if str(dv.get("showDropDown", "")).strip().lower() in ("1", "true"):
        return False
    if str(dv.get("allowBlank", "")).strip().lower() not in ("1", "true"):
        return False
    show_err = str(dv.get("showErrorMessage", "")).strip().lower()
    err_style = str(dv.get("errorStyle", "stop")).strip().lower()
    if show_err in ("1", "true") and err_style not in ("warning", "information"):
        return False
    return True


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
            return policies if path and "npb-policies" in str(path) else []

        with mock.patch.object(server, "_npb_data", side_effect=fake_npb_data), \
                mock.patch.object(server, "_opt_npb_fetch_resources",
                                  return_value=({}, [])), \
                mock.patch.object(server, "_opt_npb_entries",
                                  return_value=entries):
            return server._opt_npb_export_xlsx(FAKE_ENV)

    def _records(self, data, entries=None):
        entries = entries or ENTRIES
        kwargs = {}
        if "tap_types" in _XLSX_RECORD_PARAMS:
            kwargs["tap_types"] = entries.get("tap_types")
        return server._opt_npb_xlsx_records(bytes(data), **kwargs)

    def _parse_error(self, data, entries=None, contains=None):
        with self.assertRaises(server.ApiError) as ctx:
            self._records(data, entries)
        message = str(ctx.exception)
        if contains is not None:
            self.assertIn(contains, message)
        return message

    def _assert_shell(self, data):
        self.assertIsInstance(data, (bytes, bytearray))
        self.assertTrue(bytes(data).startswith(b"PK\x03\x04"))
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(bytes(data))))
        wb = read_xlsx(data)
        for required in ("[Content_Types].xml", "_rels/.rels",
                         "xl/workbook.xml", "xl/_rels/workbook.xml.rels"):
            self.assertIn(required, wb["names"])
        for name in wb["names"]:
            if name.endswith(".xml") or name.endswith(".rels"):
                ET.fromstring(wb["zip"].read(name))
        self.assertFalse(any("vba" in n.lower() for n in wb["names"]))
        self.assertNotIn("macroenabled", wb["content_types"].lower())
        visible = [s["name"] for s in wb["sheets"] if s["state"] == "visible"]
        hidden = [s["name"] for s in wb["sheets"] if s["state"] != "visible"]
        self.assertEqual(set(visible), set(REQUIRED_VISIBLE_SHEETS))
        self.assertEqual(set(hidden), {HIDDEN_SHEET})
        self.assertEqual([n for n in visible if n in TYPE_SHEETS],
                         list(TYPE_SHEETS))
        self.assertNotIn(REMOVED_ADV_SHEET, visible)
        return wb

    def _assert_location(self, location, sheet, row):
        self.assertIn(sheet, str(location))
        self.assertRegex(str(location), r"第\s*%d\s*行" % row)

    def _assert_all_agents(self, payload):
        self.assertEqual(payload.get("VTAP_TYPE"), DEFAULT_VTAP_TYPE)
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
                    "DST_POD_SERVICE_NAME", "DST_PORTS"):
            self.assertEqual(_tokens(payload.get(key)), [], key)

    def _assert_import_defaults(self, payload):
        self.assertEqual(payload.get("DIRECTION"), DEFAULT_DIRECTION)
        self.assertEqual(payload.get("DISTRIBUTE"), DEFAULT_DISTRIBUTE)
        self.assertEqual(payload.get("STATE"), DEFAULT_STATE)
        self.assertEqual(payload.get("TAP_TYPE"), DEFAULT_TAP_TYPE)
        self.assertEqual(payload.get("TEAM_ID"), DEFAULT_TEAM_ID)
        self.assertEqual(payload.get("BUSINESS_ID"), DEFAULT_BUSINESS_ID)
        self.assertIn(payload.get("PAYLOAD_SLICE"), (None, "", 0, "0"))
        self._assert_all_agents(payload)
        self._assert_peer_empty(payload)


class NpbXlsxTemplateTests(NpbXlsxHumanTestCase):
    def test_template_has_9_sheets_basic_headers_and_no_legacy_parts(self):
        for label, data in (("static", server._opt_npb_template_xlsx()),
                            ("env", self._env_template_xlsx())):
            with self.subTest(variant=label):
                wb = self._assert_shell(data)
                for sheet_name, expected in TYPE_SHEET_HEADERS.items():
                    sh = sheet_by_name(wb, sheet_name)
                    headers = [sheet_cell(sh, 1, c)
                               for c in range(1, sh["max_col"] + 1)]
                    self.assertEqual(headers, list(expected))
                    for h in headers:
                        for bad in ("对端", "高级", "采集器", "网络位置",
                                    "流量方向", "流量处理", "状态",
                                    "Payload"):
                            self.assertNotIn(bad, h)
                self.assertEqual(
                    [s["name"] for s in wb["sheets"]],
                    ["说明"] + list(TYPE_SHEETS) + ["示例", HIDDEN_SHEET])
                cand = sheet_by_name(wb, HIDDEN_SHEET)
                self.assertEqual(
                    [sheet_cell(cand, 1, c)
                     for c in range(1, cand["max_col"] + 1)],
                    list(CANDIDATE_HEADERS))

    def test_template_has_no_prefilled_rows_and_validations_cover_500(self):
        # 0.407: 模板不再写入 流量标签=0 预填行；类型 Sheet 只有表头，
        # 第 2 行起为空，但数据验证仍覆盖第 2~500 行。
        for label, data in (("static", server._opt_npb_template_xlsx()),
                            ("env", self._env_template_xlsx())):
            wb = read_xlsx(data)
            for sheet_name, expected in TYPE_SHEET_HEADERS.items():
                sh = sheet_by_name(wb, sheet_name)
                headers = list(expected)
                with self.subTest(variant=label, sheet=sheet_name):
                    self.assertLessEqual(
                        sh["max_row"], 2,
                        "type sheet must only contain header row")
                    for row in range(2, 103):
                        for idx, header in enumerate(headers, 1):
                            self.assertEqual(
                                str(sheet_cell(sh, row, idx)).strip(), "",
                                "%s row %d must be empty" % (header, row))
                    _h, rows = sheet_table(sh)
                    self.assertEqual(rows, [])
                    for idx, header in enumerate(headers, 1):
                        matches = [
                            dv for dv in sh["validations"]
                            if validation_covers(dv, 2, idx)
                            and validation_covers(dv, 500, idx)]
                        self.assertTrue(
                            matches,
                            "validation must cover rows 2..500 for %s!%s"
                            % (sheet_name, header))
                        self.assertTrue(
                            any(any(r2 >= 500 for _r1, c1, r2, c2
                                    in parse_sqref(dv.get("sqref"))
                                    if c1 <= idx <= c2)
                                for dv in matches),
                            "sqref must reach row 500 for %s!%s"
                            % (sheet_name, header))

    def test_example_instruction_and_hidden_candidate_sheets(self):
        wb = read_xlsx(server._opt_npb_template_xlsx())
        ex = sheet_by_name(wb, "示例")
        ex_text = "\n".join(str(v) for v in ex["cells"].values()
                            if str(v).strip())
        self.assertIn("示例", ex_text)
        for t in TYPE_SHEETS:
            self.assertIn(t, ex_text)
        self.assertIn("不支持对端过滤", ex_text)
        self.assertIn("高级设置", ex_text)
        self.assertIn("CSV", ex_text)

        instr = sheet_by_name(wb, "说明")
        instr_text = "\n".join(str(v) for v in instr["cells"].values()
                               if str(v).strip())
        for keyword in ("基础字段", "不支持对端过滤", "没有「高级设置」",
                        "CSV", "默认", "公式", "5000", "10MB", "0.404",
                        "重新下载", "第 2 行", "流量标签留空"):
            self.assertIn(keyword, instr_text)
        self.assertRegex(instr_text, r"从第\s*2\s*行开始填写|第\s*2\s*行起填写")
        self.assertRegex(instr_text, r"流量标签留空\s*=\s*0")
        for stale in ("前 100 行预填", "第 2–101 行", "第 2-101 行"):
            self.assertNotIn(stale, instr_text)

        cand = sheet_by_name(wb, HIDDEN_SHEET)
        self.assertIn(cand["state"], ("hidden", "veryHidden"))
        self.assertEqual([sheet_cell(cand, 1, c)
                          for c in range(1, cand["max_col"] + 1)],
                         list(CANDIDATE_HEADERS))

    def test_static_template_validations_only_protocol_and_manual_fill(self):
        def boom(*args, **kwargs):
            raise AssertionError("static template must not fetch env resources")

        with mock.patch.object(server, "_npb_data", side_effect=boom), \
                mock.patch.object(server, "_opt_npb_fetch_resources",
                                  side_effect=boom), \
                mock.patch.object(server, "_opt_npb_entries",
                                  side_effect=boom):
            data = server._opt_npb_template_xlsx()
        wb = read_xlsx(data)
        self.assertEqual(wb["defined"], {})
        instr = "\n".join(str(v) for v in
                          sheet_by_name(wb, "说明")["cells"].values()
                          if str(v).strip())
        self.assertIn("未指定环境", instr)
        for sheet_name, expected in TYPE_SHEET_HEADERS.items():
            with self.subTest(sheet=sheet_name):
                sh = sheet_by_name(wb, sheet_name)
                list_dvs = [dv for dv in sh["validations"]
                            if dv.get("type") == "list"]
                self.assertEqual(len(list_dvs), 1)
                self.assertIn("协议", expected)
                dv = validation_for_column(wb, sheet_name, "协议", row=2)
                values = resolve_validation_values(wb, dv.get("formula1"))
                for proto in ("TCP", "UDP", "ICMP", "GRE"):
                    self.assertIn(proto, values)
                self.assertTrue(manual_input_allowed(dv), dv)
                self.assertTrue(validation_covers(
                    dv, 500, column_of(sh, "协议")))
                self.assertTrue(any(d.get("prompt") for d in sh["validations"]))

    def test_env_template_candidates_only_source_resources(self):
        data = self._env_template_xlsx()
        wb = read_xlsx(data)
        cand = sheet_by_name(wb, HIDDEN_SHEET)
        self.assertEqual([sheet_cell(cand, 1, c)
                          for c in range(1, cand["max_col"] + 1)],
                         list(CANDIDATE_HEADERS))
        hidden_text = "\n".join(str(v) for v in cand["cells"].values()
                                if str(v).strip())
        for expected in ("prod", "prod2", "default", "ns2", "web",
                         "vpc1", "vpc2", "vm1", "vm2", "sub1", "svc1",
                         "pod1", "tun1"):
            self.assertIn(expected, hidden_text)
        for forbidden in ("agent1", "agent2", "group1", "group2", "全部",
                          "云网络", "测试网络位置", "waf"):
            self.assertNotIn(forbidden, hidden_text)
        self.assertEqual(set(wb["defined"]), {
            "npb_clusters", "npb_namespaces", "npb_workloads", "npb_vpcs",
            "npb_vms", "npb_subnets", "npb_services", "npb_pods",
            "npb_tunnels",
        })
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
        ]
        for sheet_name, header, needle in checks:
            with self.subTest(sheet=sheet_name, column=header):
                sh = sheet_by_name(wb, sheet_name)
                dv = validation_for_column(wb, sheet_name, header, row=2)
                values = resolve_validation_values(wb, dv.get("formula1"))
                self.assertTrue(
                    any(needle == v or needle in v for v in values),
                    "candidate %r missing from %s!%s: %r"
                    % (needle, sheet_name, header, values))
                self.assertTrue(manual_input_allowed(dv), dv)
                self.assertTrue(validation_covers(
                    dv, 500, column_of(sh, header)))
        for sheet_name in TYPE_SHEETS:
            dv = validation_for_column(wb, sheet_name, "协议", row=2)
            values = resolve_validation_values(wb, dv.get("formula1"))
            for proto in ("TCP", "UDP", "ICMP", "GRE"):
                self.assertIn(proto, values)
            self.assertTrue(manual_input_allowed(dv), dv)
        self.assertFalse(any("collector" in k or "tap" in k
                             for k in wb["defined"]))


class NpbXlsxImportTests(NpbXlsxHumanTestCase):
    def _basic_rows(self):
        return {
            "工作负载": [{
                "策略名称": "xlsx-工作负载", "容器集群": "prod",
                "命名空间": "default", "工作负载": "web",
                "协议": "TCP", "端口": "80,443", "分发点": "tun1",
                "流量标签": "9",
            }],
            "云主机": [{
                "策略名称": "xlsx-云主机", "VPC": "vpc1",
                "云主机": "vm1; vm2", "协议": "UDP", "端口": "53",
                "分发点": "tun1", "流量标签": "1",
            }],
            "IP地址": [{
                "策略名称": "xlsx-IP", "IP": "10.1.1.1; 10.1.1.2",
                "分发点": "tun1",
            }],
            "子网": [{
                "策略名称": "xlsx-子网", "VPC": "vpc1",
                "子网": "sub1", "协议": "TCP", "端口": "80",
                "分发点": "tun1",
            }],
            "容器服务": [{
                "策略名称": "xlsx-服务", "容器集群": "prod",
                "命名空间": "default", "容器服务": "svc1",
                "分发点": "tun1", "流量标签": None,
            }],
            "容器POD": [{
                "策略名称": "xlsx-Pod", "容器集群": "prod",
                "命名空间": "default", "Pod": "pod1",
                "分发点": "tun1",
            }],
        }

    def test_all_six_type_sheets_basic_fields_and_import_defaults(self):
        data = build_policy_workbook(self._basic_rows())
        records = self._records(data)
        errors = [r for r in records if r.get("error")]
        self.assertEqual(errors, [])
        self.assertEqual(len(records), 6)
        by_name = {r["name"]: r for r in records}
        self._assert_location(by_name["xlsx-工作负载"]["location"], "工作负载", 2)
        self._assert_location(by_name["xlsx-云主机"]["location"], "云主机", 2)
        self._assert_location(by_name["xlsx-IP"]["location"], "IP地址", 2)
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
        self.assertEqual(wl["PROTOCOL"], 6)
        self.assertEqual(set(_tokens(wl["SRC_PORTS"])), {"80", "443"})
        self.assertEqual(wl["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(wl["VNI"]), "9")
        self._assert_import_defaults(wl)

        vm = payloads["xlsx-云主机"]
        self.assertEqual((vm["SRC_TYPE"], vm["SRC_SUB_TYPE"]), (1, 11))
        self.assertEqual(vm["SRC_EPC_ID"], 51)
        self.assertEqual(vm["SRC_VM_ID"], [41, 42])
        self.assertEqual(vm["PROTOCOL"], 17)
        self.assertEqual(set(_tokens(vm["SRC_PORTS"])), {"53"})
        self.assertEqual(vm["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(vm["VNI"]), "1")
        self._assert_import_defaults(vm)

        ip = payloads["xlsx-IP"]
        self.assertEqual((ip["SRC_TYPE"], ip["SRC_SUB_TYPE"]), (2, 22))
        self.assertEqual(set(_tokens(ip["SRC_IP"])), {"10.1.1.1", "10.1.1.2"})
        self.assertIn(ip.get("PROTOCOL"), (None, "", 0, "0"))
        self.assertEqual(ip["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(ip["VNI"]), "0")
        self._assert_import_defaults(ip)

        subnet = payloads["xlsx-子网"]
        self.assertEqual((subnet["SRC_TYPE"], subnet["SRC_SUB_TYPE"]), (2, 21))
        self.assertEqual(subnet["SRC_EPC_ID"], 51)
        self.assertEqual(subnet["SRC_VL2_ID"], [61])
        self.assertEqual(subnet["PROTOCOL"], 6)
        self.assertEqual(set(_tokens(subnet["SRC_PORTS"])), {"80"})
        self.assertEqual(subnet["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(subnet["VNI"]), "0")
        self._assert_import_defaults(subnet)

        svc = payloads["xlsx-服务"]
        self.assertEqual((svc["SRC_TYPE"], svc["SRC_SUB_TYPE"]), (3, 31))
        self.assertEqual(svc["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(svc["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(svc["SRC_POD_SERVICE_ID"], [35])
        self.assertEqual(svc["SRC_POD_SERVICE_NAME"], ["svc1"])
        self.assertIn(svc.get("PROTOCOL"), (None, "", 0, "0"))
        self.assertEqual(svc["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(svc["VNI"]), "0")
        self._assert_import_defaults(svc)

        pod = payloads["xlsx-Pod"]
        self.assertEqual((pod["SRC_TYPE"], pod["SRC_SUB_TYPE"]), (3, 33))
        self.assertEqual(pod["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(pod["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(pod["SRC_POD_ID"], [37])
        self.assertIn(pod.get("PROTOCOL"), (None, "", 0, "0"))
        self.assertEqual(pod["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(pod["VNI"]), "0")
        self._assert_import_defaults(pod)

    def test_blank_default_and_template_rows_are_skipped(self):
        for label, data in (("static", server._opt_npb_template_xlsx()),
                            ("env", self._env_template_xlsx())):
            with self.subTest(variant=label):
                message = self._parse_error(data)
                self.assertIn("没有可导入的数据行", message)
                self.assertIn("策略名称", message)

        data = build_policy_workbook({"工作负载": [{
            "策略名称": "唯一策略", "容器集群": "prod",
            "命名空间": "default", "工作负载": "web",
            "分发点": "tun1",
        }]})
        records = self._records(data)
        self.assertEqual(len(records), 1)
        self.assertFalse(records[0].get("error"))
        self.assertEqual(records[0]["name"], "唯一策略")
        payload = server._opt_npb_resolve_policy(records[0]["item"], ENTRIES)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(str(payload["VNI"]), "0")
        self._assert_import_defaults(payload)

        # 仅填非默认流量标签但漏填策略名称：不是默认行，必须报策略名称错误。
        bad = build_policy_workbook({"工作负载": [{
            "策略名称": "", "流量标签": "5"}]})
        records = self._records(bad)
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0].get("error"))
        self._assert_location(records[0].get("location"), "工作负载", 2)
        self.assertIn("策略名称", records[0]["error"])

    def test_required_fields_and_row_errors_all_six_types(self):
        data = build_policy_workbook({
            "工作负载": [
                {"策略名称": "e1", "工作负载": "web", "分发点": "tun1"},
                {"策略名称": "e2", "容器集群": "prod",
                 "命名空间": "default", "工作负载": "web"},
                {"策略名称": "", "容器集群": "prod",
                 "命名空间": "default", "工作负载": "web",
                 "分发点": "tun1"},
                {"策略名称": "ok-wl", "容器集群": "prod",
                 "命名空间": "default", "工作负载": "web",
                 "分发点": "tun1"},
            ],
            "云主机": [
                {"策略名称": "e3", "VPC": "vpc1", "分发点": "tun1"},
                {"策略名称": "e4", "云主机": "vm1", "分发点": "tun1"},
            ],
            "IP地址": [
                {"策略名称": "e5", "分发点": "tun1"},
                {"策略名称": "e6", "IP": "10.1.1.1"},
            ],
            "子网": [
                {"策略名称": "e7", "分发点": "tun1"},
            ],
            "容器服务": [
                {"策略名称": "e8", "容器集群": "prod",
                 "命名空间": "default", "分发点": "tun1"},
            ],
            "容器POD": [
                {"策略名称": "e9", "容器集群": "prod",
                 "命名空间": "default", "分发点": "tun1"},
            ],
        })
        records = self._records(data)
        ok = [r for r in records if not r.get("error")]
        errors = [r for r in records if r.get("error")]
        self.assertEqual([r["name"] for r in ok], ["ok-wl"])
        self._assert_location(ok[0]["location"], "工作负载", 5)
        self.assertEqual(len(errors), 10)

        def find(sheet, row, needles):
            matches = [r for r in errors
                       if sheet in str(r.get("location"))
                       and re.search(r"第\s*%d\s*行" % row,
                                     str(r.get("location")))
                       and any(n in str(r.get("error")) for n in needles)]
            self.assertTrue(matches, "missing error %s row %d (%r): %r"
                            % (sheet, row, needles, errors))
            return matches[0]

        find("工作负载", 2, ("容器集群", "命名空间", "容器"))
        find("工作负载", 3, ("分发点",))
        find("工作负载", 4, ("策略名称",))
        find("云主机", 2, ("云主机",))
        find("云主机", 3, ("VPC",))
        find("IP地址", 2, ("IP",))
        find("IP地址", 3, ("分发点",))
        find("子网", 2, ("子网",))
        find("容器服务", 2, ("服务",))
        find("容器POD", 2, ("Pod", "POD"))

        payload = server._opt_npb_resolve_policy(ok[0]["item"], ENTRIES)
        self.assertEqual(payload["SRC_POD_GROUP_ID"], [31])
        self._assert_import_defaults(payload)

    def test_duplicate_policy_unknown_columns_and_unknown_sheet(self):
        data = build_policy_workbook({
            "工作负载": [
                {"策略名称": "dup", "容器集群": "prod",
                 "命名空间": "default", "工作负载": "web",
                 "分发点": "tun1"},
                {"策略名称": "dup", "容器集群": "prod",
                 "命名空间": "default", "工作负载": "web",
                 "分发点": "tun1"},
                {"策略名称": "cross", "容器集群": "prod",
                 "命名空间": "default", "工作负载": "web",
                 "分发点": "tun1"},
            ],
            "云主机": [
                {"策略名称": "cross", "VPC": "vpc1",
                 "云主机": "vm1", "分发点": "tun1"},
            ],
        })
        records = self._records(data)
        ok = [r for r in records if not r.get("error")]
        errors = [r for r in records if r.get("error")]
        self.assertEqual({r["name"] for r in ok}, {"dup", "cross"})
        self.assertEqual({r["name"] for r in errors}, {"dup", "cross"})
        err_same = [r for r in errors if r["name"] == "dup"][0]
        self._assert_location(err_same["location"], "工作负载", 3)
        self.assertIn("重复", err_same["error"])
        self.assertIn("第 2 行", err_same["error"])
        err_cross = [r for r in errors if r["name"] == "cross"][0]
        self._assert_location(err_cross["location"], "云主机", 2)
        self.assertIn("重复", err_cross["error"])

        tpl = server._opt_npb_template_xlsx()
        unknown_col = mutate_xlsx(tpl, {"工作负载": {(1, 9): "额外列"}})
        with self.assertRaises(server.ApiError) as ctx:
            self._records(unknown_col)
        self.assertIn("额外列", str(ctx.exception))
        self.assertIn("工作负载", str(ctx.exception))

        dup_col = mutate_xlsx(tpl, {"工作负载": {(1, 9): "工作负载"}})
        with self.assertRaises(server.ApiError) as ctx:
            self._records(dup_col)
        self.assertIn("重复", str(ctx.exception))
        self.assertIn("工作负载", str(ctx.exception))

        dup_alias = mutate_xlsx(tpl, {
            "工作负载": {(1, 9): "采集点过滤工作负载"}})
        with self.assertRaises(server.ApiError) as ctx:
            self._records(dup_alias)
        self.assertIn("重复", str(ctx.exception))

        unknown_sheet = rename_sheet(tpl, "示例", "未知表")
        with self.assertRaises(server.ApiError) as ctx:
            self._records(unknown_sheet)
        self.assertIn("未知表", str(ctx.exception))
        self.assertIn("无法识别", str(ctx.exception))

    def test_old_404_peer_columns_and_advanced_sheet_rejected(self):
        tpl = server._opt_npb_template_xlsx()
        for sheet_name, old_headers in OLD_404_TYPE_HEADERS.items():
            with self.subTest(sheet=sheet_name):
                updates = {sheet_name: {
                    (1, i + 1): header
                    for i, header in enumerate(old_headers)}}
                data = mutate_xlsx(tpl, updates)
                message = self._parse_error(data, contains="对端")
                self.assertIn("重新下载", message)
                self.assertIn("CSV", message)

        for extra in ("对端类型", "对端资源", "对端端口", "对端过滤类型",
                      "对端过滤IP"):
            with self.subTest(column=extra):
                updates = {"工作负载": {(1, 9): extra, (2, 9): "x"}}
                self._parse_error(mutate_xlsx(tpl, updates), contains="对端")

        adv = rename_sheet(tpl, "示例", REMOVED_ADV_SHEET)
        message = self._parse_error(adv, contains="高级设置")
        self.assertIn("CSV", message)

    def test_formula_cells_rejected_but_ignored_sheets_allowed(self):
        formula_book = build_policy_workbook({"工作负载": [{
            "策略名称": {"formula": "1+1", "cached": "2"},
            "容器集群": "prod", "命名空间": "default",
            "工作负载": "web", "分发点": "tun1",
        }]})
        message = self._parse_error(formula_book, contains="公式")
        self.assertIn("工作负载", message)

        # 说明 / 示例 / 隐藏候选项里的公式不参与导入校验。
        good = build_policy_workbook({"工作负载": [{
            "策略名称": "ok-formula-ignored", "容器集群": "prod",
            "命名空间": "default", "工作负载": "web",
            "分发点": "tun1",
        }]})
        f = {"formula": "1+1", "cached": "2"}
        decorated = mutate_xlsx(good, {
            "示例": {(2, 1): f},
            "说明": {(2, 1): f},
            HIDDEN_SHEET: {(2, 1): f},
        })
        records = self._records(decorated)
        self.assertEqual(len(records), 1)
        self.assertFalse(records[0].get("error"))
        self.assertEqual(records[0]["name"], "ok-formula-ignored")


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

    def test_oversize_file_entries_rows_and_unzipped_rejected(self):
        huge = b"PK\x03\x04" + b"0" * (10 * 1024 * 1024 + 1)
        self._parse_error(huge, contains="10MB")

        tpl = server._opt_npb_template_xlsx()
        extra = {"xl/media/f%03d.bin" % i: b"x" for i in range(210)}
        self._parse_error(mutate_xlsx(tpl, add_entries=extra), contains="部件")

        # 0.407 模板不再预填 6×100 行，需要写入超过约 6000 个可见行才会触发限制。
        pad = [{"流量标签": "0"} for _ in range(6100)]
        big_rows = build_policy_workbook(
            {"工作负载": pad}, template=tpl, type_start_row=2)
        self._parse_error(big_rows, contains="行数")

        bloated = mutate_xlsx(
            tpl, add_entries={"xl/media/big.bin": b"\0" * (31 * 1024 * 1024)})
        self._parse_error(bloated, contains="解压")


class NpbXlsxExportTests(NpbXlsxHumanTestCase):
    def _policies(self):
        return [
            {
                "NAME": "导出-工作负载", "SRC_TYPE": 3, "SRC_SUB_TYPE": 32,
                "SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
                "SRC_POD_GROUP_ID": [31], "SRC_PORTS": "80,443",
                "DST_TYPE": 2, "DST_SUB_TYPE": 22,
                "DST_IP": ["198.51.100.7"], "DST_PORTS": "8080",
                "PROTOCOL": 6, "DIRECTION": 2, "DISTRIBUTE": 0,
                "NPB_TUNNEL_ID": 81, "VNI": "9",
                "VTAP_TYPE": 2, "VTAP_GROUP_IDS": [95],
                "PAYLOAD_SLICE": 128, "STATE": 0, "TAP_TYPE": 7,
                "TEAM_ID": 2, "BUSINESS_ID": 3,
            },
            {
                "NAME": "导出-云主机", "SRC_TYPE": 1, "SRC_SUB_TYPE": 11,
                "SRC_EPC_ID": 51, "SRC_VM_ID": [41, 42],
                "DST_TYPE": 1, "DST_SUB_TYPE": 11, "DST_EPC_ID": 52,
                "DST_VM_ID": [43], "PROTOCOL": 17, "SRC_PORTS": "53",
                "NPB_TUNNEL_ID": 81, "DIRECTION": 2, "DISTRIBUTE": 0,
                "STATE": 0, "TAP_TYPE": 7, "TEAM_ID": 2, "BUSINESS_ID": 3,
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
                "DST_VL2_ID": [62], "PROTOCOL": 6, "SRC_PORTS": "80",
                "NPB_TUNNEL_ID": 81,
            },
            {
                "NAME": "导出-服务", "SRC_TYPE": 3, "SRC_SUB_TYPE": 31,
                "SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
                "SRC_POD_SERVICE_ID": [35],
                "DST_TYPE": 3, "DST_SUB_TYPE": 32,
                "DST_POD_CLUSTER_ID": 12, "DST_POD_NAMESPACE_ID": 22,
                "DST_POD_GROUP_ID": [32], "NPB_TUNNEL_ID": 81,
                "VTAP_TYPE": 2, "VTAP_GROUP_IDS": [95],
                "DIRECTION": 2, "DISTRIBUTE": 0, "STATE": 0,
                "TAP_TYPE": 3, "VNI": "3",
            },
            {
                "NAME": "导出-Pod", "SRC_TYPE": 3, "SRC_SUB_TYPE": 33,
                "SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
                "SRC_POD_ID": [37],
                "DST_TYPE": 3, "DST_SUB_TYPE": 31,
                "DST_POD_CLUSTER_ID": 12, "DST_POD_NAMESPACE_ID": 22,
                "DST_POD_SERVICE_ID": [36], "NPB_TUNNEL_ID": 81,
                "VNI": "4",
            },
        ]

    def test_export_basic_fields_discards_peer_and_advanced(self):
        policies = self._policies()
        data = self._export_xlsx(policies)
        wb = self._assert_shell(data)
        self.assertFalse(any(sh["formulas"] for sh in wb["sheets"]))
        for sheet_name, expected in TYPE_SHEET_HEADERS.items():
            with self.subTest(sheet=sheet_name):
                sh = sheet_by_name(wb, sheet_name)
                headers = [sheet_cell(sh, 1, c)
                           for c in range(1, sh["max_col"] + 1)]
                self.assertEqual(headers, list(expected))
                _h, rows = sheet_table(sh)
                self.assertEqual(len(rows), 1)
                self.assertEqual(sh["max_row"], 2)

        by_sheet = {}
        for sheet_name in TYPE_SHEETS:
            _h, rows = sheet_table(sheet_by_name(wb, sheet_name))
            by_sheet[sheet_name] = rows[0][1]

        wl = by_sheet["工作负载"]
        self.assertEqual(wl["策略名称"], "导出-工作负载")
        self.assertEqual(wl["容器集群"], "prod")
        self.assertEqual(wl["命名空间"], "default")
        self.assertEqual(wl["工作负载"], "web")
        self.assertEqual(wl["协议"], "TCP")
        self.assertEqual(wl["端口"], "80,443")
        self.assertEqual(wl["分发点"], "tun1")
        self.assertEqual(wl["流量标签"], "9")

        vm = by_sheet["云主机"]
        self.assertEqual(vm["VPC"], "vpc1")
        self.assertIn("vm1", vm["云主机"])
        self.assertIn("vm2", vm["云主机"])
        self.assertIn("可用区=az1", vm["云主机"])
        self.assertNotIn("VPC=", vm["云主机"])
        self.assertEqual(vm["协议"], "UDP")
        self.assertEqual(vm["端口"], "53")
        self.assertEqual(vm["分发点"], "tun1")
        self.assertEqual(str(vm["流量标签"]), "")

        ip = by_sheet["IP地址"]
        self.assertEqual(set(_tokens(ip["IP"])), {"10.1.1.1", "10.1.1.2"})
        self.assertEqual(ip["协议"], "ICMP")
        self.assertEqual(ip["分发点"], "tun1")
        self.assertEqual(ip["流量标签"], "1")

        subnet = by_sheet["子网"]
        self.assertEqual(subnet["VPC"], "vpc1")
        self.assertIn("sub1", subnet["子网"])
        self.assertNotIn("VPC=", subnet["子网"])
        self.assertEqual(subnet["协议"], "TCP")
        self.assertEqual(subnet["端口"], "80")
        self.assertEqual(subnet["分发点"], "tun1")
        self.assertEqual(str(subnet["流量标签"]), "")

        svc = by_sheet["容器服务"]
        self.assertEqual((svc["容器集群"], svc["命名空间"],
                          svc["容器服务"]), ("prod", "default", "svc1"))
        self.assertEqual(svc["分发点"], "tun1")
        self.assertEqual(svc["流量标签"], "3")

        cpod = by_sheet["容器POD"]
        self.assertEqual((cpod["容器集群"], cpod["命名空间"],
                          cpod["Pod"]), ("prod", "default", "pod1"))
        self.assertEqual(cpod["分发点"], "tun1")
        self.assertEqual(cpod["流量标签"], "4")

        # 对端与高级字段必须被丢弃，不能出现在任何类型 Sheet 数据行中。
        data_text = "\n".join(
            str(v) for sheet_name in TYPE_SHEETS
            for _r, vals in sheet_table(sheet_by_name(wb, sheet_name))[1]
            for v in vals.values())
        for forbidden in ("对端", "198.51.100.7", "10.2.0.0/16", "8080",
                          "丢弃", "禁用", "采集点→对端", "采集器",
                          "采集器组", "group1", "测试网络位置", "vpc2",
                          "prod2", "128", "流量方向", "网络位置"):
            self.assertNotIn(forbidden, data_text)

        guide = "\n".join(str(v) for v in
                          sheet_by_name(wb, "说明")["cells"].values()
                          if str(v).strip())
        for keyword in ("仅包含基础字段", "不含对端过滤", "本模板没有「高级设置」",
                        "CSV", "测试环境", "共 6 条策略"):
            self.assertIn(keyword, guide)
        # 说明 Sheet 必须明确提示完整字段导出用 CSV。
        self.assertRegex(guide, r"完整字段[^\n]*CSV|CSV[^\n]*完整")

        hidden_text = "\n".join(hidden_candidate_cells(wb))
        for forbidden in ("agent1", "agent2", "group1", "group2", "全部",
                          "云网络", "测试网络位置"):
            self.assertNotIn(forbidden, hidden_text)

        # 导出可解析；基础字段保留，对端与高级字段按导入默认值生效。
        records = self._records(data)
        errors = [r for r in records if r.get("error")]
        self.assertEqual(errors, [])
        self.assertEqual(len(records), 6)
        payloads = {r["name"]:
                    server._opt_npb_resolve_policy(r["item"], ENTRIES)
                    for r in records}

        p = payloads["导出-工作负载"]
        self.assertEqual((p["SRC_TYPE"], p["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(p["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(p["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(p["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(p["PROTOCOL"], 6)
        self.assertEqual(set(_tokens(p["SRC_PORTS"])), {"80", "443"})
        self.assertEqual(p["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(p["VNI"]), "9")
        self._assert_import_defaults(p)

        p_vm = payloads["导出-云主机"]
        self.assertEqual((p_vm["SRC_TYPE"], p_vm["SRC_SUB_TYPE"]), (1, 11))
        self.assertEqual(p_vm["SRC_EPC_ID"], 51)
        self.assertEqual(p_vm["SRC_VM_ID"], [41, 42])
        self.assertEqual(p_vm["PROTOCOL"], 17)
        self.assertEqual(set(_tokens(p_vm["SRC_PORTS"])), {"53"})
        self.assertEqual(p_vm["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(p_vm["VNI"]), "0")
        self._assert_import_defaults(p_vm)

        p_ip = payloads["导出-IP"]
        self.assertEqual((p_ip["SRC_TYPE"], p_ip["SRC_SUB_TYPE"]), (2, 22))
        self.assertEqual(set(_tokens(p_ip["SRC_IP"])),
                         {"10.1.1.1", "10.1.1.2"})
        self.assertEqual(p_ip["PROTOCOL"], 1)
        self.assertEqual(p_ip["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(p_ip["VNI"]), "1")
        self._assert_import_defaults(p_ip)

        p_sub = payloads["导出-子网"]
        self.assertEqual((p_sub["SRC_TYPE"], p_sub["SRC_SUB_TYPE"]), (2, 21))
        self.assertEqual(p_sub["SRC_EPC_ID"], 51)
        self.assertEqual(p_sub["SRC_VL2_ID"], [61])
        self.assertEqual(p_sub["PROTOCOL"], 6)
        self.assertEqual(set(_tokens(p_sub["SRC_PORTS"])), {"80"})
        self.assertEqual(str(p_sub["VNI"]), "0")
        self._assert_import_defaults(p_sub)

        p_svc = payloads["导出-服务"]
        self.assertEqual((p_svc["SRC_TYPE"], p_svc["SRC_SUB_TYPE"]), (3, 31))
        self.assertEqual(p_svc["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(p_svc["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(p_svc["SRC_POD_SERVICE_ID"], [35])
        self.assertIn(p_svc.get("PROTOCOL"), (None, "", 0, "0"))
        self.assertEqual(str(p_svc["VNI"]), "3")
        self._assert_import_defaults(p_svc)

        p_pod = payloads["导出-Pod"]
        self.assertEqual((p_pod["SRC_TYPE"], p_pod["SRC_SUB_TYPE"]), (3, 33))
        self.assertEqual(p_pod["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(p_pod["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(p_pod["SRC_POD_ID"], [37])
        self.assertIn(p_pod.get("PROTOCOL"), (None, "", 0, "0"))
        self.assertEqual(str(p_pod["VNI"]), "4")
        self._assert_import_defaults(p_pod)

    def test_export_unresolved_id_marker_and_unmappable_source(self):
        data = self._export_xlsx([{
            "NAME": "导出-缺资源", "SRC_TYPE": 1, "SRC_SUB_TYPE": 11,
            "SRC_EPC_ID": 51, "SRC_VM_ID": [999], "NPB_TUNNEL_ID": 81,
            "TAP_TYPE": 3,
        }])
        wb = read_xlsx(data)
        _h, rows = sheet_table(sheet_by_name(wb, "云主机"))
        self.assertEqual(len(rows), 1)
        self.assertIn("ID:999", rows[0][1]["云主机"])
        for empty_sheet in ("工作负载", "IP地址", "子网", "容器服务",
                            "容器POD"):
            self.assertEqual(sheet_table(sheet_by_name(wb, empty_sheet))[1],
                             [])
            self.assertEqual(sheet_by_name(wb, empty_sheet)["max_row"], 1)
        records = self._records(data)
        self.assertEqual(len(records), 1)
        self.assertFalse(records[0].get("error"))
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_resolve_policy(records[0]["item"], ENTRIES)
        self.assertIn("ID:999", str(ctx.exception))

        # 无法归入 6 类的策略：导出 Excel 明确报错并提示改用 CSV。
        with self.assertRaises(server.ApiError) as ctx:
            self._export_xlsx([{"NAME": "无法映射", "NPB_TUNNEL_ID": 81}])
        message = str(ctx.exception)
        self.assertIn("CSV", message)
        self.assertIn("无法映射", message)


class NpbXlsxStaticTests(unittest.TestCase):
    def _read(self, rel):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            return fh.read()

    def test_pages_are_minimal_and_keep_required_controls(self):
        for rel in ("static/ops-npb.html", "static/ops-tools.html"):
            with self.subTest(page=rel):
                html = self._read(rel)
                pane = _npb_pane(html)
                lines = _strip_tags_lines(pane)
                visible = "\n".join(lines)
                # 极简 pane：0.406 旧版可见文字约 2500 字 / 60+ 行；新版应明显更短。
                self.assertLessEqual(sum(len(x) for x in lines), 750, rel)
                self.assertLessEqual(len(lines), 35, rel)

                imp, exp = _npb_cards(pane)
                # 两张卡：各 2 行 .ot-row、1 个 .ot-note，数量相等。
                self.assertEqual(imp.count('class="ot-row"'), 2)
                self.assertEqual(exp.count('class="ot-row"'), 2)
                self.assertEqual(imp.count('class="ot-note"'), 1)
                self.assertEqual(exp.count('class="ot-note"'), 1)
                self.assertEqual(imp.count('class="ot-row"'),
                                 exp.count('class="ot-row"'))
                self.assertEqual(imp.count('class="ot-note"'),
                                 exp.count('class="ot-note"'))
                # 每卡 1 句短 desc（<=80 字、单句、单行）。
                for label, card in (("import", imp), ("export", exp)):
                    descs = re.findall(
                        r'<p class="ot-desc">(.*?)</p>', card, re.S)
                    self.assertEqual(len(descs), 1, label)
                    desc_text = "\n".join(_strip_tags_lines(descs[0]))
                    self.assertLessEqual(len(desc_text), 80, (label, desc_text))
                    self.assertEqual(desc_text.count("。"), 1, desc_text)
                    self.assertNotIn("<br", descs[0].lower())
                # 短 note：每卡 1 个，单条 <=180 字、<=3 行；总量 <=300 字。
                notes = re.findall(
                    r'<div class="ot-note">(.*?)</div>', pane, re.S)
                self.assertEqual(len(notes), 2)
                note_lines = [_strip_tags_lines(n) for n in notes]
                note_texts = ["\n".join(ls) for ls in note_lines]
                for text, ls in zip(note_texts, note_lines):
                    self.assertLessEqual(len(text), 180, text)
                    self.assertGreaterEqual(len(ls), 1, text)
                    self.assertLessEqual(len(ls), 3, text)
                self.assertLessEqual(sum(len(t) for t in note_texts), 300)
                self.assertLessEqual(sum(len(ls) for ls in note_lines), 5)

                # 导出卡：模板行 3 按钮；导出行 2 按钮 + 策略数量 hint。
                exp_rows = re.findall(
                    r'<div class="ot-row">(.*?)</div>', exp, re.S)
                self.assertEqual(len(exp_rows), 2)
                self.assertEqual(
                    len(re.findall(r'<a class="ot-btn', exp_rows[0])), 3)
                self.assertEqual(
                    len(re.findall(r'<a class="ot-btn', exp_rows[1])), 2)
                self.assertIn('id="npbPolicyCount"', exp_rows[1])

                # 控件、链接、accept 保留。
                self.assertIn('id="npbFile"', imp)
                m = re.search(r'id="npbFile"[^>]*\baccept="([^"]+)"', imp)
                self.assertIsNotNone(m, "npbFile accept missing in " + rel)
                accept = m.group(1)
                for token in (
                        ".csv", ".xlsx", "text/csv",
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"):
                    self.assertIn(token, accept)
                self.assertIn('id="npbImportBtn"', imp)
                self.assertIn('id="npbDry"', imp)
                self.assertIn('id="npbMsg"', imp)
                self.assertIn('id="npbTemplateXlsxLink"', exp)
                self.assertIn('href="/api/ops-tools/npb/template?format=xlsx"', exp)
                self.assertIn('id="npbExportXlsxLink"', exp)
                self.assertIn('id="npbExportLink"', exp)
                self.assertIn('href="/api/ops-tools/npb/template"', pane)
                self.assertIn("上传 CSV 文件", pane)
                self.assertNotIn("npbText", pane)

                # 精简后必须保留的关键词（不要求旧版长文细节）。
                for keyword in ("Excel 简表", "基础字段", "不支持对端过滤",
                                "高级设置", "CSV 完整字段", "9 个 Sheet",
                                "模板内「说明」Sheet", "旧版 0.404",
                                "上传会被拒绝", "重新下载", "第 2 行",
                                "流量标签留空=0"):
                    self.assertIn(keyword, visible)
                self.assertRegex(
                    visible, r"旧版\s*0\.404[^。]*上传会被拒绝[^。]*重新下载")
                # 长段细节（38 列 / 旧列对照 / 详细步骤 / 旧预填 / 粘贴）不再在 pane。
                for stale in ("前 100 行预填", "粘贴", "38 列",
                              "旧版 42 列", "本端*/对端*", "逐列提示",
                              "旧列对应关系", "旧版四列"):
                    self.assertNotIn(stale, pane)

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
            "基础字段",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, js)

    def test_help_manual_and_skill_describe_blank_template_and_full_csv(self):
        html = self._read("static/help-content.html")
        for snippet in ("0.407", "9 个 Sheet", "已删除「高级设置」Sheet 与对端列",
                        "基础字段", "CSV", "重新下载", "候选项",
                        "format=xlsx", ".xlsm", "工作表「X」第 N 行",
                        "不支持对端", "无高级设置",
                        "导出当前环境全部分发策略为 CSV",
                        "Excel 工作簿模板（按类型分 Sheet）",
                        "第 2 行起填写", "数据验证下拉覆盖到 500 行"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)
        self.assertRegex(html, r"流量标签留空\s*=\s*0")
        for stale in ("前 100 行预填", "第 2–101 行", "第 2-101 行"):
            self.assertNotIn(stale, html)

        skill = self._read("skills/SKILL.md")
        for snippet in ("0.407", "第 2 行起填写", "流量标签留空=0",
                        "无对端", "高级设置", "基础字段"):
            with self.subTest(file="SKILL", snippet=snippet):
                self.assertIn(snippet, skill)
        self.assertRegex(
            skill, r"第 2 行起填写[^\n]{0,80}流量标签留空=0")
        for stale in ("前 100 行预填", "第 2–101 行", "第 2-101 行"):
            self.assertNotIn(stale, skill)


class NpbXlsxRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        real = os.path.realpath(server.DATA_DIR)
        if not real.startswith(os.path.realpath(tempfile.gettempdir())):
            raise unittest.SkipTest(
                "refuse to run route tests against non-temp DATA_DIR: " + real)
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
        code, hdrs, raw = self._ajax("GET", "/api/ops-tools/npb/template")
        self.assertEqual(code, 200)
        self.assertTrue(hdrs.get("content-type", "").startswith("text/csv"))
        self.assertIn("npb-policies-template.csv",
                      hdrs.get("content-disposition", ""))
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        text = raw.decode("utf-8-sig")
        # CSV 模板保持完整 38 列（含对端/高级字段）。
        self.assertIn("采集点过滤类型", text)
        self.assertIn("对端过滤类型", text)
        self.assertIn("流量方向", text)
        self.assertIn("采集器类型", text)
        self.assertIn("#填写说明", text)

        code, hdrs, raw = self._ajax(
            "GET", "/api/ops-tools/npb/template?format=xlsx")
        self.assertEqual(code, 200)
        self.assertEqual(hdrs.get("content-type"), server._OPT_NPB_XLSX_MIME)
        self.assertIn("npb-policies-template.xlsx",
                      hdrs.get("content-disposition", ""))
        wb = read_xlsx(raw)
        self.assertEqual({s["name"] for s in wb["sheets"]}, set(ALL_SHEETS))
        self.assertNotIn(REMOVED_ADV_SHEET,
                         [s["name"] for s in wb["sheets"]])
        for sheet_name, expected in TYPE_SHEET_HEADERS.items():
            sh = sheet_by_name(wb, sheet_name)
            self.assertEqual([sheet_cell(sh, 1, c)
                              for c in range(1, sh["max_col"] + 1)],
                             list(expected))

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
        self.assertIn("prod", hidden)
        self.assertIn("vm1", hidden)
        for forbidden in ("agent1", "agent2", "group1", "group2", "全部",
                          "云网络", "测试网络位置"):
            self.assertNotIn(forbidden, hidden)

        with self._fake_find_env():
            code, hdrs, raw = self._ajax(
                "GET", "/api/ops-tools/npb/template?format=xlsx&env=ghost")
        self.assertEqual(code, 400)
        self.assertIn("环境", raw.decode("utf-8", "replace"))

    def test_export_route_csv_full_and_xlsx_basic_fields(self):
        policies = [{
            "NAME": "路由导出-工作负载", "SRC_TYPE": 3, "SRC_SUB_TYPE": 32,
            "SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
            "SRC_POD_GROUP_ID": [31], "NPB_TUNNEL_ID": 81,
            "TAP_TYPE": 3, "DIRECTION": 2, "DISTRIBUTE": 0, "STATE": 0,
            "DST_TYPE": 2, "DST_SUB_TYPE": 22,
            "DST_IP": ["198.51.100.7"], "DST_PORTS": "8080",
            "VTAP_TYPE": 2, "VTAP_GROUP_IDS": [95], "PAYLOAD_SLICE": 128,
            "TEAM_ID": 2, "BUSINESS_ID": 3,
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
            csv_text = raw.decode("utf-8-sig")
            self.assertIn("对端过滤类型", csv_text)
            self.assertIn("流量方向", csv_text)
            self.assertIn("采集器类型", csv_text)
            self.assertIn("198.51.100.7", csv_text)
            self.assertIn("采集点→对端", csv_text)
            self.assertIn("丢弃", csv_text)
            self.assertIn("禁用", csv_text)

            code, hdrs, raw = self._ajax(
                "GET", "/api/ops-tools/npb/export?env=e1&format=xlsx")
            self.assertEqual(code, 200)
            self.assertEqual(hdrs.get("content-type"),
                             server._OPT_NPB_XLSX_MIME)
            self.assertIn(".xlsx", hdrs.get("content-disposition", ""))
            wb = read_xlsx(raw)
            self.assertEqual({s["name"] for s in wb["sheets"]}, set(ALL_SHEETS))
            self.assertNotIn(REMOVED_ADV_SHEET,
                             [s["name"] for s in wb["sheets"]])
            _h, rows = sheet_table(sheet_by_name(wb, "工作负载"))
            self.assertEqual(len(rows), 1)
            row = rows[0][1]
            self.assertEqual(row["策略名称"], "路由导出-工作负载")
            self.assertEqual(row["工作负载"], "web")
            data_text = "\n".join(str(v) for v in row.values())
            for forbidden in ("198.51.100.7", "8080", "丢弃", "禁用",
                              "采集点→对端", "采集器", "128"):
                self.assertNotIn(forbidden, data_text)
            guide = "\n".join(str(v) for v in
                              sheet_by_name(wb, "说明")["cells"].values()
                              if str(v).strip())
            self.assertIn("仅包含基础字段", guide)
            self.assertIn("不含对端过滤", guide)
            self.assertIn("测试环境", guide)
            self.assertIn("共 1 条策略", guide)

        with self._fake_find_env():
            code, hdrs, raw = self._ajax(
                "GET", "/api/ops-tools/npb/export?env=ghost")
        self.assertEqual(code, 400)

    def test_import_route_xlsx_and_csv_payloads_and_rejections(self):
        xlsx_bytes = build_policy_workbook({"工作负载": [{
            "策略名称": "路由导入策略", "容器集群": "prod",
            "命名空间": "default", "工作负载": "web",
            "分发点": "tun1",
        }]})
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
                decoded = raw.decode("utf-8", "replace")
                text = decoded.lower() if needle in ("xlsm", "xls") else decoded
                self.assertIn(needle, text)
                self.assertEqual(called, {}, "rejected payload must not start job")


class NpbXlsxCsvCompatSmokeTests(NpbXlsxHumanTestCase):
    def test_csv_template_remains_full_38_columns_with_peer_and_advanced(self):
        text = server._opt_npb_template_csv()
        self.assertTrue(text.startswith("\ufeff"))
        lines = [ln for ln in text.lstrip("\ufeff").splitlines()
                 if ln.strip() and not ln.startswith("#")]
        header = next(csv.reader([lines[0]]))
        self.assertEqual(len(header), 38)
        for full_col in ("采集点过滤类型", "对端过滤类型", "对端过滤端口",
                         "流量方向", "流量处理", "采集器类型", "采集器组",
                         "Payload截断(字节)", "状态", "网络位置",
                         "团队ID", "业务ID"):
            self.assertIn(full_col, header)

    def test_csv_full_field_roundtrip_still_keeps_peer_and_advanced(self):
        item = {
            "NAME": "csv-full", "SRC_TYPE": 3, "SRC_SUB_TYPE": 32,
            "SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
            "SRC_POD_GROUP_ID": [31], "SRC_PORTS": "80,443",
            "DST_TYPE": 2, "DST_SUB_TYPE": 22,
            "DST_IP": ["198.51.100.7"], "DST_PORTS": "8080",
            "PROTOCOL": 6, "DIRECTION": 2, "DISTRIBUTE": 0,
            "NPB_TUNNEL_ID": 81, "VNI": "9", "VTAP_TYPE": 2,
            "VTAP_GROUP_IDS": [95], "PAYLOAD_SLICE": 128, "STATE": 0,
            "TAP_TYPE": 3, "TEAM_ID": 2, "BUSINESS_ID": 3,
            "ref_names": {
                "SRC_POD_CLUSTER_ID": "prod",
                "SRC_POD_NAMESPACE_ID": {"name": "default",
                                         "cluster": "prod"},
                "SRC_POD_GROUP_ID": [{"name": "web", "cluster": "prod",
                                      "namespace": "default"}],
                "NPB_TUNNEL_ID": "tun1",
                "VTAP_GROUP_IDS": ["group1"],
            },
        }
        text = server._opt_npb_csv_text([item])
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(fmt, "csv")
        payload = server._opt_npb_resolve_policy(items[0], ENTRIES)
        self.assertEqual(payload["DIRECTION"], 2)
        self.assertEqual(payload["DISTRIBUTE"], 0)
        self.assertEqual(payload["STATE"], 0)
        self.assertEqual(payload["VTAP_TYPE"], 2)
        self.assertEqual(payload["VTAP_GROUP_IDS"], [95])
        self.assertEqual(payload["PAYLOAD_SLICE"], 128)
        self.assertEqual(payload["TAP_TYPE"], 3)
        self.assertEqual(payload["TEAM_ID"], 2)
        self.assertEqual(payload["BUSINESS_ID"], 3)
        self.assertEqual((payload["DST_TYPE"], payload["DST_SUB_TYPE"]),
                         (2, 22))
        self.assertEqual(_tokens(payload.get("DST_IP")), ["198.51.100.7"])
        self.assertEqual(set(_tokens(payload.get("DST_PORTS"))), {"8080"})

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
        self.assertEqual((payload["SRC_TYPE"], payload["SRC_SUB_TYPE"]),
                         (3, 32))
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
