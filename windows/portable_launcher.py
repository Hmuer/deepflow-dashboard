"""DeepFlow Dashboard portable runtime supervisor.

这两类便携交付物共用本启动器：

* 单文件便携 exe：NSIS 静默解压后运行 ``start.bat``；
* 便携 zip：解压后直接运行 ``start.bat``。

启动器负责校验端口、以原子方式补齐首次配置、用命名互斥量保证同一目录只运行
一个实例，并在已有实例时直接打开现有页面而不是再起一个必然绑定失败的进程。
服务真正就绪（/api/landing 返回本版本）后才打开浏览器。只依赖 Python 标准库，
不修改全局 Python、不注册服务、不写注册表。
"""

import ctypes
import errno
import hashlib
import http.client
import json
import os
import socket
import subprocess
import sys
import time
import webbrowser


APP_NAME = "DeepFlow Dashboard"
DEFAULT_PORT = 8787
DEFAULT_HOST = "127.0.0.1"
RUNTIME_FILE = "portable.runtime.json"
RUNTIME_PORT_FILE = "portable.port"
READY_TIMEOUT = 30.0
ERROR_ALREADY_EXISTS = 183

# 配置只需保留业务默认值；阈值、SMTP 等缺省值由 server.py 在加载时补齐。
DEFAULT_FILES = {
    "settings.json": {"exclude_services": ["kube*", "*dns*"]},
    "environments.json": {"envs": [], "active": None},
}


class LauncherError(Exception):
    """可直接展示给用户的启动前错误。"""


def app_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def app_version(root):
    try:
        with open(os.path.join(root, "VERSION"), "r", encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def env_flag(name, default):
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() not in ("0", "false", "no", "off")


def parse_port(raw=None):
    """返回合法端口；空值使用便携版默认 8787，绝不把非数字传给 server。"""
    if raw is None:
        raw = os.environ.get("PORT", "")
    raw = str(raw).strip()
    if not raw:
        return DEFAULT_PORT
    if not raw.isascii() or not raw.isdigit():
        raise LauncherError("PORT must be a number from 1 to 65535 (got %r)." % raw)
    port = int(raw, 10)
    if port < 1 or port > 65535:
        raise LauncherError("PORT must be a number from 1 to 65535 (got %r)." % raw)
    return port


def get_host():
    host = os.environ.get("HOST", "").strip() or DEFAULT_HOST
    if any(ch.isspace() or ord(ch) < 32 for ch in host):
        raise LauncherError("HOST must not contain whitespace or control characters (got %r)." % host)
    return host


def get_data_dir(root):
    configured = os.environ.get("DF_DATA_DIR", "").strip()
    return os.path.abspath(configured) if configured else os.path.join(root, "data")


def probe_host(host):
    """0.0.0.0 / :: 是监听地址，不一定是可访问地址，探测时改走回环。"""
    if host in ("0.0.0.0", ""):
        return "127.0.0.1"
    if host in ("::", "::0"):
        return "::1"
    return host


def ensure_data_dir(data_dir):
    """创建数据目录与最小可用默认配置；已有文件（包括损坏文件）一律不覆盖。"""
    try:
        os.makedirs(data_dir, exist_ok=True)
    except OSError as exc:
        raise LauncherError("cannot create data directory %s: %s" % (data_dir, exc))
    created = []
    for name, payload in DEFAULT_FILES.items():
        path = os.path.join(data_dir, name)
        if os.path.exists(path):
            continue
        tmp = "%s.tmp.%d" % (path, os.getpid())
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
            created.append(name)
        except OSError as exc:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise LauncherError("cannot initialize %s: %s" % (path, exc))
    return created


def landing_info(host, port, timeout=1.0):
    """若 host:port 正在提供 DeepFlow Dashboard，则返回 /api/landing 的 JSON。"""
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", "/api/landing", headers={"Accept": "application/json",
                                                    "User-Agent": "DeepFlow-Dashboard-Portable"})
        response = conn.getresponse()
        if response.status != 200:
            return None
        body = response.read(256 * 1024)
        info = json.loads(body.decode("utf-8"))
        if isinstance(info, dict) and info.get("app") == APP_NAME:
            return info
    except Exception:
        return None
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return None


def port_is_open(host, port, timeout=0.6):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class InstanceMutex(object):
    """Windows 命名互斥量；进程存活期间保持句柄，退出/崩溃时由内核自动释放。"""

    def __init__(self, root):
        canonical = os.path.normcase(os.path.realpath(root))
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]
        self.name = "Local\\DeepFlowDashboard.Portable." + digest
        self.handle = None
        self.already_exists = False
        if os.name == "nt":
            from ctypes import wintypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
            kernel32.CreateMutexW.restype = wintypes.HANDLE
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL
            handle = kernel32.CreateMutexW(None, False, self.name)
            error = ctypes.get_last_error()
            if not handle:
                raise OSError(error, "CreateMutexW failed: %s" % self.name)
            self.handle = handle
            self.already_exists = error == ERROR_ALREADY_EXISTS
            self._kernel32 = kernel32
        else:
            # 非 Windows 仅用于开发机单元测试/调试。正式便携版只发布 Windows。
            lock_path = os.path.join(root, ".portable.lock")
            self._fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                import fcntl
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                self.already_exists = True

    def close(self):
        if os.name == "nt":
            if self.handle:
                self._kernel32.CloseHandle(self.handle)
                self.handle = None
        else:
            if getattr(self, "_fd", None) is not None:
                try:
                    os.close(self._fd)
                finally:
                    self._fd = None


