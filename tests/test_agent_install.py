"""Collector (non-container) batch install tests: package parsing, validation, config, script.

纯标准库；不依赖真实 SSH 目标或外网。真实 SSH / 包安装流程见交付说明与手工验证记录。
"""

import io
import json
import os
import shutil
import struct
import sys
import tarfile
import tempfile
import time
import unittest
import zipfile
from unittest import mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_TEST_DATA_DIR = tempfile.mkdtemp(prefix="df-agent-install-test-")
os.environ["DF_DATA_DIR"] = _TEST_DATA_DIR
import server  # noqa: E402


def _ar_member(name, data):
    header = "%-16s%-12d%-6d%-6d%-8s%-10d`\n" % (name, 0, 0, 0, "100644", len(data))
    out = header.encode("ascii") + data
    if len(data) % 2:
        out += b"\n"
    return out


def _tar_gz(entries):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data in entries.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            ti.mode = 0o644
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def build_deb(path, package="deepflow-agent", version="1.0-12231",
              arch="amd64", include_tools=False):
    control = ("Package: %s\nVersion: %s\nArchitecture: %s\n"
               "Maintainer: test <test@example.com>\nDescription: test\n"
               % (package, version, arch)).encode("utf-8")
    ar = b"!<arch>\n"
    ar += _ar_member("debian-binary", b"2.0\n")
    ar += _ar_member("control.tar.gz", _tar_gz({"control": control}))
    ar += _ar_member("data.tar.gz", _tar_gz({"./etc/deepflow-agent.yaml": b"controller-ips:\n  - 127.0.0.1\n"}))
    with open(path, "wb") as f:
        f.write(ar)
    return path


def _rpm_header(tags):
    entries = []
    store = bytearray()
    for tag, typ, value in sorted(tags):
        if typ == 6:
            raw = value.encode("utf-8") + b"\x00"
        elif typ == 4:
            raw = struct.pack(">I", value)
        else:
            raw = value
        entries.append(struct.pack(">IIII", tag, typ, len(store), 1))
        store.extend(raw)
    head = b"\x8e\xad\xe8\x01\x00\x00\x00\x00" + struct.pack(">II", len(entries), len(store))
    return head + b"".join(entries) + bytes(store)


def build_rpm(path, name="deepflow-agent", version="1.0", release="12231",
              arch="x86_64"):
    lead = b"\xed\xab\xee\xdb" + b"\x00" * 92
    sig = _rpm_header([])
    pad = b"\x00" * ((8 - (len(sig) % 8)) % 8)
    main = _rpm_header([
        (1000, 6, name), (1001, 6, version), (1002, 6, release),
        (1022, 6, arch),
    ])
    with open(path, "wb") as f:
        f.write(lead + sig + pad + main + b"\x00" * 16)
    return path


class AgentPackageParseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="df-pkg-parse-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_deb_metadata(self):
        p = build_deb(os.path.join(self.tmp, "a.deb"))
        meta = server._opt_pkg_inspect_file(p)
        self.assertEqual(meta["name"], "deepflow-agent")
        self.assertEqual(meta["format"], "deb")
        self.assertEqual(meta["arch"], "x86_64")
        self.assertEqual(meta["pkg_version"], "1.0-12231")
        self.assertEqual(meta["rev"], 12231)

    def test_rpm_metadata(self):
        p = build_rpm(os.path.join(self.tmp, "a.rpm"))
        meta = server._opt_pkg_inspect_file(p)
        self.assertEqual(meta["name"], "deepflow-agent")
        self.assertEqual(meta["format"], "rpm")
        self.assertEqual(meta["arch"], "x86_64")
        self.assertEqual(meta["pkg_version"], "1.0-12231")
        self.assertEqual(meta["rev"], 12231)

    def test_arm64_deb_and_rpm_arch_normalized(self):
        d = build_deb(os.path.join(self.tmp, "arm.deb"), arch="arm64")
        r = build_rpm(os.path.join(self.tmp, "arm.rpm"), arch="aarch64")
        self.assertEqual(server._opt_pkg_inspect_file(d)["arch"], "aarch64")
        self.assertEqual(server._opt_pkg_inspect_file(r)["arch"], "aarch64")

    def test_rejects_other_package_and_unsupported_arch(self):
        others = os.path.join(self.tmp, "tools.rpm")
        build_rpm(others, name="deepflow-agent-tools")
        with self.assertRaises(ValueError) as ctx:
            server._opt_pkg_inspect_file(others)
        self.assertIn("deepflow-agent", str(ctx.exception))

        other_name = os.path.join(self.tmp, "other.deb")
        build_deb(other_name, package="not-agent")
        with self.assertRaises(ValueError):
            server._opt_pkg_inspect_file(other_name)

        bad_arch = os.path.join(self.tmp, "loong.rpm")
        build_rpm(bad_arch, arch="loongarch64")
        with self.assertRaises(ValueError) as ctx:
            server._opt_pkg_inspect_file(bad_arch)
        self.assertIn("架构", str(ctx.exception))

        bad_file = os.path.join(self.tmp, "notpkg.deb")
        with open(bad_file, "wb") as f:
            f.write(b"not a package")
        with self.assertRaises(ValueError):
            server._opt_pkg_inspect_file(bad_file)

    def test_zip_extracts_agent_package_and_prefers_systemd(self):
        z = os.path.join(self.tmp, "agent-deb.zip")
        up = os.path.join(self.tmp, "up.deb")
        sy = os.path.join(self.tmp, "sy.deb")
        build_deb(up, version="1.0-100")
        build_deb(sy, version="1.0-12231")
        with zipfile.ZipFile(z, "w") as zf:
            zf.write(up, "x86_64/deepflow-agent-1.0-100.upstart.deb")
            zf.write(sy, "x86_64/deepflow-agent-1.0-12231.systemd.deb")
        work = tempfile.mkdtemp(dir=self.tmp)
        path, base = server._opt_pkg_extract_zip(z, work)
        self.assertTrue(base.endswith(".systemd.deb"))
        meta = server._opt_pkg_inspect_file(path)
        self.assertEqual(meta["rev"], 12231)

        zr = os.path.join(self.tmp, "agent-rpm.zip")
        tr = os.path.join(self.tmp, "tools.rpm")
        ar = os.path.join(self.tmp, "agent.rpm")
        build_rpm(tr, name="deepflow-agent-tools")
        build_rpm(ar)
        with zipfile.ZipFile(zr, "w") as zf:
            zf.write(tr, "x86_64/deepflow-agent-tools-1.0-12231.x86_64.rpm")
            zf.write(ar, "x86_64/deepflow-agent-1.0-12231.x86_64.rpm")
        work2 = tempfile.mkdtemp(dir=self.tmp)
        path2, base2 = server._opt_pkg_extract_zip(zr, work2)
        self.assertEqual(base2, "deepflow-agent-1.0-12231.x86_64.rpm")

    def test_zip_with_tar_gz_only_is_rejected_with_clear_message(self):
        z = os.path.join(self.tmp, "agent-bin.zip")
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("deepflow-agent.tar.gz", b"fake")
        with self.assertRaises(ValueError) as ctx:
            server._opt_pkg_extract_zip(z, self.tmp)
        self.assertIn("没有可用的 systemd 版", str(ctx.exception))

    def test_zip_with_only_upstart_deb_is_rejected(self):
        z = os.path.join(self.tmp, "upstart-only.zip")
        up = os.path.join(self.tmp, "up.deb")
        build_deb(up)
        with zipfile.ZipFile(z, "w") as zf:
            zf.write(up, "x86_64/deepflow-agent-1.0-12231.upstart.deb")
        with self.assertRaises(ValueError) as ctx:
            server._opt_pkg_extract_zip(z, self.tmp)
        self.assertIn("systemd", str(ctx.exception))


