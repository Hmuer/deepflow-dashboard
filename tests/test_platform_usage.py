"""当前平台使用统计（0.417 引入；0.419 起页脚入口只显示文案、不显示数字）单元 / API / UI 静态测试。

隔离约定：
- 导入 server 之前把 DF_DATA_DIR 指到临时目录；
- 每个用例再单独 patch USAGE_FILE / INSPECTION_FILE / INSPECTION_DIR / _PROBE_FILE /
  SETTINGS_FILE / AUTH_SESSION_FILE 以及全局 _USAGE_STORE / _USAGE_DIRTY / _PROBE_STORE /
  STORE / SETTINGS，绝不写生产 DATA_DIR。
"""
import atexit
import http.client
import json
import os
import re
import shutil
import smtplib
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock

_MODULE_DATA_DIR = tempfile.mkdtemp(prefix="df-platform-usage-module-")
os.environ["DF_DATA_DIR"] = _MODULE_DATA_DIR
atexit.register(shutil.rmtree, _MODULE_DATA_DIR, True)

import server  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(ROOT, "static")
TESTS_DIR = os.path.join(ROOT, "tests")

# 固定本地时间 2026-12-31 12:00:00，避免依赖运行日期 / 跨天抖动。
NOW = int(time.mktime((2026, 12, 31, 12, 0, 0, 0, 0, -1)))
TODAY = "2026-12-31"
D1 = "2026-12-30"
D6 = "2026-12-25"
D7 = "2026-12-24"
D29 = "2026-12-02"
D30 = "2026-12-01"


def _read(rel, base=ROOT):
    with open(os.path.join(base, rel), "r", encoding="utf-8") as f:
        return f.read()


def _at(day, hour=12, minute=0):
    """指定本地自然日内的秒级时间戳。"""
    return int(server._usage_day_start(day)) + hour * 3600 + minute * 60


def _blank_store(now=NOW, start_version="0.417", created_at=None, backfilled=None):
    return {
        "version": 1,
        "start_version": start_version,
        "created_at": int(now - 7200 if created_at is None else created_at),
        "updated_at": int(now),
        "backfilled": dict(backfilled if backfilled is not None else {"probe": True, "inspection": True}),
        "totals": {"modules": {}, "events": {}, "module_last": {}, "mail_last": {}, "event_last": {}},
        "days": {},
    }


def _bump(store, table, key, count=1, ts=NOW, last_map=None, last_key=None):
    server._usage_bump_locked(store, table, key, count, ts, last_map, last_key)


def _make_inspection_run(run_id="run_usage_1", trigger="manual", bad=0, warn=0, ts=NOW, **extra):
    counts = {"ok": 0, "warn": warn, "bad": bad, "manual": 0, "na": 0, "unknown": 0}
    state = "bad" if bad else ("warn" if warn else "ok")
    run = {
        "id": run_id,
        "env_id": "e1",
        "env_name": "Demo Env",
        "generated_at": int(ts * 1000),
        "version": "0.417",
        "trigger": trigger,
        "minutes": 60,
        "window": {"start": int(ts * 1000) - 3600000, "end": int(ts * 1000)},
        "checks": [{"kind": "系统", "name": "主机可用内存", "state": state,
                    "detail": "x", "action": "", "method": "api"}],
        "summary": {"total": 1, "counts": counts,
                    "conclusion": {"level": state, "text": "巡检结果"}},
        "server": {"enabled": False},
        "check_results": {},
    }
    run.update(extra)
    return run


def _inspection_meta(run_id, trigger="manual", bad=0, warn=0, ts=NOW):
    return {
        "id": run_id,
        "env_id": "e1",
        "env_name": "Demo Env",
        "generated_at": int(ts * 1000),
        "trigger": trigger,
        "summary": {"counts": {"ok": 0, "warn": warn, "bad": bad,
                               "manual": 0, "na": 0, "unknown": 0}},
    }


def _probe_task(tid="task_usage_1", enabled=True, **extra):
    task = {
        "id": tid, "name": "测试任务", "env": "e1", "agent": "agent-a",
        "agent_mode": "explicit", "agents": ["agent-a"], "agent_groups": [],
        "cmd": "ping", "params": {"host": "1.1.1.1", "count": "1", "timeout": "1"},
        "enabled": enabled,
    }
    task.update(extra)
    return task


def _probe_rec(ts=NOW, ok=True, start_fail=False, agent="agent-a"):
    rec = {"ts": int(ts), "ok": bool(ok), "lat": 1.2 if ok else None,
           "loss": 0.0 if ok else 100.0, "code": None, "err": "",
           "dur": 1200, "agent": agent}
    if start_fail:
        rec["ok"] = False
        rec["failure_kind"] = "start"
        rec["err"] = "failed to get agent by name: agent-a"
    else:
        rec["failure_kind"] = "target"
        if not ok:
            rec["err"] = "timeout"
    return rec


def _full_store():
    """构造覆盖 today / 7d / 30d / all 边界与 16 模块、邮件、巡检、拨测的完整 store。"""
    store = _blank_store()
    # ---- 模块点击：today 6 / 7d 8 / 30d 10 / all 11
    _bump(store, "modules", "business-wall", 2, NOW, "module_last", "business-wall")
    _bump(store, "modules", "business-wall", 1, _at(D1), "module_last", "business-wall")
    _bump(store, "modules", "dashboard", 1, NOW, "module_last", "dashboard")
    _bump(store, "modules", "probe", 1, _at(D6), "module_last", "probe")
    _bump(store, "modules", "npb-check", 1, _at(D7), "module_last", "npb-check")
    _bump(store, "modules", "resource", 1, _at(D29), "module_last", "resource")
    _bump(store, "modules", "ops-key", 1, _at(D30), "module_last", "ops-key")
    _bump(store, "modules", "changes", 3, NOW, "module_last", "changes")

    # ---- 邮件推送：today 1 / 7d 3 / 30d 6 / all 6
    _bump(store, "events", "mail_report_schedule", 2, _at(D30), "mail_last", "report")
    _bump(store, "events", "mail_report_schedule_rcpts", 3, _at(D30))
    _bump(store, "events", "mail_report_manual", 1, _at(D7), "mail_last", "report")
    _bump(store, "events", "mail_report_manual_rcpts", 2, _at(D7))
    _bump(store, "events", "mail_inspection_auto", 1, _at(D29), "mail_last", "inspection")
    _bump(store, "events", "mail_inspection_auto_rcpts", 2, _at(D29))
    _bump(store, "events", "mail_inspection_manual", 1, _at(D1), "mail_last", "inspection")
    _bump(store, "events", "mail_inspection_manual_rcpts", 1, _at(D1))
    _bump(store, "events", "mail_test", 1, NOW, "mail_last", "test")
    _bump(store, "events", "mail_test_rcpts", 2, NOW)

    # ---- 巡检：all 3（手动 2 / 定时 1；异常 1 / 提醒 1）
    _bump(store, "events", "inspection_total", 1, _at(D7), "event_last", "inspection")
    _bump(store, "events", "inspection_manual", 1, _at(D7))
    _bump(store, "events", "inspection_bad_runs", 1, _at(D7))
    _bump(store, "events", "inspection_total", 1, _at(D30), "event_last", "inspection")
    _bump(store, "events", "inspection_schedule", 1, _at(D30))
    _bump(store, "events", "inspection_warn_runs", 1, _at(D30))
    _bump(store, "events", "inspection_total", 1, NOW, "event_last", "inspection")
    _bump(store, "events", "inspection_manual", 1, NOW)

    # ---- 拨测：today 3 / 7d 8 / 30d 10 / all 10；ok 6 / fail 2 / start_fail 2 / exec 8
    def _probe_day(day, ok_n=0, fail_n=0, start_n=0, ts=None):
        t = ts if ts is not None else _at(day)
        for _ in range(ok_n):
            _bump(store, "events", "probe_total", 1, t, "event_last", "probe")
            _bump(store, "events", "probe_ok", 1, t)
        for _ in range(fail_n):
            _bump(store, "events", "probe_total", 1, t, "event_last", "probe")
        for _ in range(start_n):
            _bump(store, "events", "probe_total", 1, t, "event_last", "probe")
            _bump(store, "events", "probe_start_fail", 1, t)

    _probe_day(D30, ok_n=1, start_n=1)
    _probe_day(D7, ok_n=2, fail_n=1)
    _probe_day(D1, ok_n=1, start_n=1)
    _probe_day(TODAY, ok_n=2, fail_n=1, ts=NOW)
    return store


class _UsageCase(unittest.TestCase):
    """每个用例独立临时目录 + 全局状态隔离。"""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp(prefix="df-usage-case-")
        self._saved = {
            "USAGE_FILE": server.USAGE_FILE,
            "_USAGE_STORE": server._USAGE_STORE,
            "_USAGE_DIRTY": server._USAGE_DIRTY,
            "INSPECTION_FILE": server.INSPECTION_FILE,
            "INSPECTION_DIR": server.INSPECTION_DIR,
            "_PROBE_FILE": server._PROBE_FILE,
            "_PROBE_STORE": server._PROBE_STORE,
            "STORE": server.STORE,
            "SETTINGS_FILE": server.SETTINGS_FILE,
            "AUTH_SESSION_FILE": server.AUTH_SESSION_FILE,
            "SETTINGS": server.SETTINGS,
        }
        server.USAGE_FILE = os.path.join(self._tmpdir, "usage_stats.json")
        server.INSPECTION_FILE = os.path.join(self._tmpdir, "inspections.json")
        server.INSPECTION_DIR = os.path.join(self._tmpdir, "inspection_runs")
        os.makedirs(server.INSPECTION_DIR, exist_ok=True)
        server._PROBE_FILE = os.path.join(self._tmpdir, "probe.json")
        server._PROBE_STORE = {"version": 1, "tasks": [], "runs": {}}
        server.STORE = {"active": "", "envs": []}
        server.SETTINGS_FILE = os.path.join(self._tmpdir, "settings.json")
        server.AUTH_SESSION_FILE = os.path.join(self._tmpdir, "sessions.json")
        server.SETTINGS = {}
        server._USAGE_STORE = None
        server._USAGE_DIRTY = False
        self._patches = []
        self._pin_empty_collectors()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        for key, val in self._saved.items():
            setattr(server, key, val)
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def _pin_empty_collectors(self):
        for name in ("_usage_collect_probe_history", "_usage_collect_inspection_history"):
            p = mock.patch.object(server, name, return_value=[])
            p.start()
            self._patches.append(p)

    def _use_real_collectors(self):
        for p in self._patches:
            p.stop()
        self._patches = []

    def _seed_usage(self, store):
        server._USAGE_STORE = store
        server._USAGE_DIRTY = False
        with open(server.USAGE_FILE, "w", encoding="utf-8") as f:
            json.dump(store, f, ensure_ascii=False)
        os.chmod(server.USAGE_FILE, 0o600)

    def _disk_usage(self):
        with open(server.USAGE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)

    def _post(self, store, key="all", now=NOW):
        server._USAGE_STORE = store
        return server._usage_stats_payload(key, now=now)


