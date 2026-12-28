"""Per-check inspection execution settings (target hosts / directory / command)."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TMP = tempfile.mkdtemp(prefix="df-inspection-checks-test-")
os.environ["DF_DATA_DIR"] = _TMP

import server  # noqa: E402


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


class InspectionCheckSettingsTests(unittest.TestCase):
    def test_check_fields_roundtrip(self):
        env = {}
        fields, err = server._inspection_check_fields({"check_settings": {
            "MySQL数据库备份是否正常": {
                "mode": "ssh",
                "hosts": "10.0.0.1, 10.0.0.2\n10.0.0.1",
                "path": "/data/mysql/backup",
                "command": "",
            },
            "时间同步": {"mode": "manual"},
            "磁盘使用率": {"mode": "auto"},
        }}, env)
        self.assertIsNone(err)
        self.assertEqual(fields["checkSettings"]["MySQL数据库备份是否正常"]["hosts"],
                         ["10.0.0.1", "10.0.0.2"])
        self.assertEqual(fields["checkSettings"]["MySQL数据库备份是否正常"]["mode"], "ssh")
        self.assertNotIn("磁盘使用率", fields["checkSettings"])
        env.update(fields)
        self.assertEqual(set(server._inspection_check_settings(env)),
                         {"时间同步", "MySQL数据库备份是否正常"})
        self.assertEqual(server._inspection_check_settings(env)["时间同步"]["mode"],
                         "manual")

    def test_check_fields_validation(self):
        cases = [
            ({"check_settings": {"MySQL数据库备份是否正常": {
                "mode": "ssh", "hosts": ["bad host"], "path": "/data"}}},
             "目标节点格式无效"),
            ({"check_settings": {"MySQL数据库备份是否正常": {
                "mode": "ssh", "path": "relative/dir"}}},
             "检查目录必须是绝对路径"),
            ({"check_settings": {"MySQL数据库备份是否正常": {
                "mode": "ssh", "path": "/data",
                "command": "ls {path}\n# extra"}}},
             "执行命令需为单行"),
            ({"check_settings": {"MySQL数据库备份是否正常": {
                "mode": "ssh", "command": "ls {path}"}}},
             "未填写检查目录"),
            ({"check_settings": {"MySQL数据库备份是否正常": {
                "mode": "ssh"}}},
             "需要填写检查目录或执行命令"),
            ({"check_settings": {"MySQL数据库备份是否正常": {
                "mode": "bogus"}}},
             "执行方式无效"),
            ({"check_settings": []}, "格式无效"),
        ]
        for body, expected in cases:
            with self.subTest(expected=expected):
                fields, err = server._inspection_check_fields(body, {})
                self.assertIsNone(fields)
                self.assertIn(expected, err)

    def test_check_fields_preserve_existing_when_omitted(self):
        cur = {"checkSettings": {
            "MySQL数据库备份是否正常": {
                "mode": "ssh", "hosts": ["10.0.0.1"],
                "path": "/data/mysql/backup", "command": ""}}}
        fields, err = server._inspection_check_fields({}, cur)
        self.assertIsNone(err)
        self.assertEqual(fields["checkSettings"], cur["checkSettings"])
        # 只保存与巡检项无关的字段时也不清空已有设置
        fields2, err2 = server._inspection_check_fields({"sshUser": "root"}, cur)
        self.assertIsNone(err2)
        self.assertEqual(fields2["checkSettings"], cur["checkSettings"])

    def test_default_directory_command_quotes_path(self):
        cmd, err = server._inspection_resolve_check_command({
            "mode": "ssh", "path": "/data/mysql backup", "command": ""})
        self.assertEqual(err, "")
        self.assertIn("'/data/mysql backup'", cmd)
        self.assertIn("-mtime -1", cmd)
        self.assertIn("grep -q", cmd)
        cmd2, err2 = server._inspection_resolve_check_command({
            "mode": "ssh", "path": "/data/mysql/backup",
            "command": "ls -1t {path} | head -n 3"})
        self.assertEqual(err2, "")
        self.assertEqual(cmd2, "ls -1t /data/mysql/backup | head -n 3")

    def test_apply_manual_and_ssh_results(self):
        checks = [
            {"name": "MySQL数据库备份是否正常", "state": "manual",
             "detail": "平台不采集", "action": "", "method": "manual"},
            {"name": "时间同步", "state": "manual",
             "detail": "平台不采集", "action": "", "method": "manual"},
            {"name": "磁盘使用率", "state": "ok",
             "detail": "ok", "action": "", "method": "api"},
        ]
        settings = {
            "MySQL数据库备份是否正常": {"mode": "ssh", "hosts": [],
                                  "path": "/data", "command": ""},
            "时间同步": {"mode": "manual"},
        }
        ssh_result = {
            "mode": "ssh", "state": "ok",
            "detail": "SSH 检查通过", "action": "",
            "hosts": ["10.0.0.1"], "path": "/data", "command": "find ...",
            "host_results": [],
        }
        with mock.patch.object(server, "_inspection_run_check_ssh",
                               return_value=ssh_result) as run:
            out, results = server._inspection_apply_check_settings(
                checks, {"id": "e"}, {}, settings)
        run.assert_called_once()
        self.assertEqual(out[0]["method"], "ssh")
        self.assertEqual(out[0]["state"], "ok")
        self.assertEqual(out[0]["detail"], "SSH 检查通过")
        self.assertEqual(out[1]["method"], "manual")
        self.assertEqual(out[1]["state"], "manual")
        self.assertIn("已设置为人工确认", out[1]["detail"])
        self.assertEqual(out[2]["state"], "ok")
        self.assertEqual(results["MySQL数据库备份是否正常"]["state"], "ok")
        self.assertEqual(results["时间同步"]["mode"], "manual")

    def test_check_settings_drop_unknown_items(self):
        fields, err = server._inspection_check_fields({"check_settings": {
            "不存在的巡检项": {"mode": "ssh", "path": "/data"},
        }}, {})
        self.assertIsNone(err)
        self.assertEqual(fields["checkSettings"], {})

    def test_run_uses_check_settings_and_records_results(self):
        env = {
            "id": "env-checks", "name": "env-checks",
            "sshEnabled": True, "sshUser": "root", "sshPort": "22",
            "kubeEnabled": False,
            "checkSettings": {
                "MySQL数据库备份是否正常": {
                    "mode": "ssh", "hosts": ["10.0.0.9"],
                    "path": "/data/mysql/backup", "command": "",
                },
                "时间同步": {"mode": "manual", "hosts": [], "path": "",
                          "command": ""},
            },
        }
        checks = [
            {"kind": "系统", "name": "MySQL数据库备份是否正常",
             "state": "manual", "detail": "平台不采集", "action": "",
             "method": "manual"},
            {"kind": "系统", "name": "时间同步", "state": "manual",
             "detail": "平台不采集", "action": "", "method": "manual"},
        ]
        overview = {
            "servers": [], "inspection": {"checks": checks},
            "range_minutes": 60, "window": {},
        }

        def fake_ssh(env, hosts, commands):
            if not hosts:
                return {"enabled": True, "attempted": False, "reason": "",
                        "hosts": [], "ok_hosts": 0, "failed_hosts": 0,
                        "skipped_hosts": 0}
            return {
                "enabled": True, "attempted": True, "reason": "",
                "hosts": [{
                    "host": hosts[0], "user": "root", "port": 22,
                    "status": "ok", "error": "",
                    "commands": [{
                        "name": commands[0]["name"],
                        "command": commands[0]["command"],
                        "ok": True, "exit_code": 0,
                        "stdout": "2026-12-28 03:00 /data/mysql/backup/a.sql\n",
                        "stderr": "", "elapsed_ms": 5,
                    }],
                }],
                "ok_hosts": 1, "failed_hosts": 0, "skipped_hosts": 0,
            }

        with mock.patch.object(server, "build_env_overview",
                               return_value=overview), \
                mock.patch.object(server, "_run_ssh_inspection",
                                  side_effect=fake_ssh):
            run = server._run_env_inspection(env, minutes=60, trigger="manual")
        self.assertEqual(run["check_settings"]["MySQL数据库备份是否正常"]["mode"], "ssh")
        mysql = [c for c in run["checks"]
                 if c["name"] == "MySQL数据库备份是否正常"][0]
        self.assertEqual(mysql["method"], "ssh")
        self.assertEqual(mysql["state"], "ok")
        self.assertIn("10.0.0.9", mysql["detail"])
        time_sync = [c for c in run["checks"] if c["name"] == "时间同步"][0]
        self.assertEqual(time_sync["state"], "manual")
        self.assertEqual(run["check_results"]["MySQL数据库备份是否正常"]["state"], "ok")
        self.assertEqual(run["check_results"]["时间同步"]["mode"], "manual")


if __name__ == "__main__":
    unittest.main(verbosity=2)
