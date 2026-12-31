"""巡检结果邮件推送：配置 / 收件人 / SMTP 发送 / 自动推送过滤 / UI 静态断言。"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock
import smtplib

import server


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run(state="bad", counts=None):
    counts = counts or {"ok": 0, "warn": 0, "bad": 1, "manual": 0, "na": 0, "unknown": 0}
    return {
        "id": "run_test_1", "env_id": "e1", "env_name": "Demo Env",
        "generated_at": 1798676026228, "version": "0.416",
        "trigger": "manual", "minutes": 60,
        "window": {"start": 1798676026000, "end": 1798676026228},
        "checks": [{"kind": "系统", "name": "磁盘使用率", "state": state,
                    "detail": "磁盘使用率 ≥90%。", "action": "清理磁盘。",
                    "method": "api"}],
        "summary": {"total": 1, "counts": counts,
                    "conclusion": {"level": "bad" if counts.get("bad") else "ok",
                                   "text": "发现异常" if counts.get("bad") else "巡检通过"}},
        "server": {"enabled": False},
        "check_results": {},
    }


class _FakeSMTP:
    instances = []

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
        self.sent.append(msg)

    def quit(self):
        self.quit_called = True


class InspectionMailConfigTests(unittest.TestCase):
    def setUp(self):
        self._old_mail = json.loads(json.dumps(server.SETTINGS.get("inspection_mail") or {}))
        self._old_push = json.loads(json.dumps(server.SETTINGS.get("alert_push") or {}))
        server.SETTINGS["inspection_mail"] = {}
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
        self._save_patch = mock.patch.object(server, "save_settings")
        self._save_patch.start()

    def tearDown(self):
        self._save_patch.stop()
        server.SETTINGS["inspection_mail"] = self._old_mail
        server.SETTINGS["alert_push"] = self._old_push

    def test_save_public_and_targets(self):
        out = server._inspection_mail_save({
            "enabled": True, "only_issue": True,
            "recipient_mode": "selected", "recipient_ids": ["r1", "r2", "r3", "nope"]})
        self.assertTrue(out["enabled"])
        self.assertTrue(out["only_issue"])
        self.assertEqual(out["recipient_mode"], "selected")
        self.assertEqual(out["recipient_ids"], ["r1", "r2"])
        pub = server._inspection_mail_public()
        self.assertTrue(pub["smtp"]["configured"])
        self.assertEqual(pub["smtp"]["from"], "sender@example.com")
        self.assertEqual([x["id"] for x in pub["recipients"]], ["r1", "r2", "r3"])
        cfg = server._inspection_mail_state()
        self.assertEqual([x["id"] for x in server._inspection_mail_targets(cfg)], ["r1", "r2"])
        # all 模式只发启用接收人
        server._inspection_mail_save({"recipient_mode": "all"})
        cfg = server._inspection_mail_state()
        self.assertEqual([x["id"] for x in server._inspection_mail_targets(cfg)], ["r1", "r2"])

    def test_validation_and_legacy_modes(self):
        with self.assertRaises(server.ApiError) as cm:
            server._inspection_mail_save({"enabled": True, "recipient_mode": "selected",
                                          "recipient_ids": []})
        self.assertIn("请至少选择一个接收人", str(cm.exception))
        # 关闭时允许 selected 空收件人
        out = server._inspection_mail_save({"enabled": False, "recipient_mode": "selected",
                                            "recipient_ids": []})
        self.assertFalse(out["enabled"])
        with self.assertRaises(server.ApiError):
            server._inspection_mail_save({"recipient_mode": "bogus"})
        with self.assertRaises(server.ApiError):
            server._inspection_mail_save({"recipient_ids": "not-a-list"})
        # 旧客户端：未传 recipient_mode，ids 非空 = selected，空 = all
        out = server._inspection_mail_save({"enabled": True, "recipient_ids": ["r1"]})
        self.assertEqual(out["recipient_mode"], "selected")
        out = server._inspection_mail_save({"enabled": True, "recipient_ids": []})
        self.assertEqual(out["recipient_mode"], "all")


class InspectionMailSendTests(unittest.TestCase):
    def setUp(self):
        self._old_mail = json.loads(json.dumps(server.SETTINGS.get("inspection_mail") or {}))
        self._old_push = json.loads(json.dumps(server.SETTINGS.get("alert_push") or {}))
        # 隔离 usage_stats.json，避免定向运行测试时写入生产 DATA_DIR / 读取生产巡检与拨测历史。
        self._tmpdir = tempfile.mkdtemp(prefix="df-inspection-mail-test-")
        self._old_usage_file = server.USAGE_FILE
        self._old_usage_store = server._USAGE_STORE
        self._old_usage_dirty = server._USAGE_DIRTY
        server.USAGE_FILE = os.path.join(self._tmpdir, "usage_stats.json")
        server._USAGE_STORE = None
        server._USAGE_DIRTY = False
        self._usage_collect_patch = mock.patch.object(
            server, "_usage_collect_probe_history", return_value=[])
        self._usage_collect_patch.start()
        self._usage_collect_insp_patch = mock.patch.object(
            server, "_usage_collect_inspection_history", return_value=[])
        self._usage_collect_insp_patch.start()
        server.SETTINGS["inspection_mail"] = {}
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
        self._save_patch = mock.patch.object(server, "save_settings")
        self._save_patch.start()
        _FakeSMTP.instances = []

    def tearDown(self):
        self._usage_collect_patch.stop()
        self._usage_collect_insp_patch.stop()
        server.USAGE_FILE = self._old_usage_file
        server._USAGE_STORE = self._old_usage_store
        server._USAGE_DIRTY = self._old_usage_dirty
        shutil.rmtree(self._tmpdir, ignore_errors=True)
        self._save_patch.stop()
        server.SETTINGS["inspection_mail"] = self._old_mail
        server.SETTINGS["alert_push"] = self._old_push

    def test_send_latest_run_attaches_html_report(self):
        server._inspection_mail_save({"enabled": True, "recipient_mode": "all"})
        with mock.patch.object(server, "find_env", return_value={"id": "e1", "name": "Demo Env"}), \
                mock.patch.object(server, "_inspection_get_run", return_value=_run()), \
                mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP):
            msg = server._inspection_mail_send_latest("e1")
        self.assertIn("已发送至", msg)
        self.assertEqual(len(_FakeSMTP.instances), 1)
        srv = _FakeSMTP.instances[0]
        self.assertEqual(srv.logged_in, ("u@example.com", "pw"))
        self.assertEqual(len(srv.sent), 1)
        mail = srv.sent[0]
        self.assertIn("Demo Env", mail["Subject"])
        self.assertIn("异常 1", mail["Subject"])
        self.assertIn("alice@example.com", mail["To"])
        self.assertIn("bob@example.com", mail["To"])
        self.assertNotIn("off@example.com", mail["To"])
        self.assertEqual(mail["From"], "sender@example.com")
        html = mail.get_body(preferencelist=("html",)).get_content()
        self.assertIn("磁盘使用率", html)
        self.assertIn("巡检", html)
        cfg = server._inspection_mail_state()
        self.assertGreater(cfg["last_sent"], 0)
        self.assertEqual(cfg["last_env"], "e1")
        self.assertEqual(cfg["last_run_id"], "run_test_1")
        self.assertEqual(cfg["last_error"], "")

    def test_send_errors(self):
        server._inspection_mail_save({"enabled": True, "recipient_mode": "selected",
                                      "recipient_ids": ["r1"]})
        with mock.patch.object(server, "find_env", return_value={"id": "e1", "name": "Demo"}), \
                mock.patch.object(server, "_inspection_get_run", return_value=None):
            with self.assertRaises(server.ApiError) as cm:
                server._inspection_mail_send_latest("e1")
        self.assertIn("暂无巡检记录", str(cm.exception))
        # SMTP 发送失败写 last_error 并抛 ApiError
        class _Boom:
            def __init__(self, *a, **k):
                pass
            def login(self, *a):
                pass
            def send_message(self, m):
                raise RuntimeError("smtp boom")
            def quit(self):
                pass
        with mock.patch.object(server, "find_env", return_value={"id": "e1", "name": "Demo"}), \
                mock.patch.object(server, "_inspection_get_run", return_value=_run()), \
                mock.patch.object(smtplib, "SMTP_SSL", _Boom):
            with self.assertRaises(server.ApiError) as cm:
                server._inspection_mail_send_latest("e1")
        self.assertIn("邮件发送失败", str(cm.exception))
        self.assertIn("smtp boom", server._inspection_mail_state()["last_error"])
        # 没有 SMTP / 没有收件人
        server.SETTINGS["alert_push"]["smtp"] = {}
        with mock.patch.object(server, "find_env", return_value={"id": "e1", "name": "Demo"}), \
                mock.patch.object(server, "_inspection_get_run", return_value=_run()):
            with self.assertRaises(server.ApiError) as cm:
                server._inspection_mail_send_latest("e1")
        self.assertIn("发件邮箱", str(cm.exception))
        server.SETTINGS["alert_push"]["smtp"] = {"host": "smtp.example.com", "from": "s@example.com"}
        server.SETTINGS["alert_push"]["recipients"] = []
        with mock.patch.object(server, "find_env", return_value={"id": "e1", "name": "Demo"}), \
                mock.patch.object(server, "_inspection_get_run", return_value=_run()):
            with self.assertRaises(server.ApiError) as cm:
                server._inspection_mail_send_latest("e1")
        self.assertIn("收件人", str(cm.exception))

    def test_run_env_inspection_invokes_mail_hook(self):
        base_checks = [{"kind": "系统", "name": "主机可用内存", "state": "ok",
                        "detail": "x", "action": "", "method": "api"}]
        platform = [server._insp_check("web", "流量分发策略健康", "warn", "x")]
        overview = {
            "servers": [], "window": {"start": 1798600000000, "end": 1798603600000},
            "range_minutes": 60,
            "inspection": {"checks": base_checks, "_platform_ready": True},
        }
        env = {"id": "env-x", "name": "x"}
        with mock.patch.object(server, "build_env_overview", return_value=overview), \
                mock.patch.object(server, "_run_platform_checks", return_value=platform), \
                mock.patch.object(server, "_inspection_config", return_value={"ssh_commands": []}), \
                mock.patch.object(server, "_inspection_ssh_hosts", return_value=[]), \
                mock.patch.object(server, "_run_ssh_inspection", return_value={
                    "enabled": False, "attempted": False, "reason": "",
                    "hosts": [], "ok_hosts": 0, "failed_hosts": 0,
                    "skipped_hosts": 0}), \
                mock.patch.object(server, "_run_kube_inspection", return_value={"enabled": False}), \
                mock.patch.object(server, "_inspection_apply_server_checks", side_effect=lambda c, s: c), \
                mock.patch.object(server, "_inspection_apply_kube_checks", side_effect=lambda c, k: c), \
                mock.patch.object(server, "_inspection_check_settings", return_value={}), \
                mock.patch.object(server, "_inspection_apply_check_settings",
                                  side_effect=lambda c, e, o, s: (c, {})), \
                mock.patch.object(server, "_inspection_put_run", return_value=True), \
                mock.patch.object(server, "_inspection_mail_after_run") as mail_hook:
            run = server._run_env_inspection(env, 60, trigger="manual")
        mail_hook.assert_called_once_with(run)

    def test_auto_push_filter_and_dispatch(self):
        r_ok = _run(state="ok", counts={"ok": 1, "warn": 0, "bad": 0, "manual": 0, "na": 0, "unknown": 0})
        r_warn = _run(state="warn", counts={"ok": 0, "warn": 1, "bad": 0, "manual": 0, "na": 0, "unknown": 0})
        r_unknown = _run(state="unknown", counts={"ok": 0, "warn": 0, "bad": 0, "manual": 0, "na": 0, "unknown": 1})
        r_manual = _run(state="manual", counts={"ok": 0, "warn": 0, "bad": 0, "manual": 1, "na": 0, "unknown": 0})
        cfg = {"enabled": True, "only_issue": False, "recipient_mode": "all", "recipient_ids": []}
        self.assertTrue(server._inspection_mail_should_send(r_ok, cfg))
        self.assertTrue(server._inspection_mail_should_send(r_warn, cfg))
        cfg2 = dict(cfg, only_issue=True)
        self.assertFalse(server._inspection_mail_should_send(r_ok, cfg2))
        self.assertTrue(server._inspection_mail_should_send(r_warn, cfg2))
        # only_issue 口径：异常 / 提醒 / 需确认 / 无法检查都触发自动推送
        self.assertTrue(server._inspection_mail_should_send(r_unknown, cfg2))
        self.assertTrue(server._inspection_mail_should_send(r_manual, cfg2))
        self.assertFalse(server._inspection_mail_should_send(r_warn, dict(cfg, enabled=False)))
        server._inspection_mail_save({"enabled": True, "only_issue": False, "recipient_mode": "all"})
        with mock.patch.object(server, "_inspection_mail_send_run") as send:
            self.assertTrue(server._inspection_mail_after_run(r_warn, background=False))
            send.assert_called_once_with(r_warn, trigger="auto")
        server._inspection_mail_save({"enabled": True, "only_issue": True, "recipient_mode": "all"})
        with mock.patch.object(server, "_inspection_mail_send_run") as send:
            self.assertFalse(server._inspection_mail_after_run(r_ok, background=False))
            send.assert_not_called()

    def test_manual_push_counts_usage(self):
        server._inspection_mail_save({"enabled": False, "only_issue": False,
                                      "recipient_mode": "all"})
        with mock.patch.object(server, "find_env", return_value={"id": "e1", "name": "Demo Env"}), \
                mock.patch.object(server, "_inspection_get_run", return_value=_run()), \
                mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP):
            server._inspection_mail_send_latest("e1")
        payload = server._usage_stats_payload("all")
        item = next(x for x in payload["mail"]["items"] if x["key"] == "inspection")
        self.assertEqual(item["count"], 1)
        self.assertEqual(item["manual"], 1)
        self.assertEqual(item["auto"], 0)
        self.assertEqual(item["recipients"], 2)
        self.assertEqual(payload["totals"]["mail_pushes"], 1)
        self.assertEqual(payload["totals"]["mail_recipients"], 2)

    def test_auto_push_counts_usage_as_auto(self):
        r_warn = _run(state="warn", counts={"ok": 0, "warn": 1, "bad": 0, "manual": 0, "na": 0, "unknown": 0})
        server._inspection_mail_save({"enabled": True, "only_issue": True,
                                      "recipient_mode": "all"})
        with mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP):
            self.assertTrue(server._inspection_mail_after_run(r_warn, background=False))
        payload = server._usage_stats_payload("all")
        item = next(x for x in payload["mail"]["items"] if x["key"] == "inspection")
        self.assertEqual(item["count"], 1)
        self.assertEqual(item["auto"], 1)
        self.assertEqual(item["manual"], 0)
        self.assertEqual(item["recipients"], 2)
        self.assertEqual(payload["totals"]["mail_pushes"], 1)

    def test_preflight_errors_write_last_error(self):
        # 自动推送：enabled + only_issue=false，但未配置 SMTP / 收件人 → 不发信，写 last_error
        server.SETTINGS["alert_push"] = {"smtp": {}, "recipients": []}
        server._inspection_mail_save({"enabled": True, "only_issue": False, "recipient_mode": "all"})
        self.assertFalse(server._inspection_mail_after_run(_run(), background=False))
        cfg = server._inspection_mail_state()
        self.assertIn("收件人", cfg["last_error"])
        # 有收件人但没有 SMTP
        server.SETTINGS["alert_push"]["recipients"] = [
            {"id": "r1", "name": "Alice", "email": "alice@example.com", "enabled": True}]
        with mock.patch.object(server, "find_env", return_value={"id": "e1", "name": "Demo"}), \
                mock.patch.object(server, "_inspection_get_run", return_value=_run()):
            with self.assertRaises(server.ApiError) as cm:
                server._inspection_mail_send_latest("e1")
        self.assertIn("发件邮箱", str(cm.exception))
        self.assertIn("发件邮箱", server._inspection_mail_state()["last_error"])
        # 手动推送：当前环境无巡检记录
        server.SETTINGS["alert_push"]["smtp"] = {
            "host": "smtp.example.com", "port": 465, "security": "ssl",
            "from": "sender@example.com"}
        with mock.patch.object(server, "find_env", return_value={"id": "e1", "name": "Demo"}), \
                mock.patch.object(server, "_inspection_get_run", return_value=None):
            with self.assertRaises(server.ApiError) as cm:
                server._inspection_mail_send_latest("e1")
        self.assertIn("暂无巡检记录", str(cm.exception))
        self.assertIn("暂无巡检记录", server._inspection_mail_state()["last_error"])
        # 手动推送：有记录但没有启用接收人
        server.SETTINGS["alert_push"]["recipients"] = []
        with mock.patch.object(server, "find_env", return_value={"id": "e1", "name": "Demo"}), \
                mock.patch.object(server, "_inspection_get_run", return_value=_run()):
            with self.assertRaises(server.ApiError) as cm:
                server._inspection_mail_send_latest("e1")
        self.assertIn("收件人", str(cm.exception))
        self.assertIn("收件人", server._inspection_mail_state()["last_error"])


class InspectionMailUiStaticTests(unittest.TestCase):
    def test_ui_and_routes_present(self):
        with open(os.path.join(ROOT, "static", "inspection.html"), encoding="utf-8") as fh:
            html = fh.read()
        for snippet in (
                'id="insMailBtn"', 'id="insMailModal"', 'id="insMailForm"',
                'id="insMailEnabled"', 'id="insMailOnlyIssue"', 'id="insMailFrom"',
                'id="insMailLatest"', 'id="insMailAllRcpts"', 'id="insMailRcpts"',
                'id="insMailSendBtn"', 'id="insMailSaveBtn"', 'id="insMailStatus"',
                "function showInsMail(", "function loadInspectionMail(",
                "function saveInspectionMail(", "function insMailTargets(",
                "/api/inspection-mail", "/api/inspection-mail/send",
                "立即推送当前结果"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, html)
        with open(os.path.join(ROOT, "server.py"), encoding="utf-8") as fh:
            srv = fh.read()
        for snippet in (
                '"/api/inspection-mail"', '"/api/inspection-mail/send"',
                "def _inspection_mail_send_run(",
                "def _inspection_mail_after_run(",
                "_inspection_mail_after_run(run)"):
            with self.subTest(server=snippet):
                self.assertIn(snippet, srv)


if __name__ == "__main__":
    unittest.main(verbosity=2)