# =====================================================================
# 1. 模块映射 / 顺序 / 页面计数
# =====================================================================
class UsageModuleTests(_UsageCase):
    EXPECTED_MODULES = [
        ("business-wall", "业务全景状态", "业务观测", "/business-wall.html"),
        ("dashboard", "业务健康看板", "业务观测", "/dashboard.html"),
        ("probe", "链路主动拨测", "业务观测", "/probe.html"),
        ("npb-check", "流量分发分析", "运营观测", "/npb-check.html"),
        ("resource", "资源资产清单", "运营观测", "/resource.html"),
        ("ops-storage", "平台容量分析", "运营观测", "/ops-storage.html"),
        ("operations", "平台使用统计", "运营观测", "/operations.html"),
        ("environment", "平台运行状态", "运营观测", "/environment.html"),
        ("component-monitor", "开源组件监控", "运营观测", "/component-monitor.html"),
        ("inspection", "自动定时巡检", "运营观测", "/inspection.html"),
        ("ops-npb", "分发策略导入导出", "运维工具", "/ops-npb.html"),
        ("ops-cloud", "云资源录入", "运维工具", "/ops-cloud.html"),
        ("ops-key", "云平台密钥解密", "运维工具", "/ops-key.html"),
        ("ops-install", "采集器安装", "运维工具", "/ops-install.html"),
        ("ops-agents", "采集器批量升级", "运维工具", "/ops-agents.html"),
        ("changes", "版本变更比对", "运维工具", "/changes.html"),
    ]

    def test_module_defs_exact_order(self):
        self.assertEqual(list(server._USAGE_MODULE_DEFS), self.EXPECTED_MODULES)
        self.assertEqual(len(server._USAGE_MODULE_DEFS), 16)
        self.assertEqual(list(server._USAGE_GROUP_ORDER), ["业务观测", "运营观测", "运维工具"])
        self.assertEqual(server._USAGE_RANGES,
                         (("today", "今日"), ("7d", "近 7 天"), ("30d", "近 30 天"), ("all", "全部")))

    def test_module_by_file_mapping(self):
        expected = {href.lstrip("/"): key for key, _label, _grp, href in self.EXPECTED_MODULES}
        self.assertEqual(server._USAGE_MODULE_BY_FILE, expected)
        self.assertEqual(len(server._USAGE_MODULE_BY_FILE), 16)
        # 非映射页面不得混入
        for name in ("index.html", "landing.html", "service-wall.html", "ops-tools.html",
                     "help-content.html", "login.html"):
            self.assertNotIn(name, server._USAGE_MODULE_BY_FILE)

    def test_order_matches_feature_nav_and_home_tiles(self):
        nav = _read("feature-nav.js", STATIC_DIR)
        nav_feats = re.findall(
            r'\{\s*href:\s*"([^"]+)",\s*label:\s*"([^"]+)",\s*group:\s*"([^"]+)"\s*\}', nav)
        self.assertEqual(len(nav_feats), 16, "feature-nav.js 应有 16 个功能模块")
        self.assertEqual([(h, l, g) for h, l, g in nav_feats],
                         [(href, label, grp) for _k, label, grp, href in self.EXPECTED_MODULES])
        html = _read("index.html", STATIC_DIR)
        tiles = re.findall(
            r'<a class="home-tile" href="([^"]+)"[^>]*>.*?<h4>(.*?)</h4>', html, re.S)
        self.assertEqual(len(tiles), 16, "首页应有 16 个 home-tile")
        self.assertEqual([(h, l) for h, l in tiles],
                         [(href, label) for _k, label, _grp, href in self.EXPECTED_MODULES])
        # 首页「功能模块」计数与「N 项」口径
        self.assertIn('<div class="home-stat"><b>16</b><span>功能模块</span></div>', html)

    def test_page_files_contains_all_module_pages_and_special_pages(self):
        for name in server._USAGE_MODULE_BY_FILE:
            self.assertIn(name, server._PAGE_FILES, name)
        # 0.417 修复：这两个页面此前漏在 _PAGE_FILES 外
        for name in ("resource.html", "inspection.html"):
            self.assertIn(name, server._PAGE_FILES)
        for name in ("index.html", "landing.html", "service-wall.html", "ops-tools.html"):
            self.assertIn(name, server._PAGE_FILES)
        self.assertNotIn("help-content.html", server._PAGE_FILES)

    def test_usage_record_module_counts_only_16_modules(self):
        store = _blank_store()
        server._USAGE_STORE = store
        for idx, (key, _label, _grp, href) in enumerate(self.EXPECTED_MODULES):
            rel = href.lstrip("/")
            self.assertTrue(server._usage_record_module(rel, ts=NOW + idx), rel)
            self.assertTrue(server._usage_record_module(rel, ts=NOW + idx), rel)  # 刷新 / 再次进入各计 1 次
        for rel in ("index.html", "landing.html", "service-wall.html", "ops-tools.html",
                    "help-content.html", "usage-stats.js", "style.css", "no-such-page.html", "", None):
            self.assertFalse(server._usage_record_module(rel, ts=NOW), repr(rel))
        self.assertEqual(store["totals"]["modules"], {k: 2 for k, _l, _g, _h in self.EXPECTED_MODULES})
        self.assertEqual(sum(store["totals"]["modules"].values()), 32)
        self.assertEqual(store["totals"]["module_last"]["business-wall"], NOW)
        # 只写入了 16 个模块的桶
        self.assertEqual(set(store["days"][TODAY]["modules"]), set(server._USAGE_MODULE_BY_FILE.values()))
        # 每个模块最后一次点击时间独立记录
        self.assertNotEqual(store["totals"]["module_last"].get("changes"),
                            store["totals"]["module_last"].get("business-wall"))


# =====================================================================
# 2. usage_stats.json 原子写 / 0600 / .gitignore / _harden_data_perms / 备份清单
# =====================================================================
class UsageStorageTests(_UsageCase):
    def test_atomic_write_tmp_then_replace_and_0600(self):
        store = _blank_store()
        _bump(store, "modules", "dashboard", 1, NOW, "module_last", "dashboard")
        calls = []
        real_replace = os.replace

        def spy(src, dst):
            calls.append((src, dst, os.path.exists(src), stat.S_IMODE(os.stat(src).st_mode)))
            return real_replace(src, dst)

        with mock.patch.object(server.os, "replace", side_effect=spy):
            ok = server._usage_save_locked(store)
        self.assertTrue(ok)
        self.assertEqual(len(calls), 1, "应通过 .tmp + os.replace 原子写")
        src, dst, exists_at_replace, mode_at_replace = calls[0]
        self.assertEqual(src, server.USAGE_FILE + ".tmp")
        self.assertEqual(dst, server.USAGE_FILE)
        self.assertTrue(exists_at_replace)
        self.assertEqual(mode_at_replace, 0o600, "临时文件在 replace 前应为 0600")
        self.assertEqual(stat.S_IMODE(os.stat(server.USAGE_FILE).st_mode), 0o600)
        self.assertFalse(os.path.exists(server.USAGE_FILE + ".tmp"), "成功后不应残留 .tmp")
        data = self._disk_usage()
        self.assertEqual(data["totals"]["modules"]["dashboard"], 1)
        self.assertEqual(data["days"][TODAY]["modules"]["dashboard"], 1)

    def test_write_failure_keeps_existing_file_intact(self):
        store = _blank_store()
        _bump(store, "modules", "dashboard", 1, NOW, "module_last", "dashboard")
        self.assertTrue(server._usage_save_locked(store))
        before = _read(os.path.basename(server.USAGE_FILE), self._tmpdir)
        bad = _blank_store()
        _bump(bad, "modules", "dashboard", 99, NOW)
        with mock.patch.object(server.json, "dump", side_effect=OSError("disk full")):
            ok = server._usage_save_locked(bad)
        self.assertFalse(ok)
        self.assertEqual(_read(os.path.basename(server.USAGE_FILE), self._tmpdir), before,
                         "写失败不得破坏已有 usage_stats.json")
        try:
            if os.path.exists(server.USAGE_FILE + ".tmp"):
                os.remove(server.USAGE_FILE + ".tmp")
        except OSError:
            pass

    def test_harden_data_perms_includes_usage_file(self):
        with open(server.USAGE_FILE, "w", encoding="utf-8") as f:
            json.dump(_blank_store(), f)
        os.chmod(server.USAGE_FILE, 0o644)
        missing = os.path.join(self._tmpdir, "missing.json")
        with mock.patch.multiple(
                server,
                SETTINGS_FILE=missing, ENV_FILE=missing, AUTH_SESSION_FILE=missing,
                _OPT_FILE=missing, _PROBE_FILE=missing, INSPECTION_FILE=missing,
                CHANGE_FILE=missing, UPGRADE_COMPARE_FILE=missing, _CM_FILE=missing,
                _CM_METRICS_FILE=missing, _CK_FILE=missing,
                _OPT_INSTALL_KNOWN_HOSTS=missing,
                _OPT_INSTALL_RECORD_DIR=missing, _OPT_PKG_DIR=missing,
                INSPECTION_DIR=missing, CHANGE_RUN_DIR=missing,
                USAGE_FILE=server.USAGE_FILE):
            server._harden_data_perms()
        self.assertEqual(stat.S_IMODE(os.stat(server.USAGE_FILE).st_mode), 0o600)
        self.assertIn("USAGE_FILE", _read("server.py").split("def _harden_data_perms():", 1)[1].split("def ", 1)[0])

    def test_gitignore_excludes_usage_stats_and_tmp(self):
        lines = [ln.strip() for ln in _read(".gitignore").splitlines()]
        self.assertIn("usage_stats.json", lines)
        self.assertIn("*.tmp", lines)

    def test_backup_lists_include_usage_stats(self):
        install = _read("online-install.sh")
        m_rt = re.search(r"runtime_items=\((.*?)\)", install, re.S)
        self.assertIsNotNone(m_rt, "online-install.sh 应有 runtime_items 备份清单")
        self.assertIn("usage_stats.json", m_rt.group(1))
        m_sens = re.search(r"sensitive=\((.*?)\)", install, re.S)
        self.assertIsNotNone(m_sens, "online-install.sh 应有 sensitive 清单")
        self.assertIn("usage_stats.json", m_sens.group(1))

        readme = _read("install_README.md")
        backup_blocks = re.findall(r"items=\((.*?)\)", readme, re.S)
        self.assertGreaterEqual(len(backup_blocks), 2, "install_README 应有升级 / 卸载备份命令")
        for block in backup_blocks:
            self.assertIn("usage_stats.json", block)
        self.assertIn("`usage_stats.json`", readme)

        skill = _read("skills/SKILL.md")
        skill_blocks = re.findall(r"items=\((.*?)\)", skill, re.S)
        self.assertGreaterEqual(len(skill_blocks), 1, "SKILL 应包含备份命令清单")
        self.assertTrue(any("usage_stats.json" in b for b in skill_blocks))
        # SKILL 的备份 / 权限 / .gitignore 说明均覆盖 usage_stats.json
        self.assertIn("usage_stats.json", skill)
        self.assertIn("/api/usage-stats", skill)