class AgentInstallValidationTests(unittest.TestCase):
    def test_target_validation(self):
        ok = server._opt_install_targets_clean([
            {"host": "10.0.0.1", "port": 22, "user": "root", "password": "p"},
            {"host": "10.0.0.2", "port": 2222, "user": "deploy", "password": "p",
             "sudo_password": "s"},
            {"host": "node-1.example.com", "port": 2200, "user": "root", "password": "p"},
        ])
        self.assertEqual([t["host"] for t in ok], ["10.0.0.1", "10.0.0.2", "node-1.example.com"])
        self.assertEqual(ok[1]["sudo_password"], "s")

        bad = [
            [],
            [{"host": "10.0.0.1", "port": 22, "user": "root"}],
            [{"host": "10.0.0.1", "port": 0, "user": "root", "password": "p"}],
            [{"host": "x; rm -rf /", "port": 22, "user": "root", "password": "p"}],
            [{"host": "-oProxyCommand=id", "port": 22, "user": "root", "password": "p"}],
            [{"host": "10.0.0.1", "port": 22, "user": "root user", "password": "p"}],
            [{"host": "10.0.0.1", "port": 22, "user": "root", "password": "p"},
             {"host": "10.0.0.1", "port": 22, "user": "root", "password": "q"}],
        ]
        for raw in bad:
            with self.subTest(raw=raw):
                with self.assertRaises(server.ApiError):
                    server._opt_install_targets_clean(raw)

    def test_probe_output_parse(self):
        text = "\n".join([
            "DF_UID=0", "DF_ARCH=aarch64", "DF_SYSTEMD=yes", "DF_CONTAINER=no",
            "DF_VIRT=none", "DF_OS=centos|rhel fedora", "DF_DISTRO=rpm",
            "DF_RPM=yes", "DF_DPKG=no", "DF_HAS_YAML=yes", "DF_SERVICE=inactive",
            "DF_INSTALLED=rpm:1.0-12231", "DF_TMP_FREE_KB=1048576",
            "DF_SUDO_NOPASSWD=no", "DF_PROBE_DONE=yes",
        ])
        info = server._opt_parse_probe_output(text)
        self.assertTrue(info["probe_done"])
        self.assertEqual(info["arch"], "aarch64")
        self.assertEqual(info["distro"], "rpm")
        self.assertEqual(info["installed"], "rpm:1.0-12231")
        self.assertTrue(info["systemd"])
        self.assertFalse(info["container"])
        self.assertEqual(info["tmp_free_kb"], 1048576)
        self.assertFalse(info["sudo_nopasswd"])

        inst = server._opt_installed_info("rpm:1.0-12231")
        self.assertEqual(inst["rev"], 12231)
        self.assertEqual(inst["display"], "1.0-12231")
        pkg = {"format": "rpm", "pkg_version": "1.0-12231", "rev": 12231}
        self.assertTrue(server._opt_installed_same(inst, pkg))
        self.assertFalse(server._opt_installed_same(inst, dict(pkg, pkg_version="1.0-12232", rev=12232)))
        self.assertTrue(server._opt_installed_same(
            server._opt_installed_info("binary:12231"), pkg))

    def test_package_format_selection(self):
        pick = server._opt_install_pick_format
        self.assertEqual(pick({"distro": "deb", "dpkg": True, "rpm": True}), "deb")
        self.assertEqual(pick({"distro": "rpm", "dpkg": True, "rpm": True}), "rpm")
        self.assertEqual(pick({"distro": "rpm", "dpkg": True, "rpm": False}), "deb")
        self.assertEqual(pick({"distro": "deb", "dpkg": False, "rpm": True}), "rpm")
        self.assertEqual(pick({"distro": "unknown", "dpkg": False, "rpm": False}), "")

    def test_ssh_error_messages_are_actionable(self):
        self.assertIn("认证失败", server._opt_ssh_error_text(
            {"stderr": "Permission denied (publickey,password).", "ok": False}))
        self.assertIn("连接被拒绝", server._opt_ssh_error_text(
            {"stderr": "ssh: connect to host x port 22: Connection refused", "ok": False}))
        self.assertIn("主机密钥", server._opt_ssh_error_text(
            {"stderr": "Host key verification failed.", "ok": False}))
        self.assertIn("超时", server._opt_ssh_error_text(
            {"timed_out": True, "ok": False}))

    def test_remote_install_error_classification(self):
        self.assertIn("sudo 密码错误", server._opt_remote_install_error(
            {"stdout": "", "stderr": "Sorry, try again.\nsudo: 1 incorrect password attempt"}))
        self.assertIn("sudo 权限", server._opt_remote_install_error(
            {"stdout": "", "stderr": "deploy is not in the sudoers file"}))
        self.assertIn("安装包安装失败", server._opt_remote_install_error(
            {"stdout": "DF_ERR=package_install_failed\nErrors were encountered", "stderr": ""}))
        self.assertIn("服务未能启动", server._opt_remote_install_error(
            {"stdout": "DF_ERR=service_not_active\ninactive", "stderr": ""}))

    def test_version_sort_key(self):
        vs = ["v6.5", "v7.0", "v7.0.1", "v10.0", "beta"]
        self.assertEqual(sorted(vs, key=server._opt_version_key, reverse=True),
                         ["v10.0", "v7.0.1", "v7.0", "v6.5", "beta"])


