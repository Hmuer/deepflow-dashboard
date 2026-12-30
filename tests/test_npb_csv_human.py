"""Black-box acceptance tests for human-friendly NPB policy CSV import/export.

These tests are intentionally written from the user-facing CSV contract rather
than from server internals: headers, comment handling, readable Chinese enum
labels, defaults, type/context inference, collector scope, backward compatible
old CSVs, export round-trips, and rejection paths.  Only the documented helper
entry points and the payload field names already part of the NPB create API are
referenced.
"""

import csv
import inspect
import io
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-npb-csv-human-test-")
os.environ["DF_DATA_DIR"] = _TMP

import server  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


HEADERS_38 = (
    "策略名称", "采集点过滤类型", "采集点过滤子类型", "采集点过滤IP", "采集点过滤VPC", "采集点过滤云主机",
    "采集点过滤子网", "采集点过滤容器集群", "采集点过滤命名空间", "采集点过滤工作负载", "采集点过滤服务",
    "采集点过滤Pod", "对端过滤类型", "对端过滤子类型", "对端过滤IP", "对端过滤VPC", "对端过滤云主机",
    "对端过滤子网", "对端过滤容器集群", "对端过滤命名空间", "对端过滤工作负载", "对端过滤服务",
    "对端过滤Pod", "协议", "采集点过滤端口", "对端过滤端口", "流量方向", "流量处理",
    "分发点", "流量标签", "采集器类型", "采集器", "采集器组",
    "Payload截断(字节)", "状态", "网络位置", "团队ID", "业务ID",
)

# 0.399 使用的「本端 / 对端」表头（0.400 起仍兼容导入，但不再导出）。
OLD_HEADERS_399 = (
    "策略名称", "本端类型", "本端子类型", "本端IP", "本端VPC", "本端云主机",
    "本端子网", "本端容器集群", "本端命名空间", "本端工作负载", "本端服务",
    "本端Pod", "对端类型", "对端子类型", "对端IP", "对端VPC", "对端云主机",
    "对端子网", "对端容器集群", "对端命名空间", "对端工作负载", "对端服务",
    "对端Pod", "协议", "本端端口", "对端端口", "流量方向", "流量处理",
    "分发点", "流量标签", "采集器类型", "采集器", "采集器组",
    "Payload截断(字节)", "状态", "网络位置", "团队ID", "业务ID",
)
LEGACY_399_ONLY = tuple(h for h in OLD_HEADERS_399 if h not in HEADERS_38)

# 0.400 兼容的「采集点* / 对端*」简写表头（省略「过滤」二字）。
SHORT_HEADERS_38 = (
    "策略名称", "采集点类型", "采集点子类型", "采集点IP", "采集点VPC",
    "采集点云主机", "采集点子网", "采集点容器集群", "采集点命名空间",
    "采集点工作负载", "采集点服务", "采集点Pod", "对端类型", "对端子类型",
    "对端IP", "对端VPC", "对端云主机", "对端子网", "对端容器集群",
    "对端命名空间", "对端工作负载", "对端服务", "对端Pod", "协议",
    "采集点端口", "对端端口", "流量方向", "流量处理", "分发点", "流量标签",
    "采集器类型", "采集器", "采集器组", "Payload截断(字节)", "状态",
    "网络位置", "团队ID", "业务ID",
)

OLD_HEADERS_42 = (
    "策略名称", "源类型", "目的类型", "源子类型", "目的子类型", "协议",
    "源端口", "目的端口", "源IP", "目的IP", "源VPC", "目的VPC", "源云主机",
    "目的云主机", "源子网", "目的子网", "源容器集群", "目的容器集群",
    "源命名空间", "目的命名空间", "源工作负载", "目的工作负载",
    "源工作负载名称", "目的工作负载名称", "源服务", "目的服务",
    "源服务名称", "目的服务名称", "源Pod", "目的Pod", "采集器", "采集器组",
    "采集器类型", "分发开关", "负载切片", "分发点", "团队ID", "方向",
    "TAP类型", "业务ID", "流量标签", "状态",
)

RES_TYPE_CODES = {"计算资源": 1, "网络资源": 2, "容器资源": 3}
RES_SUB_TYPE_CODES = {
    "云主机": 11, "子网": 21, "IP地址": 22,
    "容器服务": 31, "工作负载": 32, "容器POD": 33,
}
PROTOCOL_CODES = {"TCP": 6, "UDP": 17, "ICMP": 1, "GRE": 47}
DIRECTION_CODES = {"双方向": 1, "采集点→对端": 2}
DIRECTION_ALIASES = {"本端→对端": 2, "采集点->对端": 2, "单向": 2}
ACTION_CODES = {"分发": 1, "丢弃": 0}
COLLECTOR_TYPE_CODES = {"采集器": 1, "采集器组": 2}
STATE_CODES = {"启用": 1, "禁用": 0}
TAP_CODES = {"云网络": 3}

# Resource inventory with intentional duplicate names under different parents so
# that context completion / conflict detection can be observed from payload IDs.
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
}
ENTRIES_TAP = dict(
    ENTRIES,
    tap_types=[{"id": 3, "name": "云网络"}, {"id": 7, "name": "测试网络位置"}],
)

_IMPORT_PARAMS = inspect.signature(server._opt_npb_import_payloads).parameters


# ---------------------------------------------------------------------------
# CSV / assertion helpers
# ---------------------------------------------------------------------------

def _csv_text(header, rows, comments=()):
    buf = io.StringIO()
    for line in comments:
        buf.write(str(line).rstrip("\n") + "\n")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        if isinstance(row, dict):
            writer.writerow([row.get(h, "") for h in header])
        else:
            writer.writerow(row)
    return "\ufeff" + buf.getvalue()


def _new_csv(row, comments=()):
    return _csv_text(HEADERS_38, [row], comments=comments)


def _old_csv(rows, comments=()):
    if isinstance(rows, dict):
        rows = [rows]
    return _csv_text(OLD_HEADERS_42, rows, comments=comments)