# =====================================================================
# 3. 首次初始化回填 / 按日分桶 / totals / today / 幂等 / 损坏恢复
# =====================================================================
class UsageBackfillTests(_UsageCase):
    def setUp(self):
        super(UsageBackfillTests, self).setUp()
        self._use_real_collectors()

    def _seed_histories(self):
        # 巡检索引：4 条历史（手动 2 / 定时 2；含异常 2 条、含提醒 2 条）
        index = {"runs": {"e1": [
            _inspection_meta("run_old_1", "manual", bad=1, warn=0, ts=NOW),
            _inspection_meta("run_old_2", "schedule", bad=0, warn=2, ts=NOW),
            _inspection_meta("run_old_3", "manual", bad=0, warn=0, ts=_at(D1)),
            _inspection_meta("run_old_4", "schedule", bad=2, warn=1, ts=_at(D7)),
        ]}}
        with open(server.INSPECTION_FILE, "w", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False)
        # 拨测 runs：t1 7 条 + t2 1 条 = 8 条
        runs = {
            "t1": [
                _probe_rec(NOW, ok=True),
                _probe_rec(NOW, ok=False, start_fail=False),
                _probe_rec(NOW, ok=False, start_fail=True),
                _probe_rec(_at(D1), ok=True),
                _probe_rec(_at(D1), ok=True),
                _probe_rec(_at(D30), ok=True),
                _probe_rec(_at(D30), ok=False, start_fail=True),
            ],
            "t2": [_probe_rec(_at(D1), ok=True)],
        }
        server._PROBE_STORE = {
            "version": 1,
            "tasks": [_probe_task("t1", enabled=True), _probe_task("t2", enabled=False)],
            "runs": runs,
        }

    def test_collectors_parse_history(self):
        self._seed_histories()
        probes = server._usage_collect_probe_history()
        self.assertEqual(len(probes), 8)
        # 启动失败：显式 failure_kind 与旧记录（按错误文案推断）都要识别
        start_n = sum(1 for _ts, _ok, sf in probes if sf)
        self.assertEqual(start_n, 2)
        # 新增一条旧格式（无 failure_kind）的启动失败记录
        server._PROBE_STORE["runs"]["t1"].append(
            {"ts": NOW, "ok": False, "err": "failed to get agent by name: x"})
        probes2 = server._usage_collect_probe_history()
        self.assertEqual(sum(1 for _ts, _ok, sf in probes2 if sf), 3)
        # 非 dict / 无 ts 的记录跳过
        server._PROBE_STORE["runs"]["t1"].extend([None, {"ok": True}, {"ts": 0, "ok": True}])
        self.assertEqual(len(server._usage_collect_probe_history()), 9)

        ins = server._usage_collect_inspection_history()
        self.assertEqual(len(ins), 4)
        self.assertEqual([(t, b, w) for _ts, t, b, w in ins],
                         [("manual", 1, 0), ("schedule", 0, 2), ("manual", 0, 0), ("schedule", 2, 1)])
        self.assertEqual([ts for ts, _t, _b, _w in ins],
                         [NOW, NOW, _at(D1), _at(D7)])

    def test_first_init_backfills_days_totals_and_today(self):
        self._seed_histories()
        store = server._usage_ensure_ready()
        self.assertEqual(store["backfilled"], {"probe": True, "inspection": True})
        self.assertTrue(os.path.isfile(server.USAGE_FILE))
        self.assertEqual(stat.S_IMODE(os.stat(server.USAGE_FILE).st_mode), 0o600)
        self.assertIn("start_version", store)
        self.assertEqual(store["start_version"], server._app_version())
        days = store["days"]
        # 按本地自然日分桶
        self.assertEqual(days[TODAY]["events"]["probe_total"], 3)
        self.assertEqual(days[TODAY]["events"]["probe_ok"], 1)
        self.assertEqual(days[TODAY]["events"]["probe_start_fail"], 1)
        self.assertEqual(days[TODAY]["events"]["inspection_total"], 2)
        self.assertEqual(days[TODAY]["events"]["inspection_manual"], 1)
        self.assertEqual(days[TODAY]["events"]["inspection_schedule"], 1)
        self.assertEqual(days[TODAY]["events"]["inspection_bad_runs"], 1)
        self.assertEqual(days[TODAY]["events"]["inspection_warn_runs"], 1)
        self.assertEqual(days[D1]["events"]["probe_total"], 3)
        self.assertEqual(days[D1]["events"]["probe_ok"], 3)
        self.assertEqual(days[D1]["events"]["inspection_total"], 1)
        self.assertEqual(days[D1]["events"]["inspection_manual"], 1)
        self.assertEqual(days[D7]["events"]["inspection_total"], 1)
        self.assertEqual(days[D7]["events"]["inspection_schedule"], 1)
        self.assertEqual(days[D7]["events"]["inspection_bad_runs"], 1)
        self.assertEqual(days[D7]["events"]["inspection_warn_runs"], 1)
        self.assertEqual(days[D30]["events"]["probe_total"], 2)
        self.assertEqual(days[D30]["events"]["probe_ok"], 1)
        self.assertEqual(days[D30]["events"]["probe_start_fail"], 1)
        # 累计 totals
        ev = store["totals"]["events"]
        self.assertEqual(ev["probe_total"], 8)
        self.assertEqual(ev["probe_ok"], 5)
        self.assertEqual(ev["probe_start_fail"], 2)
        self.assertEqual(ev["inspection_total"], 4)
        self.assertEqual(ev["inspection_manual"], 2)
        self.assertEqual(ev["inspection_schedule"], 2)
        self.assertEqual(ev["inspection_bad_runs"], 2)
        self.assertEqual(ev["inspection_warn_runs"], 2)
        # 落盘内容与内存一致
        disk = self._disk_usage()
        self.assertEqual(disk["backfilled"], {"probe": True, "inspection": True})
        self.assertEqual(disk["totals"]["events"]["probe_total"], 8)

        # 响应口径
        today = server._usage_stats_payload("today", now=NOW)
        self.assertEqual(today["today"]["probes"], 3)
        self.assertEqual(today["today"]["inspections"], 2)
        self.assertEqual(today["probes"]["total"], 3)
        self.assertEqual(today["probes"]["ok"], 1)
        self.assertEqual(today["probes"]["start_fail"], 1)
        self.assertEqual(today["probes"]["exec"], 2)
        self.assertEqual(today["probes"]["fail"], 1)
        self.assertEqual(today["probes"]["availability"], 50.0)
        self.assertEqual(today["inspections"]["total"], 2)
        self.assertEqual(today["inspections"]["manual"], 1)
        self.assertEqual(today["inspections"]["schedule"], 1)
        self.assertEqual(today["inspections"]["bad_runs"], 1)
        self.assertEqual(today["inspections"]["warn_runs"], 1)
        self.assertEqual(today["probes"]["tasks"], 2)
        self.assertEqual(today["probes"]["enabled_tasks"], 1)

        allp = server._usage_stats_payload("all", now=NOW)
        self.assertEqual(allp["probes"]["total"], 8)
        self.assertEqual(allp["probes"]["ok"], 5)
        self.assertEqual(allp["probes"]["fail"], 1)
        self.assertEqual(allp["probes"]["start_fail"], 2)
        self.assertEqual(allp["probes"]["exec"], 6)
        self.assertEqual(allp["probes"]["availability"], round(5 * 100.0 / 6, 2))
        self.assertEqual(allp["probes"]["availability"], 83.33)
        self.assertEqual(allp["inspections"]["total"], 4)
        self.assertEqual(allp["inspections"]["manual"], 2)
        self.assertEqual(allp["inspections"]["schedule"], 2)
        self.assertEqual(allp["inspections"]["bad_runs"], 2)
        self.assertEqual(allp["inspections"]["warn_runs"], 2)
        self.assertEqual(allp["totals"]["probes"], 8)
        self.assertEqual(allp["totals"]["inspections"], 4)
        self.assertEqual(allp["today"]["probes"], 3)
        self.assertEqual(allp["today"]["inspections"], 2)

        d7p = server._usage_stats_payload("7d", now=NOW)
        self.assertEqual(d7p["probes"]["total"], 6)
        self.assertEqual(d7p["probes"]["ok"], 4)
        self.assertEqual(d7p["probes"]["start_fail"], 1)
        self.assertEqual(d7p["probes"]["exec"], 5)
        self.assertEqual(d7p["probes"]["fail"], 1)
        self.assertEqual(d7p["probes"]["availability"], 80.0)
        self.assertEqual(d7p["inspections"]["total"], 3)
        self.assertEqual(d7p["inspections"]["manual"], 2)
        self.assertEqual(d7p["inspections"]["schedule"], 1)

    def test_backfill_is_idempotent_across_calls_and_restart(self):
        self._seed_histories()
        first = server._usage_ensure_ready()
        snap = json.loads(json.dumps(first["totals"]))
        # 1) 重复调用不重复计数
        again = server._usage_ensure_ready()
        self.assertIs(again, first)
        self.assertEqual(again["totals"], snap)
        # 2) 模拟进程重启：清内存缓存，且历史记录里新增了记录；已 backfilled 时不得再回填
        server._PROBE_STORE["runs"]["t1"].append(_probe_rec(NOW, ok=True))
        index = {"runs": {"e1": list(json.load(open(server.INSPECTION_FILE, encoding="utf-8"))["runs"]["e1"])}}
        index["runs"]["e1"].append(_inspection_meta("run_new_extra", "manual", bad=1, ts=NOW))
        with open(server.INSPECTION_FILE, "w", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False)
        server._USAGE_STORE = None
        restarted = server._usage_ensure_ready()
        self.assertEqual(restarted["totals"], snap, "重启后不得重复回填历史记录")
        self.assertEqual(restarted["backfilled"], {"probe": True, "inspection": True})
        # 3) 已存在 usage_stats.json 且 backfilled=true 时，不调用历史读取
        server._USAGE_STORE = None
        with mock.patch.object(server, "_usage_collect_probe_history",
                               side_effect=AssertionError("不应再次回填拨测")), \
                mock.patch.object(server, "_usage_collect_inspection_history",
                                  side_effect=AssertionError("不应再次回填巡检")):
            server._usage_ensure_ready()
        self.assertEqual(self._disk_usage()["totals"], snap)

    def test_first_init_without_history_creates_empty_file(self):
        store = server._usage_ensure_ready()
        self.assertEqual(store["backfilled"], {"probe": True, "inspection": True})
        self.assertEqual(store["totals"]["events"], {})
        self.assertTrue(os.path.isfile(server.USAGE_FILE))
        self.assertEqual(stat.S_IMODE(os.stat(server.USAGE_FILE).st_mode), 0o600)
        payload = server._usage_stats_payload("all", now=NOW)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["totals"]["probes"], 0)
        self.assertEqual(payload["totals"]["inspections"], 0)
        self.assertEqual(len(payload["modules"]), 16)

    def test_corrupt_usage_file_recovers_and_refills(self):
        # 先写入合法历史，再把 usage_stats.json 破坏
        self._seed_histories()
        with open(server.USAGE_FILE, "w", encoding="utf-8") as f:
            f.write("{not-valid-json")
        os.chmod(server.USAGE_FILE, 0o600)
        server._USAGE_STORE = None
        server._USAGE_DIRTY = False
        payload = server._usage_stats_payload("all", now=NOW)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["probes"]["total"], 8)
        self.assertEqual(payload["inspections"]["total"], 4)
        self.assertEqual(payload["probes"]["tasks"], 2)
        disk = self._disk_usage()
        self.assertEqual(disk["backfilled"], {"probe": True, "inspection": True})
        self.assertEqual(stat.S_IMODE(os.stat(server.USAGE_FILE).st_mode), 0o600)

    def test_corrupt_usage_file_without_history_still_returns_200_shape(self):
        with open(server.USAGE_FILE, "w", encoding="utf-8") as f:
            f.write("[]")
        server._USAGE_STORE = None
        payload = server._usage_stats_payload("today", now=NOW)
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["modules"]), 16)
        self.assertEqual(payload["totals"]["actions_total"], 0)
        self.assertIsNone(payload["probes"]["availability"])


# =====================================================================
# 4. 范围过滤与边界 / 非法 range 回退
# =====================================================================
class UsageRangeTests(_UsageCase):
    def _range_store(self):
        store = _blank_store()
        # business-wall：today 00:00:00、yesterday 23:59:59、D6、D7、D29、D30 各 1 次
        _bump(store, "modules", "business-wall", 1, int(server._usage_day_start(TODAY)),
              "module_last", "business-wall")
        _bump(store, "modules", "business-wall", 1, int(server._usage_day_start(TODAY)) - 1,
              "module_last", "business-wall")
        _bump(store, "modules", "business-wall", 1, _at(D6), "module_last", "business-wall")
        _bump(store, "modules", "business-wall", 1, _at(D7), "module_last", "business-wall")
        _bump(store, "modules", "business-wall", 1, _at(D29), "module_last", "business-wall")
        _bump(store, "modules", "business-wall", 1, _at(D30), "module_last", "business-wall")
        # 拨测同样落在 6 个桶，用于验证事件范围与 today 固定取当天
        for ts in (int(server._usage_day_start(TODAY)), int(server._usage_day_start(TODAY)) - 1,
                   _at(D6), _at(D7), _at(D29), _at(D30)):
            _bump(store, "events", "probe_total", 1, ts, "event_last", "probe")
            _bump(store, "events", "probe_ok", 1, ts)
        return store

    def test_range_info_boundaries(self):
        today_info = server._usage_range_info("today", now=NOW)
        self.assertEqual(today_info["key"], "today")
        self.assertEqual(today_info["label"], "今日")
        self.assertEqual(today_info["from_date"], TODAY)
        self.assertEqual(today_info["to_date"], TODAY)
        self.assertEqual(today_info["start"], int(server._usage_day_start(TODAY)))
        self.assertEqual(today_info["end"], NOW)
        self.assertFalse(today_info["is_all"])

        d7_info = server._usage_range_info("7d", now=NOW)
        self.assertEqual(d7_info["from_date"], D6)       # 含今天在内最近 7 个自然日
        self.assertEqual(d7_info["to_date"], TODAY)
        self.assertEqual(d7_info["start"], int(server._usage_day_start(D6)))
        self.assertEqual(d7_info["label"], "近 7 天")

        d30_info = server._usage_range_info("30d", now=NOW)
        self.assertEqual(d30_info["from_date"], D29)
        self.assertEqual(d30_info["start"], int(server._usage_day_start(D29)))
        self.assertEqual(d30_info["label"], "近 30 天")

        all_info = server._usage_range_info("all", now=NOW)
        self.assertEqual(all_info["key"], "all")
        self.assertEqual(all_info["label"], "全部")
        self.assertIsNone(all_info["start"])
        self.assertEqual(all_info["from_date"], "")
        self.assertEqual(all_info["to_date"], TODAY)
        self.assertTrue(all_info["is_all"])

    def test_payload_today_7d_30d_all_and_boundaries(self):
        store = self._range_store()
        for key, expected in (("today", 1), ("7d", 3), ("30d", 5), ("all", 6)):
            with self.subTest(range_key=key):
                p = self._post(store, key)
                self.assertEqual(p["range"]["key"], key)
                self.assertEqual(p["totals"]["module_clicks"], expected)
                self.assertEqual(p["totals"]["probes"], expected)
                self.assertEqual(p["totals"]["actions_total"], expected * 2)
                # today 段始终是当天，不随所选范围变化
                self.assertEqual(p["today"]["module_clicks"], 1)
                self.assertEqual(p["today"]["probes"], 1)
                self.assertEqual(p["today"]["actions_total"], 2)
                self.assertEqual(p["modules"][0]["clicks"], expected)
        # 具体边界：today 含 00:00:00，不含昨天 23:59:59；7d 含 D6 不含 D7；30d 含 D29 不含 D30
        self.assertEqual(self._post(store, "today")["modules"][0]["clicks"], 1)
        self.assertEqual(self._post(store, "7d")["modules"][0]["clicks"], 3)
        self.assertEqual(self._post(store, "30d")["modules"][0]["clicks"], 5)
        self.assertEqual(self._post(store, "all")["modules"][0]["clicks"], 6)
        # range 结构字段
        p7 = self._post(store, "7d")
        self.assertEqual(p7["range"]["from_date"], D6)
        self.assertEqual(p7["range"]["to_date"], TODAY)
        p_all = self._post(store, "all")
        self.assertIsNone(p_all["range"]["start"])
        self.assertEqual(p_all["range"]["from_date"], "")
        self.assertTrue(p_all["range"]["is_all"])

    def test_invalid_range_falls_back_to_today(self):
        store = self._range_store()
        for bad in ("bogus", "", None, "999d", "7", "today2", "alll"):
            with self.subTest(bad=bad):
                info = server._usage_range_info(bad, now=NOW)
                self.assertEqual(info["key"], "today")
                self.assertEqual(info["label"], "今日")
                p = self._post(store, bad)
                self.assertEqual(p["range"]["key"], "today")
                self.assertEqual(p["totals"]["module_clicks"], 1)
                self.assertEqual(p["today"]["module_clicks"], 1)
        # 合法 key 大小写 / 空白容错
        self.assertEqual(server._usage_range_info(" 7D ", now=NOW)["key"], "7d")
        self.assertEqual(server._usage_range_info("ALL", now=NOW)["key"], "all")
        self.assertEqual(self._post(store, " 7D ")["range"]["key"], "7d")

    def test_day_boundary_timestamps_are_local_calendar_days(self):
        self.assertEqual(server._usage_day_str(int(server._usage_day_start(TODAY))), TODAY)
        self.assertEqual(server._usage_day_str(int(server._usage_day_start(TODAY)) - 1), D1)
        self.assertEqual(server._usage_day_str(NOW), TODAY)