class AgentInstallConfigTests(unittest.TestCase):
    def test_config_default_port_omitted_and_group_used(self):
        def fake_rows(env, path):
            if "vtap-groups" in path:
                return [{"ID": 7, "NAME": "legacy-host", "SHORT_UUID": "g-abc123",
                         "LCUUID": "grp-lcuuid"}]
            return [{"IP": "10.0.0.1"}, {"IP": "10.0.0.2"}]

        with mock.patch.object(server, "_opt_df_rows", side_effect=fake_rows):
            cfg = server._opt_install_config({"id": "e1", "name": "env"}, {
                "group": "legacy-host", "controllers": ["10.0.0.1", "10.0.0.2"],
            })
        self.assertEqual(cfg["controller_port"], 30035)
        self.assertEqual(cfg["group"]["short_uuid"], "g-abc123")
        self.assertEqual(cfg["controllers"], ["10.0.0.1", "10.0.0.2"])
        self.assertIn("controller-ips:\n  - 10.0.0.1\n  - 10.0.0.2\n", cfg["yaml"])
        self.assertNotIn("controller-port", cfg["yaml"])
        self.assertIn('vtap-group-id-request: "g-abc123"', cfg["yaml"])

    def test_config_unspecified_group_uses_default(self):
        def fake_rows(env, path):
            if "vtap-groups" in path:
                return [
                    {"ID": 5, "NAME": "web", "SHORT_UUID": "g-web"},
                    {"ID": 1, "NAME": "default", "SHORT_UUID": "g-default"},
                ]
            return [{"IP": "10.0.0.1"}]

        with mock.patch.object(server, "_opt_df_rows", side_effect=fake_rows):
            cfg = server._opt_install_config({"id": "e1"}, {"controllers": ["10.0.0.1"]})
        self.assertEqual(cfg["group"]["name"], "default")
        self.assertTrue(cfg["group_default"])
        self.assertIn('vtap-group-id-request: "g-default"', cfg["yaml"])
        self.assertEqual(cfg["warnings"], [])

    def test_config_default_group_falls_back_to_id_one_and_warns_when_missing(self):
        def fake_rows_id1(env, path):
            if "vtap-groups" in path:
                return [{"ID": 1, "NAME": "Default Group", "SHORT_UUID": "g-id1"}]
            return [{"IP": "10.0.0.1"}]

        with mock.patch.object(server, "_opt_df_rows", side_effect=fake_rows_id1):
            cfg = server._opt_install_config({"id": "e1"}, {"controllers": ["10.0.0.1"]})
        self.assertEqual(cfg["group"]["short_uuid"], "g-id1")
        self.assertIn('vtap-group-id-request: "g-id1"', cfg["yaml"])

        def fake_rows_none(env, path):
            if "vtap-groups" in path:
                return [{"ID": 5, "NAME": "web", "SHORT_UUID": "g-web"}]
            return [{"IP": "10.0.0.1"}]

        with mock.patch.object(server, "_opt_df_rows", side_effect=fake_rows_none):
            cfg = server._opt_install_config({"id": "e1"}, {"controllers": ["10.0.0.1"]})
        self.assertIsNone(cfg["group"])
        self.assertNotIn("vtap-group-id-request", cfg["yaml"])
        self.assertTrue(any("Default" in w for w in cfg["warnings"]))

    def test_config_explicit_port_written(self):
        with mock.patch.object(server, "_opt_df_rows", return_value=[]):
            cfg = server._opt_install_config({"id": "e1"}, {
                "controllers": ["10.0.0.1"], "controller_port": 20035,
            })
        self.assertIn("controller-port: 20035", cfg["yaml"])

    def test_manual_script_keeps_non_container_scope_note(self):
        with mock.patch.object(server, "_opt_df_rows", return_value=[]):
            out = server._opt_install_script({"id": "e1", "name": "env"},
                                             {"controllers": ["10.0.0.1"]})
        self.assertIn("非容器", "\n".join(out["notes"]))
        self.assertIn("rpm -Uvh --replacepkgs --oldpackage", out["script"])
        self.assertIn("dpkg -i", out["script"])
        self.assertEqual(out["controller_port"], 30035)