def read_runtime(root):
    try:
        with open(os.path.join(root, RUNTIME_FILE), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and isinstance(data.get("port"), int) and 1 <= data["port"] <= 65535:
            return data
    except Exception:
        pass
    return None


def write_runtime(root, port, url, version, child_pid):
    data = {"pid": os.getpid(), "child_pid": child_pid, "port": port, "url": url,
            "version": version, "started_at": round(time.time(), 3)}
    path = os.path.join(root, RUNTIME_FILE)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
        # NSIS 升级前只能用简单文本读取旧实例的真实端口（PORT 可被用户覆盖）。
        with open(os.path.join(root, RUNTIME_PORT_FILE), "w", encoding="ascii", newline="\n") as fh:
            fh.write("%d\n" % port)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        # 运行时状态仅用于让第二次双击找到已运行实例的端口；写失败不阻止启动。
        return False
    return True


def remove_runtime(root):
    path = os.path.join(root, RUNTIME_FILE)
    data = read_runtime(root)
    if data is None or data.get("pid") == os.getpid():
        for candidate in (path, os.path.join(root, RUNTIME_PORT_FILE)):
            try:
                os.remove(candidate)
            except OSError:
                pass


def open_browser(url):
    try:
        return bool(webbrowser.open(url))
    except Exception:
        return False


def wait_ready(host, port, timeout, process=None, version=""):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            return None
        info = landing_info(host, port)
        if info is not None and (not version or str(info.get("version") or "") == version):
            return info
        time.sleep(0.15)
    return None


def _existing_url(root, host, port, timeout=6.0):
    runtime = read_runtime(root)
    wait_port = runtime["port"] if runtime else port
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        candidate = read_runtime(root)
        wait_port = candidate["port"] if candidate else wait_port
        info = landing_info(host, wait_port)
        if info is not None:
            return "http://127.0.0.1:%d/" % wait_port
        time.sleep(0.15)
    # 互斥量仍在但现有实例尚未就绪：仍打开它声明的端口，不再启动第二个进程。
    return "http://127.0.0.1:%d/" % wait_port


def run(root=None, browser=None):
    root = os.path.abspath(root or app_root())
    browser = env_flag("DF_OPEN_BROWSER", True) if browser is None else browser
    version = app_version(root)
    data_dir = get_data_dir(root)
    server_py = os.path.join(root, "server.py")
    if not os.path.isfile(server_py):
        raise LauncherError("server.py not found next to the launcher: %s" % server_py)

    mutex = InstanceMutex(root)
    process = None
    rc = 1
    try:
        if mutex.already_exists:
            port = parse_port()
            host = probe_host(get_host())
            url = _existing_url(root, host, port)
            if browser:
                open_browser(url)
            print("DeepFlow Dashboard is already running: %s" % url, flush=True)
            return 0

        port = parse_port()
        host = get_host()
        probe = probe_host(host)
        # 句柄已拿到但父启动器被强制结束时，Python 子进程可能还活着。必须先探测
        # TCP 是否可连接，再识别 HTTP：只看 HTTP 会因超时关闭连接，随后 Windows
        # 对不响应的外部监听端口可能短暂拒绝重连，导致把占用误判为空闲。
        if port_is_open(probe, port):
            info = landing_info(probe, port)
            if info is not None:
                url = "http://127.0.0.1:%d/" % port
                if browser:
                    open_browser(url)
                print("DeepFlow Dashboard is already running: %s" % url, flush=True)
                return 0
            raise LauncherError(
                "port %d on %s is already in use by another program. Close it, or run "
                "\"set PORT=8788\" before start.bat and try again." % (port, host))

        created = ensure_data_dir(data_dir)
        env = os.environ.copy()
        env["PORT"] = str(port)
        env["HOST"] = host
        env["DF_DATA_DIR"] = data_dir
        env["PYTHONUTF8"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.pop("DF_OPEN_BROWSER", None)  # 由启动器在健康检查通过后只打开一次
        print("DeepFlow Dashboard %s" % version, flush=True)
        print("URL: http://127.0.0.1:%d/" % port, flush=True)
        print("Data: %s" % data_dir, flush=True)
        if created:
            print("Initialized: %s" % ", ".join(created), flush=True)
        print("Close this window to stop DeepFlow Dashboard.", flush=True)
        print("", flush=True)
        process = subprocess.Popen([sys.executable, server_py], cwd=root, env=env)
        url = "http://127.0.0.1:%d/" % port
        write_runtime(root, port, url, version, process.pid)
        ready = wait_ready(probe, port, READY_TIMEOUT, process=process, version=version)
        if ready is not None:
            if browser:
                open_browser(url)
        else:
            code = process.poll()
            if code is None:
                print("DeepFlow Dashboard did not answer its health check within %d seconds; "
                      "see the messages above and the window/data logs." % int(READY_TIMEOUT),
                      file=sys.stderr, flush=True)
            elif code != 0:
                print("DeepFlow Dashboard failed to start (exit code %s)." % code,
                      file=sys.stderr, flush=True)
        try:
            rc = process.wait()
        except KeyboardInterrupt:
            # Ctrl+C 会同时发给控制台里的父子进程；子进程自行优雅退出，超时才兜底终止。
            try:
                process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
            rc = 0
        if rc < 0:
            rc = 1
        return rc
    finally:
        if process is not None:
            remove_runtime(root)
        mutex.close()


def main(argv=None):
    # 控制台 cp65001 下保证中文路径/错误正常；不支持时忽略。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    try:
        return run()
    except LauncherError as exc:
        print("DeepFlow Dashboard could not start: %s" % exc, file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        print("DeepFlow Dashboard launcher error: %s" % exc, file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