# =====================================================================
# 5. 邮件计数：三类 + 触发方式 + 收件人次 + 成功才计 / 失败不计
# =====================================================================
class _FakeSMTP(object):
    instances = []
    fail = None

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.logged_in = None
        self.sent = []
        self.quit_called = False
        _FakeSMTP.instances.append(self)

    def login(self, user, password):
        self.logged_in = (user, password)

    def send_message(self, msg):
        if _FakeSMTP.fail is not None:
            raise _FakeSMTP.fail
        self.sent.append(msg)

    def quit(self):
        self.quit_called = True


class UsageMailTests(_UsageCase):
    def setUp(self):
        super(UsageMailTests, self).setUp()
        _FakeSMTP.instances = []
        _FakeSMTP.fail = None
        self._save_patch = mock.patch.object(server, "save_settings")
        self._save_patch.start()
        server.SETTINGS["alert_push"] = {
            "smtp": {"host": "smtp.example.com", "port": 465, "security": "ssl",
                     "username": "u@example.com", "password": "pw",
                     "from": "sender@example.com"},
            "recipients": [
                {"id": "r1", "name": "Alice", "email": "alice@example.com", "enabled": True},
                {"id": "r2", "name": "Bob", "email": "bob@example.com", "enabled": True},
                {"id": "r3", "name": "Off", "email": "off@example.com", "enabled": False},
            ],
        }
        server.SETTINGS["report_mail"] = {"enabled": True, "weekday": 0, "time": "09:00",
                                          "minutes": 60, "env": "", "recipient_mode": "all"}
        server.SETTINGS["inspection_mail"] = {"enabled": True, "only_issue": False,
                                              "recipient_mode": "all"}

    def tearDown(self):
        self._save_patch.stop()
        _FakeSMTP.instances = []
        _FakeSMTP.fail = None
        super(UsageMailTests, self).tearDown()

    def _mail_items(self, store=None):
        p = server._usage_stats_payload("all", now=NOW)
        return p, {x["key"]: x for x in p["mail"]["items"]}

    def test_usage_record_mail_direct_kinds_triggers_and_recipients(self):
        server._USAGE_STORE = _blank_store()
        self.assertTrue(server._usage_record_mail("report", 2, "schedule", ts=NOW))
        self.assertTrue(server._usage_record_mail("report", 1, "manual", ts=NOW))
        self.assertTrue(server._usage_record_mail("report", 3, "scheduled", ts=NOW))
        self.assertTrue(server._usage_record_mail("inspection", 2, "auto", ts=NOW))
        self.assertTrue(server._usage_record_mail("inspection", 1, "manual", ts=NOW))
        self.assertTrue(server._usage_record_mail("inspection", 4, "weird-trigger", ts=NOW))
        self.assertTrue(server._usage_record_mail("test", 2, "manual", ts=NOW))
        self.assertFalse(server._usage_record_mail("bogus", 2, "manual", ts=NOW))
        self.assertFalse(server._usage_record_mail("", 2, "manual", ts=NOW))
        p, items = self._mail_items()
        self.assertEqual(items["report"]["count"], 3)
        self.assertEqual(items["report"]["schedule"], 2)
        self.assertEqual(items["report"]["manual"], 1)
        self.assertEqual(items["report"]["recipients"], 6)
        self.assertEqual(items["inspection"]["count"], 3)
        self.assertEqual(items["inspection"]["auto"], 1)
        self.assertEqual(items["inspection"]["manual"], 2)
        self.assertEqual(items["inspection"]["recipients"], 7)
        self.assertEqual(items["test"]["count"], 1)
        self.assertEqual(items["test"]["recipients"], 2)
        self.assertEqual(p["mail"]["total"], 7)
        self.assertEqual(p["mail"]["recipients"], 15)
        self.assertEqual(p["mail"]["last_at"], NOW)
        self.assertEqual(p["totals"]["mail_pushes"], 7)
        self.assertEqual(p["totals"]["mail_recipients"], 15)
        # 天桶写入
        events = server._USAGE_STORE["days"][TODAY]["events"]
        self.assertEqual(events["mail_report_schedule"], 2)
        self.assertEqual(events["mail_report_manual"], 1)
        self.assertEqual(events["mail_inspection_auto"], 1)
        self.assertEqual(events["mail_inspection_manual"], 2)
        self.assertEqual(events["mail_test"], 1)
        self.assertEqual(events["mail_test_rcpts"], 2)

    def test_usage_record_mail_recipients_clamped_and_last_at_max(self):
        server._USAGE_STORE = _blank_store()
        self.assertTrue(server._usage_record_mail("test", -5, "manual", ts=1000))
        self.assertTrue(server._usage_record_mail("test", "not-a-number", "manual", ts=2000))
        self.assertTrue(server._usage_record_mail("test", 0, "manual", ts=1500))
        events = server._USAGE_STORE["totals"]["events"]
        self.assertEqual(events["mail_test"], 3)
        self.assertNotIn("mail_test_rcpts", events)
        self.assertEqual(server._USAGE_STORE["totals"]["mail_last"]["test"], 2000)
        p, items = self._mail_items()
        self.assertEqual(items["test"]["count"], 3)
        self.assertEqual(items["test"]["recipients"], 0)
        self.assertEqual(items["test"]["last_at"], 2000)
        self.assertEqual(p["mail"]["last_at"], 2000)

    def test_alert_push_test_counts_success_failure_and_resilience(self):
        with mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP):
            msg = server._alert_push_test({"to": "a@example.com, b@example.com"})
            self.assertIn("测试邮件已发送至 a@example.com, b@example.com", msg)
            server._alert_push_test({})  # 默认发给第一个启用接收人
        p, items = self._mail_items()
        self.assertEqual(items["test"]["count"], 2)
        self.assertEqual(items["test"]["recipients"], 3)
        self.assertEqual(p["mail"]["total"], 2)
        self.assertEqual(p["mail"]["recipients"], 3)
        self.assertGreater(items["test"]["last_at"], 0)
        self.assertEqual(p["mail"]["last_at"], items["test"]["last_at"])
        self.assertEqual(len(_FakeSMTP.instances), 2)
        self.assertEqual(len(_FakeSMTP.instances[0].sent), 1)
        # 失败不计入
        _FakeSMTP.fail = RuntimeError("smtp down")
        with mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP):
            with self.assertRaises(server.ApiError) as cm:
                server._alert_push_test({"to": "x@example.com"})
        self.assertIn("SMTP 测试失败", str(cm.exception))
        p2, items2 = self._mail_items()
        self.assertEqual(items2["test"]["count"], 2)
        self.assertEqual(items2["test"]["recipients"], 3)
        self.assertEqual(p2["mail"]["total"], 2)
        # 统计写入失败不影响测试邮件发送主流程
        _FakeSMTP.fail = None
        with mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP), \
                mock.patch.object(server, "_usage_record_mail", side_effect=RuntimeError("usage boom")):
            msg2 = server._alert_push_test({"to": "z@example.com"})
        self.assertIn("测试邮件已发送至 z@example.com", msg2)

    def test_inspection_mail_send_manual_auto_filter_and_failure(self):
        run_manual = _make_inspection_run("run_mail_m1", trigger="manual", bad=1)
        with mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP), \
                mock.patch("report_render.render_inspection_html", return_value="<html>insp</html>"):
            msg = server._inspection_mail_send_run(run_manual, trigger="manual")
            self.assertIn("已发送至", msg)
            # 自动推送：后台线程关闭，同步验证
            self.assertTrue(server._inspection_mail_after_run(
                _make_inspection_run("run_mail_m2", trigger="auto", bad=1), background=False))
            # only_issue=True 时，无异常 / 提醒 / 无法检查 / 需确认的巡检不发送
            server.SETTINGS["inspection_mail"]["only_issue"] = True
            self.assertFalse(server._inspection_mail_after_run(
                _make_inspection_run("run_mail_m3", trigger="manual", bad=0, warn=0), background=False))
            self.assertTrue(server._inspection_mail_after_run(
                _make_inspection_run("run_mail_m4", trigger="auto", bad=0, warn=1), background=False))
        p, items = self._mail_items()
        self.assertEqual(items["inspection"]["count"], 3)
        self.assertEqual(items["inspection"]["manual"], 1)
        self.assertEqual(items["inspection"]["auto"], 2)
        self.assertEqual(items["inspection"]["recipients"], 6)
        self.assertEqual(p["mail"]["total"], 3)
        self.assertEqual(p["mail"]["recipients"], 6)
        self.assertEqual(p["totals"]["mail_pushes"], 3)
        self.assertEqual(p["totals"]["mail_recipients"], 6)
        # SMTP 失败不计入，写 last_error 并抛出
        _FakeSMTP.fail = RuntimeError("smtp down")
        with mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP), \
                mock.patch("report_render.render_inspection_html", return_value="<html>insp</html>"):
            with self.assertRaises(Exception):
                server._inspection_mail_send_run(
                    _make_inspection_run("run_mail_m5", trigger="auto", bad=1), trigger="auto")
        p2, items2 = self._mail_items()
        self.assertEqual(items2["inspection"]["count"], 3)
        self.assertEqual(p2["mail"]["total"], 3)
        self.assertIn("smtp down", server.SETTINGS["inspection_mail"].get("last_error", ""))

    def test_report_mail_send_manual_schedule_and_failure(self):
        env = {"id": "demo", "name": "Demo Env"}
        with mock.patch.object(server, "find_env", return_value=env), \
                mock.patch.object(server, "build_operations", return_value={"ok": True}), \
                mock.patch("report_render.render_operations_html", return_value="<html>report</html>"), \
                mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP):
            msg = server._report_mail_send(trigger="manual")
            self.assertIn("已发送至", msg)
            server._report_mail_send(trigger="schedule")
            p, items = self._mail_items()
            self.assertEqual(items["report"]["count"], 2)
            self.assertEqual(items["report"]["manual"], 1)
            self.assertEqual(items["report"]["schedule"], 1)
            self.assertEqual(items["report"]["recipients"], 4)
            self.assertEqual(p["mail"]["total"], 2)
            self.assertEqual(p["mail"]["recipients"], 4)
            # 失败不计入
            _FakeSMTP.fail = RuntimeError("smtp down")
            with self.assertRaises(server.ApiError) as cm:
                server._report_mail_send(trigger="schedule")
            self.assertIn("smtp down", str(cm.exception))
            p2, items2 = self._mail_items()
            self.assertEqual(items2["report"]["count"], 2)
            self.assertEqual(p2["mail"]["total"], 2)
            self.assertIn("smtp down", server.SETTINGS["report_mail"].get("last_error", ""))
            # 统计写入失败不影响报表邮件发送主流程
            _FakeSMTP.fail = None
            with mock.patch.object(server, "_usage_record_mail", side_effect=RuntimeError("usage boom")):
                msg2 = server._report_mail_send(trigger="manual")
            self.assertIn("已发送至", msg2)