class AgentInstallScriptTests(unittest.TestCase):
    def test_remote_script_overwrite_and_keep(self):
        pkg = {"format": "deb", "pkg_version": "1.0-12231", "rev": 12231}
        yaml = "controller-ips:\n  - 10.0.0.1\n"
        s1 = server._opt_build_remote_install_script(pkg, "/tmp/df-agent-x.deb", yaml, True)
        self.assertIn("OVERWRITE='yes'", s1)
        self.assertIn("HAD_YAML=no", s1)
        self.assertIn("dpkg -i \"$PKG\"", s1)
        self.assertIn("systemctl restart deepflow-agent", s1)
        self.assertIn("DF_INSTALL_OK=yes", s1)
        self.assertIn(" - 10.0.0.1", s1)
        self.assertNotIn("password", s1.lower())

        s2 = server._opt_build_remote_install_script(pkg, "/tmp/df-agent-x.deb", yaml, False)
        self.assertIn("OVERWRITE='no'", s2)
        self.assertIn('if [ "$OVERWRITE" = "yes" ] || [ "$HAD_YAML" = "no" ]; then', s2)
        self.assertIn('cp -a "$BACKUP" "$YAML"', s2)

        rpm = dict(pkg, format="rpm")
        s3 = server._opt_build_remote_install_script(rpm, "/tmp/df-agent-x.rpm", yaml, True)
        self.assertIn("rpm -Uvh --replacepkgs --oldpackage \"$PKG\"", s3)

    def test_install_exec_command_construction(self):
        script = "echo hi\n"
        t = {"host": "127.0.0.1", "port": 22, "user": "root", "password": "rootpw"}
        with mock.patch.object(server, "_opt_ssh_run", return_value={"ok": True}) as m:
            server._opt_install_exec_remote(t, script, is_root=True)
            cmd = m.call_args[0][1]
            self.assertTrue(cmd.startswith("bash -c 'echo "))
            self.assertIn("base64 -d | bash", cmd)
            self.assertEqual(m.call_args[1]["stdin_bytes"], b"")

            server._opt_install_exec_remote(t, script, is_root=False, sudo_pw="sudopw")
            cmd = m.call_args[0][1]
            self.assertTrue(cmd.startswith("sudo -S -p '' bash -c '"))
            self.assertEqual(m.call_args[1]["stdin_bytes"], b"sudopw\n")

            server._opt_install_exec_remote(t, script, is_root=False, nopasswd=True)
            self.assertTrue(m.call_args[0][1].startswith("sudo -n bash -c '"))

            out = server._opt_install_exec_remote(t, script, is_root=False,
                                                  sudo_pw="", nopasswd=False)
            self.assertTrue(out.get("need_sudo"))


class AgentInstallNodeTests(unittest.TestCase):
    def _probe(self, arch="aarch64", distro="rpm", rpm="yes", dpkg="no",
               installed="", service="inactive"):
        return "\n".join([
            "DF_UID=1000", "DF_ARCH=%s" % arch, "DF_SYSTEMD=yes",
            "DF_CONTAINER=no", "DF_VIRT=none", "DF_OS=centos|rhel",
            "DF_DISTRO=%s" % distro, "DF_RPM=%s" % rpm, "DF_DPKG=%s" % dpkg,
            "DF_HAS_YAML=no", "DF_SERVICE=%s" % service,
            "DF_INSTALLED=%s" % installed, "DF_TMP_FREE_KB=1048576",
            "DF_SUDO_NOPASSWD=no", "DF_PROBE_DONE=yes",
        ])

    def _target(self):
        return {"host": "10.0.0.9", "port": 22, "user": "root", "password": "p"}

    def _spec(self, pkg, dry=True):
        return {"dry_run": dry, "build": "rev:5298", "label": "1.0-5298.systemd",
                "packages": [pkg], "force": False, "overwrite_config": True,
                "config": {"yaml": "controller-ips:\n  - 10.0.0.1\n"}}

    def test_missing_target_arch_is_reported(self):
        pkg = {"id": "a", "arch": "x86_64", "format": "rpm",
               "pkg_version": "1.0-5298.systemd", "rev": 5298, "size": 100}
        plan = {("x86_64", "rpm"): pkg}
        with mock.patch.object(server, "_opt_ssh_run",
                               return_value={"ok": True, "stdout": self._probe("aarch64")}):
            status, msg = server._opt_agent_install_node(self._target(), plan, self._spec(pkg))
        self.assertEqual(status, "fail")
        self.assertIn("缺少目标架构 aarch64", msg)
        self.assertIn("x86_64/rpm", msg)
        self.assertIn("1.0-5298.systemd", msg)

    def test_missing_target_format_is_reported(self):
        pkg = {"id": "a", "arch": "x86_64", "format": "rpm",
               "pkg_version": "1.0-5298.systemd", "rev": 5298, "size": 100}
        plan = {("x86_64", "rpm"): pkg}
        probe = self._probe("x86_64", distro="deb", rpm="no", dpkg="yes")
        with mock.patch.object(server, "_opt_ssh_run",
                               return_value={"ok": True, "stdout": probe}):
            status, msg = server._opt_agent_install_node(self._target(), plan, self._spec(pkg))
        self.assertEqual(status, "fail")
        self.assertIn("缺少目标架构 x86_64 的 deb 包", msg)
        self.assertIn("该架构已有：rpm", msg)

    def test_container_target_is_rejected(self):
        pkg = {"id": "a", "arch": "x86_64", "format": "rpm",
               "pkg_version": "1.0-5298.systemd", "rev": 5298, "size": 100}
        plan = {("x86_64", "rpm"): pkg}
        probe = self._probe("x86_64").replace("DF_CONTAINER=no", "DF_CONTAINER=yes") \
            .replace("DF_VIRT=none", "DF_VIRT=docker")
        with mock.patch.object(server, "_opt_ssh_run",
                               return_value={"ok": True, "stdout": probe}):
            status, msg = server._opt_agent_install_node(self._target(), plan, self._spec(pkg))
        self.assertEqual(status, "fail")
        self.assertIn("仅支持非容器主机", msg)

    def test_same_version_active_skips_and_force_dry_run_reports(self):
        pkg = {"id": "a", "arch": "x86_64", "format": "deb",
               "pkg_version": "1.0-12231", "rev": 12231, "size": 100,
               "filename": "a.deb"}
        plan = {("x86_64", "deb"): pkg}
        probe = self._probe("x86_64", distro="deb", rpm="no", dpkg="yes",
                            installed="deb:1.0-12231", service="active")
        with mock.patch.object(server, "_opt_ssh_run",
                               return_value={"ok": True, "stdout": probe}):
            status, msg = server._opt_agent_install_node(
                self._target(), plan, dict(self._spec(pkg, dry=False)))
            self.assertEqual(status, "skip")
            self.assertIn("已安装同版本", msg)
            status2, msg2 = server._opt_agent_install_node(
                self._target(), plan, dict(self._spec(pkg, dry=True), force=True))
            self.assertEqual(status2, "ok")
            self.assertIn("强制重装", msg2)


