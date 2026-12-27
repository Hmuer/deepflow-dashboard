"""Collector batch upgrade backend tests (stdlib only, fully offline)."""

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

_TMP = tempfile.mkdtemp(prefix="df-agent-upgrade-test-")
os.environ["DF_DATA_DIR"] = _TMP

import server  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


ENV = {"id": "demo", "name": "DeepFlow Demo"}
JOB_ID = "test-agent-upgrade-job"

HOST_X86 = "deepflow-agent-x86-5886"
HOST_ARM = "deepflow-agent-aarch-5886"
CTR_X86 = "hub.deepflow.yunshan.net/dev/deepflow-agent:v6.6.5886"
CTR_ARM = "hub.deepflow.yunshan.net/dev/deepflow-agent-aarch64:v6.6.5886"
HOST_X86_NO_REV = "deepflow-agent-x86-custom"

REPO = [
    {"NAME": HOST_X86, "ARCH": "x86_64", "REV_COUNT": "v6.6.5886",
     "K8S_IMAGE": ""},
    {"NAME": HOST_ARM, "ARCH": "aarch64", "REV_COUNT": "v6.6.5886",
     "K8S_IMAGE": ""},
    {"NAME": CTR_X86, "ARCH": "x86_64", "REV_COUNT": "v6.6.5886",
     "K8S_IMAGE": CTR_X86},
    {"NAME": CTR_ARM, "ARCH": "aarch64", "REV_COUNT": "v6.6.5886",
     "K8S_IMAGE": CTR_ARM},
    # K8S_IMAGE 为 "-" 时应视为空；REV_COUNT 为空用于测试 target_revision 回退
    {"NAME": HOST_X86_NO_REV, "ARCH": "x86_64", "REV_COUNT": "",
     "K8S_IMAGE": "-"},
]

VTAPS = [
    {"NAME": "host-x86-old", "ID": 101, "LCUUID": "lc-h-x86",
     "TYPE": 1, "ARCH": "x86_64", "STATE": 1, "REVISION": "v6.6.5800",
     "CURRENT_K8S_IMAGE": ""},
    {"NAME": "host-arm-old", "ID": 102, "LCUUID": "lc-h-arm",
     "TYPE": 6, "ARCH": "aarch64", "STATE": 1, "REVISION": "v6.6.5800"},
    {"NAME": "host-x86-same", "ID": 103, "LCUUID": "lc-h-same",
     "TYPE": 1, "ARCH": "x86_64", "STATE": 1, "REVISION": "v6.6.5886"},
    {"NAME": "ctr-x86-old", "ID": 104, "LCUUID": "lc-c-x86",
     "TYPE": 7, "ARCH": "x86_64", "STATE": 1, "REVISION": "v6.6.5800",
     "CURRENT_K8S_IMAGE": CTR_X86},
    {"NAME": "ctr-arm-old", "ID": 105, "LCUUID": "lc-c-arm",
     "TYPE": 8, "ARCH": "aarch64", "STATE": 1, "REVISION": "v6.6.5800",
     "CURRENT_K8S_IMAGE": CTR_ARM},
    {"NAME": "ctr-x86-lost", "ID": 106, "LCUUID": "lc-c-lost",
     "TYPE": 7, "ARCH": "x86_64", "STATE": 0, "REVISION": "v6.6.5800"},
    {"NAME": "host-no-lcuuid", "ID": 107, "LCUUID": "",
     "TYPE": 1, "ARCH": "x86_64", "STATE": 1, "REVISION": "v6.6.5800"},
    {"NAME": "host-disabled", "ID": 108, "LCUUID": "lc-h-dis",
     "TYPE": 1, "ARCH": "x86_64", "STATE": 2, "REVISION": "v6.6.5800"},
    {"NAME": "host-x86-dash-image", "ID": 109, "LCUUID": "lc-h-dash",
     "TYPE": 1, "ARCH": "x86_64", "STATE": 1, "REVISION": "v6.6.5800",
     "CURRENT_K8S_IMAGE": "-"},
    {"NAME": "host-x86-badrev", "ID": 110, "LCUUID": "lc-h-badrev",
     "TYPE": 1, "ARCH": "x86_64", "STATE": 2, "REVISION": "unknown"},
]

CONTROLLERS = [{"IP": "127.0.0.1", "NAME": "controller-1", "STATE": 1}]


def fake_df_rows(env, path):
    if path.endswith("/vtaps/"):
        return [dict(r) for r in VTAPS]
    if path.endswith("/vtap-repo/"):
        return [dict(r) for r in REPO]
    if path.endswith("/vtap-groups/"):
        return []
    if path.endswith("/controllers/"):
        return [dict(r) for r in CONTROLLERS]
    raise AssertionError("unexpected path: %s" % path)


class AgentUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.patch_calls = []
        with server._OPT_LOCK:
            self._jobs_backup = server.OrderedDict(server._OPT_JOBS)
            server._OPT_JOBS.clear()
            server._OPT_JOBS[JOB_ID] = self._make_job()
        self.addCleanup(self._restore_jobs)
        self._df_patcher = mock.patch.object(
            server, "_opt_df_rows", side_effect=fake_df_rows)
        self._df_patcher.start()
        self.addCleanup(self._df_patcher.stop)
        self._api_patcher = mock.patch.object(
            server, "_opt_api_patch", side_effect=self._fake_patch)
        self._api_patcher.start()
        self.addCleanup(self._api_patcher.stop)

    def _restore_jobs(self):
        with server._OPT_LOCK:
            server._OPT_JOBS.clear()
            server._OPT_JOBS.update(self._jobs_backup)

    def _make_job(self):
        return {
            "id": JOB_ID, "kind": "agent_upgrade", "env": ENV["id"],
            "env_name": ENV["name"], "title": "测试批量升级采集器",
            "status": "running", "dry_run": False, "created_at": 0,
            "finished_at": 0, "total": 0, "done": 0, "success": 0,
            "skipped": 0, "failed": 0, "message": "", "error": "",
            "results": [], "results_total": 0, "meta": {},
        }

    def _reset_job(self):
        with server._OPT_LOCK:
            server._OPT_JOBS[JOB_ID] = self._make_job()

    def _fake_patch(self, env, path, payload, label):
        self.patch_calls.append({
            "env": env, "path": path, "payload": payload, "label": label,
        })
        return {"OPT_STATUS": "SUCCESS"}

    def _run(self, body):
        server._opt_agent_upgrade_worker(JOB_ID, ENV, body)
        with server._OPT_LOCK:
            job = dict(server._OPT_JOBS[JOB_ID])
            job["results"] = list(job.get("results") or [])
        return job, job["results"]

    def _by_object(self, results):
        return {r["object"]: r for r in results}

    # ---- overview / 类型识别 -------------------------------------------------

    def test_image_kind_detection_and_overview_fields(self):
        self.assertEqual(
            server._opt_image_kind(CTR_X86), "container")
        self.assertEqual(
            server._opt_image_kind("deepflow-agent:v6.6.5886"), "container")
        self.assertEqual(
            server._opt_image_kind("deepflow-agent@sha256:abcdef0123456789"),
            "container")
        self.assertEqual(
            server._opt_image_kind("registry.local:5000/deepflow-agent"),
            "container")
        self.assertEqual(
            server._opt_image_kind("deepflow-agent-x86-5886"), "host")
        self.assertEqual(
            server._opt_image_kind("deepflow-agent-aarch-5886"), "host")
        self.assertEqual(
            server._opt_image_kind("x", "hub/dev/agent:v1"), "container")
        self.assertEqual(server._opt_image_kind("x", "-"), "host")
        self.assertEqual(server._opt_image_kind("", ""), "host")
        self.assertEqual(server._opt_agent_image_kind(1), "host")
        self.assertEqual(server._opt_agent_image_kind(6), "host")
        self.assertEqual(server._opt_agent_image_kind(7), "container")
        self.assertEqual(server._opt_agent_image_kind(8), "container")
        self.assertEqual(server._opt_agent_image_kind(None), "host")

        info = server._opt_agents_overview(ENV)
        images = {i["name"]: i for i in info["images"]}
        self.assertEqual(images[HOST_X86]["kind"], "host")
        self.assertEqual(images[HOST_X86]["kind_label"], "非容器镜像")
        self.assertEqual(images[CTR_X86]["kind"], "container")
        self.assertEqual(images[CTR_X86]["kind_label"], "容器镜像")
        self.assertEqual(images[HOST_X86_NO_REV]["kind"], "host")
        self.assertEqual(images[HOST_X86_NO_REV]["k8s_image"], "")
        self.assertEqual(info["summary"]["images"], 5)
        self.assertEqual(info["summary"]["host_images"], 3)
        self.assertEqual(info["summary"]["container_images"], 2)

        agents = {a["name"]: a for a in info["agents"]}
        self.assertEqual(agents["host-x86-old"]["image_kind"], "host")
        self.assertEqual(agents["host-arm-old"]["image_kind"], "host")
        self.assertEqual(agents["ctr-x86-old"]["image_kind"], "container")
        self.assertEqual(agents["ctr-arm-old"]["image_kind"], "container")
        self.assertEqual(agents["ctr-x86-old"]["current_image"], CTR_X86)
        self.assertEqual(agents["ctr-x86-old"]["current_k8s_image"], CTR_X86)
        self.assertEqual(agents["host-x86-old"]["current_image"], "")
        # CURRENT_K8S_IMAGE 为 "-" 时按未上报处理
        self.assertEqual(agents["host-x86-dash-image"]["current_image"], "")
        self.assertEqual(
            agents["host-x86-dash-image"]["current_k8s_image"], "")

    # ---- 选择：单个 / 多个 / 全部 --------------------------------------------

    def test_single_selection_and_ids_precedence(self):
        # 同时给 agent_ids 和 agents：ids 优先，只选中 lc-h-x86
        job, results = self._run({
            "scope": "host",
            "agent_ids": ["lc-h-x86"],
            "agents": ["host-x86-old", "host-arm-old"],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(job["total"], 1)
        self.assertEqual(len(results), 1)
        row = results[0]
        self.assertEqual(row["object"], "host-x86-old")
        self.assertEqual(row["action"], "升级采集器")
        self.assertEqual(row["status"], "ok")
        self.assertEqual(row["lcuuid"], "lc-h-x86")
        self.assertEqual(row["arch"], "x86_64")
        self.assertEqual(row["image_kind"], "host")
        self.assertEqual(row["from_revision"], 5800)
        self.assertEqual(row["target_revision"], 5886)
        self.assertEqual(row["target_image"], HOST_X86)
        self.assertIn("5800 → 5886", row["message"])
        self.assertEqual(self.patch_calls, [])

        # 仅名称（逗号字符串）：只选中 host-arm-old
        self._reset_job()
        job, results = self._run({
            "scope": "host", "agents": "host-arm-old",
            "images": {"host": {"aarch64": HOST_ARM}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual([r["object"] for r in results], ["host-arm-old"])
        self.assertEqual(results[0]["arch"], "aarch64")

        # agent_ids 传数字 ID 也应匹配（LCUUID 或 ID）
        self._reset_job()
        job, results = self._run({
            "scope": "host", "agent_ids": [101],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual([r["object"] for r in results], ["host-x86-old"])

    def test_ids_priority_and_name_fallback_for_missing_lcuuid(self):
        # lcuuid 不在 agent_ids 内、名称命中的采集器不应因名称被选中
        self._reset_job()
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-h-arm"],
            "agents": ["host-x86-old", "host-arm-old"],
            "images": {"host": {"x86_64": HOST_X86, "aarch64": HOST_ARM}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual([r["object"] for r in results], ["host-arm-old"])

        # 缺 LCUUID 的采集器用 agents 名称兜底
        self._reset_job()
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-h-arm"],
            "agents": ["host-arm-old", "host-no-lcuuid"],
            "images": {"host": {"x86_64": HOST_X86, "aarch64": HOST_ARM}},
            "dry_run": True, "delay_seconds": 0,
        })
        names = sorted(r["object"] for r in results)
        self.assertEqual(names, ["host-arm-old", "host-no-lcuuid"])
        no_lc = self._by_object(results)["host-no-lcuuid"]
        self.assertEqual(no_lc["lcuuid"], "")
        # 已被选中并处理，但缺 LCUUID 无法下发升级 → 逐条 fail
        self.assertEqual(no_lc["status"], "fail")
        self.assertIn("LCUUID", no_lc["message"])

    def test_multiple_and_all_selection(self):
        # 多个勾选（agent_ids 数组）
        job, results = self._run({
            "scope": "host",
            "agent_ids": ["lc-h-x86", "lc-h-same"],
            "agents": ["host-x86-old", "host-x86-same"],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(job["total"], 2)
        by_obj = self._by_object(results)
        self.assertEqual(by_obj["host-x86-old"]["status"], "ok")
        self.assertEqual(by_obj["host-x86-same"]["status"], "skip")
        self.assertEqual(by_obj["host-x86-same"]["from_revision"], 5886)
        self.assertEqual(by_obj["host-x86-same"]["target_revision"], 5886)

        # agent_lcuuids 别名 + 逗号字符串
        self._reset_job()
        job, results = self._run({
            "scope": "host",
            "agent_lcuuids": "lc-h-x86,lc-h-arm",
            "images": {"host": {"x86_64": HOST_X86, "aarch64": HOST_ARM}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(
            sorted(r["object"] for r in results),
            ["host-arm-old", "host-x86-old"])

        # 全部：不给 agents / agent_ids，按 scope + state_scope 过滤
        self._reset_job()
        job, results = self._run({
            "scope": "all",
            "images": {
                "host": {"x86_64": HOST_X86, "aarch64": HOST_ARM},
                "container": {"x86_64": CTR_X86, "aarch64": CTR_ARM},
            },
            "dry_run": True, "delay_seconds": 0,
        })
        # 运行中：host-x86-old/arm-old/same/no-lcuuid/dash-image + ctr-x86-old/arm-old
        self.assertEqual(job["total"], 7)
        self.assertEqual(job["done"], 7)
        self.assertEqual(job["success"], 5)
        self.assertEqual(job["skipped"], 1)
        self.assertEqual(job["failed"], 1)
        by_obj = self._by_object(results)
        self.assertEqual(by_obj["host-x86-same"]["status"], "skip")
        self.assertEqual(by_obj["host-no-lcuuid"]["status"], "fail")
        self.assertIn("LCUUID", by_obj["host-no-lcuuid"]["message"])
        self.assertEqual(by_obj["ctr-x86-old"]["status"], "ok")
        self.assertEqual(by_obj["ctr-x86-old"]["image_kind"], "container")
        self.assertEqual(by_obj["ctr-arm-old"]["image_kind"], "container")
        self.assertNotIn("ctr-x86-lost", by_obj)
        self.assertNotIn("host-disabled", by_obj)

    def test_explicit_selection_still_respects_filters(self):
        # 显式勾选容器采集器，但 scope=host → 不选中，按旧行为空任务结束
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-c-x86"],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(job["total"], 0)
        self.assertEqual(results, [])

        # 显式勾选失联采集器，默认 state_scope=running → 不选中
        self._reset_job()
        job, results = self._run({
            "scope": "container", "agent_ids": ["lc-c-lost"],
            "images": {"container": {"x86_64": CTR_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(job["total"], 0)
        self.assertEqual(results, [])

        # state_scope 两端空白 / 大小写仍按 running 处理
        self._reset_job()
        job, results = self._run({
            "scope": "container", "agent_ids": ["lc-c-lost"],
            "state_scope": "  RUNNING  ",
            "images": {"container": {"x86_64": CTR_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(job["total"], 0)
        self.assertEqual(results, [])

        # state_scope=all 时才处理失联采集器
        self._reset_job()
        job, results = self._run({
            "scope": "container", "agent_ids": ["lc-c-lost"],
            "state_scope": "all",
            "images": {"container": {"x86_64": CTR_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual([r["object"] for r in results], ["ctr-x86-lost"])
        self.assertEqual(results[0]["status"], "ok")

        # arch 过滤
        self._reset_job()
        job, results = self._run({
            "scope": "host", "arch": "aarch64",
            "agent_ids": ["lc-h-x86", "lc-h-arm"],
            "images": {"host": {"x86_64": HOST_X86, "aarch64": HOST_ARM}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual([r["object"] for r in results], ["host-arm-old"])

    def test_explicit_empty_selection_does_not_fall_back_to_all(self):
        empty_cases = [
            {"agents": []},
            {"agents": ""},
            {"agents": " , "},
            {"agent_ids": []},
            {"agent_ids": ""},
            {"agent_lcuuids": []},
            {"agent_lcuuids": ""},
            {"agents": [], "agent_ids": [], "agent_lcuuids": []},
            {"agents": None},
        ]
        for sel in empty_cases:
            with self.subTest(sel=sel):
                self._reset_job()
                self.patch_calls = []
                body = {
                    "scope": "host",
                    "images": {"host": {"x86_64": HOST_X86}},
                    "dry_run": False, "delay_seconds": 0,
                }
                body.update(sel)
                with self.assertRaises(server.ApiError) as ctx:
                    server._opt_agent_upgrade_worker(JOB_ID, ENV, body)
                self.assertEqual(str(ctx.exception), "未选择要升级的采集器")
                self.assertEqual(self.patch_calls, [])
                with server._OPT_LOCK:
                    job = server._OPT_JOBS[JOB_ID]
                    self.assertEqual(job.get("results"), [])
                    self.assertEqual(job.get("meta"), {})
                    self.assertEqual(job.get("total"), 0)

        # 一个选择键为空、另一个键有值 → 按有值的键选择，不回退全量
        self._reset_job()
        job, results = self._run({
            "scope": "host",
            "agents": [],
            "agent_ids": ["lc-h-x86"],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual([r["object"] for r in results], ["host-x86-old"])

        # 三个选择键都缺省 → 保持旧的全量匹配行为
        self._reset_job()
        job, results = self._run({
            "scope": "host",
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(job["total"], 5)
        self.assertEqual(len(results), 5)

    def test_dry_run_defaults_true_when_omitted(self):
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-h-x86"],
            "images": {"host": {"x86_64": HOST_X86}},
            "delay_seconds": 0,
        })
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["status"], "ok")
        self.assertIn("演练", results[0]["message"])
        self.assertTrue(job["meta"]["dry_run"])
        self.assertEqual(self.patch_calls, [])

        # 显式 dry_run=False 仍会实际 PATCH
        self._reset_job()
        self.patch_calls = []
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-h-x86"],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": False, "delay_seconds": 0,
        })
        self.assertEqual(len(self.patch_calls), 1)
        self.assertFalse(job["meta"]["dry_run"])

    def test_missing_lcuuid_fails_before_dry_run_and_patch(self):
        # dry-run 也不能把缺 LCUUID 的采集器标成 ok
        job, results = self._run({
            "scope": "host", "agents": ["host-no-lcuuid"],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(len(results), 1)
        row = results[0]
        self.assertEqual(row["object"], "host-no-lcuuid")
        self.assertEqual(row["status"], "fail")
        self.assertEqual(row["message"], "采集器缺少 LCUUID，无法下发升级")
        self.assertEqual(row["lcuuid"], "")
        self.assertEqual(row["target_revision"], 5886)
        self.assertEqual(row["target_image"], HOST_X86)
        self.assertEqual(self.patch_calls, [])

        # 实际升级：缺 LCUUID 的行失败，不产生 /vtap// 请求；其他行继续
        self._reset_job()
        self.patch_calls = []
        job, results = self._run({
            "scope": "host",
            "agents": ["host-no-lcuuid", "host-x86-old"],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": False, "delay_seconds": 0,
        })
        by_obj = self._by_object(results)
        self.assertEqual(by_obj["host-no-lcuuid"]["status"], "fail")
        self.assertIn("采集器缺少 LCUUID", by_obj["host-no-lcuuid"]["message"])
        self.assertEqual(by_obj["host-x86-old"]["status"], "ok")
        self.assertEqual(len(self.patch_calls), 1)
        self.assertEqual(
            self.patch_calls[0]["path"],
            "/api/deepflow-server/v1/upgrade/vtap/lc-h-x86/")
        self.assertNotIn(
            "/api/deepflow-server/v1/upgrade/vtap//",
            [c["path"] for c in self.patch_calls])
        self.assertEqual(job["failed"], 1)
        self.assertEqual(job["success"], 1)

    # ---- images 结构兼容与类型匹配 ------------------------------------------

    def test_structured_and_legacy_image_maps(self):
        # 新结构：container 组里放容器镜像
        job, results = self._run({
            "scope": "container", "agent_ids": ["lc-c-x86"],
            "images": {"container": {"x86_64": CTR_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["status"], "ok")
        self.assertEqual(results[0]["image_kind"], "container")
        self.assertEqual(results[0]["target_image"], CTR_X86)
        self.assertEqual(results[0]["target_revision"], 5886)

        # host:x86_64 / container:x86_64 限定键
        self._reset_job()
        job, results = self._run({
            "scope": "container", "agent_ids": ["lc-c-x86"],
            "images": {"container:x86_64": CTR_X86},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual([r["status"] for r in results], ["ok"])

        self._reset_job()
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-h-arm"],
            "images": {"host:aarch64": HOST_ARM},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual([r["status"] for r in results], ["ok"])

        # 旧结构：扁平 x86_64/aarch64
        self._reset_job()
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-h-x86"],
            "images": {"x86_64": HOST_X86},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual([r["status"] for r in results], ["ok"])
        self.assertEqual(job["meta"]["images"], {"x86_64": HOST_X86})

        self._reset_job()
        job, results = self._run({
            "scope": "container", "agent_ids": ["lc-c-x86"],
            "images": {"x86_64": CTR_X86},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual([r["status"] for r in results], ["ok"])
        self.assertEqual(results[0]["image_kind"], "container")

    def test_missing_image_for_arch_or_kind_is_per_agent_fail(self):
        # scope=host，只给 x86_64 镜像：aarch64 采集器逐条失败，不是全局报错
        job, results = self._run({
            "scope": "host",
            "images": {"x86_64": HOST_X86},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(job["total"], 5)
        by_obj = self._by_object(results)
        self.assertEqual(by_obj["host-arm-old"]["status"], "fail")
        self.assertIn("没有为非容器采集器", by_obj["host-arm-old"]["message"])
        self.assertIn("aarch64", by_obj["host-arm-old"]["message"])
        self.assertEqual(by_obj["host-arm-old"]["target_revision"], None)
        self.assertEqual(by_obj["host-arm-old"]["target_image"], "")
        self.assertEqual(by_obj["host-arm-old"]["from_revision"], 5800)
        self.assertEqual(by_obj["host-x86-old"]["status"], "ok")

        # scope=all，只给 host 镜像：container 采集器逐条失败
        self._reset_job()
        job, results = self._run({
            "scope": "all",
            "images": {"host": {"x86_64": HOST_X86, "aarch64": HOST_ARM}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(job["total"], 7)
        by_obj = self._by_object(results)
        self.assertEqual(by_obj["ctr-x86-old"]["status"], "fail")
        self.assertEqual(by_obj["ctr-arm-old"]["status"], "fail")
        self.assertIn("没有为容器采集器", by_obj["ctr-x86-old"]["message"])
        self.assertEqual(by_obj["host-x86-old"]["status"], "ok")
        self.assertEqual(by_obj["host-arm-old"]["status"], "ok")

    def test_flat_image_kind_mismatch_is_per_agent_fail(self):
        # scope=all + 旧式扁平 host 镜像：host 成功，container 逐条类型不匹配
        job, results = self._run({
            "scope": "all",
            "agent_ids": ["lc-h-x86", "lc-c-x86"],
            "images": {"x86_64": HOST_X86},
            "dry_run": True, "delay_seconds": 0,
        })
        by_obj = self._by_object(results)
        self.assertEqual(by_obj["host-x86-old"]["status"], "ok")
        self.assertEqual(by_obj["ctr-x86-old"]["status"], "fail")
        self.assertIn("镜像类型不匹配", by_obj["ctr-x86-old"]["message"])
        self.assertEqual(by_obj["ctr-x86-old"]["target_image"], HOST_X86)
        self.assertEqual(by_obj["ctr-x86-old"]["target_revision"], 5886)
        self.assertEqual(by_obj["ctr-x86-old"]["from_revision"], 5800)

    # ---- 镜像配置错误：任务开始前报错，不 PATCH ------------------------------

    def test_invalid_image_config_raises_before_any_patch(self):
        cases = [
            ("no_images_key", {}, "未选择升级镜像"),
            ("empty_images", {"images": {}}, "未选择升级镜像"),
            ("empty_kind_map", {"images": {"host": {}}},
             "未选择升级镜像"),
            ("images_not_object", {"images": ["x"]}, "images 必须是对象"),
            ("malformed_kind_string", {"images": {"host": HOST_X86}},
             "必须是架构到镜像名的映射"),
            ("unknown_image", {"images": {"host": {"x86_64": "nope"}}},
             "升级镜像不存在"),
            ("structured_kind_mismatch", {
                "scope": "host",
                "images": {"host": {"x86_64": CTR_X86}},
            }, "镜像类型与配置不符"),
            ("structured_arch_mismatch", {
                "scope": "host",
                "images": {"host": {"x86_64": HOST_ARM}},
            }, "镜像架构与配置不符"),
            ("structured_scope_conflict", {
                "scope": "host",
                "images": {"container": {"x86_64": CTR_X86}},
            }, "不允许使用容器镜像"),
            ("flat_scope_conflict", {
                "scope": "host",
                "images": {"x86_64": CTR_X86},
            }, "不允许使用容器镜像"),
            ("all_kind_mismatch", {
                "scope": "all",
                "images": {"container": {"x86_64": HOST_X86}},
            }, "镜像类型与配置不符"),
            ("duplicate_conflict", {
                "scope": "host",
                "images": {"host": {"x86_64": HOST_X86,
                                    "amd64": HOST_ARM}},
            }, "镜像映射冲突"),
        ]
        for name, payload, expected in cases:
            with self.subTest(name=name):
                self._reset_job()
                self.patch_calls = []
                body = {"dry_run": False, "delay_seconds": 0,
                        "agent_ids": ["lc-h-x86", "lc-c-x86"]}
                body.update(payload)
                with self.assertRaises(server.ApiError) as ctx:
                    server._opt_agent_upgrade_worker(JOB_ID, ENV, body)
                self.assertIn(expected, str(ctx.exception))
                self.assertEqual(self.patch_calls, [])
                with server._OPT_LOCK:
                    job = server._OPT_JOBS[JOB_ID]
                    self.assertEqual(job.get("results"), [])
                    self.assertEqual(job.get("meta"), {})

    # ---- skip / dry-run / 实际 PATCH -----------------------------------------

    def test_skip_and_dry_run_do_not_patch(self):
        # 当前版本已不低于目标 → skip
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-h-same"],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": False, "delay_seconds": 0,
        })
        self.assertEqual(len(results), 1)
        row = results[0]
        self.assertEqual(row["status"], "skip")
        self.assertIn("已不低于目标", row["message"])
        self.assertEqual(row["from_revision"], 5886)
        self.assertEqual(row["target_revision"], 5886)
        self.assertEqual(row["target_image"], HOST_X86)
        self.assertEqual(self.patch_calls, [])

        # dry-run → ok 但不调用 PATCH
        self._reset_job()
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-h-x86"],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(results[0]["status"], "ok")
        self.assertIn("演练", results[0]["message"])
        self.assertEqual(self.patch_calls, [])

    def test_actual_upgrade_calls_patch_with_expected_path_and_body(self):
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-h-x86"],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": False, "delay_seconds": 0,
        })
        self.assertEqual(len(self.patch_calls), 1)
        call = self.patch_calls[0]
        self.assertEqual(
            call["path"], "/api/deepflow-server/v1/upgrade/vtap/lc-h-x86/")
        self.assertEqual(call["payload"], {"image_name": HOST_X86})
        self.assertEqual(call["label"], "下发升级")
        self.assertEqual(results[0]["status"], "ok")
        self.assertIn("5800 → 5886", results[0]["message"])
        self.assertEqual(job["success"], 1)

        # 容器采集器实际下发容器镜像
        self._reset_job()
        self.patch_calls = []
        job, results = self._run({
            "scope": "container", "agent_ids": ["lc-c-x86"],
            "images": {"container": {"x86_64": CTR_X86}},
            "dry_run": False, "delay_seconds": 0,
        })
        self.assertEqual(len(self.patch_calls), 1)
        call = self.patch_calls[0]
        self.assertEqual(
            call["path"], "/api/deepflow-server/v1/upgrade/vtap/lc-c-x86/")
        self.assertEqual(call["payload"], {"image_name": CTR_X86})
        self.assertEqual(results[0]["status"], "ok")
        self.assertEqual(results[0]["image_kind"], "container")
        self.assertEqual(results[0]["target_image"], CTR_X86)

    def test_patch_failure_recorded_with_extra_and_worker_continues(self):
        calls = []

        def flaky_patch(env, path, payload, label):
            calls.append(path)
            if len(calls) == 1:
                raise server.ApiError("下发升级失败：模拟错误")
            return {"OPT_STATUS": "SUCCESS"}

        with mock.patch.object(
                server, "_opt_api_patch", side_effect=flaky_patch):
            job, results = self._run({
                "scope": "host",
                "agent_ids": ["lc-h-arm", "lc-h-x86"],
                "agents": ["host-arm-old", "host-x86-old"],
                "images": {"host": {"x86_64": HOST_X86,
                                    "aarch64": HOST_ARM}},
                "dry_run": False, "delay_seconds": 0,
            })
        self.assertEqual(len(calls), 2)
        by_obj = self._by_object(results)
        self.assertEqual(by_obj["host-arm-old"]["status"], "fail")
        self.assertIn("下发升级失败", by_obj["host-arm-old"]["message"])
        self.assertEqual(by_obj["host-arm-old"]["lcuuid"], "lc-h-arm")
        self.assertEqual(by_obj["host-arm-old"]["target_revision"], 5886)
        self.assertEqual(by_obj["host-arm-old"]["target_image"], HOST_ARM)
        self.assertEqual(by_obj["host-x86-old"]["status"], "ok")
        self.assertEqual(job["success"], 1)
        self.assertEqual(job["failed"], 1)

    def test_target_revision_fallback_and_bad_revision(self):
        # 镜像 REV_COUNT 为空时可用 target_revision 回退
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-h-x86"],
            "target_revision": 5886,
            "images": {"host": {"x86_64": HOST_X86_NO_REV}},
            "dry_run": False, "delay_seconds": 0,
        })
        row = results[0]
        self.assertEqual(row["status"], "ok")
        self.assertEqual(row["target_revision"], 5886)
        self.assertEqual(row["target_image"], HOST_X86_NO_REV)
        self.assertEqual(self.patch_calls[0]["payload"],
                         {"image_name": HOST_X86_NO_REV})

        # 无 REV_COUNT 且无 target_revision → 逐条 fail
        self._reset_job()
        self.patch_calls = []
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-h-x86"],
            "images": {"host": {"x86_64": HOST_X86_NO_REV}},
            "dry_run": False, "delay_seconds": 0,
        })
        self.assertEqual(results[0]["status"], "fail")
        self.assertIn("没有 REV_COUNT", results[0]["message"])
        self.assertEqual(results[0]["target_revision"], None)
        self.assertEqual(self.patch_calls, [])

        # 当前版本无法解析 → 逐条 fail，from_revision 为 None
        self._reset_job()
        job, results = self._run({
            "scope": "host", "agent_ids": ["lc-h-badrev"],
            "state_scope": "all",
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(results[0]["status"], "fail")
        self.assertIn("当前版本无法解析", results[0]["message"])
        self.assertEqual(results[0]["from_revision"], None)
        self.assertEqual(results[0]["target_revision"], 5886)

    # ---- job meta / _opt_job_add extra --------------------------------------

    def test_job_meta_has_counts_not_full_selection_lists(self):
        job, results = self._run({
            "scope": "host",
            "agent_ids": ["lc-h-x86", "lc-h-same"],
            "agents": ["host-x86-old", "host-x86-same"],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        sel = job["meta"]["selection"]
        self.assertEqual(sel, {
            "explicit": True, "agent_ids": 2, "agents": 2,
        })
        meta_text = json.dumps(job["meta"], ensure_ascii=False)
        self.assertNotIn("lc-h-x86", meta_text)
        self.assertNotIn("host-x86-old", meta_text)
        self.assertEqual(
            job["meta"]["images"], {"host": {"x86_64": HOST_X86}})
        self.assertEqual(job["meta"]["scope"], "host")
        self.assertEqual(job["meta"]["state_scope"], "running")
        self.assertTrue(job["meta"]["dry_run"])

        # 未显式勾选时 explicit=false，数量为 0
        self._reset_job()
        job, results = self._run({
            "scope": "host",
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        self.assertEqual(job["meta"]["selection"], {
            "explicit": False, "agent_ids": 0, "agents": 0,
        })

    def test_job_add_extra_fields_and_backward_compatibility(self):
        # 旧调用签名：只产生原有四个键
        server._opt_job_add(JOB_ID, "legacy-agent", "ok", "旧调用",
                            "升级采集器")
        with server._OPT_LOCK:
            job = server._OPT_JOBS[JOB_ID]
            self.assertEqual(job["results"][0], {
                "object": "legacy-agent", "action": "升级采集器",
                "status": "ok", "message": "旧调用",
            })

        # 带 extra：追加字段且不覆盖原有四个键
        server._opt_job_add(
            JOB_ID, "agent-2", "ok", "带附加字段", "升级采集器",
            extra={
                "lcuuid": "lc-2", "arch": "aarch64",
                "image_kind": "host", "target_revision": 5886,
                "from_revision": 5800, "target_image": HOST_ARM,
                "object": "overwrite-attempt", "status": "skip",
                "action": "overwrite-attempt", "message": "overwrite-attempt",
                "extra_none": None,
            })
        with server._OPT_LOCK:
            row = server._OPT_JOBS[JOB_ID]["results"][1]
        self.assertEqual(row["object"], "agent-2")
        self.assertEqual(row["status"], "ok")
        self.assertEqual(row["action"], "升级采集器")
        self.assertEqual(row["message"], "带附加字段")
        self.assertEqual(row["lcuuid"], "lc-2")
        self.assertEqual(row["arch"], "aarch64")
        self.assertEqual(row["image_kind"], "host")
        self.assertEqual(row["target_revision"], 5886)
        self.assertEqual(row["from_revision"], 5800)
        self.assertEqual(row["target_image"], HOST_ARM)
        self.assertIsNone(row["extra_none"])

        public = server._opt_job_public(server._OPT_JOBS[JOB_ID])
        self.assertEqual(len(public["results"]), 2)
        self.assertEqual(public["results"][1]["lcuuid"], "lc-2")

    def test_upgrade_results_include_mapping_fields_for_every_status(self):
        # 同一个 job 中同时覆盖 ok / skip / fail 三种结果
        job, results = self._run({
            "scope": "host",
            "agent_ids": ["lc-h-x86", "lc-h-same", "lc-h-arm"],
            "images": {"host": {"x86_64": HOST_X86}},
            "dry_run": True, "delay_seconds": 0,
        })
        by_obj = self._by_object(results)
        self.assertEqual(by_obj["host-x86-old"]["status"], "ok")
        self.assertEqual(by_obj["host-x86-same"]["status"], "skip")
        self.assertEqual(by_obj["host-arm-old"]["status"], "fail")
        required = ("lcuuid", "arch", "image_kind", "target_revision",
                    "from_revision", "target_image")
        for name in ("host-x86-old", "host-x86-same", "host-arm-old"):
            row = by_obj[name]
            for key in required:
                self.assertIn(key, row, "%s missing %s" % (name, key))
            self.assertEqual(row["object"], name)
            self.assertEqual(row["action"], "升级采集器")
        self.assertEqual(by_obj["host-arm-old"]["lcuuid"], "lc-h-arm")
        self.assertEqual(by_obj["host-arm-old"]["target_image"], "")


class AgentUpgradeRouteTests(unittest.TestCase):
    """POST /api/ops-tools/agents/upgrade 的路由级校验（不启动 HTTP 服务）。"""

    def setUp(self):
        self.store = {
            "envs": [
                {"id": "demo", "name": "Demo", "host": "demo.example",
                 "scheme": "https", "port": ""},
                {"id": "other", "name": "Other", "host": "other.example",
                 "scheme": "https", "port": ""},
            ],
            "active": "demo",
        }
        self._store_patcher = mock.patch.object(server, "STORE", self.store)
        self._store_patcher.start()
        self.addCleanup(self._store_patcher.stop)

    def _post(self, body):
        sent = []

        def fake_send(code, data, ctype="application/json; charset=utf-8",
                      extra_headers=None):
            sent.append((code, data))

        handler = server.Handler.__new__(server.Handler)
        handler.path = "/api/ops-tools/agents/upgrade"
        with mock.patch.object(
                server.Handler, "_auth_user", return_value="admin"), \
                mock.patch.object(
                    server.Handler, "_json_body", return_value=body), \
                mock.patch.object(
                    server.Handler, "_send", side_effect=fake_send):
            handler.do_POST()
        return sent

    def test_unknown_non_empty_env_returns_400_without_job(self):
        with mock.patch.object(server, "_opt_job_start") as job_start:
            sent = self._post({
                "env": "ghost", "scope": "host",
                "images": {"host": {"x86_64": HOST_X86}},
            })
        self.assertEqual(len(sent), 1)
        code, data = sent[0]
        self.assertEqual(code, 400)
        payload = json.loads(data)
        self.assertEqual(payload["error"], "环境不存在或已删除")
        job_start.assert_not_called()

    def test_empty_env_keeps_fallback_and_dry_run_defaults_true(self):
        with mock.patch.object(
                server, "_opt_job_start",
                return_value={"id": "job-1", "kind": "agent_upgrade"}) as job_start:
            sent = self._post({
                "env": "", "scope": "host",
                "images": {"host": {"x86_64": HOST_X86}},
            })
        self.assertEqual(len(sent), 1)
        code, data = sent[0]
        self.assertEqual(code, 200)
        payload = json.loads(data)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["job"]["id"], "job-1")
        job_start.assert_called_once()
        args, kwargs = job_start.call_args
        self.assertEqual(args[0], "agent_upgrade")
        self.assertEqual(args[1]["id"], "demo")
        self.assertEqual(args[2], "演练批量升级采集器")
        self.assertTrue(kwargs["dry_run"])

    def test_missing_env_key_uses_fallback_and_dry_run_default(self):
        with mock.patch.object(
                server, "_opt_job_start",
                return_value={"id": "job-3", "kind": "agent_upgrade"}) as job_start:
            sent = self._post({
                "scope": "host",
                "images": {"host": {"x86_64": HOST_X86}},
            })
        self.assertEqual(sent[0][0], 200)
        args, kwargs = job_start.call_args
        self.assertEqual(args[1]["id"], "demo")
        self.assertTrue(kwargs["dry_run"])

    def test_explicit_env_and_dry_run_false(self):
        with mock.patch.object(
                server, "_opt_job_start",
                return_value={"id": "job-2", "kind": "agent_upgrade"}) as job_start:
            sent = self._post({
                "env": "other", "scope": "host", "dry_run": False,
                "images": {"host": {"x86_64": HOST_X86}},
            })
        self.assertEqual(sent[0][0], 200)
        args, kwargs = job_start.call_args
        self.assertEqual(args[1]["id"], "other")
        self.assertFalse(kwargs["dry_run"])
        self.assertEqual(args[2], "批量升级采集器")


if __name__ == "__main__":
    unittest.main(verbosity=2)