# =====================================================================
# 6. 巡检 / 拨测写出钩子（含启动失败、初始化顺序、批量 flush、失败不阻塞）
# =====================================================================
class UsageHookTests(_UsageCase):
    def setUp(self):
        super(UsageHookTests, self).setUp()
        self._old_cycles = server._PROBE_CYCLES
        self._old_running = server._PROBE_RUNNING
        server._PROBE_CYCLES = {}
        server._PROBE_RUNNING = set()

    def tearDown(self):
        server._PROBE_CYCLES = self._old_cycles
        server._PROBE_RUNNING = self._old_running
        super(UsageHookTests, self).tearDown()

    def test_inspection_put_run_hook_counts_and_resilience(self):
        server._inspection_put_run(_make_inspection_run("run_hook_1", trigger="manual", bad=1, ts=NOW))
        self.assertTrue(os.path.isfile(server._inspection_run_path("run_hook_1")))
        self.assertTrue(os.path.isfile(server.INSPECTION_FILE))
        server._inspection_put_run(_make_inspection_run("run_hook_2", trigger="schedule", warn=1, ts=NOW))
        p = server._usage_stats_payload("today", now=NOW)
        self.assertEqual(p["inspections"]["total"], 2)
        self.assertEqual(p["inspections"]["manual"], 1)
        self.assertEqual(p["inspections"]["schedule"], 1)
        self.assertEqual(p["inspections"]["bad_runs"], 1)
        self.assertEqual(p["inspections"]["warn_runs"], 1)
        self.assertEqual(p["inspections"]["last_at"], NOW)
        self.assertEqual(p["today"]["inspections"], 2)
        self.assertEqual(stat.S_IMODE(os.stat(server.USAGE_FILE).st_mode), 0o600)
        # 统计写入失败不影响巡检保存与索引更新
        with mock.patch.object(server, "_usage_record_inspection", side_effect=RuntimeError("usage boom")):
            server._inspection_put_run(_make_inspection_run("run_hook_3", trigger="manual", ts=NOW))
        self.assertTrue(os.path.isfile(server._inspection_run_path("run_hook_3")))
        p2 = server._usage_stats_payload("today", now=NOW)
        self.assertEqual(p2["inspections"]["total"], 2)

    def test_inspection_hook_initializes_history_before_increment(self):
        self._use_real_collectors()
        index = {"runs": {"e1": [
            _inspection_meta("run_seed_1", "manual", ts=NOW),
            _inspection_meta("run_seed_2", "schedule", warn=1, ts=_at(D1)),
        ]}}
        with open(server.INSPECTION_FILE, "w", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False)
        server._inspection_put_run(_make_inspection_run("run_new_1", trigger="manual", bad=1, ts=NOW))
        p = server._usage_stats_payload("all", now=NOW)
        # 2 条历史 + 1 条新增；若先写索引再回填会得到 4
        self.assertEqual(p["inspections"]["total"], 3)
        self.assertEqual(p["inspections"]["manual"], 2)
        self.assertEqual(p["inspections"]["schedule"], 1)
        self.assertEqual(p["inspections"]["bad_runs"], 1)
        self.assertEqual(p["inspections"]["warn_runs"], 1)

    def test_probe_commit_run_counts_ok_fail_start_fail_and_resilience(self):
        task = _probe_task("task_hook_1", enabled=True)
        server._PROBE_STORE = {"version": 1, "tasks": [task], "runs": {"task_hook_1": []}}
        self.assertTrue(server._probe_commit_run("task_hook_1", _probe_rec(NOW, ok=True), save=True))
        self.assertTrue(server._probe_commit_run("task_hook_1", _probe_rec(NOW, ok=False, start_fail=True), save=True))
        self.assertTrue(server._probe_commit_run("task_hook_1", _probe_rec(NOW, ok=False, start_fail=False), save=True))
        self.assertEqual(len(server._PROBE_STORE["runs"]["task_hook_1"]), 3)
        self.assertTrue(os.path.isfile(server._PROBE_FILE))
        p = server._usage_stats_payload("today", now=NOW)
        self.assertEqual(p["probes"]["total"], 3)
        self.assertEqual(p["probes"]["ok"], 1)
        self.assertEqual(p["probes"]["start_fail"], 1)
        self.assertEqual(p["probes"]["exec"], 2)
        self.assertEqual(p["probes"]["fail"], 1)
        self.assertEqual(p["probes"]["availability"], 50.0)
        self.assertEqual(p["today"]["probes"], 3)
        self.assertEqual(p["probes"]["last_at"], NOW)
        # 未知任务 / 目标签名不符不记录
        self.assertFalse(server._probe_commit_run("no_such_task", _probe_rec(NOW, ok=True), save=True))
        self.assertFalse(server._probe_commit_run("task_hook_1", _probe_rec(NOW, ok=True),
                                                  save=True, sig="not-the-sig"))
        p2 = server._usage_stats_payload("today", now=NOW)
        self.assertEqual(p2["probes"]["total"], 3)
        # 统计写入失败不影响拨测记录追加
        with mock.patch.object(server, "_usage_record_probe", side_effect=RuntimeError("usage boom")):
            self.assertTrue(server._probe_commit_run("task_hook_1", _probe_rec(NOW, ok=True), save=True))
        self.assertEqual(len(server._PROBE_STORE["runs"]["task_hook_1"]), 4)
        p3 = server._usage_stats_payload("today", now=NOW)
        self.assertEqual(p3["probes"]["total"], 3)

    def test_probe_hook_initializes_history_before_increment(self):
        self._use_real_collectors()
        task = _probe_task("task_order_1")
        server._PROBE_STORE = {"version": 1, "tasks": [task], "runs": {"task_order_1": [
            _probe_rec(NOW, ok=True),
            _probe_rec(_at(D1), ok=False, start_fail=True),
        ]}}
        self.assertTrue(server._probe_commit_run("task_order_1", _probe_rec(NOW, ok=True), save=True))
        p = server._usage_stats_payload("all", now=NOW)
        # 2 条历史 + 1 条新增；若先追加再回填会得到 4
        self.assertEqual(p["probes"]["total"], 3)
        self.assertEqual(p["probes"]["ok"], 2)
        self.assertEqual(p["probes"]["start_fail"], 1)
        self.assertEqual(p["probes"]["exec"], 2)
        self.assertEqual(p["probes"]["availability"], 100.0)

    def test_probe_batch_save_false_and_cycle_done_flush(self):
        task = _probe_task("task_batch_1", enabled=True)
        server._PROBE_STORE = {"version": 1, "tasks": [task], "runs": {"task_batch_1": []}}
        self.assertTrue(server._probe_commit_run("task_batch_1", _probe_rec(NOW, ok=True), save=True))
        self.assertEqual(self._disk_usage()["totals"]["events"]["probe_total"], 1)
        self.assertFalse(server._usage_flush(), "非 dirty 时 flush 应为 no-op")
        sig = server._probe_target_sig(task)
        server._PROBE_CYCLES["task_batch_1"] = {"cycle": "cyc-1", "remaining": 2, "sig": sig}
        server._PROBE_RUNNING.add("task_batch_1")
        # 第 1 个 worker：save=False 仅累积内存并置 dirty
        self.assertTrue(server._probe_commit_run("task_batch_1", _probe_rec(NOW + 1, ok=True), save=False))
        self.assertTrue(server._USAGE_DIRTY)
        self.assertEqual(self._disk_usage()["totals"]["events"]["probe_total"], 1,
                         "save=False 时尚未落盘")
        self.assertEqual(server._USAGE_STORE["totals"]["events"]["probe_total"], 2)
        # 还有 worker 未完成：不 flush
        server._probe_cycle_done("task_batch_1", "cyc-1")
        self.assertTrue(server._USAGE_DIRTY)
        self.assertEqual(self._disk_usage()["totals"]["events"]["probe_total"], 1)
        # 最后一个 worker（启动失败）完成后统一 flush
        self.assertTrue(server._probe_commit_run(
            "task_batch_1", _probe_rec(NOW + 2, ok=False, start_fail=True), save=False))
        server._probe_cycle_done("task_batch_1", "cyc-1")
        self.assertFalse(server._USAGE_DIRTY)
        self.assertNotIn("task_batch_1", server._PROBE_CYCLES)
        self.assertNotIn("task_batch_1", server._PROBE_RUNNING)
        disk = self._disk_usage()
        self.assertEqual(disk["totals"]["events"]["probe_total"], 3)
        self.assertEqual(disk["totals"]["events"]["probe_ok"], 2)
        self.assertEqual(disk["totals"]["events"]["probe_start_fail"], 1)
        self.assertEqual(len(server._PROBE_STORE["runs"]["task_batch_1"]), 3)
        self.assertGreater(server._PROBE_STORE["tasks"][0]["last_run"], 0)
        p = server._usage_stats_payload("today", now=NOW)
        self.assertEqual(p["probes"]["total"], 3)
        self.assertEqual(p["probes"]["ok"], 2)
        self.assertEqual(p["probes"]["fail"], 0)
        self.assertEqual(p["probes"]["start_fail"], 1)
        self.assertEqual(p["probes"]["exec"], 2)
        self.assertEqual(p["probes"]["availability"], 100.0)
        self.assertFalse(server._usage_flush())

    def test_probe_cycle_done_ignores_stale_cycle(self):
        task = _probe_task("task_stale_1")
        server._PROBE_STORE = {"version": 1, "tasks": [task], "runs": {"task_stale_1": []}}
        self.assertTrue(server._probe_commit_run("task_stale_1", _probe_rec(NOW, ok=True), save=False))
        self.assertTrue(server._USAGE_DIRTY)
        server._PROBE_CYCLES["task_stale_1"] = {"cycle": "new-cycle", "remaining": 1, "sig": "x"}
        server._probe_cycle_done("task_stale_1", "old-cycle")
        self.assertTrue(server._USAGE_DIRTY)
        self.assertIn("task_stale_1", server._PROBE_CYCLES)
        # 正确 cycle 收尾后 flush
        server._probe_cycle_done("task_stale_1", "new-cycle")
        self.assertFalse(server._USAGE_DIRTY)
        self.assertEqual(self._disk_usage()["totals"]["events"]["probe_total"], 1)

    def test_usage_record_inspection_and_probe_invalid_inputs(self):
        self.assertFalse(server._usage_record_inspection(None))
        self.assertFalse(server._usage_record_inspection("bad"))
        self.assertFalse(server._usage_record_probe(None))
        self.assertFalse(server._usage_record_probe("bad"))
        # 空 run 也能按 manual 记录（generated_at 缺失时回退当前时间）
        self.assertTrue(server._usage_record_inspection({}))
        self.assertTrue(server._usage_record_probe({}))
        p = server._usage_stats_payload("all", now=NOW)
        self.assertEqual(p["inspections"]["total"], 1)
        self.assertEqual(p["inspections"]["manual"], 1)
        self.assertEqual(p["probes"]["total"], 1)
        self.assertEqual(p["probes"]["ok"], 0)
        self.assertEqual(p["probes"]["fail"], 1)
        self.assertEqual(p["probes"]["availability"], 0.0)