class AgentPackageStoreTests(unittest.TestCase):
    def setUp(self):
        self._old_store = server._OPT_STORE.get("agent_packages")
        server._OPT_STORE["agent_packages"] = []

    def tearDown(self):
        server._OPT_STORE["agent_packages"] = self._old_store or []

    def test_view_groups_builds_and_coverage(self):
        server._OPT_STORE["agent_packages"] = [
            {"id": "pkg_a", "name": "deepflow-agent",
             "arch": "x86_64", "format": "rpm", "pkg_version": "1.0-5298.systemd",
             "rev": 5298, "filename": "a.rpm", "stored": "pkg_a.rpm",
             "size": 100, "sha256": "aa", "version": "V6.6.9"},
            {"id": "pkg_b", "name": "deepflow-agent",
             "arch": "aarch64", "format": "rpm", "pkg_version": "1.0-5298.systemd",
             "rev": 5298, "filename": "b.rpm", "stored": "pkg_b.rpm",
             "size": 200, "sha256": "bb"},
            {"id": "pkg_c", "name": "deepflow-agent",
             "arch": "x86_64", "format": "rpm", "pkg_version": "1.0-11000.systemd",
             "rev": 11000, "filename": "c.rpm", "stored": "pkg_c.rpm",
             "size": 300, "sha256": "cc"},
        ]
        view = server._opt_pkg_view()
        self.assertEqual([b["label"] for b in view["builds"]],
                         ["1.0-11000.systemd", "1.0-5298.systemd"])
        b5298 = view["builds"][1]
        self.assertEqual(b5298["build"], "rev:5298")
        self.assertEqual(b5298["arches"], {"x86_64": ["rpm"], "aarch64": ["rpm"]})
        self.assertEqual(b5298["count"], 2)
        self.assertEqual(view["summary"]["total_bytes"], 600)
        self.assertEqual(view["summary"]["builds"], 2)
        self.assertEqual(view["limits"]["controller_port_default"], 30035)
        # 旧版 version 标签不再暴露；同 rev 的包按 build 归类
        self.assertNotIn("version", view["packages"][0])
        self.assertEqual({p["build"] for p in view["packages"]},
                         {"rev:5298", "rev:11000"})

    def test_rpm_and_deb_same_rev_group_into_one_build(self):
        server._OPT_STORE["agent_packages"] = [
            {"id": "r", "name": "deepflow-agent", "arch": "x86_64",
             "format": "rpm", "pkg_version": "1.0-12231", "rev": 12231},
            {"id": "d", "name": "deepflow-agent", "arch": "x86_64",
             "format": "deb", "pkg_version": "1.0-12231", "rev": 12231},
        ]
        view = server._opt_pkg_view()
        self.assertEqual(len(view["builds"]), 1)
        self.assertEqual(view["builds"][0]["build"], "rev:12231")
        self.assertEqual(view["builds"][0]["arches"], {"x86_64": ["deb", "rpm"]})

    def test_legacy_package_with_version_label_is_migrated(self):
        pdir = os.path.join(_TEST_DATA_DIR, "agent_packages")
        os.makedirs(pdir, exist_ok=True)
        fp = os.path.join(pdir, "legacy.rpm")
        with open(fp, "wb") as f:
            f.write(b"x")
        server._OPT_STORE["agent_packages"] = [{
            "id": "pkg_legacy", "name": "deepflow-agent", "version": "V6.6.9",
            "arch": "x86_64", "format": "rpm",
            "pkg_version": "1.0-5298.systemd",
            "filename": "a.rpm", "stored": "legacy.rpm",
            "size": 1, "sha256": "x",
        }]
        server._opt_pkg_init()
        rec = server._OPT_STORE["agent_packages"][0]
        self.assertNotIn("version", rec)
        self.assertEqual(rec["rev"], 5298)
        self.assertEqual(rec["build"], "rev:5298")
        view = server._opt_pkg_view()
        self.assertEqual(view["builds"][0]["label"], "1.0-5298.systemd")

    def test_delete(self):
        pdir = os.path.join(_TEST_DATA_DIR, "agent_packages")
        os.makedirs(pdir, exist_ok=True)
        fp = os.path.join(pdir, "test-delete.rpm")
        with open(fp, "wb") as f:
            f.write(b"x")
        server._OPT_STORE["agent_packages"] = [{
            "id": "pkg_r", "name": "deepflow-agent",
            "arch": "x86_64", "format": "rpm", "pkg_version": "1.0-1",
            "rev": 1, "filename": "a.rpm", "stored": "test-delete.rpm",
            "size": 1, "sha256": "x",
        }]
        with self.assertRaises(server.ApiError):
            server._opt_pkg_delete("missing")
        view = server._opt_pkg_delete("pkg_r")
        self.assertEqual(view["packages"], [])
        self.assertFalse(os.path.exists(fp))


