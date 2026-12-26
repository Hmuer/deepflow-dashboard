"""Non-destructive end-to-end smoke tests for the built Windows portable packages.

The tests run the real zip / single-file portable EXE from the built artifacts,
with ``DF_PORTABLE_HOME`` / ``PORT`` pointed at temporary directories and free
ports. They never register a service, touch the user's DeepFlow data, or open
a browser. Windows only. Run with the bundled Python 3.12:

    python windows/tests/smoke_windows_packages.py --version 0.309
"""

import argparse
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile


DEFAULT_PORT = 8787
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print("[PASS] " + message, flush=True)


def free_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def fetch(port, path="/api/landing", timeout=2.0):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status, response.read(1024 * 1024)
    finally:
        conn.close()


def wait_for(predicate, timeout=30.0, interval=0.15):
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            value = predicate()
            if value:
                return value
        except Exception as exc:
            last_error = exc
        time.sleep(interval)
    raise AssertionError("timed out waiting for condition (last error: %r)" % (last_error,))


def wait_health(port, version=None, timeout=35.0):
    def probe():
        status, body = fetch(port)
        if status != 200:
            return None
        info = json.loads(body.decode("utf-8"))
        if info.get("app") != "DeepFlow Dashboard":
            return None
        if version and info.get("version") != version:
            return None
        return info
    return wait_for(probe, timeout=timeout)


def wait_port_closed(port, timeout=15.0):
    def closed():
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.4)
        try:
            sock.connect(("127.0.0.1", port))
            return False
        except OSError:
            return True
        finally:
            sock.close()
    return wait_for(closed, timeout=timeout, interval=0.2)


def clean_env():
    env = os.environ.copy()
    for key in ("HOST", "PORT", "DF_DATA_DIR", "DF_OPEN_BROWSER", "DF_PORTABLE_HOME"):
        env.pop(key, None)
    env["DF_OPEN_BROWSER"] = "0"       # assertion runner must not pop up user browsers
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def write_json(path, payload):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def process_parent(pid):
    command = "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').ParentProcessId" % pid
    output = subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        stderr=subprocess.DEVNULL, timeout=15)
    return int(output.decode("ascii", "ignore").strip())