# =====================================================================
# 7. 响应结构 / 口径 / 边界
# =====================================================================
class UsagePayloadTests(_UsageCase):
    def setUp(self):
        super(UsagePayloadTests, self).setUp()
        server._PROBE_STORE = {
            "version": 1,
            "tasks": [_probe_task("t1", enabled=True), _probe_task("t2", enabled=True),
                      _probe_task("t3", enabled=False)],
            "runs": {},
        }

    def _payload_with_envs(self, store, key, n_envs=3):
        envs = [{"id": "e%d" % i, "name": "Env %d" % i} for i in range(n_envs)]
        with mock.patch.object(server, "STORE", {"active": "e0", "envs": envs}):
            return self._post(store, key)

    def test_full_payload_structure_and_numbers(self):
        store = _full_store()
        p = self._payload_with_envs(store, "all")
        self.assertIs(p["ok"], True)
        self.assertEqual(p["generated_at"], NOW)
        self.assertEqual(p["generated_at_ms"], NOW * 1000)
        self.assertEqual(p["range"], {"key": "all", "label": "全部", "start": None, "end": NOW,
                                      "from_date": "", "to_date": TODAY, "is_all": True})
        self.assertEqual(p["ranges"], [{"key": "today", "label": "今日"}, {"key": "7d", "label": "近 7 天"},
                                       {"key": "30d", "label": "近 30 天"}, {"key": "all", "label": "全部"}])
        self.assertEqual(p["scope"], {"label": "全部环境", "env_count": 3})
        self.assertEqual(p["tracking_since"], NOW - 7200)
        self.assertEqual(p["tracking_since_text"],
                         time.strftime("%Y-%m-%d %H:%M", time.localtime(NOW - 7200)))
        self.assertEqual(p["tracking_version"], "0.417")
        self.assertEqual(p["notes"], [
            "模块点击与邮件推送自 v0.417 起开始累计；巡检与拨测已导入平台现有历史记录并持续累计。",
            "模块点击量按进入功能页面的次数统计：首页卡片、标题功能菜单和直接访问均计入，刷新页面计 1 次。",
            "邮件推送量按成功发送的推送次数统计（一次发送给多个收件人计 1 次），收件人按人次统计；失败发送不计入。",
            "巡检次数按已保存的巡检记录统计（手动 / 定时）；拨测次数按任务 × 节点的执行记录统计（含启动失败）。",
            "统计范围为当前工作台全部已配置环境；「最近使用 / 最近推送」为累计最近时间，不受当前时间范围影响。",
        ])
        # KPI / 汇总口径
        self.assertEqual(p["totals"], {"module_clicks": 11, "mail_pushes": 6, "mail_recipients": 10,
                                       "inspections": 3, "probes": 10, "actions_total": 30})
        self.assertEqual(p["today"], {"module_clicks": 6, "mail_pushes": 1, "mail_recipients": 2,
                                      "inspections": 1, "probes": 3, "actions_total": 11})
        for block in ("totals", "today"):
            b = p[block]
            self.assertEqual(b["actions_total"],
                             b["module_clicks"] + b["mail_pushes"] + b["inspections"] + b["probes"])
        # 16 个模块固定顺序、占比、累计最近使用
        self.assertEqual(len(p["modules"]), 16)
        self.assertEqual([m["key"] for m in p["modules"]],
                         [k for k, _l, _g, _h in UsageModuleTests.EXPECTED_MODULES])
        self.assertEqual([m["label"] for m in p["modules"]],
                         [l for _k, l, _g, _h in UsageModuleTests.EXPECTED_MODULES])
        mods = {m["key"]: m for m in p["modules"]}
        self.assertEqual(mods["business-wall"]["clicks"], 3)
        self.assertEqual(mods["business-wall"]["share"], 27.3)
        self.assertEqual(mods["business-wall"]["last_at"], NOW)
        self.assertEqual(mods["dashboard"]["clicks"], 1)
        self.assertEqual(mods["dashboard"]["share"], 9.1)
        self.assertEqual(mods["probe"]["clicks"], 1)
        self.assertEqual(mods["probe"]["share"], 9.1)
        self.assertEqual(mods["npb-check"]["clicks"], 1)
        self.assertEqual(mods["npb-check"]["share"], 9.1)
        self.assertEqual(mods["npb-check"]["last_at"], _at(D7))
        self.assertEqual(mods["resource"]["share"], 9.1)
        self.assertEqual(mods["ops-key"]["share"], 9.1)
        self.assertEqual(mods["ops-key"]["last_at"], _at(D30))
        self.assertEqual(mods["changes"]["clicks"], 3)
        self.assertEqual(mods["changes"]["share"], 27.3)
        self.assertEqual(mods["ops-storage"]["clicks"], 0)
        self.assertEqual(mods["ops-storage"]["share"], 0.0)
        self.assertEqual(mods["ops-storage"]["last_at"], 0)
        for m in p["modules"]:
            self.assertEqual(set(m), {"key", "label", "group", "href", "clicks", "share", "last_at"})
        # 3 组固定顺序与占比
        self.assertEqual(p["module_groups"], [
            {"name": "业务观测", "clicks": 5, "share": 45.5},
            {"name": "运营观测", "clicks": 2, "share": 18.2},
            {"name": "运维工具", "clicks": 4, "share": 36.4},
        ])
        # 邮件三类明细
        self.assertEqual(p["mail"]["total"], 6)
        self.assertEqual(p["mail"]["recipients"], 10)
        self.assertEqual(p["mail"]["last_at"], NOW)
        self.assertEqual(p["mail"]["items"], [
            {"key": "report", "label": "报表推送", "count": 3, "recipients": 5,
             "schedule": 2, "manual": 1, "last_at": _at(D7)},
            {"key": "inspection", "label": "巡检结果推送", "count": 2, "recipients": 3,
             "auto": 1, "manual": 1, "last_at": _at(D1)},
            {"key": "test", "label": "SMTP 测试", "count": 1, "recipients": 2, "last_at": NOW},
        ])
        self.assertEqual(p["mail"]["total"],
                         sum(x["count"] for x in p["mail"]["items"]))
        self.assertEqual(p["mail"]["recipients"],
                         sum(x["recipients"] for x in p["mail"]["items"]))
        # 巡检明细
        self.assertEqual(p["inspections"], {"total": 3, "manual": 2, "schedule": 1,
                                            "bad_runs": 1, "warn_runs": 1, "last_at": NOW})
        # 拨测明细
        self.assertEqual(p["probes"], {"total": 10, "ok": 6, "fail": 2, "start_fail": 2,
                                       "exec": 8, "availability": 75.0,
                                       "tasks": 3, "enabled_tasks": 2, "last_at": NOW})
        self.assertEqual(p["probes"]["total"],
                         p["probes"]["ok"] + p["probes"]["fail"] + p["probes"]["start_fail"])
        self.assertEqual(p["probes"]["exec"], p["probes"]["total"] - p["probes"]["start_fail"])
        self.assertEqual(p["probes"]["fail"], p["probes"]["exec"] - p["probes"]["ok"])
        self.assertEqual(p["probes"]["availability"],
                         round(p["probes"]["ok"] * 100.0 / p["probes"]["exec"], 2))
        # 同一次响应里 today 段（不随范围变化）
        self.assertEqual(p["today"]["module_clicks"], 6)
        self.assertEqual(p["today"]["mail_pushes"], 1)
        self.assertEqual(p["today"]["mail_recipients"], 2)
        self.assertEqual(p["today"]["inspections"], 1)
        self.assertEqual(p["today"]["probes"], 3)
        self.assertEqual(p["today"]["actions_total"], 11)

    def test_range_specific_aggregates_and_cumulative_last(self):
        store = _full_store()
        p_today = self._payload_with_envs(store, "today")
        self.assertEqual(p_today["range"]["key"], "today")
        self.assertEqual(p_today["range"]["from_date"], TODAY)
        self.assertEqual(p_today["range"]["start"], int(server._usage_day_start(TODAY)))
        self.assertEqual(p_today["totals"]["module_clicks"], 6)
        self.assertEqual(p_today["totals"]["mail_pushes"], 1)
        self.assertEqual(p_today["totals"]["mail_recipients"], 2)
        self.assertEqual(p_today["totals"]["inspections"], 1)
        self.assertEqual(p_today["totals"]["probes"], 3)
        self.assertEqual(p_today["totals"]["actions_total"], 11)
        self.assertEqual(p_today["module_groups"], [
            {"name": "业务观测", "clicks": 3, "share": 50.0},
            {"name": "运营观测", "clicks": 0, "share": 0.0},
            {"name": "运维工具", "clicks": 3, "share": 50.0},
        ])
        mods_today = {m["key"]: m for m in p_today["modules"]}
        self.assertEqual(mods_today["business-wall"]["clicks"], 2)
        self.assertEqual(mods_today["business-wall"]["share"], 33.3)
        self.assertEqual(mods_today["changes"]["share"], 50.0)
        # 当前范围点击为 0 的模块，最近使用仍为累计值（不受范围影响）
        self.assertEqual(mods_today["npb-check"]["clicks"], 0)
        self.assertEqual(mods_today["npb-check"]["last_at"], _at(D7))
        # 今日邮件只计今日 test，但 last_at 仍为累计最近
        mail_today = {x["key"]: x for x in p_today["mail"]["items"]}
        self.assertEqual((mail_today["report"]["count"], mail_today["report"]["recipients"]), (0, 0))
        self.assertEqual((mail_today["inspection"]["count"], mail_today["inspection"]["recipients"]), (0, 0))
        self.assertEqual((mail_today["test"]["count"], mail_today["test"]["recipients"]), (1, 2))
        self.assertEqual(p_today["mail"]["total"], 1)
        self.assertEqual(p_today["mail"]["recipients"], 2)
        self.assertEqual(p_today["mail"]["last_at"], NOW)
        self.assertEqual(mail_today["report"]["last_at"], _at(D7))
        self.assertEqual(mail_today["inspection"]["last_at"], _at(D1))
        # 今日巡检：仅手动正常 1 次
        self.assertEqual(p_today["inspections"], {"total": 1, "manual": 1, "schedule": 0,
                                                  "bad_runs": 0, "warn_runs": 0, "last_at": NOW})
        # 今日拨测：3 次，ok 2 / fail 1 / start_fail 0
        self.assertEqual(p_today["probes"]["total"], 3)
        self.assertEqual(p_today["probes"]["ok"], 2)
        self.assertEqual(p_today["probes"]["fail"], 1)
        self.assertEqual(p_today["probes"]["start_fail"], 0)
        self.assertEqual(p_today["probes"]["exec"], 3)
        self.assertEqual(p_today["probes"]["availability"], 66.67)

        p7 = self._payload_with_envs(store, "7d")
        self.assertEqual(p7["range"]["from_date"], D6)
        self.assertEqual(p7["range"]["to_date"], TODAY)
        # 近 7 天 = D6..TODAY：D7（12-24）与 D30（12-01）、D29（12-02）均不在内
        self.assertEqual(p7["totals"], {"module_clicks": 8, "mail_pushes": 2, "mail_recipients": 3,
                                        "inspections": 1, "probes": 5, "actions_total": 16})
        self.assertEqual(p7["module_groups"], [
            {"name": "业务观测", "clicks": 5, "share": 62.5},
            {"name": "运营观测", "clicks": 0, "share": 0.0},
            {"name": "运维工具", "clicks": 3, "share": 37.5},
        ])
        mods7 = {m["key"]: m for m in p7["modules"]}
        self.assertEqual(mods7["npb-check"]["clicks"], 0)   # D7 不在近 7 天内
        self.assertEqual(mods7["probe"]["clicks"], 1)       # D6 在近 7 天内
        self.assertEqual(mods7["resource"]["clicks"], 0)
        mail7 = {x["key"]: x for x in p7["mail"]["items"]}
        # 报表手动推送在 D7（12-24）不在近 7 天内；巡检自动推送在 D29 也排除
        self.assertEqual((mail7["report"]["count"], mail7["report"]["manual"],
                          mail7["report"]["schedule"], mail7["report"]["recipients"]), (0, 0, 0, 0))
        self.assertEqual((mail7["inspection"]["count"], mail7["inspection"]["manual"],
                          mail7["inspection"]["auto"], mail7["inspection"]["recipients"]), (1, 1, 0, 1))
        self.assertEqual((mail7["test"]["count"], mail7["test"]["recipients"]), (1, 2))
        self.assertEqual((p7["mail"]["total"], p7["mail"]["recipients"]), (2, 3))
        self.assertEqual(p7["inspections"], {"total": 1, "manual": 1, "schedule": 0,
                                             "bad_runs": 0, "warn_runs": 0, "last_at": NOW})
        self.assertEqual(p7["probes"]["total"], 5)
        self.assertEqual(p7["probes"]["ok"], 3)
        self.assertEqual(p7["probes"]["fail"], 1)
        self.assertEqual(p7["probes"]["start_fail"], 1)
        self.assertEqual(p7["probes"]["exec"], 4)
        self.assertEqual(p7["probes"]["availability"], 75.0)
        # 任意范围响应都带回 today 段
        self.assertEqual(p7["today"]["actions_total"], 11)

        p30 = self._payload_with_envs(store, "30d")
        self.assertEqual(p30["range"]["from_date"], D29)
        # 近 30 天 = D29..TODAY：D30（12-01）是最早的 31 天前记录，仅在 all 中
        self.assertEqual(p30["totals"], {"module_clicks": 10, "mail_pushes": 4, "mail_recipients": 7,
                                         "inspections": 2, "probes": 8, "actions_total": 24})
        self.assertEqual(p30["module_groups"], [
            {"name": "业务观测", "clicks": 5, "share": 50.0},
            {"name": "运营观测", "clicks": 2, "share": 20.0},
            {"name": "运维工具", "clicks": 3, "share": 30.0},
        ])
        mods30 = {m["key"]: m for m in p30["modules"]}
        self.assertEqual(mods30["resource"]["clicks"], 1)   # D29 在近 30 天内
        self.assertEqual(mods30["ops-key"]["clicks"], 0)    # D30 不在近 30 天内
        mail30 = {x["key"]: x for x in p30["mail"]["items"]}
        self.assertEqual((mail30["report"]["count"], mail30["report"]["manual"],
                          mail30["report"]["schedule"], mail30["report"]["recipients"]), (1, 1, 0, 2))
        self.assertEqual((mail30["inspection"]["count"], mail30["inspection"]["manual"],
                          mail30["inspection"]["auto"], mail30["inspection"]["recipients"]), (2, 1, 1, 3))
        self.assertEqual((p30["mail"]["total"], p30["mail"]["recipients"]), (4, 7))
        self.assertEqual(p30["inspections"], {"total": 2, "manual": 2, "schedule": 0,
                                              "bad_runs": 1, "warn_runs": 0, "last_at": NOW})
        self.assertEqual(p30["probes"]["total"], 8)
        self.assertEqual(p30["probes"]["ok"], 5)
        self.assertEqual(p30["probes"]["fail"], 2)
        self.assertEqual(p30["probes"]["start_fail"], 1)
        self.assertEqual(p30["probes"]["exec"], 7)
        self.assertEqual(p30["probes"]["availability"], 71.43)
        self.assertEqual(p30["today"]["actions_total"], 11)

    def test_empty_store_zero_values_and_no_division_by_zero(self):
        store = _blank_store()
        p = self._payload_with_envs(store, "all", n_envs=0)
        self.assertEqual(p["scope"], {"label": "全部环境", "env_count": 0})
        self.assertEqual(p["totals"], {"module_clicks": 0, "mail_pushes": 0, "mail_recipients": 0,
                                       "inspections": 0, "probes": 0, "actions_total": 0})
        self.assertEqual(p["today"], {"module_clicks": 0, "mail_pushes": 0, "mail_recipients": 0,
                                      "inspections": 0, "probes": 0, "actions_total": 0})
        self.assertEqual(len(p["modules"]), 16)
        for m in p["modules"]:
            self.assertEqual(m["clicks"], 0)
            self.assertEqual(m["share"], 0.0)
            self.assertEqual(m["last_at"], 0)
        self.assertEqual([g["clicks"] for g in p["module_groups"]], [0, 0, 0])
        self.assertEqual([g["share"] for g in p["module_groups"]], [0.0, 0.0, 0.0])
        self.assertEqual(p["mail"]["total"], 0)
        self.assertEqual(p["mail"]["recipients"], 0)
        self.assertEqual(p["mail"]["last_at"], 0)
        for item in p["mail"]["items"]:
            self.assertEqual(item["count"], 0)
            self.assertEqual(item["recipients"], 0)
            self.assertEqual(item["last_at"], 0)
        self.assertEqual(p["inspections"], {"total": 0, "manual": 0, "schedule": 0,
                                            "bad_runs": 0, "warn_runs": 0, "last_at": 0})
        self.assertEqual(p["probes"], {"total": 0, "ok": 0, "fail": 0, "start_fail": 0,
                                       "exec": 0, "availability": None,
                                       "tasks": 3, "enabled_tasks": 2, "last_at": 0})
        self.assertEqual(len(p["notes"]), 5)
        self.assertEqual(p["tracking_version"], "0.417")
        self.assertEqual(p["tracking_since"], NOW - 7200)

    def test_tracking_version_uses_start_version_and_notes_match(self):
        store = _blank_store(start_version="0.417")
        with mock.patch.object(server, "_app_version", return_value="9.9.9"):
            p = self._post(store, "all")
        self.assertEqual(p["tracking_version"], "0.417")
        self.assertIn("v0.417", p["notes"][0])
        self.assertNotIn("v9.9.9", p["notes"][0])
        # start_version 缺失时回退当前 VERSION（这里 mock 为 0.417）
        store2 = _blank_store(start_version="")
        with mock.patch.object(server, "_app_version", return_value="0.417"):
            p2 = self._post(store2, "all")
        self.assertEqual(p2["tracking_version"], "0.417")
        self.assertIn("v0.417", p2["notes"][0])

    def test_probe_math_clamps_and_exec_zero(self):
        # start_fail 大于 total：exec=0、availability=null
        store = _blank_store()
        _bump(store, "events", "probe_total", 2, NOW)
        _bump(store, "events", "probe_start_fail", 5, NOW)
        _bump(store, "events", "probe_ok", 7, NOW)
        p = self._post(store, "all")
        self.assertEqual(p["probes"]["total"], 2)
        self.assertEqual(p["probes"]["start_fail"], 2)
        self.assertEqual(p["probes"]["exec"], 0)
        self.assertEqual(p["probes"]["ok"], 0)
        self.assertEqual(p["probes"]["fail"], 0)
        self.assertIsNone(p["probes"]["availability"])
        # ok 大于 exec：按 exec 截断，可用率 100.0
        store2 = _blank_store()
        _bump(store2, "events", "probe_total", 4, NOW)
        _bump(store2, "events", "probe_ok", 5, NOW)
        p2 = self._post(store2, "all")
        self.assertEqual(p2["probes"]["ok"], 4)
        self.assertEqual(p2["probes"]["fail"], 0)
        self.assertEqual(p2["probes"]["availability"], 100.0)
        # 仅 start_fail 记录时 exec=0
        store3 = _blank_store()
        _bump(store3, "events", "probe_total", 3, NOW)
        _bump(store3, "events", "probe_start_fail", 3, NOW)
        p3 = self._post(store3, "all")
        self.assertEqual(p3["probes"]["exec"], 0)
        self.assertIsNone(p3["probes"]["availability"])
        self.assertEqual(p3["probes"]["total"], 3)
        self.assertEqual(p3["probes"]["fail"], 0)

    def test_module_share_rounding_examples(self):
        store = _blank_store()
        _bump(store, "modules", "business-wall", 2, NOW)
        _bump(store, "modules", "dashboard", 1, NOW)
        p = self._post(store, "all")
        mods = {m["key"]: m for m in p["modules"]}
        self.assertEqual(mods["business-wall"]["share"], 66.7)
        self.assertEqual(mods["dashboard"]["share"], 33.3)
        self.assertEqual(p["module_groups"], [
            {"name": "业务观测", "clicks": 3, "share": 100.0},
            {"name": "运营观测", "clicks": 0, "share": 0.0},
            {"name": "运维工具", "clicks": 0, "share": 0.0},
        ])