class AgentInstallStartTests(unittest.TestCase):
    def _env(self):
        return {"id": "e1", "name": "env", "version": "v6"}

    def _rows(self, env, path):
        if "vtap-groups" in path:
            return [{"ID": 1, "NAME": "default", "SHORT_UUID": "g-default"}]
        return [{"IP": "10.0.0.1"}]

    def test_start_selects_build_and_packages(self):
        old = server._OPT_STORE.get("agent_packages")
        server._OPT_STORE["agent_packages"] = [
            {"id": "pkg_a", "name": "deepflow-agent", "arch": "x86_64",
             "format": "rpm", "pkg_version": "1.0-5298.systemd", "rev": 5298,
             "stored": "a.rpm", "size": 100},
            {"id": "pkg_b", "name": "deepflow-agent", "arch": "aarch64",
             "format": "rpm", "pkg_version": "1.0-5298.systemd", "rev": 5298,
             "stored": "b.rpm", "size": 100},
        ]
        captured = {}

        def fake_job_start(kind, env, title, worker, dry_run=False, meta=None):
            captured.update({"kind": kind, "title": title, "meta": meta,
                             "dry_run": dry_run})
            return {"id": "job1", "kind": kind, "title": title, "meta": meta}

        body = {
            "build": "rev:5298", "controllers": ["10.0.0.1"],
            "targets": [{"host": "127.0.0.1", "port": 22, "user": "root",
                         "password": "p"}],
            "force": True, "overwrite_config": False,
        }
        try:
            with mock.patch.object(server, "_opt_df_rows", side_effect=self._rows), \
                    mock.patch.object(server, "_opt_install_capabilities",
                                      return_value={"ready": True}), \
                    mock.patch.object(server, "_opt_job_start", side_effect=fake_job_start):
                out = server._opt_install_start(self._env(), body, "check")
        finally:
            server._OPT_STORE["agent_packages"] = old or []
        self.assertTrue(out["ok"])
        self.assertEqual(captured["kind"], "agent_install")
        self.assertEqual(captured["title"], "检测目标节点（不安装）")
        self.assertEqual(captured["meta"]["build"], "rev:5298")
        self.assertEqual(captured["meta"]["label"], "1.0-5298.systemd")
        self.assertEqual(sorted(captured["meta"]["package_ids"]), ["pkg_a", "pkg_b"])
        self.assertNotIn("version", captured["meta"])
        self.assertNotIn("password", json.dumps(captured["meta"]))

    def test_start_rejects_missing_or_unknown_build(self):
        old = server._OPT_STORE.get("agent_packages")
        server._OPT_STORE["agent_packages"] = []
        body = {"build": "rev:1", "controllers": ["10.0.0.1"],
                "targets": [{"host": "127.0.0.1", "port": 22, "user": "root",
                             "password": "p"}]}
        try:
            with mock.patch.object(server, "_opt_df_rows", side_effect=self._rows), \
                    mock.patch.object(server, "_opt_install_capabilities",
                                      return_value={"ready": True}):
                with self.assertRaises(server.ApiError) as ctx:
                    server._opt_install_start(self._env(), body, "check")
                self.assertIn("安装包", str(ctx.exception))
                with self.assertRaises(server.ApiError):
                    server._opt_install_start(self._env(), dict(body, build=""), "check")
        finally:
            server._OPT_STORE["agent_packages"] = old or []


class AgentInstallNodeGroupTests(unittest.TestCase):
    def setUp(self):
        self._old_groups = server._OPT_STORE.get("install_node_groups")
        server._OPT_STORE["install_node_groups"] = []

    def tearDown(self):
        server._OPT_STORE["install_node_groups"] = self._old_groups or []

    def test_node_group_crud_and_validation(self):
        out = server._opt_node_group_save({
            "name": "KVM 生产机", "note": "第一批",
            "nodes": [
                {"host": "10.0.0.1", "port": 22, "user": "root"},
                {"host": "10.0.0.2", "port": 2222, "user": "deploy"},
            ],
        })
        gid = out["group"]["id"]
        self.assertTrue(gid.startswith("ng_"))
        self.assertEqual(out["group"]["node_count"], 2)
        self.assertEqual(out["group"]["nodes"][1]["port"], 2222)
        # 无密码字段（节点组不保存密码）
        self.assertNotIn("password", out["group"])
        self.assertNotIn("password", out["group"]["nodes"][0])
        self.assertEqual(len(server._opt_node_groups_view()["groups"]), 1)

        # 更新节点与改名
        out2 = server._opt_node_group_save({
            "id": gid, "name": "KVM 生产机-改",
            "nodes": [{"host": "10.0.0.1", "port": 22, "user": "root"}],
        })
        self.assertEqual(out2["group"]["name"], "KVM 生产机-改")
        self.assertEqual(out2["group"]["node_count"], 1)
        self.assertEqual(out2["group"]["created_at"], out["group"]["created_at"])

        # 重名（不区分大小写）、空名、重复主机端口、非法 host/user/port
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_node_group_save({"name": "kvm 生产机-改", "nodes": []})
        self.assertIn("已存在", str(ctx.exception))
        with self.assertRaises(server.ApiError):
            server._opt_node_group_save({"name": "  ", "nodes": []})
        with self.assertRaises(server.ApiError) as ctx:
            server._opt_node_group_save({"name": "x", "nodes": [
                {"host": "10.0.0.1", "port": 22, "user": "root"},
                {"host": "10.0.0.1", "port": 22, "user": "root"},
            ]})
        self.assertIn("重复", str(ctx.exception))
        for i, bad in enumerate((
            {"host": "bad host", "port": 22, "user": "root"},
            {"host": "10.0.0.1", "port": 0, "user": "root"},
            {"host": "10.0.0.1", "port": 22, "user": "root user"},
        )):
            with self.subTest(bad=bad):
                with self.assertRaises(server.ApiError):
                    server._opt_node_group_save({"name": "bad-%d" % i, "nodes": [bad]})

        # 删除
        res = server._opt_node_group_delete(gid)
        self.assertEqual(res["groups"], [])
        with self.assertRaises(server.ApiError):
            server._opt_node_group_delete(gid)

    def test_node_group_delete_blocked_while_running_job_uses_it(self):
        out = server._opt_node_group_save({"name": "running-group", "nodes": []})
        gid = out["group"]["id"]
        job_id = "opt_test_running_group"
        server._OPT_JOBS[job_id] = {
            "id": job_id, "kind": "agent_install", "status": "running",
            "meta": {"node_group": {"id": gid, "name": "running-group"}},
        }
        try:
            with self.assertRaises(server.ApiError) as ctx:
                server._opt_node_group_delete(gid)
            self.assertIn("正在被安装 / 检测任务使用", str(ctx.exception))
        finally:
            server._OPT_JOBS.pop(job_id, None)
        res = server._opt_node_group_delete(gid)
        self.assertEqual(res["groups"], [])