def _csv_document(header, segments):
    """Build a CSV with comments interleaved at arbitrary positions."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    for kind, value in segments:
        if kind == "comment":
            buf.write(str(value).rstrip("\n") + "\n")
        elif kind == "header":
            writer.writerow(header)
        elif kind == "row":
            if isinstance(value, dict):
                writer.writerow([value.get(h, "") for h in header])
            else:
                writer.writerow(value)
    return "\ufeff" + buf.getvalue()


def _scan_csv_lines(text):
    out = []
    for line in str(text or "").lstrip("\ufeff").splitlines():
        if not line.strip():
            continue
        cells = next(csv.reader([line]))
        out.append((cells, line))
    return out


def _parse_csv_document(text):
    """Return (comment_lines, header_cells, list-of-row-dicts)."""
    scan = _scan_csv_lines(text)
    comments = []
    records = []
    for cells, line in scan:
        if cells and str(cells[0]).strip().startswith("#"):
            comments.append(line)
        else:
            records.append(cells)
    header = records[0] if records else []
    rows = []
    for cells in records[1:]:
        rows.append({
            name: (cells[i] if i < len(cells) else "")
            for i, name in enumerate(header)
        })
    return comments, header, rows


def _tokens(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(x).strip() for x in value if str(x).strip()]
    return [x for x in re.split(r"[;；,，\s]+", str(value)) if x]


def _enum_code(value, mapping):
    if value is None or value == "":
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return mapping.get(text)


def _import_items(text, entries=None):
    if entries and entries.get("tap_types") and "tap_types" in _IMPORT_PARAMS:
        return server._opt_npb_import_payloads(text, tap_types=entries["tap_types"])
    return server._opt_npb_import_payloads(text)


def _vm_policy(name, **overrides):
    policy = {
        "NAME": name, "SRC_TYPE": 1, "SRC_SUB_TYPE": 11,
        "SRC_EPC_ID": 51, "SRC_VM_ID": [41], "NPB_TUNNEL_ID": 81,
    }
    policy.update(overrides)
    return policy


class NpbCsvHumanTestCase(unittest.TestCase):
    def _resolve(self, text, entries=None, expect_count=None):
        entries = entries or ENTRIES
        fmt, items = _import_items(text, entries)
        self.assertEqual(fmt, "csv")
        if expect_count is not None:
            self.assertEqual(len(items), expect_count)
        payloads = [server._opt_npb_resolve_policy(item, entries)
                    for item in items]
        return items, payloads

    def _resolve_one(self, row, header=HEADERS_38, entries=None):
        items, payloads = self._resolve(
            _csv_text(header, [row]), entries=entries, expect_count=1)
        return payloads[0]

    def _import_error(self, text, entries=None, contains=None):
        entries = entries or ENTRIES
        with self.assertRaises(server.ApiError) as ctx:
            fmt, items = _import_items(text, entries)
            for item in items:
                server._opt_npb_resolve_policy(item, entries)
        message = str(ctx.exception)
        if contains is not None:
            self.assertIn(contains, message)
        return message

    def _export_csv(self, policies, entries=None):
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
            return server._opt_npb_export_csv({"id": "e1", "name": "测试环境"})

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


class NpbCsvTemplateTests(NpbCsvHumanTestCase):
    def test_template_header_is_38_filter_columns_without_legacy_names(self):
        text = server._opt_npb_template_csv()
        self.assertTrue(text.startswith("\ufeff"))
        _comments, header, rows = _parse_csv_document(text)
        self.assertEqual(tuple(header), HEADERS_38)
        self.assertEqual(len(header), 38)
        for name in header:
            self.assertNotIn("源", name, name)
            self.assertNotIn("目的", name, name)
            self.assertFalse(name.startswith("本端"), name)
        for old in LEGACY_399_ONLY:
            self.assertNotIn(old, header)
        for old in ("源类型", "目的类型", "源子类型", "目的子类型",
                    "源端口", "目的端口", "源IP", "目的IP", "源VPC", "目的VPC",
                    "源云主机", "目的云主机", "源子网", "目的子网",
                    "源容器集群", "目的容器集群", "源命名空间", "目的命名空间",
                    "源工作负载", "目的工作负载", "源工作负载名称",
                    "目的工作负载名称", "源服务", "目的服务", "源服务名称",
                    "目的服务名称", "源Pod", "目的Pod", "TAP类型",
                    "分发开关", "负载切片", "方向"):
            self.assertNotIn(old, header)
        self.assertEqual(sum(1 for h in header if h.startswith("采集点过滤")), 12)
        self.assertEqual(sum(1 for h in header if h.startswith("对端过滤")), 12)
        for expected in ("采集点过滤类型", "采集点过滤工作负载",
                         "采集点过滤端口", "对端过滤类型", "对端过滤云主机",
                         "对端过滤端口"):
            self.assertIn(expected, header)
        self.assertTrue(2 <= len(rows) <= 3, len(rows))

    def test_template_has_comments_hint_row_and_examples(self):
        text = server._opt_npb_template_csv()
        scan = _scan_csv_lines(text)
        is_comment = lambda cells: bool(cells) and str(cells[0]).strip().startswith("#")
        header_idx = next(i for i, (cells, _line) in enumerate(scan)
                          if not is_comment(cells))
        self.assertEqual(scan[header_idx][0], list(HEADERS_38))
        self.assertTrue(scan[0][1].lstrip("\ufeff").startswith("#"),
                        "模板顶部应先是 # 注释")
        top_comments = [line for cells, line in scan[:header_idx]
                        if is_comment(cells)]
        self.assertGreaterEqual(len(top_comments), 2)
        top_text = "\n".join(top_comments)
        self.assertIn("采集点过滤", top_text)
        self.assertIn("对端过滤", top_text)
        self.assertTrue("注释" in top_text or "忽略" in top_text, top_text)
        self.assertTrue("说明" in top_text, top_text)

        hint = None
        hint_idx = None
        for i in range(header_idx + 1, len(scan)):
            cells, _line = scan[i]
            if is_comment(cells) and re.match(r"^#\s*填写说明",
                                             str(cells[0]).strip()):
                hint = cells
                hint_idx = i
                break
        self.assertIsNotNone(hint, "表头下缺少 #填写说明 逐列提示行")
        self.assertEqual(len(hint), len(HEADERS_38),
                         "#填写说明 行必须与 38 列表头逐列对齐")
        self.assertTrue(all(str(c).strip() for c in hint),
                        "逐列提示行不应有空提示：%r" % (hint,))
        # 首格合并策略名称提示，其余 37 格必须落在对应列上。
        self.assertIn("填写说明", str(hint[0]))
        self.assertIn("策略名称", str(hint[0]))
        self.assertIn("计算资源", str(hint[HEADERS_38.index("采集点过滤类型")]))
        peer_type_hint = str(hint[HEADERS_38.index("对端过滤类型")])
        self.assertIn("可选", peer_type_hint)
        self.assertIn("计算资源", peer_type_hint)
        protocol_hint = str(hint[HEADERS_38.index("协议")])
        self.assertIn("TCP", protocol_hint)
        self.assertIn("UDP", protocol_hint)
        self.assertIn("默认", str(hint[-1]))
        self.assertIn("1", str(hint[-1]))
        hint_text = " | ".join(str(c) for c in hint)
        # 逐列提示行本身不应再用 0.399 的「本端 / 对端」旧表头术语。
        self.assertNotIn("本端", hint_text)
        self.assertNotIn("本端类型", hint_text)
        self.assertNotIn("对端类型", hint_text)
        for keyword in ("计算资源", "网络资源", "容器资源", "云主机", "子网",
                        "IP地址", "容器服务", "工作负载", "容器POD", "TCP",
                        "UDP", "双方向", "采集点→对端", "分发", "丢弃", "启用",
                        "禁用", "云网络", "全部"):
            self.assertIn(keyword, hint_text)

        example_rows = [cells for i, (cells, _line) in enumerate(scan)
                        if i > header_idx and not is_comment(cells)]
        self.assertTrue(2 <= len(example_rows) <= 3, len(example_rows))
        self.assertGreaterEqual(len(example_rows), 1)
        all_comments = "\n".join(
            line for cells, line in scan if is_comment(cells))
        self.assertIn("示例", all_comments)
        self.assertTrue(
            any(word in all_comments for word in ("修改", "替换", "改", "删", "实际")),
            all_comments)

    def test_template_examples_parse_and_use_readable_enum_labels(self):
        text = server._opt_npb_template_csv()
        _comments, header, rows = _parse_csv_document(text)
        self.assertEqual(tuple(header), HEADERS_38)
        self.assertTrue(2 <= len(rows) <= 3, len(rows))

        for row in rows:
            self.assertTrue(row.get("策略名称"))
            self.assertTrue(row.get("分发点"))
            self.assertIn(row.get("采集点过滤类型"), RES_TYPE_CODES)
            self.assertIn(row.get("采集点过滤子类型"), RES_SUB_TYPE_CODES)
            if row.get("流量方向"):
                self.assertIn(row["流量方向"], DIRECTION_CODES)
            for col in ("采集点过滤类型", "采集点过滤子类型", "对端过滤类型", "对端过滤子类型",
                        "协议", "流量方向", "流量处理", "状态", "采集器类型",
                        "网络位置"):
                value = str(row.get(col, "")).strip()
                if value:
                    self.assertFalse(value.isdigit(),
                                     "%s 示例不应使用数字 ID：%s" % (col, value))
            if row.get("对端过滤类型"):
                self.assertIn(row["对端过滤类型"], RES_TYPE_CODES)
            if row.get("对端过滤子类型"):
                self.assertIn(row["对端过滤子类型"], RES_SUB_TYPE_CODES)
            if row.get("协议"):
                self.assertIn(row["协议"], PROTOCOL_CODES)
            if row.get("采集器类型"):
                self.assertIn(row["采集器类型"], COLLECTOR_TYPE_CODES)
            if row.get("网络位置"):
                self.assertIn(row["网络位置"], TAP_CODES)

        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(fmt, "csv")
        self.assertEqual(len(items), len(rows))
        self.assertEqual([item.get("NAME") for item in items],
                         [row["策略名称"] for row in rows])

        for row, item in zip(rows, items):
            self.assertEqual(_enum_code(item.get("SRC_TYPE"), RES_TYPE_CODES),
                             RES_TYPE_CODES[row["采集点过滤类型"]])
            self.assertEqual(
                _enum_code(item.get("SRC_SUB_TYPE"), RES_SUB_TYPE_CODES),
                RES_SUB_TYPE_CODES[row["采集点过滤子类型"]])
            if row.get("对端过滤类型"):
                self.assertEqual(_enum_code(item.get("DST_TYPE"), RES_TYPE_CODES),
                                 RES_TYPE_CODES[row["对端过滤类型"]])
            if row.get("对端过滤子类型"):
                self.assertEqual(
                    _enum_code(item.get("DST_SUB_TYPE"), RES_SUB_TYPE_CODES),
                    RES_SUB_TYPE_CODES[row["对端过滤子类型"]])
            if row.get("协议"):
                self.assertEqual(_enum_code(item.get("PROTOCOL"), PROTOCOL_CODES),
                                 PROTOCOL_CODES[row["协议"]])
            expected_direction = DIRECTION_CODES.get(
                row.get("流量方向") or "双方向", 1)
            self.assertEqual(
                _enum_code(item.get("DIRECTION"), DIRECTION_CODES),
                expected_direction)
            expected_action = ACTION_CODES.get(row.get("流量处理") or "分发", 1)
            self.assertEqual(
                _enum_code(item.get("DISTRIBUTE"), ACTION_CODES),
                expected_action)
            expected_state = STATE_CODES.get(row.get("状态") or "启用", 1)
            self.assertEqual(_enum_code(item.get("STATE"), STATE_CODES),
                             expected_state)
            expected_collector = COLLECTOR_TYPE_CODES.get(
                row.get("采集器类型") or "采集器", 1)
            self.assertEqual(
                _enum_code(item.get("VTAP_TYPE"), COLLECTOR_TYPE_CODES),
                expected_collector)
            expected_tap = TAP_CODES.get(row.get("网络位置") or "云网络", 3)
            self.assertEqual(_enum_code(item.get("TAP_TYPE"), TAP_CODES),
                             expected_tap)
            if str(row.get("采集器", "")).strip() == "全部":
                self._assert_all_agents(item)


class NpbCsvCommentTests(NpbCsvHumanTestCase):
    def test_comments_ignored_at_start_middle_and_end(self):
        row1 = {"策略名称": "注释策略1", "采集点过滤VPC": "vpc1",
                "采集点过滤云主机": "vm1", "分发点": "tun1", "协议": "TCP"}
        row2 = {"策略名称": "注释策略2", "采集点过滤VPC": "vpc2",
                "采集点过滤云主机": "vm1", "分发点": "tun1", "协议": "UDP"}
        text = _csv_document(HEADERS_38, [
            ("comment", "# 文件开头注释"),
            ("comment", '# 带逗号与引号的注释, "可保留"'),
            ("comment", "# 策略名称,采集点过滤类型,采集点过滤VPC,分发点"),
            ("header", None),
            ("comment", "# 表头与数据之间的注释"),
            ("row", row1),
            ("comment", "# 两条数据之间的注释,仍然忽略"),
            ("row", row2),
            ("comment", "# 文件末尾注释"),
        ])
        items, payloads = self._resolve(text, expect_count=2)
        self.assertEqual([i.get("NAME") for i in items],
                         ["注释策略1", "注释策略2"])
        self.assertEqual(payloads[0]["SRC_VM_ID"], [41])
        self.assertEqual(payloads[0]["PROTOCOL"], 6)
        self.assertEqual(payloads[1]["SRC_VM_ID"], [43])
        self.assertEqual(payloads[1]["PROTOCOL"], 17)


class NpbCsvEnumImportTests(NpbCsvHumanTestCase):
    def test_chinese_enum_labels_map_to_numeric_payload(self):
        row = {
            "策略名称": "中文枚举策略",
            "采集点过滤类型": "计算资源", "采集点过滤子类型": "云主机",
            "采集点过滤VPC": "vpc1", "采集点过滤云主机": "vm1",
            "对端过滤类型": "网络资源", "对端过滤子类型": "IP地址",
            "对端过滤IP": "10.0.0.9",
            "协议": "TCP", "采集点过滤端口": "80,443", "对端过滤端口": "8080",
            "流量方向": "采集点→对端", "流量处理": "丢弃",
            "分发点": "tun1", "流量标签": "9",
            "采集器类型": "采集器组", "采集器组": "group1",
            "Payload截断(字节)": "128", "状态": "禁用",
            "网络位置": "云网络", "团队ID": "2", "业务ID": "3",
        }
        payload = self._resolve_one(row)
        self.assertEqual(payload.get("NAME"), "中文枚举策略")
        self.assertEqual((payload.get("SRC_TYPE"), payload.get("SRC_SUB_TYPE")),
                         (1, 11))
        self.assertEqual((payload.get("DST_TYPE"), payload.get("DST_SUB_TYPE")),
                         (2, 22))
        self.assertEqual(payload.get("SRC_EPC_ID"), 51)
        self.assertEqual(payload.get("SRC_VM_ID"), [41])
        self.assertIn("10.0.0.9", _tokens(payload.get("DST_IP")))
        self.assertEqual(payload.get("PROTOCOL"), 6)
        self.assertEqual(set(_tokens(payload.get("SRC_PORTS"))),
                         {"80", "443"})
        self.assertEqual(set(_tokens(payload.get("DST_PORTS"))), {"8080"})
        self.assertEqual(payload.get("DIRECTION"), 2)
        self.assertEqual(payload.get("DISTRIBUTE"), 0)
        self.assertEqual(payload.get("NPB_TUNNEL_ID"), 81)
        self.assertEqual(str(payload.get("VNI")), "9")
        self.assertEqual(payload.get("VTAP_TYPE"), 2)
        self.assertEqual(payload.get("VTAP_GROUP_IDS"), [95])
        self.assertEqual(payload.get("PAYLOAD_SLICE"), 128)
        self.assertEqual(payload.get("STATE"), 0)
        self.assertEqual(payload.get("TAP_TYPE"), 3)
        self.assertEqual(payload.get("TEAM_ID"), 2)
        self.assertEqual(payload.get("BUSINESS_ID"), 3)

    def test_all_type_and_subtype_labels_map_to_expected_resources(self):
        cases = [
            ("计算资源", "云主机",
             {"采集点过滤VPC": "vpc1", "采集点过滤云主机": "vm1"}, 1, 11,
             {"SRC_EPC_ID": 51, "SRC_VM_ID": [41]}),
            ("网络资源", "子网",
             {"采集点过滤VPC": "vpc1", "采集点过滤子网": "sub1"}, 2, 21,
             {"SRC_EPC_ID": 51, "SRC_VL2_ID": [61]}),
            ("网络资源", "IP地址",
             {"采集点过滤IP": "10.1.1.1"}, 2, 22,
             {"SRC_IP": ["10.1.1.1"]}),
            ("容器资源", "容器服务",
             {"采集点过滤容器集群": "prod", "采集点过滤命名空间": "default",
              "采集点过滤服务": "svc1"}, 3, 31,
             {"SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
              "SRC_POD_SERVICE_ID": [35],
              "SRC_POD_SERVICE_NAME": ["svc1"]}),
            ("容器资源", "工作负载",
             {"采集点过滤容器集群": "prod", "采集点过滤命名空间": "default",
              "采集点过滤工作负载": "web"}, 3, 32,
             {"SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
              "SRC_POD_GROUP_ID": [31], "SRC_POD_GROUP_NAME": ["web"]}),
            ("容器资源", "容器POD",
             {"采集点过滤容器集群": "prod", "采集点过滤命名空间": "default",
              "采集点过滤Pod": "pod1"}, 3, 33,
             {"SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
              "SRC_POD_ID": [37]}),
        ]
        for type_label, sub_label, fields, exp_type, exp_sub, extra in cases:
            with self.subTest(subtype=sub_label):
                row = {"策略名称": "类型-%s" % sub_label, "分发点": "tun1",
                       "采集点过滤类型": type_label, "采集点过滤子类型": sub_label}
                row.update(fields)
                payload = self._resolve_one(row)
                self.assertEqual(payload.get("SRC_TYPE"), exp_type)
                self.assertEqual(payload.get("SRC_SUB_TYPE"), exp_sub)
                for key, expected in extra.items():
                    if key == "SRC_IP":
                        self.assertIn(expected[0], _tokens(payload.get(key)))
                    else:
                        self.assertEqual(payload.get(key), expected, key)

    def test_protocol_names_and_numbers(self):
        base = {"采集点过滤VPC": "vpc1", "采集点过滤云主机": "vm1",
                "分发点": "tun1"}
        for raw, expected in (("TCP", 6), ("UDP", 17), ("ICMP", 1),
                              ("GRE", 47), ("6", 6), ("17", 17)):
            with self.subTest(raw=raw):
                row = {"策略名称": "协议-%s" % raw}
                row.update(base)
                row["协议"] = raw
                payload = self._resolve_one(row)
                self.assertEqual(payload.get("PROTOCOL"), expected)
        blank = self._resolve_one({"策略名称": "协议空", **base})
        self.assertIn(blank.get("PROTOCOL"), (None, ""),
                      "协议留空表示任意协议")

    def test_direction_canonical_values_and_legacy_aliases(self):
        base = {"采集点过滤VPC": "vpc1", "采集点过滤云主机": "vm1",
                "分发点": "tun1"}
        cases = (list(DIRECTION_CODES.items())
                 + list(DIRECTION_ALIASES.items())
                 + [("1", 1), ("2", 2)])
        for raw, expected in cases:
            with self.subTest(direction=raw):
                row = {"策略名称": "方向-%s" % raw}
                row.update(base)
                row["流量方向"] = raw
                payload = self._resolve_one(row)
                self.assertEqual(payload.get("DIRECTION"), expected)
        # 导出只输出 0.400 canonical 值，不再输出 本端→对端。
        for code, label in ((1, "双方向"), (2, "采集点→对端")):
            with self.subTest(export_direction=code):
                text = server._opt_npb_csv_text(
                    [{"NAME": "p", "DIRECTION": code}])
                _comments, _header, rows = _parse_csv_document(text)
                self.assertEqual(rows[0]["流量方向"], label)

    def test_numeric_enum_values_still_import(self):
        row = {
            "策略名称": "数字枚举策略",
            "采集点过滤类型": "1", "采集点过滤子类型": "11",
            "采集点过滤VPC": "vpc1", "采集点过滤云主机": "vm1",
            "对端过滤类型": "2", "对端过滤子类型": "22", "对端过滤IP": "10.0.0.9",
            "协议": "6", "流量方向": "2", "流量处理": "0",
            "分发点": "tun1", "流量标签": "9",
            "采集器类型": "2", "采集器组": "group1",
            "状态": "0", "网络位置": "3", "团队ID": "2", "业务ID": "3",
        }
        payload = self._resolve_one(row)
        self.assertEqual((payload.get("SRC_TYPE"), payload.get("SRC_SUB_TYPE")),
                         (1, 11))
        self.assertEqual((payload.get("DST_TYPE"), payload.get("DST_SUB_TYPE")),
                         (2, 22))
        self.assertEqual(payload.get("PROTOCOL"), 6)
        self.assertEqual(payload.get("DIRECTION"), 2)
        self.assertEqual(payload.get("DISTRIBUTE"), 0)
        self.assertEqual(payload.get("STATE"), 0)
        self.assertEqual(payload.get("TAP_TYPE"), 3)
        self.assertEqual(payload.get("VTAP_TYPE"), 2)
        self.assertEqual(payload.get("VTAP_GROUP_IDS"), [95])
        self.assertEqual(str(payload.get("VNI")), "9")

    def test_network_location_export_and_import(self):
        policies = [
            {"NAME": "位置-云网络", "SRC_TYPE": 2, "SRC_SUB_TYPE": 22,
             "SRC_IP": ["10.1.0.1"], "NPB_TUNNEL_ID": 81},
            {"NAME": "位置-自定义", "SRC_TYPE": 2, "SRC_SUB_TYPE": 22,
             "SRC_IP": ["10.1.0.2"], "NPB_TUNNEL_ID": 81, "TAP_TYPE": 7},
        ]
        text = self._export_csv(policies, entries=ENTRIES_TAP)
        _comments, _header, rows = _parse_csv_document(text)
        by_name = {r["策略名称"]: r for r in rows}
        self.assertEqual(by_name["位置-云网络"]["网络位置"], "云网络")
        self.assertEqual(by_name["位置-自定义"]["网络位置"], "测试网络位置")

        # 云网络 / 旧数字：单参数导入即可解析。
        for raw, expected in (("云网络", 3), ("3", 3)):
            with self.subTest(location=raw):
                row = {"策略名称": "位置-%s" % raw, "采集点过滤类型": "网络资源",
                       "采集点过滤子类型": "IP地址", "采集点过滤IP": "10.1.1.1",
                       "分发点": "tun1", "网络位置": raw}
                payload = self._resolve_one(row)
                self.assertEqual(payload.get("TAP_TYPE"), expected)

        # 自定义网络位置名称：单参数 parse 保留名称，resolve 按 entries.tap_types 映射。
        custom_text = _new_csv({
            "策略名称": "位置-自定义-单参数", "采集点过滤类型": "网络资源",
            "采集点过滤子类型": "IP地址", "采集点过滤IP": "10.1.1.2",
            "分发点": "tun1", "网络位置": "测试网络位置"})
        fmt, items = server._opt_npb_import_payloads(custom_text)
        self.assertEqual(fmt, "csv")
        self.assertEqual(len(items), 1)
        custom_payload = server._opt_npb_resolve_policy(items[0], ENTRIES_TAP)
        self.assertEqual(custom_payload.get("TAP_TYPE"), 7)

        # 导出 → 单参数导入 → resolve 往返。
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(fmt, "csv")
        self.assertEqual(len(items), 2)
        payloads = [server._opt_npb_resolve_policy(item, ENTRIES_TAP)
                    for item in items]
        p2 = {p["NAME"]: p for p in payloads}
        self.assertEqual(p2["位置-云网络"]["TAP_TYPE"], 3)
        self.assertEqual(p2["位置-自定义"]["TAP_TYPE"], 7)

    def test_custom_network_location_resolve_requires_tap_types(self):
        row = {"策略名称": "位置-缺映射", "采集点过滤类型": "网络资源",
               "采集点过滤子类型": "IP地址", "采集点过滤IP": "10.1.1.3",
               "分发点": "tun1", "网络位置": "waf"}
        text = _new_csv(row)
        fmt, items = server._opt_npb_import_payloads(text)
        self.assertEqual(fmt, "csv")
        self.assertEqual(len(items), 1)

        # entries 无 tap_types 或 tap_types 中没有该名称时，resolve 明确报错。
        entries_no_waf = dict(ENTRIES, tap_types=[{"id": 3, "name": "云网络"}])
        for label, entries in (("no-tap-types", ENTRIES),
                               ("tap-types-missing-name", entries_no_waf)):
            with self.subTest(entries=label):
                with self.assertRaises(server.ApiError) as ctx:
                    server._opt_npb_resolve_policy(items[0], entries)
                message = str(ctx.exception)
                self.assertIn("waf", message)
                self.assertIn("网络位置", message)

        # entries 提供 waf 映射后，单参数 parse 的条目可解析。
        entries_waf = dict(ENTRIES, tap_types=[
            {"id": 3, "name": "云网络"}, {"id": 7, "name": "waf"}])
        payload = server._opt_npb_resolve_policy(items[0], entries_waf)
        self.assertEqual(payload.get("TAP_TYPE"), 7)

        # worker 风格：传 tap_types 导入时直接校验并解析为数字。
        fmt, items2 = server._opt_npb_import_payloads(
            text, tap_types=entries_waf["tap_types"])
        payload2 = server._opt_npb_resolve_policy(items2[0], entries_waf)
        self.assertEqual(payload2.get("TAP_TYPE"), 7)


class NpbCsvDefaultsAndContextTests(NpbCsvHumanTestCase):
    def test_defaults_applied_when_optional_columns_blank(self):
        row = {"策略名称": "默认值策略", "采集点过滤类型": "计算资源",
               "采集点过滤子类型": "云主机", "采集点过滤VPC": "vpc1",
               "采集点过滤云主机": "vm1", "分发点": "tun1"}
        payload = self._resolve_one(row)
        self.assertEqual(payload.get("SRC_TYPE"), 1)
        self.assertEqual(payload.get("SRC_SUB_TYPE"), 11)
        self.assertEqual(payload.get("DIRECTION"), 1)
        self.assertEqual(payload.get("DISTRIBUTE"), 1)
        self.assertEqual(payload.get("STATE"), 1)
        self.assertEqual(payload.get("VTAP_TYPE"), 1)
        self.assertEqual(payload.get("TAP_TYPE"), 3)
        self.assertEqual(str(payload.get("VNI")), "0")
        self.assertEqual(payload.get("TEAM_ID"), 1)
        self.assertEqual(payload.get("BUSINESS_ID"), 1)
        self._assert_all_agents(payload)
        self.assertIn(payload.get("PROTOCOL"), (None, ""),
                      "协议留空应为任意")
        self.assertIn(payload.get("PAYLOAD_SLICE"), (None, "", 0, "0"),
                      "Payload 留空应为完整")
        self._assert_peer_empty(payload)

        # 可选列整个不存在时也应使用相同默认值。
        minimal_header = ("策略名称", "采集点过滤VPC", "采集点过滤云主机", "分发点")
        minimal_row = {"策略名称": "最小表头策略", "采集点过滤VPC": "vpc1",
                       "采集点过滤云主机": "vm1", "分发点": "tun1"}
        payload2 = self._resolve_one(minimal_row, header=minimal_header)
        for field, expected in (("DIRECTION", 1), ("DISTRIBUTE", 1),
                                ("STATE", 1), ("VTAP_TYPE", 1),
                                ("TAP_TYPE", 3), ("TEAM_ID", 1),
                                ("BUSINESS_ID", 1)):
            self.assertEqual(payload2.get(field), expected, field)
        self.assertEqual((payload2.get("SRC_TYPE"),
                          payload2.get("SRC_SUB_TYPE")), (1, 11))
        self.assertEqual(str(payload2.get("VNI")), "0")
        self._assert_all_agents(payload2)
        self._assert_peer_empty(payload2)

    def test_types_derived_from_resource_columns(self):
        cases = [
            ("vm", {"采集点过滤VPC": "vpc1", "采集点过滤云主机": "vm1"}, (1, 11),
             {"SRC_VM_ID": [41]}),
            ("subnet", {"采集点过滤VPC": "vpc1", "采集点过滤子网": "sub1"}, (2, 21),
             {"SRC_VL2_ID": [61]}),
            ("ip", {"采集点过滤IP": "10.1.1.1"}, (2, 22), {}),
            ("service", {"采集点过滤容器集群": "prod", "采集点过滤命名空间": "default",
                         "采集点过滤服务": "svc1"}, (3, 31),
             {"SRC_POD_SERVICE_ID": [35]}),
            ("workload", {"采集点过滤容器集群": "prod", "采集点过滤命名空间": "default",
                          "采集点过滤工作负载": "web"}, (3, 32),
             {"SRC_POD_GROUP_ID": [31]}),
            ("pod", {"采集点过滤容器集群": "prod", "采集点过滤命名空间": "default",
                     "采集点过滤Pod": "pod1"}, (3, 33), {"SRC_POD_ID": [37]}),
        ]
        header_without_types = tuple(
            h for h in HEADERS_38 if h not in ("采集点过滤类型", "采集点过滤子类型"))
        for label, fields, exp_types, extra in cases:
            with self.subTest(resource=label):
                row = {"策略名称": "推导-%s" % label, "分发点": "tun1"}
                row.update(fields)
                # 1) 表头没有类型列
                payload = self._resolve_one(row, header=header_without_types)
                self.assertEqual((payload.get("SRC_TYPE"),
                                  payload.get("SRC_SUB_TYPE")), exp_types)
                for key, expected in extra.items():
                    self.assertEqual(payload.get(key), expected, key)
                if label == "ip":
                    self.assertIn("10.1.1.1", _tokens(payload.get("SRC_IP")))
                # 2) 表头有类型列但单元格留空
                payload2 = self._resolve_one(row)
                self.assertEqual((payload2.get("SRC_TYPE"),
                                  payload2.get("SRC_SUB_TYPE")), exp_types)

        # 只填类型、由资源列推导子类型
        p_type_only = self._resolve_one({
            "策略名称": "只填类型", "采集点过滤类型": "计算资源",
            "采集点过滤VPC": "vpc1", "采集点过滤云主机": "vm1", "分发点": "tun1"})
        self.assertEqual((p_type_only.get("SRC_TYPE"),
                          p_type_only.get("SRC_SUB_TYPE")), (1, 11))
        # 只填子类型、自动推导父类型
        p_sub_only = self._resolve_one({
            "策略名称": "只填子类型", "采集点过滤子类型": "工作负载",
            "采集点过滤容器集群": "prod", "采集点过滤命名空间": "default",
            "采集点过滤工作负载": "web", "分发点": "tun1"})
        self.assertEqual((p_sub_only.get("SRC_TYPE"),
                          p_sub_only.get("SRC_SUB_TYPE")), (3, 32))
        self.assertEqual(p_sub_only.get("SRC_POD_GROUP_ID"), [31])

    def test_same_side_columns_disambiguate_duplicate_resource_names(self):
        cases = [
            ("pod-prod2-default",
             {"采集点过滤容器集群": "prod2", "采集点过滤命名空间": "default",
              "采集点过滤工作负载": "web"},
             {"SRC_POD_CLUSTER_ID": 12, "SRC_POD_NAMESPACE_ID": 22,
              "SRC_POD_GROUP_ID": [32], "SRC_POD_GROUP_NAME": ["web"]}),
            ("pod-prod-ns2",
             {"采集点过滤容器集群": "prod", "采集点过滤命名空间": "ns2",
              "采集点过滤工作负载": "web"},
             {"SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 23,
              "SRC_POD_GROUP_ID": [33], "SRC_POD_GROUP_NAME": ["web"]}),
            ("vm-vpc2",
             {"采集点过滤VPC": "vpc2", "采集点过滤云主机": "vm1"},
             {"SRC_EPC_ID": 52, "SRC_VM_ID": [43]}),
            ("subnet-vpc2",
             {"采集点过滤VPC": "vpc2", "采集点过滤子网": "sub1"},
             {"SRC_EPC_ID": 52, "SRC_VL2_ID": [62]}),
            ("service-prod2",
             {"采集点过滤容器集群": "prod2", "采集点过滤命名空间": "default",
              "采集点过滤服务": "svc1"},
             {"SRC_POD_CLUSTER_ID": 12, "SRC_POD_NAMESPACE_ID": 22,
              "SRC_POD_SERVICE_ID": [36]}),
            ("pod-prod2",
             {"采集点过滤容器集群": "prod2", "采集点过滤命名空间": "default",
              "采集点过滤Pod": "pod1"},
             {"SRC_POD_CLUSTER_ID": 12, "SRC_POD_NAMESPACE_ID": 22,
              "SRC_POD_ID": [38]}),
        ]
        for label, fields, expected in cases:
            with self.subTest(case=label):
                row = {"策略名称": "上下文-%s" % label, "分发点": "tun1"}
                row.update(fields)
                payload = self._resolve_one(row)
                for key, value in expected.items():
                    self.assertEqual(payload.get(key), value, key)

        # 对端侧同样使用同侧列补上下文。
        peer_vm = {
            "策略名称": "对端-VM", "分发点": "tun1",
            "采集点过滤VPC": "vpc1", "采集点过滤云主机": "vm2",
            "对端过滤类型": "计算资源", "对端过滤子类型": "云主机",
            "对端过滤VPC": "vpc2", "对端过滤云主机": "vm1",
        }
        p = self._resolve_one(peer_vm)
        self.assertEqual(p.get("DST_EPC_ID"), 52)
        self.assertEqual(p.get("DST_VM_ID"), [43])
        self.assertEqual(p.get("DST_TYPE"), 1)
        self.assertEqual(p.get("DST_SUB_TYPE"), 11)

        peer_pod = {
            "策略名称": "对端-容器", "分发点": "tun1",
            "采集点过滤VPC": "vpc1", "采集点过滤云主机": "vm2",
            "对端过滤类型": "容器资源", "对端过滤子类型": "工作负载",
            "对端过滤容器集群": "prod2", "对端过滤命名空间": "default",
            "对端过滤工作负载": "web",
        }
        p2 = self._resolve_one(peer_pod)
        self.assertEqual(p2.get("DST_TYPE"), 3)
        self.assertEqual(p2.get("DST_SUB_TYPE"), 32)
        self.assertEqual(p2.get("DST_POD_CLUSTER_ID"), 12)
        self.assertEqual(p2.get("DST_POD_NAMESPACE_ID"), 22)
        self.assertEqual(p2.get("DST_POD_GROUP_ID"), [32])

    def test_bracket_context_supplements_columns(self):
        # 容器资源：集群/命名空间只写在资源单元格括号中。
        p1 = self._resolve_one({
            "策略名称": "括号-工作负载", "分发点": "tun1",
            "采集点过滤工作负载": "web (集群=prod / 命名空间=default)"})
        self.assertEqual(p1.get("SRC_TYPE"), 3)
        self.assertEqual(p1.get("SRC_SUB_TYPE"), 32)
        self.assertEqual(p1.get("SRC_POD_CLUSTER_ID"), 11)
        self.assertEqual(p1.get("SRC_POD_NAMESPACE_ID"), 21)
        self.assertEqual(p1.get("SRC_POD_GROUP_ID"), [31])

        p2 = self._resolve_one({
            "策略名称": "括号-另一集群", "分发点": "tun1",
            "采集点过滤工作负载": "web (集群=prod2 / 命名空间=default)"})
        self.assertEqual(p2.get("SRC_POD_CLUSTER_ID"), 12)
        self.assertEqual(p2.get("SRC_POD_NAMESPACE_ID"), 22)
        self.assertEqual(p2.get("SRC_POD_GROUP_ID"), [32])

        # 列提供集群，括号补充命名空间。
        p3 = self._resolve_one({
            "策略名称": "列+括号", "分发点": "tun1",
            "采集点过滤容器集群": "prod2",
            "采集点过滤工作负载": "web (命名空间=default)"})
        self.assertEqual(p3.get("SRC_POD_CLUSTER_ID"), 12)
        self.assertEqual(p3.get("SRC_POD_NAMESPACE_ID"), 22)
        self.assertEqual(p3.get("SRC_POD_GROUP_ID"), [32])

        # 云主机：括号中带 VPC，自动回填采集点过滤VPC。
        p4 = self._resolve_one({
            "策略名称": "括号-云主机", "分发点": "tun1",
            "采集点过滤云主机": "vm1 (VPC=vpc2 / 可用区=az2)"})
        self.assertEqual(p4.get("SRC_EPC_ID"), 52)
        self.assertEqual(p4.get("SRC_VM_ID"), [43])
        self.assertEqual(p4.get("SRC_TYPE"), 1)
        self.assertEqual(p4.get("SRC_SUB_TYPE"), 11)

        # 列提供 VPC，括号补充可用区。
        p5 = self._resolve_one({
            "策略名称": "列+括号-VM", "分发点": "tun1",
            "采集点过滤VPC": "vpc2",
            "采集点过滤云主机": "vm1 (可用区=az2)"})
        self.assertEqual(p5.get("SRC_EPC_ID"), 52)
        self.assertEqual(p5.get("SRC_VM_ID"), [43])

        # 列与括号上下文一致时允许重复。
        p6 = self._resolve_one({
            "策略名称": "一致上下文", "分发点": "tun1",
            "采集点过滤容器集群": "prod", "采集点过滤命名空间": "default",
            "采集点过滤工作负载": "web (集群=prod / 命名空间=default)"})
        self.assertEqual(p6.get("SRC_POD_GROUP_ID"), [31])

    def test_explicit_context_conflict_with_columns_errors(self):
        conflicts = [
            ("cluster",
             {"采集点过滤容器集群": "prod2", "采集点过滤命名空间": "default",
              "采集点过滤工作负载": "web (集群=prod / 命名空间=default)"}),
            ("namespace",
             {"采集点过滤容器集群": "prod", "采集点过滤命名空间": "default",
              "采集点过滤工作负载": "web (集群=prod / 命名空间=ns2)"}),
            ("vpc",
             {"采集点过滤VPC": "vpc2",
              "采集点过滤云主机": "vm1 (VPC=vpc1 / 可用区=az1)"}),
        ]
        for label, fields in conflicts:
            with self.subTest(conflict=label):
                row = {"策略名称": "冲突-%s" % label, "分发点": "tun1"}
                row.update(fields)
                message = self._import_error(_new_csv(row))
                self.assertTrue(message.strip())

    def test_container_requires_cluster_and_namespace(self):
        cases = [
            ("workload-no-context",
             {"采集点过滤类型": "容器资源", "采集点过滤子类型": "工作负载",
              "采集点过滤工作负载": "web"}),
            ("service-no-context",
             {"采集点过滤类型": "容器资源", "采集点过滤子类型": "容器服务",
              "采集点过滤服务": "svc1"}),
            ("pod-no-context",
             {"采集点过滤类型": "容器资源", "采集点过滤子类型": "容器POD",
              "采集点过滤Pod": "pod1"}),
            ("cluster-only",
             {"采集点过滤类型": "容器资源", "采集点过滤子类型": "工作负载",
              "采集点过滤容器集群": "prod", "采集点过滤工作负载": "web"}),
            ("namespace-only",
             {"采集点过滤类型": "容器资源", "采集点过滤子类型": "工作负载",
              "采集点过滤命名空间": "default", "采集点过滤工作负载": "web"}),
            ("bracket-cluster-only",
             {"采集点过滤类型": "容器资源", "采集点过滤子类型": "工作负载",
              "采集点过滤工作负载": "web (集群=prod)"}),
        ]
        for label, fields in cases:
            with self.subTest(case=label):
                row = {"策略名称": "容器校验-%s" % label, "分发点": "tun1"}
                row.update(fields)
                message = self._import_error(_new_csv(row))
                self.assertTrue(
                    any(k in message for k in ("集群", "命名空间", "容器")),
                    message)

    def test_required_fields_and_missing_resources_validation(self):
        # 策略名称列缺失 / 为空
        self._import_error(
            _csv_text(("分发点", "采集点过滤VPC", "采集点过滤云主机"),
                      [{"分发点": "tun1", "采集点过滤VPC": "vpc1",
                        "采集点过滤云主机": "vm1"}]),
            contains="策略名称")
        self._import_error(_new_csv({
            "策略名称": "", "采集点过滤VPC": "vpc1", "采集点过滤云主机": "vm1",
            "分发点": "tun1"}))
        # 分发点缺失
        self._import_error(_new_csv({
            "策略名称": "无分发点", "采集点过滤类型": "计算资源",
            "采集点过滤子类型": "云主机", "采集点过滤VPC": "vpc1",
            "采集点过滤云主机": "vm1"}), contains="分发点")
        # 既无类型也无资源
        self._import_error(_new_csv({"策略名称": "无本端", "分发点": "tun1"}))
        # 类型为云主机但缺采集点过滤云主机
        self._import_error(_new_csv({
            "策略名称": "缺云主机", "采集点过滤类型": "计算资源",
            "采集点过滤子类型": "云主机", "采集点过滤VPC": "vpc1",
            "分发点": "tun1"}))
        # 类型为 IP地址但缺采集点过滤IP
        self._import_error(_new_csv({
            "策略名称": "缺IP", "采集点过滤类型": "网络资源",
            "采集点过滤子类型": "IP地址", "分发点": "tun1"}))
        # 容器资源缺具体资源
        self._import_error(_new_csv({
            "策略名称": "缺工作负载", "采集点过滤类型": "容器资源",
            "采集点过滤子类型": "工作负载", "采集点过滤容器集群": "prod",
            "采集点过滤命名空间": "default", "分发点": "tun1"}))
        # 只填类型、无子类型也无资源
        self._import_error(_new_csv({
            "策略名称": "只填父类型", "采集点过滤类型": "计算资源",
            "采集点过滤VPC": "vpc1", "分发点": "tun1"}))
        # 类型 / 子类型不匹配
        self._import_error(_new_csv({
            "策略名称": "类型不匹配", "采集点过滤类型": "计算资源",
            "采集点过滤子类型": "容器POD", "采集点过滤容器集群": "prod",
            "采集点过滤命名空间": "default", "采集点过滤Pod": "pod1",
            "分发点": "tun1"}))
        # 子类型与所填资源不匹配
        self._import_error(_new_csv({
            "策略名称": "资源不匹配", "采集点过滤类型": "计算资源",
            "采集点过滤子类型": "云主机", "采集点过滤VPC": "vpc1",
            "采集点过滤容器集群": "prod", "采集点过滤命名空间": "default",
            "采集点过滤工作负载": "web", "分发点": "tun1"}))
        # 云主机必须提供 VPC（列或括号上下文）
        message = self._import_error(_new_csv({
            "策略名称": "云主机缺VPC", "采集点过滤云主机": "vm2",
            "分发点": "tun1"}))
        self.assertIn("VPC", message)
        self._import_error(_new_csv({
            "策略名称": "云主机括号缺VPC",
            "采集点过滤云主机": "vm2 (可用区=az1)", "分发点": "tun1"}))
        # 资源不存在
        message = self._import_error(_new_csv({
            "策略名称": "资源不存在", "采集点过滤VPC": "vpc1",
            "采集点过滤云主机": "no-such-vm", "分发点": "tun1"}))
        self.assertTrue(message.strip())

    def test_peer_columns_optional_and_resolved(self):
        # 对端全部留空 = 不限制对端。
        payload = self._resolve_one({
            "策略名称": "无对端限制", "采集点过滤VPC": "vpc1",
            "采集点过滤云主机": "vm1", "分发点": "tun1"})
        self.assertEqual(payload.get("SRC_TYPE"), 1)
        self._assert_peer_empty(payload)

        # 对端 IP。
        payload_ip = self._resolve_one({
            "策略名称": "对端过滤IP", "采集点过滤VPC": "vpc1",
            "采集点过滤云主机": "vm1", "分发点": "tun1",
            "对端过滤类型": "网络资源", "对端过滤子类型": "IP地址",
            "对端过滤IP": "10.0.0.9"})
        self.assertEqual((payload_ip.get("DST_TYPE"),
                          payload_ip.get("DST_SUB_TYPE")), (2, 22))
        self.assertIn("10.0.0.9", _tokens(payload_ip.get("DST_IP")))

        # 对端过滤云主机（用 VPC 上下文区分重名）。
        payload_vm = self._resolve_one({
            "策略名称": "对端过滤云主机", "采集点过滤VPC": "vpc1",
            "采集点过滤云主机": "vm2", "分发点": "tun1",
            "对端过滤类型": "计算资源", "对端过滤子类型": "云主机",
            "对端过滤VPC": "vpc2", "对端过滤云主机": "vm1"})
        self.assertEqual((payload_vm.get("DST_TYPE"),
                          payload_vm.get("DST_SUB_TYPE")), (1, 11))
        self.assertEqual(payload_vm.get("DST_EPC_ID"), 52)
        self.assertEqual(payload_vm.get("DST_VM_ID"), [43])

        # 对端容器资源。
        payload_pod = self._resolve_one({
            "策略名称": "对端容器", "采集点过滤VPC": "vpc1",
            "采集点过滤云主机": "vm2", "分发点": "tun1",
            "对端过滤类型": "容器资源", "对端过滤子类型": "工作负载",
            "对端过滤容器集群": "prod2", "对端过滤命名空间": "default",
            "对端过滤工作负载": "web"})
        self.assertEqual(payload_pod.get("DST_POD_CLUSTER_ID"), 12)
        self.assertEqual(payload_pod.get("DST_POD_NAMESPACE_ID"), 22)
        self.assertEqual(payload_pod.get("DST_POD_GROUP_ID"), [32])


class NpbCsvCollectorTests(NpbCsvHumanTestCase):
    def _vm_row(self, **overrides):
        row = {"策略名称": "collector-policy", "采集点过滤VPC": "vpc1",
               "采集点过滤云主机": "vm1", "分发点": "tun1"}
        row.update(overrides)
        return row

    def test_collector_all_group_and_agent_import(self):
        # 留空 / 「全部」 = 全部采集器
        for label, extra in (("blank", {}),
                             ("literal-all", {"采集器": "全部"}),
                             ("all-with-type",
                              {"采集器类型": "采集器", "采集器": "全部"})):
            with self.subTest(case=label):
                payload = self._resolve_one(self._vm_row(**extra))
                self._assert_all_agents(payload)

        payload = self._resolve_one(self._vm_row(采集器="agent1"))
        self.assertEqual(payload.get("VTAP_TYPE"), 1)
        self.assertEqual(payload.get("VTAP_IDS"), [91])
        self.assertEqual(_tokens(payload.get("VTAP_GROUP_IDS")), [])

        payload = self._resolve_one(self._vm_row(
            采集器类型="采集器组", 采集器组="group1"))
        self.assertEqual(payload.get("VTAP_TYPE"), 2)
        self.assertEqual(payload.get("VTAP_GROUP_IDS"), [95])
        self.assertEqual(_tokens(payload.get("VTAP_IDS")), [])

        payload = self._resolve_one(self._vm_row(
            采集器类型="采集器组", 采集器组="全部"))
        self.assertEqual(payload.get("VTAP_TYPE"), 2)
        self.assertEqual(_tokens(payload.get("VTAP_GROUP_IDS")), [])

    def test_collector_export_and_round_trip(self):
        policies = [
            _vm_policy("采集器-全部", VTAP_TYPE=1, VTAP_IDS=[]),
            _vm_policy("采集器-指定", VTAP_TYPE=1, VTAP_IDS=[91]),
            _vm_policy("采集器-组", VTAP_TYPE=2, VTAP_GROUP_IDS=[95]),
            _vm_policy("采集器-组全部", VTAP_TYPE=2, VTAP_GROUP_IDS=[]),
        ]
        text = self._export_csv(policies)
        _comments, header, rows = _parse_csv_document(text)
        self.assertEqual(tuple(header), HEADERS_38)
        by_name = {r["策略名称"]: r for r in rows}
        self.assertEqual(by_name["采集器-全部"]["采集器类型"], "采集器")
        self.assertIn(by_name["采集器-全部"]["采集器"], ("全部", ""))
        self.assertEqual(by_name["采集器-全部"]["采集器组"], "")
        self.assertEqual(by_name["采集器-指定"]["采集器"], "agent1")
        self.assertEqual(by_name["采集器-指定"]["采集器组"], "")
        self.assertEqual(by_name["采集器-组"]["采集器类型"], "采集器组")
        self.assertEqual(by_name["采集器-组"]["采集器组"], "group1")
        self.assertEqual(by_name["采集器-组"]["采集器"], "")
        self.assertEqual(by_name["采集器-组全部"]["采集器类型"], "采集器组")
        self.assertIn(by_name["采集器-组全部"]["采集器组"], ("全部", ""))
        self.assertEqual(by_name["采集器-组全部"]["采集器"], "")

        _items, payloads = self._resolve(text, expect_count=4)
        p = {item["NAME"]: item for item in payloads}
        self._assert_all_agents(p["采集器-全部"])
        self.assertEqual(p["采集器-指定"].get("VTAP_TYPE"), 1)
        self.assertEqual(p["采集器-指定"].get("VTAP_IDS"), [91])
        self.assertEqual(p["采集器-组"].get("VTAP_TYPE"), 2)
        self.assertEqual(p["采集器-组"].get("VTAP_GROUP_IDS"), [95])
        self.assertEqual(p["采集器-组全部"].get("VTAP_TYPE"), 2)
        self.assertEqual(_tokens(p["采集器-组全部"].get("VTAP_GROUP_IDS")), [])


class NpbCsvExportTests(NpbCsvHumanTestCase):
    def test_csv_text_export_enums_and_context_omission(self):
        pod_item = {
            "NAME": "pod-export", "SRC_TYPE": 3, "SRC_SUB_TYPE": 32,
            "SRC_POD_CLUSTER_ID": 11, "SRC_POD_NAMESPACE_ID": 21,
            "SRC_POD_GROUP_ID": [31], "NPB_TUNNEL_ID": 81,
            "PROTOCOL": 6, "DIRECTION": 2, "DISTRIBUTE": 0,
            "VTAP_TYPE": 1, "VTAP_IDS": [91], "STATE": 0, "TAP_TYPE": 3,
            "TEAM_ID": 1, "BUSINESS_ID": 1, "VNI": "5",
            "ref_names": {
                "SRC_POD_CLUSTER_ID": "prod",
                "SRC_POD_NAMESPACE_ID": {"name": "default",
                                         "cluster": "prod"},
                "SRC_POD_GROUP_ID": [{"name": "web", "cluster": "prod",
                                      "namespace": "default"}],
                "NPB_TUNNEL_ID": "tun1",
                "VTAP_IDS": ["agent1"],
            },
        }
        text = server._opt_npb_csv_text([pod_item])
        _comments, header, rows = _parse_csv_document(text)
        self.assertEqual(tuple(header), HEADERS_38)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["采集点过滤类型"], "容器资源")
        self.assertEqual(row["采集点过滤子类型"], "工作负载")
        self.assertEqual(row["协议"], "TCP")
        self.assertEqual(row["流量方向"], "采集点→对端")
        self.assertEqual(row["流量处理"], "丢弃")
        self.assertEqual(row["采集器类型"], "采集器")
        self.assertEqual(row["采集器"], "agent1")
        self.assertEqual(row["状态"], "禁用")
        self.assertEqual(row["网络位置"], "云网络")
        self.assertEqual(row["采集点过滤容器集群"], "prod")
        self.assertEqual(row["采集点过滤命名空间"], "default")
        self.assertEqual(row["采集点过滤工作负载"], "web")
        self.assertNotIn("集群=", row["采集点过滤工作负载"])
        self.assertNotIn("命名空间=", row["采集点过滤工作负载"])
        self.assertEqual(row["分发点"], "tun1")

        _items, payloads = self._resolve(text, expect_count=1)
        p = payloads[0]
        self.assertEqual((p["SRC_TYPE"], p["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(p["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(p["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(p["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(p["SRC_POD_GROUP_NAME"], ["web"])
        self.assertEqual(p["VTAP_IDS"], [91])
        self.assertEqual(p["PROTOCOL"], 6)
        self.assertEqual(p["DIRECTION"], 2)
        self.assertEqual(p["STATE"], 0)
        self.assertEqual(p["NPB_TUNNEL_ID"], 81)

        # 缺少同侧列时，导出保留资源单元格里的上下文以便重新导入解析。
        bracket_item = {
            "NAME": "bracket-export", "SRC_TYPE": 3, "SRC_SUB_TYPE": 32,
            "SRC_POD_GROUP_ID": [31], "NPB_TUNNEL_ID": 81,
            "ref_names": {
                "SRC_POD_GROUP_ID": [{"name": "web", "cluster": "prod",
                                      "namespace": "default"}],
                "NPB_TUNNEL_ID": "tun1",
            },
        }
        text2 = server._opt_npb_csv_text([bracket_item])
        _c2, _h2, rows2 = _parse_csv_document(text2)
        cell = rows2[0]["采集点过滤工作负载"]
        self.assertIn("web", cell)
        self.assertIn("集群=prod", cell)
        self.assertIn("命名空间=default", cell)
        self.assertEqual(rows2[0]["采集点过滤容器集群"], "")
        self.assertEqual(rows2[0]["采集点过滤命名空间"], "")
        _items2, payloads2 = self._resolve(text2, expect_count=1)
        self.assertEqual(payloads2[0]["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(payloads2[0]["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(payloads2[0]["SRC_POD_NAMESPACE_ID"], 21)

        # 云主机：同侧 VPC 列已提供 VPC 时只写可用区上下文。
        vm_item = {
            "NAME": "vm-export", "SRC_TYPE": 1, "SRC_SUB_TYPE": 11,
            "SRC_EPC_ID": 51, "SRC_VM_ID": [41], "NPB_TUNNEL_ID": 81,
            "ref_names": {
                "SRC_EPC_ID": "vpc1",
                "SRC_VM_ID": [{"name": "vm1", "epc": "vpc1",
                               "az": "az1"}],
                "NPB_TUNNEL_ID": "tun1",
            },
        }
        text3 = server._opt_npb_csv_text([vm_item])
        _c3, _h3, rows3 = _parse_csv_document(text3)
        self.assertEqual(rows3[0]["采集点过滤VPC"], "vpc1")
        vm_cell = rows3[0]["采集点过滤云主机"]
        self.assertIn("vm1", vm_cell)
        self.assertIn("可用区=az1", vm_cell)
        self.assertNotIn("VPC=", vm_cell)
        _items3, payloads3 = self._resolve(text3, expect_count=1)
        self.assertEqual(payloads3[0]["SRC_EPC_ID"], 51)
        self.assertEqual(payloads3[0]["SRC_VM_ID"], [41])

    def test_export_protocol_names(self):
        for code, label in ((1, "ICMP"), (6, "TCP"), (17, "UDP"),
                            (47, "GRE")):
            with self.subTest(protocol=code):
                text = server._opt_npb_csv_text([{"NAME": "p",
                                                  "PROTOCOL": code}])
                _comments, _header, rows = _parse_csv_document(text)
                self.assertEqual(rows[0]["协议"], label)
        text = server._opt_npb_csv_text([{"NAME": "p"}])
        _comments, _header, rows = _parse_csv_document(text)
        self.assertEqual(rows[0]["协议"], "")

    def test_export_csv_comments_readable_enums_and_round_trip(self):
        policies = [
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
            _vm_policy("导出-云主机"),
            {
                "NAME": "导出-IP丢弃", "SRC_TYPE": 2, "SRC_SUB_TYPE": 22,
                "SRC_IP": ["10.1.1.1", "10.1.1.2"],
                "DST_TYPE": 2, "DST_SUB_TYPE": 22,
                "DST_IP": ["10.2.0.0/16"], "PROTOCOL": 1,
                "DIRECTION": 2, "DISTRIBUTE": 0, "NPB_TUNNEL_ID": 81,
                "VTAP_TYPE": 1, "VTAP_IDS": [], "STATE": 0, "TAP_TYPE": 3,
                "VNI": "1", "TEAM_ID": 1, "BUSINESS_ID": 1,
            },
        ]
        text = self._export_csv(policies)
        self.assertTrue(text.startswith("\ufeff"))
        self.assertTrue(text.lstrip("\ufeff").splitlines()[0].startswith("#"))
        comments, header, rows = _parse_csv_document(text)
        self.assertGreaterEqual(len(comments), 1)
        comment_text = "\n".join(comments)
        self.assertTrue("注释" in comment_text or "忽略" in comment_text)
        self.assertIn("采集点过滤", comment_text)
        self.assertIn("对端过滤", comment_text)
        self.assertEqual(tuple(header), HEADERS_38)
        for name in header:
            self.assertFalse(name.startswith("本端"), name)
            self.assertNotIn("源", name, name)
            self.assertNotIn("目的", name, name)
        for old in LEGACY_399_ONLY:
            self.assertNotIn(old, header)
        self.assertEqual(len(rows), 3)
        by_name = {r["策略名称"]: r for r in rows}

        pod = by_name["导出-工作负载"]
        self.assertEqual(pod["采集点过滤类型"], "容器资源")
        self.assertEqual(pod["采集点过滤子类型"], "工作负载")
        self.assertEqual(pod["对端过滤类型"], "网络资源")
        self.assertEqual(pod["对端过滤子类型"], "IP地址")
        self.assertEqual(pod["协议"], "TCP")
        self.assertEqual(pod["流量方向"], "采集点→对端")
        self.assertEqual(pod["流量处理"], "丢弃")
        self.assertEqual(pod["采集器类型"], "采集器组")
        self.assertEqual(pod["采集器组"], "group1")
        self.assertEqual(pod["采集器"], "")
        self.assertEqual(pod["状态"], "禁用")
        self.assertEqual(pod["网络位置"], "云网络")
        self.assertEqual(pod["采集点过滤容器集群"], "prod")
        self.assertEqual(pod["采集点过滤命名空间"], "default")
        self.assertEqual(pod["采集点过滤工作负载"], "web")
        self.assertEqual(pod["分发点"], "tun1")
        self.assertEqual(pod["流量标签"], "9")
        self.assertEqual(pod["Payload截断(字节)"], "128")
        self.assertEqual(pod["团队ID"], "2")
        self.assertEqual(pod["业务ID"], "3")
        self.assertEqual(set(_tokens(pod["采集点过滤端口"])), {"80", "443"})
        self.assertEqual(set(_tokens(pod["对端过滤端口"])), {"8080"})
        self.assertIn("10.0.0.9", _tokens(pod["对端过滤IP"]))

        vm = by_name["导出-云主机"]
        self.assertEqual(vm["采集点过滤类型"], "计算资源")
        self.assertEqual(vm["采集点过滤子类型"], "云主机")
        self.assertEqual(vm["采集点过滤VPC"], "vpc1")
        self.assertIn("vm1", vm["采集点过滤云主机"])
        self.assertIn("可用区=az1", vm["采集点过滤云主机"])
        self.assertNotIn("VPC=", vm["采集点过滤云主机"])
        self.assertEqual(vm["流量方向"], "双方向")
        self.assertEqual(vm["流量处理"], "分发")
        self.assertEqual(vm["状态"], "启用")
        self.assertEqual(vm["采集器类型"], "采集器")
        self.assertIn(vm["采集器"], ("全部", ""))
        self.assertEqual(vm["网络位置"], "云网络")

        ip = by_name["导出-IP丢弃"]
        self.assertEqual(ip["采集点过滤类型"], "网络资源")
        self.assertEqual(ip["采集点过滤子类型"], "IP地址")
        self.assertEqual(ip["对端过滤类型"], "网络资源")
        self.assertEqual(ip["对端过滤子类型"], "IP地址")
        self.assertEqual(ip["协议"], "ICMP")
        self.assertEqual(ip["流量方向"], "采集点→对端")
        self.assertEqual(ip["流量处理"], "丢弃")
        self.assertEqual(ip["状态"], "禁用")
        self.assertEqual(ip["采集器类型"], "采集器")
        self.assertIn(ip["采集器"], ("全部", ""))
        self.assertEqual(ip["网络位置"], "云网络")
        self.assertEqual(set(_tokens(ip["采集点过滤IP"])),
                         {"10.1.1.1", "10.1.1.2"})
        self.assertEqual(set(_tokens(ip["对端过滤IP"])), {"10.2.0.0/16"})

        items, payloads = self._resolve(text, expect_count=3)
        self.assertEqual([i["NAME"] for i in items],
                         [p["NAME"] for p in policies])
        p = {item["NAME"]: item for item in payloads}
        pod_p = p["导出-工作负载"]
        self.assertEqual((pod_p["SRC_TYPE"], pod_p["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(pod_p["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(pod_p["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(pod_p["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(pod_p["SRC_POD_GROUP_NAME"], ["web"])
        self.assertEqual(set(_tokens(pod_p["SRC_PORTS"])), {"80", "443"})
        self.assertEqual(set(_tokens(pod_p["DST_PORTS"])), {"8080"})
        self.assertEqual((pod_p["DST_TYPE"], pod_p["DST_SUB_TYPE"]), (2, 22))
        self.assertEqual(_tokens(pod_p["DST_IP"]), ["10.0.0.9"])
        self.assertEqual(pod_p["PROTOCOL"], 6)
        self.assertEqual(pod_p["DIRECTION"], 2)
        self.assertEqual(pod_p["DISTRIBUTE"], 0)
        self.assertEqual(pod_p["STATE"], 0)
        self.assertEqual(pod_p["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(pod_p["VNI"]), "9")
        self.assertEqual(pod_p["VTAP_TYPE"], 2)
        self.assertEqual(pod_p["VTAP_GROUP_IDS"], [95])
        self.assertEqual(pod_p["PAYLOAD_SLICE"], 128)
        self.assertEqual(pod_p["TAP_TYPE"], 3)
        self.assertEqual(pod_p["TEAM_ID"], 2)
        self.assertEqual(pod_p["BUSINESS_ID"], 3)

        vm_p = p["导出-云主机"]
        self.assertEqual((vm_p["SRC_TYPE"], vm_p["SRC_SUB_TYPE"]), (1, 11))
        self.assertEqual(vm_p["SRC_EPC_ID"], 51)
        self.assertEqual(vm_p["SRC_VM_ID"], [41])
        self.assertEqual(vm_p["DIRECTION"], 1)
        self.assertEqual(vm_p["DISTRIBUTE"], 1)
        self.assertEqual(vm_p["STATE"], 1)
        self.assertEqual(vm_p["TAP_TYPE"], 3)
        self._assert_all_agents(vm_p)
        self._assert_peer_empty(vm_p)

        ip_p = p["导出-IP丢弃"]
        self.assertEqual((ip_p["SRC_TYPE"], ip_p["SRC_SUB_TYPE"]), (2, 22))
        self.assertEqual(set(_tokens(ip_p["SRC_IP"])),
                         {"10.1.1.1", "10.1.1.2"})
        self.assertEqual(_tokens(ip_p["DST_IP"]), ["10.2.0.0/16"])
        self.assertEqual(ip_p["PROTOCOL"], 1)
        self.assertEqual(ip_p["DIRECTION"], 2)
        self.assertEqual(ip_p["DISTRIBUTE"], 0)
        self.assertEqual(ip_p["STATE"], 0)
        self._assert_all_agents(ip_p)
        self.assertEqual(ip_p["TAP_TYPE"], 3)

    def test_export_unresolved_reference_id_marker(self):
        text = self._export_csv([
            {"NAME": "缺资源策略", "SRC_TYPE": 1, "SRC_SUB_TYPE": 11,
             "SRC_EPC_ID": 51, "SRC_VM_ID": [999], "NPB_TUNNEL_ID": 81,
             "TAP_TYPE": 3},
        ])
        self.assertIn("ID:999", text)
        self._import_error(text, contains="ID:999")


class NpbCsvBackwardCompatTests(NpbCsvHumanTestCase):
    def test_old_399_endpoint_headers_still_import(self):
        row = {
            "策略名称": "旧399表头",
            "本端类型": "计算资源", "本端子类型": "云主机",
            "本端VPC": "vpc1", "本端云主机": "vm1",
            "对端类型": "网络资源", "对端子类型": "IP地址",
            "对端IP": "10.0.0.9",
            "协议": "TCP", "本端端口": "80,443", "对端端口": "8080",
            "流量方向": "本端→对端", "流量处理": "丢弃",
            "分发点": "tun1", "流量标签": "9",
            "采集器类型": "采集器组", "采集器组": "group1",
            "状态": "禁用", "网络位置": "云网络", "团队ID": "2", "业务ID": "3",
        }
        payload = self._resolve_one(row, header=OLD_HEADERS_399)
        self.assertEqual(payload.get("NAME"), "旧399表头")
        self.assertEqual((payload.get("SRC_TYPE"), payload.get("SRC_SUB_TYPE")),
                         (1, 11))
        self.assertEqual((payload.get("DST_TYPE"), payload.get("DST_SUB_TYPE")),
                         (2, 22))
        self.assertEqual(payload.get("SRC_EPC_ID"), 51)
        self.assertEqual(payload.get("SRC_VM_ID"), [41])
        self.assertIn("10.0.0.9", _tokens(payload.get("DST_IP")))
        self.assertEqual(payload.get("PROTOCOL"), 6)
        self.assertEqual(set(_tokens(payload.get("SRC_PORTS"))), {"80", "443"})
        self.assertEqual(set(_tokens(payload.get("DST_PORTS"))), {"8080"})
        self.assertEqual(payload.get("DIRECTION"), 2)
        self.assertEqual(payload.get("DISTRIBUTE"), 0)
        self.assertEqual(payload.get("STATE"), 0)
        self.assertEqual(payload.get("TAP_TYPE"), 3)
        self.assertEqual(payload.get("VTAP_TYPE"), 2)
        self.assertEqual(payload.get("VTAP_GROUP_IDS"), [95])
        self.assertEqual(str(payload.get("VNI")), "9")
        self.assertEqual(payload.get("TEAM_ID"), 2)
        self.assertEqual(payload.get("BUSINESS_ID"), 3)

        # 旧 0.399 表头 + 旧数字枚举 / 旧方向数字也兼容。
        numeric = {
            "策略名称": "旧399数字", "本端类型": "1", "本端子类型": "11",
            "本端VPC": "vpc1", "本端云主机": "vm2",
            "对端类型": "2", "对端子类型": "22", "对端IP": "10.0.0.8",
            "协议": "17", "流量方向": "2", "流量处理": "0",
            "状态": "0", "TAP类型": "3", "分发点": "tun1",
            "团队ID": "1", "业务ID": "1", "流量标签": "0",
        }
        p2 = self._resolve_one(numeric, header=OLD_HEADERS_399)
        self.assertEqual((p2.get("SRC_TYPE"), p2.get("SRC_SUB_TYPE")), (1, 11))
        self.assertEqual((p2.get("DST_TYPE"), p2.get("DST_SUB_TYPE")), (2, 22))
        self.assertEqual(p2.get("SRC_VM_ID"), [42])
        self.assertEqual(p2.get("PROTOCOL"), 17)
        self.assertEqual(p2.get("DIRECTION"), 2)
        self.assertEqual(p2.get("DISTRIBUTE"), 0)
        self.assertEqual(p2.get("STATE"), 0)

    def test_short_collector_peer_filter_headers_still_import(self):
        rows = [
            {
                "策略名称": "简写-VM",
                "采集点类型": "计算资源", "采集点子类型": "云主机",
                "采集点VPC": "vpc1", "采集点云主机": "vm1",
                "对端类型": "网络资源", "对端子类型": "IP地址",
                "对端IP": "10.0.0.9",
                "协议": "TCP", "采集点端口": "80,443", "对端端口": "8080",
                "流量方向": "采集点→对端", "流量处理": "丢弃",
                "分发点": "tun1", "流量标签": "9",
                "采集器类型": "采集器组", "采集器组": "group1",
                "状态": "禁用", "网络位置": "云网络",
                "团队ID": "2", "业务ID": "3",
            },
            {
                "策略名称": "简写-工作负载",
                "采集点类型": "容器资源", "采集点子类型": "工作负载",
                "采集点容器集群": "prod", "采集点命名空间": "default",
                "采集点工作负载": "web",
                "对端类型": "容器资源", "对端子类型": "工作负载",
                "对端容器集群": "prod2", "对端命名空间": "default",
                "对端工作负载": "web",
                "分发点": "tun1", "采集点端口": "80",
                "流量方向": "双方向",
            },
            {
                "策略名称": "简写-IP",
                "采集点类型": "网络资源", "采集点子类型": "IP地址",
                "采集点IP": "10.1.1.1", "分发点": "tun1",
            },
            {
                "策略名称": "简写-子网",
                "采集点类型": "网络资源", "采集点子类型": "子网",
                "采集点VPC": "vpc1", "采集点子网": "sub1",
                "对端类型": "网络资源", "对端子类型": "子网",
                "对端VPC": "vpc2", "对端子网": "sub1",
                "分发点": "tun1",
            },
            {
                "策略名称": "简写-服务",
                "采集点类型": "容器资源", "采集点子类型": "容器服务",
                "采集点容器集群": "prod", "采集点命名空间": "default",
                "采集点服务": "svc1",
                "对端类型": "容器资源", "对端子类型": "容器服务",
                "对端容器集群": "prod2", "对端命名空间": "default",
                "对端服务": "svc1",
                "分发点": "tun1",
            },
            {
                "策略名称": "简写-Pod",
                "采集点类型": "容器资源", "采集点子类型": "容器POD",
                "采集点容器集群": "prod", "采集点命名空间": "default",
                "采集点Pod": "pod1",
                "对端类型": "容器资源", "对端子类型": "容器POD",
                "对端容器集群": "prod2", "对端命名空间": "default",
                "对端Pod": "pod1",
                "分发点": "tun1",
            },
            {
                "策略名称": "简写-对端VM",
                "采集点类型": "计算资源", "采集点子类型": "云主机",
                "采集点VPC": "vpc1", "采集点云主机": "vm2",
                "对端类型": "计算资源", "对端子类型": "云主机",
                "对端VPC": "vpc2", "对端云主机": "vm1",
                "分发点": "tun1",
            },
        ]
        fmt, items = _import_items(_csv_text(SHORT_HEADERS_38, rows))
        self.assertEqual(fmt, "csv")
        self.assertEqual(len(items), len(rows))
        payloads = {item["NAME"]: server._opt_npb_resolve_policy(item, ENTRIES)
                    for item in items}

        vm = payloads["简写-VM"]
        self.assertEqual((vm["SRC_TYPE"], vm["SRC_SUB_TYPE"]), (1, 11))
        self.assertEqual((vm["DST_TYPE"], vm["DST_SUB_TYPE"]), (2, 22))
        self.assertEqual(vm["SRC_EPC_ID"], 51)
        self.assertEqual(vm["SRC_VM_ID"], [41])
        self.assertIn("10.0.0.9", _tokens(vm["DST_IP"]))
        self.assertEqual(vm["PROTOCOL"], 6)
        self.assertEqual(set(_tokens(vm["SRC_PORTS"])), {"80", "443"})
        self.assertEqual(set(_tokens(vm["DST_PORTS"])), {"8080"})
        self.assertEqual(vm["DIRECTION"], 2)
        self.assertEqual(vm["DISTRIBUTE"], 0)
        self.assertEqual(vm["STATE"], 0)
        self.assertEqual(vm["VTAP_TYPE"], 2)
        self.assertEqual(vm["VTAP_GROUP_IDS"], [95])
        self.assertEqual(vm["TAP_TYPE"], 3)
        self.assertEqual(str(vm["VNI"]), "9")

        wl = payloads["简写-工作负载"]
        self.assertEqual((wl["SRC_TYPE"], wl["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(wl["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(wl["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(wl["SRC_POD_GROUP_ID"], [31])
        self.assertEqual((wl["DST_TYPE"], wl["DST_SUB_TYPE"]), (3, 32))
        self.assertEqual(wl["DST_POD_CLUSTER_ID"], 12)
        self.assertEqual(wl["DST_POD_NAMESPACE_ID"], 22)
        self.assertEqual(wl["DST_POD_GROUP_ID"], [32])
        self.assertEqual(wl["DIRECTION"], 1)

        ip = payloads["简写-IP"]
        self.assertEqual((ip["SRC_TYPE"], ip["SRC_SUB_TYPE"]), (2, 22))
        self.assertIn("10.1.1.1", _tokens(ip["SRC_IP"]))

        subnet = payloads["简写-子网"]
        self.assertEqual((subnet["SRC_TYPE"], subnet["SRC_SUB_TYPE"]), (2, 21))
        self.assertEqual(subnet["SRC_EPC_ID"], 51)
        self.assertEqual(subnet["SRC_VL2_ID"], [61])
        self.assertEqual((subnet["DST_TYPE"], subnet["DST_SUB_TYPE"]), (2, 21))
        self.assertEqual(subnet["DST_EPC_ID"], 52)
        self.assertEqual(subnet["DST_VL2_ID"], [62])

        svc = payloads["简写-服务"]
        self.assertEqual((svc["SRC_TYPE"], svc["SRC_SUB_TYPE"]), (3, 31))
        self.assertEqual(svc["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(svc["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(svc["SRC_POD_SERVICE_ID"], [35])
        self.assertEqual((svc["DST_TYPE"], svc["DST_SUB_TYPE"]), (3, 31))
        self.assertEqual(svc["DST_POD_CLUSTER_ID"], 12)
        self.assertEqual(svc["DST_POD_NAMESPACE_ID"], 22)
        self.assertEqual(svc["DST_POD_SERVICE_ID"], [36])

        pod = payloads["简写-Pod"]
        self.assertEqual((pod["SRC_TYPE"], pod["SRC_SUB_TYPE"]), (3, 33))
        self.assertEqual(pod["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(pod["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(pod["SRC_POD_ID"], [37])
        self.assertEqual((pod["DST_TYPE"], pod["DST_SUB_TYPE"]), (3, 33))
        self.assertEqual(pod["DST_POD_CLUSTER_ID"], 12)
        self.assertEqual(pod["DST_POD_NAMESPACE_ID"], 22)
        self.assertEqual(pod["DST_POD_ID"], [38])

        peer_vm = payloads["简写-对端VM"]
        self.assertEqual((peer_vm["SRC_TYPE"], peer_vm["SRC_SUB_TYPE"]), (1, 11))
        self.assertEqual(peer_vm["SRC_EPC_ID"], 51)
        self.assertEqual(peer_vm["SRC_VM_ID"], [42])
        self.assertEqual((peer_vm["DST_TYPE"], peer_vm["DST_SUB_TYPE"]), (1, 11))
        self.assertEqual(peer_vm["DST_EPC_ID"], 52)
        self.assertEqual(peer_vm["DST_VM_ID"], [43])

    def test_old_42_column_csv_imports_and_resolved_names_win(self):
        workload_row = {
            "策略名称": "旧42工作负载", "源类型": "3", "源子类型": "32",
            "源容器集群": "prod",
            "源命名空间": "default (集群=prod)",
            "源工作负载": "web (集群=prod / 命名空间=default)",
            "源工作负载名称": "旧工作负载名",
            "目的类型": "2", "目的子类型": "22", "目的IP": "10.0.0.9",
            "协议": "6", "源端口": "80",
            "采集器": "agent1", "采集器类型": "1",
            "分发开关": "0", "方向": "2", "TAP类型": "3",
            "分发点": "tun1", "团队ID": "1", "业务ID": "1",
            "流量标签": "9", "状态": "0", "负载切片": "128",
        }
        service_row = {
            "策略名称": "旧42服务", "源类型": "3", "源子类型": "31",
            "源容器集群": "prod", "源命名空间": "default",
            "源服务": "svc1 (集群=prod / 命名空间=default)",
            "源服务名称": "旧服务名", "协议": "17",
            "采集器": "全部", "采集器类型": "1",
            "分发开关": "1", "方向": "1", "TAP类型": "3",
            "分发点": "tun1", "团队ID": "1", "业务ID": "1",
            "流量标签": "4", "状态": "1",
        }
        name_only_row = {
            "策略名称": "旧42名称列", "源工作负载名称": "web",
            "源容器集群": "prod", "源命名空间": "default",
            "分发点": "tun1", "流量标签": "0",
        }
        fmt, items = _import_items(_old_csv(
            [workload_row, service_row, name_only_row]))
        self.assertEqual(fmt, "csv")
        self.assertEqual(len(items), 3)
        payloads = {server._opt_npb_resolve_policy(i, ENTRIES)["NAME"]: i
                    for i in items}
        p = {name: server._opt_npb_resolve_policy(item, ENTRIES)
             for name, item in payloads.items()}

        wl = p["旧42工作负载"]
        self.assertEqual((wl["SRC_TYPE"], wl["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(wl["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(wl["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(wl["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(wl["SRC_POD_GROUP_NAME"], ["web"])
        self.assertEqual(wl["PROTOCOL"], 6)
        self.assertEqual(_tokens(wl["SRC_PORTS"]), ["80"])
        self.assertEqual((wl["DST_TYPE"], wl["DST_SUB_TYPE"]), (2, 22))
        self.assertEqual(_tokens(wl["DST_IP"]), ["10.0.0.9"])
        self.assertEqual(wl["DIRECTION"], 2)
        self.assertEqual(wl["DISTRIBUTE"], 0)
        self.assertEqual(wl["STATE"], 0)
        self.assertEqual(wl["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(wl["VNI"]), "9")
        self.assertEqual(wl["VTAP_TYPE"], 1)
        self.assertEqual(wl["VTAP_IDS"], [91])
        self.assertEqual(wl["TAP_TYPE"], 3)
        self.assertEqual(wl["PAYLOAD_SLICE"], 128)

        svc = p["旧42服务"]
        self.assertEqual((svc["SRC_TYPE"], svc["SRC_SUB_TYPE"]), (3, 31))
        self.assertEqual(svc["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(svc["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(svc["SRC_POD_SERVICE_ID"], [35])
        self.assertEqual(svc["SRC_POD_SERVICE_NAME"], ["svc1"])
        self.assertEqual(svc["PROTOCOL"], 17)
        self._assert_all_agents(svc)

        no_id = p["旧42名称列"]
        self.assertEqual((no_id["SRC_TYPE"], no_id["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(no_id["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(no_id["SRC_POD_GROUP_NAME"], ["web"])

    def test_old_four_column_csv_still_imports(self):
        text = (
            "\ufeff# 旧版四列规则仍兼容\n"
            "名称,采集点过滤规则,分发点,流量标签\n"
            "旧策略,\"端口：80 集群：prod 工作负载：web(default)\",tun1,9\n"
            "# 中间注释\n"
            "旧VM策略,\"VPC：vpc1 (az1) 云服务器：vm1 端口：80\",tun1,2\n"
            "# 末尾注释\n"
        )
        fmt, items = _import_items(text)
        self.assertEqual(fmt, "legacy")
        self.assertEqual(len(items), 2)
        pod = server._opt_npb_csv_payload(items[0], ENTRIES)
        self.assertEqual(pod["NAME"], "旧策略")
        self.assertEqual((pod["SRC_TYPE"], pod["SRC_SUB_TYPE"]), (3, 32))
        self.assertEqual(pod["SRC_POD_CLUSTER_ID"], 11)
        self.assertEqual(pod["SRC_POD_NAMESPACE_ID"], 21)
        self.assertEqual(pod["SRC_POD_GROUP_ID"], [31])
        self.assertEqual(pod["SRC_POD_GROUP_NAME"], ["web"])
        self.assertEqual(_tokens(pod["SRC_PORTS"]), ["80"])
        self.assertEqual(pod["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(pod["VNI"]), "9")
        self.assertEqual(pod["DIRECTION"], 1)
        self.assertEqual(pod["DISTRIBUTE"], 1)
        self.assertEqual(pod["STATE"], 1)
        self.assertEqual(pod["TAP_TYPE"], 3)
        self.assertEqual(pod["TEAM_ID"], 1)
        self.assertEqual(pod["BUSINESS_ID"], 1)

        vm = server._opt_npb_csv_payload(items[1], ENTRIES)
        self.assertEqual(vm["NAME"], "旧VM策略")
        self.assertEqual((vm["SRC_TYPE"], vm["SRC_SUB_TYPE"]), (1, 11))
        self.assertEqual(vm["SRC_EPC_ID"], 51)
        self.assertEqual(vm["SRC_VM_ID"], [41])
        self.assertEqual(_tokens(vm["SRC_PORTS"]), ["80"])
        self.assertEqual(vm["NPB_TUNNEL_ID"], 81)
        self.assertEqual(str(vm["VNI"]), "2")
        self.assertEqual(vm["DIRECTION"], 1)
        self.assertEqual(vm["DISTRIBUTE"], 1)
        self.assertEqual(vm["STATE"], 1)
        self.assertEqual(vm["TAP_TYPE"], 3)

    def test_unresolved_id_placeholders_fail_at_resolve_stage(self):
        new_id_csv = _new_csv({
            "策略名称": "ID占位-新表头", "采集点过滤类型": "计算资源",
            "采集点过滤子类型": "云主机", "采集点过滤VPC": "vpc1",
            "采集点过滤云主机": "ID:123", "分发点": "tun1"})
        # 导入阶段不因单个 ID 占位失败，便于批量逐条失败。
        fmt, items = _import_items(new_id_csv)
        self.assertEqual(fmt, "csv")
        self.assertEqual(len(items), 1)
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_npb_resolve_policy(items[0], ENTRIES)
        self.assertIn("ID:123", str(ctx.exception))
        self._import_error(new_id_csv, contains="ID:123")

        old_id_csv = _old_csv({
            "策略名称": "ID占位-旧表头", "源类型": "1", "源子类型": "11",
            "源VPC": "vpc1", "源云主机": "ID:456",
            "分发点": "tun1"})
        self._import_error(old_id_csv, contains="ID:456")

        old_399_id_csv = _csv_text(OLD_HEADERS_399, [{
            "策略名称": "ID占位-旧399表头", "本端类型": "1",
            "本端子类型": "11", "本端VPC": "vpc1",
            "本端云主机": "ID:457", "分发点": "tun1"}])
        self._import_error(old_399_id_csv, contains="ID:457")

        tunnel_id = _new_csv({
            "策略名称": "ID占位-分发点", "采集点过滤VPC": "vpc1",
            "采集点过滤云主机": "vm1", "分发点": "ID:789"})
        self._import_error(tunnel_id, contains="ID:789")


class NpbCsvRejectionTests(NpbCsvHumanTestCase):
    def test_error_messages_use_collector_peer_filter_terminology(self):
        cases = [
            ("missing-host",
             {"策略名称": "缺主机", "采集点过滤类型": "计算资源",
              "采集点过滤子类型": "云主机", "采集点过滤VPC": "vpc1",
              "分发点": "tun1"}, "采集点过滤"),
            ("missing-cluster",
             {"策略名称": "缺集群", "采集点过滤类型": "容器资源",
              "采集点过滤子类型": "工作负载", "采集点过滤工作负载": "web",
              "分发点": "tun1"}, "采集点过滤"),
            ("bad-type",
             {"策略名称": "坏类型", "采集点过滤类型": "未知类型",
              "采集点过滤VPC": "vpc1", "采集点过滤云主机": "vm1",
              "分发点": "tun1"}, "采集点过滤"),
            ("context-conflict",
             {"策略名称": "冲突", "采集点过滤容器集群": "prod2",
              "采集点过滤命名空间": "default",
              "采集点过滤工作负载": "web (集群=prod / 命名空间=default)",
              "分发点": "tun1"}, "采集点过滤"),
            ("peer-container-missing-context",
             {"策略名称": "对端缺上下文", "采集点过滤VPC": "vpc1",
              "采集点过滤云主机": "vm1",
              "对端过滤类型": "容器资源", "对端过滤子类型": "工作负载",
              "对端过滤工作负载": "web", "分发点": "tun1"}, "对端过滤"),
        ]
        for label, row, needle in cases:
            with self.subTest(case=label):
                message = self._import_error(_new_csv(row))
                self.assertIn(needle, message, message)
                self.assertNotIn("本端", message, message)

        # 即使填写 0.399 旧表头，报错也应使用 0.400 新术语。
        old_row = {
            "策略名称": "旧表缺主机", "本端类型": "计算资源",
            "本端子类型": "云主机", "本端VPC": "vpc1", "分发点": "tun1",
        }
        old_message = self._import_error(
            _csv_text(OLD_HEADERS_399, [old_row]))
        self.assertIn("采集点过滤", old_message)
        self.assertNotIn("本端", old_message)

    def test_unknown_and_duplicate_columns_rejected(self):
        unknown = _csv_text(
            ("策略名称", "采集点过滤VPC", "采集点过滤云主机", "分发点", "未知列"),
            [{"策略名称": "p", "采集点过滤VPC": "vpc1", "采集点过滤云主机": "vm1",
              "分发点": "tun1", "未知列": "x"}])
        self._import_error(unknown, contains="未知列")

        old_unknown = ("\ufeff策略名称,源端口号,分发点,流量标签\n"
                       "p,80,tun1,1\n")
        self._import_error(old_unknown, contains="源端口号")

        for headers in (
            ("策略名称", "NAME", "采集点过滤VPC", "采集点过滤云主机", "分发点"),
            ("策略名称", "采集点过滤类型", "SRC_TYPE", "采集点过滤VPC", "采集点过滤云主机",
             "分发点"),
            ("策略名称", "采集点过滤类型", "本端类型", "采集点过滤VPC",
             "采集点过滤云主机", "分发点"),
            ("策略名称", "采集点过滤类型", "采集点类型", "采集点过滤VPC",
             "采集点过滤云主机", "分发点"),
            ("策略名称", "采集点过滤VPC", "采集点过滤云主机", "分发点", "策略名称"),
        ):
            with self.subTest(headers=headers):
                text = _csv_text(headers, [{
                    "策略名称": "p", "NAME": "p", "采集点过滤VPC": "vpc1",
                    "采集点过滤云主机": "vm1", "分发点": "tun1"}])
                message = self._import_error(text)
                self.assertTrue("重复" in message or "冲突" in message,
                                message)

    def test_invalid_vni_json_and_empty_inputs_rejected(self):
        for vni in ("16777216", "-1", "abc"):
            with self.subTest(vni=vni):
                text = _new_csv({
                    "策略名称": "vni", "采集点过滤VPC": "vpc1",
                    "采集点过滤云主机": "vm1", "分发点": "tun1",
                    "流量标签": vni})
                self._import_error(text, contains="流量标签")

        for json_text in ('{"policies": []}', "[]", '[{"NAME": "p"}]'):
            with self.subTest(json=json_text[:12]):
                message = self._import_error(json_text)
                self.assertIn("CSV", message)

        for empty_text in ("", "   \n",
                           "\ufeff# 只有注释\n# 第二行\n"):
            with self.subTest(text=empty_text[:12]):
                self._import_error(empty_text)

    def test_invalid_enum_and_protocol_values_rejected(self):
        base = {"策略名称": "bad-enum", "采集点过滤VPC": "vpc1",
                "采集点过滤云主机": "vm1", "分发点": "tun1"}
        cases = [
            ("type", {"采集点过滤类型": "未知类型"}, ENTRIES),
            ("sub_type", {"采集点过滤类型": "计算资源",
                          "采集点过滤子类型": "未知子类型"}, ENTRIES),
            ("protocol", {"协议": "NOTAPROTO"}, ENTRIES),
            ("direction", {"流量方向": "未知方向"}, ENTRIES),
            ("action", {"流量处理": "未知处理"}, ENTRIES),
            ("state", {"状态": "未知状态"}, ENTRIES),
            ("collector_type", {"采集器类型": "未知类型"}, ENTRIES),
            ("tap_type", {"网络位置": "不存在的位置"}, ENTRIES_TAP),
        ]
        for label, extra, entries in cases:
            with self.subTest(case=label):
                row = dict(base)
                row.update(extra)
                self._import_error(_new_csv(row), entries=entries)


if __name__ == "__main__":
    unittest.main(verbosity=2)
