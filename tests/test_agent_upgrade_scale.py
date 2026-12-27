"""Collector batch upgrade scale tests: preview, paging, compact selection, job results paging.

Fully offline; uses a temporary data directory and mocks DeepFlow rows/PATCH.
"""

import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

if not os.environ.get("DF_DATA_DIR"):
    _TMP = tempfile.mkdtemp(prefix="df-agent-scale-test-")
    os.environ["DF_DATA_DIR"] = _TMP
else:
    _TMP = os.environ["DF_DATA_DIR"]

import server  # noqa: E402


ENV = {"id": "scale-env", "name": "Scale Env"}
JOB_ID = "test-agent-scale-job"

HOST_X86 = "deepflow-agent-x86-5886"
HOST_ARM = "deepflow-agent-aarch-5886"
CTR_X86 = "registry.example/agent:v6.6.5886"
CTR_ARM = "registry.example/agent-arm:v6.6.5886"
REPO = [
    {"NAME": HOST_X86, "ARCH": "x86", "OS": "Linux", "REV_COUNT": "5886", "K8S_IMAGE": ""},
    {"NAME": HOST_ARM, "ARCH": "aarch", "OS": "Linux", "REV_COUNT": "5886", "K8S_IMAGE": ""},
    {"NAME": CTR_X86, "ARCH": "x86", "OS": "Linux", "REV_COUNT": "5886", "K8S_IMAGE": CTR_X86},
    {"NAME": CTR_ARM, "ARCH": "aarch", "OS": "Linux", "REV_COUNT": "5886", "K8S_IMAGE": CTR_ARM},
]
IMAGES = {
    "host": {"x86_64": HOST_X86, "aarch64": HOST_ARM},
    "container": {"x86_64": CTR_X86, "aarch64": CTR_ARM},
}


def make_agent(i, typ=1, arch="x86_64", rev="5800", state=1,
               lc=True, group=None, cluster="", curimg="", os_name="Linux"):
    name = "agent-%05d" % i
    return {
        "name": name, "id": 100000 + i,
        "lcuuid": ("lc-%05d" % i) if lc else "",
        "type": typ, "type_label": "容器-V" if typ in (7, 8) else "KVM",
        "image_kind": "container" if typ in (7, 8) else "host",
        "arch": arch, "arch_raw": arch,
        "state": state, "state_label": "运行" if state == 1 else "失联",
        "revision": ("B_LC_RELEASE_v6_6 " + rev) if rev else "",
        "revision_num": int(rev) if rev and rev.isdigit() else None,
        "complete_revision": "", "expected_revision": "", "upgrade_package": "",
        "group": group if group is not None else ("g-%03d" % (i % 100)),
        "group_lcuuid": "", "cluster": cluster,
        "controller": "10.0.0.1", "os": os_name,
        "current_image": curimg, "current_k8s_image": curimg,
        "boot_time": 0,
    }


def make_repo_image_rows():
    return [dict(x) for x in REPO]


class AgentScaleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="df-agent-scale-case-")
        self._old_file = server._OPT_FILE
        server._OPT_FILE = os.path.join(self.tmp, "ops_tools.json")
        with server._OPT_LOCK:
            self._jobs_backup = server.OrderedDict(server._OPT_JOBS)
            server._OPT_JOBS.clear()
            server._OPT_JOBS[JOB_ID] = self._make_job()
        self.addCleanup(self._restore)
        self._save_patcher = mock.patch.object(
            server, "_opt_store_save_locked", lambda: None)
        self._save_patcher.start()
        self.addCleanup(self._save_patcher.stop)
        self._save2_patcher = mock.patch.object(
            server, "_opt_store_save", lambda: None)
        self._save2_patcher.start()
        self.addCleanup(self._save2_patcher.stop)
        server._opt_agents_cache_clear()

    def tearDown(self):
        server._opt_agents_cache_clear()

    def _restore(self):
        with server._OPT_LOCK:
            server._OPT_JOBS.clear()
            server._OPT_JOBS.update(self._jobs_backup)
        server._OPT_FILE = self._old_file
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_job(self, jid=JOB_ID, kind="agent_upgrade", env="scale-env",
                  created_at=1):
        return {
            "id": jid, "kind": kind, "env": env,
            "env_name": "Scale Env", "title": "测试批量升级采集器",
            "status": "running", "dry_run": False, "created_at": created_at,
            "finished_at": 0, "total": 0, "done": 0, "success": 0,
            "skipped": 0, "failed": 0, "message": "", "error": "",
            "results": [], "results_total": 0, "meta": {},
        }

    def _reset_job(self):
        with server._OPT_LOCK:
            server._OPT_JOBS[JOB_ID] = self._make_job()

    def _info(self, agents):
        return {
            "environment": {"id": ENV["id"], "name": ENV["name"]},
            "agents": agents,
            "images": [
                {"name": HOST_X86, "arch": "x86_64", "kind": "host",
                 "kind_label": "非容器镜像", "k8s_image": "",
                 "rev_count": "5886", "revision_num": 5886},
                {"name": HOST_ARM, "arch": "aarch64", "kind": "host",
                 "kind_label": "非容器镜像", "k8s_image": "",
                 "rev_count": "5886", "revision_num": 5886},
                {"name": CTR_X86, "arch": "x86_64", "kind": "container",
                 "kind_label": "容器镜像", "k8s_image": CTR_X86,
                 "rev_count": "5886", "revision_num": 5886},
                {"name": CTR_ARM, "arch": "aarch64", "kind": "container",
                 "kind_label": "容器镜像", "k8s_image": CTR_ARM,
                 "rev_count": "5886", "revision_num": 5886},
            ],
            "groups": [], "controllers": [],
            "summary": {"agents": len(agents), "host_agents": 0,
                        "container_agents": 0, "running": 0, "images": 4,
                        "host_images": 2, "container_images": 2},
            "errors": {}, "generated_at": 1,
        }

    def _mixed_agents(self):
        agents = []
        # 6 host x86 old (will upgrade), 2 host same (skip), 1 no lcuuid,
        # 1 unknown revision, 1 loongarch64 (missing image), 1 lost host,
        # 2 container x86 old, 1 container same, 1 container lost
        for i in range(6):
            agents.append(make_agent(i, 1, "x86_64", "5800"))
        agents.append(make_agent(6, 1, "x86_64", "5886"))
        agents.append(make_agent(7, 1, "x86_64", "5886"))
        agents.append(make_agent(8, 1, "x86_64", "5800", lc=False))
        agents.append(make_agent(9, 1, "x86_64", "unknown"))
        agents.append(make_agent(10, 1, "loongarch64", "5800"))
        agents.append(make_agent(11, 1, "x86_64", "5800", state=0))
        agents.append(make_agent(12, 7, "x86_64", "5800", curimg=CTR_X86))
        agents.append(make_agent(13, 7, "x86_64", "5800", curimg=CTR_X86))
        agents.append(make_agent(14, 8, "x86_64", "5886", curimg=CTR_X86))
        agents.append(make_agent(15, 8, "x86_64", "5800", state=0, curimg=CTR_X86))
        return agents

    def _fake_rows_for(self, agents):
        def fake(env, path):
            if path.endswith("/vtaps/"):
                return [dict(x) for x in agents]
            if path.endswith("/vtap-repo/"):
                return [dict(x) for x in REPO]
            if path.endswith("/vtap-groups/"):
                return []
            if path.endswith("/controllers/"):
                return [{"IP": "10.0.0.1", "NAME": "c", "STATE": 1}]
            raise AssertionError(path)
        return fake

    # ---- preview / plan consistency --------------------------------------

    def test_preview_counts_match_worker_for_mixed_population(self):
        agents = self._mixed_agents()
        info = self._info(agents)
        orig_overview = server._opt_agents_overview
        server._opt_agents_overview = mock.Mock(return_value=info)
        self.addCleanup(setattr, server, "_opt_agents_overview", orig_overview)
        body = {"env": ENV["id"], "scope": "all", "state_scope": "all",
                "selection_mode": "all", "images": IMAGES,
                "dry_run": True, "delay_seconds": 0}

        prev = server._opt_agents_preview(ENV, body)
        # host: 6 old upgrade + 2 same skip + 1 lcuuid + 1 version + 1 image
        #       + 1 lost upgrade; container: 2 old upgrade + 1 same skip + 1 lost upgrade
        self.assertEqual(prev["selection"], {
            "mode": "all", "selected": 16, "matched": 16, "all": 16})
        self.assertEqual(prev["counts"], {
            "selected": 16, "will_upgrade": 10, "skip": 3, "will_fail": 3,
            "missing_image": 1, "missing_version": 1, "missing_lcuuid": 1,
        })
        # The 8th agent is the only missing lcuuid, not in this selection;
        # exclude the two "same" hosts/container and inspect again.
        body2 = dict(body)
        body2["exclude_ids"] = ["lc-00006", "lc-00007", "lc-00014"]
        prev2 = server._opt_agents_preview(ENV, body2)
        self.assertEqual(prev2["selection"]["selected"], 13)
        self.assertEqual(prev2["counts"]["skip"], 0)
        self.assertEqual(prev2["counts"]["will_upgrade"], 10)
        self.assertEqual(prev2["counts"]["will_fail"], 3)

        # Worker produces exactly the same category totals (dry-run).
        with server._OPT_LOCK:
            server._OPT_JOBS[JOB_ID] = self._make_job()
        with mock.patch.object(server, "_opt_api_patch",
                               side_effect=AssertionError("no PATCH")):
            server._opt_agent_upgrade_worker(JOB_ID, ENV, body)
        with server._OPT_LOCK:
            job = dict(server._OPT_JOBS[JOB_ID])
            results = list(job["results"])
        self.assertEqual(job["total"], prev["counts"]["selected"])
        self.assertEqual(job["success"], prev["counts"]["will_upgrade"])
        self.assertEqual(job["skipped"], prev["counts"]["skip"])
        self.assertEqual(job["failed"], prev["counts"]["will_fail"])
        self.assertEqual(len(results), 16)
        self.assertEqual(job["meta"]["planned"], prev["counts"])

    def test_missing_lcuuid_is_not_counted_as_will_upgrade(self):
        agents = [make_agent(0, 1, "x86_64", "5800", lc=False),
                  make_agent(1, 1, "x86_64", "5800")]
        info = self._info(agents)
        with mock.patch.object(server, "_opt_agents_overview", return_value=info):
            prev = server._opt_agents_preview(ENV, {
                "scope": "host", "state_scope": "running",
                "selection_mode": "all", "images": {"host": {"x86_64": HOST_X86}},
            })
        self.assertEqual(prev["counts"]["selected"], 2)
        self.assertEqual(prev["counts"]["will_upgrade"], 1)
        self.assertEqual(prev["counts"]["missing_lcuuid"], 1)
        self.assertEqual(prev["counts"]["will_fail"], 1)
        # direct plan with the mocked info
        plan = server._opt_agent_plan(info, {
            "scope": "host", "selection_mode": "all",
            "images": {"host": {"x86_64": HOST_X86}},
        })
        self.assertEqual(plan["counts"]["selected"], 2)
        self.assertEqual(plan["counts"]["will_upgrade"], 1)
        self.assertEqual(plan["counts"]["missing_lcuuid"], 1)

    def test_preview_empty_selection_and_custom(self):
        agents = self._mixed_agents()
        info = self._info(agents)
        # empty custom preview => 200-style zero plan, no image validation
        with mock.patch.object(server, "_opt_agents_overview", return_value=info):
            prev = server._opt_agents_preview(ENV, {
                "scope": "host", "selection_mode": "custom",
                "agents": [], "agent_ids": [], "images": {},
            })
        self.assertEqual(prev["selection"]["selected"], 0)
        self.assertEqual(prev["counts"]["selected"], 0)
        self.assertEqual(prev["counts"]["will_upgrade"], 0)

        # custom 2 agents (one old, one lost) with host scope / running default
        with mock.patch.object(server, "_opt_agents_overview", return_value=info):
            prev = server._opt_agents_preview(ENV, {
                "scope": "host", "state_scope": "running",
                "selection_mode": "custom",
                "agent_ids": ["lc-00000", "lc-00011"],
                "agents": ["agent-00000", "agent-00011"],
                "images": {"host": {"x86_64": HOST_X86}},
            })
        self.assertEqual(prev["selection"]["mode"], "custom")
        self.assertEqual(prev["selection"]["selected"], 1)
        self.assertEqual(prev["counts"]["will_upgrade"], 1)

    def test_preview_bad_image_config_and_unknown_env(self):
        agents = self._mixed_agents()
        with mock.patch.object(server, "_opt_agents_overview",
                               return_value=self._info(agents)):
            with self.assertRaises(server.ApiError) as ctx:
                server._opt_agents_preview(ENV, {
                    "scope": "host", "selection_mode": "all",
                    "images": {"host": {"x86_64": CTR_X86}},
                })
        self.assertIn("镜像类型与配置不符", str(ctx.exception))

        # route-level env + error handling
        self.store = {
            "envs": [{"id": "scale-env", "name": "Scale Env"}],
            "active": "scale-env",
        }
        with mock.patch.object(server, "STORE", self.store):
            env, err = server._opt_route_env({"env": "ghost"})
            self.assertIsNone(env)
            self.assertEqual(err, "环境不存在或已删除")
            env, err = server._opt_route_env({"env": ""})
            self.assertEqual(env["id"], "scale-env")
            self.assertIsNone(err)

    def test_q_search_and_scope_filter_in_plan(self):
        agents = self._mixed_agents()
        agents[0]["group"] = "special-group"
        agents[0]["cluster"] = "k8s-special"
        agents[1]["current_k8s_image"] = "registry.example/special:v1"
        agents[1]["current_image"] = "registry.example/special:v1"
        agents[1]["image_kind"] = "container"
        agents[1]["type"] = 7
        info = self._info(agents)
        plan = server._opt_agent_plan(info, {
            "scope": "host", "state_scope": "all",
            "selection_mode": "all", "q": "special",
            "images": {"host": {"x86_64": HOST_X86}},
        })
        self.assertEqual(plan["selection"]["selected"], 1)
        self.assertEqual(plan["selection"]["matched"], 1)
        self.assertEqual(plan["filters"]["q"], "special")
        # multi-token search requires all tokens
        plan2 = server._opt_agent_plan(info, {
            "scope": "all", "state_scope": "all", "q": "agent-00001 special",
            "selection_mode": "all", "images": IMAGES,
        })
        self.assertEqual(plan2["selection"]["selected"], 1)

    # ---- paged overview ---------------------------------------------------

    def test_paged_overview_slicing_filters_and_bounds(self):
        agents = []
        for i in range(245):
            typ = 7 if i % 5 == 0 else 1
            arch = "aarch64" if i % 7 == 0 else "x86_64"
            state = 0 if i % 11 == 0 else 1
            rev = "5886" if i % 3 == 0 else "5800"
            agents.append(make_agent(i, typ, arch, rev, state=state))
        info = self._info(agents)
        page1 = server._opt_agents_paged(info, {
            "scope": "all", "state_scope": "all"}, page=1, page_size=50)
        self.assertTrue(page1["paged"])
        self.assertEqual(len(page1["agents"]), 50)
        self.assertEqual(page1["matched_total"], 245)
        self.assertEqual(page1["total"], 245)
        self.assertEqual(page1["page"], 1)
        self.assertEqual(page1["page_size"], 50)
        self.assertEqual(page1["pages"], 5)
        self.assertEqual([a["name"] for a in page1["agents"]],
                         ["agent-%05d" % i for i in range(50)])

        page_last = server._opt_agents_paged(info, {
            "scope": "all", "state_scope": "all"}, page=99, page_size=50)
        self.assertEqual(page_last["page"], 5)
        self.assertEqual(len(page_last["agents"]), 45)
        self.assertEqual(page_last["agents"][-1]["name"], "agent-00244")

        # page_size is clamped to 1..200
        big = server._opt_agents_paged(info, {
            "scope": "all", "state_scope": "all"}, page=1, page_size=9999)
        self.assertEqual(big["page_size"], 200)
        self.assertEqual(len(big["agents"]), 200)

        from urllib.parse import urlencode
        # scope=container only type 7/8, default state running
        cont = server._opt_agents_paged(info, {
            "scope": "container", "state_scope": "all"}, page=1, page_size=200)
        self.assertTrue(all(a["type"] in (7, 8) for a in cont["agents"]))
        self.assertEqual(cont["matched_total"], len([a for a in agents if a["type"] == 7]))

        # search / arch / state filters share the same semantics as plan
        plan = server._opt_agent_plan(info, {
            "scope": "host", "state_scope": "all", "arch": "aarch64",
            "q": "agent-000", "selection_mode": "all",
            "images": {"host": {"x86_64": HOST_X86, "aarch64": HOST_ARM}},
        })
        paged = server._opt_agents_paged(info, {
            "scope": "host", "state_scope": "all", "arch": "aarch64",
            "q": "agent-000"}, page=1, page_size=200)
        self.assertEqual(paged["matched_total"], plan["selection"]["matched"])

    def test_agents_cache_and_force_refresh(self):
        agents = self._mixed_agents()
        info = self._info(agents)
        calls = {"n": 0}

        def fake_overview(env):
            calls["n"] += 1
            return info

        with mock.patch.object(server, "_opt_agents_overview", side_effect=fake_overview):
            a = server._opt_agents_overview_cached(ENV)
            b = server._opt_agents_overview_cached(ENV)
            self.assertIs(a, b)
            self.assertEqual(calls["n"], 1)
            c = server._opt_agents_overview_cached(ENV, force=True)
            self.assertIs(c, info)
            self.assertEqual(calls["n"], 2)
            server._opt_agents_cache_clear(ENV["id"])
            d = server._opt_agents_overview_cached(ENV)
            self.assertEqual(calls["n"], 3)

    # ---- job results paging / retention -----------------------------------

    def test_agent_job_keeps_2000_plus_results_and_pages(self):
        with server._OPT_LOCK:
            job = server._OPT_JOBS[JOB_ID]
            job["total"] = 2100
        for i in range(2100):
            server._opt_job_add(JOB_ID, "agent-%05d" % i, "ok", "ok",
                                "升级采集器", extra={"lcuuid": "lc-%05d" % i})
        with server._OPT_LOCK:
            job = server._OPT_JOBS[JOB_ID]
            self.assertEqual(job["results_total"], 2100)
            self.assertEqual(job["done"], 2100)
            self.assertEqual(len(job["results"]), 2100)

        full = server._opt_job_public(job)
        self.assertEqual(len(full["results"]), 2100)
        self.assertEqual(full["results_total"], 2100)
        self.assertEqual(full["results_available"], 2100)
        self.assertEqual(full["results_keep"], server._OPT_AGENT_RESULT_KEEP)
        self.assertFalse(full["results_omitted"])

        light = server._opt_job_public(job, include_results=False)
        self.assertEqual(light["results"], [])
        self.assertEqual(light["results_total"], 2100)
        self.assertTrue(light["results_omitted"])

        chunk = server._opt_job_public(job, results_offset=2000,
                                       results_limit=500)
        self.assertEqual(len(chunk["results"]), 100)
        self.assertEqual(chunk["results"][0]["object"], "agent-02000")
        self.assertEqual(chunk["results_offset"], 2000)
        self.assertEqual(chunk["results_limit"], 500)
        self.assertTrue(chunk["results_omitted"])

        # non-agent jobs keep the legacy 2000 limit
        with server._OPT_LOCK:
            nid = "test-non-agent-job"
            server._OPT_JOBS[nid] = self._make_job(nid, kind="cloud_import")
        for i in range(2050):
            server._opt_job_add(nid, "row-%d" % i, "ok", "ok", "导入")
        with server._OPT_LOCK:
            nj = server._OPT_JOBS[nid]
            self.assertEqual(nj["results_total"], 2050)
            self.assertEqual(len(nj["results"]), 2000)
            self.assertEqual(nj["results"], [r for r in nj["results"]])

    def test_agent_job_persistence_is_throttled(self):
        calls = []
        server._opt_store_save_locked = lambda: calls.append(1)
        server._OPT_JOB_SAVE_AT.pop(JOB_ID, None)
        try:
            with server._OPT_LOCK:
                server._OPT_JOBS[JOB_ID]["total"] = 200
            for i in range(100):
                server._opt_job_add(JOB_ID, "agent-%03d" % i, "ok", "ok", "升级")
            # agent_upgrade: only the first result triggers a save; no per-20 / per-200 rewrite
            self.assertEqual(len(calls), 1)
            calls.clear()
            with server._OPT_LOCK:
                server._OPT_JOBS["persist-non-agent"] = self._make_job(
                    "persist-non-agent", kind="cloud_import")
            for i in range(100):
                server._opt_job_add("persist-non-agent", "row-%03d" % i, "ok", "ok", "导入")
            # non-agent jobs keep the historical every-20 persistence behavior
            self.assertEqual(len(calls), 5)
        finally:
            server._OPT_JOB_SAVE_AT.pop(JOB_ID, None)
            server._opt_store_save_locked = lambda: None

    def test_jobs_list_light_omits_only_agent_results(self):
        with server._OPT_LOCK:
            server._OPT_JOBS[JOB_ID]["created_at"] = 100
            server._OPT_JOBS[JOB_ID]["status"] = "done"
            server._OPT_JOBS["inst-1"] = self._make_job(
                "inst-1", kind="agent_install", created_at=200)
            server._OPT_JOBS["inst-1"]["results"] = [
                {"object": "10.0.0.1:22", "action": "检测目标", "status": "ok",
                 "message": "ok"}]
            server._OPT_JOBS["inst-1"]["results_total"] = 1
        for i in range(5):
            server._opt_job_add(JOB_ID, "agent-%d" % i, "ok", "ok", "升级")
        with server._OPT_LOCK:
            full = server._opt_jobs_list(ENV["id"], 10, light=False)
            light = server._opt_jobs_list(ENV["id"], 10, light=True)
        agent_full = [j for j in full if j["kind"] == "agent_upgrade"][0]
        agent_light = [j for j in light if j["kind"] == "agent_upgrade"][0]
        inst_full = [j for j in full if j["kind"] == "agent_install"][0]
        inst_light = [j for j in light if j["kind"] == "agent_install"][0]
        self.assertEqual(len(agent_full["results"]), 5)
        self.assertEqual(agent_light["results"], [])
        self.assertTrue(agent_light["results_omitted"])
        self.assertEqual(len(inst_full["results"]), 1)
        self.assertEqual(len(inst_light["results"]), 1)

    def test_trim_old_agent_results_keeps_latest_two(self):
        with server._OPT_LOCK:
            server._OPT_JOBS.clear()
            for idx in range(3):
                jid = "agent-job-%d" % idx
                j = self._make_job(jid, created_at=100 + idx)
                j["status"] = "done"
                j["results"] = [{"object": "a", "action": "升级采集器",
                                 "status": "ok", "message": "ok"}]
                j["results_total"] = 1
                server._OPT_JOBS[jid] = j
            # env isolation: another env's job must not be trimmed by this env
            other = self._make_job("other-env-job", env="other", created_at=1)
            other["results"] = [{"object": "a", "action": "升级采集器",
                                 "status": "ok", "message": "ok"}]
            other["results_total"] = 1
            server._OPT_JOBS["other-env-job"] = other
            server._opt_jobs_trim_agent_results_locked(ENV["id"])
            self.assertEqual(server._OPT_JOBS["agent-job-0"]["results"], [])
            self.assertTrue(server._OPT_JOBS["agent-job-0"]["results_trimmed"])
            self.assertEqual(server._OPT_JOBS["agent-job-0"]["results_total"], 1)
            self.assertEqual(len(server._OPT_JOBS["agent-job-1"]["results"]), 1)
            self.assertEqual(len(server._OPT_JOBS["agent-job-2"]["results"]), 1)
            self.assertEqual(len(server._OPT_JOBS["other-env-job"]["results"]), 1)

    # ---- 10k scale --------------------------------------------------------

    def test_ten_thousand_agents_paged_preview_and_compact_meta(self):
        agents = []
        for i in range(10000):
            if i < 7500:
                typ, arch, rev, lc = 1, "x86_64", "5800", True
            elif i < 9750:
                typ, arch, rev, lc = 1, "x86_64", "5886", True
            elif i < 9850:
                typ, arch, rev, lc = 1, "x86_64", "5800", False
            elif i < 9950:
                typ, arch, rev, lc = 1, "x86_64", "unknown", True
            else:
                typ, arch, rev, lc = 1, "loongarch64", "5800", True
            agents.append(make_agent(i, typ, arch, rev, lc=lc))
        info = self._info(agents)
        page = server._opt_agents_paged(info, {
            "scope": "all", "state_scope": "all"}, page=1, page_size=100)
        self.assertEqual(len(page["agents"]), 100)
        self.assertEqual(page["matched_total"], 10000)
        self.assertEqual(page["pages"], 100)
        self.assertLess(len(json.dumps(page, ensure_ascii=False)), 200000)

        body = {"scope": "all", "state_scope": "all",
                "selection_mode": "all",
                "exclude_ids": ["lc-00000", "lc-00001", "lc-00002"],
                "images": IMAGES}
        t0 = time.time()
        plan = server._opt_agent_plan(info, body)
        elapsed = time.time() - t0
        self.assertLess(elapsed, 3.0)
        self.assertEqual(plan["selection"]["selected"], 9997)
        self.assertEqual(plan["selection"]["matched"], 10000)
        self.assertEqual(plan["counts"]["will_upgrade"], 7500 - 3)
        self.assertEqual(plan["counts"]["skip"], 2250)
        self.assertEqual(plan["counts"]["missing_lcuuid"], 100)
        self.assertEqual(plan["counts"]["missing_version"], 100)
        self.assertEqual(plan["counts"]["missing_image"], 50)
        # compact meta has no 10k selection lists
        meta = {
            "scope": "all", "state_scope": "all", "arch": "",
            "images": plan["images_meta"], "q": "",
            "selection": plan["selection_meta"],
            "selection_mode": plan["selection_detail"]["mode"],
            "exclude_ids": plan["selection_detail"]["exclude_ids"],
            "exclude_agents": plan["selection_detail"]["exclude_agents"],
            "planned": plan["counts"],
        }
        meta_text = json.dumps(meta, ensure_ascii=False)
        self.assertLess(len(meta_text), 2000)
        self.assertNotIn("agent-00000", meta_text)
        self.assertNotIn("lc-00000", meta_text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