# =====================================================================
# 8. HTTP API：登录守卫 / 16 模块点击 / 范围 / 坏 range / 损坏恢复
# =====================================================================
class UsageAPITests(_UsageCase):
    @classmethod
    def setUpClass(cls):
        cls._saved_sessions = dict(server._AUTH_SESSIONS)
        cls.httpd = server._build_http_server(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.httpd.shutdown()
            cls.httpd.server_close()
        except Exception:
            pass
        server._AUTH_SESSIONS.clear()
        server._AUTH_SESSIONS.update(cls._saved_sessions)

    def setUp(self):
        super(UsageAPITests, self).setUp()
        server._LOGIN_FAILS.clear()
        server._VISITORS.clear()

    def _req(self, method, path, body=None, headers=None, cookie=None, timeout=8):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        h = dict(headers or {})
        if cookie:
            h["Cookie"] = cookie
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            h.setdefault("Content-Type", "application/json")
        try:
            conn.request(method, path, body=data, headers=h)
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, dict(resp.getheaders()), raw
        finally:
            conn.close()

    def _login(self):
        auth = server._auth_cfg()
        code, hdrs, raw = self._req(
            "POST", "/api/login",
            {"username": auth.get("username") or "admin", "password": auth.get("password") or ""},
            headers={"X-Forwarded-For": "203.0.113.77"})
        self.assertEqual(code, 200, raw[:200])
        set_cookie = hdrs.get("Set-Cookie") or ""
        self.assertIn("df_session=", set_cookie)
        return set_cookie.split(";", 1)[0]

    def _json(self, path, cookie=None):
        code, hdrs, raw = self._req("GET", path, cookie=cookie)
        return code, hdrs, json.loads(raw.decode("utf-8"))

    def test_usage_stats_requires_login_401(self):
        for path in ("/api/usage-stats", "/api/usage-stats?range=7d",
                     "/api/usage-stats?range=bogus"):
            with self.subTest(path=path):
                code, hdrs, raw = self._req("GET", path)
                self.assertEqual(code, 401)
                body = json.loads(raw.decode("utf-8"))
                self.assertTrue(body.get("login"))
                self.assertIn("未登录", body.get("error", ""))
        # 登录后同路径 200
        cookie = self._login()
        code, _hdrs, data = self._json("/api/usage-stats", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])

    def test_module_clicks_only_16_authed_pages(self):
        # 未登录访问模块页：静态资源放行，但不得计点击
        code, _hdrs, _raw = self._req("GET", "/static/dashboard.html")
        self.assertEqual(code, 200)
        code, _hdrs, _raw = self._req("GET", "/static/resource.html")
        self.assertEqual(code, 200)
        cookie = self._login()
        code, _hdrs, data = self._json("/api/usage-stats", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(data["totals"]["module_clicks"], 0)
        self.assertEqual(data["today"]["module_clicks"], 0)
        # 登录后访问 16 个模块页各 1 次
        for key, label, group, href in UsageModuleTests.EXPECTED_MODULES:
            page = href.lstrip("/")
            code, _hdrs, raw = self._req("GET", "/static/" + page, cookie=cookie)
            self.assertEqual(code, 200, page)
            self.assertIn("text/html", _hdrs.get("Content-Type", ""), page)
        # 刷新同一模块再计 1 次
        code, _hdrs, _raw = self._req("GET", "/static/dashboard.html", cookie=cookie)
        self.assertEqual(code, 200)
        # 非映射页面 / 静态资源 / 首页 / 介绍页 / 服务墙 / 旧运维工具页均不计
        for path in ("/", "/index.html", "/static/index.html", "/static/landing.html",
                     "/static/service-wall.html", "/static/ops-tools.html",
                     "/static/help-content.html", "/static/usage-stats.js",
                     "/static/style.css"):
            code, _hdrs, _raw = self._req("GET", path, cookie=cookie)
            self.assertIn(code, (200, 302), path)
        code, _hdrs, p = self._json("/api/usage-stats?range=today", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(p["range"]["key"], "today")
        self.assertEqual(p["totals"]["module_clicks"], 17)
        self.assertEqual(p["today"]["module_clicks"], 17)
        mods = {m["key"]: m["clicks"] for m in p["modules"]}
        expected = {k: 1 for k, _l, _g, _h in UsageModuleTests.EXPECTED_MODULES}
        expected["dashboard"] = 2
        self.assertEqual(mods, expected)
        self.assertEqual(sum(g["clicks"] for g in p["module_groups"]), 17)
        self.assertEqual(len(p["modules"]), 16)

    def test_ranges_via_api_and_bad_range_fallback(self):
        cookie = self._login()
        # 先写入多天数据：今天 1 次点击、D6 1 次、D7 1 次；拨测同样
        store = _blank_store()
        _bump(store, "modules", "business-wall", 1, NOW, "module_last", "business-wall")
        _bump(store, "modules", "business-wall", 1, _at(D6), "module_last", "business-wall")
        _bump(store, "modules", "business-wall", 1, _at(D7), "module_last", "business-wall")
        for ts in (NOW, _at(D6), _at(D7)):
            _bump(store, "events", "probe_total", 1, ts, "event_last", "probe")
            _bump(store, "events", "probe_ok", 1, ts)
        self._seed_usage(store)
        server._USAGE_STORE = None
        server._USAGE_DIRTY = False
        expected = {"today": 1, "7d": 2, "30d": 3, "all": 3}
        for key, n in expected.items():
            with self.subTest(range=key):
                code, _hdrs, p = self._json("/api/usage-stats?range=" + key, cookie=cookie)
                self.assertEqual(code, 200)
                self.assertEqual(p["range"]["key"], key)
                self.assertEqual(p["totals"]["module_clicks"], n)
                self.assertEqual(p["totals"]["probes"], n)
                self.assertEqual(p["today"]["module_clicks"], 1)
        # all 的 range 结构
        code, _hdrs, p_all = self._json("/api/usage-stats?range=all", cookie=cookie)
        self.assertIsNone(p_all["range"]["start"])
        self.assertEqual(p_all["range"]["from_date"], "")
        self.assertTrue(p_all["range"]["is_all"])
        # 缺省 / 非法 range 回退 today
        for path in ("/api/usage-stats", "/api/usage-stats?range=",
                     "/api/usage-stats?range=bogus", "/api/usage-stats?range=999d"):
            with self.subTest(path=path):
                code, _hdrs, p = self._json(path, cookie=cookie)
                self.assertEqual(code, 200)
                self.assertEqual(p["range"]["key"], "today")
                self.assertEqual(p["totals"]["module_clicks"], 1)
                self.assertEqual(p["totals"]["probes"], 1)
        # 大小写容错
        code, _hdrs, p7 = self._json("/api/usage-stats?range=7D", cookie=cookie)
        self.assertEqual(p7["range"]["key"], "7d")
        self.assertEqual(p7["totals"]["module_clicks"], 2)

    def test_usage_file_0600_and_corrupt_recovery_via_api(self):
        cookie = self._login()
        code, _hdrs, _raw = self._req("GET", "/static/dashboard.html", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertTrue(os.path.isfile(server.USAGE_FILE))
        self.assertEqual(stat.S_IMODE(os.stat(server.USAGE_FILE).st_mode), 0o600)
        disk = self._disk_usage()
        self.assertEqual(disk["days"][TODAY]["modules"]["dashboard"], 1)
        # 破坏文件后接口仍返回 200，按空数据重新初始化并回填
        with open(server.USAGE_FILE, "w", encoding="utf-8") as f:
            f.write("{broken")
        server._USAGE_STORE = None
        server._USAGE_DIRTY = False
        code, _hdrs, p = self._json("/api/usage-stats?range=all", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertTrue(p["ok"])
        self.assertEqual(len(p["modules"]), 16)
        self.assertEqual(p["totals"]["module_clicks"], 0)
        self.assertEqual(p["totals"]["actions_total"], 0)
        self.assertIsNone(p["probes"]["availability"])
        self.assertTrue(os.path.isfile(server.USAGE_FILE))
        self.assertEqual(stat.S_IMODE(os.stat(server.USAGE_FILE).st_mode), 0o600)
        self.assertTrue(self._disk_usage()["backfilled"]["probe"])
        self.assertEqual(self._disk_usage()["backfilled"]["inspection"], True)


# =====================================================================
# 9. 首页 UI / 脚本 / CSS 静态断言
# =====================================================================
class UsageUIStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = _read("index.html", STATIC_DIR)
        cls.js = _read("usage-stats.js", STATIC_DIR)
        cls.css = _read("style.css", STATIC_DIR)

    def test_home_usage_entry_right_of_home_online(self):
        html = self.html
        self.assertIn('class="home-stats"', html)
        self.assertIn('id="homeOnline"', html)
        self.assertIn('id="homeUsage"', html)
        self.assertEqual(html.count('id="homeUsage"'), 1, "#homeUsage 入口应唯一")
        foot = html[html.index('class="home-stats"'):]
        stats_end = foot.index("</div>", foot.index('id="homeUsage"'))
        stats_block = foot[:stats_end]
        self.assertIn('id="homeOnline"', stats_block)
        self.assertIn('id="homeUsage"', stats_block)
        self.assertLess(stats_block.index('id="homeOnline"'), stats_block.index('id="homeUsage"'),
                        "#homeUsage 应位于 #homeOnline 右侧")
        btn = re.search(r"<button[^>]*id=\"homeUsage\"[^>]*>(.*?)</button>", html, re.S)
        self.assertIsNotNone(btn, "#homeUsage 应为 button")
        attrs = html[btn.start():html.index(">", btn.start()) + 1]
        for needle in ('type="button"', 'class="home-stat home-usage"', 'aria-haspopup="dialog"',
                       'aria-controls="usageModal"', 'aria-expanded="false"',
                       'title="查看当前平台使用统计：各模块点击量、邮件推送量、巡检次数、拨测次数等，可按今日 / 近 7 天 / 近 30 天 / 全部查看"',
                       'aria-label="当前平台使用统计，点击查看详情"'):
            self.assertIn(needle, attrs, needle)
        # 0.419 起入口只显示文案；不再包含数字 / <b> / 旧数据属性 / 「今日总动作数」标题
        self.assertNotRegex(btn.group(0), r"<b[\s>]", "入口内不应再有 <b> 数字节点")
        for gone in ("js-usage-total", "data-today-actions", "今日总动作", "页脚数字"):
            self.assertNotIn(gone, btn.group(0), "入口不应含 %s" % gone)
        inner = btn.group(1).strip()
        self.assertEqual(inner, "<span>当前平台使用统计</span>",
                         "#homeUsage 内应只有文案 <span>当前平台使用统计</span>，不带数字前缀")
        self.assertNotRegex(inner, r"\d", "入口文案内不应出现数字")
        self.assertEqual(html.count('class="home-stat"') + html.count('class="home-stat '), 4,
                         "首页页脚 home-stat 应为 4 项（含 #homeUsage）")

    def test_usage_modal_dom_complete(self):
        html = self.html
        self.assertIn('id="usageModal"', html)
        self.assertIn('class="modal-mask usage-mask"', html)
        modal = re.search(r'<div class="modal usage-modal"[^>]*>', html)
        self.assertIsNotNone(modal, "弹窗应为 .modal.usage-modal（沿用 help.js inner-dialog 模式）")
        attrs = modal.group(0)
        for needle in ('role="dialog"', 'aria-modal="true"', 'aria-labelledby="usageTitle"',
                       'aria-describedby="usageSub"', 'tabindex="-1"'):
            self.assertIn(needle, attrs, needle)
        for needle in ('id="usageTitle"', 'id="usageSub"', 'id="usageClose"', 'id="usageCloseBtn"',
                       'id="usageRanges"', 'id="usageRefresh"', 'id="usageStatus"',
                       'id="usageMetaRange"', 'id="usageMetaScope"', 'id="usageMetaSince"',
                       'id="usageMetaUpdated"', 'id="usageKpiModules"', 'id="usageKpiMail"',
                       'id="usageKpiInspect"', 'id="usageKpiProbes"', 'id="usageKpiModulesSub"',
                       'id="usageKpiMailSub"', 'id="usageKpiInspectSub"', 'id="usageKpiProbesSub"',
                       'id="usageModules"', 'id="usageMail"', 'id="usageInspect"',
                       'id="usageProbes"', 'id="usageNotes"', 'id="usageLoading"',
                       'id="usageError"', 'id="usageErrorText"', 'id="usageRetry"',
                       'id="usageEmpty"', 'id="usageBody"'):
            self.assertIn(needle, html, needle)
        self.assertIn('role="tablist"', html)
        self.assertIn('role="tabpanel"', html)
        for key, rid in (("today", "usageRangeToday"), ("7d", "usageRange7d"),
                         ("30d", "usageRange30d"), ("all", "usageRangeAll")):
            self.assertIn('data-range="%s"' % key, html)
            self.assertIn('id="%s"' % rid, html)
        self.assertIn('role="tab"', html)
        self.assertIn('aria-selected="true"', html)
        self.assertIn('aria-live="polite"', html)
        self.assertIn('role="alert"', html)
        self.assertIn("当前平台使用统计", html[html.index('id="usageModal"'):])
        # 0.419 起弹窗不再解释「页脚数字」；入口只显示文案，数据仅在打开 / 切换 / 刷新时获取
        sub = re.search(r'<p class="usage-sub" id="usageSub">(.*?)</p>', html, re.S)
        self.assertIsNotNone(sub, "弹窗应有 #usageSub 说明")
        sub_text = sub.group(1)
        self.assertIn("当前工作台全部已配置环境的模块点击、邮件推送、巡检与拨测情况", sub_text)
        self.assertIn("可按今日 / 近 7 天 / 近 30 天 / 全部查看", sub_text)
        for gone in ("页脚数字", "今日总动作数", "今日总动作"):
            self.assertNotIn(gone, sub_text, "#usageSub 不应再含 %s" % gone)
        foot_tip = re.search(r'<span class="usage-foot-tip">(.*?)</span>', html, re.S)
        self.assertIsNotNone(foot_tip, "弹窗应有 .usage-foot-tip 提示")
        self.assertIn("统计范围为当前工作台全部已配置环境；数据在每次打开或刷新时重新获取。",
                      foot_tip.group(1))
        for gone in ("页脚数字", "今日总动作数", "页脚", "同步最新值"):
            self.assertNotIn(gone, foot_tip.group(1), ".usage-foot-tip 不应再含 %s" % gone)
        self.assertNotIn("页脚数字", html)
        self.assertNotIn("今日总动作数", html)

    def test_script_referenced_without_external_cdn(self):
        html = self.html
        self.assertIn('<script src="/static/usage-stats.js"></script>', html)
        self.assertNotRegex(html, r'<script[^>]+src=["\']https?://')
        self.assertNotRegex(html, r'<link[^>]+href=["\']https?://')
        # 仅站内 GitHub 仓库链接（非 CDN 资源）；不允许外部 JS/CSS
        self.assertNotIn("cdn.", html.lower())
        self.assertNotRegex(self.js, r"https?://")
        self.assertNotIn("eval(", self.js)
        self.assertNotIn("document.write", self.js)

    def test_usage_stats_js_contract(self):
        js = self.js
        self.assertIn("/api/usage-stats", js)
        self.assertIn("/api/usage-stats?range=", js)
        self.assertRegex(js, r'RANGE_KEYS\s*=\s*\["today",\s*"7d",\s*"30d",\s*"all"\]')
        for key in ("today", "7d", "30d", "all"):
            self.assertIn('"%s"' % key, js)
            self.assertIn("data-range", self.html)
        # 0.419 起删除页脚数字逻辑：首页不再预请求、不再回写页脚数字
        for gone in ("js-usage-total", "todayActions", "loadFooter", "setFooterTotal",
                     "markFooterFailed", "updateFooter", "data-today-actions",
                     "footerSeqApplied", "页脚数字", "今日总动作数"):
            self.assertNotIn(gone, js, "usage-stats.js 不应再含 %s" % gone)
        self.assertIn("usageModal", js)
        self.assertIn("Escape", js)
        self.assertIn("closeUsage", js)
        self.assertIn("requestUsage", js)
        self.assertIn("aria-expanded", js)
        self.assertIn('setAttribute("aria-expanded", "true")', js)
        self.assertIn('setAttribute("aria-expanded", "false")', js)
        self.assertIn("state.lastFocus", js)
        self.assertIn("focusEl(target)", js)
        # 关闭弹窗仍丢弃在途弹窗响应；弹窗内仍用 today 做「今日 N」对比
        self.assertIn("state.seq += 1", js)
        self.assertIn("todaySuffix", js)
        self.assertIn("data.today", js)
        # 关闭方式：× / 关闭按钮 / 遮罩点击 / Esc
        self.assertIn("els.close.addEventListener", js)
        self.assertIn("els.closeBtn.addEventListener", js)
        self.assertIn('els.modal.addEventListener("click"', js)
        self.assertIn("e.target === els.modal", js)
        # 加载中 / 失败重试 / 空态 / 刷新
        self.assertIn("loadRange(state.range)", js)
        self.assertIn("usageRetry", self.html)
        self.assertIn("usageEmpty", js)
        self.assertIn("is-loading", js)
        # 范围切换时以服务端返回的 range.key 为准（坏 range 回退 today）
        self.assertIn("range.key", js)

    def test_usage_stats_js_no_initial_prefetch(self):
        """0.419：首页加载不预请求 /api/usage-stats；只有打开弹窗 / 切换范围 / 刷新 / 重试才请求。

        首屏实际请求次数（0 次）与点开弹窗后 1 次由隔离服务 + Playwright 验收覆盖；
        这里做静态结构约束，防止 init 或顶层代码重新引入预加载。
        """
        js = self.js
        init_start = js.index("function init()")
        init_end = js.index("if (document.readyState", init_start)
        init_src = js[init_start:init_end]
        for gone in ("requestUsage", "loadRange", "loadFooter", "fetch("):
            self.assertNotIn(gone, init_src, "init() 不应调用 %s（首页加载不预请求）" % gone)
        # requestUsage 只应有函数定义与 loadRange 内一处调用；不存在硬编码首屏 today 预加载
        self.assertEqual(js.count("requestUsage("), 2,
                         "requestUsage 应只有定义 + loadRange 内一处调用（首页加载不请求）")
        self.assertIn("const req = requestUsage(rangeKey);", js)
        self.assertNotIn('requestUsage("today")', js)
        self.assertNotIn("requestUsage('today')", js)
        # 首次请求只发生在打开弹窗时：openUsage 内 loadRange("today")，且全文件仅此一处
        self.assertEqual(js.count('loadRange("today")'), 1)
        open_start = js.index("function openUsage()")
        open_end = js.index("function closeUsage()", open_start)
        self.assertIn('loadRange("today")', js[open_start:open_end])
        self.assertNotIn("loadRange(", js[:js.index("function loadRange(")])

    def test_style_css_usage_namespace_and_responsive(self):
        css = self.css
        for needle in (".usage-mask", ".modal.usage-modal", ".usage-grid", ".usage-kpis",
                       ".usage-kpi", ".usage-mod", ".usage-mod-bar", ".usage-mail-item",
                       ".usage-kv", ".usage-notes", ".usage-close", ".usage-ranges",
                       ".usage-loading", ".usage-error", ".usage-empty", ".usage-foot",
                       "#homeUsage"):
            self.assertIn(needle, css, needle)
        # 600px 媒体查询存在（首页 / 弹窗在 600px 下不横向溢出由 Playwright 验收）
        self.assertRegex(css, r"@media \(max-width: 600px\)")
        # ≤760px 桌面双列切单列
        idx = css.rfind("@media (max-width: 760px)")
        self.assertGreater(idx, 0)
        narrow = css[idx:idx + 700]
        self.assertIn(".usage-grid", narrow)
        self.assertIn("grid-template-columns: minmax(0, 1fr)", narrow)
        # 桌面双列
        self.assertRegex(css, r"\.usage-grid\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1\.18fr\)\s+minmax\(0,\s*1fr\)")
        # 暗 / 浅色主题沿用现有 CSS 变量，不写死主题色
        self.assertIn("var(--panel)", css[css.index("/* ---------------- 当前平台使用统计"):])
        self.assertIn("var(--text)", css[css.index("/* ---------------- 当前平台使用统计"):])
        # 0.419 起入口只样式化文案 span，不再有 .js-usage-total / <b> 数字选择器
        self.assertNotIn(".js-usage-total", css)
        self.assertNotRegex(css, r"#homeUsage[^{}]*\bb\b",
                            "CSS 不应再为入口数字 / <b> 写样式（0.419 起仅样式化 #homeUsage > span）")
        self.assertRegex(css, r"#homeUsage\s*>\s*span\s*\{")

    def test_ops_tools_static_expects_four_home_stats(self):
        src = _read("test_ops_tools_static.py", TESTS_DIR)
        self.assertIn("home-stat", src)
        self.assertIn("self.assertEqual(html.count('class=\"home-stat\"') + html.count('class=\"home-stat '), 4)", src)


if __name__ == "__main__":
    unittest.main()
