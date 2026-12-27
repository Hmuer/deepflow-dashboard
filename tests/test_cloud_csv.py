"""Cloud resource CSV import regression tests (stdlib only, no DeepFlow network)."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-cloud-csv-test-")
os.environ["DF_DATA_DIR"] = _TMP

import server  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def _state(domains=None, regions=None, azs=None, epcs=None, subnets=None,
           vms=None, vifs=None):
    st = {
        "domains": domains or [],
        "regions": regions or [],
        "azs": azs or [],
        "epcs": epcs or [],
        "subnets": subnets or [],
        "vms": vms or [],
        "vifs": vifs or [],
    }
    st["known"] = dict((k, set(server._opt_cloud_ukey(r) for r in st[k]))
                       for k in server._OPT_CLOUD_KINDS)
    st["index"] = server._opt_cloud_build_index(st)
    return st


def _job(jid="cloud-test"):
    server._OPT_JOBS[jid] = {
        "id": jid, "kind": "cloud_import", "env": "demo", "env_name": "Demo",
        "title": "test", "status": "running", "dry_run": False,
        "created_at": server._opt_now_ms(), "finished_at": 0,
        "total": 0, "done": 0, "success": 0, "skipped": 0, "failed": 0,
        "message": "", "error": "", "results": [], "results_total": 0,
        "meta": {},
    }
    return jid


HEADER = ("云平台,区域,可用区,VPC,子网,子网CIDR,云主机,IP,MAC,"
          "网卡名称,云主机类型,子网类型,子网是否VIP\n")


class CloudCsvParseTests(unittest.TestCase):
    def test_template_has_headers_and_examples(self):
        text = server._opt_cloud_template_csv()
        self.assertTrue(text.startswith("\ufeff"))
        self.assertIn("云平台,区域,可用区,VPC,子网,子网CIDR,云主机,IP,MAC", text)
        rows = server._opt_cloud_csv_parse(text)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["ip"], "10.0.0.1")
        self.assertEqual(rows[1]["ifname"], "eth1")
        self.assertEqual(rows[0]["domain"], "示例云平台")

    def test_aliases_and_defaults(self):
        text = ("云平台,区域,可用区,EPC,子网,子网CIDR,云服务器,IP地址,MAC地址\n"
                "d,r,a,e,s,10.0.0.0/24,vm,10.0.0.1,00-00-00-00-00-01\n")
        rows = server._opt_cloud_csv_parse(text)
        self.assertEqual(rows[0]["epc"], "e")
        self.assertEqual(rows[0]["vm"], "vm")
        self.assertEqual(rows[0]["mac"], "00:00:00:00:00:01")
        self.assertEqual(rows[0]["ifname"], "eth0")
        self.assertEqual(rows[0]["htype"], 1)
        self.assertEqual(rows[0]["net_type"], 4)
        self.assertEqual(rows[0]["is_vip"], 0)
        self.assertEqual(rows[0]["cidrs"], ["10.0.0.0/24"])

    def test_chinese_enum_values(self):
        text = HEADER + (
            "d,r,a,e,s,10.0.0.0/24,vm,10.0.0.1,00:00:00:00:00:01,eth0,1,外网,是\n")
        rows = server._opt_cloud_csv_parse(text)
        self.assertEqual(rows[0]["net_type"], 3)
        self.assertEqual(rows[0]["is_vip"], 1)
        text = HEADER + (
            "d,r,a,e,s,10.0.0.0/24,vm,10.0.0.1,00:00:00:00:00:01,eth0,1,内网,否\n")
        rows = server._opt_cloud_csv_parse(text)
        self.assertEqual(rows[0]["net_type"], 4)
        self.assertEqual(rows[0]["is_vip"], 0)

    def test_missing_required_column(self):
        with self.assertRaises(server.ApiError):
            server._opt_cloud_csv_parse("云平台,区域\nD,R\n")

    def test_duplicate_ip_with_different_mac_is_rejected(self):
        text = HEADER + (
            "d,r,a,e,s,10.0.0.0/24,vm1,10.0.0.1,00:00:00:00:00:01,eth0,1,4,0\n"
            "d,r,a,e,s,10.0.0.0/24,vm2,10.0.0.1,00:00:00:00:00:02,eth0,1,4,0\n")
        with self.assertRaises(server.ApiError) as cm:
            server._opt_cloud_csv_parse(text)
        self.assertIn("IP 10.0.0.1 重复", str(cm.exception))

    def test_same_subnet_different_type_is_rejected(self):
        text = HEADER + (
            "d,r,a,e,s,10.0.0.0/24,vm1,10.0.0.1,00:00:00:00:00:01,eth0,1,4,0\n"
            "d,r,a,e,s,10.0.0.0/24,vm2,10.0.0.2,00:00:00:00:00:02,eth0,1,3,0\n")
        with self.assertRaises(server.ApiError) as cm:
            server._opt_cloud_csv_parse(text)
        self.assertIn("类型 / VIP 不一致", str(cm.exception))

    def test_same_vm_different_htype_is_rejected(self):
        text = HEADER + (
            "d,r,a,e,s,10.0.0.0/24,vm,10.0.0.1,00:00:00:00:00:01,eth0,1,4,0\n"
            "d,r,a,e,s,10.0.0.0/24,vm,10.0.0.2,00:00:00:00:00:02,eth1,2,4,0\n")
        with self.assertRaises(server.ApiError) as cm:
            server._opt_cloud_csv_parse(text)
        self.assertIn("云主机 vm 的类型不一致", str(cm.exception))

    def test_invalid_cidr(self):
        text = HEADER + (
            "d,r,a,e,s,10.0.0.0/99,vm,10.0.0.1,00:00:00:00:00:01,eth0,1,4,0\n")
        with self.assertRaises(server.ApiError) as cm:
            server._opt_cloud_csv_parse(text)
        self.assertIn("子网CIDR", str(cm.exception))


class CloudCsvPlanTests(unittest.TestCase):
    def setUp(self):
        self.domain = {"ID": "d-1", "LCUUID": "dom-1", "NAME": "D"}
        self.region = {"ID": 1, "LCUUID": "reg-1", "NAME": "R",
                       "DOMAIN_LCUUIDS": ["dom-1"]}
        self.az = {"ID": 2, "LCUUID": "az-1", "NAME": "A",
                   "REGION": "reg-1", "DOMAIN": "dom-1"}
        self.epc = {"ID": 3, "LCUUID": "epc-1", "NAME": "V",
                    "REGION": "reg-1", "DOMAIN": "dom-1"}
        self.subnet = {"ID": 4, "LCUUID": "sub-1", "NAME": "S",
                       "EPC_ID": 3, "AZ": "az-1", "REGION": "reg-1",
                       "NETS": [{"PREFIX": "10.0.0.0", "NETMASK": 24}]}
        self.vm = {"ID": 5, "LCUUID": "vm-1", "NAME": "VM",
                   "DOMAIN": "dom-1", "REGION": "reg-1", "AZ": "az-1",
                   "EPC_ID": 3}
        self.state = _state([self.domain], [self.region], [self.az],
                            [self.epc], [self.subnet], [self.vm])

    def _row(self, **kw):
        row = {"domain": "D", "region": "R", "az": "A", "epc": "V",
               "subnet": "S", "cidrs": ["10.0.0.0/24"], "vm": "VM",
               "ip": "10.0.0.10", "mac": "00:00:00:00:00:10",
               "ifname": "eth0", "htype": 1, "net_type": 4, "is_vip": 0,
               "line": 1}
        row.update(kw)
        return row

    def test_existing_chain_is_reused_and_new_vif_is_planned(self):
        plan = server._opt_cloud_csv_plan(self._row(), self.state, self.domain)
        self.assertIs(plan["region"], self.region)
        self.assertIs(plan["az"], self.az)
        self.assertIs(plan["epc"], self.epc)
        self.assertIs(plan["subnet"], self.subnet)
        self.assertIs(plan["vm"], self.vm)
        self.assertIsNone(plan["vif"])

    def test_missing_subnet_requires_cidr(self):
        st = _state([self.domain], [self.region], [self.az], [self.epc], [], [])
        with self.assertRaises(server.ApiError) as cm:
            server._opt_cloud_csv_plan(self._row(cidrs=[]), st, self.domain)
        self.assertIn("子网CIDR", str(cm.exception))

    def test_duplicate_ifname_on_vm_is_conflict(self):
        vif = {"ID": 6, "LCUUID": "vif-1", "DEVICE_ID": 5, "SUBNET_ID": 4,
               "IPS": ["10.0.0.11"], "MAC": "00:00:00:00:00:11", "NAME": "eth0"}
        st = _state([self.domain], [self.region], [self.az], [self.epc],
                    [self.subnet], [self.vm], [vif])
        with self.assertRaises(server.ApiError) as cm:
            server._opt_cloud_csv_plan(self._row(), st, self.domain)
        self.assertIn("同名网卡", str(cm.exception))

    def test_ip_conflict_is_rejected(self):
        vif = {"ID": 6, "LCUUID": "vif-1", "DEVICE_ID": 5, "SUBNET_ID": 4,
               "IPS": ["10.0.0.10"], "MAC": "00:00:00:00:00:99", "NAME": "eth1"}
        st = _state([self.domain], [self.region], [self.az], [self.epc],
                    [self.subnet], [self.vm], [vif])
        with self.assertRaises(server.ApiError) as cm:
            server._opt_cloud_csv_plan(self._row(), st, self.domain)
        self.assertIn("IP 10.0.0.10 已被其他网口占用", str(cm.exception))


class CloudCsvWorkerTests(unittest.TestCase):
    def setUp(self):
        self.domain = {"ID": "d-1", "LCUUID": "dom-1", "NAME": "D"}
        self.state = _state([self.domain], [], [], [], [], [], [])
        self.env = {"id": "demo", "name": "Demo"}

    def test_dry_run_does_not_post_and_simulates_duplicate_rows(self):
        text = HEADER + (
            "D,R,A,V,S,10.9.0.0/24,VM,10.9.0.10,00:00:00:00:00:10,eth0,1,4,0\n"
            "D,R,A,V,S,10.9.0.0/24,VM,10.9.0.11,00:00:00:00:00:11,eth1,1,4,0\n")
        jid = _job()
        with mock.patch.object(server, "_opt_cloud_csv_state", return_value=self.state), \
                mock.patch.object(server, "_opt_cloud_post") as post, \
                mock.patch.object(server.time, "sleep", return_value=None):
            server._opt_cloud_csv_worker(jid, self.env, text, dry_run=True)
        post.assert_not_called()
        job = server._opt_job_get(jid)
        self.assertEqual(job["status"], "running")  # worker itself leaves status to job runner
        self.assertEqual(job["success"], 2)
        self.assertIn("将创建区域 R", job["results"][0]["message"])
        self.assertIn("复用区域 R", job["results"][1]["message"])
        self.assertIn("复用云主机 VM", job["results"][1]["message"])

    def test_unknown_domain_fails_without_creating(self):
        text = HEADER + (
            "NOPE,R,A,V,S,10.9.0.0/24,VM,10.9.0.10,00:00:00:00:00:10,eth0,1,4,0\n")
        jid = _job()
        with mock.patch.object(server, "_opt_cloud_csv_state", return_value=self.state), \
                mock.patch.object(server, "_opt_cloud_post") as post:
            with self.assertRaises(server.ApiError) as cm:
                server._opt_cloud_csv_worker(jid, self.env, text, dry_run=True)
        post.assert_not_called()
        self.assertIn("云平台 NOPE 不存在", str(cm.exception))

    def test_actual_import_creates_chain_with_expected_payloads(self):
        text = HEADER + (
            "D,新区域,新可用区,新VPC,新子网,10.9.0.0/24,新云主机,"
            "10.9.0.10,00:00:00:00:00:10,eth0,1,4,0\n")
        calls = []

        def fake_post(env, path, payload, label):
            calls.append((path, payload, label))
            if path.endswith("/regions"):
                return {"OPT_STATUS": "SUCCESS", "DATA": {
                    "ID": 101, "LCUUID": "reg-new", "NAME": "新区域"}}
            if path.endswith("/azs"):
                return {"OPT_STATUS": "SUCCESS", "DATA": {
                    "ID": 102, "LCUUID": "az-new", "NAME": "新可用区",
                    "REGION": "reg-new", "DOMAIN": "dom-1"}}
            if path.endswith("/epcs"):
                return {"OPT_STATUS": "SUCCESS", "DATA": {
                    "ID": 103, "LCUUID": "epc-new", "NAME": "新VPC",
                    "REGION": "reg-new", "DOMAIN": "dom-1"}}
            if path.endswith("/subnets"):
                return {"OPT_STATUS": "SUCCESS", "DATA": {
                    "ID": 104, "LCUUID": "sub-new", "NAME": "新子网",
                    "EPC_ID": 103, "AZ": "az-new", "REGION": "reg-new"}}
            if path.endswith("/vms"):
                return {"OPT_STATUS": "SUCCESS", "DATA": {
                    "ID": 105, "LCUUID": "vm-new", "NAME": "新云主机",
                    "DOMAIN": "dom-1", "REGION": "reg-new", "AZ": "az-new",
                    "EPC_ID": 103}}
            if path.endswith("/vinterfaces"):
                return {"OPT_STATUS": "SUCCESS", "DATA": {
                    "ID": 106, "LCUUID": "vif-new", "DEVICE_ID": 105,
                    "DEVICE_TYPE": 1, "SUBNET_ID": 104,
                    "IPS": ["10.9.0.10"], "MAC": "00:00:00:00:00:10",
                    "NAME": "eth0"}}
            raise AssertionError(path)

        jid = _job()
        with mock.patch.object(server, "_opt_cloud_csv_state", return_value=self.state), \
                mock.patch.object(server, "_opt_cloud_post", side_effect=fake_post), \
                mock.patch.object(server.time, "sleep", return_value=None):
            server._opt_cloud_csv_worker(jid, self.env, text, dry_run=False)
        job = server._opt_job_get(jid)
        self.assertEqual(job["success"], 1)
        self.assertEqual(len(calls), 6)
        paths = [c[0] for c in calls]
        self.assertEqual(paths, [
            "/api/deepflow-server/v2/regions",
            "/api/deepflow-server/v2/azs",
            "/api/deepflow-server/v2/epcs",
            "/api/deepflow-server/v2/subnets",
            "/api/deepflow-server/v2/vms",
            "/api/deepflow-server/v2/vinterfaces",
        ])
        by_path = dict((c[0], c[1]) for c in calls)
        self.assertEqual(by_path["/api/deepflow-server/v2/regions"], {"NAME": "新区域"})
        self.assertEqual(by_path["/api/deepflow-server/v2/azs"]["REGION"], "reg-new")
        self.assertEqual(by_path["/api/deepflow-server/v2/azs"]["DOMAIN"], "dom-1")
        self.assertEqual(by_path["/api/deepflow-server/v2/epcs"]["REGION"], "reg-new")
        self.assertEqual(by_path["/api/deepflow-server/v2/subnets"]["EPC_ID"], 103)
        self.assertEqual(by_path["/api/deepflow-server/v2/subnets"]["NETS"],
                         ["10.9.0.0/24"])
        self.assertEqual(by_path["/api/deepflow-server/v2/subnets"]["NET_TYPE"], 4)
        self.assertEqual(by_path["/api/deepflow-server/v2/vms"]["AZ"], "az-new")
        self.assertEqual(by_path["/api/deepflow-server/v2/vms"]["HTYPE"], 1)
        vif = by_path["/api/deepflow-server/v2/vinterfaces"]
        self.assertEqual(vif["DEVICE_ID"], 105)
        self.assertEqual(vif["SUBNET_ID"], 104)
        self.assertEqual(vif["IPS"], ["10.9.0.10"])
        self.assertEqual(vif["MAC"], "00:00:00:00:00:10")
        self.assertEqual(vif["DEVICE_TYPE"], 1)


class CloudCsvStaticTests(unittest.TestCase):
    def _read(self, name):
        with open(os.path.join(ROOT, name), "r", encoding="utf-8") as fh:
            return fh.read()

    def test_page_has_csv_controls(self):
        for name in ("static/ops-cloud.html", "static/ops-tools.html"):
            html = self._read(name)
            for snippet in (
                'id="cloudCsvRunBtn"', 'id="cloudCsvFile"', 'id="cloudCsvDry"',
                'id="cloudCsvText"', 'href="/api/ops-tools/cloud/template"',
                "CSV 全量录入", "子网CIDR", "网卡名称",
            ):
                with self.subTest(page=name, snippet=snippet):
                    self.assertIn(snippet, html)

    def test_cloud_entry_is_csv_only(self):
        js = self._read("static/ops-tools.js")
        for name in ("static/ops-cloud.html", "static/ops-tools.html"):
            html = self._read(name)
            for snippet in (
                "cloudRunBtn", "cloudRows", "cloudDomain", "cloudRegion",
                "cloudAz", "cloudEpc", "cloudSubnet", "按级联快速录入",
            ):
                with self.subTest(page=name, snippet=snippet):
                    self.assertNotIn(snippet, html)
        for snippet in (
            "cloudRunBtn", "cloudRows", "cloudDomain", "cloudRegion",
            "cloudAz", "cloudEpc", "cloudSubnet", "refreshCloudSelects",
            "loadCloudOptions", "cloud-options", "/api/ops-tools/cloud/import\"",
        ):
            with self.subTest(snippet=snippet):
                self.assertNotIn(snippet, js)

    def test_server_has_csv_routes_and_worker(self):
        src = self._read("server.py")
        for snippet in (
            'path == "/api/ops-tools/cloud/template"',
            'path == "/api/ops-tools/cloud/import-csv"',
            "def _opt_cloud_template_csv",
            "def _opt_cloud_csv_worker",
            "def _opt_cloud_csv_parse",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, src)
        for snippet in (
            "def _opt_cloud_options", "def _opt_cloud_import_worker",
            'path == "/api/ops-tools/cloud-options"',
            'path == "/api/ops-tools/cloud/import"',
        ):
            with self.subTest(removed=snippet):
                self.assertNotIn(snippet, src)

    def test_help_mentions_csv_import(self):
        html = self._read("static/help-content.html")
        for snippet in (
            "CSV 全量录入", "/api/ops-tools/cloud/template",
            "/api/ops-tools/cloud/import-csv", "云平台本身必须已存在",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)
        for snippet in ("按级联快速录入", "/api/ops-tools/cloud-options",
                        'POST /api/ops-tools/cloud/import</code>'):
            with self.subTest(removed=snippet):
                self.assertNotIn(snippet, html)


if __name__ == "__main__":
    unittest.main()