def kill_runtime(root):
    """Forcibly stop the test-only launcher tree started from *root*."""
    runtime_path = os.path.join(root, "portable.runtime.json")
    if not os.path.exists(runtime_path):
        return
    runtime = read_json(runtime_path)
    launcher_pid = int(runtime["pid"])
    try:
        cmd_pid = process_parent(launcher_pid)
    except Exception:
        cmd_pid = launcher_pid
    subprocess.run(["taskkill.exe", "/PID", str(cmd_pid), "/T", "/F"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
    wait_port_closed(runtime["port"])


def wait_runtime(root, timeout=35.0):
    path = os.path.join(root, "portable.runtime.json")
    return wait_for(lambda: read_json(path) if os.path.exists(path) else None, timeout=timeout)


def run_cmd(root, env, timeout=20):
    return subprocess.run(["cmd.exe", "/d", "/c", "start.bat"], cwd=root, env=env,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout, creationflags=CREATE_NO_WINDOW)


def test_zip(zip_path, expected_version, base):
    print("\n=== portable zip ===", flush=True)
    extracted = os.path.join(base, "ZIP 便携 & 样例")
    os.makedirs(extracted)
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        bad = archive.testzip()
        archive.extractall(extracted)
    check(bad is None, "zip CRC check passes")
    roots = sorted({name.split("/", 1)[0] for name in names})
    check(len(roots) == 1, "zip has one top-level directory: %s" % roots[0])
    check(not any(n.endswith(".json.example") for n in names), "zip contains no *.example templates")
    root = os.path.join(extracted, roots[0])
    with open(os.path.join(root, "VERSION"), encoding="utf-8") as fh:
        check(fh.read().strip() == expected_version, "zip VERSION is %s" % expected_version)
    with open(os.path.join(root, "start.bat"), "rb") as fh:
        raw = fh.read()
    check(all(b < 128 for b in raw) and b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b""),
          "start.bat is ASCII with CRLF line endings")
    check(b"portable_launcher.py" in raw and b"server.py" not in raw,
          "start.bat delegates to portable_launcher.py")
    check(os.path.isfile(os.path.join(root, "windows", "portable_launcher.py")),
          "zip contains portable_launcher.py")

    env = clean_env()
    port = free_port()
    env["PORT"] = str(port)
    log_path = os.path.join(base, "zip-first.log")
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(["cmd.exe", "/d", "/c", "start.bat"], cwd=root, env=env,
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=CREATE_NO_WINDOW)
        try:
            info = wait_health(port, expected_version)
            check(info["app"] == "DeepFlow Dashboard", "zip server is healthy on custom PORT %d" % port)
            runtime = wait_runtime(root)
            child_pid = runtime["child_pid"]
            check(runtime["port"] == port and runtime["version"] == expected_version,
                  "runtime state records the active launcher child and port")
            data_dir = os.path.join(root, "data")
            settings = read_json(os.path.join(data_dir, "settings.json"))
            environments = read_json(os.path.join(data_dir, "environments.json"))
            check(settings.get("exclude_services") == ["kube*", "*dns*"],
                  "zip first run initializes settings.json with default exclusions")
            check(environments == {"envs": [], "active": None},
                  "zip first run initializes empty environments.json")
            check(not os.path.exists(os.path.join(root, "settings.json.example")),
                  "zip runtime directory has no config templates")

            second = run_cmd(root, env, timeout=15)
            output = second.stdout.decode("utf-8", "replace")
            check(second.returncode == 0 and "already running" in output,
                  "second start.bat invocation exits quickly and reports the existing instance")
            check(read_runtime_pid(root) == runtime["pid"], "second invocation did not replace the launcher")
            check(wait_health(port, expected_version)["version"] == expected_version,
                  "existing zip server still answers after second invocation")
            check(child_pid == read_json(os.path.join(root, "portable.runtime.json"))["child_pid"],
                  "no second server process replaced the original child")
        finally:
            kill_runtime(root)
            try:
                proc.wait(timeout=10)
            except Exception:
                pass
    check(wait_port_closed(port), "zip server stops after its test process tree is closed")
    # 强制结束测试进程会留下运行时 sidecar；重新启动必须能忽略陈旧状态。
    port2 = free_port()
    env["PORT"] = str(port2)
    log2 = os.path.join(base, "zip-recover.log")
    with open(log2, "wb") as log:
        proc = subprocess.Popen(["cmd.exe", "/d", "/c", "start.bat"], cwd=root, env=env,
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=CREATE_NO_WINDOW)
        try:
            wait_health(port2, expected_version)
            check(wait_runtime(root)["port"] == port2, "zip recovers from stale runtime state after forced exit")
        finally:
            kill_runtime(root)
            try:
                proc.wait(timeout=10)
            except Exception:
                pass

    # Bad PORT must fail before any server starts; the pipe newline releases PAUSE.
    for sidecar in ("portable.runtime.json", "portable.port"):
        sidecar_path = os.path.join(root, sidecar)
        if os.path.exists(sidecar_path):
            os.remove(sidecar_path)
    bad_env = clean_env()
    bad_env["PORT"] = "not-a-port"
    bad = subprocess.run(["cmd.exe", "/d", "/c", "start.bat"], cwd=root, env=bad_env, input=b"\r\n",
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15,
                         creationflags=CREATE_NO_WINDOW)
    bad_out = bad.stdout.decode("utf-8", "replace")
    check("PORT must be a number from 1 to 65535" in bad_out, "invalid PORT prints a clear error and pauses")
    check(not os.path.exists(os.path.join(root, "portable.runtime.json")),
          "invalid PORT does not leave runtime state or start a server")

    # A foreign listener must not be mistaken for DeepFlow, and must not trigger a second server.
    foreign = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    foreign.bind(("127.0.0.1", 0))
    foreign.listen(1)
    occupied_port = foreign.getsockname()[1]
    try:
        occ_env = clean_env()
        occ_env["PORT"] = str(occupied_port)
        occ = subprocess.run(["cmd.exe", "/d", "/c", "start.bat"], cwd=root, env=occ_env, input=b"\r\n",
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15,
                             creationflags=CREATE_NO_WINDOW)
        occ_out = occ.stdout.decode("utf-8", "replace")
        check("already in use by another program" in occ_out,
              "foreign listener on PORT is reported distinctly (not treated as DeepFlow)")
    finally:
        foreign.close()


def read_runtime_pid(root):
    return read_json(os.path.join(root, "portable.runtime.json"))["pid"]


def test_portable_exe(exe_path, expected_version, base, legacy_dir=None):
    print("\n=== single-file portable EXE ===", flush=True)
    target = os.path.join(base, "单文件 便携 & 验收")
    if legacy_dir:
        shutil.copytree(legacy_dir, target)
        print("Using a copy of legacy extraction: %s" % legacy_dir, flush=True)
    env = clean_env()
    env["DF_PORTABLE_HOME"] = target
    port = free_port()
    env["PORT"] = str(port)

    def launch(target_port):
        started = time.monotonic()
        proc = subprocess.Popen([exe_path], env=env)
        code = proc.wait(timeout=60)
        check(code == 0, "portable EXE launcher exits 0 (%.2fs)" % (time.monotonic() - started))
        return wait_health(target_port, expected_version)

    if legacy_dir:
        info = launch(port)
        check(read_json(os.path.join(target, "portable.runtime.json"))["version"] == expected_version,
              "legacy 0.307 extraction upgraded and became healthy")
    else:
        info = launch(port)
    with open(os.path.join(target, "VERSION"), encoding="utf-8") as fh:
        check(fh.read().strip() == expected_version, "EXE extracted the expected version")
    with open(os.path.join(target, "portable.version"), encoding="utf-8") as fh:
        check(fh.read().strip() == expected_version, "portable.version marker updated")
    check(not os.path.exists(os.path.join(target, "settings.json.example")),
          "upgrade removes legacy root *.example templates")
    check(os.path.isfile(os.path.join(target, "windows", "portable_launcher.py")),
          "EXE extracted portable_launcher.py")
    settings = read_json(os.path.join(target, "data", "settings.json"))
    check(settings.get("exclude_services") == ["kube*", "*dns*"],
          "portable EXE initializes valid settings.json")
    env_check = read_json(os.path.join(target, "data", "environments.json"))
    check(env_check == {"envs": [], "active": None}, "portable EXE initializes environments.json")
    runtime = wait_runtime(target)
    original_pid = runtime["pid"]
    check(runtime["port"] == port and runtime["child_pid"] > 0, "portable EXE runtime state is valid")
    try:
        # Same-version double click: NSIS fast path -> start.bat -> launcher mutex opens existing page.
        second = subprocess.Popen([exe_path], env=env)
        check(second.wait(timeout=30) == 0, "second portable EXE launch exits successfully")
        time.sleep(1.0)
        check(read_runtime_pid(target) == original_pid, "same-version relaunch keeps the original instance")
        check(wait_health(port, expected_version)["version"] == expected_version,
              "original portable server remains healthy")

        # Preserve data while an older marker forces the NSIS update path.
        settings["_acceptance_marker"] = {"keep": True, "text": "升级保留"}
        write_json(os.path.join(target, "data", "settings.json"), settings)
        keep_path = os.path.join(target, "data", "keep.txt")
        with open(keep_path, "w", encoding="utf-8") as fh:
            fh.write("keep across upgrade\n")
        kill_runtime(target)
        wait_port_closed(port)
        with open(os.path.join(target, "portable.version"), "w", encoding="ascii") as fh:
            fh.write("0.307")
        os.remove(os.path.join(target, "windows", "portable_launcher.py"))
        with open(os.path.join(target, "settings.json.example"), "w", encoding="ascii") as fh:
            fh.write("legacy leftover")
        port2 = free_port()
        env["PORT"] = str(port2)
        launch(port2)
        check(read_runtime_pid(target) != original_pid, "upgrade launches a fresh portable launcher")
        check(os.path.isfile(os.path.join(target, "windows", "portable_launcher.py")),
              "update restores missing program files even if the version marker was stale")
        check(read_json(os.path.join(target, "portable.runtime.json"))["port"] == port2,
              "updated portable EXE runs on the newly requested PORT")
        with open(keep_path, encoding="utf-8") as fh:
            check(fh.read() == "keep across upgrade\n", "upgrade preserves arbitrary data files")
        updated = read_json(os.path.join(target, "data", "settings.json"))
        check(updated.get("_acceptance_marker") == {"keep": True, "text": "升级保留"},
              "upgrade preserves existing user settings including Unicode")
    finally:
        kill_runtime(target)


def main():
    if os.name != "nt":
        print("These smoke tests use Windows cmd/NSIS/taskkill and must run on Windows.", file=sys.stderr)
        return 2
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(here))
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default=open(os.path.join(root, "VERSION"), encoding="utf-8").read().strip())
    parser.add_argument("--dist", default=os.path.join(root, "dist"))
    parser.add_argument("--legacy-dir", default="", help="copy of an older %%LOCALAPPDATA%%\\DeepFlowDashboard to upgrade")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--skip-zip", action="store_true")
    parser.add_argument("--skip-exe", action="store_true")
    args = parser.parse_args()
    zip_path = os.path.join(args.dist, "deepflow-dashboard-%s-windows.zip" % args.version)
    exe_path = os.path.join(args.dist, "DeepFlowDashboard-Portable-%s.exe" % args.version)
    base = tempfile.mkdtemp(prefix="DeepFlow 验收 & ")
    print("Test sandbox: %s" % base, flush=True)
    ok = False
    active = None
    try:
        if not args.skip_zip:
            active = os.path.join(base, "ZIP 便携 & 样例")
            test_zip(zip_path, args.version, base)
            shutil.rmtree(active, ignore_errors=True)
        if not args.skip_exe:
            legacy = args.legacy_dir or None
            if legacy and not os.path.isdir(legacy):
                raise AssertionError("legacy directory not found: %s" % legacy)
            test_portable_exe(exe_path, args.version, base, legacy)
        ok = True
        print("\nAll portable package smoke tests passed.", flush=True)
        return 0
    finally:
        if ok and not args.keep:
            shutil.rmtree(base, ignore_errors=True)
        else:
            print("Test sandbox kept for diagnosis: %s" % base, file=sys.stderr, flush=True)


if __name__ == "__main__":
    sys.exit(main())
