"""邮件主题前缀默认值 / 旧默认迁移 / 实际主题应用。"""
import json
import os
import unittest
from unittest import mock
import smtplib

import server


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NEW_DEFAULT = "[DeepFlow 工作台]"


class _FakeSMTP:
    instances = []

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.sent = []
        self.quit_called = False
        _FakeSMTP.instances.append(self)

    def login(self, user, password):
        self.login_user = user

    def send_message(self, msg):
        self.sent.append(msg)

    def quit(self):
        self.quit_called = True


class MailSubjectPrefixTests(unittest.TestCase):
    def setUp(self):
        self._old_push = json.loads(json.dumps(server.SETTINGS.get("alert_push") or {}))
        self._old_report = json.loads(json.dumps(server.SETTINGS.get("report_mail") or {}))
        self._old_ins = json.loads(json.dumps(server.SETTINGS.get("inspection_mail") or {}))
        server.SETTINGS["alert_push"] = {
            "smtp": {"host": "smtp.example.com", "port": 465, "security": "ssl",
                     "username": "u@example.com", "password": "pw",
                     "from": "robot@example.com",
                     "fromName": "", "subjectPrefix": "[DeepFlow 告警]"},
            "recipients": [
                {"id": "r1", "name": "Alice", "email": "alice@example.com", "enabled": True},
            ],
        }
        self._save_patch = mock.patch.object(server, "save_settings")
        self._save_patch.start()
        self._usage_patch = mock.patch.object(server, "_usage_record_mail", create=True)
        self._usage_patch.start()
        _FakeSMTP.instances = []

    def tearDown(self):
        self._save_patch.stop()
        self._usage_patch.stop()
        server.SETTINGS["alert_push"] = self._old_push
        server.SETTINGS["report_mail"] = self._old_report
        server.SETTINGS["inspection_mail"] = self._old_ins

    def test_default_and_legacy_migration(self):
        self.assertEqual(server.DEFAULT_MAIL_SUBJECT_PREFIX, NEW_DEFAULT)
        # 旧默认 [DeepFlow 告警] 读取时自动迁移
        cfg = server._alert_push_config()
        self.assertEqual(cfg["smtp"]["subjectPrefix"], NEW_DEFAULT)
        self.assertEqual(server._alert_push_public()["smtp"]["subjectPrefix"], NEW_DEFAULT)
        self.assertEqual(server._mail_subject_prefix(cfg["smtp"]), NEW_DEFAULT)
        # 自定义前缀保留
        server.SETTINGS["alert_push"]["smtp"]["subjectPrefix"] = "[MyDF]"
        self.assertEqual(server._alert_push_config()["smtp"]["subjectPrefix"], "[MyDF]")
        # 空值回退新默认
        server.SETTINGS["alert_push"]["smtp"]["subjectPrefix"] = ""
        self.assertEqual(server._alert_push_config()["smtp"]["subjectPrefix"], NEW_DEFAULT)
        self.assertEqual(server._mail_subject_prefix({}), NEW_DEFAULT)

    def test_smtp_test_subject_uses_prefix(self):
        with mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP):
            msg = server._alert_push_test({"to": "alice@example.com"})
        self.assertIn("测试邮件已发送", msg)
        mail = _FakeSMTP.instances[0].sent[0]
        self.assertEqual(mail["Subject"], NEW_DEFAULT + " SMTP 测试邮件")
        # 自定义前缀
        server.SETTINGS["alert_push"]["smtp"]["subjectPrefix"] = "[巡检通知]"
        with mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP):
            server._alert_push_test({"to": "alice@example.com"})
        mail = _FakeSMTP.instances[-1].sent[0]
        self.assertEqual(mail["Subject"], "[巡检通知] SMTP 测试邮件")

    def test_report_and_inspection_subjects_use_prefix(self):
        server.SETTINGS["report_mail"] = {
            "enabled": True, "weekday": 0, "time": "09:00", "minutes": 60,
            "env": "e1", "recipient_mode": "all", "recipient_ids": [],
            "last_sent": 0, "last_error": "", "last_key": "",
        }
        with mock.patch.object(server, "find_env", return_value={"id": "e1", "name": "Demo Env"}), \
                mock.patch.object(server, "build_operations", return_value={}), \
                mock.patch.object(server, "save_settings"), \
                mock.patch("report_render.render_operations_html", return_value="<html>ops</html>"), \
                mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP):
            server._report_mail_send()
        subject = _FakeSMTP.instances[-1].sent[0]["Subject"]
        self.assertTrue(subject.startswith(NEW_DEFAULT + " 运营报表 Demo Env · "), subject)

        run = {
            "id": "run_x", "env_id": "e1", "env_name": "Demo Env",
            "generated_at": 1798676026228, "checks": [{"name": "磁盘使用率"}],
            "summary": {"counts": {"ok": 0, "warn": 0, "bad": 1, "manual": 0,
                                   "na": 0, "unknown": 0},
                        "conclusion": {"level": "bad", "text": "发现异常"}},
        }
        server.SETTINGS["inspection_mail"] = {
            "enabled": False, "only_issue": False, "recipient_mode": "all",
            "recipient_ids": [], "last_sent": 0, "last_error": "",
            "last_env": "", "last_run_id": "",
        }
        with mock.patch.object(server, "find_env", return_value={"id": "e1", "name": "Demo Env"}), \
                mock.patch.object(server, "_inspection_get_run", return_value=run), \
                mock.patch("report_render.render_inspection_html", return_value="<html>ins</html>"), \
                mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP):
            server._inspection_mail_send_latest("e1")
        subject = _FakeSMTP.instances[-1].sent[0]["Subject"]
        self.assertTrue(subject.startswith(NEW_DEFAULT + " 自动巡检 Demo Env · 异常 1 · "), subject)
        # 自定义前缀生效
        server.SETTINGS["alert_push"]["smtp"]["subjectPrefix"] = "[巡检]"
        with mock.patch.object(server, "find_env", return_value={"id": "e1", "name": "Demo Env"}), \
                mock.patch.object(server, "_inspection_get_run", return_value=run), \
                mock.patch("report_render.render_inspection_html", return_value="<html>ins</html>"), \
                mock.patch.object(smtplib, "SMTP_SSL", _FakeSMTP):
            server._inspection_mail_send_latest("e1")
        self.assertTrue(_FakeSMTP.instances[-1].sent[0]["Subject"].startswith("[巡检] 自动巡检 Demo Env"))

    def test_ui_placeholders_use_new_default(self):
        with open(os.path.join(ROOT, "static", "index.html"), encoding="utf-8") as fh:
            html = fh.read()
        self.assertIn('id="sSubject" placeholder="[DeepFlow 工作台]"', html)
        self.assertIn('id="sFromName" placeholder="DeepFlow 工作台"', html)
        self.assertNotIn('placeholder="[DeepFlow 告警]"', html)
        self.assertNotIn('placeholder="DeepFlow 告警"', html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