class AgentInstallRecordTests(unittest.TestCase):
    def setUp(self):
        self._old_groups = server._OPT_STORE.get("install_node_groups")
        self._old_pkgs = server._OPT_STORE.get("agent_packages")
        server._OPT_STORE["install_node_groups"] = []
        server._OPT_STORE["agent_packages"] = []
        self._rec_dir = server._OPT_INSTALL_RECORD_DIR
        self._old_jobs = list(server._OPT_JOBS.keys())
        shutil.rmtree(self._rec_dir, ignore_errors=True)
        os.makedirs(self._rec_dir, exist_ok=True)
        server._OPT_RECORD_SAVE_AT.clear()

    def tearDown(self):
        for jid in list(server._OPT_JOBS.keys()):
            if jid not in self._old_jobs:
                server._OPT_JOBS.pop(jid, None)
        server._OPT_STORE["install_node_groups"] = self._old_groups or []
        server._OPT_STORE["agent_packages"] = self._old_pkgs or []
        shutil.rmtree(self._rec_dir, ignore_errors=True)

    def _spec(self, dry_run=False):
        return {
            "build": "rev:12231", "label": "1.0-12231",
            "packages": [{"id": "pkg_a", "arch": "x86_64", "format": "deb",
                          "pkg_version": "1.0-12231", "rev": 12231,
                          "filename": "deepflow-agent-1.0-12231.systemd.deb",
                          "size": 100, "sha256": "abc123"}],
            "targets": [
                {"host": "10.0.0.1", "port": 22, "user": "root",
                 "password": "SuperSecret!", "sudo_password": "SudoSecret!"},
                {"host": "10.0.0.2", "port": 22, "user": "root",
                 "password": "SuperSecret!", "sudo_password": ""},
            ],
            "node_group": {"id": "ng_test", "name": "KVM 生产机", "note": "",
                           "nodes": [{"host": "10.0.0.1", "port": 22, "user": "root"},
                                     {"host": "10.0.0.2", "port": 22, "user": "root"}]},
            "config": {
                "group": {"id": 1, "name": "default", "short_uuid": "g-default"},
                "group_default": True, "controllers": ["10.0.0.9"],
                "controller_port": 30035, "yaml": "controller-ips:\n  - 10.0.0.9\n",
            },
            "force": False, "overwrite_config": True, "dry_run": dry_run,
            "title": "批量安装采集器 1.0-12231 · KVM 生产机",
            "env": {"id": "e1", "name": "测试环境"},
            "operator": "admin", "warnings": [], "started_at": 1000,
        }

    def _run_job(self, spec, node_results):
        saved = {"calls": []}

        def fake_node(target, plan, sp, log=None):
            saved["calls"].append(target["host"])
            if log:
                log("开始步骤 %s" % target["host"], "info")
                log("使用密码 %s 连接" % target["password"], "info")
            st, msg = node_results[target["host"]]
            if log:
                log("结果消息 %s" % msg, "ok" if st == "ok" else "error")
            return st, msg

        job = None
        with mock.patch.object(server, "_opt_agent_install_node", side_effect=fake_node):
            job = server._opt_job_start(
                "agent_install", {"id": "e1", "name": "测试环境"},
                spec["title"],
                lambda jid: server._opt_agent_install_worker(jid, spec),
                dry_run=bool(spec.get("dry_run")), meta={"build": spec["build"]})
            for _ in range(200):
                cur = server._opt_job_get(job["id"])
                if cur and cur.get("status") != "running":
                    break
                time.sleep(0.02)
        return job["id"], saved

    def test_install_job_creates_permanent_record_with_logs_and_no_passwords(self):
        spec = self._spec(dry_run=False)
        jid, saved = self._run_job(spec, {
            "10.0.0.1": ("ok", "安装完成；服务 active"),
            "10.0.0.2": ("skip", "已安装同版本且服务运行中；跳过"),
        })
        self.assertEqual(sorted(saved["calls"]), ["10.0.0.1", "10.0.0.2"])
        job = server._opt_job_get(jid)
        self.assertEqual(job["status"], "done")
        self.assertTrue(job.get("logs"), "job 应带实时 logs")
        self.assertIn("开始安装", " ".join(l["text"] for l in job["logs"]))

        rec = server._opt_record_get(jid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["id"], jid)
        self.assertEqual(rec["status"], "done")
        self.assertEqual(rec["node_group"]["name"], "KVM 生产机")
        self.assertEqual(rec["targets"], [
            {"host": "10.0.0.1", "port": 22, "user": "root"},
            {"host": "10.0.0.2", "port": 22, "user": "root"},
        ])
        self.assertEqual(rec["vtap_group"]["name"], "default")
        self.assertTrue(rec["vtap_group"]["default"])
        self.assertEqual(rec["controllers"], ["10.0.0.9"])
        self.assertEqual(rec["counts"], {"total": 2, "done": 2, "success": 1,
                                         "skipped": 1, "failed": 0})
        self.assertEqual([r["status"] for r in rec["results"]], ["ok", "skip"])
        self.assertTrue(rec["logs"])
        self.assertTrue(rec["finished_at"] >= rec["started_at"])
        self.assertFalse(rec["logs_truncated"])
        # 密码不进入记录 / 日志 / 任务 meta
        blob = json.dumps({"record": rec, "job": job}, ensure_ascii=False)
        self.assertNotIn("SuperSecret!", blob)
        self.assertNotIn("SudoSecret!", blob)
        self.assertNotIn("password", json.dumps(rec.get("targets"), ensure_ascii=False))
        self.assertNotIn("password", json.dumps(rec.get("node_group"), ensure_ascii=False))
        self.assertIn("***", " ".join(l["text"] for l in rec["logs"]))

        # 永久记录列表摘要
        lst = server._opt_record_list()
        self.assertEqual(len(lst), 1)
        self.assertEqual(lst[0]["id"], jid)
        self.assertEqual(lst[0]["package_label"], "1.0-12231")
        self.assertEqual(lst[0]["node_group"]["node_count"], 2)
        self.assertEqual(lst[0]["success"], 1)
        self.assertEqual(lst[0]["skipped"], 1)

    def test_failed_nodes_still_saved_as_done_record(self):
        spec = self._spec(dry_run=False)
        jid, _ = self._run_job(spec, {
            "10.0.0.1": ("fail", "检测到容器环境（docker）"),
            "10.0.0.2": ("fail", "SSH 登录 / 探测失败"),
        })
        rec = server._opt_record_get(jid)
        self.assertEqual(rec["status"], "done")
        self.assertEqual(rec["counts"]["failed"], 2)
        self.assertEqual(rec["counts"]["success"], 0)
        self.assertTrue(any(l["level"] == "error" for l in rec["logs"]))

    def test_check_job_does_not_create_permanent_record(self):
        spec = self._spec(dry_run=True)
        jid, _ = self._run_job(spec, {
            "10.0.0.1": ("ok", "检测通过"),
            "10.0.0.2": ("ok", "检测通过"),
        })
        self.assertIsNone(server._opt_record_get(jid))
        self.assertEqual(server._opt_record_list(), [])
        job = server._opt_job_get(jid)
        self.assertTrue(job.get("logs"), "检测任务也有实时日志")

    def test_light_job_list_hides_install_logs(self):
        spec = self._spec(dry_run=True)
        jid, _ = self._run_job(spec, {"10.0.0.1": ("ok", "ok"), "10.0.0.2": ("ok", "ok")})
        light = [j for j in server._opt_jobs_list("e1", 20, light=True) if j["id"] == jid]
        self.assertEqual(light[0]["logs"], [])
        full = server._opt_job_get(jid)
        self.assertTrue(full["logs"])

    def test_running_record_marked_interrupted_on_startup(self):
        rec = {
            "id": "opt_interrupted_test", "job_id": "opt_interrupted_test",
            "title": "批量安装采集器 x", "status": "running",
            "started_at": 1000, "finished_at": 0, "duration_ms": 0,
            "logs": [{"seq": 1, "ts": 1001, "node": "10.0.0.1", "level": "info",
                      "text": "开始安装"}],
            "results": [], "counts": {"total": 1, "done": 0, "success": 0,
                                      "skipped": 0, "failed": 0},
            "targets": [{"host": "10.0.0.1", "port": 22, "user": "root"}],
        }
        server._opt_record_save(rec, force=True)
        server._opt_record_init()
        got = server._opt_record_get("opt_interrupted_test")
        self.assertEqual(got["status"], "interrupted")
        self.assertGreater(got["finished_at"], 0)
        self.assertEqual(len(got["logs"]), 1)


class AgentInstallStartNodeGroupTests(unittest.TestCase):
    def setUp(self):
        self._old_groups = server._OPT_STORE.get("install_node_groups")
        self._old_pkgs = server._OPT_STORE.get("agent_packages")
        server._OPT_STORE["install_node_groups"] = []
        server._OPT_STORE["agent_packages"] = [
            {"id": "pkg_a", "name": "deepflow-agent", "arch": "x86_64",
             "format": "rpm", "pkg_version": "1.0-12231", "rev": 12231,
             "stored": "a.rpm", "size": 100},
        ]

    def tearDown(self):
        server._OPT_STORE["install_node_groups"] = self._old_groups or []
        server._OPT_STORE["agent_packages"] = self._old_pkgs or []

    def _rows(self, env, path):
        if "vtap-groups" in path:
            return [{"ID": 1, "NAME": "default", "SHORT_UUID": "g-default"}]
        return [{"IP": "10.0.0.9"}]

    def _group(self):
        return server._opt_node_group_save({
            "name": "KVM 生产机",
            "nodes": [{"host": "10.0.0.1", "port": 22, "user": "root"},
                      {"host": "10.0.0.2", "port": 2222, "user": "deploy"}],
        })["group"]

    def test_start_uses_node_group_shared_password_and_default_group(self):
        g = self._group()
        captured = {}

        def fake_job_start(kind, env, title, worker, dry_run=False, meta=None):
            captured.update({"kind": kind, "title": title, "meta": meta,
                             "dry_run": dry_run})
            return {"id": "opt_fake", "kind": kind, "title": title, "meta": meta}

        body = {
            "node_group": g["id"], "password": "SharedSecret!",
            "sudo_password": "SharedSudo!", "build": "rev:12231",
            "controllers": ["10.0.0.9"], "group": "",
            "force": True, "overwrite_config": False,
        }
        with mock.patch.object(server, "_opt_df_rows", side_effect=self._rows), \
                mock.patch.object(server, "_opt_install_capabilities",
                                  return_value={"ready": True}), \
                mock.patch.object(server, "_opt_job_start", side_effect=fake_job_start):
            out = server._opt_install_start({"id": "e1", "name": "env"}, body, "check")
        self.assertTrue(out["ok"])
        self.assertEqual(captured["kind"], "agent_install")
        self.assertEqual(captured["title"], "检测节点组 KVM 生产机")
        self.assertEqual(captured["meta"]["node_group"],
                         {"id": g["id"], "name": "KVM 生产机", "node_count": 2})
        self.assertEqual(captured["meta"]["target_count"], 2)
        self.assertNotIn("password", json.dumps(captured["meta"]))
        self.assertNotIn("SharedSecret!", json.dumps(captured["meta"]))

    def test_start_rejects_missing_or_empty_group_and_missing_password(self):
        g = self._group()
        base = {"node_group": g["id"], "password": "SharedSecret!",
                "build": "rev:12231", "controllers": ["10.0.0.9"]}
        with mock.patch.object(server, "_opt_df_rows", side_effect=self._rows), \
                mock.patch.object(server, "_opt_install_capabilities",
                                  return_value={"ready": True}):
            with self.assertRaises(server.ApiError) as ctx:
                server._opt_install_start({"id": "e1"}, dict(base, node_group="ng_missing"), "check")
            self.assertIn("节点组不存在", str(ctx.exception))
            with self.assertRaises(server.ApiError) as ctx:
                server._opt_install_start({"id": "e1"}, dict(base, node_group=""), "check")
            self.assertIn("至少填写一个目标节点", str(ctx.exception))
            with self.assertRaises(server.ApiError) as ctx:
                server._opt_install_start({"id": "e1"}, dict(base, password=""), "check")
            self.assertIn("请填写本次安装的登录密码", str(ctx.exception))
            with self.assertRaises(server.ApiError) as ctx:
                server._opt_install_start({"id": "e1"}, dict(base, password="a\nb"), "check")
            self.assertIn("登录密码无效", str(ctx.exception))
        # 空节点组
        empty = server._opt_node_group_save({"name": "空组", "nodes": []})["group"]
        with mock.patch.object(server, "_opt_df_rows", side_effect=self._rows), \
                mock.patch.object(server, "_opt_install_capabilities",
                                  return_value={"ready": True}):
            with self.assertRaises(server.ApiError) as ctx:
                server._opt_install_start({"id": "e1"}, dict(base, node_group=empty["id"]), "check")
            self.assertIn("还没有节点", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
