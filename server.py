"""DeepFlow health dashboard — multi-environment edition.

Stdlib-only server. Environments (host/port/auth) are stored in
environments.json next to this file and can be managed from the page.

Run:
    python server.py            # http://127.0.0.1:8787
Optional seed env vars (only used on first run):
    DF_BASE, DF_USER, DF_PASS
"""
import base64
import csv
import datetime
import fnmatch
import hashlib
import io
import ipaddress
import json
import os
import re
import shlex
import shutil
import socket
import ssl
import statistics
import struct
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from collections import Counter, OrderedDict, defaultdict
from concurrent.futures import Future, ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn


class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    # Python 3.6 兼容：标准库从 3.7 才提供同名类；该定义与 3.7+ 的实现等价。
    daemon_threads = True

ROOT = os.path.dirname(os.path.abspath(__file__))
# 运行时可写数据目录：默认与代码同目录（Linux systemd 行为不变）；
# Windows 安装到 Program Files 时用 DF_DATA_DIR 指到 ProgramData。
DATA_DIR = os.path.abspath(os.environ.get("DF_DATA_DIR") or ROOT)
if DATA_DIR != ROOT:
    os.makedirs(DATA_DIR, exist_ok=True)
STATIC = os.path.join(ROOT, "static")
ENV_FILE = os.path.join(DATA_DIR, "environments.json")
PORT = int(os.environ.get("PORT", "8787"))
HOST = os.environ.get("HOST", "127.0.0.1")
CTX = ssl.create_default_context()
SERVICE_NAME = os.environ.get("DF_SERVICE_NAME", "").strip()
SERVICE_CONTROL_SCRIPT = os.path.join(ROOT, "windows", "service-control.ps1")
_SERVICE_ACTION_LOCK = threading.Lock()
_SERVICE_ACTION_AT = [0.0]
_PROCESS_STARTED_AT = round(time.time(), 3)

# 异常检测阈值（页面「系统设置 → 异常阈值设置」里可改，保存到 settings.json）
# 绝对量级下限是为了避免低流量业务里 1ms→8ms 的 P95、280→53/min 的请求波动刷屏。
DEFAULT_THRESHOLDS = {
    "err_ratio": 1.5, "err_z": 3.5, "err_delta_pp": 0.5,
    "p95_ratio": 1.6, "p95_min_ms": 100.0, "p95_delta_ms": 50.0,
    "req_min_base": 1000.0, "req_low": 0.5, "req_high": 1.6,
    "tout_ratio": 2.2, "tout_min": 10.0, "tout_delta": 10.0,
    "retr_ratio": 1.8, "retr_min_pct": 0.5,
}
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")


def load_settings():
    th = dict(DEFAULT_THRESHOLDS)
    saved_all = {}
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            saved_all = json.load(f) or {}
        saved = saved_all.get("thresholds") or {}
        for k, v in saved.items():
            if k in th and isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
                th[k] = float(v)
    except Exception:
        pass
    ex = [str(x).strip() for x in (saved_all.get("exclude_services") or []) if str(x).strip()]
    out = dict(saved_all)          # 保留 alert_push / report_mail / auth 等其它配置
    out["thresholds"] = th
    out["exclude_services"] = ex
    return out


_PERSIST_LOCK = threading.Lock()
_CACHE_CFG_VER = 0


def save_settings():
    global _CACHE_CFG_VER
    with _PERSIST_LOCK:
        tmp = SETTINGS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(SETTINGS, f, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS_FILE)
        _CACHE_CFG_VER += 1


SETTINGS = load_settings()

INSPECTION_FILE = os.path.join(DATA_DIR, "inspections.json")
INSPECTION_DIR = os.path.join(DATA_DIR, "inspection_runs")
os.makedirs(INSPECTION_DIR, exist_ok=True)
_INSPECTION_LOCK = threading.RLock()
_INSPECTION_CFG_LOCK = threading.RLock()
_INSPECTION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
DEFAULT_INSPECTION_SSH_COMMANDS = [
    {"name": "时间同步",
     "command": "timedatectl show -p NTPSynchronized --value 2>/dev/null | grep -qx yes"},
    {"name": "根分区使用率",
     "command": "df -P / | awk 'NR==2 {print $5; exit ($5+0 < 90 ? 0 : 1)}'"},
    {"name": "系统负载",
     "command": "awk -v c=\"$(nproc)\" '{print $1 \"/\" c; exit ($1 < c*0.8 ? 0 : 1)}' /proc/loadavg"},
    {"name": "DeepFlow 服务", "command": "systemctl is-active deepflow-server"},
    {"name": "内核版本", "command": "uname -r"},
]
# 巡检清单「检查方式」：api=Web API（DeepFlow HTTP 接口查询），ssh=服务器命令巡检，
# manual=平台不自动采集、需人工确认，api+local=Web API 与本地环境配置共同判定。
INSPECTION_CHECK_METHOD_LABELS = {
    "api": "Web API",
    "ssh": "SSH",
    "kubectl": "kubectl",
    "manual": "人工确认",
    "local": "本地配置",
    "api+local": "Web API + 本地",
}
INSPECTION_SERVER_CHECK_KEYS = {
    "时间同步": ("时间同步", "NTP", "ntp"),
    "MySQL数据库备份是否正常": ("MySQL", "mysql", "备份"),
}


def _inspection_normalize(c):
    c = c if isinstance(c, dict) else {}
    def clamp(v, lo, hi, d):
        try:
            n = int(v)
        except Exception:
            n = d
        return max(lo, min(hi, n))

    raw_cmds = c.get("ssh_commands")
    if raw_cmds is None:
        cmds = [dict(x) for x in DEFAULT_INSPECTION_SSH_COMMANDS]
    else:
        cmds = []
        if isinstance(raw_cmds, list):
            for item in raw_cmds[:40]:
                if isinstance(item, dict):
                    name = str(item.get("name") or "").strip()[:80]
                    command = str(item.get("command") or "").strip()[:1000]
                elif isinstance(item, str) and "|" in item:
                    name, command = item.split("|", 1)
                    name = name.strip()[:80]
                    command = command.strip()[:1000]
                else:
                    continue
                if name and command:
                    cmds.append({"name": name, "command": command})
    mode = str(c.get("schedule_mode") or "interval").strip().lower()
    if mode not in ("interval", "weekly"):
        mode = "interval"
    weekday = clamp(c.get("weekday"), 0, 6, 0)
    raw_time = str(c.get("time") or "09:00").strip()
    try:
        parts = raw_time.split(":")
        hh, mm = int(parts[0]), int(parts[1])
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError
        clock = "%02d:%02d" % (hh, mm)
    except Exception:
        clock = "09:00"
    def stamp(v):
        try:
            return max(0, int(float(v)))
        except Exception:
            return 0
    return {
        "enabled": bool(c.get("enabled")),
        "schedule_mode": mode,
        "interval_minutes": clamp(c.get("interval_minutes"), 5, 43200, 60),
        "weekday": weekday,
        "time": clock,
        "window_minutes": clamp(c.get("window_minutes"), 5, 43200, 60),
        "interval_anchor": stamp(c.get("interval_anchor")),
        "next_run_at": stamp(c.get("next_run_at")),
        "ssh_commands": cmds,
    }


def _inspection_config():
    return _inspection_normalize(SETTINGS.get("inspection")
                                 if isinstance(SETTINGS, dict) else {})


def _inspection_config_save(cfg):
    with _INSPECTION_CFG_LOCK:
        SETTINGS["inspection"] = cfg
        save_settings()
    return cfg


def _inspection_next_weekly_at(weekday, hhmm, now_ts=None):
    """下一次每周定时时间（0=周一..6=周日，本地时区）。"""
    try:
        now_ts = int(time.time() if now_ts is None else now_ts)
        try:
            parts = str(hhmm or "09:00").split(":")
            hh, mm = int(parts[0]), int(parts[1])
        except Exception:
            hh, mm = 9, 0
        hh = max(0, min(23, hh))
        mm = max(0, min(59, mm))
        now = time.localtime(now_ts)
        days = (int(weekday or 0) - now.tm_wday) % 7
        target = time.mktime((now.tm_year, now.tm_mon,
                              now.tm_mday + days, hh, mm, 0, 0, 0, -1))
        if target <= now_ts:
            target = time.mktime((now.tm_year, now.tm_mon,
                                  now.tm_mday + days + 7, hh, mm, 0, 0, 0, -1))
        return int(target)
    except Exception:
        return int(time.time()) + 7 * 86400


def _inspection_schedule_reset(cfg, now_ts=None):
    now = int(time.time() if now_ts is None else now_ts)
    if not cfg.get("enabled"):
        cfg["next_run_at"] = 0
        cfg["interval_anchor"] = 0
        return cfg
    if cfg.get("schedule_mode") == "weekly":
        cfg["interval_anchor"] = 0
        cfg["next_run_at"] = _inspection_next_weekly_at(
            cfg.get("weekday"), cfg.get("time"), now)
    else:
        cfg["interval_anchor"] = now
        cfg["next_run_at"] = now + int(cfg.get("interval_minutes") or 60) * 60
    return cfg


def _inspection_schedule_advance(cfg, now_ts=None):
    now = int(time.time() if now_ts is None else now_ts)
    if not cfg.get("enabled"):
        cfg["next_run_at"] = 0
        return cfg
    if cfg.get("schedule_mode") == "weekly":
        cfg["interval_anchor"] = 0
        cfg["next_run_at"] = _inspection_next_weekly_at(
            cfg.get("weekday"), cfg.get("time"), now)
    else:
        if not cfg.get("interval_anchor"):
            cfg["interval_anchor"] = now
        cfg["next_run_at"] = now + int(cfg.get("interval_minutes") or 60) * 60
    return cfg


def _inspection_schedule_ensure(cfg, now_ts=None):
    now = int(time.time() if now_ts is None else now_ts)
    changed = False
    if not cfg.get("enabled"):
        if cfg.get("next_run_at"):
            cfg["next_run_at"] = 0
            changed = True
        if cfg.get("interval_anchor"):
            cfg["interval_anchor"] = 0
            changed = True
        return cfg, changed
    if not cfg.get("next_run_at"):
        _inspection_schedule_reset(cfg, now)
        return cfg, True
    if cfg.get("schedule_mode") == "interval" and not cfg.get("interval_anchor"):
        cfg["interval_anchor"] = now
        changed = True
    return cfg, changed


def _inspection_ssh_config(env):
    e = env if isinstance(env, dict) else {}
    try:
        port = int(e.get("sshPort") or 22)
    except Exception:
        port = 22
    return {
        "enabled": bool(e.get("sshEnabled")),
        "user": str(e.get("sshUser") or "root").strip() or "root",
        "port": max(1, min(65535, port)),
        "extra_hosts": [h for h in re.split(r"[\s,;]+",
                                            str(e.get("sshHosts") or "")) if h],
    }


def _inspection_kube_config(env):
    e = env if isinstance(env, dict) else {}
    return {
        "enabled": bool(e.get("kubeEnabled")),
        "host": str(e.get("kubeHost") or "").strip(),
        "kubectl": str(e.get("kubectlPath") or "kubectl").strip() or "kubectl",
        "kubeconfig": str(e.get("kubeconfigPath") or "/root/.kube/config").strip()
                      or "/root/.kube/config",
        "context": str(e.get("kubeContext") or "").strip(),
    }


def _inspection_server_command_matches(name, server):
    """返回巡检清单项命中的服务器命令 (host, command) 列表。"""
    keys = INSPECTION_SERVER_CHECK_KEYS.get(name)
    if not keys:
        return []
    matches = []
    for h in (server or {}).get("hosts") or []:
        for c in (h.get("commands") or []):
            nm = str(c.get("name") or "")
            if any(k in nm for k in keys):
                matches.append((h, c))
    return matches


def _inspection_infer_method(name, server):
    if name in INSPECTION_SERVER_CHECK_KEYS:
        return "ssh" if _inspection_server_command_matches(name, server) else "manual"
    if name == "授权 / 维保到期":
        # 旧记录没有 method 时按历史口径补为 api+local；新记录的 method 由检查项显式给出 api。
        return "api+local"
    return "api"


def _inspection_fill_methods(run):
    """为旧记录补齐检查方式，不改写历史文件。"""
    if not isinstance(run, dict):
        return run
    server = run.get("server") if isinstance(run.get("server"), dict) else {}
    checks = run.get("checks")
    if isinstance(checks, list):
        for chk in checks:
            if isinstance(chk, dict) and not chk.get("method"):
                chk["method"] = _inspection_infer_method(chk.get("name"), server)
    return run


def _inspection_run_meta(run):
    srv = run.get("server") if isinstance(run.get("server"), dict) else {}
    return {
        "id": run.get("id"),
        "env_id": run.get("env_id"),
        "env_name": run.get("env_name"),
        "generated_at": run.get("generated_at"),
        "trigger": run.get("trigger"),
        "minutes": run.get("minutes"),
        "window": run.get("window") or {},
        "summary": run.get("summary") or {},
        "server": {
            "enabled": bool(srv.get("enabled")),
            "attempted": bool(srv.get("attempted")),
            "reason": srv.get("reason") or "",
            "host_count": len(srv.get("hosts") or []),
            "ok_hosts": srv.get("ok_hosts") or 0,
            "failed_hosts": srv.get("failed_hosts") or 0,
            "skipped_hosts": srv.get("skipped_hosts") or 0,
        },
        "check_count": len(run.get("checks") or []),
    }


def _inspection_run_path(run_id):
    rid = str(run_id or "")
    if not _INSPECTION_ID_RE.match(rid):
        return ""
    return os.path.join(INSPECTION_DIR, rid + ".json")


def _inspection_write_run(run):
    path = _inspection_run_path(run.get("id"))
    if not path:
        return False
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(run, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return True


def _inspection_index_save(data):
    tmp = INSPECTION_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, INSPECTION_FILE)


def _inspection_index_load():
    if not os.path.exists(INSPECTION_FILE):
        return {"runs": {}}
    try:
        with open(INSPECTION_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {"runs": {}}
    if not isinstance(data, dict):
        return {"runs": {}}
    raw = data.get("runs")
    runs = {}
    changed = False
    if isinstance(raw, dict):
        for env_id, val in raw.items():
            if isinstance(val, dict):
                run = dict(val)
                if not run.get("id"):
                    run["id"] = "run_%s_%s" % (int(time.time() * 1000),
                                               uuid.uuid4().hex[:8])
                if not run.get("env_id"):
                    run["env_id"] = env_id
                if _inspection_write_run(run):
                    runs[env_id] = [_inspection_run_meta(run)]
                changed = True
            elif isinstance(val, list):
                runs[env_id] = val
        if changed:
            data = {"runs": runs}
            _inspection_index_save(data)
    return {"runs": runs}


def _inspection_get_run(env_id):
    with _INSPECTION_LOCK:
        data = _inspection_index_load()
        runs = (data.get("runs") or {}).get(env_id) or []
        for meta in runs:
            path = _inspection_run_path(meta.get("id"))
            if path and os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        run = json.load(f)
                    if isinstance(run, dict):
                        return _inspection_fill_methods(run)
                except Exception:
                    return None
        return None


def _inspection_get_history(env_id, limit=200):
    with _INSPECTION_LOCK:
        data = _inspection_index_load()
        runs = (data.get("runs") or {}).get(env_id) or []
        if limit and limit > 0:
            runs = runs[:limit]
        return list(runs)


def _inspection_get_run_by_id(env_id, run_id):
    path = _inspection_run_path(run_id)
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            run = json.load(f)
    except Exception:
        return None
    if not isinstance(run, dict) or run.get("env_id") != env_id:
        return None
    return _inspection_fill_methods(run)


def _inspection_put_run(run):
    with _INSPECTION_LOCK:
        if not run.get("id"):
            run["id"] = "run_%s_%s" % (int(time.time() * 1000),
                                       uuid.uuid4().hex[:8])
        if not _inspection_write_run(run):
            return
        data = _inspection_index_load()
        runs = data.get("runs")
        if not isinstance(runs, dict):
            runs = {}
        meta = _inspection_run_meta(run)
        lst = runs.get(run["env_id"])
        if not isinstance(lst, list):
            lst = []
        lst = [meta] + [m for m in lst if m.get("id") != meta.get("id")]
        runs[run["env_id"]] = lst
        data["runs"] = runs
        data["updated_at"] = int(time.time() * 1000)
        _inspection_index_save(data)


def _inspection_ssh_exec(host, user, port, command, timeout=15, max_stdout=4000):
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
           "-o", "StrictHostKeyChecking=accept-new", "-o", "LogLevel=ERROR",
           "-p", str(port), "%s@%s" % (user, host), command]
    t0 = time.time()
    try:
        # capture_output / text 是 3.7+ 参数；显式指定 UTF-8，避免 3.6 在 C locale 下解码失败。
        p = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, encoding="utf-8", errors="replace",
            timeout=timeout)
        out = p.stdout or ""
        return {"ok": p.returncode == 0, "exit_code": p.returncode,
                "stdout": out[:max_stdout],
                "truncated": len(out) > max_stdout,
                "stderr": (p.stderr or "")[:1500],
                "elapsed_ms": int((time.time() - t0) * 1000)}
    except subprocess.TimeoutExpired:
        return {"ok": False, "exit_code": None, "stdout": "",
                "truncated": False,
                "stderr": "超过 %s 秒未返回" % timeout,
                "elapsed_ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"ok": False, "exit_code": None, "stdout": "",
                "truncated": False,
                "stderr": str(e)[:800],
                "elapsed_ms": int((time.time() - t0) * 1000)}


def _inspection_ssh_hosts(env, out):
    cfg = _inspection_ssh_config(env)
    candidates = []
    for s in (out.get("servers") or []):
        h = str(s.get("ip") or s.get("host") or "").strip()
        if h:
            candidates.append(h)
    candidates.extend(cfg["extra_hosts"])
    hosts = []
    for h in candidates:
        if h not in hosts and re.match(r"^[A-Za-z0-9._:-]{1,253}$", h):
            hosts.append(h)
        if len(hosts) >= 30:
            break
    return hosts


def _run_ssh_inspection(env, hosts, commands):
    cfg = _inspection_ssh_config(env)
    base = {"enabled": bool(cfg["enabled"]), "attempted": False, "reason": "",
            "hosts": [], "ok_hosts": 0, "failed_hosts": 0, "skipped_hosts": 0}
    if not cfg["enabled"]:
        base["reason"] = "未启用服务器命令巡检（巡检设置中开启，并提前配置免密 SSH）"
        return base
    if not hosts:
        base["reason"] = "未发现可巡检的服务器主机（DeepFlow 未上报 server 主机 / 未配置额外主机）"
        return base
    if not commands:
        base["reason"] = "未配置服务器巡检命令"
        return base
    if not shutil.which("ssh"):
        base["reason"] = "运行环境未安装 ssh 客户端"
        return base
    if not re.match(r"^[A-Za-z0-9._-]{1,64}$", cfg["user"]):
        base["reason"] = "SSH 用户名格式无效"
        return base
    base["attempted"] = True

    def one(host):
        try:
            probe = _inspection_ssh_exec(host, cfg["user"], cfg["port"], "true", timeout=8)
            if not probe.get("ok"):
                return {"host": host, "user": cfg["user"], "port": cfg["port"],
                        "status": "skipped",
                        "error": (probe.get("stderr") or "SSH 连接失败")[:300],
                        "commands": []}
            rows = []
            for c in commands:
                res = _inspection_ssh_exec(host, cfg["user"], cfg["port"],
                                           c["command"], timeout=20)
                rows.append({"name": c["name"], "command": c["command"],
                             "ok": res["ok"], "exit_code": res["exit_code"],
                             "stdout": res["stdout"], "stderr": res["stderr"],
                             "elapsed_ms": res["elapsed_ms"]})
            return {"host": host, "user": cfg["user"], "port": cfg["port"],
                    "status": "ok" if all(r["ok"] for r in rows) else "bad",
                    "error": "", "commands": rows}
        except Exception as e:
            return {"host": host, "user": cfg["user"], "port": cfg["port"],
                    "status": "skipped", "error": str(e)[:300], "commands": []}

    with ThreadPoolExecutor(max_workers=min(8, len(hosts))) as pool:
        results = list(pool.map(one, hosts))
    base["hosts"] = results
    base["ok_hosts"] = sum(1 for r in results if r["status"] == "ok")
    base["failed_hosts"] = sum(1 for r in results if r["status"] == "bad")
    base["skipped_hosts"] = sum(1 for r in results if r["status"] == "skipped")
    if base["ok_hosts"] == 0 and base["failed_hosts"] == 0:
        base["reason"] = "免密 SSH 未配置或连接失败，服务器命令已跳过"
    elif base["skipped_hosts"]:
        base["reason"] = "部分主机免密 SSH 未配置或连接失败，已跳过这些主机"
    return base


def _inspection_kubectl_only(kube, args):
    parts = [shlex.quote(str(kube.get("kubectl") or "kubectl"))]
    parts += [shlex.quote(str(a)) for a in args]
    return " ".join(parts)


def _inspection_kube_command(kube, args):
    parts = [shlex.quote(str(kube.get("kubectl") or "kubectl"))]
    if kube.get("kubeconfig"):
        parts += ["--kubeconfig", shlex.quote(str(kube.get("kubeconfig")))]
    if kube.get("context"):
        parts += ["--context", shlex.quote(str(kube.get("context")))]
    parts += [shlex.quote(str(a)) for a in args]
    return " ".join(parts)


def _inspection_kube_label(kube):
    text = "DeepFlow 集群（执行节点 %s" % (kube.get("host") or "-")
    if kube.get("context"):
        text += "，context %s" % kube.get("context")
    return text + "）"


def _inspection_kube_test(kube, ssh_user, ssh_port):
    """在巡检设置中验证执行节点 SSH / kubectl / kubeconfig 权限。"""
    steps = []
    items = [
        ("kubectl 可用性", _inspection_kubectl_only(kube, ["version", "--client"]), 15),
        ("kubeconfig 读取 / 节点查询权限",
         _inspection_kube_command(kube, ["get", "nodes", "-o", "name",
                                         "--request-timeout=15s"]), 25),
        ("Pod 列表权限",
         _inspection_kube_command(kube, ["get", "pods", "-A", "-o", "name",
                                          "--request-timeout=20s"]), 35),
    ]
    for name, cmd, timeout in items:
        res = _inspection_ssh_exec(kube.get("host") or "", ssh_user, ssh_port,
                                   cmd, timeout=timeout, max_stdout=4000)
        steps.append({
            "name": name, "ok": bool(res.get("ok")),
            "exit_code": res.get("exit_code"),
            "stdout": res.get("stdout") or "",
            "stderr": res.get("stderr") or "",
            "elapsed_ms": res.get("elapsed_ms") or 0,
        })
    return {"ok": all(s["ok"] for s in steps), "steps": steps}


def _inspection_kube_cmd_error(prefix, res):
    if res.get("truncated"):
        msg = "kubectl 输出过大，已截断"
    else:
        msg = (res.get("stderr") or res.get("stdout") or "kubectl 执行失败").strip()
    return {
        "state": "unknown",
        "detail": "%s：%s。" % (prefix, msg[:400]),
        "action": "在「巡检设置」中检查执行节点、kubectl、kubeconfig、节点 SSH 免密；可用「测试 kubeconfig」确认权限。",
        "total": 0, "ready": 0, "not_ready": [],
        "abnormal": [],
    }


def _inspection_kube_nodes_result(res, kube):
    label = _inspection_kube_label(kube)
    if not res.get("ok") or res.get("truncated"):
        out = _inspection_kube_cmd_error("kubectl 节点查询失败", res)
        out["detail"] = label + "：" + out["detail"]
        return out
    try:
        data = json.loads(res.get("stdout") or "")
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ValueError("缺少 items")
    except Exception:
        out = _inspection_kube_cmd_error(
            "kubectl 节点查询失败", {"stderr": "返回不是有效 JSON"})
        out["detail"] = label + "：" + out["detail"]
        return out
    total = len(items)
    if not total:
        return {
            "state": "unknown", "detail": label + "：未获取到节点。",
            "action": "确认 kubeconfig 指向 DeepFlow Server 所在集群且账号有 get nodes 权限。",
            "total": 0, "ready": 0, "not_ready": [],
        }
    not_ready = []
    versions = Counter()
    for n in items:
        if not isinstance(n, dict):
            continue
        name = ((n.get("metadata") or {}).get("name") or "-")
        conditions = (n.get("status") or {}).get("conditions") or []
        ready = any(isinstance(c, dict)
                    and str(c.get("type")) == "Ready"
                    and str(c.get("status")).lower() == "true"
                    for c in conditions)
        if not ready:
            not_ready.append(name)
        ver = (((n.get("status") or {}).get("nodeInfo") or {})
               .get("kubeletVersion") or "未上报")
        versions[ver] += 1
    ver_txt = "、".join("%s（%d）" % (v, c)
                       for v, c in versions.most_common(3)) or "未上报"
    if not_ready:
        return {
            "state": "bad",
            "detail": "%s：%d 个节点，Ready %d / NotReady %d：%s；K8s 版本：%s。" % (
                label, total, total - len(not_ready), len(not_ready),
                _env_join(not_ready, 5), ver_txt),
            "action": "在 DeepFlow 集群执行 kubectl get nodes -o wide / describe node 查看 NotReady 原因；确认 kubelet、容器运行时、节点资源与网络。",
            "total": total, "ready": total - len(not_ready),
            "not_ready": not_ready[:50],
        }
    return {
        "state": "ok",
        "detail": "%s：%d 个节点全部 Ready；K8s 版本：%s。" % (
            label, total, ver_txt),
        "action": "", "total": total, "ready": total,
        "not_ready": [],
    }


def _inspection_kube_pods_result(res, kube):
    label = _inspection_kube_label(kube)
    if not res.get("ok") or res.get("truncated"):
        out = _inspection_kube_cmd_error("kubectl Pod 查询失败", res)
        out["detail"] = label + "：" + out["detail"]
        return out
    try:
        data = json.loads(res.get("stdout") or "")
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ValueError("缺少 items")
    except Exception:
        out = _inspection_kube_cmd_error(
            "kubectl Pod 查询失败", {"stderr": "返回不是有效 JSON"})
        out["detail"] = label + "：" + out["detail"]
        return out
    total = len(items)
    if not total:
        return {
            "state": "unknown", "detail": label + "：未获取到 Pod。",
            "action": "确认 kubeconfig 指向 DeepFlow Server 所在集群且账号有 list pods 权限。",
            "total": 0,
        }
    abnormal = []
    succeeded = 0
    for p in items:
        if not isinstance(p, dict):
            continue
        meta = p.get("metadata") or {}
        status = p.get("status") or {}
        ns = meta.get("namespace") or "-"
        name = meta.get("name") or "-"
        phase = str(status.get("phase") or "")
        if phase == "Succeeded":
            succeeded += 1
            continue
        reasons = []
        if phase != "Running":
            reasons.append(phase or "状态未上报")
        else:
            conditions = status.get("conditions") or []
            ready_cond = any(isinstance(c, dict)
                             and str(c.get("type")) == "Ready"
                             and str(c.get("status")).lower() == "true"
                             for c in conditions)
            not_ready = [str(c.get("name") or "-")
                         for c in (status.get("containerStatuses") or [])
                         if isinstance(c, dict) and not c.get("ready")]
            if not ready_cond:
                reasons.append("Ready=False")
            if not_ready:
                reasons.append("容器未就绪:" + ",".join(not_ready))
        if reasons:
            abnormal.append("%s/%s（%s）" % (ns, name, "，".join(reasons)))
    if abnormal:
        detail = "%s：共 %d 个 Pod" % (label, total)
        if succeeded:
            detail += "（Succeeded %d 个）" % succeeded
        detail += "，异常 %d 个：%s。" % (
            len(abnormal), _env_join(abnormal, 6))
        return {
            "state": "bad", "detail": detail,
            "action": "在 DeepFlow 集群执行 kubectl -n <namespace> describe pod / logs 查看事件与日志；确认异常 Pod 是否为 DeepFlow 组件。",
            "total": total, "succeeded": succeeded,
            "abnormal": abnormal[:50],
        }
    return {
        "state": "ok",
        "detail": "%s：共 %d 个 Pod%s，未发现非 Running/Succeeded 或容器未就绪的 Pod。" % (
            label, total,
            ("（Succeeded %d 个）" % succeeded) if succeeded else ""),
        "action": "", "total": total, "succeeded": succeeded,
        "abnormal": [],
    }


def _run_kube_inspection(env, kube=None):
    cfg = kube or _inspection_kube_config(env)
    ssh = _inspection_ssh_config(env)
    base = {
        "enabled": bool(cfg.get("enabled")), "attempted": False, "reason": "",
        "host": cfg.get("host") or "", "kubectl": cfg.get("kubectl") or "kubectl",
        "kubeconfig": cfg.get("kubeconfig") or "",
        "context": cfg.get("context") or "",
        "nodes": {}, "pods": {},
    }
    def fail(reason):
        base["reason"] = reason
        text = "DeepFlow 集群 kubectl 巡检失败：%s。" % reason
        action = "在「巡检设置」中检查执行节点、kubectl、kubeconfig、节点 SSH 免密；可用「测试 kubeconfig」确认权限。"
        base["nodes"] = {
            "state": "unknown", "detail": text, "action": action,
            "total": 0, "ready": 0, "not_ready": [],
        }
        base["pods"] = {
            "state": "unknown", "detail": text, "action": action,
            "total": 0, "abnormal": [],
        }
        return base
    if not cfg.get("enabled"):
        base["reason"] = "未启用 DeepFlow 集群 kubectl 巡检"
        return base
    host = cfg.get("host") or ""
    if not re.match(r"^[A-Za-z0-9._:-]{1,253}$", host):
        return fail("执行节点为空或格式无效")
    if not str(cfg.get("kubeconfig") or "").startswith("/") or cfg.get("kubeconfig") == "/":
        return fail("kubeconfig 必须是执行节点上的绝对路径")
    if not shutil.which("ssh"):
        return fail("运行环境未安装 ssh 客户端")
    if not re.match(r"^[A-Za-z0-9._-]{1,64}$", ssh.get("user") or ""):
        return fail("SSH 用户名格式无效")
    base["attempted"] = True
    probe = _inspection_ssh_exec(host, ssh["user"], ssh["port"], "true", timeout=8)
    if not probe.get("ok"):
        return fail("SSH 连接失败：" + (
            probe.get("stderr") or "无法连接").strip()[:200])
    node_res = _inspection_ssh_exec(
        host, ssh["user"], ssh["port"],
        _inspection_kube_command(cfg, [
            "get", "nodes", "-o", "json", "--request-timeout=20s"]),
        timeout=35, max_stdout=2 * 1024 * 1024)
    base["nodes"] = _inspection_kube_nodes_result(node_res, cfg)
    pod_res = _inspection_ssh_exec(
        host, ssh["user"], ssh["port"],
        _inspection_kube_command(cfg, [
            "get", "pods", "-A", "-o", "json", "--request-timeout=30s"]),
        timeout=50, max_stdout=16 * 1024 * 1024)
    base["pods"] = _inspection_kube_pods_result(pod_res, cfg)
    return base


def _inspection_apply_kube_checks(checks, kube):
    if not kube or not kube.get("enabled"):
        return checks
    for chk in checks or []:
        if chk.get("name") == "K8S集群状态":
            src = (kube.get("nodes") or {})
            chk["method"] = "kubectl"
            chk["state"] = src.get("state") or "unknown"
            chk["detail"] = src.get("detail") or "DeepFlow 集群 kubectl 节点巡检未返回结果。"
            chk["action"] = src.get("action") or ""
        elif chk.get("name") == "所有POD状态":
            src = (kube.get("pods") or {})
            chk["method"] = "kubectl"
            chk["state"] = src.get("state") or "unknown"
            chk["detail"] = src.get("detail") or "DeepFlow 集群 kubectl Pod 巡检未返回结果。"
            chk["action"] = src.get("action") or ""
    return checks


def _inspection_summary(checks):
    counts = {k: 0 for k in ("ok", "warn", "bad", "manual", "na", "unknown")}
    for c in checks or []:
        counts[c.get("state")] = counts.get(c.get("state"), 0) + 1
    parts = []
    for key, label in (("bad", "异常"), ("warn", "提醒"), ("unknown", "无法检查"),
                       ("manual", "需人工确认")):
        if counts.get(key):
            parts.append("%s %d 项" % (label, counts[key]))
    if not checks:
        level, text = "warn", "未生成巡检结果"
    elif counts.get("bad"):
        level, text = "bad", "自动巡检发现异常，请处理后复检：" + "，".join(parts)
    elif counts.get("warn"):
        level, text = "warn", "自动巡检发现提醒项：" + "，".join(parts)
    elif counts.get("unknown"):
        level, text = "warn", "自动巡检数据不足：" + "，".join(parts)
    elif counts.get("manual"):
        level, text = "manual", "自动巡检未发现异常；%d 项需人工确认" % counts["manual"]
    else:
        level, text = "ok", "DeepFlow 运行正常"
    return {"total": len(checks or []), "counts": counts,
            "conclusion": {"level": level, "text": text}}


def _inspection_apply_server_checks(checks, server):
    host_rows = (server or {}).get("hosts") or []
    skipped_hosts = [h for h in host_rows if h.get("status") == "skipped"]
    for chk in checks or []:
        name = chk.get("name")
        if name not in INSPECTION_SERVER_CHECK_KEYS:
            continue
        matches = _inspection_server_command_matches(name, server)
        if not matches:
            chk["method"] = "manual"
            if (server or {}).get("attempted"):
                note = ((server or {}).get("reason")
                        or ("未配置与「%s」对应的服务器命令" % chk.get("name")))
                chk["detail"] = (chk.get("detail") or "") + " 服务器命令巡检：" + note + "。"
            continue
        chk["method"] = "ssh"
        bad = [(h, c) for h, c in matches if not c.get("ok")]
        if bad:
            host_txt = "、".join(
                "%s（%s）" % (h.get("host"),
                             c.get("exit_code") if c.get("exit_code") is not None else "无返回")
                for h, c in bad[:3])
            chk["state"] = "bad"
            chk["detail"] = "服务器命令「%s」失败 %d 台：%s。" % (
                matches[0][1].get("name"), len(bad), host_txt)
            chk["action"] = "按命令输出检查服务器时间同步 / MySQL 备份等；确认免密 SSH 与命令执行权限。"
        elif skipped_hosts:
            chk["state"] = "manual"
            chk["detail"] = "服务器命令「%s」%d 台通过，%d 台免密 SSH 跳过。" % (
                matches[0][1].get("name"), len(matches), len(skipped_hosts))
            chk["action"] = "为目标主机配置当前运行用户的免密 SSH 后重新巡检。"
        else:
            chk["state"] = "ok"
            chk["detail"] = "服务器命令「%s」在 %d 台主机执行通过。" % (
                matches[0][1].get("name"), len(matches))
            chk["action"] = ""
    return checks


def _run_env_inspection(env, minutes=60, start_ts=None, end_ts=None, trigger="manual"):
    with _INSPECTION_LOCK:
        out = build_env_overview(env, minutes, start_ts=start_ts, end_ts=end_ts,
                                 include_checks=True)
        ins = out.get("inspection") or {}
        checks = ins.get("checks") or []
        cfg = _inspection_config()
        server = _run_ssh_inspection(
            env, _inspection_ssh_hosts(env, out),
            cfg.get("ssh_commands") or [])
        checks = _inspection_apply_server_checks(checks, server)
        kube = _run_kube_inspection(env)
        checks = _inspection_apply_kube_checks(checks, kube)
        run = {
            "id": "run_%s_%s" % (int(time.time() * 1000), uuid.uuid4().hex[:8]),
            "version": _app_version(),
            "env_id": env["id"],
            "env_name": env.get("name", env["id"]),
            "generated_at": int(time.time() * 1000),
            "trigger": trigger if trigger in ("manual", "schedule") else "manual",
            "minutes": out.get("range_minutes") or minutes,
            "window": out.get("window") or {},
            "checks": checks,
            "summary": _inspection_summary(checks),
            "server": server,
            "ssh": _inspection_ssh_config(env),
            "kube": _inspection_kube_config(env),
            "kube_result": kube,
        }
        _inspection_put_run(run)
        return run


def _inspection_scheduler_tick(now_ts=None):
    now = int(time.time() if now_ts is None else now_ts)
    with _INSPECTION_CFG_LOCK:
        cfg = _inspection_config()
        cfg, changed = _inspection_schedule_ensure(cfg, now)
        if not cfg.get("enabled"):
            if changed:
                _inspection_config_save(cfg)
            return
        if int(cfg.get("next_run_at") or 0) > now:
            if changed:
                _inspection_config_save(cfg)
            return
        _inspection_schedule_advance(cfg, now)
        _inspection_config_save(cfg)
        window = cfg.get("window_minutes") or 60
    for env in list(STORE.get("envs") or []):
        try:
            _run_env_inspection(env, window, trigger="schedule")
        except Exception as e:
            print("scheduled inspection failed for %s: %s" % (
                env.get("id"), str(e)[:200]))


def _inspection_scheduler_loop():
    while True:
        try:
            _inspection_scheduler_tick()
        except Exception as e:
            print("inspection scheduler error: %s" % str(e)[:200])
        time.sleep(30)


def _excluded_name(name):
    """资源过滤：按通配符（不区分大小写）排除 auto_service。"""
    if not name:
        return False
    pats = SETTINGS.get("exclude_services") or []
    if not pats:
        return False
    low = str(name).lower()
    for p in pats:
        if fnmatch.fnmatchcase(low, str(p).lower()):
            return True
    return False


# ------------------------------------------------------------ environments
def _seed_envs():
    base = os.environ.get("DF_BASE", "https://demo.deepflow.yunshan.net").rstrip("/")
    parsed = urllib.parse.urlparse(base)
    env = {
        "id": "demo", "name": "DeepFlow Demo",
        "scheme": parsed.scheme or "https",
        "host": parsed.hostname or "demo.deepflow.yunshan.net",
        "port": str(parsed.port or ""),
        "authType": "password",
        "username": os.environ.get("DF_USER", ""),
        "password": os.environ.get("DF_PASS", ""),
        "apiKey": "",
        "version": "v6" if "demo." in (parsed.hostname or "") else "v7",
    }
    return {"envs": [env], "active": env["id"]}


def load_store():
    if not os.path.exists(ENV_FILE):
        st = _seed_envs()
        save_store(st)
        return st
    try:
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            st = json.load(f)
        if not isinstance(st, dict) or not isinstance(st.get("envs", []), list):
            raise ValueError("environments.json 格式不正确")
        for _e in st["envs"]:
            if not isinstance(_e, dict):
                raise ValueError("environments.json 中的环境条目不是对象")
    except Exception as _exc:
        # 空文件 / 半截 JSON（例如首次初始化被中断）不能让整个服务起不来：
        # 本次按空环境启动，用户仍可登录并在页面上重新添加环境；不覆盖损坏文件便于排查。
        print("Warning: cannot read %s (%s); starting with no environments." % (ENV_FILE, _exc))
        return {"envs": [], "active": None}
    st.setdefault("envs", [])
    for _e in st["envs"]:
        if not _e.get("version"):
            # 老数据没有 version：demo 域名 → v6，其余 → v7
            _e["version"] = "v6" if "demo." in str(_e.get("host") or "") else "v7"
    st.setdefault("active", st["envs"][0]["id"] if st["envs"] else None)
    return st


def save_store(st):
    global _CACHE_CFG_VER
    with _PERSIST_LOCK:
        tmp = ENV_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ENV_FILE)
        _CACHE_CFG_VER += 1


STORE = load_store()


def find_env(env_id=None):
    if not env_id:
        env_id = STORE.get("active")
    for e in STORE["envs"]:
        if e["id"] == env_id:
            return e
    return STORE["envs"][0] if STORE["envs"] else None


def base_url(env):
    port = str(env.get("port") or "")
    host = env.get("host", "")
    scheme = env.get("scheme", "https")
    default = "443" if scheme == "https" else "80"
    return f"{scheme}://{host}" + (f":{port}" if port and port != default else "")


def public_env(e):
    key = e.get("apiKey") or ""
    return {
        "id": e["id"], "name": e.get("name", e["id"]),
        "scheme": e.get("scheme", "https"), "host": e.get("host", ""),
        "port": e.get("port", ""), "base": base_url(e),
        "authType": e.get("authType", "password"),
        "username": e.get("username", ""),
        "hasPassword": bool(e.get("password")),
        "apiKeyMasked": (key[:6] + "…" + key[-4:]) if len(key) > 10 else ("已设置" if key else ""),
        "version": e.get("version") or "v7",
        "sshEnabled": bool(e.get("sshEnabled")),
        "sshUser": e.get("sshUser") or "root",
        "sshPort": str(e.get("sshPort") or "22"),
        "sshHosts": e.get("sshHosts") or "",
        "kubeEnabled": bool(e.get("kubeEnabled")),
        "kubeHost": e.get("kubeHost") or "",
        "kubectlPath": e.get("kubectlPath") or "kubectl",
        "kubeconfigPath": e.get("kubeconfigPath") or "/root/.kube/config",
        "kubeContext": e.get("kubeContext") or "",
    }


def _ssh_env_fields(b, cur=None):
    def get(k, default):
        if isinstance(b, dict) and k in b:
            return b.get(k)
        if cur:
            return cur.get(k, default)
        return default

    user = str(get("sshUser", "root") or "root").strip() or "root"
    if not re.match(r"^[A-Za-z0-9._-]{1,64}$", user):
        return None, "SSH 用户名格式无效"
    try:
        port = int(get("sshPort", 22) or 22)
    except Exception:
        return None, "SSH 端口必须是 1–65535"
    if port < 1 or port > 65535:
        return None, "SSH 端口必须是 1–65535"
    hosts = str(get("sshHosts", "") or "").strip()
    if len(hosts) > 2000:
        return None, "SSH 额外主机列表过长"
    for h in re.split(r"[\s,;]+", hosts):
        if h and not re.match(r"^[A-Za-z0-9._:-]{1,253}$", h):
            return None, "SSH 额外主机格式无效：%s" % h
    return {
        "sshEnabled": bool(get("sshEnabled", False)),
        "sshUser": user,
        "sshPort": str(port),
        "sshHosts": hosts,
    }, None


def _kube_env_fields(b, cur=None, require=False):
    def get(k, default):
        if isinstance(b, dict) and k in b:
            return b.get(k)
        if cur:
            return cur.get(k, default)
        return default

    enabled = bool(get("kubeEnabled", False))
    host = str(get("kubeHost", "") or "").strip()
    kubectl = str(get("kubectlPath", "kubectl") or "kubectl").strip() or "kubectl"
    kubeconfig = str(get("kubeconfigPath", "/root/.kube/config")
                     or "/root/.kube/config").strip() or "/root/.kube/config"
    context = str(get("kubeContext", "") or "").strip()
    if (len(host) > 253 or len(kubectl) > 500
            or len(kubeconfig) > 500 or len(context) > 200):
        return None, "kubeconfig 配置字段过长"
    if host and not re.match(r"^[A-Za-z0-9._:-]{1,253}$", host):
        return None, "kube 执行节点格式无效"
    if any("\n" in x or "\r" in x for x in (host, kubectl, kubeconfig, context)):
        return None, "kubeconfig 配置不能包含换行"
    if require or enabled:
        if not host:
            return None, "启用 kubectl 巡检需要填写执行节点"
        if not kubeconfig.startswith("/"):
            return None, "kubeconfig 路径必须是执行节点上的绝对路径"
        if kubeconfig == "/":
            return None, "kubeconfig 路径无效"
    elif not kubeconfig.startswith("/"):
        return None, "kubeconfig 路径必须是执行节点上的绝对路径"
    return {
        "kubeEnabled": enabled,
        "kubeHost": host,
        "kubectlPath": kubectl,
        "kubeconfigPath": kubeconfig,
        "kubeContext": context,
    }, None


# ------------------------------------------------------------------- http
_TOKEN = {}


class ApiError(Exception):
    pass


def _is_local_request(addr, headers):
    if addr not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        return False
    # 经过本机反代（nginx 等）时请求来源也是 127.0.0.1，不能再当作本机管理请求
    for name in ("X-Forwarded-For", "X-Real-IP", "Forwarded"):
        if headers.get(name):
            return False
    host = (headers.get("Host") or "").strip().lower()
    if not host:
        return False
    if host.startswith("["):
        end = host.find("]")
        name = host[1:end] if end != -1 else host
    else:
        name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return name in ("127.0.0.1", "localhost", "::1")


def _port_is_free(host, port):
    s = None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        if s is not None:
            s.close()


def _take_service_action_slot():
    with _SERVICE_ACTION_LOCK:
        now = time.time()
        if now - _SERVICE_ACTION_AT[0] < 5:
            raise ApiError("操作过于频繁，请稍后再试")
        _SERVICE_ACTION_AT[0] = now


def _spawn_service_control(action, port=None):
    if os.name != "nt" or not SERVICE_NAME:
        raise ApiError("当前不是 Windows 服务模式")
    if not os.path.isfile(SERVICE_CONTROL_SCRIPT):
        raise ApiError("缺少 Windows 服务控制脚本")
    ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                      "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    helper = [
        ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
        "-File", SERVICE_CONTROL_SCRIPT, "-Action", action,
        "-InstallDir", ROOT, "-DataDir", DATA_DIR,
    ]
    if port is not None:
        helper += ["-Port", str(port), "-ListenHost", HOST]
    # 通过 WMI 创建助手进程：WinSW 停止服务时会按父进程清理整棵进程树，
    # 直接以子进程方式启动的助手会被一起结束；WMI 创建出的进程父进程是
    # WmiPrvSE.exe，可以在服务停止后继续完成重启/换端口。
    env = os.environ.copy()
    env["DF_SERVICE_CMD"] = subprocess.list2cmdline(helper)
    launcher = [
        ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
        "try { $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=$env:DF_SERVICE_CMD}; if ($r.ReturnValue -ne 0) { exit 1 } } catch { exit 1 }",
    ]
    try:
        proc = subprocess.run(
            launcher, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=20)
    except Exception as e:
        raise ApiError("无法启动服务控制助手: %s" % e)
    if proc.returncode != 0:
        raise ApiError("无法启动服务控制助手（Windows 任务创建失败）")


def _raw_request(env, path, body=None, method=None, headers=None):
    """Single HTTP call against the environment (no auth handling)."""
    h = {"Content-Type": "application/json"}
    h.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base_url(env) + path, data=data, headers=h,
                                 method=method or ("POST" if data else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body_txt = ""
        try:
            body_txt = e.read().decode()[:300]
        except Exception:
            pass
        raise ApiError(f"HTTP {e.code}: {body_txt or e.reason}")


def _login(env):
    if env.get("authType") == "apikey":
        return None
    if not env.get("username") or not env.get("password"):
        raise ApiError("未配置用户名或密码")
    j = _raw_request(env, "/api/fauths/login", {
        "account_type": "deepflow", "platform": "", "grant_type": "password",
        "email": env["username"], "password": env["password"]})
    if j.get("OPT_STATUS") != "SUCCESS":
        raise ApiError("登录失败：" + (j.get("DESCRIPTION") or j.get("OPT_STATUS") or ""))
    tok = j["DATA"]["access_token"]
    _TOKEN[env["id"]] = {"token": tok, "at": time.time()}
    return tok


_TOKEN_LOCK = threading.Lock()


def _auth_headers(env, force=False):
    if env.get("authType") == "apikey":
        key = env.get("apiKey") or ""
        if not key:
            raise ApiError("未配置 API Key")
        # DeepFlow 企业版 6.5+ 的官方请求头是 API-KEY（见控制台 API Keys 文档）；
        # 部分旧部署/网关识别 X-API-Key，两个都带，避免升级后掉认证。
        return {"API-KEY": key, "X-API-Key": key}
    t = _TOKEN.get(env["id"])
    if force or not t or time.time() - t["at"] > 1800:
        # 并发的查询会同时发现没 token：只让一个线程去登录，其余等它拿回 token
        with _TOKEN_LOCK:
            t = _TOKEN.get(env["id"])
            if force or not t or time.time() - t["at"] > 1800:
                _login(env)
                t = _TOKEN[env["id"]]
    return {"Authorization": "Bearer " + t["token"]}


def env_request(env, path, body=None, method=None):
    headers = _auth_headers(env)
    try:
        j = _raw_request(env, path, body, method, headers)
    except ApiError as e:
        if "HTTP 401" in str(e) and env.get("authType") != "apikey":
            headers = _auth_headers(env, force=True)
            j = _raw_request(env, path, body, method, headers)
        else:
            raise
    if isinstance(j, dict) and j.get("OPT_STATUS") == "REDIRECT":
        raise ApiError("认证被重定向（API Key 可能未绑定组织，或账号无权限）")
    return j


# ------------------------------------------------------------ response cache
# 业务健康看板的 DeepFlow 查询较重。相对时间窗口对齐全到「最近一个已完成分钟」，
# 同一分钟内的重复页面刷新 / 手动刷新 / 多标签页 / 多用户共用一次计算结果；
# 自动刷新跨到下一分钟后自然命中新的 key，不会变成假刷新。
_CACHE_TTL = 60.0
_CACHE_MAX = 64
_CACHE_LOCK = threading.Lock()
_CACHE = OrderedDict()           # key -> (expires_at, json_text)
_CACHE_INFLIGHT = {}             # key -> Future


def _resolve_window(minutes, start_ts=None, end_ts=None):
    """返回 (minutes, start, end)。
    相对窗口（只传 minutes）把 end 对齐到最近一个已完成分钟；自定义 start/end 保持原样。"""
    minutes = max(1, int(minutes or 60))
    if start_ts and end_ts:
        start, end = int(start_ts), int(end_ts)
        if start >= end:
            raise ApiError("开始时间必须早于结束时间")
        return max(1, int(round((end - start) / 60))), start, end
    if start_ts:
        return minutes, int(start_ts), int(time.time())
    if end_ts:
        end = int(end_ts)
        return minutes, end - minutes * 60, end
    end = int(time.time())
    end -= end % 60
    return minutes, end - minutes * 60, end


def _cache_key(endpoint, env, minutes, start, end, biz=None, service=None, cmp=None):
    return (endpoint, env.get("id"), int(minutes), int(start), int(end),
            biz or "", service or "", cmp or "", _CACHE_CFG_VER)


def _cache_get(key):
    now = time.time()
    with _CACHE_LOCK:
        item = _CACHE.get(key)
        if item and item[0] > now:
            _CACHE.move_to_end(key)
            return item[1]
        if item:
            _CACHE.pop(key, None)
    return None


def _cached_json(key, build):
    """返回 (JSON 文本, 是否命中缓存/共享结果)；同一 key 并发请求时只让一个线程真正执行 build。"""
    hit = _cache_get(key)
    if hit is not None:
        return hit, True
    with _CACHE_LOCK:
        item = _CACHE.get(key)
        if item and item[0] > time.time():
            _CACHE.move_to_end(key)
            return item[1], True
        fut = _CACHE_INFLIGHT.get(key)
        owner = fut is None
        if owner:
            fut = Future()
            _CACHE_INFLIGHT[key] = fut
    if not owner:
        return fut.result(), True
    try:
        value = build()
    except Exception as e:
        with _CACHE_LOCK:
            _CACHE_INFLIGHT.pop(key, None)
        fut.set_exception(e)
        raise
    with _CACHE_LOCK:
        _CACHE[key] = (time.time() + _CACHE_TTL, value)
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
        _CACHE_INFLIGHT.pop(key, None)
    fut.set_result(value)
    return value, False


# ------------------------------------------------------ business systems (v7.1+ / v6.6 fallback)
_BIZ_CACHE = {}
_BIZ_V6 = {}        # env id -> True: 该环境是 6.6.x，业务定义来自 df-web /v1/biz + /v1/<biz>/biz_svc
_V6_SCHEMA = {}     # env id -> {tag: (client_col, server_col)}
_V6_TAGVAL = {}     # (env id, tag, id) -> display_name


def _v6_show_tags(env):
    eid = env["id"]
    m = _V6_SCHEMA.get(eid)
    if m is not None:
        return m
    try:
        j = env_request(env, "/api/statistics/v1/stats/querier/DBDescription/ShowTags",
                        {"DATABASE": "flow_metrics", "TABLE": "application_map"}, "POST")
        m = {}
        for t in (j.get("DATA") or []):
            nm = t.get("name")
            if nm:
                m[nm] = (t.get("client_name") or nm, t.get("server_name") or nm)
    except Exception:
        m = {}
    _V6_SCHEMA[eid] = m
    return m


def _v6_value_name(env, tag, vid):
    """6.6 业务定义里资源类 tag 的取值是 ID，需要 ShowTagValues 解析成显示名。"""
    key = (env["id"], tag, vid)
    if key in _V6_TAGVAL:
        return _V6_TAGVAL[key]
    name = None
    try:
        j = env_request(env, "/api/statistics/v1/stats/querier/DBDescription/ShowTagValues",
                        {"DATABASE": "flow_metrics", "TABLE": "application_map",
                         "TAG": tag, "LIKE": "%s_id=%s" % (tag, vid),
                         "OFFSET": 0, "LIMIT": 1}, "POST")
        for x in (j.get("DATA") or []):
            name = x.get("display_name")
            if name:
                break
    except Exception:
        name = None
    _V6_TAGVAL[key] = name
    return name


def _v6_lit(v):
    return "'" + str(v).replace("'", "''") + "'"


def _v6_cond_sql(env, cond, direction, schema):
    """一条 6.6 业务服务搜索条件 → application_map 的 WHERE 片段；None 表示资源已不存在。"""
    key = str(cond.get("key") or "")
    if "ip" in key.lower():
        # 所有涉及 IP 的条件（ip / pod_node_ip 等）统一忽略这个服务（方向语义在 application 上也表达不了）
        return None
    op = str(cond.get("op") or "=")
    vals = cond.get("val")
    if not isinstance(vals, list):
        vals = [vals]
    cols = schema.get(key) or (key + "_0", key + "_1")
    sides = (0, 1) if direction == "dual" else ((0,) if direction == "c" else (1,))
    opts = []
    for v in vals:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            nm = _v6_value_name(env, key, int(v))
            if not nm:
                return None
            lit = _v6_lit(nm)
        else:
            nm = str(v)
            if op.upper() == "LIKE":
                nm = nm.replace("*", "%")
            lit = _v6_lit(nm)
        for si in sides:
            opts.append("`%s` %s %s" % (cols[si], op, lit))
    if not opts:
        return ""
    return "(" + " OR ".join(opts) + ")"


def _v6_where(env, sp):
    """SEARCH_PARAMS → WHERE 字符串。False = 该服务应忽略（没有任何条件 / 资源不存在）。"""
    if not isinstance(sp, dict):
        return False
    _keys = {str(c.get("key") or "") for d in ("c", "s", "dual")
             for blk in (sp.get(d) or []) for c in (blk.get("condition") or [])}
    if _keys == {"pod_cluster"}:
        return False          # 只按 pod_cluster 过滤 ≈ 全集群全量，忽略该服务
    schema = _v6_show_tags(env)
    parts = []
    for direction in ("c", "s", "dual"):
        for blk in (sp.get(direction) or []):
            for cond in (blk.get("condition") or []):
                frag = _v6_cond_sql(env, cond, direction, schema)
                if frag is None:
                    return False
                if frag:
                    parts.append(frag)
    if not parts:
        return False
    return " AND ".join(parts)


def _v6_union_where(env, svcs):
    parts = []
    for sv in svcs:
        w = _v6_where(env, sv.get("SEARCH_PARAMS") or {})
        if w is False:
            continue
        if w is None:
            return None          # 有服务不带条件 → 该业务等于全量流量
        parts.append("(" + w + ")")
    if not parts:
        return False
    return " OR ".join(parts)


def _v6_app_cond_sql(env, cond):
    """一条 6.6 搜索条件 → flow_metrics.application 的 WHERE 片段。
    该表的 tag 没有方向后缀（pod_group / pod_service / pod_cluster / lb … 同名同义）。"""
    key = str(cond.get("key") or "")
    if "ip" in key.lower():
        # 所有涉及 IP 的条件（ip / pod_node_ip 等）统一忽略这个服务
        return None
    op = str(cond.get("op") or "=")
    vals = cond.get("val")
    if not isinstance(vals, list):
        vals = [vals]
    opts = []
    for v in vals:
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            nm = _v6_value_name(env, key, int(v))
            if not nm:
                return None
            lit = _v6_lit(nm)
        else:
            nm = str(v)
            if op.upper() == "LIKE":
                nm = nm.replace("*", "%")
            lit = _v6_lit(nm)
        opts.append("`%s` %s %s" % (key, op, lit))
    if not opts:
        return ""
    return "(" + " OR ".join(opts) + ")"


def _v6_app_where(env, sp):
    """SEARCH_PARAMS → flow_metrics.application 的 WHERE。
    独立设置了客户端/服务端条件的服务：以服务端（s）条件为主，忽略客户端（c）。

    规则：有 s 块 → 只用 s；否则有 dual → 用 dual；只有 c 或没有任何条件 → 忽略（返回 False）。
    """
    if not isinstance(sp, dict):
        return False
    def has(d):
        return any((b.get("condition") or []) for b in (sp.get(d) or []))
    if has("s"):
        dirs = ("s",)
    elif has("dual"):
        dirs = ("dual",)
    elif has("c"):
        # 只有客户端条件的服务：application 表没有方向列的语义，按「忽略这个服务」处理
        return False
    else:
        return False
    _keys = {str(c.get("key") or "") for d in dirs
             for blk in (sp.get(d) or []) for c in (blk.get("condition") or [])}
    if _keys == {"pod_cluster"}:
        return False          # 只按 pod_cluster 过滤 ≈ 全集群全量，忽略该服务
    parts = []
    for direction in dirs:
        for blk in (sp.get(direction) or []):
            for cond in (blk.get("condition") or []):
                frag = _v6_app_cond_sql(env, cond)
                if frag is None:
                    return False
                if frag:
                    parts.append(frag)
    if not parts:
        return False
    return " AND ".join(parts)


def _v6_prefetch_value_names(env, svcs):
    """并发预热 v6 服务条件里「数值资源 ID → 显示名」的 ShowTagValues 缓存。
    不预热的话 _v6_app_where 逐条串行解析，服务端刚重启时首次加载要十几秒。"""
    jobs = set()
    for sv in svcs:
        sp = sv.get("SEARCH_PARAMS") or {}
        for d in ("c", "s", "dual"):
            for blk in (sp.get(d) or []):
                for cond in (blk.get("condition") or []):
                    key = str(cond.get("key") or "")
                    if "ip" in key.lower():
                        continue
                    vals = cond.get("val")
                    if not isinstance(vals, list):
                        vals = [vals]
                    for v in vals:
                        if isinstance(v, (int, float)) and not isinstance(v, bool):
                            if (env["id"], key, int(v)) not in _V6_TAGVAL:
                                jobs.add((key, int(v)))
    if not jobs:
        return
    with ThreadPoolExecutor(max_workers=16) as ex:
        list(ex.map(lambda kv: _v6_value_name(env, kv[0], kv[1]), jobs))


def _v6_app_union_where(env, svcs):
    _v6_prefetch_value_names(env, svcs)
    parts = []
    for sv in svcs:
        w = _v6_app_where(env, sv.get("SEARCH_PARAMS") or {})
        if w is False:
            continue
        if w is None:
            return None          # 有服务不带条件 → 该业务等于全量流量
        parts.append("(" + w + ")")
    if not parts:
        return False
    return " OR ".join(parts)


def _v6_biz_data(env):
    """DeepFlow 6.6：业务列表 /api/df-web/v1/biz，业务服务 /api/df-web/v1/<biz>/biz_svc。"""
    try:
        bizs = env_request(env, "/api/df-web/v1/biz").get("DATA") or []
    except ApiError:
        return [], []
    bizs = [b for b in bizs if (b.get("SVC_NUM") or 0) > 0
            and str(b.get("TABLE_NAME") or "").startswith("flow_metrics.application_map")]
    systems = [{"ID": b.get("ID"), "LCUUID": b.get("LCUUID"), "NAME": b.get("NAME"),
                "SERVICE_COUNT": b.get("SVC_NUM")} for b in bizs]

    def one(b):
        try:
            j = env_request(env, "/api/df-web/v1/%s/biz_svc" % b.get("LCUUID"))
            return b, (j.get("DATA") or [])
        except Exception:
            return b, []

    services = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for b, svcs in ex.map(one, bizs):
            for sv in svcs:
                services.append({"NAME": sv.get("NAME"), "SYSTEM_ID": b.get("ID"),
                                 "SYSTEM_NAME": b.get("NAME"), "RESOURCES_NAMES": [],
                                 "LCUUID": sv.get("LCUUID"),
                                 "SEARCH_PARAMS": sv.get("SEARCH_PARAMS") or {}})
    return systems, services


def _biz_data(env):
    """(systems, services)：v7 用 deepflow-server biz-systems/biz-services；6.6 回退 df-web。"""
    hit = _BIZ_CACHE.get(env["id"])
    if hit and time.time() - hit[0] < 300:
        return hit[1], hit[2]
    # 版本在「系统设置 → 添加环境」里选择：v6 = DeepFlow 6.6.9（demo 那套接口），v7 = 7.x
    if str(env.get("version") or "v7").lower().lstrip("v").startswith("6"):
        systems, services = _v6_biz_data(env)
        _BIZ_V6[env["id"]] = True
    else:
        systems = env_request(env, "/api/deepflow-server/v1/biz-systems").get("DATA") or []
        services = env_request(env, "/api/deepflow-server/v1/biz-services").get("DATA") or []
        _BIZ_V6[env["id"]] = False
    _BIZ_CACHE[env["id"]] = (time.time(), systems, services)
    return systems, services


def list_biz_systems(env):
    # 只返回真正有成员业务服务的业务系统；没有服务的选了也没有任何数据
    systems, services = _biz_data(env)
    if _BIZ_V6.get(env["id"]):
        # v6：只用 application 表能表达的服务（c-only / 资源已失效的服务忽略，都是过时的）
        _v6_prefetch_value_names(env, services)
        services = [x for x in services
                    if not _excluded_name(x.get("NAME"))
                    and _v6_app_where(env, x.get("SEARCH_PARAMS") or {}) is not False]
    counts = {}
    for svc in services:
        sid = svc.get("SYSTEM_ID")
        counts[sid] = counts.get(sid, 0) + 1
    return [{"id": s.get("LCUUID"), "name": s.get("NAME"),
             "services": counts.get(s.get("ID"), 0)}
            for s in systems if counts.get(s.get("ID"), 0) > 0]


def biz_filter(env, biz_lcuuid):
    """业务系统 → 成员业务服务名，拼成 auto_service IN (...) 的 WHERE 条件。"""
    systems, services = _biz_data(env)
    sysrow = next((s for s in systems if s.get("LCUUID") == biz_lcuuid), None)
    if not sysrow:
        raise ApiError("业务系统不存在（可能已被删除）")
    if _BIZ_V6.get(env["id"]):
        svcs = [x for x in services if x.get("SYSTEM_ID") == sysrow.get("ID")
                and _v6_app_where(env, x.get("SEARCH_PARAMS") or {}) is not False]
        if not svcs:
            raise ApiError(f"业务系统「{sysrow.get('NAME')}」没有可用的业务服务（服务条件已失效或被忽略）")
        w = _v6_app_union_where(env, svcs)
        if w is False:
            raise ApiError("业务系统「%s」的服务过滤条件所引用的资源已不存在，查不到数据" % sysrow.get("NAME"))
        return w, sysrow.get("NAME")
    names = set()
    for svc in services:
        if svc.get("SYSTEM_ID") != sysrow.get("ID"):
            continue
        if svc.get("NAME"):
            names.add(svc["NAME"])
        for n in (svc.get("RESOURCES_NAMES") or []):
            if n:
                names.add(n)
    if not names:
        raise ApiError(f"业务系统「{sysrow.get('NAME')}」没有配置业务服务")
    names = {n for n in names if not _excluded_name(n)}
    if not names:
        raise ApiError(f"业务系统「{sysrow.get('NAME')}」的服务都被资源过滤规则排除了")
    quoted = ", ".join("'" + str(n).replace("'", "''") + "'" for n in sorted(names))
    return "auto_service IN (" + quoted + ")", sysrow.get("NAME")


# ---------------------------------------------------------------- queries
def top_series(env, db, table, metrics, start, end, interval, group=None, top="1", where=None):
    if group:
        tag, tid = group
        sel = ("newTag('R1') as query_id, "
               + ", ".join(f"{e} AS `{a}`" for e, a in metrics)
               + f", {tag}, {tid}, node_type({tag}) AS `node_type`, "
                 f"icon_id({tag}) AS `icon_id`")
        tags = [tag, tid, f"node_type({tag}) AS `node_type`",
                f"icon_id({tag}) AS `icon_id`"]
        gb = f"{tag}, {tid}, `node_type`, `icon_id`"
    else:
        sel = ("newTag('R1') as query_id, "
               + ", ".join(f"{e} AS `{a}`" for e, a in metrics)
               + ", node_type('_') AS `node_type`, -42 AS `icon_id`, newTag('_') AS `_`")
        tags = ["node_type('_') AS `node_type`", "-42 AS `icon_id`", "newTag('_') AS `_`"]
        gb = "_, `node_type`"
    q = {"DATA_SOURCE": "1m", "TOP": top, "DATABASE": db, "TABLE": table,
         "INCLUDE_HISTORY": True,
         "QUERIES": [{"QUERY_ID": "R1", "ROLES": ["R"], "SELECT": sel,
                      "TAGS": tags,
                      "METRICS": [f"{e} AS `{a}`" for e, a in metrics],
                      "GROUP_BY": gb}],
         "SORT": {"ORDER_BY": f"'{metrics[0][1]}'", "SORTED_BY": "DESC"},
         "fill": "null", "time_start": start, "time_end": end,
         "interval": interval, "window_size": 1}
    if where:
        q["QUERIES"][0]["WHERE"] = where
    j = env_request(env, "/api/statistics/v1/stats/querier/Top", q)
    return j.get("DATA") or []


def list_rows(env, db, table, cols, tags, group_by, start, end, sort_alias,
              size=20, where=None):
    metrics = [f"{e} AS `{a}`" for e, a in cols]
    q = {"QUERY_ID": "R1", "ROLES": ["R"],
         "SELECT": "newTag('R1') as query_id, " + ", ".join(metrics + tags),
         "GROUP_BY": group_by}
    if where:
        q["WHERE"] = where
    body = {"DATA_SOURCE": "1m", "PAGE_INDEX": 1, "PAGE_SIZE": size,
            "DATABASE": db, "TABLE": table, "QUERIES": [q],
            "TOTAL": True, "IS_RETURN_APPLICATION_TYPE": True,
            "SORT": {"ORDER_BY": f"'{sort_alias}'", "SORTED_BY": "DESC"},
            "time_start": start, "time_end": end}
    j = env_request(env, "/api/statistics/v1/stats/querier/List", body)
    return j.get("DATA") or []


def top_by_tag(env, db, table, expr, alias, tag, start, end, top="10"):
    q = {"DATA_SOURCE": "1m", "TOP": top, "DATABASE": db, "TABLE": table,
         "INCLUDE_HISTORY": True,
         "QUERIES": [{"QUERY_ID": "R1", "ROLES": ["R"],
                      "SELECT": f"newTag('R1') as query_id, {expr} AS `{alias}`, {tag}",
                      "TAGS": [tag],
                      "METRICS": [f"{expr} AS `{alias}`"],
                      "GROUP_BY": tag}],
         "SORT": {"ORDER_BY": f"'{alias}'", "SORTED_BY": "DESC"},
         "fill": "null", "time_start": start, "time_end": end,
         "interval": 60, "window_size": 1}
    j = env_request(env, "/api/statistics/v1/stats/querier/Top", q)
    return j.get("DATA") or []


def top_by_l7(env, start, end, top="12", where=None):
    """Per-application-protocol breakdown: requests, error rate, latency, trend."""
    metrics = [("Sum(`request`)", "p_req"), ("Avg(`error_ratio`)", "p_err"),
               ("Avg(`rrt`)", "p_rtt")]
    sel = ("newTag('R1') as query_id, "
           + ", ".join(f"{e} AS `{a}`" for e, a in metrics) + ", l7_protocol")
    q = {"DATA_SOURCE": "1m", "TOP": top, "DATABASE": "flow_metrics",
         "TABLE": "application", "INCLUDE_HISTORY": True,
         "QUERIES": [{"QUERY_ID": "R1", "ROLES": ["R"], "SELECT": sel,
                      "TAGS": ["l7_protocol"],
                      "METRICS": [f"{e} AS `{a}`" for e, a in metrics],
                      "GROUP_BY": "l7_protocol"}],
         "SORT": {"ORDER_BY": "'p_req'", "SORTED_BY": "DESC"},
         "fill": "null", "time_start": start, "time_end": end,
         "interval": 60, "window_size": 1}
    if where:
        q["QUERIES"][0]["WHERE"] = where
    j = env_request(env, "/api/statistics/v1/stats/querier/Top", q)
    return j.get("DATA") or []


# ------------------------------------------------------------------- stats
def median(xs):
    return statistics.median(xs) if xs else 0.0


def mad(xs):
    if not xs:
        return 0.0
    m = median(xs)
    return median([abs(x - m) for x in xs]) or 0.0


def robust_z(x, xs):
    m, d = median(xs), mad(xs)
    if d == 0:
        return 0.0
    return 0.6745 * (x - m) / d


def linreg(ys):
    n = len(ys)
    if n < 3:
        return 0.0, ys[-1] if ys else 0.0
    xs = list(range(n))
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs) or 1
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    return slope, my - slope * mx


def forecast(ys, horizon):
    if len(ys) < 4:
        return ([ys[-1]] * horizon if ys else [0] * horizon), [0] * horizon
    tail = ys[-min(30, len(ys)):]
    slope, intercept = linreg(tail)
    n = len(tail)
    pred = [slope * (n - 1 + i) + intercept for i in range(1, horizon + 1)]
    resid = [y - (slope * i + intercept) for i, y in enumerate(tail)]
    sd = statistics.pstdev(resid) if len(resid) > 1 else 0.0
    return pred, [sd * (1 + i * 0.15) for i in range(horizon)]


def series_from(hist, key):
    pts = [(h["toi"], h.get(key)) for h in hist if h.get(key) is not None]
    pts.sort(key=lambda p: p[0])
    return pts


# ------------------------------------------------------------------ report
def build_report(env, minutes=60, interval=60, biz=None, start_ts=None, end_ts=None, cmp=None, service=None):
    _tm0 = time.perf_counter()
    _tm = {}
    try:
        _ta = time.perf_counter()
        _auth_headers(env)          # 预热 token：首次会登录，后续请求命中缓存
        _tm["auth"] = time.perf_counter() - _ta
    except Exception:
        pass
    _tp0 = time.perf_counter()
    T = SETTINGS["thresholds"]
    end = int(end_ts) if end_ts else int(time.time())
    start = int(start_ts) if start_ts else end - minutes * 60
    if start >= end:
        raise ApiError("开始时间必须早于结束时间")
    span = end - start
    if span > 30 * 24 * 3600:
        raise ApiError("时间范围不能超过 30 天")
    minutes = max(1, int(round(span / 60)))
    prev_start = start - span
    where = None
    biz_name = None
    v6_svcs = None
    if biz == "__unassigned__":
        # 未归属业务：v7 = 当前窗口里不属于任何业务系统的 auto_service；
        # v6 = 不属于任何业务系统（按其服务条件并集）的流量 → NOT (union)
        biz_name = "未归属业务"
        try:
            _a_systems, _a_services = _biz_data(env)
        except Exception:
            _a_systems, _a_services = [], []
        if _BIZ_V6.get(env.get("id")):
            _up = []
            _covered_all = False
            for _sy in _a_systems:
                _ss = [x for x in _a_services if x.get("SYSTEM_ID") == _sy.get("ID")
                       and not _excluded_name(x.get("NAME"))
                       and _v6_app_where(env, x.get("SEARCH_PARAMS") or {}) is not False]
                if not _ss:
                    continue
                _uw = _v6_app_union_where(env, _ss)
                if _uw is False:
                    continue
                if _uw is None:
                    _covered_all = True
                    break
                _up.append("(" + _uw + ")")
            if _covered_all:
                raise ApiError("当前环境的全部流量都已被业务系统条件覆盖，没有「未归属业务」")
            where = ("NOT (" + " OR ".join(_up) + ")") if _up else None
        else:
            _assigned = set()
            for _sv in _a_services:
                if _sv.get("NAME"):
                    _assigned.add(_sv.get("NAME"))
                for _nn in (_sv.get("RESOURCES_NAMES") or []):
                    _assigned.add(_nn)
            _arows = []
            try:
                _arows = top_series(env, "flow_metrics", "application",
                                     [("Sum(`request`)", "r")], start, end, interval,
                                     group=("auto_service", "auto_service_id"), top="1000")
            except Exception:
                _arows = []
            _un = [r.get("auto_service") for r in _arows
                   if r.get("auto_service") and r.get("auto_service") not in _assigned
                   and not _excluded_name(r.get("auto_service"))]
            if not _un:
                raise ApiError("当前时间窗口内没有「未归属业务」的服务")
            _q = ", ".join("'" + str(n).replace("'", "''") + "'" for n in sorted(set(_un)))
            where = "auto_service IN (" + _q + ")"
    elif biz:
        where, biz_name = biz_filter(env, biz)
        if _BIZ_V6.get(env["id"]):
            try:
                _systems, _services = _biz_data(env)
                _sysrow = next((s for s in _systems if s.get("LCUUID") == biz), None)
                if _sysrow:
                    v6_svcs = [s for s in _services if s.get("SYSTEM_ID") == _sysrow.get("ID")
                               and not _excluded_name(s.get("NAME"))
                               and _v6_app_where(env, s.get("SEARCH_PARAMS") or {}) is not False]
            except Exception:
                v6_svcs = None
    where_biz = where          # 业务级筛选（表格/服务选项仍显示该业务全部服务）
    if service:
        # 服务级筛选：整个仪表盘只看这个服务，曲线与按服务检测的事件同口径
        if v6_svcs:
            _sv = next((x for x in v6_svcs if x.get("NAME") == service), None)
            if _sv is not None:
                _w = _v6_app_where(env, _sv.get("SEARCH_PARAMS") or {})
                where = _w if isinstance(_w, str) else None
        else:
            _sw = "auto_service = '" + str(service).replace("'", "''") + "'"
            where = _sw if not where else "(" + where + ") AND " + _sw

    _tm["prepare"] = time.perf_counter() - _tp0
    app_metrics = [("Sum(`request`)", "req"), ("Avg(`error_ratio`)", "err"),
                   ("Percentile(`rrt`,0.95)", "p95"), ("Sum(`timeout`)", "tout"),
                   ("Sum(`server_error`)", "serr"), ("Avg(`response_ratio`)", "rsp")]
    net_metrics = [("PerSecond(Avg(`byte`))", "n_bps"),
                   ("Avg(`retrans_ratio`)", "n_retrans"),
                   ("Avg(`zero_win_ratio`)", "n_zero"),
                   ("Avg(`tcp_establish_fail_ratio`)", "n_estfail")]

    # ---- 所有互不依赖的 DeepFlow 查询一次性并发提交（原来是一条条串行等结果）
    # v6.6 的业务条件（pod_group_0 等）只能在 application_map 表上查；application 表会报缺列
    # v6.6.9 与 v7 一样统一用 flow_metrics.application（数据量远小于 application_map）
    app_table = "application"
    app_where = where
    _tq0 = time.perf_counter()
    POOL = ThreadPoolExecutor(max_workers=24)
    f_app = POOL.submit(top_series, env, "flow_metrics", app_table, app_metrics,
                        start, end, interval, where=app_where)
    f_net = POOL.submit(top_series, env, "flow_metrics", "network", net_metrics,
                        start, end, interval, where=where)
    f_prev_app = POOL.submit(top_series, env, "flow_metrics", app_table,
                             [("Sum(`request`)", "req"), ("Avg(`error_ratio`)", "err"),
                              ("Percentile(`rrt`,0.95)", "p95"),
                              ("Sum(`timeout`)", "tout")],
                             prev_start, start, interval, where=app_where)
    f_prev_net = POOL.submit(top_series, env, "flow_metrics", "network",
                             [("PerSecond(Avg(`byte`))", "n_bps"),
                              ("Avg(`retrans_ratio`)", "n_retrans")],
                             prev_start, start, interval, where=where)
    f_cmp = None
    if cmp in ("day", "week"):
        shift = 86400 if cmp == "day" else 7 * 86400
        c_start, c_end = start - shift, end - shift
        f_cmp = (POOL.submit(top_series, env, "flow_metrics", app_table, app_metrics,
                             c_start, c_end, interval, where=app_where),
                 POOL.submit(top_series, env, "flow_metrics", "network", net_metrics,
                             c_start, c_end, interval, where=where))
    f_svc = POOL.submit(list_rows, env, "flow_metrics", "application",
                        [("Sum(`request`)", "requests"),
                         ("Avg(`error_ratio`)", "error_ratio"),
                         ("Avg(`rrt`)", "rrt"), ("Sum(`timeout`)", "timeouts")],
                        ["auto_service"], "auto_service",
                        start, end, "requests", 300, where=where_biz)
    f_svc_series = POOL.submit(top_series, env, "flow_metrics", "application",
                               [("Sum(`request`)", "s_req"),
                                ("Avg(`error_ratio`)", "s_err"),
                                ("Avg(`rrt`)", "s_rrt"),
                                ("Sum(`timeout`)", "s_tout")],
                               start, end, interval,
                               group=("auto_service", "auto_service_id"), top="300", where=where_biz)
    f_proto = POOL.submit(top_by_l7, env, start, end, "12", where=where)
    f_inst_series = None
    if service:
        # 选中具体服务后，「服务健康 Top」改为该服务的实例列表（auto_instance）
        f_inst_series = POOL.submit(top_series, env, "flow_metrics", "application",
                                    [("Sum(`request`)", "i_req"), ("Avg(`error_ratio`)", "i_err"),
                                     ("Avg(`rrt`)", "i_rrt"), ("Sum(`timeout`)", "i_tout")],
                                    start, end, interval,
                                    group=("auto_instance", "auto_instance_id"), top="150", where=where)
    f_nsr = None
    if biz:
        f_nsr = POOL.submit(top_series, env, "flow_metrics", "network",
                            [("Avg(`retrans_ratio`)", "n_retrans")],
                            start, end, interval,
                            group=("auto_service", "auto_service_id"), top="300", where=where_biz)
    f_bizdata = None
    if not biz:
        f_bizdata = POOL.submit(_biz_data, env)

    app_rows = f_app.result()
    prev_app = f_prev_app.result()
    if v6_svcs:
        # application_map 没有 network 表的吞吐/重传/零窗口指标
        net_rows = []
        prev_net = []
    else:
        net_rows = f_net.result()
        prev_net = f_prev_net.result()

    if not app_rows:
        if v6_svcs:
            raise ApiError("该业务定义的服务在当前时间窗口内没有匹配的流量数据")
        if biz == "__unassigned__":
            raise ApiError("当前时间窗口内没有「未归属业务」的流量（已被业务系统条件覆盖）")
        raise ApiError("该环境下没有返回 flow_metrics.application 数据（可能没有请求数据或权限不足）")

    app_hist = app_rows[0]["HISTORY"] if app_rows else []
    net_hist = net_rows[0]["HISTORY"] if net_rows else []
    prev_hist = prev_app[0]["HISTORY"] if prev_app else ""

    def vals(hist, key):
        return series_from(hist, key)

    req = vals(app_hist, "req")
    err = vals(app_hist, "err")
    p95 = vals(app_hist, "p95")
    tout = vals(app_hist, "tout")
    serr = vals(app_hist, "serr")
    bps = vals(net_hist, "n_bps")
    retr = vals(net_hist, "n_retrans")
    zero = vals(net_hist, "n_zero")

    # DeepFlow 的最后一个时间桶可能仍在写入（实测同一桶 request 会从 10K 修正到 46K），
    # 未写完的桶会让 error_ratio 等比例失真 -> 请求量明显低于前面整分钟中位数时丢弃它。
    drop_last = False
    drop_toi = None
    if len(req) >= 6:
        prior = [v for _, v in req[-11:-1]]
        base_req = statistics.median(prior) if prior else 0
        if base_req > 0 and req[-1][1] < base_req * 0.75:
            drop_last = True
            drop_toi = req[-1][0]
    if drop_last:
        req = req[:-1]; err = err[:-1]; p95 = p95[:-1]; tout = tout[:-1]
        serr = serr[:-1]; bps = bps[:-1]; retr = retr[:-1]; zero = zero[:-1]

    # 对比窗口（前一天 / 上周同一天）：只用于展示对比曲线，不参与异常事件检测
    compare = None
    if f_cmp:
        c_app = f_cmp[0].result()
        c_net = [] if v6_svcs else f_cmp[1].result()
        if c_app:
            ch = c_app[0].get("HISTORY") or []
            cn = (c_net[0].get("HISTORY") or []) if c_net else []

            def _pk(hist, key):
                # 时间戳平移回当前窗口，前端直接叠加在现曲线上
                return [{"t": (t + shift) * 1000, "v": v} for t, v in vals(hist, key)]

            compare = {
                "mode": cmp,
                "label": "昨天" if cmp == "day" else "上周同一天",
                "start": c_start * 1000, "end": c_end * 1000,
                "series": {
                    "requests": _pk(ch, "req"),
                    "error_ratio": _pk(ch, "err"),
                    "p95": _pk(ch, "p95"),
                    "retrans": _pk(cn, "n_retrans"),
                },
            }

    def cur(pts):
        return pts[-1][1] if pts else 0.0

    last = {"requests": cur(req), "error_ratio": cur(err), "p95": cur(p95),
            "timeouts": cur(tout), "server_errors": cur(serr),
            "throughput": cur(bps), "retrans": cur(retr), "zero_win": cur(zero)}
    prev = {"requests": statistics.mean([v for _, v in vals(prev_hist, "req")] or [0]),
            "error_ratio": statistics.mean([v for _, v in vals(prev_hist, "err")] or [0]),
            "p95": statistics.mean([v for _, v in vals(prev_hist, "p95")] or [0]),
            "timeouts": statistics.mean([v for _, v in vals(prev_hist, "tout")] or [0])}
    if prev_net:
        nh = prev_net[0]["HISTORY"]
        prev["throughput"] = statistics.mean([v for _, v in vals(nh, "n_bps")] or [0])
        prev["retrans"] = statistics.mean([v for _, v in vals(nh, "n_retrans")] or [0])

    # services：服务列表 / 服务分组序列都已在上面的并发批次里提交，这里只是取结果
    svc_rows = [] if v6_svcs else f_svc.result()
    svc_series_rows = [] if v6_svcs else f_svc_series.result()
    svc_rows = [r for r in svc_rows if not _excluded_name(r.get("auto_service"))]
    sparks = {}
    svc_series = {}
    for row in svc_series_rows:
        name = row.get("auto_service")
        if not name or _excluded_name(name):
            continue
        hist = sorted(row.get("HISTORY") or [], key=lambda x: x.get("toi", 0))
        sparks[name] = [h.get("s_req", 0) for h in hist
                        if h.get("toi") != drop_toi and h.get("s_req") is not None]
        svc_series[name] = {
            "req": [p for p in series_from(hist, "s_req") if p[0] != drop_toi],
            "err": [p for p in series_from(hist, "s_err") if p[0] != drop_toi],
            "p95": [p for p in series_from(hist, "s_rrt") if p[0] != drop_toi],
            "tout": [p for p in series_from(hist, "s_tout") if p[0] != drop_toi],
            "retr": [],
        }
    if f_nsr and not v6_svcs:
        try:
            nsr = f_nsr.result()
            for row in nsr:
                nm = row.get("auto_service")
                if nm in svc_series:
                    hist = sorted(row.get("HISTORY") or [], key=lambda x: x.get("toi", 0))
                    svc_series[nm]["retr"] = [p for p in series_from(hist, "n_retrans")
                                               if p[0] != drop_toi]
        except Exception:
            pass

    # 服务名 → 业务系统名（v7 的 biz-services；6.6 没有该接口则退回按服务分组）
    biz_map = {}
    if not biz:
        try:
            _, bsvcs = f_bizdata.result()
            if _BIZ_V6.get(env["id"]):
                bsvcs = []
            for s in bsvcs:
                sysname = s.get("SYSTEM_NAME") or "未命名业务"
                for n in [s.get("NAME")] + (s.get("RESOURCES_NAMES") or []):
                    if n and n not in biz_map:
                        biz_map[n] = sysname
        except Exception:
            biz_map = {}

    def svc_item(r):
        return {"name": r.get("auto_service"), "requests": r.get("requests", 0) or 0,
                "error_ratio": r.get("error_ratio", 0) or 0, "rrt": r.get("rrt", 0) or 0,
                "timeouts": r.get("timeouts", 0) or 0,
                "business": biz_map.get(r.get("auto_service")),
                "spark": sparks.get(r.get("auto_service"), [])[-30:]}

    service_items = [svc_item(r) for r in svc_rows]

    if v6_svcs:
        # ---- 6.6 业务定义：每个业务服务是一组 SEARCH_PARAMS 条件 → 转成 application_map 的 WHERE 单独查询
        _v6_metrics = [("Sum(`request`)", "req"), ("Avg(`error_ratio`)", "err"),
                       ("Avg(`rrt`)", "rrt"), ("Percentile(`rrt`,0.95)", "p95"),
                       ("Sum(`timeout`)", "tout")]

        def _v6_one(sv):
            _w = _v6_app_where(env, sv.get("SEARCH_PARAMS") or {})
            if _w is False:
                return sv.get("NAME"), None
            try:
                _ar = top_series(env, "flow_metrics", "application", _v6_metrics,
                                 start, end, interval, where=_w)
                return sv.get("NAME"), (_ar[0].get("HISTORY") or []) if _ar else []
            except Exception:
                return sv.get("NAME"), None

        _v6_res = {}
        with ThreadPoolExecutor(max_workers=8) as ex:
            for _nm, _hist in ex.map(_v6_one, v6_svcs):
                _v6_res[_nm] = _hist

        service_items = []
        svc_series = {}
        sparks = {}
        for sv in v6_svcs:
            nm = sv.get("NAME")
            hist = sorted(_v6_res.get(nm) or [], key=lambda x: x.get("toi", 0))
            hist = [h for h in hist if h.get("toi") != drop_toi]
            rq = [p for p in series_from(hist, "req") if p[0] != drop_toi]
            er = [p for p in series_from(hist, "err") if p[0] != drop_toi]
            rr = [p for p in series_from(hist, "rrt") if p[0] != drop_toi]
            p9 = [p for p in series_from(hist, "p95") if p[0] != drop_toi]
            to = [p for p in series_from(hist, "tout") if p[0] != drop_toi]
            tot = sum(v for _, v in rq) or 0.0
            if tot > 0:
                errmap = dict(er); rrmap = dict(rr)
                errv = sum(errmap.get(t, 0) * v for t, v in rq) / tot
                rrtv = sum(rrmap.get(t, 0) * v for t, v in rq) / tot
            else:
                errv = rrtv = 0.0
            service_items.append({"name": nm, "requests": tot, "error_ratio": errv,
                                  "rrt": rrtv, "timeouts": sum(v for _, v in to),
                                  "business": biz_name, "spark": [v for _, v in rq[-30:]]})
            svc_series[nm] = {"req": rq, "err": er, "p95": p9, "tout": to, "retr": []}
            sparks[nm] = [v for _, v in rq[-30:]]

    v6_biz_series = None
    if not biz and _BIZ_V6.get(env.get("id")):
        # demo 6.6.9：未选业务时按业务系统分组（每业务按其服务条件并集查 application_map），与 cloud 对齐
        try:
            _systems, _all_sv = _biz_data(env)
            _v6b_specs = []
            for _sy in _systems:
                _svs = [x for x in _all_sv if x.get("SYSTEM_ID") == _sy.get("ID")
                        and not _excluded_name(x.get("NAME"))
                        and _v6_app_where(env, x.get("SEARCH_PARAMS") or {}) is not False]
                if not _svs:
                    continue
                _w = _v6_app_union_where(env, _svs)
                if _w is False:
                    continue
                _v6b_specs.append((_sy.get("NAME"), _w, len(_svs)))
            _v6b_metrics = [("Sum(`request`)", "req"), ("Avg(`error_ratio`)", "err"),
                            ("Avg(`rrt`)", "rrt"), ("Percentile(`rrt`,0.95)", "p95"),
                            ("Sum(`timeout`)", "tout")]

            def _v6b_one(spec):
                _nm, _w, _cnt = spec
                try:
                    _ar = top_series(env, "flow_metrics", "application", _v6b_metrics,
                                     start, end, interval, where=_w)
                    return _nm, ((_ar[0].get("HISTORY") or []) if _ar else [])
                except Exception:
                    return _nm, None

            _v6b_res = {}
            with ThreadPoolExecutor(max_workers=8) as ex:
                for _nm, _hist in ex.map(_v6b_one, _v6b_specs):
                    _v6b_res[_nm] = _hist

            # 未归属业务 = 所有可用业务条件并集的补集（与选择「未归属业务」时同口径），也进业务健康 Top
            _up = ["(" + _w + ")" for _nm, _w, _cnt in _v6b_specs if _w]
            _un_w = ("NOT (" + " OR ".join(_up) + ")") if _up else None
            try:
                _ar_u = top_series(env, "flow_metrics", "application", _v6b_metrics,
                                   start, end, interval, where=_un_w)
                _un_hist = (_ar_u[0].get("HISTORY") or []) if _ar_u else []
            except Exception:
                _un_hist = []
            if _un_hist:
                try:
                    _ar_g = top_series(env, "flow_metrics", "application", [("Sum(`request`)", "rg")],
                                       start, end, interval, group=("auto_service", "auto_service_id"),
                                       top="500", where=_un_w)
                    _un_cnt = len({r.get("auto_service") for r in (_ar_g or [])
                                   if r.get("auto_service")
                                   and not _excluded_name(r.get("auto_service"))})
                except Exception:
                    _un_cnt = 0
                _v6b_specs.append(("未归属业务", _un_w, _un_cnt))
                _v6b_res["未归属业务"] = _un_hist

            _rows = []
            _series = {}
            for _nm, _w, _cnt in _v6b_specs:
                hist = sorted(_v6b_res.get(_nm) or [], key=lambda x: x.get("toi", 0))
                hist = [h for h in hist if h.get("toi") != drop_toi]
                rq = [p for p in series_from(hist, "req") if p[0] != drop_toi]
                if not rq:
                    continue
                er = [p for p in series_from(hist, "err") if p[0] != drop_toi]
                rr = [p for p in series_from(hist, "rrt") if p[0] != drop_toi]
                p9 = [p for p in series_from(hist, "p95") if p[0] != drop_toi]
                to = [p for p in series_from(hist, "tout") if p[0] != drop_toi]
                tot = sum(v for _, v in rq) or 0.0
                if tot > 0:
                    errmap = dict(er); rrmap = dict(rr)
                    errv = sum(errmap.get(t, 0) * v for t, v in rq) / tot
                    rrtv = sum(rrmap.get(t, 0) * v for t, v in rq) / tot
                else:
                    errv = rrtv = 0.0
                _rows.append({"name": _nm, "requests": tot, "error_ratio": errv,
                              "rrt": rrtv, "timeouts": sum(v for _, v in to),
                              "members": _cnt, "spark": [v for _, v in rq[-30:]]})
                _series[_nm] = {"req": rq, "err": er, "p95": p9, "tout": to, "retr": []}
            if _rows:
                _rows.sort(key=lambda x: -x["requests"])
                group_mode = "business"
                table_rows = _rows
                v6_biz_series = _series
        except Exception:
            v6_biz_series = None

    if not biz and biz_map:
        # 未选择业务 → 按业务系统聚合；对不上的服务归入「未归属业务」
        group_mode = "business"
        groups = {}
        for it in service_items:
            g = it["business"] or "未归属业务"
            acc = groups.setdefault(g, {"name": g, "requests": 0, "timeouts": 0,
                                        "_err_w": 0.0, "_rrt_w": 0.0,
                                        "_members": set(), "_sparks": []})
            w = it["requests"] or 0
            acc["requests"] += w
            acc["timeouts"] += it["timeouts"]
            acc["_err_w"] += it["error_ratio"] * w
            acc["_rrt_w"] += it["rrt"] * w
            # 同名服务在 DeepFlow 可能返回多行（不同 auto_service id），业务卡片的服务数按名称去重。
            if it.get("name"):
                acc["_members"].add(it["name"])
            if it["spark"]:
                acc["_sparks"].append(it["spark"])
        table_rows = []
        for acc in groups.values():
            w = acc["requests"] or 1
            n = max((len(s) for s in acc["_sparks"]), default=0)
            spark = [0.0] * min(n, 30)
            for s in acc["_sparks"]:
                tail = s[-30:]
                off = len(spark) - len(tail)
                for i, v in enumerate(tail):
                    spark[off + i] += v or 0
            table_rows.append({"name": acc["name"], "requests": acc["requests"],
                               "error_ratio": acc["_err_w"] / w, "rrt": acc["_rrt_w"] / w,
                               "timeouts": acc["timeouts"], "members": len(acc["_members"]),
                               "spark": spark})
        table_rows.sort(key=lambda x: -x["requests"])
    elif not v6_biz_series:
        group_mode = "service"
        table_rows = service_items[:12]

    if service:
        _inst = []
        try:
            for _r in (f_inst_series.result() or []):
                _nm = _r.get("auto_instance")
                if not _nm:
                    continue
                _hh = sorted(_r.get("HISTORY") or [], key=lambda x: x.get("toi", 0))
                _hh = [h for h in _hh if h.get("toi") != drop_toi]
                _rq = [p for p in series_from(_hh, "i_req") if p[0] != drop_toi]
                _tot = sum(v for _, v in _rq) or 0.0
                if _tot <= 0:
                    continue
                _er = [p for p in series_from(_hh, "i_err") if p[0] != drop_toi]
                _rr = [p for p in series_from(_hh, "i_rrt") if p[0] != drop_toi]
                _to = [p for p in series_from(_hh, "i_tout") if p[0] != drop_toi]
                _em = dict(_er); _rm = dict(_rr)
                _errv = sum(_em.get(t, 0) * v for t, v in _rq) / _tot
                _rrtv = sum(_rm.get(t, 0) * v for t, v in _rq) / _tot
                _inst.append({"name": _nm, "requests": _tot, "error_ratio": _errv,
                              "rrt": _rrtv, "timeouts": sum(v for _, v in _to),
                              "spark": [v for _, v in _rq[-30:]]})
        except Exception:
            _inst = []
        if _inst:
            _inst.sort(key=lambda x: -x["requests"])
            group_mode = "instance"
            table_rows = _inst[:12]

    proto_rows = f_proto.result()
    protocols = []
    for r in proto_rows:
        hist = sorted(r.get("HISTORY") or [], key=lambda x: x.get("toi", 0))
        # 7.1.9 会多返回尾部 toi 有值但指标全为 null 的桶：取最后一个非空点，别让 null 覆盖掉数据
        hist = [h for h in hist if h.get("toi") != drop_toi and h.get("p_req") is not None]
        if not hist:
            continue
        p_last = hist[-1]
        protocols.append({
            "code": r.get("l7_protocol"),
            "requests": p_last.get("p_req", 0) or 0,
            "error_ratio": p_last.get("p_err", 0) or 0,
            "rrt": p_last.get("p_rtt", 0) or 0,
            "spark": [h.get("p_req", 0) or 0 for h in hist[-30:]],
        })

    _tm["query"] = time.perf_counter() - _tq0
    _tq1 = time.perf_counter()

    # ---------------------------------------------------------------- issues
    issues = []

    def add(sev, kind, title, detail, value=None, metric=None):
        issues.append({"severity": sev, "kind": kind, "title": title,
                       "detail": detail, "value": value, "metric": metric})

    # 扫描整个时间窗口里的异常段（不只是最后一个点）：
    # 一次已经恢复的尖峰同样要报出来，并给出时间段、峰值与是否仍在持续。
    def episodes(pts, mode, ratio, use_z=False, zmin=3.5):
        vals = [v for _, v in pts]
        if len(vals) < 8:
            return []
        base = median(vals)
        m = mad(vals) if use_z else 0.0
        flags = []
        for v in vals:
            ok = base > 0 and (v > base * ratio if mode == "high" else v < base * ratio)
            if ok and use_z:
                ok = m > 0 and 0.6745 * (v - base) / m > zmin
            flags.append(ok)
        runs, cur = [], []
        for i, f in enumerate(flags):
            if f:
                cur.append(i)
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        return [(r, base) for r in runs]

    def clock(t):
        local = time.localtime(t)
        if time.localtime().tm_mday != local.tm_mday:
            return time.strftime("%m-%d %H:%M", local)
        return time.strftime("%H:%M", local)

    def add_episode(sev, title, metric, pts, run, base, peak, peak_i, fmt, business=None, service=None):
        t0, t1 = clock(pts[run[0]][0]), clock(pts[run[-1]][0])
        span = t0 if t0 == t1 else f"{t0}–{t1}"
        ongoing = run[-1] == len(pts) - 1
        add(sev, "now", title, f"{span} {fmt(peak, base)} · {'持续中' if ongoing else '已恢复'}",
            peak, metric)
        issues[-1].update({"start": pts[run[0]][0] * 1000, "end": pts[run[-1]][0] * 1000,
                           "peak_at": pts[peak_i][0] * 1000, "ongoing": ongoing,
                           "business": business, "service": service})

    def detect(err_s, p95_s, req_s, tout_s, retr_s, business=None, service=None):
        for run, base in episodes(err_s, "high", T["err_ratio"], use_z=True, zmin=T["err_z"]):
            vv = [err_s[i][1] for i in run]
            peak = max(vv)
            if peak - base < T["err_delta_pp"]:
                continue
            add_episode("critical", "错误率异常升高", "error_ratio", err_s, run, base, peak,
                        run[vv.index(peak)],
                        lambda v, b: f"峰值 {v:.2f}%（基线 {b:.2f}%）", business=business, service=service)

        for run, base in episodes(p95_s, "high", T["p95_ratio"]):
            vv = [p95_s[i][1] for i in run]
            peak = max(vv)
            if peak / 1000.0 < T["p95_min_ms"] or (peak - base) / 1000.0 < T["p95_delta_ms"]:
                continue
            add_episode("warning", "P95 时延劣化", "p95", p95_s, run, base, peak,
                        run[vv.index(peak)],
                        lambda v, b: f"峰值 {v/1000:.0f} ms（基线 {b/1000:.0f} ms，{v/b:.1f}×）",
                        business=business, service=service)

        for run, base in episodes(req_s, "low", T["req_low"]):
            if base < T["req_min_base"]:
                continue
            vv = [req_s[i][1] for i in run]
            peak = min(vv)
            add_episode("warning", "请求量骤降", "requests", req_s, run, base, peak,
                        run[vv.index(peak)],
                        lambda v, b: f"最低 {v:,.0f}/min（基线 {b:,.0f}/min）", business=business, service=service)

        for run, base in episodes(req_s, "high", T["req_high"]):
            if base < T["req_min_base"]:
                continue
            vv = [req_s[i][1] for i in run]
            peak = max(vv)
            add_episode("warning", "请求量突增", "requests", req_s, run, base, peak,
                        run[vv.index(peak)],
                        lambda v, b: f"峰值 {v:,.0f}/min（基线 {b:,.0f}/min）", business=business, service=service)

        for run, base in episodes(tout_s, "high", T["tout_ratio"]):
            vv = [tout_s[i][1] for i in run]
            peak = max(vv)
            if peak < T["tout_min"] or peak - base < T["tout_delta"]:
                continue
            add_episode("critical", "超时数激增", "timeouts", tout_s, run, base, peak,
                        run[vv.index(peak)],
                        lambda v, b: f"峰值 {v:,.0f}/min（基线 {b:,.0f}/min）", business=business, service=service)

        for run, base in episodes(retr_s, "high", T["retr_ratio"]):
            vv = [retr_s[i][1] for i in run]
            peak = max(vv)
            if peak > T["retr_min_pct"] / 100.0:
                add_episode("warning", "TCP 重传率升高", "retrans", retr_s, run, base, peak,
                            run[vv.index(peak)],
                            lambda v, b: f"峰值 {v*100:.2f}%（基线 {b*100:.2f}%）", business=business, service=service)

    def _trim(pts):
        return [p for p in pts if not drop_toi or p[0] != drop_toi]

    band_issues = []   # 只用于给「业务汇总曲线」画阴影带，不出现在异常事件列表里
    if service:
        # 服务级筛选：主序列已经是该服务自己的序列，直接检测即可（curve 与事件同口径）
        detect(err, p95, req, tout, retr, business=biz_name, service=service)
    elif biz:
        # 选中业务 + 全部服务：汇总级事件仅对齐汇总曲线阴影带；异常事件列表只列服务级
        _n0 = len(issues)
        detect(err, p95, req, tout, retr, business=biz_name)
        band_issues = issues[_n0:]
        del issues[_n0:]
        for nm, ss in svc_series.items():
            detect(ss["err"], ss["p95"], ss["req"], ss["tout"], ss["retr"],
                   business=biz_name, service=nm)
    elif v6_biz_series:
        # demo 6.6.9 全部业务：按业务系统逐一检测
        for nm, ss in v6_biz_series.items():
            detect(ss["err"], ss["p95"], ss["req"], ss["tout"], ss["retr"], business=nm)
    elif biz or not biz_map:
        # 选中业务但没拿到服务序列（异常兜底）→ 业务聚合；demo（无业务映射）→ 全局检测
        detect(err, p95, req, tout, retr, business=biz_name if biz else None)
    else:
        # 未选业务：按业务逐一检测，每条事件标明所属业务
        groups = {}
        for it in service_items:
            g = it.get("business") or "未归属业务"
            groups.setdefault(g, []).append(it.get("name"))

        def biz_detect(item):
            gname, names = item
            qlist = ",".join("'" + str(n).replace("'", "''") + "'" for n in names)
            wh = "auto_service IN (" + qlist + ")"
            ar = top_series(env, "flow_metrics", "application",
                            [("Sum(`request`)", "req"), ("Avg(`error_ratio`)", "err"),
                             ("Percentile(`rrt`,0.95)", "p95"), ("Sum(`timeout`)", "tout")],
                            start, end, interval, where=wh)
            ahist = (ar[0].get("HISTORY") or []) if ar else []
            nhist = []
            try:
                nr = top_series(env, "flow_metrics", "network",
                                [("Avg(`retrans_ratio`)", "n_retrans")],
                                start, end, interval, where=wh)
                nhist = (nr[0].get("HISTORY") or []) if nr else []
            except Exception:
                nhist = []
            ss = {k: _trim(vals(ahist, k)) for k in ("err", "p95", "req", "tout")}
            ss["retr"] = _trim(vals(nhist, "n_retrans"))
            detect(ss["err"], ss["p95"], ss["req"], ss["tout"], ss["retr"], business=gname)

        # 复用同一个线程池：7 个业务组 × (application + network) 并发
        list(POOL.map(biz_detect, list(groups.items())))

    POOL.shutdown(wait=True)

    total_req = sum((s.get("requests") or 0) for s in service_items) or 1
    offenders = [s for s in service_items
                 if (s.get("requests") or 0) > total_req * 0.02
                 and (s.get("error_ratio") or 0) > max(50.0, last["error_ratio"] * 1.8)]
    offenders.sort(key=lambda s: -(s.get("error_ratio") or 0))
    if service or v6_biz_series or v6_svcs:
        # v6 业务模式：service_items 来自 auto_service 视角，不属于业务定义的服务 → 不用它出「服务 快照」事件
        offenders = []
    for s in offenders[:3]:
        # 标注所属业务，异常时能直接定位「哪个业务的哪个服务」
        bname = s.get("business") or (biz_name if biz else ("未归属业务" if biz_map else None))
        suffix = f"（{bname}）" if bname else ""
        add("warning", "now",
            f"服务 {s.get('name')}{suffix} 错误率 {s.get('error_ratio'):.0f}%",
            f"请求 {s.get('requests', 0):,.0f}，显著高于全局 {last['error_ratio']:.1f}%",
            s.get("error_ratio"), "service")
        issues[-1]["ongoing"] = True
        issues[-1]["business"] = bname
        issues[-1]["service"] = s.get("name")

    # 进行中的排前面，其次按严重程度，再按发生时间倒序
    order = {"critical": 0, "warning": 1, "info": 2}
    issues.sort(key=lambda i: (0 if i.get("ongoing") else 1,
                               order.get(i["severity"], 9), -i.get("end", 0)))

    penalty = {"critical": 22, "warning": 10, "info": 3}
    # 同一个指标可能反复波动：计分只取该指标最严重的一起，避免重复扣分
    counted = {}
    for i in issues:
        k = (i.get("business") or "") + "|" + (i.get("metric") or i["title"])
        if k not in counted or penalty[i["severity"]] > counted[k]:
            counted[k] = penalty[i["severity"]]
    score = max(0, min(100, 100 - sum(counted.values())))
    grade = "优秀" if score >= 85 else "良好" if score >= 70 else "需关注" if score >= 50 else "风险"

    def pack(pts):
        return [{"t": t * 1000, "v": v} for t, v in pts]

    _tm["detect"] = time.perf_counter() - _tq1
    _tm["total"] = time.perf_counter() - _tm0
    timing = {k: round(v * 1000, 1) for k, v in _tm.items()}
    # 服务墙：选中业务后需要该业务下全部服务（不只是「服务健康 Top」的前 12 行）
    wall_service_items = []
    if biz and not service:
        for it in service_items:
            nm = it.get("name")
            if not nm:
                continue
            wall_service_items.append({
                "name": nm,
                "requests": it.get("requests") or 0,
                "error_ratio": it.get("error_ratio") or 0,
                "rrt": it.get("rrt") or 0,
                "timeouts": it.get("timeouts") or 0,
                "spark": (it.get("spark") or [])[-30:],
            })
    return {
        "generated_at": int(time.time() * 1000),
        "timing": timing,
        "environment": {"id": env["id"], "name": env.get("name", env["id"]),
                        "base": base_url(env)},
        "business": {"id": biz, "name": biz_name} if biz else None,
        "range_minutes": minutes,
        "window": {"start": start * 1000, "end": end * 1000},
        "compare": compare,
        "thresholds": T,
        "health": {"score": score, "grade": grade,
                   "issues_now": len(issues), "issues_forecast": 0,
                   "issues_ongoing": sum(1 for i in issues if i.get("ongoing"))},
        "kpi": last, "prev": prev,
        "series": {"requests": pack(req), "error_ratio": pack(err), "p95": pack(p95),
                   "timeouts": pack(tout), "throughput": pack(bps),
                   "retrans": pack(retr), "zero_win": pack(zero)},
        "group_mode": group_mode,
        "service_options": ([s.get("NAME") for s in v6_svcs if s.get("NAME")] if v6_svcs
                            else list(dict.fromkeys(r.get("auto_service") for r in svc_rows
                                                     if r.get("auto_service")))),
        "services": table_rows,
        "service_items": wall_service_items,
        "protocols": protocols,
        "issues": issues,
        "band_issues": band_issues,
    }


# ---------------------------------------------------------------- business wall
# 业务全景状态：把「不选业务」时业务健康看板算出的业务级数据，按业务系统拆成可一屏扫视
# 的状态卡片。健康分与异常检测完全复用 build_report，避免墙上状态和详情页口径不一致。
_WALL_PENALTY = {"critical": 22, "warning": 10, "info": 3}
_WALL_STATUS_RANK = {"risk": 0, "warning": 1, "normal": 2, "nodata": 3}


def _wall_grade(score):
    return "优秀" if score >= 85 else "良好" if score >= 70 else "需关注" if score >= 50 else "风险"


def _wall_status(score, issues):
    """业务全景状态状态看窗口内异常事件，而不是只看 70/50 的健康分档位：
    单个 warning 只扣 10 分，仍会落在「优秀/良好」，但业务全景状态需要把它标成需关注。"""
    sevs = {i.get("severity") for i in (issues or [])}
    if "critical" in sevs:
        return "risk"
    if "warning" in sevs:
        return "warning"
    if score < 50:
        return "risk"
    return "normal"


def _wall_health(issues):
    """按业务健康看板同一套扣分规则计算单个业务的健康分。"""
    issues = issues or []
    counted = {}
    for i in issues:
        sev = i.get("severity") or "info"
        k = i.get("metric") or i.get("title") or ""
        p = _WALL_PENALTY.get(sev, 3)
        if k not in counted or p > counted[k]:
            counted[k] = p
    score = max(0, min(100, 100 - sum(counted.values())))
    return {
        "score": score,
        "grade": _wall_grade(score),
        "status": _wall_status(score, issues),
        "issues": len(issues),
        "issues_ongoing": sum(1 for i in issues if i.get("ongoing")),
        "critical": sum(1 for i in issues if i.get("severity") == "critical"),
        "warning": sum(1 for i in issues if i.get("severity") == "warning"),
    }


def _wall_issue_preview(issues, limit=2):
    out = []
    for i in (issues or [])[:limit]:
        out.append({
            "severity": i.get("severity") or "info",
            "title": i.get("title") or "",
            "detail": i.get("detail") or "",
            "ongoing": bool(i.get("ongoing")),
        })
    return out


def _wall_tile(name, bid, kind, row, issues, services_count=0):
    has_data = bool(row and ((row.get("requests") or 0) > 0 or (row.get("spark") or [])))
    if not has_data:
        return {
            "id": bid,
            "name": name,
            "kind": kind,
            "services": int(services_count or (row or {}).get("members") or 0),
            "has_data": False,
            "requests": None,
            "error_ratio": None,
            "rrt": None,
            "timeouts": None,
            "spark": [],
            "health": {
                "score": None, "grade": None, "status": "nodata",
                "issues": 0, "issues_ongoing": 0, "critical": 0, "warning": 0,
            },
            "issues_preview": [],
        }
    health = _wall_health(issues)
    return {
        "id": bid,
        "name": name,
        "kind": kind,
        "services": int((row or {}).get("members") or services_count or 0),
        "has_data": True,
        "requests": row.get("requests"),
        "error_ratio": row.get("error_ratio"),
        "rrt": row.get("rrt"),
        "timeouts": row.get("timeouts"),
        "spark": row.get("spark") or [],
        "health": health,
        "issues_preview": _wall_issue_preview(issues),
    }


def _wall_from_overview(env, ov):
    """由 build_report(biz=None) 的响应构造业务全景状态数据。

    业务系统清单以 list_biz_systems() 为准（没有流量的业务也要出现在墙上，状态记「无数据」）；
    未归属业务只在其窗口内有流量时出现；有流量但业务系统列表里没有的行也不会丢。
    """
    issues_all = ov.get("issues") or []
    by_biz = {}
    for i in issues_all:
        b = i.get("business")
        if b:
            by_biz.setdefault(b, []).append(i)
    rows = (ov.get("services") or []) if ov.get("group_mode") == "business" else []
    row_by_name = {}
    for r in rows:
        nm = r.get("name")
        if nm and nm not in row_by_name:
            row_by_name[nm] = r
    list_error = None
    try:
        systems = list_biz_systems(env)
    except Exception as e:
        systems = []
        list_error = str(e)
    tiles = []
    seen = set()
    for s in systems:
        nm = s.get("name") or ""
        if not nm or nm in seen:
            continue
        r = row_by_name.get(nm)
        tiles.append(_wall_tile(nm, s.get("id"), "business", r,
                                by_biz.get(nm) or [], s.get("services") or 0))
        seen.add(nm)
    for r in rows:
        nm = r.get("name") or ""
        if not nm or nm in seen:
            continue
        if nm == "未归属业务":
            tiles.append(_wall_tile(nm, "__unassigned__", "unassigned", r,
                                    by_biz.get(nm) or [], r.get("members") or 0))
        else:
            tiles.append(_wall_tile(nm, None, "business", r,
                                    by_biz.get(nm) or [], r.get("members") or 0))
        seen.add(nm)
    tiles.sort(key=lambda t: (
        _WALL_STATUS_RANK.get((t.get("health") or {}).get("status"), 9),
        -((t.get("requests") or 0)),
        t.get("name") or "",
    ))
    counts = {"normal": 0, "warning": 0, "risk": 0, "nodata": 0}
    for t in tiles:
        st = (t.get("health") or {}).get("status") or "nodata"
        counts[st] = counts.get(st, 0) + 1
    he = ov.get("health") or {}
    summary = {
        "total": len(tiles),
        "configured": len(systems),
        "unassigned": any(t.get("kind") == "unassigned" for t in tiles),
        "normal": counts.get("normal", 0),
        "warning": counts.get("warning", 0),
        "risk": counts.get("risk", 0),
        "nodata": counts.get("nodata", 0),
        "issues_total": len(issues_all),
        "issues_ongoing": sum(1 for i in issues_all if i.get("ongoing")),
        "overall_score": he.get("score"),
        "overall_grade": he.get("grade"),
    }
    return {
        "generated_at": ov.get("generated_at") or int(time.time() * 1000),
        "environment": ov.get("environment"),
        "window": ov.get("window"),
        "range_minutes": ov.get("range_minutes"),
        "group_mode": ov.get("group_mode"),
        "timing": ov.get("timing"),
        "summary": summary,
        "businesses": tiles,
        "list_error": list_error,
    }


def _service_wall_tile(name, row, issues):
    has_data = bool(issues) or bool(row and ((row.get("requests") or 0) > 0
                                             or (row.get("spark") or [])))
    if not has_data:
        return {
            "name": name,
            "has_data": False,
            "requests": None,
            "error_ratio": None,
            "rrt": None,
            "timeouts": None,
            "spark": [],
            "health": {
                "score": None, "grade": None, "status": "nodata",
                "issues": 0, "issues_ongoing": 0, "critical": 0, "warning": 0,
            },
            "issues_preview": [],
        }
    health = _wall_health(issues)
    return {
        "name": name,
        "has_data": True,
        "requests": (row or {}).get("requests"),
        "error_ratio": (row or {}).get("error_ratio"),
        "rrt": (row or {}).get("rrt"),
        "timeouts": (row or {}).get("timeouts"),
        "spark": (row or {}).get("spark") or [],
        "health": health,
        "issues_preview": _wall_issue_preview(issues),
    }


def _merge_service_wall_rows(rows):
    """把同名服务的基础指标合并成一张服务卡片（DeepFlow 可能返回多行同名服务）。"""
    acc = {}
    for r in rows or []:
        nm = r.get("name")
        if not nm:
            continue
        a = acc.setdefault(nm, {
            "name": nm, "requests": 0.0, "timeouts": 0.0,
            "_err_w": 0.0, "_rrt_w": 0.0, "_sparks": [],
        })
        w = float(r.get("requests") or 0)
        a["requests"] += w
        a["timeouts"] += float(r.get("timeouts") or 0)
        a["_err_w"] += float(r.get("error_ratio") or 0) * w
        a["_rrt_w"] += float(r.get("rrt") or 0) * w
        spark = r.get("spark") or []
        if spark:
            a["_sparks"].append(spark)
    out = []
    for nm, a in acc.items():
        n = max((len(s) for s in a["_sparks"]), default=0)
        spark = [0.0] * min(n, 30)
        for s in a["_sparks"]:
            tail = s[-30:]
            off = len(spark) - len(tail)
            for i, v in enumerate(tail):
                spark[off + i] += float(v or 0)
        w = a["requests"] or 1
        out.append({
            "name": nm,
            "requests": a["requests"],
            "error_ratio": a["_err_w"] / w if a["requests"] else 0,
            "rrt": a["_rrt_w"] / w if a["requests"] else 0,
            "timeouts": a["timeouts"],
            "spark": spark,
        })
    return out


def _service_wall_from_overview(ov):
    """由 build_report(biz=...) 的响应构造服务墙数据。

    服务清单来自该业务的服务级基础指标（service_items），检查窗口内的服务级异常事件后
    按与业务健康看板相同的健康分 / 扣分口径给出状态。正常 / 需关注 / 风险 / 无数据的
    判定与业务全景状态一致，点击服务进入只筛选该服务的业务健康看板。
    """
    issues_all = ov.get("issues") or []
    by_service = {}
    for i in issues_all:
        svc = i.get("service")
        if svc:
            by_service.setdefault(svc, []).append(i)
    rows = _merge_service_wall_rows(ov.get("service_items") or [])
    row_by_name = {}
    for r in rows:
        nm = r.get("name")
        if nm and nm not in row_by_name:
            row_by_name[nm] = r
    names = list(row_by_name.keys())
    for nm in by_service:
        if nm not in row_by_name:
            row_by_name[nm] = None
            names.append(nm)
    tiles = [_service_wall_tile(nm, row_by_name.get(nm), by_service.get(nm) or [])
             for nm in names]
    tiles.sort(key=lambda t: (
        _WALL_STATUS_RANK.get((t.get("health") or {}).get("status"), 9),
        -((t.get("requests") or 0)),
        t.get("name") or "",
    ))
    counts = {"normal": 0, "warning": 0, "risk": 0, "nodata": 0}
    for t in tiles:
        st = (t.get("health") or {}).get("status") or "nodata"
        counts[st] = counts.get(st, 0) + 1
    he = ov.get("health") or {}
    summary = {
        "total": len(tiles),
        "normal": counts.get("normal", 0),
        "warning": counts.get("warning", 0),
        "risk": counts.get("risk", 0),
        "nodata": counts.get("nodata", 0),
        "issues_total": len(issues_all),
        "issues_ongoing": sum(1 for i in issues_all if i.get("ongoing")),
        "overall_score": he.get("score"),
        "overall_grade": he.get("grade"),
    }
    return {
        "generated_at": ov.get("generated_at") or int(time.time() * 1000),
        "environment": ov.get("environment"),
        "window": ov.get("window"),
        "range_minutes": ov.get("range_minutes"),
        "group_mode": ov.get("group_mode") or "service",
        "timing": ov.get("timing"),
        "business": ov.get("business"),
        "summary": summary,
        "services": tiles,
    }


def _service_wall_no_data_error(err):
    msg = str(err or "")
    return ("没有返回 flow_metrics.application 数据" in msg
            or "没有匹配的流量数据" in msg
            or "没有「未归属业务」" in msg)


def _service_wall_biz_name(env, biz):
    if biz == "__unassigned__":
        return "未归属业务"
    try:
        systems, _ = _biz_data(env)
    except Exception:
        return None
    row = next((s for s in systems if s.get("LCUUID") == biz), None)
    return (row or {}).get("NAME")


def _service_wall_empty(env, biz, biz_name, minutes, start_ts, end_ts):
    return {
        "generated_at": int(time.time() * 1000),
        "timing": {},
        "environment": {"id": env["id"], "name": env.get("name", env["id"]),
                        "base": base_url(env)},
        "business": {"id": biz, "name": biz_name},
        "range_minutes": minutes,
        "window": {"start": int(start_ts) * 1000, "end": int(end_ts) * 1000},
        "group_mode": "service",
        "summary": {
            "total": 0, "normal": 0, "warning": 0, "risk": 0, "nodata": 0,
            "issues_total": 0, "issues_ongoing": 0,
            "overall_score": None, "overall_grade": None,
        },
        "services": [],
        "empty_reason": "当前时间窗口内该业务没有流量数据",
    }


# -------------------------------------------------------------------- http
# ---------------------------------------------------- HTTP 请求资源 (l7_flow_log)
_L7_CHUNK_SECONDS = 30 * 60
_L7_MAX_CHUNKS = 8
_L7_ENV_LOCKS = {}
_L7_ENV_LOCKS_GUARD = threading.Lock()
_L7_BUCKETS = [("b4", "≥3 s", 3000000, 10 ** 15), ("b3", "1–3 s", 1000000, 3000000),
               ("b2", "0.5–1 s", 500000, 1000000), ("b1", "100–500 ms", 100000, 500000),
               ("b0", "<100 ms", 0, 100000)]


def _l7_env_lock(env):
    """同一环境的 l7_flow_log 查询全部串行：l7_flow_log 数据量大，并行会加重
    DeepFlow 负载并导致查询超时。HTTP / MySQL 两个资源接口共用这把锁。"""
    eid = str(env.get("id") or "_")
    with _L7_ENV_LOCKS_GUARD:
        lk = _L7_ENV_LOCKS.get(eid)
        if lk is None:
            lk = _L7_ENV_LOCKS[eid] = threading.RLock()
        return lk


def _l7_metric_is_avg(expr):
    return str(expr or "").strip().lower().startswith("avg(")


def _l7_count_alias(metrics):
    for expr, alias in metrics:
        if alias == "cnt" and not _l7_metric_is_avg(expr):
            return alias
    for expr, alias in metrics:
        if not _l7_metric_is_avg(expr):
            return alias
    return None


def _l7_row_metric(row, expr, alias, count_alias):
    """读取一行中某个指标的窗口值。优先用行级聚合（INCLUDE_HISTORY=False）；
    若旧版本仍返回 HISTORY，则按 Sum/Avg 口径在本地现算，保证兼容。"""
    if row.get(alias) is not None:
        try:
            return float(row.get(alias) or 0)
        except (TypeError, ValueError):
            return 0.0
    hist = row.get("HISTORY") or []
    if not hist:
        return 0.0
    if _l7_metric_is_avg(expr):
        if count_alias:
            num = sum((h.get(alias) or 0) * (h.get(count_alias) or 0) for h in hist)
            den = sum((h.get(count_alias) or 0) for h in hist)
            return num / den if den else 0.0
        vals = [h.get(alias) for h in hist if h.get(alias) is not None]
        return sum(vals) / len(vals) if vals else 0.0
    return sum((h.get(alias) or 0) for h in hist)


def _l7_top_once(env, metrics, tags, where, start, end, topn):
    ms = [f"{expr} AS `{alias}`" for expr, alias in metrics]
    gsel = ", ".join(tags)
    q = {"TOP": topn, "DATABASE": "flow_log", "TABLE": "l7_flow_log",
         "INCLUDE_HISTORY": False,
         "QUERIES": [{"QUERY_ID": "R1", "ROLES": ["R", "R"],
                      "SELECT": "newTag('R1') as query_id, " + ", ".join(ms) + ", " + gsel,
                      "TAGS": tags, "METRICS": ms, "GROUP_BY": gsel, "WHERE": where}],
         "SORT": {"ORDER_BY": f"'{metrics[0][1]}'", "SORTED_BY": "DESC"},
         "fill": "0", "time_start": start, "time_end": end, "interval": 60, "window_size": 1}
    j = env_request(env, "/api/statistics/v1/stats/querier/Top", q)
    return j.get("DATA") or []


def _l7_top(env, metrics, group, where, start, end, topn="20"):
    # l7_flow_log 有多个观测点（客户端网卡/容器节点/服务端网卡…）：所有路径数据查询都必须带
    # observation_point = 's'（服务端网卡），否则同一请求会被多个观测点重复统计。
    if not where or "observation_point" not in where:
        raise ApiError("l7_flow_log 查询必须带 observation_point 过滤条件")
    tags = [group] if isinstance(group, str) else list(group)
    start, end = int(start), int(end)
    if start >= end:
        return []
    count_alias = _l7_count_alias(metrics)
    # 少量多次：一个时间窗口按最多 30 分钟切片，串行执行后在本机合并。
    # 30 分钟窗口是客户侧实测可稳定返回的范围；1 小时窗口拆成 2 次查询。
    # 长窗口（数小时～30 天）限制最多 8 片，避免切片数量失控。
    # 每片各自取 TOP N 后合并：Sum 指标累加、Avg 按 cnt 加权；总量/分布是精确的，
    # 需要全局排序的资源 Top 列表在极端长尾上可能有少量偏差。
    span = end - start
    chunk = max(_L7_CHUNK_SECONDS, (span + _L7_MAX_CHUNKS - 1) // _L7_MAX_CHUNKS)
    merged = {}
    with _l7_env_lock(env):
        cs = start
        while cs < end:
            ce = min(end, cs + chunk)
            rows = _l7_top_once(env, metrics, tags, where, cs, ce, topn)
            for r in rows:
                key = tuple(r.get(t) for t in tags)
                rec = merged.get(key)
                if rec is None:
                    rec = {t: r.get(t) for t in tags}
                    for expr, alias in metrics:
                        rec[alias] = 0.0
                        if _l7_metric_is_avg(expr):
                            rec["__w_" + alias] = 0.0
                            rec["__c_" + alias] = 0.0
                    merged[key] = rec
                for expr, alias in metrics:
                    val = _l7_row_metric(r, expr, alias, count_alias)
                    if _l7_metric_is_avg(expr):
                        cnt = _l7_row_metric(r, "(row count)", count_alias, None) if count_alias else 1.0
                        rec["__w_" + alias] += val * cnt
                        rec["__c_" + alias] += cnt
                    else:
                        rec[alias] += val
            cs = ce
    out = []
    for rec in merged.values():
        for expr, alias in metrics:
            if _l7_metric_is_avg(expr):
                c = rec.pop("__c_" + alias, 0.0)
                w = rec.pop("__w_" + alias, 0.0)
                rec[alias] = (w / c) if c else 0.0
        out.append(rec)
    first = metrics[0][1]
    out.sort(key=lambda r: -(r.get(first) or 0))
    return out


def _hsum(rows, key="cnt"):
    total = 0.0
    for r in rows:
        v = r.get(key)
        if v is not None:
            total += v or 0
        else:
            total += sum((h.get(key) or 0) for h in (r.get("HISTORY") or []))
    return total


def _norm_resource(v):
    """接口 = 去掉查询参数后的请求路径（/api/x?productIds=1 → /api/x）。"""
    return str(v or "").split("?", 1)[0].split("#", 1)[0].strip()


def _merge_resources(items, with_avg=False, sort_by="count"):
    m = {}
    for it in items:
        p = _norm_resource(it.get("resource"))
        if not p:
            continue
        a = m.get(p)
        if a is None:
            a = m[p] = {"resource": p, "count": 0, "avg_ms": 0.0, "_w": 0.0}
        a["count"] += it.get("count", 0)
        if with_avg:
            a["_w"] += (it.get("avg_ms") or 0) * (it.get("count") or 0)
    out = []
    for a in m.values():
        if with_avg:
            a["avg_ms"] = round(a["_w"] / a["count"], 2) if a["count"] else 0
        a.pop("_w", None)
        out.append(a)
    if sort_by == "avg":
        out.sort(key=lambda x: (-(x.get("avg_ms") or 0), -x["count"]))
    else:
        out.sort(key=lambda x: -x["count"])
    return out


def _l7_scope_where(env, biz, service, start, end):
    """把当前选择的业务 / 服务翻译成 l7_flow_log 的 WHERE。
    返回 None=不过滤，False=匹配不到（结果应为空），否则返回 WHERE 字符串。"""
    if not biz:
        if not service:
            return None
        # 未选业务、只选服务：按 auto_service 过滤（l7 表用方向列 _0/_1）
        _sq = str(service).replace("'", "''")
        return "(auto_service_0 = '" + _sq + "' OR auto_service_1 = '" + _sq + "')"
    try:
        systems, services = _biz_data(env)
    except Exception:
        return None
    if _BIZ_V6.get(env.get("id")):
        def _usable_v6(xs):
            return [x for x in xs if not _excluded_name(x.get("NAME"))
                    and _v6_app_where(env, x.get("SEARCH_PARAMS") or {}) is not False]
        if biz == "__unassigned__":
            # 与 build_report 同口径：未归属业务 = 所有可用业务条件并集的补集
            ups = []
            for sy in systems:
                ss = _usable_v6([x for x in services if x.get("SYSTEM_ID") == sy.get("ID")])
                if not ss:
                    continue
                w = _v6_union_where(env, ss)
                if w is False:
                    continue
                if w is None:
                    return None
                ups.append("(" + w + ")")
            comp = ("NOT (" + " OR ".join(ups) + ")") if ups else None
            if service:
                _sq = str(service).replace("'", "''")
                _sc = "(auto_service_0 = '" + _sq + "' OR auto_service_1 = '" + _sq + "')"
                comp = _sc if not comp else comp + " AND " + _sc
            return comp
        sysrow = next((x for x in systems if x.get("LCUUID") == biz), None)
        if not sysrow:
            return False
        svcs = _usable_v6([x for x in services if x.get("SYSTEM_ID") == sysrow.get("ID")])
        if service:
            sv = next((x for x in svcs if x.get("NAME") == service), None)
            if sv is None:
                return False
            return _v6_where(env, sv.get("SEARCH_PARAMS") or {})
        return _v6_union_where(env, svcs)

    # ---- v7：业务 = 该业务所有服务引用的 auto_service 名；l7_flow_log 用 _0/_1 方向列
    if biz == "__unassigned__":
        assigned = set()
        for sv in services:
            if sv.get("NAME"):
                assigned.add(sv.get("NAME"))
            for nn in (sv.get("RESOURCES_NAMES") or []):
                assigned.add(nn)
        try:
            arows = top_series(env, "flow_metrics", "application", [("Sum(`request`)", "r")],
                               start, end, 60, group=("auto_service", "auto_service_id"), top="1000")
        except Exception:
            arows = []
        names = [r.get("auto_service") for r in arows
                 if r.get("auto_service") and r.get("auto_service") not in assigned
                 and not _excluded_name(r.get("auto_service"))]
        if not names:
            return False
    else:
        sysrow = next((x for x in systems if x.get("LCUUID") == biz), None)
        if not sysrow:
            return False
        names = set()
        for svc in services:
            if svc.get("SYSTEM_ID") == sysrow.get("ID"):
                if svc.get("NAME"):
                    names.add(svc["NAME"])
                for nn in (svc.get("RESOURCES_NAMES") or []):
                    names.add(nn)
        names = {n for n in names if n and not _excluded_name(n)}
        if service:
            names = {service}
        if not names:
            return False
    if service:
        names = {service}
    q = ", ".join("'" + str(n).replace("'", "''") + "'" for n in sorted(names))
    return f"(auto_service_0 IN ({q}) OR auto_service_1 IN ({q}))"


def _l7_response_status_names(env):
    """response_status 枚举显示名（不同 DeepFlow 版本/环境文案可能不同）"""
    try:
        j = env_request(env, "/api/statistics/v1/stats/querier/DBDescription/ShowTagValues",
                        {"DATABASE": "flow_log", "TABLE": "l7_flow_log", "TAG": "response_status",
                         "LIKE": "", "OFFSET": 0, "LIMIT": 30})
        m = {}
        for x in (j.get("DATA") or []):
            if x.get("value") is not None:
                m[int(x["value"])] = x.get("display_name") or str(x.get("value"))
        if m:
            return m
    except Exception:
        pass
    return {2: "超时", 3: "服务端异常", 4: "客户端异常", 5: "未知", 6: "解析失败"}


def _l7_resource_base(env, proto, minutes, start_ts, end_ts, biz, service):
    end = int(end_ts) if end_ts else int(time.time())
    start = int(start_ts) if start_ts else end - max(1, int(minutes)) * 60
    if start >= end:
        raise ApiError("开始时间必须早于结束时间")
    if proto == "mysql":
        base = "l7_protocol = 60 AND request_resource != '' AND observation_point = 's'"
    else:
        base = "l7_protocol IN (20, 21) AND request_resource != '' AND observation_point = 's'"
    _scope = _l7_scope_where(env, biz, service, start, end)
    if _scope is False:
        return start, end, None
    if _scope:
        base = base + " AND (" + _scope + ")"
    return start, end, base


def _l7_codes(env, code_where, start, end, topn):
    codes = []
    for r in _l7_top(env, [("Sum(`response`)", "cnt")], "response_code",
                     code_where, start, end, topn):
        c = r.get("response_code")
        n = _hsum([r])
        if c is not None and n > 0:
            codes.append({"code": int(c), "count": n})
    codes.sort(key=lambda x: x["code"])     # 响应码升序
    return codes


def _l7_bucket_counts(env, base, group, topn, start, end):
    buckets = []
    for k, label, lo, hi in _L7_BUCKETS:
        w = base + f" AND response_duration >= {lo} AND response_duration < {hi}"
        n = _hsum(_l7_top(env, [("Sum(`response`)", "cnt")], group, w, start, end, topn))
        buckets.append({"key": k, "label": label, "count": n})
    return buckets


def _l7_bucket_top(env, base, start, end, key, missing_label):
    _, _, lo, hi = next(x for x in _L7_BUCKETS if x[0] == key)
    w = base + f" AND response_duration >= {lo} AND response_duration < {hi}"
    rows = _l7_top(env, [("Avg(`response_duration`)", "avg"), ("Sum(`response`)", "cnt")],
                   "request_resource", w, start, end, "100")
    items = []
    for r in rows:
        c = _hsum([r], "cnt")
        av = r.get("avg") or 0
        if c > 0:
            items.append({"resource": r.get("request_resource") or missing_label,
                          "count": c, "avg_ms": round(av / 1000.0, 2)})
    return _merge_resources(items, True, "avg")[:15]   # 按平均时延从大到小


def _l7_code_top_map(rows, codes, missing_label):
    by_code = {}
    for r in rows:
        c = r.get("response_code")
        n = _hsum([r])
        if c is not None and n > 0:
            by_code.setdefault(int(c), []).append({
                "resource": r.get("request_resource") or missing_label, "count": n})
    out = {}
    for cc in codes:
        out[str(cc["code"])] = _merge_resources(by_code.get(cc["code"], []))[:15]
    return out


def build_mysql_resources(env, minutes=60, start_ts=None, end_ts=None, biz=None, service=None):
    """MySQL(l7_protocol=60) 请求资源：异常响应状态分布 + 时延区间分布 + 对应 Top SQL。
    所有 l7_flow_log 查询串行执行（少量多次），1 小时窗口自动按 30 分钟切片合并。"""
    start, end, base = _l7_resource_base(env, "mysql", minutes, start_ts, end_ts, biz, service)
    window = {"start": start * 1000, "end": end * 1000}
    if base is None:
        return {"window": window, "total": 0, "abnormal": 0,
                "codes": [], "code_top": {}, "buckets": [], "bucket_top": {}}
    with _l7_env_lock(env):
        total = _hsum(_l7_top(env, [("Sum(`response`)", "cnt")], "response_status",
                              base, start, end, "50"))
        if total <= 0:
            return {"window": window, "total": 0, "abnormal": 0,
                    "codes": [], "code_top": {}, "buckets": [], "bucket_top": {}}
        codes = _l7_codes(env, base + " AND response_status != 0 AND response_code > 0",
                          start, end, "50")
        abnormal = sum(c["count"] for c in codes)
        buckets = _l7_bucket_counts(env, base, "response_status", "50", start, end)
        code_top = {}
        if codes:
            code_in = ", ".join(str(c["code"]) for c in codes)
            topn = max(50, min(3000, len(codes) * 50))
            rows = _l7_top(env, [("Sum(`response`)", "cnt")],
                           ["response_code", "request_resource"],
                           base + " AND response_status != 0 AND response_code > 0"
                           + " AND response_code IN (" + code_in + ")",
                           start, end, str(topn))
            code_top = _l7_code_top_map(rows, codes, "")
        bucket_top = {}
        for b in buckets:
            if b["count"] > 0:
                bucket_top[b["key"]] = _l7_bucket_top(env, base, start, end, b["key"], "")
    return {"window": window, "total": total, "abnormal": abnormal,
            "codes": codes, "code_top": code_top,
            "buckets": buckets, "bucket_top": bucket_top}


def build_http_resources(env, minutes=60, start_ts=None, end_ts=None, biz=None, service=None):
    start, end, base = _l7_resource_base(env, "http", minutes, start_ts, end_ts, biz, service)
    window = {"start": start * 1000, "end": end * 1000}
    if base is None:
        return {"window": window, "total": 0, "abnormal": 0,
                "codes": [], "code_top": {}, "buckets": [], "bucket_top": {}}
    cwhere = base + " AND response_code >= 500 AND response_code < 600"
    with _l7_env_lock(env):
        total = _hsum(_l7_top(env, [("Sum(`response`)", "cnt")], "l7_protocol",
                              base, start, end, "10"))
        if total <= 0:
            return {"window": window, "total": 0, "abnormal": 0,
                    "codes": [], "code_top": {}, "buckets": [], "bucket_top": {}}
        codes = _l7_codes(env, cwhere, start, end, "20")       # 响应码升序：500 比 506 更严重
        abnormal = sum(c["count"] for c in codes)
        codes = codes[:8]
        buckets = _l7_bucket_counts(env, base, "l7_protocol", "10", start, end)
        code_top = {}
        if codes:
            code_in = ", ".join(str(c["code"]) for c in codes)
            topn = max(50, min(3000, len(codes) * 50))
            rows = _l7_top(env, [("Sum(`response`)", "cnt")],
                           ["response_code", "request_resource"],
                           cwhere + " AND response_code IN (" + code_in + ")",
                           start, end, str(topn))
            code_top = _l7_code_top_map(rows, codes, "(未识别资源)")
        bucket_top = {}
        for b in buckets:
            if b["count"] > 0:
                bucket_top[b["key"]] = _l7_bucket_top(
                    env, base, start, end, b["key"], "(未识别资源)")
    return {"window": window, "total": total, "abnormal": abnormal,
            "codes": codes, "code_top": code_top,
            "buckets": buckets, "bucket_top": bucket_top}


# ---------------------------------------------------- 平台运营分析 (deepflow_admin)
_OPS_MODULES = [
    ("业务观测", r"/universal-map/"),
    ("仪表盘", r"/dashboards/"),
    ("网络观测", r"/networks/"),
    ("持续剖析", r"/profiling/"),
    ("应用观测", r"/traces/"),
    ("日志观测", r"/logs/"),
    ("基础设施 / 指标", r"/infrastructure/|/metrics/"),
    ("报表", r"/reports/"),
    ("告警", r"/alerts/"),
    ("系统", r"/system/"),
    ("资源", r"/resource/"),
    ("拨测", r"/proactive-monitoring/"),
]


def _admin_top(env, table, metrics, group, top="20", where=None, start=None, end=None, interval=60,
               include_history=True):
    """deepflow_admin 库的 Top 查询（无 DATA_SOURCE 字段）。

    group 可以是单个 tag 字符串（如 "`tag.username`"）或 tag 列表（如
    ["`tag.host`", "`tag.type`", "`tag.index`"]）。include_history=False 时
    返回行上的别名字段即为整个窗口的聚合值，可避免长窗口 HISTORY 体积过大。
    """
    tags = [group] if isinstance(group, str) else list(group)
    gsel = ", ".join(tags)
    ms = [k + " AS `" + a + "`" for k, a in metrics]
    q = {"INCLUDE_HISTORY": include_history, "SORT": {"ORDER_BY": "'c'", "SORTED_BY": "DESC"},
         "TOP": top, "DATABASE": "deepflow_admin", "TABLE": table,
         "QUERIES": [{"QUERY_ID": "R1", "ROLES": ["R"],
                      "SELECT": "newTag('R1') as query_id, " + ", ".join(ms) + ", " + gsel,
                      "TAGS": tags, "METRICS": ms, "GROUP_BY": gsel}],
         "time_start": start, "time_end": end, "interval": interval, "window_size": 1, "fill": "0"}
    if where:
        q["QUERIES"][0]["WHERE"] = where
    j = env_request(env, "/api/statistics/v1/stats/querier/Top", q)
    return j.get("DATA") or []


def _hist_sum(rows, alias="c"):
    return sum((h.get(alias) or 0) for r in rows for h in (r.get("HISTORY") or []))


def _has_admin_ds(env):
    try:
        _ds = env_request(env, "/api/deepflow-server/v1/data-sources/").get("DATA") or []
        return any("deepflow_admin" in str(x.get("DATA_TABLE_COLLECTION") or "") for x in _ds)
    except Exception:
        return True


def _as_float(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _export_protocol(raw):
    """deepflow_server_ingester_exporter 的 tag.type 归一化。

    DeepFlow 7.1 的 Prometheus Remote Write 在 metrics 侧实际拼写为
    "promethues"（文档明确说明），这里同时接受正确拼写，避免升级后漏数。
    OpenTelemetry Exporter 的 exporter stats tag.type 为 "otlp"，但配置协议名
    和社区文档常写作 "opentelemetry"，因此这里归一为内部 key "otlp"。
    """
    t = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    if t in ("prometheus", "promethues"):
        return "prometheus"
    if t == "kafka":
        return "kafka"
    if t in ("otlp", "opentelemetry", "open_telemetry", "otel"):
        return "otlp"
    return t or "unknown"


def _export_proto_def(key):
    if key == "prometheus":
        return {"protocol": "prometheus", "label": "Prometheus Remote Write", "unit": "样本/秒",
                "drop_semantics": "records"}
    if key == "kafka":
        return {"protocol": "kafka", "label": "Kafka Exporter", "unit": "消息/秒",
                "drop_semantics": "records"}
    if key == "otlp":
        # send_count 累加 batchCount，每项经 EncodeToOtlp() 生成 1 个 Span，故单位为 Span/秒。
        # drop_count 在失败路径上加 1（gRPC 批次失败或编码失败），混合了批次和单条失败，
        # 不能当作失败 Span 数；批次失败计数 drop_batch_count 当前未累加。
        return {
            "protocol": "otlp", "label": "OpenTelemetry Exporter", "unit": "Span/秒",
            "drop_semantics": "failure_events",
        }
    label = "其他协议 · " + key if key and key != "unknown" else "未知协议"
    return {"protocol": key, "label": label, "unit": "计数/秒", "drop_semantics": "records"}


_SEARCH_OUTPUT_DEFS = [
    ("sql_api", "SQL API", "/v1/query"),
    ("promql_api", "PromQL API", "/prom/api/"),
    ("trace_completion_api", "Trace Completion API", "tracing-completion"),
    ("mcp_server", "MCP Server", "app_name=mcp 或 host 含 mcp"),
]
_SEARCH_OUTPUT_LABELS = {k: label for k, label, _ in _SEARCH_OUTPUT_DEFS}
_SEARCH_OUTPUT_HINTS = {k: hint for k, _, hint in _SEARCH_OUTPUT_DEFS}


def _api_output_type(url, app_name=None):
    """按 URL 归类 DeepFlow 数据搜索 API；MCP 是 API 访问通道，不是 exporter。

    MCP 优先按 tag.app_name 识别（demo 中为 mcp，host 为 df-claw / df-mcp），
    再回退到 host/path 匹配，避免 PromQL query 字符串中恰好含 "mcp" 的指标名被误判。
    """
    app = str(app_name or "").strip().lower()
    if app == "mcp" or app.startswith("mcp-") or app.startswith("mcp_"):
        return "mcp_server"
    raw = str(url or "").strip()
    if not raw:
        return None
    try:
        p = urllib.parse.urlsplit(raw if "://" in raw else "http://" + raw)
    except Exception:
        return None
    host = (p.hostname or "").lower()
    path = (p.path or "").lower()
    segs = [s for s in path.split("/") if s]
    if "mcp" in host or "mcp" in segs or host.startswith("df-claw"):
        return "mcp_server"
    if path == "/v1/query" or path.startswith("/v1/query/"):
        return "sql_api"
    if path.startswith("/prom/api/"):
        return "promql_api"
    if "tracing-completion" in path or "trace-completion" in path:
        return "trace_completion_api"
    return None


def _api_clean_tag(v):
    """清空未上报的 db/table 占位值；'-' 与 '' 都不是真实表名。"""
    s = str(v if v is not None else "").strip()
    return "" if not s or s.lower() in ("-", "null", "none", "n/a") else s


def _api_table_label(db, table):
    db = _api_clean_tag(db)
    table = _api_clean_tag(table)
    if db and table:
        return f"{db}.{table}"
    if db:
        return f"{db}（表未上报）"
    if table:
        return table
    return "未上报"


def _api_path(url):
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        p = urllib.parse.urlsplit(raw if "://" in raw else "http://" + raw)
        return (p.path or "").lower()
    except Exception:
        return ""


def _api_display_url(url):
    """API 列只展示方法后的路径/主机，完整 tag.app_url 留在 title 中。"""
    raw = str(url or "").strip()
    if not raw:
        return "-"
    try:
        p = urllib.parse.urlsplit(raw if "://" in raw else "http://" + raw)
    except Exception:
        return raw
    host = p.netloc or ""
    path = p.path or ""
    query = ("?" + p.query) if p.query else ""
    if not path:
        return host + query if host else raw
    if path == "/" and not query and host:
        return "/"
    return path + query


# 功能 = 服务（tag.app_name）+ 接口用途；先按搜索输出识别，再按已知路由细分。
# 只对能从服务/路径确认的接口命名；识别不出时保留服务名并标为「其他接口」，不猜业务含义。
_API_FEATURE_RULES = [
    # statistics（指标查询后端）
    (r"^statistics$", r"^/v1/stats/querier/dbdescription/?$", "库表描述"),
    (r"^statistics$", r"^/v1/stats/querier/dbdescription/showtagvalues", "标签值查询"),
    (r"^statistics$", r"^/v1/stats/querier/dbdescription/showtags", "标签列表"),
    (r"^statistics$", r"^/v1/stats/querier/dbdescription/showtables", "数据表列表"),
    (r"^statistics$", r"^/v1/stats/querier/dbdescription/showmetricsfunctions", "指标函数列表"),
    (r"^statistics$", r"^/v1/stats/querier/top$", "指标 Top 查询"),
    (r"^statistics$", r"^/v1/stats/querier/list$", "指标列表查询"),
    (r"^statistics$", r"^/v1/stats/querier/universaltop$", "通用 Top 查询"),
    (r"^statistics$", r"^/v1/stats/querier/", "指标查询"),
    # df-web（旧版控制台业务接口）
    (r"^df-web$", r"^/v1/config/system", "系统配置"),
    (r"^df-web$", r"^/v1/config/outerlinks", "外链配置"),
    (r"^df-web$", r"^/v1/logo_info", "Logo 配置"),
    (r"^df-web$", r"^/v1/biz(?:/|$)", "业务定义"),
    (r"^df-web$", r"^/v1/[^/]+/biz_svc(?:/|$)", "业务服务"),
    (r"^df-web$", r"^/v1/dashboard/[^/]+/panels(?:/|$)", "仪表盘面板"),
    (r"^df-web$", r"^/v1/dashboards(?:/|$)", "仪表盘"),
    (r"^df-web$", r"^/v1/icons(?:/|$)", "图标"),
    (r"^df-web$", r"^/v1/", "业务定义接口"),
    # 控制台入口（无路径的页面/静态资源请求）
    (r"^(df-web-core|df-web-next)$", r"^/?$", "Web 控制台入口"),
    (r"^(df-web-core|df-web-next)$", r".", "控制台接口"),
    # fpermit（组织与权限）
    (r"^fpermit$", r"^/v1/orgs(?:/|$)", "组织列表"),
    (r"^fpermit$", r"^/v1/org/[^/]+/teams(?:/|$)", "团队列表"),
    (r"^fpermit$", r"^/v1/org/[^/]+/role_teams(?:/|$)", "团队角色"),
    (r"^fpermit$", r"^/v1/org/[^/]+/roles(?:/|$)", "角色列表"),
    (r"^fpermit$", r"^/v1/org/", "组织管理"),
    (r"^fpermit$", r"^/v1/users", "用户管理"),
    (r"^fpermit$", r".", "权限管理"),
    # fuser（用户）
    (r"^fuser$", r"^/v1/users/current(?:/|$)", "当前用户"),
    (r"^fuser$", r"^/v1/user/conf/", "用户配置"),
    (r"^fuser$", r"^/v1/tenants(?:/|$)", "租户列表"),
    (r"^fuser$", r"^/v1/users_all(?:/|$)", "用户列表"),
    (r"^fuser$", r"^/v1/users/", "用户数据配置"),
    (r"^fuser$", r".", "用户管理"),
    # fauths（认证）
    (r"^fauths$", r"^/login(?:/|$)", "登录"),
    (r"^fauths$", r"^/logout(?:/|$)", "登出"),
    (r"^fauths$", r"^/feature_flag(?:/|$)", "功能开关"),
    (r"^fauths$", r".", "登录 / 认证"),
    # deepflow-server（资源与数据源）
    (r"^deepflow-server$", r"^/v2/regions(?:/|$)", "区域列表"),
    (r"^deepflow-server$", r"^/v1/data-sources(?:/|$)", "数据源列表"),
    (r"^deepflow-server$", r"^/v1/controllers(?:/|$)", "控制器列表"),
    (r"^deepflow-server$", r"^/v1/vtap-ports(?:/|$)", "采集端口列表"),
    (r"^deepflow-server$", r"^/v2/hosts(?:/|$)", "主机列表"),
    (r"^deepflow-server$", r"^/v2/azs(?:/|$)", "可用区列表"),
    (r"^deepflow-server$", r"^/v2/epcs(?:/|$)", "EPC 列表"),
    (r"^deepflow-server$", r"^/v2/pod-nodes(?:/|$)", "Pod 节点列表"),
    (r"^deepflow-server$", r"^/v2/domain-types(?:/|$)", "域名类型"),
    (r"^deepflow-server$", r"^/v1/", "资源查询"),
    (r"^deepflow-server$", r".", "服务端接口"),
    # 其他已知服务
    (r"^talker$", r"^/v2/overviews(?:/|$)", "总览"),
    (r"^talker$", r"^/v1/deepflow/npb-policies(?:/|$)", "NPB 策略"),
    (r"^talker$", r".", "Talker 接口"),
    (r"^warrant$", r"^/check/license(?:/|$)", "License 校验"),
    (r"^warrant$", r"^/license(?:/|$)", "License 信息"),
    (r"^warrant$", r".", "License 管理"),
    (r"^manager$", r"^/v1/tap-types(?:/|$)", "采集类型"),
    (r"^manager$", r".", "管理接口"),
    (r"^alarm$", r".", "告警接口"),
    (r"^pcap$", r".", "抓包接口"),
    (r"^df-web-composer$", r".", "仪表盘编排"),
    (r"^jmreport$", r".", "报表接口"),
    (r"^deepflow-app$", r".", "应用接口"),
    # 通用路径兜底（不依赖 demo 的 app_name 命名；服务名不同但接口路径明确时仍可识别）
    (r".*", r"^/v1/stats/querier/dbdescription/showtagvalues", "标签值查询"),
    (r".*", r"^/v1/stats/querier/dbdescription/showtags", "标签列表"),
    (r".*", r"^/v1/stats/querier/dbdescription/showtables", "数据表列表"),
    (r".*", r"^/v1/stats/querier/dbdescription/showmetricsfunctions", "指标函数列表"),
    (r".*", r"^/v1/stats/querier/dbdescription/?$", "库表描述"),
    (r".*", r"^/v1/stats/querier/top$", "指标 Top 查询"),
    (r".*", r"^/v1/stats/querier/list$", "指标列表查询"),
    (r".*", r"^/v1/stats/querier/universaltop$", "通用 Top 查询"),
    (r".*", r"^/v1/stats/querier/", "指标查询"),
    (r".*", r"^/v1/orgs(?:/|$)", "组织列表"),
    (r".*", r"^/v1/org/[^/]+/teams(?:/|$)", "团队列表"),
    (r".*", r"^/v1/org/[^/]+/role_teams(?:/|$)", "团队角色"),
    (r".*", r"^/v1/org/", "组织管理"),
    (r".*", r"^/v1/users/current(?:/|$)", "当前用户"),
    (r".*", r"^/login(?:/|$)", "登录"),
    (r".*", r"^/feature_flag(?:/|$)", "功能开关"),
    (r".*", r"^/v2/regions(?:/|$)", "区域列表"),
    (r".*", r"^/v1/data-sources(?:/|$)", "数据源列表"),
    (r".*", r"^/v2/hosts(?:/|$)", "主机列表"),
    (r".*", r"^/v1/config/system", "系统配置"),
    (r".*", r"^/v1/dashboards(?:/|$)", "仪表盘"),
    (r".*", r"^/version$", "版本查询"),
]


def _api_feature(app_name, url):
    app = str(app_name or "").strip().lower()
    otype = _api_output_type(url, app)
    path = _api_path(url)
    if otype == "sql_api":
        return "SQL API"
    if otype == "promql_api":
        if "/parse" in path:
            return "PromQL 解析"
        if "/label" in path:
            return "PromQL 标签"
        if "/series" in path:
            return "PromQL 序列"
        if "/query" in path:
            return "PromQL 查询"
        return "PromQL API"
    if otype == "trace_completion_api":
        return "Trace Completion API"
    if otype == "mcp_server":
        return "MCP 工具调用"
    for app_re, path_re, label in _API_FEATURE_RULES:
        if re.search(app_re, app) and re.search(path_re, path):
            return label
    return "其他接口"


def _build_search_monitor(start, end, api_rows, api_error=None):
    """数据搜索（API / MCP）调用汇总；四类入口始终返回，失败不伪装成无记录/0。"""
    span = max(1, int(end) - int(start))
    counts = {k: 0.0 for k, _, _ in _SEARCH_OUTPUT_DEFS}
    matched = {k: 0 for k, _, _ in _SEARCH_OUTPUT_DEFS}
    for r in api_rows or []:
        if not isinstance(r, dict):
            continue
        key = _api_output_type(r.get("tag.app_url"), r.get("tag.app_name"))
        if not key:
            continue
        # 仅统计有正调用量的 URL 行：接口可能返回 c=0 的占位行，
        # 此时应展示“无调用记录”，不能把 0 当作真实调用统计。
        val = _as_float(r.get("c"))
        if val <= 0:
            continue
        matched[key] += 1
        counts[key] += val
    items = []
    for key, label, hint in _SEARCH_OUTPUT_DEFS:
        has_data = bool(matched[key])
        items.append({
            "key": key, "label": label, "hint": hint,
            "access": "api", "has_data": has_data,
            "count": counts[key] if has_data else None,
            "urls": matched[key],
            "keywords": ["api", "mcp"] if key == "mcp_server" else ["api"],
        })
    errors = []
    if api_error:
        errors.append("数据搜索 API 调用统计查询失败：" + str(api_error))
    return {
        "window_seconds": span,
        "query_failed": bool(api_error),
        "items": items,
        "errors": errors,
        "warnings": [
            "SQL / PromQL / Trace 按路径、MCP 按 tag.app_name=mcp 识别；请求体不入指标。",
            "按 app_name + app_url 的 Top1000 聚合，可能截断，URL 不可识别可能漏报；未命中不等于 0。",
        ],
    }


def _build_export_monitor(start, end, exp_rows, queue_rows, exp_error=None, queue_error=None):
    """按 export-monitoring 口径汇总数据导出（OTel / Prometheus Remote Write / Kafka）。

    关键口径：
    - exporter 表：send_count/drop_count 是成功/丢弃条数；send_batch_count/drop_batch_count
      是成功/失败批次；recv_count 是接收调用次数（不是条数）；export_used_time_ns 为发送耗时。
      批次失败率 = 失败批次 /（成功批次 + 失败批次），分母为 0 时无发送批次。
    - 队列表（tag.module=^(prometheus|kafka|otlp|opentelemetry)_exporter_N$）：in/out/overwritten 为窗口合计，
      pending 取窗口峰值；overwritten 与 drop_count 单位可能不同，不能相加。
    - Count(row) 是上报次数（默认 10s 一次）；无记录不能当作 0，上报偏少时速率可能偏低。
    - 三种协议速率单位不同（Span/秒 vs 样本/秒 vs 消息/秒），只在同协议内汇总。
    - OTel 当前版本失败路径只将 drop_count 加 1（批次/条混合的失败事件），且不累加
      drop_batch_count，因此批次失败率不可用、drop_count 不能当作失败 Span 数。
    """
    start = int(start)
    end = int(end)
    span = max(1, end - start)
    expected_reports = max(1, int(round(span / 10.0)))   # 默认 stats-interval=10s
    errors, warnings = [], []
    if exp_error:
        errors.append("exporter 指标查询失败：" + str(exp_error))
    if queue_error:
        errors.append("queue 指标查询失败：" + str(queue_error))

    # 队列明细与按 (host, 协议, 配置下标) 的聚合，用于和 exporter 配置行关联
    queues = []
    qmap = {}
    for r in queue_rows or []:
        if not isinstance(r, dict):
            continue
        mod = str(r.get("tag.module") or "")
        m = re.match(r"^(prometheus|kafka|otlp|opentelemetry)_exporter_(\d+)$", mod)
        if not m:
            continue
        proto = _export_protocol(m.group(1)) if m else ""
        cfg_idx = m.group(2) if m else ""
        host = str(r.get("tag.host") or "-")
        q = {
            "host": host, "module": mod, "queue_index": str(r.get("tag.index") or "-"),
            "protocol": proto, "config_index": cfg_idx,
            "enqueued": _as_float(r.get("c")), "dequeued": _as_float(r.get("out")),
            "overwritten": _as_float(r.get("ov")), "peak_pending": _as_float(r.get("pk")),
        }
        queues.append(q)
        if proto:
            agg = qmap.setdefault((host, proto, cfg_idx), {
                "overwritten": 0.0, "peak_pending": 0.0, "queues": 0})
            agg["overwritten"] += q["overwritten"]
            agg["peak_pending"] = max(agg["peak_pending"], q["peak_pending"])
            agg["queues"] += 1

    rows = []
    prom_typo = False
    for r in exp_rows or []:
        if not isinstance(r, dict):
            continue
        raw = r.get("tag.type")
        proto = _export_protocol(raw)
        if str(raw or "").strip().lower() == "promethues":
            prom_typo = True
        sent = _as_float(r.get("c"))
        dropped = _as_float(r.get("dr"))
        sb = _as_float(r.get("sb"))
        db = _as_float(r.get("db"))
        batches = sb + db
        # 当前版本 OTel 只定义、从不累加 drop_batch_count，批次失败率整体不可用；
        # 即使 sb=0（无发送批次），也标记不可用，前端优先展示“无发送批次”。
        batch_fail_unavailable = proto == "otlp"
        reports = int(round(_as_float(r.get("rp"))))
        idx = str(r.get("tag.index") if r.get("tag.index") is not None else "-")
        host = str(r.get("tag.host") or "-")
        q = qmap.get((host, proto, idx))
        pd = _export_proto_def(proto)
        rows.append({
            "host": host, "type": str(raw if raw not in (None, "") else "-"),
            "protocol": proto, "label": pd["label"], "unit": pd["unit"], "index": idx,
            "drop_semantics": pd.get("drop_semantics", "records"),
            "sent": sent, "dropped": dropped,
            "sent_per_second": sent / span, "dropped_per_second": dropped / span,
            "send_batches": sb, "failed_batches": db,
            "batch_fail_rate": (db / batches) if batches > 0 and not batch_fail_unavailable else None,
            "no_batches": batches <= 0,
            "batch_fail_unavailable": batch_fail_unavailable,
            "recv_calls": _as_float(r.get("rc")),
            "export_used_ms": _as_float(r.get("et")) / 1000000.0,
            "reports": reports, "expected_reports": expected_reports,
            "low_reports": reports < expected_reports * 0.9,
            "queue_overwritten": q["overwritten"] if q else 0.0,
            "queue_peak_pending": q["peak_pending"] if q else 0.0,
            "queue_count": q["queues"] if q else 0,
        })
    rows.sort(key=lambda x: (-x["sent"], -x["dropped"], x["host"], x["index"]))

    # 队列有上报、但 exporter 表无对应配置行：按文档提示检查 enabled / 时间范围 / tag.type
    seen = {(r["host"], r["protocol"], r["index"]) for r in rows}
    for (host, proto, idx), agg in sorted(qmap.items(), key=lambda x: (x[0][0], x[0][1], x[0][2])):
        if (host, proto, idx) not in seen:
            warnings.append("%s 的 %s_exporter_%s 有队列上报但 exporter 表无记录，请确认该导出配置 enabled、组织与时间范围，以及 tag.type 实际值"
                            % (host, proto, idx))
    queues.sort(key=lambda x: (-x["overwritten"], -x["peak_pending"], x["host"], x["module"]))

    # 按协议汇总（集群总量 = 去掉 tag.host 后求和；不同协议单位不同，不混算）
    proto_keys = ["otlp", "prometheus", "kafka"]
    for r in rows:
        if r["protocol"] not in proto_keys:
            proto_keys.append(r["protocol"])
    protocols = []
    for key in proto_keys:
        sub = [r for r in rows if r["protocol"] == key]
        sent = sum(r["sent"] for r in sub)
        dropped = sum(r["dropped"] for r in sub)
        sb = sum(r["send_batches"] for r in sub)
        db = sum(r["failed_batches"] for r in sub)
        batches = sb + db
        batch_fail_unavailable = bool(sub) and key == "otlp"
        pd = _export_proto_def(key)
        protocols.append({
            **pd, "has_data": bool(sub), "configs": len(sub),
            "sent": sent, "dropped": dropped,
            "sent_per_second": sent / span, "dropped_per_second": dropped / span,
            "send_batches": sb, "failed_batches": db,
            "batch_fail_rate": (db / batches) if batches > 0 and not batch_fail_unavailable else None,
            "no_batches": batches <= 0,
            "batch_fail_unavailable": batch_fail_unavailable,
            "reports": sum(r["reports"] for r in sub),
            "expected_reports": expected_reports,
            "low_reports": any(r["low_reports"] for r in sub),
            "queue_overwritten": sum(r["queue_overwritten"] for r in sub),
            "queue_peak_pending": max([r["queue_peak_pending"] for r in sub] or [0.0]),
        })

    if prom_typo:
        warnings.append("检测到 tag.type='promethues'（DeepFlow 7.1 实际拼写），已按 Prometheus Remote Write 识别")
    if any(r["batch_fail_unavailable"] for r in rows):
        warnings.append("OTel 当前版本不累加 drop_batch_count，批次失败率显示「未上报」；"
                        "drop_count 是批次/条混合的失败事件，不是失败 Span 数")
    if any(r["low_reports"] for r in rows):
        warnings.append("存在上报次数偏少的配置：按默认 10s 上传周期，本窗口应约 %s 次上报；缺报或最新数据未入库时速率可能偏低"
                        % "{:,}".format(expected_reports))
    overwritten_queues = [q for q in queues if q["overwritten"] > 0]
    if overwritten_queues:
        warnings.append("有 %d 条导出队列发生覆盖（overwritten > 0），即使 drop_count = 0 也需要排查" % len(overwritten_queues))
    if not rows and not queues and not errors:
        warnings.append("窗口内没有任何 exporter / 导出队列表上报记录；无记录不能当作 0，请确认导出配置 enabled、组织和时间范围")

    return {
        "window_seconds": span,
        "expected_reports": expected_reports,
        "protocols": protocols,
        "queues": queues,
        "warnings": warnings,
        "errors": errors,
        "exporter_query_failed": bool(exp_error),
        "queue_query_failed": bool(queue_error),
    }


_OPS_TEAM_MAP_CACHE = {}
_OPS_TEAM_MAP_LOCK = threading.Lock()
_OPS_TEAM_MAP_TTL = 300.0


def _ops_user_team_map(env):
    """当前环境的用户 → 团队名列表；用于按团队汇总功能 / API 次数。

    来源 /api/fuser/v1/users_all（过滤软删除用户）。用户可能属于多个团队，
    团队汇总按成员归属累加，因此跨团队会重复计数。缓存 5 分钟。
    """
    eid = env.get("id")
    now = time.time()
    with _OPS_TEAM_MAP_LOCK:
        hit = _OPS_TEAM_MAP_CACHE.get(eid)
        if hit and hit[0] > now:
            return hit[1]
    j = env_request(env, "/api/fuser/v1/users_all")
    mapping = {}
    for u in (j.get("DATA") or []):
        if not isinstance(u, dict):
            continue
        if str(u.get("DELETED") or "0") not in ("0", "", "None"):
            continue
        name = str(u.get("USERNAME") or "").strip()
        if not name or name == "-":
            continue
        teams = mapping.setdefault(name, [])
        for t in (u.get("TEAMS") or []):
            tn = str((t.get("NAME") if isinstance(t, dict) else t) or "").strip()
            if tn and tn not in teams:
                teams.append(tn)
    with _OPS_TEAM_MAP_LOCK:
        _OPS_TEAM_MAP_CACHE[eid] = (now + _OPS_TEAM_MAP_TTL, mapping)
    return mapping


def _ops_module_regex():
    return "|".join("(" + pat + ")" for _, pat in _OPS_MODULES)


def _ops_mods_from(ref_rows):
    """按 http_referer 归类 12 个功能模块（同一行可命中多个正则）。"""
    out = []
    for nm, pat in _OPS_MODULES:
        cnt = sum(_hist_sum([r]) for r in ref_rows if re.search(pat, str(r.get("tag.http_referer") or "")))
        out.append({"name": nm, "count": cnt})
    out.sort(key=lambda x: -x["count"])
    return out


def _ops_api_query(env, start, end, interval, api_user=None):
    """API Top 明细查询（按组合取 Top50）。

    返回 (rows, error, fallback)；环境未上报 tag.db/tag.table 时回退为不含数据表的查询，
    只有首次和回退查询都失败才返回 error，避免把查询失败当成无调用。
    """
    where = (("`tag.username` = " + _v6_lit(api_user)) if api_user else None)
    try:
        rows = _admin_top(env, "apientry", [("Sum(`metrics.count`)", "c")],
                          ["`tag.app_name`", "`tag.app_url`", "`tag.request_method`",
                           "`tag.db`", "`tag.table`", "`tag.username`"],
                          top="50", start=start, end=end, interval=interval,
                          where=where, include_history=False)
        return rows, None, False
    except Exception as e:
        try:
            rows = _admin_top(env, "apientry", [("Sum(`metrics.count`)", "c")],
                              ["`tag.app_name`", "`tag.app_url`", "`tag.request_method`",
                               "`tag.username`"],
                              top="50", start=start, end=end, interval=interval,
                              where=where, include_history=False)
            return rows, None, True
        except Exception:
            return [], str(e), False


def _ops_api_view(rows, api_user, total, scope_error, fallback):
    """把 apientry 行归一成 API 调用 Top 的展示结构。"""
    api_stats = {"shown": 0, "with_table": 0, "db_only": 0, "unreported": 0,
                 "total": total, "scope_user": api_user, "scope_error": scope_error,
                 "fallback_no_table_tags": fallback}
    api_raw = []
    for r in rows:
        count = _as_float(r.get("c"))
        if count <= 0:
            continue
        url = str(r.get("tag.app_url") or "-")
        service = str(r.get("tag.app_name") or "").strip()
        username = str(r.get("tag.username") or "").strip() or "-"
        db = _api_clean_tag(r.get("tag.db"))
        table = _api_clean_tag(r.get("tag.table"))
        a = {
            "url": url,
            "display_url": _api_display_url(url),
            "method": str(r.get("tag.request_method") or "-").strip() or "-",
            "service": service or "-",
            "user": username,
            "function": _api_feature(service, url),
            "db": db,
            "table": table,
            "table_label": _api_table_label(db, table),
            "count": count,
        }
        key = _api_output_type(url, service)
        if key:
            a["key"] = key
            a["label"] = _SEARCH_OUTPUT_LABELS[key]
        api_raw.append(a)
    api_raw.sort(key=lambda x: -x["count"])
    apis = api_raw[:20]
    for a in apis:
        a["share"] = (a["count"] / total) if total else None
        if a["table"]:
            api_stats["with_table"] += 1
        elif a["db"]:
            api_stats["db_only"] += 1
        else:
            api_stats["unreported"] += 1
    api_stats["shown"] = len(apis)
    return apis, api_stats


def build_operations(env, minutes=1440, start_ts=None, end_ts=None, module_user=None, api_user=None):
    # 运营数据依赖 deepflow_admin（管理侧监控数据）数据源；当前环境没权限/未配置时明确提示
    if not _has_admin_ds(env):
        raise ApiError("该环境未配置 deepflow_admin 数据源（管理侧监控数据），无法统计运营数据")
    end = int(end_ts) if end_ts else int(time.time())
    start = int(start_ts) if start_ts else end - minutes * 60
    # 功能使用情况 / API 调用 Top 的按用户筛选；空值或 None = 全部用户（保持原口径）。
    module_user = str(module_user or "").strip() or None
    api_user = str(api_user or "").strip() or None
    def user_where(user):
        # 用户名来自页面下拉，仍按 SQL 字面量转义，避免引入额外条件或引号注入。
        return "`tag.username` = " + _v6_lit(user)

    T = ThreadPoolExecutor(max_workers=16)
    _interval = 60 if minutes <= 120 else (300 if minutes <= 1440 else 900)
    def sub(*a, **kw):
        kw.setdefault("interval", _interval)
        return T.submit(_admin_top, env, *a, start=start, end=end, **kw)

    f_team_map = T.submit(_ops_user_team_map, env)
    _module_regex = _ops_module_regex()
    f_team = sub("deepflow_team_active", [("Sum(`metrics.count`)", "c")], "`tag.teamname`", top="15")
    f_user = sub("deepflow_user_active", [("Sum(`metrics.count`)", "c")], "`tag.username`", top="15")
    # API 调用统一为 apientry 全量：不再用 http_referer / username 过滤（不区分外部/内部来源）。
    # 注：demo 实测 apientry 同时包含控制台页面与内部服务请求，因此页面/文档使用中性的「API 调用」，
    # 不宣称全部是外部访问；仅 SQL/PromQL/MCP 等请求体内容不入指标。
    f_api_u = sub("apientry", [("Sum(`metrics.count`)", "c")], "`tag.username`", top="15")
    # 用户筛选下拉 / 用户 API 次数：窗口内 apientry 出现过的用户（Top1000，排除 '-'）；不拉 HISTORY。
    f_filter_users = sub("apientry", [("Sum(`metrics.count`)", "c")], "`tag.username`", top="1000",
                         where="`tag.username` != '-'", include_history=False)
    # 每个用户的功能使用次数：命中任一功能页面正则的 apientry 调用（同一 URL 只计一次）。
    f_user_mod = sub("apientry", [("Sum(`metrics.count`)", "c")], "`tag.username`", top="1000",
                     where="`tag.username` != '-' AND `tag.http_referer` REGEXP " + _v6_lit(_module_regex),
                     include_history=False)
    f_ref = sub("apientry", [("Sum(`metrics.count`)", "c")], "`tag.http_referer`", top="200", where="`tag.username` != '-'")
    f_ref_user = sub("apientry", [("Sum(`metrics.count`)", "c")], "`tag.http_referer`", top="200",
                     where=user_where(module_user)) if module_user else None
    f_api_total = sub("apientry", [("Sum(`metrics.count`)", "c")], "`tag.request_method`", top="50",
                      include_history=False)
    f_api_scope_total = sub("apientry", [("Sum(`metrics.count`)", "c")], "`tag.request_method`", top="50",
                            where=user_where(api_user), include_history=False) if api_user else None
    # 按 功能（app_name+路径）× 数据表（db/table）× API 组合取 Top；先取 50 行，过滤 c<=0 后展示 Top20。
    # _ops_api_query 内部处理 db/table 标签缺失时的回退，并返回 (rows, error, fallback)。
    f_url = T.submit(_ops_api_query, env, start, end, _interval, api_user or None)
    f_uc = sub("deepflow_user_create", [("Uniq(`tag`)", "c")], "`tag.username`", top="10")
    f_tc = sub("deepflow_team_create", [("Uniq(`tag`)", "c")], "`tag.teamname`", top="10")
    # 数据输出（导出）监控：exporter 成功/丢弃 + 队列覆盖/积压
    f_exp = sub("deepflow_server_ingester_exporter",
                [("Sum(`metrics.send_count`)", "c"), ("Sum(`metrics.drop_count`)", "dr"),
                 ("Sum(`metrics.send_batch_count`)", "sb"), ("Sum(`metrics.drop_batch_count`)", "db"),
                 ("Sum(`metrics.recv_count`)", "rc"), ("Sum(`metrics.export_used_time_ns`)", "et"),
                 ("Count(row)", "rp")],
                ["`tag.host`", "`tag.type`", "`tag.index`"], top="1000", include_history=False)
    f_que = sub("deepflow_server_ingester_queue",
                [("Sum(`metrics.in`)", "c"), ("Sum(`metrics.out`)", "out"),
                 ("Sum(`metrics.overwritten`)", "ov"), ("Max(`metrics.pending`)", "pk")],
                ["`tag.host`", "`tag.module`", "`tag.index`"], top="1000",
                where="`tag.module` REGEXP '^(prometheus|kafka|otlp|opentelemetry)_exporter_[0-9]+$'",
                include_history=False)
    # 数据搜索（API / MCP）调用：SQL API、PromQL API、Trace Completion API、MCP Server
    # apientry 全量口径；按 app_name+URL 归类，Top1000 后在后端分类求和。
    f_api_out = sub("apientry", [("Sum(`metrics.count`)", "c")],
                    ["`tag.app_name`", "`tag.app_url`"], top="1000",
                    where="(`tag.app_url` REGEXP "
                    "'(/v1/query|/prom/api/|tracing-completion|trace-completion|mcp|df-claw)' "
                    "OR `tag.app_name` = 'mcp')",
                    include_history=False)

    def gv(f, default=None):
        try:
            return f.result()
        except Exception:
            return [] if default is None else default

    def gv_err(f):
        """返回 (rows, error)；用于数据输出监控，查询失败不能静默当成无数据。"""
        try:
            return f.result(), None
        except Exception as e:
            return [], str(e)

    # 用户列表 = deepflow_user_active ∪ apientry（排除未识别 '-'）；这样只在 API 调用里
    # 出现的用户也会出现在「用户活跃度」，与功能使用 / API Top 的用户范围一致。
    active_user_counts = {}
    for r in gv(f_user):
        name = str(r.get("tag.username") or "").strip()
        if not name or name == "-":
            continue
        active_user_counts[name] = active_user_counts.get(name, 0.0) + _hist_sum([r])
    active_team_counts = {}
    for r in gv(f_team):
        name = str(r.get("tag.teamname") or "").strip()
        if not name or name == "-":
            continue
        active_team_counts[name] = active_team_counts.get(name, 0.0) + _hist_sum([r])
    team_map = None
    team_map_err = None
    try:
        team_map = f_team_map.result()
    except Exception as e:
        team_map_err = str(e)
    user_api_rows, user_api_err = gv_err(f_filter_users)
    user_mod_rows, user_mod_err = gv_err(f_user_mod)
    api_user_counts = {}
    filter_users = []
    for r in user_api_rows:
        name = str(r.get("tag.username") or "").strip()
        if not name or name == "-":
            continue
        api_user_counts[name] = api_user_counts.get(name, 0.0) + _as_float(r.get("c"))
        if name not in filter_users:
            filter_users.append(name)
    user_mod_counts = {}
    for r in user_mod_rows:
        name = str(r.get("tag.username") or "").strip()
        if not name or name == "-":
            continue
        user_mod_counts[name] = user_mod_counts.get(name, 0.0) + _as_float(r.get("c"))
    if user_api_err:
        # apientry 用户查询失败时，下拉退回到 active 表用户，避免选项为空。
        filter_users = sorted(active_user_counts, key=lambda n: (-active_user_counts[n], n))
    else:
        filter_users = sorted((n for n, c in api_user_counts.items() if c > 0),
                              key=lambda n: (-api_user_counts[n], n))
    # 功能使用情况的用户下拉只放窗口内有功能访问记录的用户（user_mod_counts > 0）；
    # 不能直接复用 API 用户列表，否则只调 API、没用过功能的用户也会出现在下拉里。
    module_users = [] if user_mod_err else sorted(
        (n for n, c in user_mod_counts.items() if c > 0),
        key=lambda n: (-user_mod_counts[n], n))
    all_user_names = set(active_user_counts) | set(api_user_counts)
    def _user_sort_key(n):
        return (-(api_user_counts.get(n, 0.0) if not user_api_err else 0.0),
                -(active_user_counts.get(n, 0.0)), n)
    ordered_users = sorted(all_user_names, key=_user_sort_key)
    keep_users = ordered_users[:20]
    for n in ordered_users[20:]:
        if n in active_user_counts:
            keep_users.append(n)
    users = [{
        "name": n,
        "count": active_user_counts.get(n, 0.0),
        "function_count": None if user_mod_err else user_mod_counts.get(n, 0.0),
        "api_calls": None if user_api_err else api_user_counts.get(n, 0.0),
    } for n in keep_users]
    # 团队列表仍来自 deepflow_team_active；功能 / API 次数按用户所属团队汇总。
    # 团队成员可同时属于多个团队，团队合计会跨团队重复，不用于去重总数。
    teams = []
    for name, active in active_team_counts.items():
        members = [u for u, ts in (team_map or {}).items() if name in ts]
        if team_map_err:
            function_count = None
            api_calls = None
        else:
            function_count = None if user_mod_err else sum(user_mod_counts.get(u, 0.0) for u in members)
            api_calls = None if user_api_err else sum(api_user_counts.get(u, 0.0) for u in members)
        teams.append({"name": name, "count": active,
                      "function_count": function_count, "api_calls": api_calls})
    teams.sort(key=lambda x: (-x["count"], -(x["api_calls"] or 0), x["name"]))
    api_users = [{"name": r.get("tag.username") or "-", "count": _hist_sum([r])} for r in gv(f_api_u)]
    refs, ref_err = gv_err(f_ref)
    mods_all = _ops_mods_from(refs)
    if f_ref_user is not None:
        module_refs, module_err = gv_err(f_ref_user)
        mods = _ops_mods_from(module_refs)
    else:
        module_err = ref_err
        mods = mods_all
    new_users = _hist_sum(gv(f_uc)); new_teams = _hist_sum(gv(f_tc))
    exp_rows, exp_err = gv_err(f_exp)
    que_rows, que_err = gv_err(f_que)
    api_out_rows, api_out_err = gv_err(f_api_out)
    api_raw_rows, api_raw_err, api_fallback = f_url.result()
    api_total_rows, api_total_err = gv_err(f_api_total)
    api_scope_total = None if api_total_err else sum(_as_float(r.get("c")) for r in api_total_rows)
    api_scope_err = None
    if api_user:
        scope_rows, scope_err = gv_err(f_api_scope_total)
        api_scope_total = None if scope_err else sum(_as_float(r.get("c")) for r in scope_rows)
        api_scope_err = str(scope_err) if scope_err else None
    exports = _build_export_monitor(start, end, exp_rows, que_rows, exp_err, que_err)
    exports["search"] = _build_search_monitor(start, end, api_out_rows, api_out_err)
    T.shutdown(wait=True)
    api_query_error = str(api_raw_err) if api_raw_err else None
    api_calls = None if api_total_err else sum(_as_float(r.get("c")) for r in api_total_rows)
    apis, api_stats = _ops_api_view(api_raw_rows, api_user, api_scope_total, api_scope_err, api_fallback)
    # ---- 上一周期（等长前一段窗口）对比
    _span = end - start
    _ps, _pe = start - _span, start
    def _g2(f):
        try:
            return f.result()
        except Exception:
            return []
    with ThreadPoolExecutor(max_workers=8) as T2:
        p_team = T2.submit(_admin_top, env, "deepflow_team_active", [("Sum(`metrics.count`)", "c")], "`tag.teamname`", top="15", start=_ps, end=_pe, interval=_interval)
        p_user = T2.submit(_admin_top, env, "deepflow_user_active", [("Sum(`metrics.count`)", "c")], "`tag.username`", top="15", start=_ps, end=_pe, interval=_interval)
        p_api_u = T2.submit(_admin_top, env, "apientry", [("Sum(`metrics.count`)", "c")], "`tag.username`", top="1000", start=_ps, end=_pe, interval=_interval, include_history=False)
        p_api = T2.submit(_admin_top, env, "apientry", [("Sum(`metrics.count`)", "c")], "`tag.request_method`", top="50", start=_ps, end=_pe, interval=_interval, include_history=False)
        p_ref = T2.submit(_admin_top, env, "apientry", [("Sum(`metrics.count`)", "c")], "`tag.http_referer`", top="200", where="`tag.username` != '-'", start=_ps, end=_pe, interval=_interval)
        p_uc = T2.submit(_admin_top, env, "deepflow_user_create", [("Uniq(`tag`)", "c")], "`tag.username`", top="10", start=_ps, end=_pe, interval=_interval)
        p_tc = T2.submit(_admin_top, env, "deepflow_team_create", [("Uniq(`tag`)", "c")], "`tag.teamname`", top="10", start=_ps, end=_pe, interval=_interval)
        p_team_r = _g2(p_team); p_user_r = _g2(p_user)
        try:
            p_api_r = p_api.result()
            p_api_calls = sum(_as_float(r.get("c")) for r in p_api_r)
        except Exception:
            p_api_r = []
            p_api_calls = None
        p_ref_r = _g2(p_ref); p_uc_r = _g2(p_uc); p_tc_r = _g2(p_tc)
        p_api_u_r = _g2(p_api_u)
    p_mods_used = 0
    for _nm, _pat in _OPS_MODULES:
        if sum(_hist_sum([r]) for r in p_ref_r if re.search(_pat, str(r.get("tag.http_referer") or ""))) > 0:
            p_mods_used += 1
    p_active_names = set()
    for r in list(p_user_r) + list(p_api_u_r):
        name = str(r.get("tag.username") or "").strip()
        if name and name != "-":
            p_active_names.add(name)
    prev = {"api_calls": p_api_calls, "active_users": len(p_active_names), "teams": len(p_team_r),
            "new_users": _hist_sum(p_uc_r), "new_teams": _hist_sum(p_tc_r), "modules_used": p_mods_used}
    return {
        "generated_at": int(time.time() * 1000),
        "range_minutes": minutes,
        "window": {"start": start * 1000, "end": end * 1000},
        "prev_window": {"start": _ps * 1000, "end": _pe * 1000},
        "prev": prev,
        "environment": {"id": env["id"], "name": env.get("name", env["id"]), "base": base_url(env)},
        "summary": {"api_calls": api_calls, "active_users": len(all_user_names), "teams": len(teams),
                    "new_users": new_users, "new_teams": new_teams,
                    "modules_used": sum(1 for m in mods_all if m["count"] > 0)},
        "teams": teams, "users": users, "api_users": api_users,
        "modules": mods, "apis": apis,
        "filter_users": filter_users, "module_users": module_users,
        "module_user": module_user, "api_user": api_user,
        "module_error": (str(module_err) if module_err else None),
        "api_stats": api_stats, "api_error": api_query_error,
        "api_total_error": (str(api_total_err) if api_total_err else None),
        "user_api_error": (user_api_err or None),
        "user_function_error": (user_mod_err or None),
        "team_usage_error": (team_map_err or None),
        "exports": exports,
    }


def _ops_partial_window(minutes, start_ts=None, end_ts=None):
    end = int(end_ts) if end_ts else int(time.time())
    start = int(start_ts) if start_ts else end - minutes * 60
    interval = 60 if minutes <= 120 else (300 if minutes <= 1440 else 900)
    return start, end, interval


def build_operations_module(env, minutes=1440, start_ts=None, end_ts=None, module_user=None):
    """只计算「功能使用情况」卡片（用户筛选后的局部刷新用），不跑 KPI / API / 导出 / 上期对比。"""
    if not _has_admin_ds(env):
        raise ApiError("该环境未配置 deepflow_admin 数据源（管理侧监控数据），无法统计运营数据")
    start, end, interval = _ops_partial_window(minutes, start_ts, end_ts)
    module_user = str(module_user or "").strip() or None
    try:
        if module_user:
            where = "`tag.username` = " + _v6_lit(module_user)
        else:
            where = "`tag.username` != '-'"
        refs = _admin_top(env, "apientry", [("Sum(`metrics.count`)", "c")], "`tag.http_referer`",
                          top="200", start=start, end=end, interval=interval, where=where)
        mod_err = None
    except Exception as e:
        refs, mod_err = [], str(e)
    return {
        "partial": "module",
        "generated_at": int(time.time() * 1000),
        "range_minutes": minutes,
        "window": {"start": start * 1000, "end": end * 1000},
        "environment": {"id": env["id"], "name": env.get("name", env["id"]), "base": base_url(env)},
        "module_user": module_user,
        "modules": _ops_mods_from(refs),
        "module_error": mod_err,
    }


def build_operations_api(env, minutes=1440, start_ts=None, end_ts=None, api_user=None):
    """只计算「API 调用 Top」卡片（用户筛选后的局部刷新用）。"""
    if not _has_admin_ds(env):
        raise ApiError("该环境未配置 deepflow_admin 数据源（管理侧监控数据），无法统计运营数据")
    start, end, interval = _ops_partial_window(minutes, start_ts, end_ts)
    api_user = str(api_user or "").strip() or None
    rows, api_err, fallback = _ops_api_query(env, start, end, interval, api_user)
    scope_err = None
    total_err = None
    if api_user:
        try:
            scope_rows = _admin_top(env, "apientry", [("Sum(`metrics.count`)", "c")],
                                    "`tag.request_method`", top="50", start=start, end=end,
                                    interval=interval, where="`tag.username` = " + _v6_lit(api_user),
                                    include_history=False)
            total = sum(_as_float(r.get("c")) for r in scope_rows)
        except Exception as e:
            total, scope_err = None, str(e)
    else:
        try:
            total_rows = _admin_top(env, "apientry", [("Sum(`metrics.count`)", "c")],
                                    "`tag.request_method`", top="50", start=start, end=end,
                                    interval=interval, include_history=False)
            total = sum(_as_float(r.get("c")) for r in total_rows)
        except Exception as e:
            total, total_err = None, str(e)
    apis, api_stats = _ops_api_view(rows, api_user, total, scope_err, fallback)
    out = {
        "partial": "api",
        "generated_at": int(time.time() * 1000),
        "range_minutes": minutes,
        "window": {"start": start * 1000, "end": end * 1000},
        "environment": {"id": env["id"], "name": env.get("name", env["id"]), "base": base_url(env)},
        "api_user": api_user,
        "apis": apis,
        "api_stats": api_stats,
        "api_error": api_err,
    }
    if not api_user:
        # 用户筛选时这个字段属于全量 KPI 口径，局部响应不覆盖整页已有状态。
        out["api_total_error"] = total_err
    return out


# ---------------------------------------------------- 运营报表邮件（每周定时发送）
_REPORT_LOCK = threading.Lock()


def _report_mail_state():
    st = SETTINGS.get("report_mail") or {}
    out = {"enabled": False, "weekday": 0, "time": "09:00", "minutes": 60, "env": "",
           "recipient_ids": [], "last_sent": 0, "last_error": "", "last_key": ""}
    out.update(st)
    return out


def _report_mail_public():
    c = _report_mail_state()
    ap = _alert_push_config()
    sm = ap["smtp"]
    return {"config": {k: c.get(k) for k in ("enabled", "weekday", "time", "minutes", "env",
                                              "recipient_ids", "last_sent", "last_error")},
            "recipients": ap["recipients"],
            "smtp": {"host": sm.get("host", ""), "from": sm.get("from", ""),
                     "configured": bool(sm.get("host") and sm.get("from"))}}


def _report_mail_save(body):
    cur = _report_mail_state()
    new = dict(cur)
    if "enabled" in body:
        new["enabled"] = bool(body["enabled"])
    if "weekday" in body:
        try:
            w = int(body["weekday"])
        except (TypeError, ValueError):
            raise ApiError("weekday 必须是 0–6 的整数（0=周一）")
        if w < 0 or w > 6:
            raise ApiError("weekday 必须是 0–6 的整数（0=周一）")
        new["weekday"] = w
    if "time" in body:
        tm = str(body["time"] or "").strip()
        m = re.match(r"^(\d{1,2}):(\d{2})$", tm)
        if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
            raise ApiError("时间格式应为 HH:MM（00:00–23:59）")
        new["time"] = "%02d:%s" % (int(m.group(1)), m.group(2))
    if "minutes" in body:
        try:
            mins = int(body["minutes"])
        except (TypeError, ValueError):
            raise ApiError("数据范围（分钟）必须是整数")
        if mins < 1 or mins > 43200:
            raise ApiError("数据范围必须在 1–43200 分钟（30 天）之间")
        new["minutes"] = mins
    if "env" in body:
        eid = str(body["env"] or "")
        if eid and not any(x.get("id") == eid for x in STORE.get("envs", [])):
            raise ApiError("环境不存在")
        new["env"] = eid
    if "recipient_ids" in body:
        raw = body["recipient_ids"] or []
        if not isinstance(raw, list):
            raise ApiError("recipient_ids 必须是数组")
        valid = {r.get("id") for r in _alert_push_config()["recipients"]}
        new["recipient_ids"] = [str(x) for x in raw if str(x) in valid]
    SETTINGS["report_mail"] = new
    save_settings()
    return new


def _report_mail_targets(cfg):
    ap = _alert_push_config()
    ids = set(cfg.get("recipient_ids") or [])
    recs = ap["recipients"]
    if ids:
        return [r for r in recs if r.get("id") in ids]
    return [r for r in recs if r.get("enabled", True)]


def _report_mail_send():
    cfg = _report_mail_state()
    ap = _alert_push_config()
    sm = ap["smtp"]
    targets = _report_mail_targets(cfg)
    if not targets:
        raise ApiError("没有收件人：请先在首页 → 系统设置 → 邮件推送 添加并启用接收人")
    if not sm.get("host") or not sm.get("from"):
        raise ApiError("还没有配置发件邮箱：请先在首页 → 系统设置 → 邮件推送 配置 SMTP 服务器和发件人邮箱")
    env = find_env(cfg.get("env") or None)
    if not env:
        raise ApiError("没有可用的环境")
    mins = int(cfg.get("minutes") or 60)
    data = build_operations(env, mins)
    try:
        from report_render import render_operations_html
        html_body = render_operations_html(data)
    except Exception as e:
        raise ApiError("生成报表 HTML 失败：" + str(e))
    from email.message import EmailMessage
    import smtplib
    label = "最近 %d 分钟" % mins
    subject = "[DeepFlow 运营报表] %s · %s" % (env.get("name", env.get("id")), time.strftime("%Y-%m-%d %H:%M"))
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sm.get("from")
    msg["To"] = ", ".join(r.get("email") for r in targets if r.get("email"))
    msg.set_content("DeepFlow 平台运营分析（%s，环境：%s）\n请在支持 HTML 的邮件客户端查看本邮件。\n" % (label, env.get("name", env.get("id"))))
    msg.add_alternative(html_body, subtype="html")
    host = sm.get("host")
    try:
        port = int(sm.get("port") or 465)
    except (TypeError, ValueError):
        port = 465
    sec = sm.get("security") or "ssl"
    try:
        if sec == "ssl":
            srv = smtplib.SMTP_SSL(host, port, timeout=30, context=ssl.create_default_context())
        else:
            srv = smtplib.SMTP(host, port, timeout=30)
            if sec == "starttls":
                srv.starttls(context=ssl.create_default_context())
        try:
            _lu = sm.get("username") or (sm.get("from") if sm.get("password") else "")
            if _lu:
                srv.login(_lu, sm.get("password") or "")
            srv.send_message(msg)
        finally:
            try:
                srv.quit()
            except Exception:
                pass
    except Exception as e:
        st = dict(SETTINGS.get("report_mail") or cfg)
        st["last_error"] = str(e)
        SETTINGS["report_mail"] = st
        save_settings()
        raise ApiError("邮件发送失败：" + str(e))
    st = dict(SETTINGS.get("report_mail") or cfg)
    st["last_sent"] = int(time.time())
    st["last_error"] = ""
    SETTINGS["report_mail"] = st
    save_settings()
    return "已发送至 " + "、".join(r.get("email") or "" for r in targets)


def _report_mail_tick():
    c = _report_mail_state()
    if not c.get("enabled"):
        return
    now = time.localtime()
    if now.tm_wday != int(c.get("weekday") or 0):
        return
    if time.strftime("%H:%M", now) != str(c.get("time") or ""):
        return
    key = time.strftime("%Y-%m-%d %H:%M", now)
    if c.get("last_key") == key:
        return
    if not _REPORT_LOCK.acquire(blocking=False):
        return
    try:
        st = SETTINGS.get("report_mail") or {}
        if st.get("last_key") == key:
            return
        st["last_key"] = key
        SETTINGS["report_mail"] = st
        save_settings()
        try:
            _report_mail_send()
        except Exception as e:
            st = SETTINGS.get("report_mail") or st
            st["last_error"] = str(e)
            SETTINGS["report_mail"] = st
            save_settings()
    finally:
        _REPORT_LOCK.release()


def _report_mail_loop():
    while True:
        try:
            _report_mail_tick()
        except Exception:
            pass
        time.sleep(60)


# ---------------------------------------------------- 邮件推送配置 (SMTP + 接收人)
def _alert_push_config():
    cfg = SETTINGS.get("alert_push") or {}
    sm = {"host": "", "port": 465, "security": "ssl", "username": "", "password": "",
          "from": "", "fromName": "", "subjectPrefix": "[DeepFlow 告警]"}
    sm.update(cfg.get("smtp") or {})
    return {"smtp": sm, "recipients": cfg.get("recipients") or []}


def _alert_push_test(payload):
    ap = _alert_push_config()
    sm = ap["smtp"]; recs = ap["recipients"]
    if not sm.get("host") or not sm.get("from"):
        raise ApiError("请先保存 SMTP 服务器和发件人邮箱，再测试")
    to = str((payload or {}).get("to") or "").strip()
    if not to:
        enabled = [r for r in recs if r.get("enabled", True)]
        to = (enabled[0].get("email") if enabled else None) or sm.get("from")
    from email.message import EmailMessage
    import smtplib
    msg = EmailMessage()
    msg["Subject"] = "[DeepFlow] SMTP 测试邮件"
    msg["From"] = sm.get("from")
    msg["To"] = to
    msg.set_content("这是 DeepFlow 系统发出的一封 SMTP 测试邮件；如果你收到它，说明发件服务器配置可用。")
    host = sm.get("host")
    try:
        port = int(sm.get("port") or 465)
    except (TypeError, ValueError):
        port = 465
    sec = sm.get("security") or "ssl"
    try:
        if sec == "ssl":
            srv = smtplib.SMTP_SSL(host, port, timeout=30, context=ssl.create_default_context())
        else:
            srv = smtplib.SMTP(host, port, timeout=30)
            if sec == "starttls":
                srv.starttls(context=ssl.create_default_context())
        try:
            _lu = sm.get("username") or (sm.get("from") if sm.get("password") else "")
            if _lu:
                srv.login(_lu, sm.get("password") or "")
            srv.send_message(msg)
        finally:
            try: srv.quit()
            except Exception: pass
    except Exception as e:
        ms = str(e)
        if "unexpectedly closed" in ms.lower():
            ms += "（常见原因：用户名应为完整邮箱地址；密码需填写邮箱授权码/客户端专用密码，而不是网页登录密码；确认邮箱设置里已开启 SMTP 服务）"
        raise ApiError("SMTP 测试失败：" + ms)
    return "测试邮件已发送至 " + to


def _alert_push_public():
    c = _alert_push_config(); sm = c["smtp"]
    out = {k: sm.get(k) for k in ("host", "port", "security", "username", "from", "fromName", "subjectPrefix")}
    out["passwordSet"] = bool(sm.get("password"))
    return {"smtp": out, "recipients": c["recipients"]}


def _alert_push_save(body):
    cur = _alert_push_config()
    sm = dict(cur["smtp"])
    sm_in = body.get("smtp")
    if isinstance(sm_in, dict):
        for k in ("host", "username", "from", "fromName", "subjectPrefix"):
            if k in sm_in:
                sm[k] = str(sm_in.get(k) or "").strip()
        if "port" in sm_in:
            _v = sm_in.get("port")
            if _v in (None, ""):
                sm["port"] = 465
            else:
                try:
                    sm["port"] = int(_v)
                except (TypeError, ValueError):
                    raise ApiError("SMTP 端口必须是 1–65535 的整数")
                if not (1 <= sm["port"] <= 65535):
                    raise ApiError("SMTP 端口必须是 1–65535 的整数")
        if "security" in sm_in:
            if sm_in["security"] not in ("ssl", "starttls", "none"):
                raise ApiError("加密方式只能是 ssl / starttls / none")
            sm["security"] = sm_in["security"]
        if sm_in.get("password"):
            sm["password"] = str(sm_in.get("password"))
        if sm.get("host") and not sm.get("from"):
            raise ApiError("填写了 SMTP 服务器后需要填写发件人邮箱")
        if sm.get("from") and "@" not in str(sm.get("from")):
            raise ApiError("发件人邮箱格式不正确")
    recs = cur["recipients"]
    if "recipients" in body:
        raw = body.get("recipients") or []
        if not isinstance(raw, list):
            raise ApiError("接收人必须是数组")
        if len(raw) > 500:
            raise ApiError("接收人太多（最多 500 个）")
        recs = []
        seen = set()
        for r in raw:
            if not isinstance(r, dict):
                raise ApiError("接收人格式不正确")
            em = str(r.get("email") or "").strip()
            if not em or "@" not in em or " " in em:
                raise ApiError("接收人邮箱格式不正确：" + em)
            if em.lower() in seen:
                raise ApiError("接收人邮箱重复：" + em)
            seen.add(em.lower())
            recs.append({"id": str(r.get("id") or uuid.uuid4().hex[:8]),
                         "name": str(r.get("name") or "").strip(), "email": em,
                         "enabled": bool(r.get("enabled", True))})
    SETTINGS["alert_push"] = {"smtp": sm, "recipients": recs}
    save_settings()


# ---------------------------------------------------- 平台运行状态
_ENV_ALERT_DEFS = [
    ('server', 'ingester_decoder.metrics.drop_count', 'deepflow_admin', 'deepflow_server_ingester_decoder', 'Sum(`metrics.drop_count`)', "exist(`tag.host`) AND (`tag.msg_type` = 'l4_log' OR `tag.msg_type` = 'l7_log')"),
    ('server', 'ingester.recviver.metrics.invalid', 'deepflow_admin', 'deepflow_server_ingester_recviver', 'Sum(`metrics.invalid`)', 'exist(`tag.host`)'),
    ('server', 'ingester_force_delete_clickhoues_data.metrics.bytes_on_disk', 'deepflow_admin', 'deepflow_server_ingester_force_delete_clickhouse_data', 'Sum(`metrics.bytes_on_disk`)', 'exist(`tag.host`)'),
    ('server', 'ingester_ckwriter.metrics.write_failed_count', 'deepflow_admin', 'deepflow_server_ingester_ckwriter', 'Sum(`metrics.write_failed_count`)', 'exist(`tag.host`)'),
    ('server', 'queue.metrics.overwritten', 'deepflow_admin', 'deepflow_server_ingester_queue', 'Sum(`metrics.overwritten`)', 'exist(`tag.host`)'),
    ('agent', 'dispatcher.metrics.get_token_failed', 'deepflow_tenant', 'deepflow_agent_dispatcher', 'Sum(`metrics.get_token_failed`)', 'exist(`tag.host`)'),
    ('agent', 'dispatcher.metrics.kernel_drops', 'deepflow_tenant', 'deepflow_agent_dispatcher', 'Sum(`metrics.kernel_drops`)', 'exist(`tag.host`)'),
    ('agent', 'dispatcher.metrics.invalid_packets', 'deepflow_tenant', 'deepflow_agent_dispatcher', 'Sum(`metrics.invalid_packets`)', 'exist(`tag.host`)'),
    ('agent', 'dispatcher.metrics.err', 'deepflow_tenant', 'deepflow_agent_dispatcher', 'Sum(`metrics.err`)', 'exist(`tag.host`)'),
    ('agent', 'ebpf_collector.metrics.get_token_failed', 'deepflow_tenant', 'deepflow_agent_ebpf_collector', 'Sum(`metrics.get_token_failed`)', 'exist(`tag.host`)'),
    ('agent', 'ebpf_collector.metrics.user_enqueue_lost', 'deepflow_tenant', 'deepflow_agent_ebpf_collector', 'Sum(`metrics.user_enqueue_lost`)', 'exist(`tag.host`)'),
    ('agent', 'ebpf_collector.metrics.kern_lost', 'deepflow_tenant', 'deepflow_agent_ebpf_collector', 'Sum(`metrics.kern_lost`)', 'exist(`tag.host`)'),
    ('agent', 'ebpf_collector.metrics.period_push_max_delay', 'deepflow_tenant', 'deepflow_agent_ebpf_collector', 'Avg(`metrics.period_push_max_delay`)', 'exist(`tag.host`)'),
    ('agent', 'ebpf_collector_reorder.metrics.drop_before_window', 'deepflow_tenant', 'deepflow_agent_ebpf_collector_reorder', 'Avg(`metrics.drop-before-window`)', 'exist(`tag.host`)'),
    ('agent', 'ebpf_collector_reorder.metrics.drop_out_of_order', 'deepflow_tenant', 'deepflow_agent_ebpf_collector_reorder', 'Avg(`metrics.drop-out-of-order`)', 'exist(`tag.host`)'),
    ('agent', 'flow_map.metrics.drop_by_window', 'deepflow_tenant', 'deepflow_agent_flow_map', 'Sum(`metrics.drop_by_window`)', 'exist(`tag.host`)'),
    ('agent', 'flow_map.metrics.drop_by_capacity', 'deepflow_tenant', 'deepflow_agent_flow_map', 'Sum(`metrics.drop_by_capacity`)', 'exist(`tag.host`)'),
    ('agent', 'quadruple_generator.metrics.drop-before-window', 'deepflow_tenant', 'deepflow_agent_quadruple_generator', 'Sum(`metrics.drop-before-window`)', 'exist(`tag.host`)'),
    ('agent', 'flow_aggr.metrics.drop-before-window', 'deepflow_tenant', 'deepflow_agent_flow_aggr', 'Sum(`metrics.drop-before-window`)', 'exist(`tag.host`)'),
    ('agent', 'flow_aggr.metrics.drop-in-throttle', 'deepflow_tenant', 'deepflow_agent_flow_aggr', 'Sum(`metrics.drop-in-throttle`)', 'exist(`tag.host`)'),
    ('agent', 'l7_session_aggr.metrics.throttle-drop', 'deepflow_tenant', 'deepflow_agent_l7_session_aggr', 'Sum(`metrics.throttle-drop`)', 'exist(`tag.host`)'),
    ('agent', 'l7_session_aggr.metrics.over-limit', 'deepflow_tenant', 'deepflow_agent_l7_session_aggr', 'Sum(`metrics.over-limit`)', 'exist(`tag.host`)'),
    ('agent', 'collector.metrics.drop-before-window', 'deepflow_tenant', 'deepflow_agent_collector', 'Sum(`metrics.drop-before-window`)', 'exist(`tag.host`)'),
    ('agent', 'collector.metrics.drop-inactive', 'deepflow_tenant', 'deepflow_agent_collector', 'Sum(`metrics.drop-inactive`)', 'exist(`tag.host`)'),
    ('agent', 'collect_sender.metrics.dropped', 'deepflow_tenant', 'deepflow_agent_collect_sender', 'Sum(`metrics.dropped`)', 'exist(`tag.host`)'),
    ('agent', 'queue.metrics.overwritten', 'deepflow_tenant', 'deepflow_agent_queue', 'Sum(`metrics.overwritten`)', 'exist(`tag.host`)'),
]


def _ev_top(env, db, table, metric, group, top="50", where=None, start=None, end=None, interval=60,
            include_history=True):
    q = {"INCLUDE_HISTORY": include_history, "SORT": {"ORDER_BY": "'c'", "SORTED_BY": "DESC"},
         "TOP": top, "DATABASE": db, "TABLE": table,
         "QUERIES": [{"QUERY_ID": "R1", "ROLES": ["R"],
                      "SELECT": "newTag('R1') as query_id, " + metric + " AS `c`, " + group,
                      "TAGS": [group], "METRICS": [metric + " AS `c`"], "GROUP_BY": group}],
         "time_start": start, "time_end": end, "interval": interval, "window_size": 1, "fill": "0"}
    if where:
        q["QUERIES"][0]["WHERE"] = where
    try:
        return env_request(env, "/api/statistics/v1/stats/querier/Top", q).get("DATA") or []
    except Exception:
        return []


def _ev_host_count(env, db, table, metric, where, start, end, interval):
    """统计窗口内该指标出现过 >0 的不同主机数（agent/server 各按 tag.host 计）。"""
    m = re.search(r"`([^`]+)`", metric or "")
    if not m:
        return None
    cond = "`%s` > 0" % m.group(1)
    wh = "(%s) AND %s" % (where, cond) if where else cond
    q = {"INCLUDE_HISTORY": False, "SORT": {"ORDER_BY": "'c'", "SORTED_BY": "DESC"},
         "TOP": "1", "DATABASE": db, "TABLE": table,
         "QUERIES": [{"QUERY_ID": "R1", "ROLES": ["R"],
                      "SELECT": "newTag('R1') as query_id, Uniq(`tag.host`) AS `c`",
                      "TAGS": [], "METRICS": ["Uniq(`tag.host`) AS `c`"], "GROUP_BY": "",
                      "WHERE": wh}],
         "time_start": start, "time_end": end, "interval": interval, "window_size": 1, "fill": "0"}
    try:
        data = env_request(env, "/api/statistics/v1/stats/querier/Top", q).get("DATA") or []
        return int(round(sum((r.get("c") or 0) for r in data)))
    except Exception:
        return None


def _ev_last(rows, alias="c"):
    for r in rows:
        hs = r.get("HISTORY") or []
        for h in reversed(hs):
            if h.get(alias) is not None:
                return h.get(alias)
    return None


def _ev_sum(rows, alias="c"):
    return sum((h.get(alias) or 0) for r in rows for h in (r.get("HISTORY") or []))


_AGENT_EXCEPTION_LABELS = {
    1: "磁盘不足",
    2: "内存不足",
    4: "core 文件过多",
    8: "NPB 流量分发熔断",
    16: "NPB 带宽阈值",
    32: "NPB 网关 ARP 异常",
    64: "RX PPS 阈值",
    128: "数据节点网关 ARP 异常",
    256: "配置无效",
    512: "线程数超限",
    1024: "进程数超限",
    4096: "策略数过多",
    8192: "系统空闲内存熔断",
    16384: "日志文件超限",
    32768: "控制器 socket 错误",
    65536: "数据节点 socket 错误",
    131072: "NPB socket 错误",
    262144: "集成 socket 错误",
    524288: "cgroup 配置错误",
    1048576: "系统负载熔断",
    2097152: "数据带宽阈值",
    4194304: "空闲磁盘熔断",
    8388608: "内核版本熔断",
    16777216: "Agent 内存超过限制",
}
_AGENT_CB_CODES = {8, 16, 64, 512, 1024, 8192, 1048576, 2097152, 4194304,
                   8388608, 16777216}
_ENV_DROP_KEYWORDS = ("drop", "lost", "invalid", "overwritten", "throttle",
                      "over-limit", "write_failed")


def _env_exception_codes(v):
    out = []
    if isinstance(v, (list, tuple)):
        for x in v:
            out.extend(_env_exception_codes(x))
        return sorted(set(out))
    try:
        n = int(v)
    except Exception:
        return []
    if n <= 0:
        return []
    code = 1
    while code <= n:
        if n & code:
            out.append(code)
        code <<= 1
    return out


def _env_is_drop_title(title):
    t = str(title or "").lower()
    return any(k in t for k in _ENV_DROP_KEYWORDS)


def _env_downsample(items, limit):
    items = list(items or [])
    if limit <= 0 or len(items) <= limit:
        return items
    if limit == 1:
        return [items[-1]]
    step = (len(items) - 1) / float(limit - 1)
    return [items[int(round(i * step))] for i in range(limit)
            if 0 <= int(round(i * step)) < len(items)]


def _ev_top_multi(env, db, table, metrics, group, top="60", where=None, start=None,
                  end=None, interval=60, include_history=False):
    """一次查询多条指标；第一条指标必须别名为 c（Top 排序依赖 c）。"""
    q = {"INCLUDE_HISTORY": include_history,
         "SORT": {"ORDER_BY": "'c'", "SORTED_BY": "DESC"},
         "TOP": str(top), "DATABASE": db, "TABLE": table,
         "QUERIES": [{"QUERY_ID": "R1", "ROLES": ["R"],
                      "SELECT": "newTag('R1') as query_id, " + ", ".join(metrics) + ", " + group,
                      "TAGS": [group], "METRICS": metrics, "GROUP_BY": group}],
         "time_start": start, "time_end": end, "interval": interval,
         "window_size": 1, "fill": "0"}
    if where:
        q["QUERIES"][0]["WHERE"] = where
    try:
        return env_request(env, "/api/statistics/v1/stats/querier/Top", q).get("DATA") or []
    except Exception:
        return []


def _ev_cores(load_row, per_core_row):
    """由同一 toi 的 load1 / load1_by_cpu_num 反推 CPU 核数，取中位数以避开瞬时 0 值。"""
    if not load_row or not per_core_row:
        return None
    a = {h.get("toi"): h.get("c") for h in (load_row.get("HISTORY") or [])}
    b = {h.get("toi"): h.get("c") for h in (per_core_row.get("HISTORY") or [])}
    ratios = []
    for toi, lv in a.items():
        pv = b.get(toi)
        try:
            lv = float(lv); pv = float(pv)
            if lv > 0 and pv > 0:
                ratios.append(lv / pv)
        except (TypeError, ValueError):
            continue
    if not ratios:
        return None
    ratios.sort()
    cores = int(round(ratios[len(ratios) // 2]))
    return cores if cores > 0 else None


_ENV_LICENSE_CHECKS = [
    ("CHECK_HOST", "主机校验"),
    ("CHECK_IP", "IP 校验"),
    ("CHECK_NETWORK_MONITOR", "网络观测"),
    ("CHECK_CALL_MONITOR", "调用观测"),
    ("CHECK_FUNCTION_MONITOR", "函数观测"),
    ("CHECK_APPLICATION_MONITOR", "应用观测"),
    ("CHECK_INDICATOR_MONITOR", "指标观测"),
    ("CHECK_DATABASE_MONITOR", "数据库观测"),
    ("CHECK_LOG_MONITOR", "日志观测"),
    ("CHECK_NPB", "流量分发"),
]


# ------------------------------------------------------------ 分发链路诊断 (NPB)
# 说明：DeepFlow 流量分发（NPB）链路 = 策略匹配 -> 采集器采集 -> 分发发送 -> 分发点。
# 这里的检查全部基于 DeepFlow 已上报的监控/资源数据，不读取采集器本地日志内容；
# 采集器日志（如 UDP 发送队列满）只在丢包指标命中时作为人工排查入口提示。
_NPB_LOAD_WARN_RATIO = 0.7
_NPB_QUEUE_WARN = 80.0
_NPB_QUEUE_BAD = 100.0
_NPB_AGENT_LIMIT = 100


def _npb_seq(v):
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return [x for x in v if x not in (None, "")]
    if str(v).strip() == "":
        return []
    return [v]


def _npb_ids(v):
    out = []
    for x in _npb_seq(v):
        s = str(x).strip()
        if s and s not in ("-1", "0", "None", "null"):
            out.append(s)
    return out


def _npb_num(v):
    try:
        if v is None or v == "":
            return None
        return float(v)
    except Exception:
        return None


def _npb_int(v):
    f = _npb_num(v)
    return int(f) if f is not None else None


def _npb_lit(v):
    return "'" + str(v).replace("'", "''") + "'"


def _npb_data(env, path):
    j = env_request(env, path)
    if not isinstance(j, dict):
        raise ApiError("DeepFlow 返回格式异常")
    st = j.get("OPT_STATUS")
    if st and st != "SUCCESS":
        raise ApiError((j.get("DESCRIPTION") or j.get("OPT_STATUS_CH") or st)[:300])
    return j.get("DATA")


def _npb_top(env, db, table, metrics, group, where, start, end, interval, top="20000", data_source=None):
    """查询一个窗口内的聚合值（不返回 HISTORY），减少大采集器规模下的响应体积。"""
    tags = [group] if isinstance(group, str) else list(group)
    ms = ["%s AS `%s`" % (expr, alias) for expr, alias in metrics]
    gb = ", ".join(tags)
    q = {
        "INCLUDE_HISTORY": False,
        "SORT": {"ORDER_BY": "'" + metrics[0][1] + "'", "SORTED_BY": "DESC"},
        "TOP": str(top), "DATABASE": db, "TABLE": table,
        "QUERIES": [{
            "QUERY_ID": "R1", "ROLES": ["R"],
            "SELECT": "newTag('R1') as query_id, " + ", ".join(ms) + ", " + gb,
            "TAGS": tags, "METRICS": ms, "GROUP_BY": gb,
        }],
        "time_start": start, "time_end": end,
        "interval": interval, "window_size": 1, "fill": "0",
    }
    if where:
        q["QUERIES"][0]["WHERE"] = where
    if data_source:
        q["DATA_SOURCE"] = data_source
    j = env_request(env, "/api/statistics/v1/stats/querier/Top", q)
    st = j.get("OPT_STATUS") if isinstance(j, dict) else None
    if st and st != "SUCCESS":
        raise ApiError((j.get("DESCRIPTION") or st)[:300])
    return (j.get("DATA") or []) if isinstance(j, dict) else []


def _npb_host(row):
    return str(row.get("tag.host") or row.get("host") or "")


def _npb_fmt_int(v):
    if v is None:
        return "--"
    try:
        return "{:,}".format(int(round(float(v))))
    except Exception:
        return "--"


def _npb_fmt_bytes(v):
    try:
        n = float(v or 0)
    except Exception:
        return "--"
    if n >= 1024 ** 4:
        return "%.1f TB" % (n / 1024 ** 4)
    if n >= 1024 ** 3:
        return "%.1f GB" % (n / 1024 ** 3)
    if n >= 1024 ** 2:
        return "%.1f MB" % (n / 1024 ** 2)
    if n >= 1024:
        return "%.1f KB" % (n / 1024)
    return "%d B" % int(n)


def _npb_fmt_ts(ts):
    try:
        return time.strftime("%m-%d %H:%M", time.localtime(float(ts)))
    except Exception:
        return "--"


def _npb_seq_names(v):
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v if x not in (None, "")]
    if v in (None, ""):
        return []
    return [str(v)]


def _npb_names(ids, table, fallback=None, limit=5):
    names = []
    for k, i in enumerate(ids):
        row = table.get(str(i)) if table else None
        nm = ""
        if isinstance(row, dict):
            nm = row.get("NAME") or row.get("HOSTNAME") or row.get("ALIAS") or ""
        if not nm and fallback:
            nm = fallback[k] if k < len(fallback) else ""
        names.append(str(nm) if nm else "#" + str(i))
    if len(names) > limit:
        return "、".join(names[:limit]) + " 等 %d 个" % len(names)
    return "、".join(names)


def _npb_policy_refs(p):
    def ids(*keys):
        out = []
        for k in keys:
            out.extend(_npb_ids(p.get(k)))
        return sorted(set(out), key=lambda x: (len(x), x))

    ips = []
    for k in ("SRC_IP", "DST_IP"):
        ips.extend(str(x).strip() for x in _npb_seq(p.get(k)) if str(x).strip())
    return {
        "pod_ids": ids("SRC_POD_ID", "DST_POD_ID"),
        "pod_groups": ids("SRC_POD_GROUP_ID", "DST_POD_GROUP_ID"),
        "pod_services": ids("SRC_POD_SERVICE_ID", "DST_POD_SERVICE_ID"),
        "pod_namespaces": ids("SRC_POD_NAMESPACE_ID", "DST_POD_NAMESPACE_ID"),
        "pod_clusters": ids("SRC_POD_CLUSTER_ID", "DST_POD_CLUSTER_ID"),
        # 采集点是「工作负载 / POD / 容器服务」时，采集器要由采集点 POD 所在的容器节点反查，
        # 不能直接用策略的「全部采集器」范围；因此保留采集点侧单独字段。
        "src_pod_ids": ids("SRC_POD_ID"),
        "src_pod_groups": ids("SRC_POD_GROUP_ID"),
        "src_pod_services": ids("SRC_POD_SERVICE_ID"),
        "src_pod_namespaces": ids("SRC_POD_NAMESPACE_ID"),
        "src_pod_clusters": ids("SRC_POD_CLUSTER_ID"),
        "vms": ids("SRC_VM_ID", "DST_VM_ID"),
        "ips": ips,
    }


def _npb_filter_lines(p, maps):
    def side(prefix):
        parts = []
        ips = _npb_seq(p.get(prefix + "_IP"))
        if ips:
            parts.append("IP " + "、".join(str(x) for x in ips[:5]) + (" 等" if len(ips) > 5 else ""))
        vms = _npb_ids(p.get(prefix + "_VM_ID"))
        if vms:
            parts.append("云主机 " + _npb_names(vms, maps.get("vms"), limit=4))
        pgs = _npb_ids(p.get(prefix + "_POD_GROUP_ID"))
        if pgs:
            parts.append("POD 组 " + _npb_names(pgs, maps.get("pod_groups"),
                                               _npb_seq_names(p.get(prefix + "_POD_GROUP_NAME")), limit=4))
        svcs = _npb_ids(p.get(prefix + "_POD_SERVICE_ID"))
        if svcs:
            parts.append("服务 " + _npb_names(svcs, maps.get("pod_services"),
                                             _npb_seq_names(p.get(prefix + "_POD_SERVICE_NAME")), limit=4))
        pods = _npb_ids(p.get(prefix + "_POD_ID"))
        if pods:
            parts.append("POD " + _npb_names(pods, maps.get("pods"), limit=4))
        nss = _npb_ids(p.get(prefix + "_POD_NAMESPACE_ID"))
        if nss:
            parts.append("命名空间 " + _npb_names(nss, maps.get("pod_namespaces"), limit=4))
        cls = _npb_ids(p.get(prefix + "_POD_CLUSTER_ID"))
        if cls:
            parts.append("集群 " + _npb_names(cls, maps.get("pod_clusters"), limit=4))
        return "；".join(parts) if parts else "未限制"

    proto = _npb_int(p.get("PROTOCOL"))
    proto_txt = {1: "ICMP", 6: "TCP", 17: "UDP"}.get(proto, ("协议 %s" % proto) if proto else "任意协议")
    ports = []
    if str(p.get("SRC_PORTS") or "").strip():
        ports.append("源端口 " + str(p.get("SRC_PORTS")).strip())
    if str(p.get("DST_PORTS") or "").strip():
        ports.append("目的端口 " + str(p.get("DST_PORTS")).strip())
    direction = _npb_int(p.get("DIRECTION"))
    dire_txt = {1: "双方向", 2: "采集点 → 对端"}.get(direction, ("方向 %s" % direction) if direction else "未设置")
    dist = _npb_int(p.get("DISTRIBUTE"))
    act_txt = "分发" if dist == 1 else ("丢弃" if dist == 0 else "未设置")
    lines = [
        {"label": "采集点", "text": side("SRC")},
        {"label": "对端", "text": side("DST")},
        {"label": "协议 / 端口", "text": proto_txt + ((" · " + " · ".join(ports)) if ports else "")},
        {"label": "流量方向", "text": dire_txt},
        {"label": "流量处理", "text": act_txt},
    ]
    if p.get("VNI") not in (None, ""):
        lines.append({"label": "流量标签", "text": str(p.get("VNI"))})
    if p.get("PAYLOAD_SLICE") not in (None, ""):
        lines.append({"label": "Payload 截断", "text": str(p.get("PAYLOAD_SLICE"))})
    return lines


def _npb_select_agents(p, vtaps):
    """按策略的采集器范围解析采集器；返回 (选中列表, 不存在的显式 ID, 范围说明, 是否全部)。"""
    team = str(p.get("TEAM_ID") or "")
    def in_team(x):
        return (not team) or str(x.get("TEAM_ID") or "") == team
    vtype = _npb_int(p.get("VTAP_TYPE"))
    ids = _npb_ids(p.get("VTAP_IDS"))
    groups = _npb_ids(p.get("VTAP_GROUP_IDS"))
    if vtype == 2:
        if not groups:
            return [x for x in vtaps if in_team(x)], [], "采集器组（全部）", True
        return [x for x in vtaps if str(x.get("VTAP_GROUP_LCUUID") or "") in set(groups)], [], "采集器组", False
    if vtype == 1 or not vtype:
        if ids:
            by_id = {str(x.get("ID")): x for x in vtaps}
            sel = [by_id[i] for i in ids if i in by_id]
            missing = [i for i in ids if i not in by_id]
            return sel, missing, "指定采集器", False
        return [x for x in vtaps if in_team(x)], [], "全部采集器", True
    if ids:
        by_id = {str(x.get("ID")): x for x in vtaps}
        return [by_id[i] for i in ids if i in by_id], [i for i in ids if i not in by_id], "指定采集器", False
    return [x for x in vtaps if in_team(x)], [], "全部采集器", True


def _npb_pick_pods(pods_active, pod_ids, groups, services, namespaces, clusters):
    """按策略资源条件筛选运行中的 POD（与 DeepFlow 侧过滤语义一致，资源缺失时由调用方标记）。"""
    if pods_active is None:
        return []
    want_pods, want_groups, want_svcs = set(pod_ids), set(groups), set(services)
    if want_pods or want_groups or want_svcs:
        return [p for p in pods_active.values()
                if str(p.get("ID")) in want_pods
                or str(p.get("POD_GROUP_ID")) in want_groups
                or str(p.get("POD_SERVICE_ID")) in want_svcs]
    if namespaces:
        ns = set(namespaces)
        return [p for p in pods_active.values() if str(p.get("POD_NAMESPACE_ID")) in ns]
    if clusters:
        cs = set(clusters)
        return [p for p in pods_active.values() if str(p.get("POD_CLUSTER_ID")) in cs]
    return []


def _npb_pod_agent(pod, nodes_by_id, vtaps):
    """POD -> 容器节点 -> 采集器；返回 (node, node_name, agent_name, agent_id)。"""
    node = (nodes_by_id or {}).get(str(pod.get("POD_NODE_ID")))
    node_name = str(pod.get("POD_NODE_NAME") or (node or {}).get("NAME") or "")
    agent_name = str(pod.get("VTAP_NAME") or "")
    agent_id = _npb_int(pod.get("VTAP_ID"))
    if not agent_name and node:
        agent_name = str(node.get("VTAP_NAME") or "")
        agent_id = _npb_int(node.get("VTAP_ID"))
    if not agent_name and node:
        nip = str(node.get("IP") or "")
        if nip:
            for v in vtaps:
                if nip in (str(v.get("CTRL_IP") or ""), str(v.get("LAUNCH_SERVER") or "")):
                    agent_name = str(v.get("NAME") or "")
                    agent_id = _npb_int(v.get("ID"))
                    break
    return node, node_name, agent_name, agent_id


def _npb_names_for_ids(ids, table, fallback=None):
    out = []
    for k, i in enumerate(ids or []):
        row = (table or {}).get(str(i)) if table else None
        nm = str((row or {}).get("NAME") or "")
        if not nm and fallback and k < len(fallback):
            nm = str(fallback[k] or "")
        if nm:
            out.append(nm)
    return out


def _npb_ports(value):
    out = []
    for part in str(value or "").replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            try:
                lo, hi = int(a), int(b)
            except Exception:
                continue
            if hi < lo or hi - lo > 200:
                continue
            out.extend(range(lo, hi + 1))
        else:
            try:
                p = int(part)
            except Exception:
                continue
            if 0 < p <= 65535:
                out.append(p)
    return sorted(set(out))


def _npb_source_summary(p, refs, maps):
    """拓扑第一节点副标题：展示策略配置的采集点内容，不展示分发点。"""
    def short(names):
        names = [str(x) for x in (names or []) if x]
        if not names:
            return ""
        if len(names) > 2:
            return "、".join(names[:2]) + " 等 %d 个" % len(names)
        return "、".join(names)
    if refs["src_pod_groups"]:
        names = _npb_names_for_ids(refs["src_pod_groups"], maps.get("pod_groups"),
                                   _npb_seq_names(p.get("SRC_POD_GROUP_NAME")))
        if names:
            return "工作负载 " + short(names)
    if refs["src_pod_ids"]:
        names = _npb_names_for_ids(refs["src_pod_ids"], maps.get("pods"))
        if names:
            return "POD " + short(names)
    if refs["src_pod_services"]:
        names = _npb_names_for_ids(refs["src_pod_services"], maps.get("pod_services"),
                                   _npb_seq_names(p.get("SRC_POD_SERVICE_NAME")))
        if names:
            return "容器服务 " + short(names)
    if refs["src_pod_namespaces"]:
        names = _npb_names_for_ids(refs["src_pod_namespaces"], maps.get("pod_namespaces"))
        if names:
            return "命名空间 " + short(names)
    if refs["src_pod_clusters"]:
        names = _npb_names_for_ids(refs["src_pod_clusters"], maps.get("pod_clusters"))
        if names:
            return "集群 " + short(names)
    vm_ids = _npb_ids(p.get("SRC_VM_ID"))
    if vm_ids:
        names = _npb_names_for_ids(vm_ids, maps.get("vms"))
        if names:
            return "云主机 " + short(names)
    ips = [str(x).strip() for x in _npb_seq(p.get("SRC_IP")) if str(x).strip()]
    if ips:
        return "IP " + short(ips)
    return "未限制"


def _npb_business_where(p, refs, maps):
    """把分发链路诊断的策略采集点过滤条件映射为 flow_metrics.network 的 WHERE。

    资源类条件用资源名称（pod_group / pod / pod_service / pod_ns / pod_cluster /
    auto_instance / ip）；协议、目的端口能映射的也带上。方向与源端口在
    flow_metrics.network 中没有对应字段，无法精确映射时保留为已知限制。
    """
    parts = []
    if refs["src_pod_groups"]:
        names = _npb_names_for_ids(
            refs["src_pod_groups"], maps.get("pod_groups"),
            _npb_seq_names(p.get("SRC_POD_GROUP_NAME")))
        if names:
            parts.append("pod_group IN (" + ", ".join(_npb_lit(x) for x in names) + ")")
    if refs["src_pod_ids"]:
        names = _npb_names_for_ids(refs["src_pod_ids"], maps.get("pods"))
        if names:
            parts.append("pod IN (" + ", ".join(_npb_lit(x) for x in names) + ")")
    if refs["src_pod_services"]:
        names = _npb_names_for_ids(
            refs["src_pod_services"], maps.get("pod_services"),
            _npb_seq_names(p.get("SRC_POD_SERVICE_NAME")))
        if names:
            parts.append("pod_service IN (" + ", ".join(_npb_lit(x) for x in names) + ")")
    if refs["src_pod_namespaces"]:
        names = _npb_names_for_ids(refs["src_pod_namespaces"], maps.get("pod_namespaces"))
        if names:
            parts.append("pod_ns IN (" + ", ".join(_npb_lit(x) for x in names) + ")")
    if refs["src_pod_clusters"]:
        names = _npb_names_for_ids(refs["src_pod_clusters"], maps.get("pod_clusters"))
        if names:
            parts.append("pod_cluster IN (" + ", ".join(_npb_lit(x) for x in names) + ")")
    if refs["vms"]:
        names = _npb_names_for_ids(refs["vms"], maps.get("vms"))
        if names:
            parts.append("auto_instance IN (" + ", ".join(_npb_lit(x) for x in names) + ")")
    if refs["ips"]:
        ips = [x for x in refs["ips"] if "/" not in x and "-" not in x]
        if ips:
            parts.append("ip IN (" + ", ".join(_npb_lit(x) for x in ips) + ")")
    protocol = _npb_int(p.get("PROTOCOL"))
    if protocol:
        parts.append("protocol = %d" % protocol)
    dst_ports = _npb_ports(p.get("DST_PORTS"))
    if dst_ports:
        parts.append("server_port IN (" + ", ".join(str(x) for x in dst_ports) + ")")
    return " AND ".join(parts)


def _npb_agent_state(v):
    if not v:
        return ("missing", "未找到")
    if _npb_int(v.get("ENABLE")) == 0:
        return ("disabled", "已禁用")
    st = _npb_int(v.get("STATE"))
    return ({0: ("lost", "失联"), 1: ("ok", "运行中"), 2: ("disabled", "已禁用"),
             3: ("unreg", "未注册")}.get(st, ("unknown", "状态未知")))


def _npb_worst(statuses):
    order = {"bad": 5, "warn": 4, "unknown": 3, "manual": 2, "ok": 1}
    best = "ok"
    for s in statuses:
        if order.get(s, 0) > order.get(best, 0):
            best = s
    return best


def build_npb_check(env, policy_name=None, policy_id=None, minutes=60, start_ts=None, end_ts=None):
    minutes, start, end = _resolve_window(minutes, start_ts, end_ts)
    if start >= end:
        raise ApiError("开始时间必须早于结束时间")
    if end - start > 30 * 24 * 3600:
        raise ApiError("时间范围不能超过 30 天")
    span = end - start
    prev_start, prev_end = start - span, start
    interval = 60 if minutes <= 120 else (300 if minutes <= 1440 else 900)
    errors = []

    try:
        policies = _npb_data(env, "/api/talker/v1/deepflow/npb-policies/") or []
    except Exception as e:
        raise ApiError("读取 DeepFlow 流量分发策略失败：" + str(e))

    target = None
    if policy_id not in (None, ""):
        for p in policies:
            if str(p.get("ID")) == str(policy_id):
                target = p
                break
        if target is None:
            raise ApiError("未找到分发策略 ID「%s」" % policy_id)
    else:
        name = str(policy_name or "").strip()
        if not name:
            raise ApiError("请输入分发策略名称")
        exact = [p for p in policies if str(p.get("NAME") or "") == name]
        if not exact:
            exact = [p for p in policies if str(p.get("NAME") or "").strip().lower() == name.lower()]
        if not exact:
            raise ApiError("未找到分发策略「%s」；请从策略列表中选择" % name)
        if len(exact) > 1:
            raise ApiError("存在多个同名分发策略「%s」，请使用策略 ID 指定" % name)
        target = exact[0]
    p = target
    refs = _npb_policy_refs(p)
    container_refs = bool(refs["pod_ids"] or refs["pod_groups"] or refs["pod_services"]
                          or refs["pod_namespaces"] or refs["pod_clusters"])
    vm_refs = bool(refs["vms"])
    need_resources = bool(container_refs or vm_refs)

    # ---- 资源 + 指标并行读取。资源/单条指标失败只标记该项无法检查，不拖垮整个自检。
    resources = {}
    metrics = {}
    metric_errors = {}
    resource_errors = {}
    jobs = []

    def add_job(key, fn):
        jobs.append((key, fn))

    add_job("r:vtaps", lambda: _npb_data(env, "/api/deepflow-server/v1/vtaps/"))
    add_job("r:tunnels", lambda: _npb_data(env, "/api/talker/v1/deepflow/npb-tunnels/"))
    add_job("r:domains", lambda: _npb_data(env, "/api/deepflow-server/v2/domains"))
    if container_refs:
        add_job("r:pod_groups", lambda: _npb_data(env, "/api/deepflow-server/v2/pod-groups"))
        add_job("r:pods", lambda: _npb_data(env, "/api/deepflow-server/v2/pods"))
        add_job("r:pod_services", lambda: _npb_data(env, "/api/deepflow-server/v2/pod-services"))
        add_job("r:pod_namespaces", lambda: _npb_data(env, "/api/deepflow-server/v2/pod-namespaces"))
        add_job("r:pod_clusters", lambda: _npb_data(env, "/api/deepflow-server/v2/pod-clusters"))
        add_job("r:pod_nodes", lambda: _npb_data(env, "/api/deepflow-server/v2/pod-nodes"))
    if vm_refs:
        add_job("r:vms", lambda: _npb_data(env, "/api/deepflow-server/v2/vms"))

    pname_lit = _npb_lit(p.get("NAME") or "")
    traffic_where = "policy = " + pname_lit
    add_job("m:traffic", lambda: _npb_top(env, "flow_metrics", "traffic_policy",
                                          [("Sum(`packet`)", "pkt"), ("Sum(`byte`)", "byt")],
                                          ["policy", "agent"], traffic_where, start, end, interval,
                                          "20000", "1m"))
    add_job("m:prev", lambda: _npb_top(env, "flow_metrics", "traffic_policy",
                                       [("Sum(`packet`)", "pkt"), ("Sum(`byte`)", "byt")],
                                       ["policy", "agent"], traffic_where, prev_start, prev_end, interval,
                                       "20000", "1m"))
    add_job("m:dispatcher", lambda: _npb_top(env, "deepflow_tenant", "deepflow_agent_dispatcher",
                                             [("Sum(`metrics.kernel_drops`)", "drops"),
                                              ("Sum(`metrics.rx`)", "rx"),
                                              ("Sum(`metrics.rx_bytes`)", "rx_bytes")],
                                             "`tag.host`", None, start, end, interval))
    add_job("m:fragmenter", lambda: _npb_top(env, "deepflow_tenant", "deepflow_agent_fragmenter",
                                             [("Sum(`metrics.in`)", "fin"),
                                              ("Sum(`metrics.out`)", "fout")],
                                             "`tag.host`", None, start, end, interval))
    add_job("m:sender", lambda: _npb_top(env, "deepflow_tenant", "deepflow_agent_npb_packet_sender",
                                         [("Sum(`metrics.tx`)", "tx"),
                                          ("Sum(`metrics.tx_bytes`)", "tx_bytes"),
                                          ("Sum(`metrics.tx_dropped`)", "tx_dropped")],
                                         "`tag.host`", None, start, end, interval))
    add_job("m:bandwidth", lambda: _npb_top(env, "deepflow_tenant", "deepflow_agent_npb_bandwidth_watcher",
                                            [("Max(`metrics.queue_percent`)", "queue_pct"),
                                             ("Max(`metrics.cpu_percent`)", "cpu"),
                                             ("Max(`metrics.memory_percent`)", "mem"),
                                             ("Sum(`metrics.fuse_count`)", "fuse")],
                                            "`tag.host`", None, start, end, interval))
    add_job("m:system", lambda: _npb_top(env, "deepflow_tenant", "deepflow_agent_system",
                                         [("Max(`metrics.load1`)", "load1")],
                                         "`tag.host`", None, start, end, interval))
    add_job("m:queue", lambda: _npb_top(env, "deepflow_tenant", "deepflow_agent_queue",
                                        [("Sum(`metrics.overwritten`)", "ow"),
                                         ("Max(`metrics.pending`)", "pending"),
                                         ("Max(`metrics.in`)", "qin"),
                                         ("Max(`metrics.out`)", "qout")],
                                        ["`tag.host`", "`tag.module`"],
                                        "tag.module LIKE '%npb%'", start, end, interval))
    add_job("m:log", lambda: _npb_top(env, "deepflow_tenant", "deepflow_agent_log_counter",
                                      [("Sum(`metrics.error`)", "err"),
                                       ("Sum(`metrics.warning`)", "warn")],
                                      "`tag.host`", None, start, end, interval))
    if container_refs:
        # 资源监听指标上报频率低（可能数小时一次），按检查窗口查会经常误报"未上报"；
        # 辅助检查回看至少 24h，节点状态仍只由在线 / 重启 / 内核丢包决定。
        reswatch_start = min(start, end - 24 * 3600)
        add_job("m:reswatch", lambda: _npb_top(env, "deepflow_tenant", "deepflow_agent_resource_watcher",
                                               [("Sum(`metrics.list_error`)", "list_err")],
                                               ["`tag.host`", "`tag.kind`"], None,
                                               reswatch_start, end, interval))

    with ThreadPoolExecutor(max_workers=16) as pool:
        futs = [(key, fn, pool.submit(fn)) for key, fn in jobs]
        for key, fn, fut in futs:
            try:
                val = fut.result()
            except Exception as e:
                msg = str(e)[:300]
                if key.startswith("r:"):
                    resource_errors[key[2:]] = msg
                else:
                    metric_errors[key[2:]] = msg
                val = None
            if key.startswith("r:"):
                resources[key[2:]] = val
            else:
                metrics[key[2:]] = val

    def rows_or_none(metric):
        v = metrics.get(metric)
        return v if isinstance(v, list) else None

    # ---- 索引资源
    vtaps = resources.get("vtaps")
    agents_available = isinstance(vtaps, list)
    if not agents_available:
        vtaps = []
    selected, missing_ids, sel_reason, policy_all_scope = _npb_select_agents(p, vtaps)
    selected_names = {str(x.get("NAME") or "") for x in selected}
    selected_total = len(selected) + len(missing_ids)

    def idx(rows, active_only=False):
        out = {}
        for r in (rows or []):
            if not isinstance(r, dict):
                continue
            if active_only and r.get("DELETED_AT"):
                continue
            k = str(r.get("ID"))
            if k and k != "None":
                out[k] = r
        return out

    pg_all = idx(resources.get("pod_groups")) if isinstance(resources.get("pod_groups"), list) else None
    pods_all = idx(resources.get("pods")) if isinstance(resources.get("pods"), list) else None
    svcs_all = idx(resources.get("pod_services")) if isinstance(resources.get("pod_services"), list) else None
    nss_all = idx(resources.get("pod_namespaces")) if isinstance(resources.get("pod_namespaces"), list) else None
    cls_all = idx(resources.get("pod_clusters")) if isinstance(resources.get("pod_clusters"), list) else None
    vms_all = idx(resources.get("vms")) if isinstance(resources.get("vms"), list) else None
    pg_active = idx(resources.get("pod_groups"), True) if pg_all is not None else None
    pods_active = idx(resources.get("pods"), True) if pods_all is not None else None
    svcs_active = idx(resources.get("pod_services"), True) if svcs_all is not None else None
    nss_active = idx(resources.get("pod_namespaces"), True) if nss_all is not None else None
    cls_active = idx(resources.get("pod_clusters"), True) if cls_all is not None else None
    vms_active = idx(resources.get("vms"), True) if vms_all is not None else None
    pnd_all = idx(resources.get("pod_nodes")) if isinstance(resources.get("pod_nodes"), list) else None
    pnd_active = idx(resources.get("pod_nodes"), True) if pnd_all is not None else None
    vtaps_by_name = {str(x.get("NAME") or ""): x for x in vtaps}
    vtaps_by_id = {str(x.get("ID")): x for x in vtaps}

    maps = {
        "pod_groups": pg_all or {},
        "pods": pods_all or {},
        "pod_services": svcs_all or {},
        "pod_namespaces": nss_all or {},
        "pod_clusters": cls_all or {},
        "vms": vms_all or {},
    }
    filter_lines = _npb_filter_lines(p, maps)
    business_where = _npb_business_where(p, refs, maps)
    business_query_note = ""
    if business_where:
        if str(p.get("SRC_PORTS") or "").strip():
            business_query_note = "业务流量查询未纳入采集点源端口条件（flow_metrics.network 无客户端端口字段）"
        with ThreadPoolExecutor(max_workers=2) as bpool:
            bfut = {
                "business": bpool.submit(
                    _npb_top, env, "flow_metrics", "network",
                    [("Sum(`packet`)", "pkt"), ("Sum(`byte`)", "byt")],
                    "agent", business_where, start, end, interval, "20000", "1m"),
                "business_prev": bpool.submit(
                    _npb_top, env, "flow_metrics", "network",
                    [("Sum(`packet`)", "pkt"), ("Sum(`byte`)", "byt")],
                    "agent", business_where, prev_start, prev_end, interval, "20000", "1m"),
            }
            for key, fut in bfut.items():
                try:
                    metrics[key] = fut.result()
                except Exception as e:
                    metrics[key] = None
                    metric_errors[key] = str(e)[:300]
    else:
        metrics["business"] = None
        metrics["business_prev"] = None

    tunnel_id = str(p.get("NPB_TUNNEL_ID") or "")
    tunnels = resources.get("tunnels") if isinstance(resources.get("tunnels"), list) else None
    tunnel = None
    if tunnels:
        for t in tunnels:
            if str(t.get("ID")) == tunnel_id:
                tunnel = t
                break
    tunnel_type_txt = {0: "VXLAN", 1: "ERSPAN", 4: "TCP-NPB"}.get(_npb_int((tunnel or {}).get("TYPE")), "未知协议")

    # ---- 过滤/资源同步检查
    resource_view = {
        "checked": need_resources,
        "available": True,
        "issues": [],
        "missing_refs": [],
        "target_pods": 0,
        "host_network_pods": 0,
        "missing_mac": [],
        "missing_ip": [],
        "no_agent": [],
        "unknown_agent": [],
        "unselected_agent": [],
        "agent_not_running": [],
        "groups_without_pods": [],
        "source_pods": 0,
        "resource_agent_scope": False,
        "pod_mapping": [],
        "pod_mapping_total": 0,
        "pod_mapping_truncated": False,
        "domain_errors": [],
        "domain_unavailable": False,
        "issue_counts": {},
    }
    res_unavailable = []
    # 采集点 POD 反查采集器只对「POD / 工作负载 / 命名空间 / 集群」做；
    # 容器服务的 POD 归属在资源清单里可能是多对多，避免误把服务策略的采集器缩小。
    source_container_refs = bool(refs["src_pod_ids"] or refs["src_pod_groups"]
                                 or refs["src_pod_namespaces"] or refs["src_pod_clusters"])
    source_pods_ready = False
    source_pods_count = 0
    resource_agent_scope = False
    source_agent_names = set()
    if need_resources:
        need_pods = container_refs
        need_vms = vm_refs
        if need_pods:
            for key, label in (("pods", "POD"), ("pod_groups", "POD 组"),
                               ("pod_services", "容器服务"), ("pod_namespaces", "命名空间"),
                               ("pod_clusters", "容器集群"), ("pod_nodes", "容器节点")):
                if resources.get(key) is None:
                    res_unavailable.append(label)
        if need_vms and resources.get("vms") is None:
            res_unavailable.append("云主机")
        if res_unavailable:
            resource_view["available"] = False

        # 引用资源是否存在（包含已软删除）
        def check_missing(kind, ids, table, fallback=None):
            if table is None:
                return
            for k, i in enumerate(ids):
                row = table.get(str(i))
                if row is None:
                    nm = fallback[k] if fallback and k < len(fallback) else ""
                    resource_view["missing_refs"].append({"kind": kind, "id": str(i), "name": str(nm or "")})
                elif row.get("DELETED_AT"):
                    resource_view["missing_refs"].append({"kind": kind + "（已删除）", "id": str(i),
                                                           "name": str(row.get("NAME") or "")})

        if container_refs:
            check_missing("POD 组", refs["pod_groups"], pg_all,
                          _npb_seq_names(p.get("SRC_POD_GROUP_NAME")) + _npb_seq_names(p.get("DST_POD_GROUP_NAME")))
            check_missing("POD", refs["pod_ids"], pods_all)
            check_missing("容器服务", refs["pod_services"], svcs_all,
                          _npb_seq_names(p.get("SRC_POD_SERVICE_NAME")) + _npb_seq_names(p.get("DST_POD_SERVICE_NAME")))
            check_missing("命名空间", refs["pod_namespaces"], nss_all)
            check_missing("容器集群", refs["pod_clusters"], cls_all)
        if vm_refs:
            check_missing("云主机", refs["vms"], vms_all)

        # 目标 POD：显式 POD / POD 组 / 服务优先；否则按命名空间/集群兜底。
        # 采集点侧是工作负载 / POD 时，采集器范围必须由「POD -> 容器节点 -> 采集器」反查，
        # 而不是直接使用策略的「全部采集器」。
        target_pods = []
        source_pods = []
        if container_refs and pods_active is not None:
            target_pods = _npb_pick_pods(
                pods_active, refs["pod_ids"], refs["pod_groups"], refs["pod_services"],
                refs["pod_namespaces"], refs["pod_clusters"])
            if source_container_refs:
                source_pods = _npb_pick_pods(
                    pods_active, refs["src_pod_ids"], refs["src_pod_groups"],
                    refs["src_pod_services"], refs["src_pod_namespaces"], refs["src_pod_clusters"])
            source_pods_ready = True
            source_pods_count = len(source_pods)
            resource_view["target_pods"] = len(target_pods)
            resource_view["source_pods"] = source_pods_count

            # POD 组存在但没有运行中 POD
            if pg_active is not None:
                for gid in refs["pod_groups"]:
                    g = pg_active.get(gid)
                    if not g:
                        continue
                    if not any(str(x.get("POD_GROUP_ID")) == gid for x in pods_active.values()):
                        resource_view["groups_without_pods"].append(g.get("NAME") or ("#" + gid))

            unique_pods = {}
            for pod in target_pods + source_pods:
                unique_pods[str(pod.get("ID"))] = pod
            pod_agents = {}
            for pid, pod in unique_pods.items():
                node, node_name, aname, aid = _npb_pod_agent(pod, pnd_active, vtaps)
                pod_agents[pid] = {"node": node, "node_name": node_name,
                                   "agent": aname, "agent_id": aid}
            source_ids = {str(x.get("ID")) for x in source_pods}

            if source_container_refs:
                source_agent_names = {
                    str(pod_agents.get(str(pod.get("ID")), {}).get("agent") or "")
                    for pod in source_pods
                    if str(pod_agents.get(str(pod.get("ID")), {}).get("agent") or "")
                }
                known = {n for n in source_agent_names if n in vtaps_by_name}
                if policy_all_scope:
                    selected = [vtaps_by_name[n] for n in sorted(known)]
                    sel_reason = "工作负载 POD 所在采集器" if refs["src_pod_groups"] else "采集点 POD 所在采集器"
                    missing_ids = []
                else:
                    selected = [v for v in selected if str(v.get("NAME") or "") in known]
                    sel_reason = sel_reason + "（按采集点 POD 筛选）"
                selected_names = {str(x.get("NAME") or "") for x in selected}
                selected_total = len(selected) + len(missing_ids)
                resource_agent_scope = True
                resource_view["resource_agent_scope"] = True

            rows = []
            for pod in target_pods:
                pid = str(pod.get("ID"))
                info = pod_agents.get(pid, {})
                agent_name = str(info.get("agent") or "")
                workload = str(pod.get("POD_GROUP_NAME") or "")
                if not workload:
                    grp = ((pg_active or {}).get(str(pod.get("POD_GROUP_ID")))
                           or (pg_all or {}).get(str(pod.get("POD_GROUP_ID"))))
                    workload = str((grp or {}).get("NAME") or ("#" + str(pod.get("POD_GROUP_ID"))))
                rows.append({
                    "workload": workload,
                    "pod": str(pod.get("NAME") or ""),
                    "node": str(info.get("node_name") or pod.get("POD_NODE_NAME") or ""),
                    "agent": agent_name,
                    "agent_id": info.get("agent_id"),
                    "agent_found": agent_name in vtaps_by_name,
                    "in_scope": bool(agent_name and agent_name in selected_names),
                    "side": "采集点" if pid in source_ids else "对端",
                    "ips": list(pod.get("IPS") or []),
                    "macs": list(pod.get("MACS") or []),
                })
            resource_view["pod_mapping_total"] = len(rows)
            resource_view["pod_mapping"] = rows[:200]
            resource_view["pod_mapping_truncated"] = len(rows) > 200

            missing_mac, missing_ip, no_agent, unknown_agent, unselected, not_running = [], [], [], [], [], []
            for pod in target_pods:
                name = str(pod.get("NAME") or ("#" + str(pod.get("ID"))))
                grp = (pg_active or {}).get(str(pod.get("POD_GROUP_ID"))) or (pg_all or {}).get(str(pod.get("POD_GROUP_ID")))
                nmode = _npb_int((grp or {}).get("NETWORK_MODE"))
                if nmode == 2:
                    resource_view["host_network_pods"] += 1
                if not pod.get("MACS"):
                    missing_mac.append(name)
                if not pod.get("IPS"):
                    missing_ip.append(name)
                info = pod_agents.get(str(pod.get("ID")), {})
                vn = str(info.get("agent") or "")
                if not vn or info.get("agent_id") in (None, 0):
                    no_agent.append(name)
                elif vn not in vtaps_by_name:
                    unknown_agent.append(name)
                elif selected_names and vn not in selected_names:
                    unselected.append(name)
                else:
                    vobj = vtaps_by_name.get(vn)
                    vst = _npb_int(pod.get("VTAP_STATE"))
                    if vst is None and vobj is not None:
                        vst = _npb_int(vobj.get("STATE"))
                    if vst is not None and vst != 1:
                        not_running.append(name)
            resource_view["missing_mac"] = sorted(set(missing_mac))
            resource_view["missing_ip"] = sorted(set(missing_ip))
            resource_view["no_agent"] = sorted(set(no_agent))
            resource_view["unknown_agent"] = sorted(set(unknown_agent))
            resource_view["unselected_agent"] = sorted(set(unselected))
            resource_view["agent_not_running"] = sorted(set(not_running))

        # 关联云平台同步：容器策略只看“错误信息里明确点名了本策略集群”的异常；
        # 云主机策略按资源所属云平台判断，避免把无关云平台的报错误报到当前策略上。
        domains = resources.get("domains")
        if isinstance(domains, list):
            dom_by_lc = {str(d.get("LCUUID") or ""): d for d in domains if isinstance(d, dict)}
            relevant_domains = set()
            cluster_lcs = set()
            if container_refs:
                for cid in refs["pod_clusters"]:
                    c = (cls_all or {}).get(cid)
                    if c and c.get("LCUUID"):
                        cluster_lcs.add(str(c.get("LCUUID")).lower())
                for gid in refs["pod_groups"]:
                    g = (pg_all or {}).get(gid)
                    if not g:
                        continue
                    if g.get("DOMAIN"):
                        relevant_domains.add(str(g.get("DOMAIN")))
                    c = (cls_all or {}).get(str(g.get("POD_CLUSTER_ID")))
                    if c and c.get("LCUUID"):
                        cluster_lcs.add(str(c.get("LCUUID")).lower())
                if pods_active:
                    for pod in target_pods:
                        if pod.get("DOMAIN"):
                            relevant_domains.add(str(pod.get("DOMAIN")))
                        c = (cls_all or {}).get(str(pod.get("POD_CLUSTER_ID")))
                        if c and c.get("LCUUID"):
                            cluster_lcs.add(str(c.get("LCUUID")).lower())
                for cid in refs["pod_clusters"]:
                    c = (cls_all or {}).get(cid)
                    if c and c.get("DOMAIN"):
                        relevant_domains.add(str(c.get("DOMAIN")))
            if vm_refs:
                for vid in refs["vms"]:
                    v = (vms_all or {}).get(vid)
                    if v and v.get("DOMAIN"):
                        relevant_domains.add(str(v.get("DOMAIN")))
            for dl in relevant_domains:
                d = dom_by_lc.get(dl)
                if not d:
                    continue
                if _npb_int(d.get("TYPE")) == 23 or _npb_int(d.get("ENABLED")) == 0:
                    continue
                state = _npb_int(d.get("STATE"))
                err = str(d.get("ERROR_MSG") or "").strip()
                if state == 1 and not err:
                    continue
                if container_refs:
                    matched_cluster = any(cid and cid in err.lower() for cid in cluster_lcs)
                    if not matched_cluster:
                        continue
                elif vm_refs:
                    # 云主机过滤：同云平台出现同步错误即提示（错误可能是 VM 同步）
                    pass
                else:
                    continue
                resource_view["domain_errors"].append({
                    "name": str(d.get("NAME") or ""), "state": state,
                    "error": err,
                })
        elif need_resources:
            resource_view["domain_unavailable"] = True

        # 归纳资源问题（用于检查项与问题卡片）
        if resource_view["missing_refs"]:
            resource_view["issues"].append("有 %d 个过滤资源不存在或已删除：%s" % (
                len(resource_view["missing_refs"]),
                "、".join("%s %s" % (x["kind"], x["name"] or x["id"]) for x in resource_view["missing_refs"][:4])))
        if resource_view["groups_without_pods"]:
            resource_view["issues"].append("过滤 POD 组下没有运行中的 POD：%s" % (
                "、".join(resource_view["groups_without_pods"][:4])))
        if resource_view["missing_mac"]:
            resource_view["issues"].append("%d 个目标 POD 未同步到 MAC（如 %s）" % (
                len(resource_view["missing_mac"]), "、".join(resource_view["missing_mac"][:3])))
        if resource_view["missing_ip"]:
            resource_view["issues"].append("%d 个目标 POD 未同步到 IP（如 %s）" % (
                len(resource_view["missing_ip"]), "、".join(resource_view["missing_ip"][:3])))
        if resource_view["no_agent"]:
            resource_view["issues"].append("%d 个目标 POD 未关联采集器（如 %s）" % (
                len(resource_view["no_agent"]), "、".join(resource_view["no_agent"][:3])))
        if resource_view["unknown_agent"]:
            resource_view["issues"].append("%d 个目标 POD 所在采集器未在采集器清单中找到（如 %s）" % (
                len(resource_view["unknown_agent"]), "、".join(resource_view["unknown_agent"][:3])))
        if (source_container_refs and source_pods_ready and source_pods_count == 0
                and not resource_view["groups_without_pods"]):
            resource_view["issues"].append("采集点 POD 资源下没有运行中的 POD，无法定位采集器")
        if resource_view["unselected_agent"]:
            resource_view["issues"].append("%d 个目标 POD 所在采集器不在策略采集器范围内（如 %s）" % (
                len(resource_view["unselected_agent"]), "、".join(resource_view["unselected_agent"][:3])))
        if resource_view["agent_not_running"]:
            resource_view["issues"].append("%d 个目标 POD 所在采集器未运行（如 %s）" % (
                len(resource_view["agent_not_running"]), "、".join(resource_view["agent_not_running"][:3])))
        if resource_view["domain_errors"]:
            resource_view["issues"].append("关联云平台同步异常：%s" % "；".join(
                ("%s（%s）" % (d["name"], (d["error"] or ("STATE=%s" % d["state"]))[:120]))
                for d in resource_view["domain_errors"][:2]))

    # ---- 非资源过滤策略（例如 IP / CIDR）：采集器只从第 2 步业务流量里的 agent 推导
    traffic_no_agent = False
    traffic_no_agent_reason = ""
    traffic_agent_names = []
    if not need_resources:
        biz_rows_early = rows_or_none("business")
        biz_pkt_early = sum(_npb_num(r.get("pkt")) or 0 for r in (biz_rows_early or []))
        traffic_agent_names = sorted({
            str(r.get("agent") or "") for r in (biz_rows_early or [])
            if str(r.get("agent") or "")
        })
        if not business_where:
            traffic_no_agent = True
            traffic_no_agent_reason = "策略过滤条件无法生成业务流量查询，未定位到采集器"
        elif metrics.get("business") is None:
            traffic_no_agent = True
            traffic_no_agent_reason = "业务流量查询失败，未定位到采集器"
        elif biz_pkt_early <= 0:
            traffic_no_agent = True
            traffic_no_agent_reason = "业务流量为 0，未从流量中匹配到采集器"
        elif not traffic_agent_names:
            traffic_no_agent = True
            traffic_no_agent_reason = "业务流量中未找到采集器标识，无法定位采集器"
        else:
            scope_names = set(selected_names)
            target = set(traffic_agent_names)
            if not policy_all_scope:
                target &= scope_names
            selected = [v for v in vtaps if str(v.get("NAME") or "") in target]
            selected_names = {str(x.get("NAME") or "") for x in selected}
            selected_total = len(selected)
            missing_ids = []
            if selected:
                sel_reason = "业务流量中匹配到的采集器"
            else:
                traffic_no_agent = True
                traffic_no_agent_reason = (
                    "业务流量匹配到的采集器不在策略采集器范围，未定位到可检查的采集器"
                    if not policy_all_scope else "业务流量匹配到的采集器未在采集器清单中找到")
        if traffic_no_agent:
            selected = []
            selected_names = set()
            selected_total = 0
            missing_ids = []
            sel_reason = traffic_no_agent_reason

    # ---- 指标映射
    def by_host(rows):
        out = {}
        for r in (rows or []):
            if not isinstance(r, dict):
                continue
            h = _npb_host(r)
            if not h:
                continue
            out[h] = r
        return out

    traffic_rows = rows_or_none("traffic")
    prev_rows = rows_or_none("prev")
    scope = selected_names
    def traffic_map(rows):
        m = {}
        for r in (rows or []):
            if not isinstance(r, dict):
                continue
            if str(r.get("policy") or "") and str(r.get("policy")) != str(p.get("NAME") or ""):
                continue
            ag = str(r.get("agent") or "")
            if not ag:
                continue
            if scope and ag not in scope:
                continue
            m[ag] = {"pkt": _npb_num(r.get("pkt")) or 0.0, "byt": _npb_num(r.get("byt")) or 0.0}
        return m

    t_cur = traffic_map(traffic_rows) if traffic_rows is not None else {}
    t_prev = traffic_map(prev_rows) if prev_rows is not None else {}
    cur_pkt = sum(x["pkt"] for x in t_cur.values())
    cur_byt = sum(x["byt"] for x in t_cur.values())
    prev_pkt = sum(x["pkt"] for x in t_prev.values())
    prev_byt = sum(x["byt"] for x in t_prev.values())
    if not traffic_rows:
        # 没有指定 agent 范围或范围解析失败时，仍然把全部匹配行合计出来供查看
        cur_pkt = sum(_npb_num(r.get("pkt")) or 0 for r in (traffic_rows or []))
        cur_byt = sum(_npb_num(r.get("byt")) or 0 for r in (traffic_rows or []))
        prev_pkt = sum(_npb_num(r.get("pkt")) or 0 for r in (prev_rows or []))
        prev_byt = sum(_npb_num(r.get("byt")) or 0 for r in (prev_rows or []))

    biz_rows = rows_or_none("business")
    biz_prev_rows = rows_or_none("business_prev")
    biz_pkt = sum(_npb_num(r.get("pkt")) or 0 for r in (biz_rows or []))
    biz_byt = sum(_npb_num(r.get("byt")) or 0 for r in (biz_rows or []))
    biz_prev_pkt = sum(_npb_num(r.get("pkt")) or 0 for r in (biz_prev_rows or []))
    biz_prev_byt = sum(_npb_num(r.get("byt")) or 0 for r in (biz_prev_rows or []))

    disp = by_host(rows_or_none("dispatcher"))
    frag = by_host(rows_or_none("fragmenter"))
    sender = by_host(rows_or_none("sender"))
    bw = by_host(rows_or_none("bandwidth"))
    sysload = by_host(rows_or_none("system"))
    logrows = by_host(rows_or_none("log"))
    reswatch_rows = rows_or_none("reswatch")
    q_rows = rows_or_none("queue")
    qmap = {}
    for r in (q_rows or []):
        h = _npb_host(r)
        if not h:
            continue
        x = qmap.setdefault(h, {"ow": 0.0, "pending": 0.0, "qin": 0.0, "qout": 0.0, "modules": []})
        x["ow"] += _npb_num(r.get("ow")) or 0.0
        x["pending"] = max(x["pending"], _npb_num(r.get("pending")) or 0.0)
        x["qin"] += _npb_num(r.get("qin")) or 0.0
        x["qout"] += _npb_num(r.get("qout")) or 0.0
        x["modules"].append(str(r.get("tag.module") or ""))
    rwmap = {}
    for r in (reswatch_rows or []):
        h = _npb_host(r)
        if not h:
            continue
        x = rwmap.setdefault(h, {"err": 0.0, "kinds": []})
        e = _npb_num(r.get("list_err")) or 0.0
        x["err"] += e
        if e > 0:
            x["kinds"].append(str(r.get("tag.kind") or ""))

    def mval(m, host, key):
        r = m.get(host)
        return _npb_num(r.get(key)) if r else None

    # ---- 聚合 / 采集器明细
    agg = {"online": 0, "offline": 0, "restarted": 0, "kernel_drops": 0.0, "rx": 0.0,
           "tx": 0.0, "tx_bytes": 0.0, "tx_dropped": 0.0, "fuse": 0.0, "queue_ow": 0.0,
           "max_queue": 0.0, "load_high": 0, "max_load_ratio": None, "load_host": "",
           "reswatch_err": 0.0}
    agents_out = []
    for v in selected:
        host = str(v.get("NAME") or "")
        state_code, state_label = _npb_agent_state(v)
        matched = t_cur.get(host, {})
        drops = mval(disp, host, "drops") or 0.0
        rx = mval(disp, host, "rx") or 0.0
        tx = mval(sender, host, "tx") or 0.0
        txb = mval(sender, host, "tx_bytes") or 0.0
        txd = mval(sender, host, "tx_dropped") or 0.0
        fuse = mval(bw, host, "fuse") or 0.0
        qp = mval(bw, host, "queue_pct")
        q = qmap.get(host, {"ow": 0.0, "pending": 0.0, "modules": []})
        rw = rwmap.get(host, {"err": 0.0, "kinds": []})
        load1 = mval(sysload, host, "load1")
        cores = _npb_int(v.get("CPU_NUM"))
        ratio = (load1 / cores) if (load1 is not None and cores and cores > 0) else None
        boot = _npb_int(v.get("BOOT_TIME"))
        restarted = bool(boot and start <= boot <= end)
        logrow = logrows.get(host) or {}
        issues = []
        if state_code != "ok":
            issues.append({"status": "bad" if state_code in ("lost", "disabled", "unreg", "missing") else "unknown",
                           "text": "采集器" + state_label})
        if restarted:
            issues.append({"status": "warn", "text": "窗口内重启（%s）" % _npb_fmt_ts(boot)})
        if drops > 0:
            issues.append({"status": "bad", "text": "采集器内核丢包 %s 包" % _npb_fmt_int(drops)})
        if q["ow"] > 0:
            issues.append({"status": "bad", "text": "分发队列覆盖 %s 包" % _npb_fmt_int(q["ow"])})
        if qp is not None:
            if qp >= _NPB_QUEUE_BAD:
                issues.append({"status": "bad", "text": "分发队列使用率 %.0f%%" % qp})
            elif qp >= _NPB_QUEUE_WARN:
                issues.append({"status": "warn", "text": "分发队列使用率 %.0f%%" % qp})
        if fuse > 0:
            issues.append({"status": "bad", "text": "分发熔断 %s 次" % _npb_fmt_int(fuse)})
        if ratio is not None and ratio > _NPB_LOAD_WARN_RATIO:
            agg["load_high"] += 1
            issues.append({"status": "warn", "text": "系统负载 %.2f（%s 核，%.0f%%）" % (
                load1, cores, ratio * 100)})
        if rw["err"] > 0:
            issues.append({"status": "warn", "text": "K8s 资源监听 list 失败 %s 次" % _npb_fmt_int(rw["err"])})
        if matched.get("pkt", 0) > 0 and metrics.get("sender") is not None and host not in sender:
            issues.append({"status": "bad", "text": "本策略匹配到流量，但该采集器未上报分发发送"})
        status = _npb_worst([i["status"] for i in issues]) if issues else ("unknown" if not agents_available else "ok")
        if state_code == "ok":
            agg["online"] += 1
        else:
            agg["offline"] += 1
        agg["restarted"] += 1 if restarted else 0
        agg["kernel_drops"] += drops
        agg["rx"] += rx
        agg["tx"] += tx
        agg["tx_bytes"] += txb
        agg["tx_dropped"] += txd
        agg["fuse"] += fuse
        agg["queue_ow"] += q["ow"]
        if qp is not None:
            agg["max_queue"] = max(agg["max_queue"], qp)
        if ratio is not None and (agg["max_load_ratio"] is None or ratio > agg["max_load_ratio"]):
            agg["max_load_ratio"] = ratio
            agg["load_host"] = host
        agg["reswatch_err"] += rw["err"]
        agents_out.append({
            "id": v.get("ID"), "host": host, "name": host, "found": True,
            "ip": str(v.get("CTRL_IP") or v.get("LAUNCH_SERVER") or ""),
            "state": state_code, "state_label": state_label,
            "enabled": _npb_int(v.get("ENABLE")) != 0,
            "selected_reason": sel_reason,
            "boot_time": boot, "boot_at": _npb_fmt_ts(boot) if boot else "",
            "restarted": restarted,
            "matched_packets": matched.get("pkt", 0), "matched_bytes": matched.get("byt", 0),
            "rx_packets": rx, "rx_bytes": mval(disp, host, "rx_bytes") or 0,
            "kernel_drops": drops,
            "fragmenter_in": mval(frag, host, "fin"), "fragmenter_out": mval(frag, host, "fout"),
            "tx_packets": tx, "tx_bytes": txb, "tx_dropped": txd,
            "load1": load1, "cpu_cores": cores, "load_ratio": ratio,
            "queue_percent": qp, "queue_overwritten": q["ow"], "queue_pending": q["pending"],
            "fuse_count": fuse,
            "resource_list_errors": rw["err"],
            "log_errors": _npb_num(logrow.get("err")) or 0,
            "log_warnings": _npb_num(logrow.get("warn")) or 0,
            "status": status, "issues": issues,
        })
    for mid in missing_ids:
        issues = [{"status": "bad", "text": "策略引用的采集器不存在"}]
        agg["offline"] += 1
        agents_out.append({
            "id": mid, "host": "", "name": "采集器 #%s" % mid, "found": False, "ip": "",
            "state": "missing", "state_label": "未找到", "enabled": False,
            "selected_reason": sel_reason, "boot_time": None, "boot_at": "", "restarted": False,
            "matched_packets": 0, "matched_bytes": 0, "rx_packets": 0, "rx_bytes": 0,
            "kernel_drops": 0, "fragmenter_in": None, "fragmenter_out": None,
            "tx_packets": 0, "tx_bytes": 0, "tx_dropped": 0,
            "load1": None, "cpu_cores": None, "load_ratio": None,
            "queue_percent": None, "queue_overwritten": 0, "queue_pending": 0,
            "fuse_count": 0, "resource_list_errors": 0, "log_errors": 0, "log_warnings": 0,
            "status": "bad", "issues": issues,
        })
    rank = {"bad": 4, "warn": 3, "unknown": 2, "manual": 1, "ok": 0}
    agents_out.sort(key=lambda x: (-rank.get(x.get("status"), 0), -(x.get("matched_packets") or 0),
                                   str(x.get("name") or "")))
    agent_total = len(agents_out)
    agent_truncated = agent_total > _NPB_AGENT_LIMIT

    # ---- 逐项检查
    checks = []
    critical_keys = set()

    def add_check(key, stage, title, status, detail, action="", critical=False):
        checks.append({
            "key": key, "stage": stage, "title": title, "status": status,
            "detail": detail, "action": action,
        })
        if critical:
            critical_keys.add(key)

    state = _npb_int(p.get("STATE"))
    valid = _npb_int(p.get("VALID"))
    dist = _npb_int(p.get("DISTRIBUTE"))
    if state == 1:
        add_check("policy_enabled", "filter", "策略状态", "ok", "策略已启用")
    else:
        add_check("policy_enabled", "filter", "策略状态", "bad",
                  "策略当前为禁用状态（STATE=%s），分发不会发送" % (p.get("STATE"),),
                  "在 DeepFlow「流量分发」中启用该策略")
    if valid == 1:
        add_check("policy_valid", "filter", "策略配置有效性", "ok", "策略配置有效")
    else:
        add_check("policy_valid", "filter", "策略配置有效性", "bad",
                  "策略配置无效：" + str(p.get("INVALID_DESCRIPTION") or "VALID=%s" % p.get("VALID")),
                  "检查过滤规则、资源与分发点配置，消除无效原因")
    if dist == 1:
        add_check("policy_distribute", "filter", "流量处理动作", "ok", "流量处理为「分发」")
    else:
        add_check("policy_distribute", "filter", "流量处理动作", "bad",
                  "流量处理为「丢弃」，分发不会发送到消费方",
                  "将策略的流量处理改为「分发」")

    if tunnels is None:
        add_check("tunnel_config", "tunnel", "分发点配置", "unknown",
                  "无法读取分发点列表：" + (resource_errors.get("tunnels") or "无返回"),
                  "检查 DeepFlow 流量分发 API 是否可用", critical=True)
    elif tunnel is None:
        add_check("tunnel_config", "tunnel", "分发点配置", "bad",
                  "策略引用的分发点 #%s 不存在" % tunnel_id,
                  "重新选择分发点并保存策略", critical=True)
    else:
        add_check("tunnel_config", "tunnel", "分发点配置", "ok",
                  "分发点 %s：%s %s" % (tunnel.get("NAME") or tunnel_id, tunnel_type_txt,
                                       tunnel.get("IP") or "--"),
                  critical=True)

    if not agents_available:
        add_check("agents_selected", "agent", "采集器范围", "unknown",
                  "无法读取采集器列表：" + (resource_errors.get("vtaps") or "无返回"),
                  "检查 DeepFlow 采集器 API 是否可用", critical=True)
        add_check("agent_restart", "agent", "采集器重启", "unknown", "采集器列表不可用，无法判断重启", critical=True)
    elif selected_total == 0 and resource_agent_scope:
        if source_pods_ready and source_pods_count == 0:
            add_check("agents_selected", "agent", "采集器范围", "warn",
                      "采集点工作负载下没有运行中的 POD，无法定位采集器",
                      "确认工作负载是否已缩容到 0 / POD 是否被删除，或等待资源同步", critical=True)
        elif resource_view.get("unknown_agent"):
            add_check("agents_selected", "agent", "采集器范围", "bad",
                      "采集点 POD 所在采集器未在采集器清单中找到：%s" % "、".join(resource_view["unknown_agent"][:4]),
                      "检查容器节点上的采集器是否已注册 / 失联，确认 POD 的 VTAP 关联", critical=True)
        else:
            add_check("agents_selected", "agent", "采集器范围", "bad",
                      "采集点 POD 所在采集器不在策略采集器范围（范围：%s）" % sel_reason,
                      "检查策略的采集器 / 采集器组选择，或确认 POD 所在容器节点是否有采集器", critical=True)
        add_check("agent_restart", "agent", "采集器重启", "unknown", "没有可检查的采集器", critical=True)
    elif selected_total == 0:
        add_check("agents_selected", "agent", "采集器范围", "bad",
                  "策略范围内没有采集器（范围：%s，团队 %s）" % (sel_reason, p.get("TEAM_ID")),
                  "检查策略的采集器 / 采集器组选择与团队", critical=True)
        add_check("agent_restart", "agent", "采集器重启", "unknown", "没有选中采集器", critical=True)
    elif not selected:
        add_check("agents_selected", "agent", "采集器范围", "bad",
                  "策略引用的采集器都不存在：%s" % "、".join(missing_ids[:8]),
                  "重新选择采集器并保存策略", critical=True)
        add_check("agent_restart", "agent", "采集器重启", "unknown", "没有选中采集器", critical=True)
    else:
        bad_agents = [x for x in agents_out if x.get("found") and x.get("state") != "ok"]
        if bad_agents or missing_ids:
            names = ["、".join(x["name"] + "（" + x["state_label"] + "）" for x in bad_agents[:4])]
            if missing_ids:
                names.append("不存在的采集器 ID：" + "、".join(missing_ids[:4]))
            add_check("agents_selected", "agent", "采集器范围", "warn" if agg["online"] else "bad",
                      "选中 %d 个采集器，%d 个在线 / %d 个不可用：%s" % (
                          selected_total, agg["online"], agg["offline"],
                          "；".join(x for x in names if x)),
                      "检查失联 / 禁用 / 未注册采集器：服务是否运行、能否连控制器与数据节点", critical=True)
        else:
            add_check("agents_selected", "agent", "采集器范围", "ok",
                      "选中 %d 个采集器，全部运行中（范围：%s）" % (selected_total, sel_reason),
                      critical=True)
        if agg["restarted"]:
            add_check("agent_restart", "agent", "采集器重启", "warn",
                      "窗口内有 %d 个采集器重启：%s" % (
                          agg["restarted"], "、".join(x["name"] + "（" + x["boot_at"] + "）"
                                                     for x in [y for y in agents_out if y.get("restarted")][:4])),
                      "确认重启原因（升级 / OOM / 节点重启）；重启期间该采集器不会分发流量。")
        else:
            add_check("agent_restart", "agent", "采集器重启", "ok", "窗口内未发现选中采集器重启")

    disp_rows_for_scope = [h for h in selected_names if h in disp]
    if metrics.get("dispatcher") is None:
        add_check("collector_drops", "agent", "采集器丢包", "unknown",
                  "采集器丢包指标未取到：" + (metric_errors.get("dispatcher") or "无返回"),
                  "确认 DeepFlow 已采集 agent dispatcher 指标")
    elif selected and not disp_rows_for_scope:
        add_check("collector_drops", "agent", "采集器丢包", "unknown",
                  "选中采集器未上报采集丢包指标",
                  "确认采集器监控上报正常")
    elif agg["kernel_drops"] > 0:
        hosts = [h for h in selected_names if (mval(disp, h, "drops") or 0) > 0]
        add_check("collector_drops", "agent", "采集器丢包", "bad",
                  "采集器内核丢包 %s 包（%s）" % (_npb_fmt_int(agg["kernel_drops"]), "、".join(hosts[:4])),
                  "检查采集器抓包内核丢包：网卡 / 内核参数 / 主机负载；必要时调整抓包方式或扩容")
    else:
        add_check("collector_drops", "agent", "采集器丢包", "ok",
                  "选中采集器内核丢包 0")

    if not business_where:
        add_check("business_traffic", "traffic", "业务流量匹配", "unknown",
                  "策略采集点条件无法映射为资源分析查询（当前支持工作负载 / POD / 命名空间 / 集群 / 云主机 / IP + 协议 / 目的端口）",
                  "按策略过滤条件在 DeepFlow「网络观测 → 资源分析」中人工确认业务流量", critical=True)
    elif biz_rows is None:
        add_check("business_traffic", "traffic", "业务流量匹配", "unknown",
                  "业务流量查询未取到：" + (metric_errors.get("business") or "无返回"),
                  "确认 flow_metrics.network 查询可用；或按策略过滤条件在「网络观测 → 资源分析」中人工确认", critical=True)
    elif biz_pkt > 0:
        add_check("business_traffic", "traffic", "业务流量匹配", "ok",
                  "按采集点过滤条件查询到业务流量 %s 包 / %s（flow_metrics.network）" % (
                      _npb_fmt_int(biz_pkt), _npb_fmt_bytes(biz_byt)),
                  critical=True)
    elif biz_prev_pkt > 0:
        add_check("business_traffic", "traffic", "业务流量匹配", "warn",
                  "本窗口业务流量查询为 0，上期 %s 包" % _npb_fmt_int(biz_prev_pkt),
                  "确认业务是否无流量，并按策略过滤条件在「网络观测 → 资源分析」中核对", critical=True)
    else:
        add_check("business_traffic", "traffic", "业务流量匹配", "unknown",
                  "本窗口与上期业务流量查询均为 0，可能是业务无流量或查询条件未命中",
                  "按策略过滤条件在 DeepFlow「网络观测 → 资源分析」中确认业务流量", critical=True)

    if traffic_rows is None:
        add_check("traffic_match", "traffic", "策略匹配流量", "unknown",
                  "策略匹配流量指标未取到：" + (metric_errors.get("traffic") or "无返回"),
                  "确认 DeepFlow 已采集 flow_metrics.traffic_policy", critical=True)
    elif cur_pkt > 0:
        add_check("traffic_match", "traffic", "策略匹配流量", "ok",
                  "本窗口匹配 %s 包 / %s" % (_npb_fmt_int(cur_pkt), _npb_fmt_bytes(cur_byt)),
                  critical=True)
    elif prev_pkt > 0:
        add_check("traffic_match", "traffic", "策略匹配流量", "warn",
                  "本窗口匹配 0 包，上期 %s 包；可能是业务本身无流量，也可能是过滤规则未命中 / 资源未同步" % _npb_fmt_int(prev_pkt),
                  "先确认业务真实流量，再检查过滤规则、POD / VM 资源同步", critical=True)
    else:
        add_check("traffic_match", "traffic", "策略匹配流量", "unknown",
                  "本窗口与上期均无策略匹配流量，无法验证后续链路",
                  "确认业务是否有流量、策略过滤是否正确", critical=True)

    if need_resources:
        if not resource_view["available"]:
            add_check("filter_resources", "filter", "策略过滤", "unknown",
                      "过滤资源清单未取到（%s）" % "、".join(res_unavailable),
                      "确认 DeepFlow 资源 API 可用")
        elif resource_view["issues"]:
            add_check("filter_resources", "filter", "策略过滤", "bad",
                      "；".join(resource_view["issues"][:3]),
                      "核对过滤引用的资源是否存在；配置了工作负载时必须能看到实际 POD，且 POD 有 IP / MAC、关联采集器")
        else:
            extra = "目标 POD %d 个" % resource_view["target_pods"] if resource_view["target_pods"] else "引用资源已解析"
            add_check("filter_resources", "filter", "策略过滤", "ok",
                      "过滤资源未发现异常（%s）" % extra)

        if not resource_view["domain_errors"] and not resource_view["domain_unavailable"]:
            add_check("cloud_sync", "filter", "云平台同步", "ok", "关联云平台未发现影响本策略的同步异常")
        elif resource_view["domain_errors"]:
            add_check("cloud_sync", "filter", "云平台同步", "warn",
                      "；".join("%s：%s" % (d["name"], (d["error"] or ("STATE=%s" % d["state"]))[:160])
                               for d in resource_view["domain_errors"][:2]),
                      "处理关联云平台的同步错误，确认资源变更已同步到 DeepFlow")
        elif resource_view["domain_unavailable"]:
            add_check("cloud_sync", "filter", "云平台同步", "unknown",
                      "云平台同步状态未取到", "确认 DeepFlow 云平台 API 可用")

    if container_refs:
        if metrics.get("reswatch") is None:
            add_check("agent_resource_watch", "agent", "采集器资源同步（辅助）", "unknown",
                      "采集器资源监听指标未取到：" + (metric_errors.get("reswatch") or "无返回"),
                      "确认 DeepFlow 已采集 agent resource_watcher 指标")
        elif agg["reswatch_err"] > 0:
            hosts = [x["name"] for x in agents_out if (x.get("resource_list_errors") or 0) > 0]
            add_check("agent_resource_watch", "agent", "采集器资源同步（辅助）", "warn",
                      "采集器 K8s 资源监听 list 失败 %s 次（%s）" % (
                          _npb_fmt_int(agg["reswatch_err"]), "、".join(hosts[:4])),
                      "检查采集器与 K8s API 的连通性 / 权限 / 资源数量，确认 POD 变更能同步")
        elif not any(x["found"] and x.get("host") in rwmap for x in agents_out):
            add_check("agent_resource_watch", "agent", "采集器资源同步（辅助）", "unknown",
                      "最近 24h 未上报资源监听指标（辅助指标，不参与采集器节点状态判定；采集器在线状态与该项是否有数据不是同一回事）",
                      "该指标上报较稀疏；如需确认资源同步，可在采集器监控中查看 K8s 资源监听或等待下一次上报")
        else:
            add_check("agent_resource_watch", "agent", "采集器资源同步（辅助）", "ok",
                      "采集器资源监听未见 list 失败（回看最近 24h；该指标上报较稀疏）")

    sender_has_scope = any(x["name"] in sender for x in agents_out if x.get("found"))
    if metrics.get("sender") is None:
        add_check("npb_sender", "sender", "分发发送", "unknown",
                  "分发发送指标未取到：" + (metric_errors.get("sender") or "无返回"),
                  "确认 DeepFlow 已采集 agent npb_packet_sender 指标", critical=True)
    elif cur_pkt > 0 and agg["tx"] == 0 and sender_has_scope:
        add_check("npb_sender", "sender", "分发发送", "bad",
                  "策略匹配 %s 包，但选中采集器分发发送 0 包" % _npb_fmt_int(cur_pkt),
                  "检查该策略是否已下发到采集器、采集器 NPB 是否启用、分发点配置是否生效", critical=True)
    elif agg["tx"] > 0:
        extra = ""
        if agg["tx_dropped"] > 0:
            extra = "；采集器上报本机发送失败计数 %s（UDP 无端到端确认，不能据此判断网络丢包）" % _npb_fmt_int(agg["tx_dropped"])
        add_check("npb_sender", "sender", "分发发送", "ok",
                  "选中采集器分发发送 %s 包 / %s%s" % (
                      _npb_fmt_int(agg["tx"]), _npb_fmt_bytes(agg["tx_bytes"]), extra),
                  critical=True)
    else:
        add_check("npb_sender", "sender", "分发发送", "unknown",
                  "窗口内无分发发送数据", "本窗口没有匹配流量时无法验证分发发送", critical=True)

    q_selected = [h for h in selected_names if h in qmap]
    q_pct_selected = any(mval(bw, h, "queue_pct") is not None for h in selected_names)
    if metrics.get("queue") is None and metrics.get("bandwidth") is None:
        add_check("npb_queue", "sender", "分发队列", "unknown",
                  "分发队列指标未取到", "确认 DeepFlow 已采集 agent_queue / npb_bandwidth_watcher 指标")
    elif agg["queue_ow"] > 0:
        add_check("npb_queue", "sender", "分发队列", "bad",
                  "分发给分发器的队列覆盖 %s 包" % _npb_fmt_int(agg["queue_ow"]),
                  "队列已满导致覆盖：检查发送速率、UDP 发送队列与网络带宽；必要时调整 npb-port 或扩容")
    elif agg["max_queue"] >= _NPB_QUEUE_BAD:
        add_check("npb_queue", "sender", "分发队列", "bad",
                  "分发队列使用率最高 %.0f%%" % agg["max_queue"],
                  "分发队列已满：检查 UDP 发送队列、系统负载与网络带宽")
    elif agg["max_queue"] >= _NPB_QUEUE_WARN:
        add_check("npb_queue", "sender", "分发队列", "warn",
                  "分发队列使用率最高 %.0f%%" % agg["max_queue"],
                  "分发队列接近拥塞，关注发送速率与系统负载")
    elif q_selected or q_pct_selected:
        add_check("npb_queue", "sender", "分发队列", "ok", "分发队列未见覆盖 / 拥塞")
    else:
        add_check("npb_queue", "sender", "分发队列", "unknown", "选中采集器未上报分发队列指标")

    load_selected = any(h in sysload for h in selected_names)
    if metrics.get("system") is None:
        add_check("npb_load", "sender", "系统负载", "unknown",
                  "系统负载指标未取到：" + (metric_errors.get("system") or "无返回"),
                  "确认 DeepFlow 已采集 agent_system 指标")
    elif not load_selected:
        add_check("npb_load", "sender", "系统负载", "unknown", "选中采集器未上报系统负载")
    elif agg["load_high"] > 0:
        lh = next((x for x in agents_out if x.get("name") == agg["load_host"]), None)
        add_check("npb_load", "sender", "系统负载", "warn",
                  "系统负载超过 CPU 核数 70%%：最高 %s（load1 %s / %s 核，%.0f%%）" % (
                      agg["load_host"] or "-",
                      ("%.2f" % lh["load1"]) if lh and lh.get("load1") is not None else "--",
                      (lh or {}).get("cpu_cores") or "?",
                      (agg["max_load_ratio"] or 0) * 100),
                  "系统负载大于 CPU 核数 70% 可能导致采集器丢包或分发发送队列异常；降低负载、拆分策略或扩容")
    else:
        add_check("npb_load", "sender", "系统负载", "ok",
                  "系统负载最高 %.0f%%（阈值 70%%）" % ((agg["max_load_ratio"] or 0) * 100))

    fuse_selected = any(h in bw for h in selected_names)
    if metrics.get("bandwidth") is None:
        add_check("npb_fuse", "sender", "分发熔断", "unknown",
                  "分发熔断指标未取到：" + (metric_errors.get("bandwidth") or "无返回"),
                  "确认 DeepFlow 已采集 npb_bandwidth_watcher 指标")
    elif not fuse_selected:
        add_check("npb_fuse", "sender", "分发熔断", "unknown", "选中采集器未上报分发熔断指标")
    elif agg["fuse"] > 0:
        add_check("npb_fuse", "sender", "分发熔断", "bad",
                  "窗口内分发熔断 %s 次" % _npb_fmt_int(agg["fuse"]),
                  "分发因带宽 / 队列 / 资源限制触发熔断；检查 npb_bandwidth_watcher 与系统负载")
    else:
        add_check("npb_fuse", "sender", "分发熔断", "ok", "窗口内未触发分发熔断")

    add_check("receiver", "receiver", "消费方接收端", "manual",
              "DeepFlow 只观测到采集器发送侧；分发点之后的网络与消费方是否收到不在平台可观测范围",
              "在消费方侧核对接收计数 / 抓包；若采集器已发送，重点排查分发点之后链路")

    if traffic_no_agent:
        # 第 2 步没有匹配到业务流量时，不把团队全部采集器 / 分发发送当成该策略的检查对象。
        checks = [c for c in checks if c.get("stage") not in ("agent", "sender")]
        add_check("agent_no_data", "agent", "采集器采集", "unknown",
                  traffic_no_agent_reason + "；采集器阶段不按团队全部采集器判定",
                  "先确认策略过滤条件是否能匹配到业务流量；有流量后会自动按流量中匹配到的采集器检查",
                  critical=True)
        add_check("sender_no_data", "sender", "分发发送", "unknown",
                  "业务流量未匹配到采集器，无法验证分发发送",
                  "先确认策略过滤条件是否能匹配到业务流量；有流量后再检查采集器分发发送",
                  critical=True)

    # ---- 结论
    stage_rank = {"filter": 0, "traffic": 1, "agent": 2, "sender": 3, "tunnel": 4, "receiver": 5}
    checks.sort(key=lambda c: stage_rank.get(c.get("stage"), 9))
    counts = Counter(c["status"] for c in checks)
    bad = [c for c in checks if c["status"] == "bad"]
    warn = [c for c in checks if c["status"] == "warn"]
    crit_unknown = [c for c in checks if c["status"] == "unknown" and c["key"] in critical_keys]
    other_unknown = [c for c in checks if c["status"] == "unknown" and c["key"] not in critical_keys]
    if bad:
        level = "bad"
        text = "发现 %d 项异常：%s。" % (len(bad), "、".join(c["title"] for c in bad[:4]))
        if warn:
            text += "另有 %d 项风险。" % len(warn)
    elif warn:
        level = "warn"
        text = "未发现已确认的丢包，但有 %d 项风险：%s。" % (len(warn), "、".join(c["title"] for c in warn[:4]))
    elif crit_unknown:
        level = "unknown"
        text = "核心链路数据不足，无法确认：%s。" % "、".join(c["title"] for c in crit_unknown[:4])
    elif other_unknown:
        level = "ok"
        text = "DeepFlow 侧主要链路未发现异常；部分辅助指标未取到（%s）。" % "、".join(
            c["title"] for c in other_unknown[:3])
    else:
        level = "ok"
        text = "DeepFlow 侧分发链路未发现异常；消费方接收端仍需在消费方侧确认。"
    if level in ("bad", "warn") and cur_pkt == 0 and prev_pkt > 0 and traffic_rows is not None:
        text += " 注意：本窗口策略匹配流量为 0，业务侧是否真实无流量需单独确认。"

    actions = []
    seen_actions = set()
    for c in checks:
        if c["status"] in ("bad", "warn", "unknown", "manual") and c.get("action"):
            k = c["action"]
            if k not in seen_actions:
                seen_actions.add(k)
                actions.append({"status": c["status"], "stage": c["stage"],
                                "title": c["title"], "action": c["action"]})

    # ---- 拓扑
    stage_checks = {
        "traffic": ["business_traffic", "traffic_match"],
        "filter": ["policy_enabled", "policy_valid", "policy_distribute", "filter_resources",
                   "cloud_sync"],
        "agent": ["agent_no_data"] if traffic_no_agent else ["agents_selected", "agent_restart", "collector_drops"],
        "sender": ["sender_no_data"] if traffic_no_agent else ["npb_sender", "npb_queue", "npb_load", "npb_fuse"],
        "tunnel": ["tunnel_config"],
        "receiver": ["receiver"],
    }
    check_by_key = {c["key"]: c for c in checks}
    found_ids = {str(x.get("ID")): x for x in selected}
    topo = []

    def add_node(key, title, status, value, sub):
        topo.append({"key": key, "stage": key, "title": title, "status": status,
                     "value": value, "sub": sub})

    st = _npb_worst([check_by_key[k]["status"] for k in stage_checks["traffic"] if k in check_by_key])
    if business_where and biz_rows is not None:
        add_node("traffic", "业务流量", st, "业务流量 %s 包" % _npb_fmt_int(biz_pkt),
                 "策略匹配 %s 包" % _npb_fmt_int(cur_pkt))
    elif cur_pkt > 0:
        add_node("traffic", "业务流量", st, "策略匹配 %s 包" % _npb_fmt_int(cur_pkt),
                 "业务流量查询不可用")
    else:
        add_node("traffic", "业务流量", st, "窗口内无流量",
                 "策略匹配 0 包 · 业务流量查询不可用")

    st = _npb_worst([check_by_key[k]["status"] for k in stage_checks["filter"] if k in check_by_key])
    if state != 1:
        fval = "策略已禁用"
    elif valid != 1:
        fval = "策略配置无效"
    elif dist != 1:
        fval = "策略动作：丢弃"
    else:
        fval = "已启用 · 分发"
    fsub = _npb_source_summary(p, refs, maps)
    add_node("filter", "策略过滤", st, fval, fsub)

    st = _npb_worst([check_by_key[k]["status"] for k in stage_checks["agent"] if k in check_by_key])
    if traffic_no_agent:
        add_node("agent", "采集器采集", st, "无匹配采集器",
                 "业务流量查询不可用" if "查询" in traffic_no_agent_reason else "业务流量为 0")
    else:
        add_node("agent", "采集器采集", st,
                 "在线 %d / %d" % (agg["online"], selected_total),
                 "重启 %d · 内核丢包 %s" % (agg["restarted"], _npb_fmt_int(agg["kernel_drops"])))

    st = _npb_worst([check_by_key[k]["status"] for k in stage_checks["sender"] if k in check_by_key])
    if traffic_no_agent:
        add_node("sender", "分发发送", st, "无法验证", "未定位到采集器")
    else:
        if agg["load_high"] and not (agg["tx_dropped"] or agg["queue_ow"] or agg["fuse"]):
            sender_sub = "高负载 %d 台" % agg["load_high"]
        else:
            sender_sub = "本机失败 %s · 覆盖 %s · 熔断 %s" % (
                _npb_fmt_int(agg["tx_dropped"]), _npb_fmt_int(agg["queue_ow"]),
                _npb_fmt_int(agg["fuse"]))
        add_node("sender", "分发发送", st,
                 ("发送 %s 包" % _npb_fmt_int(agg["tx"])) if agg["tx"] > 0 else "分发发送 0 包",
                 sender_sub)

    st = _npb_worst([check_by_key[k]["status"] for k in stage_checks["tunnel"] if k in check_by_key])
    if tunnel:
        add_node("tunnel", "分发点", st, str(tunnel.get("NAME") or ("#" + tunnel_id)),
                 "%s → %s" % (tunnel_type_txt, tunnel.get("IP") or "--"))
    else:
        add_node("tunnel", "分发点", st, "未找到分发点", "策略引用的分发点 #%s 不存在" % tunnel_id)

    add_node("receiver", "消费方接收", "manual", "平台不可见", "请在消费方侧核对接收计数 / 抓包")
    topo.sort(key=lambda n: stage_rank.get(n.get("key"), 9))

    notes = [
        "策略匹配指标来自 flow_metrics.traffic_policy，表示「匹配到该策略的流量」，不是消费方实际收到的流量。",
        "业务流量匹配按策略采集点资源条件在 flow_metrics.network 上查询（方向 / 源端口等无法映射的条件不纳入），请在 DeepFlow「网络观测 → 资源分析」中按策略条件人工复核。",
        "分发发送量 / 本机发送失败计数、队列、系统负载来自采集器 agent 指标；UDP 没有端到端确认，平台不能确认分发后的网络丢包；消费方接收端及分发点之后的网络不在 DeepFlow 可观测范围。",
        "采集器日志内容无法通过本页面读取；当队列覆盖 > 0 或采集器上报本机发送失败计数时，请登录采集器查看 UDP 发送队列相关日志。UDP 没有端到端确认，平台不能确认分发后的网络丢包。",
        "资源同步检查覆盖过滤引用的 POD 组 / POD / 容器服务 / 命名空间 / 集群与云平台同步；策略过滤要求工作负载下有实际 POD 且 POD 有 IP / MAC（HostNetwork 也按缺失标示，需人工确认是否可忽略）。",
        "采集点为工作负载 / POD / 命名空间 / 集群时，采集器范围由采集点 POD 所在的容器节点反查；策略的「全部采集器」不会直接展开成整个团队。",
    ]
    if business_where:
        notes.append("业务流量查询条件（flow_metrics.network）：" + business_where)
    if business_query_note:
        notes.append(business_query_note)
    if traffic_no_agent:
        notes.append("该策略未配置可反查的采集点资源（如按 IP 过滤），采集器只从业务流量里的 agent 推导；业务流量未匹配到采集器时，采集器采集 / 分发发送阶段标为无法检查，不按团队全部采集器判定。")
    if errors:
        notes.extend(errors)
    if metric_errors:
        notes.append("部分指标查询失败：" + "、".join(sorted(metric_errors.keys())))
    if resource_errors:
        notes.append("部分资源查询失败：" + "、".join(sorted(resource_errors.keys())))

    return {
        "env": {"id": env.get("id"), "name": env.get("name") or env.get("id")},
        "window": {"minutes": minutes, "start": start, "end": end,
                   "prev_start": prev_start, "prev_end": prev_end, "interval": interval},
        "policy": {
            "id": p.get("ID"), "name": p.get("NAME"), "state": p.get("STATE"),
            "state_text": "启用" if state == 1 else "禁用",
            "valid": p.get("VALID"), "valid_text": "有效" if valid == 1 else "无效",
            "invalid_description": p.get("INVALID_DESCRIPTION"),
            "distribute": p.get("DISTRIBUTE"),
            "distribute_text": "分发" if dist == 1 else "丢弃",
            "direction": p.get("DIRECTION"), "vni": p.get("VNI"),
            "team_id": p.get("TEAM_ID"), "updated_at": p.get("UPDATED_AT"),
            "tunnel_id": p.get("NPB_TUNNEL_ID"),
            "tunnel": ({"id": tunnel.get("ID"), "name": tunnel.get("NAME"),
                        "ip": tunnel.get("IP"), "type": tunnel.get("TYPE"),
                        "type_text": tunnel_type_txt} if tunnel else None),
            "agent_scope": sel_reason, "agent_selected": selected_total,
            "agent_online": agg["online"],
        },
        "filter_lines": filter_lines,
        "summary": {
            "level": level, "text": text,
            "counts": {k: counts.get(k, 0) for k in ("bad", "warn", "unknown", "manual", "ok")},
            "actions": actions,
        },
        "topology": topo,
        "checks": checks,
        "agents": agents_out[:_NPB_AGENT_LIMIT],
        "agent_total": agent_total,
        "agent_truncated": agent_truncated,
        "resources": resource_view,
        "metrics": {
            "matched_packets": cur_pkt, "matched_bytes": cur_byt,
            "prev_packets": prev_pkt, "prev_bytes": prev_byt,
            "business_packets": biz_pkt, "business_bytes": biz_byt,
            "business_prev_packets": biz_prev_pkt, "business_prev_bytes": biz_prev_byt,
            "business_where": business_where,
            "traffic_no_agent": traffic_no_agent,
            "traffic_no_agent_reason": traffic_no_agent_reason,
            "traffic_agent_names": traffic_agent_names,
            "npb_tx": agg["tx"], "npb_tx_bytes": agg["tx_bytes"],
            "tx_dropped": agg["tx_dropped"], "kernel_drops": agg["kernel_drops"],
            "queue_overwritten": agg["queue_ow"], "fuse_count": agg["fuse"],
            "load_high_agents": agg["load_high"],
        },
        "errors": errors,
        "metric_errors": metric_errors,
        "resource_errors": resource_errors,
        "notes": notes,
    }


def build_npb_policy_list(env):
    """分发链路诊断页面的策略下拉：只返回策略元数据，不返回任何采集器 / 环境凭据。"""
    try:
        policies = _npb_data(env, "/api/talker/v1/deepflow/npb-policies/") or []
    except Exception as e:
        raise ApiError("读取 DeepFlow 流量分发策略失败：" + str(e))
    tunnels = None
    try:
        tunnels = _npb_data(env, "/api/talker/v1/deepflow/npb-tunnels/") or []
    except Exception:
        tunnels = None
    tmap = {str(x.get("ID")): x for x in (tunnels or []) if isinstance(x, dict)}
    out = []
    for p in policies:
        if not isinstance(p, dict):
            continue
        t = tmap.get(str(p.get("NPB_TUNNEL_ID")))
        out.append({
            "id": p.get("ID"), "name": p.get("NAME"),
            "state": p.get("STATE"), "enabled": _npb_int(p.get("STATE")) == 1,
            "valid": p.get("VALID"), "distribute": p.get("DISTRIBUTE"),
            "tunnel_id": p.get("NPB_TUNNEL_ID"),
            "tunnel_name": (t or {}).get("NAME") or "",
            "tunnel_ip": (t or {}).get("IP") or "",
            "updated_at": p.get("UPDATED_AT") or "",
        })
    out.sort(key=lambda x: (0 if x.get("enabled") else 1, str(x.get("name") or "")))
    return {
        "env": {"id": env.get("id"), "name": env.get("name") or env.get("id")},
        "policies": out,
        "tunnel_error": "无法读取分发点列表" if tunnels is None else "",
    }

def _env_join(items, limit=3):
    items = [x for x in (items or []) if x]
    if len(items) <= limit:
        return "；".join(items)
    return "；".join(items[:limit]) + "；另有 %d 项" % (len(items) - limit)


def _env_num(v):
    try:
        f = float(v)
    except Exception:
        return str(v)
    if abs(f - round(f)) < 1e-9:
        return f"{int(round(f)):,}"
    return f"{f:,.2f}"


def _env_parse_day(s):
    try:
        return time.mktime(time.strptime(str(s)[:10], "%Y-%m-%d"))
    except Exception:
        return None


def _env_days_until(date_str):
    try:
        t = time.mktime(time.strptime(str(date_str)[:10], "%Y-%m-%d"))
        today = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
        return int(round((t - today) / 86400.0))
    except Exception:
        return None


def _env_date_after(base, days):
    try:
        t = time.mktime(time.strptime(str(base)[:10], "%Y-%m-%d"))
        return time.strftime("%Y-%m-%d", time.localtime(t + int(days) * 86400))
    except Exception:
        return ""


def _build_env_inspection(servers, agents, alerts, controllers, analyzers, vtaps,
                          domains, clusters, nodes, pods_exc, licinfo, liccheck,
                          agent_health=None, maintenance=None, include_checks=True):
    """按客户巡检报告的「类型 / 检查项 / 状态 / 异常描述 / 异常处理」组织环境巡检。

    只对 DeepFlow 实际能提供的数据自动判定；平台不采集、未接入或接口失败的项必须
    显式标为需人工确认 / 无法检查 / 不适用，不能默认当成正常。
    """
    checks = []

    def add(kind, name, state, detail, action="", method="api"):
        if not include_checks:
            return
        checks.append({"kind": kind, "name": name, "state": state,
                       "detail": detail, "action": action,
                       "method": method})

    def data_of(res):
        try:
            j, err = res
        except Exception:
            return None, "接口返回格式异常"
        if err:
            return None, err
        if isinstance(j, dict):
            return j.get("DATA"), None
        return j, None

    def rows_of(res):
        d, err = data_of(res)
        if err:
            return [], err
        if not isinstance(d, list):
            return [], "DeepFlow 返回的数据不是数组"
        return [r for r in d if isinstance(r, dict) and not r.get("DELETED_AT")], None

    cl_rows, cl_err = rows_of(clusters)
    nd_rows, nd_err = rows_of(nodes)
    pd_rows, pd_err = rows_of(pods_exc)
    ctl_rows, ctl_err = rows_of(controllers)
    ana_rows, ana_err = rows_of(analyzers)
    vt_rows, vt_err = rows_of(vtaps)
    dom_rows, dom_err = rows_of(domains)

    li_d, li_err = data_of(licinfo)
    lc_d, lc_err = data_of(liccheck)
    mt_d, mt_err = data_of(maintenance)
    if isinstance(mt_d, dict):
        mt_files = mt_d.get("MAINTENANCE_DATA")
        if not isinstance(mt_files, list):
            mt_files = mt_d.get("DATA") if isinstance(mt_d.get("DATA"), list) else []
    else:
        mt_files = mt_d if isinstance(mt_d, list) else []
    li_d = li_d if isinstance(li_d, dict) else {}
    lc_d = lc_d if isinstance(lc_d, dict) else {}
    ldata = li_d.get("LICENSE_DATA") or lc_d.get("LICENSE_DATA")
    if isinstance(ldata, dict):
        ldata = [ldata]
    if not isinstance(ldata, list):
        ldata = []
    lic_entry = ldata[0] if ldata else {}
    if not isinstance(lic_entry, dict):
        lic_entry = {}
    lic = lic_entry.get("LICENSE") if isinstance(lic_entry.get("LICENSE"), dict) else {}
    lc_flags = {k: v for k, v in lc_d.items()
                if isinstance(k, str) and k.startswith("CHECK_")}

    # ---------------- 系统
    disk_rows = [v for v in servers if v.get("disk_pct") is not None]
    disk_missing = [v for v in servers if v.get("disk_pct") is None]
    disk_bad = sorted([v for v in disk_rows if v["disk_pct"] >= 90],
                      key=lambda v: -v["disk_pct"])
    disk_warn = sorted([v for v in disk_rows if 80 <= v["disk_pct"] < 90],
                       key=lambda v: -v["disk_pct"])
    disk_miss_note = ("；另有 %d 台节点缺少磁盘使用率数据" % len(disk_missing)
                      if disk_missing else "")

    def disk_line(v):
        return "%s（%s）%s %.1f%%" % (
            v.get("host") or "-", v.get("ip") or "-",
            v.get("disk_pct_path") or "/", v.get("disk_pct") or 0)

    if not servers:
        add("系统", "磁盘使用率", "unknown",
            "未获取到服务器磁盘数据（deepflow_server_monitor_disk）。",
            "确认 deepflow_admin 数据源、server 监控上报与查询权限。")
    elif not disk_rows:
        add("系统", "磁盘使用率", "unknown",
            "未采集到 metrics.used_percent 指标（%d 台节点）。" % len(servers),
            "确认 server_monitor_disk 表有上报，且版本包含 used_percent 指标。")
    elif disk_bad:
        detail = "≥90%%：%s" % _env_join([disk_line(v) for v in disk_bad])
        if disk_warn:
            detail += "；80%%~90%%：%s" % _env_join([disk_line(v) for v in disk_warn])
        add("系统", "磁盘使用率", "bad", detail + disk_miss_note + "。",
            "清理 /var/log 或 ClickHouse 数据目录，必要时扩容；优先处理 ≥90% 的挂载点。")
    elif disk_warn:
        add("系统", "磁盘使用率", "warn",
            "≥80%%：%s%s。" % (_env_join([disk_line(v) for v in disk_warn]),
                             disk_miss_note),
            "检查日志与数据目录增长，建议在达到 90% 前处理。")
    elif disk_missing:
        add("系统", "磁盘使用率", "warn",
            "%d 台节点缺少磁盘使用率数据：%s。" % (
                len(disk_missing),
                _env_join([v.get("host") or v.get("ip") or "-" for v in disk_missing])),
            "确认 server_monitor_disk 上报与 tag.path 覆盖；缺少数据时不等于磁盘正常。")
    else:
        top = max(disk_rows, key=lambda v: v["disk_pct"])
        add("系统", "磁盘使用率", "ok",
            "%d 台节点磁盘使用率均低于 80%%，最高 %s。" % (
                len(disk_rows), disk_line(top)))

    load_bad, load_warn, load_miss = [], [], []
    for v in servers:
        ld = v.get("load1")
        if ld is None:
            load_miss.append(v)
            continue
        cores = v.get("cpu_cores")
        lpc = v.get("load_per_core")
        nm = v.get("host") or v.get("ip") or "-"
        if cores and lpc is not None:
            if lpc >= 1.0:
                load_bad.append("%s load1 %.2f（%d 核，%.2f/核）" % (nm, ld, cores, lpc))
            elif lpc >= 0.5:
                load_warn.append("%s load1 %.2f（%d 核，%.2f/核）" % (nm, ld, cores, lpc))
        else:
            if ld >= 8:
                load_bad.append("%s load1 %.2f（未取到核数，按 8 核阈值）" % (nm, ld))
            elif ld >= 4:
                load_warn.append("%s load1 %.2f（未取到核数，按 8 核阈值）" % (nm, ld))

    if not servers:
        add("系统", "系统负载", "unknown",
            "未获取到服务器负载数据。",
            "确认 server_monitor 上报与 deepflow_admin 数据源。")
    elif not any(v.get("load1") is not None for v in servers):
        add("系统", "系统负载", "unknown",
            "未采集到 metrics.load1 指标（%d 台节点）。" % len(servers),
            "确认 server_monitor 与 load1 指标上报。")
    elif load_bad:
        add("系统", "系统负载", "bad", "load/核 ≥1.0：%s。" % _env_join(load_bad),
            "排查高 CPU / IO 进程或大量容器节点；确认 DeepFlow 组件资源配额。")
    elif load_warn:
        add("系统", "系统负载", "warn", "load/核 ≥0.5：%s。" % _env_join(load_warn),
            "观察高负载进程，排查 CPU / IO 瓶颈。")
    elif load_miss:
        add("系统", "系统负载", "warn",
            "%d 台节点缺少 load1：%s。" % (
                len(load_miss),
                _env_join([v.get("host") or v.get("ip") or "-" for v in load_miss])),
            "确认 server_monitor 上报与节点采集范围。")
    else:
        top = max([v for v in servers if v.get("load1") is not None],
                  key=lambda v: (v.get("load_per_core")
                                 if v.get("load_per_core") is not None
                                 else v.get("load1") or 0))
        lpc = top.get("load_per_core")
        add("系统", "系统负载", "ok",
            "最高 %s load1 %.2f%s。" % (
                top.get("host") or top.get("ip") or "-", top.get("load1") or 0,
                ("（%.2f/核）" % lpc) if lpc is not None else ""))

    add("系统", "时间同步", "manual",
        "DeepFlow 内置监控不采集 NTP / 时钟偏移；需在主机侧确认 chrony / ntpd 状态。",
        "在控制器、数据节点、K8s 节点执行 timedatectl / chronyc tracking，确认时间偏差在可接受范围。",
        method="manual")

    if cl_err:
        add("系统", "K8S集群状态", "unknown",
            "无法获取 Kubernetes 集群列表：%s" % cl_err,
            "确认云平台 / Kubernetes 同步与 deepflow-server 资源接口权限。")
    elif not cl_rows:
        add("系统", "K8S集群状态", "na",
            "未接入 Kubernetes 资源（若 DeepFlow 部署在 K8s 上，请检查云平台同步）。",
            "在 DeepFlow 控制台确认 Kubernetes 域已配置并同步。")
    elif nd_err:
        add("系统", "K8S集群状态", "unknown",
            "已同步 %d 个 Kubernetes 集群，但无法获取节点状态：%s" % (
                len(cl_rows), nd_err),
            "确认 v2/pod-nodes 接口与权限。")
    else:
        bad_nd = [r for r in nd_rows if _res_int(r.get("STATE")) == 0]
        other_nd = [r for r in nd_rows if _res_int(r.get("STATE")) not in (0, 1)]
        if bad_nd:
            add("系统", "K8S集群状态", "bad",
                "%d 个集群 / %d 个节点，其中 %d 个节点异常（STATE=0）：%s。" % (
                    len(cl_rows), len(nd_rows), len(bad_nd),
                    _env_join(["%s / %s" % (r.get("POD_CLUSTER_NAME") or "-",
                                            r.get("NAME") or r.get("IP") or "-")
                               for r in bad_nd])),
                "在 K8s 侧检查异常节点与 DeepFlow 采集器状态；确认节点 NotReady / 资源压力。")
        elif other_nd:
            add("系统", "K8S集群状态", "warn",
                "%d 个集群 / %d 个节点，节点状态异常值：%s。" % (
                    len(cl_rows), len(nd_rows),
                    _env_join(["%s（STATE=%s）" % (r.get("NAME") or "-", r.get("STATE"))
                               for r in other_nd])),
                "确认 v2/pod-nodes 的 STATE 语义与节点同步状态。")
        else:
            add("系统", "K8S集群状态", "ok",
                "%d 个集群 / %d 个节点，节点状态均正常（STATE=1）；仅覆盖 DeepFlow 已同步资源。" % (
                    len(cl_rows), len(nd_rows)))

    if cl_err:
        add("系统", "所有POD状态", "unknown",
            "无法获取 Kubernetes 集群列表：%s" % cl_err,
            "确认云平台 / Kubernetes 同步与资源接口权限。")
    elif not cl_rows:
        add("系统", "所有POD状态", "na",
            "未接入 Kubernetes 资源。",
            "在 DeepFlow 控制台确认 Kubernetes 域已配置并同步。")
    elif pd_err:
        add("系统", "所有POD状态", "unknown",
            "无法获取 Pod 状态：%s" % pd_err,
            "确认 v2/pods 接口与 state 过滤参数支持。")
    else:
        bad_pd = [r for r in pd_rows if _res_int(r.get("STATE")) == 0]
        if bad_pd:
            add("系统", "所有POD状态", "bad",
                "异常 Pod %d 个：%s。" % (
                    len(bad_pd),
                    _env_join(["%s / %s / %s" % (
                        r.get("POD_CLUSTER_NAME") or "-",
                        r.get("POD_NAMESPACE_NAME") or "-",
                        r.get("NAME") or "-") for r in bad_pd])),
                "在 K8s 侧查看异常 Pod 的 Event / 日志；确认是否为 DeepFlow 组件 Pod。")
        else:
            total_txt = ("（本次查询返回 %d 个 Pod）" % len(pd_rows)) if pd_rows else ""
            add("系统", "所有POD状态", "ok",
                "未发现 STATE=0（异常）的 Pod%s；仅覆盖 DeepFlow 已同步资源。" % total_txt)

    add("系统", "MySQL数据库备份是否正常", "manual",
        "DeepFlow 内置监控不采集 MySQL 备份任务状态；需确认备份定时任务与最近一次备份文件。",
        "检查 DeepFlow MySQL 备份任务（定时任务 / 脚本）最近执行结果与备份文件可恢复性。",
        method="manual")

    # ---------------- web
    if ctl_err:
        add("web", "控制器状态、监控曲线", "unknown",
            "无法获取控制器列表：%s" % ctl_err,
            "确认 DeepFlow 控制器服务与接口权限。")
    elif not ctl_rows:
        add("web", "控制器状态、监控曲线", "unknown",
            "未查询到控制器节点。",
            "确认控制器服务已启动并完成注册。")
    else:
        cbad = [r for r in ctl_rows if _res_int(r.get("STATE")) == 4]
        cmaint = [r for r in ctl_rows if _res_int(r.get("STATE")) == 5]
        cother = [r for r in ctl_rows
                  if _res_int(r.get("STATE")) not in (2, 4, 5)]

        def cname(r):
            return r.get("NAME") or r.get("IP") or "-"

        if cbad:
            add("web", "控制器状态、监控曲线", "bad",
                "%d 台控制器中 %d 台异常（STATE=4）：%s。" % (
                    len(ctl_rows), len(cbad),
                    _env_join(["%s（STATE=4）" % cname(r) for r in cbad])),
                "在 DeepFlow 控制台查看控制器状态与日志；确认控制器进程、数据库连接与心跳。")
        elif cmaint:
            add("web", "控制器状态、监控曲线", "warn",
                "%d 台控制器中 %d 台维护中（STATE=5）：%s。" % (
                    len(ctl_rows), len(cmaint),
                    _env_join(["%s（STATE=5）" % cname(r) for r in cmaint])),
                "确认维护窗口与预期；维护完成后复检。")
        elif cother:
            add("web", "控制器状态、监控曲线", "warn",
                "%d 台控制器状态未知：%s。" % (
                    len(cother),
                    _env_join(["%s（STATE=%s）" % (cname(r), r.get("STATE"))
                               for r in cother])),
                "确认控制器状态接口返回。")
        else:
            majors = sum(1 for r in ctl_rows if _res_int(r.get("NODE_TYPE")) == 1)
            minors = sum(1 for r in ctl_rows if _res_int(r.get("NODE_TYPE")) == 2)
            role_txt = ("（主 %d / 从 %d）" % (majors, minors)) if (majors or minors) else ""
            add("web", "控制器状态、监控曲线", "ok",
                "%d 台控制器状态正常（STATE=2）%s。状态来自控制器接口；本页 server_monitor 监控为 server 进程指标，未展示控制器监控曲线。" % (
                    len(ctl_rows), role_txt))

    if ana_err:
        add("web", "数据节点状态、监控曲线", "unknown",
            "无法获取数据节点列表：%s" % ana_err,
            "确认 DeepFlow 控制器服务与接口权限。")
    elif not ana_rows:
        add("web", "数据节点状态、监控曲线", "unknown",
            "未查询到数据节点。",
            "确认数据节点已注册到控制器。")
    else:
        abad = [r for r in ana_rows if _res_int(r.get("STATE")) == 4]
        amaint = [r for r in ana_rows if _res_int(r.get("STATE")) == 5]
        aother = [r for r in ana_rows
                  if _res_int(r.get("STATE")) not in (2, 4, 5)]

        def aname(r):
            return r.get("NAME") or r.get("IP") or "-"

        mon_by = {}
        for v in servers:
            for k in (v.get("ip"), v.get("host")):
                if k:
                    mon_by[str(k)] = v
        covered = []
        for r in ana_rows:
            hit = None
            for k in (r.get("IP"), r.get("POD_IP"), r.get("NAT_IP"), r.get("NAME")):
                if k and str(k) in mon_by:
                    hit = mon_by[str(k)]
                    break
            if hit is not None:
                covered.append((r, hit))
        cov_txt = "监控覆盖 %d / %d 台" % (len(covered), len(ana_rows))
        if covered:
            top = max(covered, key=lambda p: p[1].get("cpu")
                      if p[1].get("cpu") is not None else -1)
            cov_txt += "；进程 CPU 最高 %.1f%%（%s）" % (
                top[1].get("cpu") or 0,
                top[1].get("host") or top[1].get("ip") or "-")

        if abad:
            add("web", "数据节点状态、监控曲线", "bad",
                "%d 台数据节点中 %d 台异常（STATE=4）：%s；%s。" % (
                    len(ana_rows), len(abad),
                    _env_join(["%s（STATE=4）" % aname(r) for r in abad]),
                    cov_txt),
                "在 DeepFlow 控制台查看数据节点状态与日志；确认进程、磁盘 / 网络与最近心跳。")
        elif amaint:
            add("web", "数据节点状态、监控曲线", "warn",
                "%d 台数据节点中 %d 台维护中（STATE=5）：%s；%s。" % (
                    len(ana_rows), len(amaint),
                    _env_join(["%s（STATE=5）" % aname(r) for r in amaint]),
                    cov_txt),
                "确认维护窗口与预期；维护完成后复检。")
        elif aother:
            add("web", "数据节点状态、监控曲线", "warn",
                "%d 台数据节点状态未知：%s；%s。" % (
                    len(aother),
                    _env_join(["%s（STATE=%s）" % (aname(r), r.get("STATE"))
                               for r in aother]),
                    cov_txt),
                "确认数据节点状态接口返回。")
        elif not covered:
            add("web", "数据节点状态、监控曲线", "warn",
                "%d 台数据节点状态正常（STATE=2），但未匹配到 deepflow_server_monitor 监控数据；%s。" % (
                    len(ana_rows), cov_txt),
                "确认 server_monitor 上报的 tag.host / host_ip 是否与数据节点 IP / 主机名一致。")
        else:
            add("web", "数据节点状态、监控曲线", "ok",
                "%d 台数据节点状态正常（STATE=2）；%s。" % (
                    len(ana_rows), cov_txt))

    if vt_err:
        add("web", "采集器状态、监控曲线", "unknown",
            "无法获取采集器列表：%s" % vt_err,
            "确认 v1/vtaps 接口与权限。")
    elif not vt_rows:
        add("web", "采集器状态、监控曲线", "unknown",
            "未查询到采集器。",
            "确认采集器已注册到控制器。")
    else:
        st = Counter()
        for r in vt_rows:
            st[_res_agent_state(r.get("STATE"))[1]] += 1
        lost = [r for r in vt_rows
                if _res_agent_state(r.get("STATE"))[1] == "lost"]
        pending = [r for r in vt_rows
                   if _res_agent_state(r.get("STATE"))[1] == "pending"]
        unknown_st = [r for r in vt_rows
                      if _res_agent_state(r.get("STATE"))[1] == "unknown"]
        detail = "共 %d 个采集器：运行 %d / 失联 %d / 禁用 %d / 未注册 %d；agent_monitor 监控上报 %d 个。" % (
            len(vt_rows), st.get("running", 0), st.get("lost", 0),
            st.get("disabled", 0), st.get("pending", 0), len(agents))
        if lost:
            add("web", "采集器状态、监控曲线", "bad",
                detail + " 失联：%s。" % _env_join([
                    r.get("NAME") or r.get("CTRL_IP") or "-" for r in lost]),
                "在 资源资产清单 → 采集器 查看失联清单；确认采集器进程、网络与控制器注册状态。")
        elif pending:
            add("web", "采集器状态、监控曲线", "warn",
                detail + " 未注册：%s。" % _env_join([
                    r.get("NAME") or r.get("CTRL_IP") or "-" for r in pending]),
                "确认采集器注册流程与控制器连接。")
        elif unknown_st:
            add("web", "采集器状态、监控曲线", "warn",
                detail + " 状态未知：%s。" % _env_join([
                    r.get("NAME") or r.get("CTRL_IP") or "-" for r in unknown_st]),
                "确认采集器状态接口返回。")
        elif st.get("running", 0) == 0:
            add("web", "采集器状态、监控曲线", "warn",
                detail, "确认采集器是否全部被禁用或尚未运行。")
        else:
            add("web", "采集器状态、监控曲线", "ok", detail)

    cloud = {"available": True, "error": "", "enabled": 0, "normal": 0,
             "abnormal": 0, "disabled": 0, "domains": []}
    if dom_err:
        cloud["available"] = False
        cloud["error"] = dom_err
        add("web", "云平台同步状态", "unknown",
            "无法获取云平台列表：%s" % dom_err,
            "确认 v2/domains 接口与权限。")
    else:
        enabled_doms = [r for r in dom_rows if r.get("ENABLED")]
        disabled_doms = [r for r in dom_rows if not r.get("ENABLED")]
        cloud_doms = [r for r in enabled_doms if _res_int(r.get("TYPE")) != 23]
        cloud["enabled"] = len(cloud_doms)
        cloud["disabled"] = len([r for r in disabled_doms
                                  if _res_int(r.get("TYPE")) != 23])
        for r in cloud_doms:
            msg = str(r.get("ERROR_MSG") or "").strip()
            normal = (_res_int(r.get("STATE")) == 1) and not msg
            cloud["domains"].append({
                "name": r.get("NAME") or r.get("DISPLAY_NAME") or "-",
                "normal": normal,
                "state": _res_int(r.get("STATE")),
                "synced_at": r.get("SYNCED_AT") or "",
                "error": _res_short(msg, 500),
            })
        bad_doms = [r for r in cloud_doms
                    if not ((_res_int(r.get("STATE")) == 1)
                            and not str(r.get("ERROR_MSG") or "").strip())]
        cloud["normal"] = len(cloud_doms) - len(bad_doms)
        cloud["abnormal"] = len(bad_doms)
        if not cloud_doms:
            add("web", "云平台同步状态", "na",
                "未配置已启用的云平台同步（不含采集器自同步）。",
                "如需同步云资源，请在 DeepFlow 控制台配置云平台。")
        elif bad_doms:
            parts = []
            for r in bad_doms:
                nm = r.get("NAME") or r.get("DISPLAY_NAME") or "-"
                msg = str(r.get("ERROR_MSG") or "").strip()
                parts.append("%s（%s）" % (nm, _res_short(msg, 70)) if msg
                             else "%s（STATE=%s）" % (nm, r.get("STATE")))
            add("web", "云平台同步状态", "bad",
                "已启用 %d 个云平台，异常 %d 个：%s。" % (
                    len(cloud_doms), len(bad_doms), _env_join(parts)),
                "在 DeepFlow 控制台 云平台 页面检查凭据 / 地址 / 网络，按 ERROR_MSG 处理后重新同步。")
        else:
            synced = [str(r.get("SYNCED_AT") or "") for r in cloud_doms
                      if r.get("SYNCED_AT")]
            add("web", "云平台同步状态", "ok",
                "已启用 %d 个云平台，同步状态正常%s。" % (
                    len(cloud_doms),
                    ("（最近同步 %s）" % max(synced)) if synced else ""))

    # ---------------- License / 授权与能力
    exp_date = ""
    exp_days_left = None
    exp_status = "manual"
    exp_note = "未获取到 License 数据"
    if ldata:
        exp_raw = str(lic_entry.get("EXPIRATION_DATE")
                      or lc_d.get("EXPIRATION_DATE") or "").strip()
        exp_days = _res_int(lic.get("expiration_days"))
        if exp_raw and exp_raw not in ("0", "-"):
            exp_date = exp_raw[:10]
        elif exp_days and exp_days > 0:
            base = lic.get("activation_time") or lic.get("issuance_time") or ""
            exp_date = _env_date_after(base, exp_days)
        if exp_date:
            exp_days_left = _env_days_until(exp_date)
            exp_txt = exp_date
            if exp_days_left is None:
                exp_status = "manual"
                exp_note = "到期日格式无法解析"
            elif exp_days_left < 0:
                exp_status = "bad"
                exp_note = "已过期 %d 天" % abs(exp_days_left)
            elif exp_days_left <= 7:
                exp_status = "bad"
                exp_note = "剩余 %d 天" % exp_days_left
            elif exp_days_left <= 30:
                exp_status = "warn"
                exp_note = "剩余 %d 天" % exp_days_left
            else:
                exp_status = "ok"
                exp_note = "剩余 %d 天" % exp_days_left
        elif exp_days and exp_days > 0:
            exp_txt = "签发后 %d 天（未提供激活 / 签发日期）" % exp_days
            exp_status = "manual"
            exp_note = "无法计算到期日"
        else:
            exp_txt = "长期 / 未设置到期日"
            exp_status = "ok"
            exp_note = "长期有效"
        expired = exp_status == "bad" and (exp_days_left or 0) < 0
        lic_base = "客户 %s · 版本 %s · 激活 %s · 到期 %s" % (
            lic.get("customer") or "未上报",
            lic.get("product_version") or "未上报",
            lic.get("activation_time") or lic.get("issuance_time") or "未上报",
            exp_txt)
        lic_fail = [label for key, label in _ENV_LICENSE_CHECKS
                    if lc_flags.get(key) is False]
        license_view = {
            "available": True,
            "customer": lic.get("customer") or "",
            "product_version": lic.get("product_version") or "",
            "activation_time": lic.get("activation_time") or "",
            "issuance_time": lic.get("issuance_time") or "",
            "expiration": exp_txt,
            "expiration_date": exp_date,
            "expiration_days_left": exp_days_left,
            "expiration_status": exp_status,
            "expiration_note": exp_note,
            "license_name": lic_entry.get("LICENSE_NAME") or "",
            "actual_hosts": (
                lc_d.get("ACTUAL_HOSTS")
                if isinstance(lc_d.get("ACTUAL_HOSTS"), list)
                else (li_d.get("ACTUAL_HOSTS")
                      if isinstance(li_d.get("ACTUAL_HOSTS"), list) else [])),
            "capabilities": [
                {"key": k, "label": lb,
                 "granted": lc_flags.get(k) if k in lc_flags else None}
                for k, lb in _ENV_LICENSE_CHECKS
            ],
            "check_error": lc_err or "",
        }
    else:
        lic_missing_err = li_err or lc_err
        lic_missing_reason = (
            "无法获取 License 数据：%s" % lic_missing_err if lic_missing_err
            else "未获取到本地 License 数据（可能为 DeepFlow Cloud 或未导入 License），请人工确认授权状态。")
        license_view = {
            "available": False,
            "error": lic_missing_reason,
            "expiration": "未获取到 License 数据",
            "expiration_date": "",
            "expiration_days_left": None,
            "expiration_status": "manual",
            "expiration_note": "未获取到 License 数据",
            "capabilities": [
                {"key": k, "label": lb, "granted": None}
                for k, lb in _ENV_LICENSE_CHECKS
            ],
        }

    warranty_files = []
    for item in mt_files:
        if not isinstance(item, dict):
            continue
        mt = item.get("MAINTENANCE") if isinstance(item.get("MAINTENANCE"), dict) else {}
        mt_exp_raw = str(item.get("EXPIRATION_DATE") or "").strip()
        mt_exp = mt_exp_raw[:10] if mt_exp_raw and mt_exp_raw not in ("0", "-") else ""
        mt_days = _res_int(mt.get("expiration_days"))
        if not mt_exp and mt_days and mt_days > 0:
            mt_exp = _env_date_after(mt.get("activation_time") or "", mt_days)
        mt_left = _env_days_until(mt_exp) if mt_exp else None
        if not mt_exp:
            if mt_days == 0:
                mt_state, mt_note = "ok", "长期有效"
            else:
                mt_state, mt_note = "manual", "维保授权文件未提供有效到期日"
        elif mt_left is None:
            mt_state, mt_note = "manual", "到期日格式无法解析"
        elif mt_left < 0:
            mt_state, mt_note = "bad", "已过期 %d 天" % abs(mt_left)
        elif mt_left <= 7:
            mt_state, mt_note = "bad", "剩余 %d 天" % mt_left
        elif mt_left <= 30:
            mt_state, mt_note = "warn", "剩余 %d 天" % mt_left
        else:
            mt_state, mt_note = "ok", "剩余 %d 天" % mt_left
        warranty_files.append({
            "name": str(item.get("MAINTENANCE_NAME") or ""),
            "customer": str(mt.get("customer") or ""),
            "contract_no": str(mt.get("contract_no") or ""),
            "date": mt_exp,
            "days_left": mt_left,
            "status": mt_state,
            "note": mt_note,
        })

    warranty_date = ""
    warranty_days = None
    warranty_status = "manual"
    warranty_note = "未上传 / 未获取到维保授权文件（如有，请在 DeepFlow 授权管理中上传）"
    warranty_file = ""
    if mt_err:
        warranty_status = "unknown"
        warranty_note = "无法获取维保授权文件：%s" % mt_err
    elif warranty_files:
        dated = [f for f in warranty_files if f.get("date")]
        if dated:
            chosen = min(dated, key=lambda f: (
                f.get("days_left") if f.get("days_left") is not None else 10 ** 9))
            warranty_date = chosen.get("date") or ""
            warranty_days = chosen.get("days_left")
            warranty_status = chosen.get("status") or "manual"
            warranty_note = chosen.get("note") or ""
            warranty_file = chosen.get("name") or ""
            if len(warranty_files) > 1:
                warranty_note += "（共 %d 个维保授权文件，取最近到期）" % len(warranty_files)
        else:
            if any(f.get("status") == "ok" for f in warranty_files):
                warranty_status = "ok"
                warranty_note = "维保授权文件未设置到期日（长期有效）"
            else:
                warranty_status = "manual"
                warranty_note = "维保授权文件未提供有效到期日"
            warranty_file = warranty_files[0].get("name") or ""
    warranty_view = {
        "configured": bool(warranty_date),
        "date": warranty_date,
        "days_left": warranty_days,
        "status": warranty_status,
        "note": warranty_note,
        "file_name": warranty_file,
        "file_count": len(warranty_files),
        "files": warranty_files,
        "source": "warrant/maintenance",
    }
    license_view["warranty"] = warranty_view

    def cap_check(name, key):
        if not ldata:
            add("web", name,
                "unknown" if (li_err or lc_err) else "manual",
                license_view.get("error") or "未获取到 License 数据。",
                "人工确认 License 授权范围与能力。")
        elif lc_err:
            add("web", name, "manual",
                "无法读取 License 校验结果：%s" % lc_err,
                "人工确认 License 授权范围与能力。")
        elif key not in lc_flags:
            add("web", name, "manual",
                "License 校验响应未包含 %s。" % key,
                "确认 DeepFlow / License 版本是否支持该项。")
        elif lc_flags.get(key) is True:
            add("web", name, "ok", "License 已授权（%s=true）。" % key)
        else:
            add("web", name, "bad",
                "License 未授权或校验未通过（%s=false）。" % key,
                "确认 License 授权范围；如需开通请联系厂商更新 License。")

    cap_check("网络观测", "CHECK_NETWORK_MONITOR")
    cap_check("应用观测", "CHECK_APPLICATION_MONITOR")
    cap_check("流量分发", "CHECK_NPB")

    if not ldata:
        add("web", "授权",
            "unknown" if (li_err or lc_err) else "manual",
            license_view.get("error") or "未获取到 License 数据。",
            "人工确认 License 授权状态与到期时间。")
    elif expired:
        add("web", "授权", "bad", lic_base + "；License 已过期。",
            "更新 / 续期 License 并重新导入。")
    elif lic_fail:
        add("web", "授权", "bad",
            lic_base + "；校验未通过：%s。" % _env_join(lic_fail),
            "确认部署主机 / IP 与 License 授权范围，必要时更新 License。")
    elif not lc_flags:
        add("web", "授权", "manual",
            lic_base + "；未读取到 License 能力校验结果%s。" % (
                ("（%s）" % lc_err) if lc_err else ""),
            "确认 warrant 接口与权限；人工确认授权范围。")
    else:
        ok_n = sum(1 for k, _ in _ENV_LICENSE_CHECKS
                   if lc_flags.get(k) is True)
        add("web", "授权", "ok", lic_base + "；能力校验 %d 项通过。" % ok_n)

    exp_state = license_view.get("expiration_status") or "manual"
    war = license_view.get("warranty") or {}
    war_state = war.get("status") or "manual"
    if not license_view.get("available"):
        exp_part = "授权到期：未获取到 License 数据"
    elif license_view.get("expiration_date"):
        exp_part = "授权到期：%s（%s）" % (
            license_view.get("expiration_date"),
            license_view.get("expiration_note") or "")
    else:
        exp_part = "授权到期：%s" % (
            license_view.get("expiration_note")
            or license_view.get("expiration") or "未提供")
    if war.get("configured"):
        war_part = "维保到期：%s（%s）" % (
            war.get("date") or "", war.get("note") or "")
    else:
        war_part = "维保到期：%s" % (war.get("note") or "未配置")
    states = [exp_state, war_state]
    if "bad" in states:
        exp_st = "bad"
    elif "warn" in states:
        exp_st = "warn"
    elif "unknown" in states:
        exp_st = "unknown"
    elif "manual" in states:
        exp_st = "manual"
    else:
        exp_st = "ok"
    acts = []
    if exp_state in ("bad", "warn"):
        acts.append("在授权到期前更新 / 续期 License")
    elif exp_state == "manual":
        acts.append("人工确认授权到期日")
    if war_state in ("bad", "warn"):
        acts.append("在维保到期前联系厂商续保，并在 DeepFlow 授权管理上传新的维保授权文件")
    elif war_state == "manual":
        acts.append("在 DeepFlow 授权管理中上传 / 检查维保授权文件")
    elif war_state == "unknown":
        acts.append("检查 Warrant 维保接口与权限")
    if not acts:
        acts.append("按到期日提前续保，保持授权与维保连续")
    add("web", "授权 / 维保到期", exp_st,
        exp_part + "；" + war_part + "。",
        "；".join(acts) + "。",
        method="api")

    # ---------------- 监控（把现有瓶颈提示纳入结论）
    cpu_bad, cpu_warn = [], []
    for v in servers:
        c = v.get("cpu")
        if c is None:
            continue
        nm = v.get("host") or v.get("ip") or "-"
        if c >= 80:
            cpu_bad.append("服务器 %s 进程 CPU %.1f%%" % (nm, c))
        elif c >= 60:
            cpu_warn.append("服务器 %s 进程 CPU %.1f%%" % (nm, c))
    for v in agents:
        c = v.get("cpu")
        if c is None:
            continue
        nm = v.get("host") or v.get("ip") or "-"
        if c >= 80:
            cpu_bad.append("采集器 %s 进程 CPU %.1f%%" % (nm, c))
        elif c >= 60:
            cpu_warn.append("采集器 %s 进程 CPU %.1f%%" % (nm, c))
    cpu_known = [v for v in (servers + agents) if v.get("cpu") is not None]
    if not cpu_known:
        add("监控", "进程 CPU", "unknown",
            "未获取到 server / agent 进程 CPU 监控数据。",
            "确认 server_monitor / agent_monitor 上报。")
    elif cpu_bad:
        detail = "≥80%%：%s" % _env_join(cpu_bad)
        if cpu_warn:
            detail += "；60%%~80%%：%s" % _env_join(cpu_warn)
        add("监控", "进程 CPU", "bad", detail + "。",
            "排查高 CPU 进程，确认 server / agent 资源配额；进程 CPU 不是主机整体 CPU。")
    elif cpu_warn:
        add("监控", "进程 CPU", "warn",
            "60%%~80%%：%s。" % _env_join(cpu_warn),
            "观察高 CPU 进程，必要时调整资源配额。")
    else:
        top = max(cpu_known, key=lambda v: v.get("cpu") or 0)
        add("监控", "进程 CPU", "ok",
            "最高进程 CPU %.1f%%（%s）。" % (
                top.get("cpu") or 0,
                top.get("host") or top.get("ip") or "-"))

    ah = agent_health or {}
    mph = ah.get("memory") or {}
    mem_hit = [v for v in (agents or []) if (v.get("mem_limit_ratio") or 0) >= 1.0]
    mem_near = [v for v in (agents or [])
                if 0.8 <= (v.get("mem_limit_ratio") or 0) < 1.0]
    mem_grow = [v for v in (agents or [])
                if (v.get("mem_delta_gb") or 0) >= 0.1
                and (v.get("mem_delta_pct") or 0) >= 20]
    if not mph.get("available"):
        add("监控", "采集器内存增长", "unknown",
            "未获取到采集器内存趋势数据。",
            "确认 deepflow_tenant.deepflow_agent_monitor.memory 上报。")
    else:
        base = "总内存 %.2fGB，窗口增长 %+.2fGB（%+.1f%%）" % (
            mph.get("total_gb") or 0, mph.get("delta_gb") or 0, mph.get("pct") or 0)
        tops = mph.get("top") or []
        if tops:
            base += "；增长最快：" + _env_join([
                "%s %+.2fGB（%+.1f%%）" % (
                    x.get("host") or "-", x.get("mem_delta_gb") or 0,
                    x.get("mem_delta_pct") or 0) for x in tops[:2]])
        if mem_hit:
            add("监控", "采集器内存增长", "bad",
                base + "；内存配额峰值 ≥100%%：%s。" % _env_join([
                    "%s（%.0f%%）" % (v.get("host") or "-",
                                      (v.get("mem_limit_ratio") or 0) * 100)
                    for v in mem_hit]),
                "先确认采集量是否增长；优先降采集或调大 max_memory，避免保护性重启。")
        elif mem_near or mem_grow:
            detail = base
            if mem_near:
                detail += "；内存配额峰值 ≥80%%：%s" % _env_join([
                    "%s（%.0f%%）" % (v.get("host") or "-",
                                      (v.get("mem_limit_ratio") or 0) * 100)
                    for v in mem_near])
            if mem_grow:
                detail += "；快速增长（≥20%% 且 ≥100MiB）：%s" % _env_join([
                    "%s +%.2fGB（%+.1f%%）" % (
                        v.get("host") or "-", v.get("mem_delta_gb") or 0,
                        v.get("mem_delta_pct") or 0) for v in mem_grow])
            add("监控", "采集器内存增长", "warn", detail + "。",
                "观察增长是否持续；确认是内存泄漏还是采集量上涨，提前调整 max_memory / 采集范围。")
        else:
            add("监控", "采集器内存增长", "ok", base + "。")

    rph = ah.get("restarts") or {}
    if not rph.get("available"):
        add("监控", "采集器重启", "unknown",
            "未获取到 agent_monitor.create_time，无法判断窗口内重启。",
            "确认 agent_monitor 上报与 create_time 指标；重启原因以 Agent 日志 / K8s 事件为准。")
    elif not rph.get("count"):
        add("监控", "采集器重启", "ok",
            "窗口内未发现采集器重启（按 create_time 判断）。")
    else:
        rlist = rph.get("agents") or []
        severe = any(
            any(k in (v.get("restart_reason") or "")
                for k in ("max_memory", "系统空闲内存", "线程", "Socket"))
            for v in (agents or []) if v.get("restarted"))
        detail = "窗口内重启 %d 个" % (rph.get("count") or len(rlist))
        if rlist:
            detail += "：" + _env_join([
                "%s（%s）" % (x.get("host") or "-", x.get("reason") or "原因未上报")
                for x in rlist[:3]])
        add("监控", "采集器重启", "bad" if severe else "warn", detail + "。",
            "先看重启原因：max_memory / 系统内存 / socket / 线程类优先调整资源或排查泄漏；原因未上报时查 Agent 日志、OOMKilled、watchdog。")

    kph = ah.get("kernels") or {}
    if not kph.get("available"):
        add("监控", "eBPF 与内核版本", "unknown",
            "未获取到采集器内核版本（v1/vtaps）。",
            "确认 v1/vtaps 接口与权限。")
    else:
        dist = kph.get("distribution") or []
        dist_txt = _env_join([
            "%s（%s，%d 个）" % (
                x.get("version") or "未上报", x.get("os") or "未上报",
                x.get("total") or 0) for x in dist[:3]])
        kcb = kph.get("kernel_cb") or []
        miss = kph.get("missing") or 0
        cont = kph.get("container_agents") or 0
        if kcb:
            add("监控", "eBPF 与内核版本", "bad",
                "内核版本熔断 %d 个：%s；内核版本分布：%s。" % (
                    kph.get("kernel_cb_count") or len(kcb),
                    _env_join(["%s（%s）" % (
                        x.get("host") or "-", x.get("kernel_version") or "未上报")
                        for x in kcb[:3]]), dist_txt),
                "内核版本不满足时 Agent 会熔断（eBPF / 采集）；先升级内核或降级 Agent，不建议反复重启。")
        elif miss:
            add("监控", "eBPF 与内核版本", "warn",
                "%d 个采集器未上报内核版本；容器类型 %d 个；已上报版本分布：%s。" % (
                    miss, cont, dist_txt),
                "确认 v1/vtaps 是否返回 KERNEL_VERSION；未上报时无法判断 eBPF / 内核兼容性。")
        else:
            add("监控", "eBPF 与内核版本", "ok",
                "内核版本分布：%s；容器类型 %d 个；未发现内核版本熔断。" % (
                    dist_txt, cont))

    dph = ah.get("drops") or {}
    nic_rows = dph.get("nic_agents") or []
    internal = dph.get("internal") or []
    if not dph.get("nic_available"):
        add("监控", "采集丢包", "unknown",
            "未获取到采集侧网卡丢包数据（deepflow_agent_net drop_in / drop_out）。",
            "确认 deepflow_agent_net 上报与查询权限。")
    elif nic_rows:
        add("监控", "采集丢包", "bad",
            "采集侧网卡丢包 %d 个采集器：%s。" % (
                dph.get("nic_agent_count") or len(nic_rows),
                _env_join(["%s（%d）" % (x.get("host") or "-",
                                          x.get("nic_drop_total") or 0)
                           for x in nic_rows[:3]])),
            "查 NIC / 虚拟交换 / ring buffer / 分流；必要时调整 afpacket-blocks / eBPF ring 或降低采集量。")
    else:
        add("监控", "采集丢包", "ok",
            "窗口内未发现采集侧网卡丢包（deepflow_agent_net drop_in / drop_out）。")

    if not (alerts.get("agent") or []):
        add("监控", "数据丢包", "unknown",
            "未获取到告警分析-Agent 指标。",
            "确认告警分析-Agent 指标查询与权限。")
    elif internal:
        add("监控", "数据丢包", "bad",
            "告警分析-Agent 丢弃类指标 %d 项：%s。" % (
                dph.get("internal_count") or len(internal),
                _env_join(["%s（%d 个 agent）" % (
                    x.get("name") or "-", x.get("hosts") or 0)
                    for x in internal[:3]])),
            "在告警分析-Agent 中按具体指标定位模块；查 Agent 内部队列、CPU / 内存余量、分发背压；必要时降采集或扩容。")
    else:
        add("监控", "数据丢包", "ok",
            "窗口内告警分析-Agent 未发现丢弃类指标（drop / lost / invalid / overwritten / throttle / over-limit / write_failed）。")

    cph = ah.get("circuit_breakers") or {}
    if not cph.get("available"):
        add("监控", "熔断阈值命中", "unknown",
            "未获取到 Agent 异常 / 阈值数据。",
            "确认 v1/vtaps 与 agent_monitor 上报。")
    else:
        cb_rows = cph.get("agents") or []
        mem_hit_n = cph.get("mem_limit_count") or 0
        near = [v for v in (agents or [])
                if 0.8 <= (v.get("mem_limit_ratio") or 0) < 1.0]
        cpu_hit = [v for v in (agents or [])
                   if (v.get("cpu_limit_ratio") or 0) >= 1.0]
        if cb_rows or mem_hit_n:
            detail = "熔断 / 配额命中 %d 个" % (cph.get("count") or len(cb_rows))
            if cb_rows:
                detail += "：" + _env_join([
                    "%s（%s）" % (
                        x.get("host") or "-",
                        _env_join(x.get("labels") or ["内存配额峰值 ≥100%"], limit=2))
                    for x in cb_rows[:3]])
            if mem_hit_n:
                detail += "；内存配额峰值 ≥100%% %d 个" % mem_hit_n
            add("监控", "熔断阈值命中", "bad", detail + "。",
                "熔断类（负载 / 磁盘 / 系统内存 / 内核 / NPB）优先降采集或降流量，不要重启；内存 / socket / 线程类才按保护重启处理。")
        elif cpu_hit or near:
            detail = []
            if cpu_hit:
                detail.append("CPU 配额峰值 ≥100%%：%s" % _env_join([
                    "%s（%.0f%%）" % (v.get("host") or "-",
                                      (v.get("cpu_limit_ratio") or 0) * 100)
                    for v in cpu_hit[:3]]))
            if near:
                detail.append("内存配额峰值 ≥80%%：%s" % _env_join([
                    "%s（%.0f%%）" % (v.get("host") or "-",
                                      (v.get("mem_limit_ratio") or 0) * 100)
                    for v in near[:3]]))
            add("监控", "熔断阈值命中", "warn", "；".join(detail) + "。",
                "接近限制时先评估采集量 / 资源配额，避免触发熔断或保护性重启。")
        else:
            add("监控", "熔断阈值命中", "ok",
                "窗口内未命中熔断 / 配额（按 Agent 异常与内存 / CPU 配额峰值）。")

    nz = []
    for grp in ("server", "agent"):
        for x in (alerts.get(grp) or []):
            if x.get("nonzero"):
                nz.append((grp, x))
    total_alerts = sum(len(alerts.get(g) or []) for g in ("server", "agent"))
    if nz:
        parts = []
        for grp, x in nz:
            host_txt = ("%d 台 server" % (x.get("hosts") or 0)) if grp == "server" \
                else ("%d 个 agent" % (x.get("hosts") or 0))
            parts.append("%s = %s（%s）" % (
                x.get("name") or "-", _env_num(x.get("value")), host_txt))
        add("监控", "告警指标", "bad",
            "非零 %d / %d 项：%s。" % (
                len(nz), total_alerts, _env_join(parts)),
            "查看下方「告警分析」定位具体指标与主机；确认丢弃 / 错误原因并持续观察。")
    else:
        add("监控", "告警指标", "ok",
            "告警分析 %d 项异常指标窗口内均为 0。" % total_alerts)

    return {
        "checks": checks,
        "summary": _inspection_summary(checks),
        "cloud": cloud,
        "license": license_view,
        "agent_health": agent_health or {},
    }


def _build_agent_health(agents, vtap_rows, internal_drops, total_series):
    top = []
    for v in sorted([v for v in agents if (v.get("mem_delta_gb") or 0) > 0],
                    key=lambda v: -(v.get("mem_delta_gb") or 0))[:10]:
        top.append({
            "host": v.get("host") or "", "ip": v.get("ip") or "",
            "mem_gb": v.get("mem_gb"),
            "mem_delta_gb": v.get("mem_delta_gb"),
            "mem_delta_pct": v.get("mem_delta_pct"),
            "mem_series": v.get("_mem_series") or [],
        })

    total_first = total_last = total_peak = None
    if total_series:
        total_first = total_series[0].get("gb")
        total_last = total_series[-1].get("gb")
        total_peak = max((p.get("gb") or 0) for p in total_series)
    memory = {
        "available": bool(total_series),
        "series": total_series,
        "total_gb": total_last,
        "delta_gb": (round(total_last - total_first, 2)
                     if total_first is not None and total_last is not None else None),
        "pct": (round((total_last - total_first) / total_first * 100, 1)
                if total_first else None),
        "peak_gb": round(total_peak, 2) if total_peak is not None else None,
        "top": top,
        "top_count": sum(1 for v in agents if (v.get("mem_delta_gb") or 0) > 0),
    }

    restart_rows = [v for v in agents if v.get("restarted")]
    restarts = {
        "available": any(v.get("create_time_ms") is not None for v in agents),
        "count": len(restart_rows),
        "agents": [{
            "host": v.get("host") or "", "ip": v.get("ip") or "",
            "started_at": v.get("create_time_ms"),
            "uptime_sec": v.get("uptime_sec"),
            "reason": v.get("restart_reason") or "",
            "exceptions": v.get("exception_labels") or [],
        } for v in restart_rows[:30]],
    }

    kdist = {}
    for r in vtap_rows:
        kv = str(r.get("KERNEL_VERSION") or "").strip() or "未上报"
        osn = str(r.get("OS") or "").strip()
        st = _res_int(r.get("STATE"))
        d = kdist.setdefault((kv, osn), {
            "version": kv, "os": osn, "total": 0, "running": 0, "lost": 0, "other": 0})
        d["total"] += 1
        if st == 1:
            d["running"] += 1
        elif st == 0:
            d["lost"] += 1
        else:
            d["other"] += 1
    kdist = sorted(kdist.values(), key=lambda x: (-x["total"], x["version"]))
    kernel_cb = []
    for r in vtap_rows:
        if 8388608 in _env_exception_codes(r.get("EXCEPTIONS")):
            kernel_cb.append({
                "host": r.get("NAME") or "",
                "kernel_version": r.get("KERNEL_VERSION") or "",
                "os": r.get("OS") or "",
                "description": r.get("EXCEPTION_DESCRIPTION") or "",
            })
    kernels = {
        "available": bool(vtap_rows),
        "distribution": kdist[:12],
        "version_count": len(kdist),
        "missing": sum(1 for r in vtap_rows
                       if not str(r.get("KERNEL_VERSION") or "").strip()),
        "kernel_cb": kernel_cb[:30],
        "kernel_cb_count": len(kernel_cb),
        "container_agents": sum(1 for r in vtap_rows
                                  if _res_int(r.get("TYPE")) in (7, 8)),
    }

    nic_rows = [v for v in agents if (v.get("nic_drop_total") or 0) > 0]
    drops = {
        "nic_available": any(v.get("nic_count") is not None for v in agents),
        "nic_agents": [{
            "host": v.get("host") or "", "ip": v.get("ip") or "",
            "nic_drop_total": v.get("nic_drop_total"),
            "rx_gbps": v.get("rx_gbps"), "tx_gbps": v.get("tx_gbps"),
        } for v in nic_rows[:30]],
        "nic_agent_count": len(nic_rows),
        "internal": list(internal_drops[:30]),
        "internal_count": len(internal_drops),
    }

    cb_rows = []
    for v in agents:
        cb_codes = sorted(set(v.get("exceptions") or []) & _AGENT_CB_CODES)
        mem_hit = (v.get("mem_limit_ratio") or 0) >= 1.0
        if not cb_codes and not mem_hit:
            continue
        cb_rows.append({
            "host": v.get("host") or "", "ip": v.get("ip") or "",
            "codes": cb_codes,
            "labels": [_AGENT_EXCEPTION_LABELS.get(c, "异常 %s" % c) for c in cb_codes],
            "description": v.get("exception_description") or "",
            "mem_limit_ratio": v.get("mem_limit_ratio"),
            "cpu_limit_ratio": v.get("cpu_limit_ratio"),
        })
    circuit_breakers = {
        "available": bool(vtap_rows) or any(
            v.get("mem_limit_ratio") is not None for v in agents),
        "agents": cb_rows[:30],
        "count": len(cb_rows),
        "mem_limit_count": sum(1 for v in agents
                               if (v.get("mem_limit_ratio") or 0) >= 1.0),
    }

    return {
        "memory": memory,
        "restarts": restarts,
        "kernels": kernels,
        "drops": drops,
        "circuit_breakers": circuit_breakers,
    }


def build_env_overview(env, minutes=60, start_ts=None, end_ts=None, include_checks=True):
    end = int(end_ts) if end_ts else int(time.time())
    start = int(start_ts) if start_ts else end - minutes * 60
    interval = 60 if minutes <= 120 else (300 if minutes <= 1440 else 900)
    T = ThreadPoolExecutor(max_workers=24)

    def sub(db, table, metric, group, where=None, top="60"):
        return T.submit(_ev_top, env, db, table, metric, group, top, where, start, end, interval)

    def raw(path):
        try:
            j = env_request(env, path)
        except Exception as e:
            return None, _res_short(e, 200)
        if isinstance(j, dict):
            st = j.get("OPT_STATUS")
            if st and st != "SUCCESS":
                msg = (j.get("DESCRIPTION") or j.get("ERROR_MESSAGE")
                       or j.get("OPT_STATUS_CH") or "")
                return None, "DeepFlow 返回 %s：%s" % (st, _res_short(msg, 180))
        return j, None

    scpu = sub("deepflow_admin", "deepflow_server_monitor", "Avg(`metrics.cpu_percent`)", "`tag.host_ip`, `tag.host`", "`tag.host_ip` != ''")
    smem = sub("deepflow_admin", "deepflow_server_monitor", "Avg(`metrics.mem_rss`)", "`tag.host_ip`, `tag.host`", "`tag.host_ip` != ''")
    sload = sub("deepflow_admin", "deepflow_server_monitor", "Avg(`metrics.load1`)", "`tag.host_ip`, `tag.host`", "`tag.host_ip` != ''")
    slpc = sub("deepflow_admin", "deepflow_server_monitor", "Avg(`metrics.load1_by_cpu_num`)", "`tag.host_ip`, `tag.host`", "`tag.host_ip` != ''")
    sdisk = sub("deepflow_admin", "deepflow_server_monitor_disk", "Last(`metrics.used`)", "`tag.host_ip`, `tag.host`, `tag.path`", "exist(`tag.host_ip`)", top="200")
    sdiskp = sub("deepflow_admin", "deepflow_server_monitor_disk", "Last(`metrics.used_percent`)", "`tag.host_ip`, `tag.host`, `tag.path`", "exist(`tag.host_ip`)", top="200")
    acpu = sub("deepflow_tenant", "deepflow_agent_monitor", "Avg(`metrics.cpu_percent`)", "`tag.host`, `tag.ip`", "exist(`tag.host`) AND exist(`tag.ip`)", top="20000")
    amem = T.submit(_ev_top, env, "deepflow_tenant", "deepflow_agent_monitor",
                    "Last(`metrics.memory`)", "`tag.host`, `tag.ip`", "20000",
                    "exist(`tag.host`) AND exist(`tag.ip`)", start, end, interval, False)
    span = max(60, end - start)
    trend_interval = max(60, int(round(span / 60.0)))
    amem_trend = T.submit(_ev_top, env, "deepflow_tenant", "deepflow_agent_monitor",
                          "Avg(`metrics.memory`)", "`tag.host`, `tag.ip`", "20000",
                          "exist(`tag.host`) AND exist(`tag.ip`)", start, end,
                          trend_interval, True)
    ametrics = T.submit(_ev_top_multi, env, "deepflow_tenant", "deepflow_agent_monitor", [
        "Max(`metrics.max_memory_ratio`) AS c",
        "Max(`metrics.max_millicpus_ratio`) AS c2",
        "Min(`metrics.sys_free_memory_limit_ratio`) AS c3",
        "Min(`metrics.sys_free_memory`) AS c4",
        "Min(`metrics.sys_available_memory_limit_ratio`) AS c5",
        "Max(`metrics.open_sockets`) AS c6",
        "Min(`metrics.create_time`) AS c7",
        "Max(`metrics.create_time`) AS c8",
        "Last(`metrics.max_memory_ratio`) AS c9",
        "Min(`metrics.sys_available_memory`) AS c10",
    ], "`tag.host`, `tag.ip`", top="20000",
        where="exist(`tag.host`) AND exist(`tag.ip`)", start=start, end=end,
        interval=interval, include_history=False)
    anet = T.submit(_ev_top_multi, env, "deepflow_tenant", "deepflow_agent_net", [
        "Sum(`metrics.rx_bytes`) AS c",
        "Sum(`metrics.tx_bytes`) AS c2",
        "Sum(`metrics.rx`) AS c3",
        "Sum(`metrics.tx`) AS c4",
        "Sum(`metrics.drop_in`) AS c5",
        "Sum(`metrics.drop_out`) AS c6",
        "Uniq(`tag.name`) AS c7",
    ], "`tag.host`, `tag.ip`", top="20000",
        where="exist(`tag.host`) AND exist(`tag.ip`)", start=start, end=end,
        interval=interval, include_history=False)
    aload = T.submit(_ev_top, env, "deepflow_tenant", "deepflow_agent_system",
                     "Max(`metrics.load15`)", "`tag.host`, `tag.ip`", "20000",
                     "exist(`tag.host`) AND exist(`tag.ip`)", start, end, interval, False)
    adisk = T.submit(_ev_top, env, "deepflow_tenant", "deepflow_agent_free_disk",
                     "Min(`metrics.free_disk_percentage`)", "`tag.host`, `tag.ip`", "20000",
                     "exist(`tag.host`) AND exist(`tag.ip`)", start, end, interval, False)
    # 主机整体内存可用率来自同机 agent 的系统监控；不取 HISTORY，避免 10000+ agent 时响应过大
    ahostmem = T.submit(_ev_top, env, "deepflow_tenant", "deepflow_agent_monitor",
                        "Avg(`metrics.sys_available_memory`)", "`tag.host`, `tag.ip`", "20000",
                        "exist(`tag.host`) AND exist(`tag.ip`)", start, end, interval, False)
    # 巡检清单：平台组件状态 / 云平台同步 / K8s / License，与监控查询并行
    ctl_f = T.submit(raw, "/api/deepflow-server/v1/controllers")
    ana_f = T.submit(raw, "/api/deepflow-server/v1/analyzers")
    vtap_f = T.submit(raw, "/api/deepflow-server/v1/vtaps/")
    dom_f = T.submit(raw, "/api/deepflow-server/v2/domains")
    pcl_f = T.submit(raw, "/api/deepflow-server/v2/pod-clusters")
    pnd_f = T.submit(raw, "/api/deepflow-server/v2/pod-nodes")
    pex_f = T.submit(raw, "/api/deepflow-server/v2/pods?state=0")
    licinfo_f = T.submit(raw, "/api/warrant/license")
    liccheck_f = T.submit(raw, "/api/warrant/check/license")
    maint_f = T.submit(raw, "/api/warrant/maintenance")
    alert_futs = []
    for a in _ENV_ALERT_DEFS:
        grp, title, db, table, metric, wh = a
        alert_futs.append((grp, title, sub(db, table, metric, "`tag.host`", wh, top="50"),
                           T.submit(_ev_host_count, env, db, table, metric, wh, start, end, interval)))

    def gv(f):
        try:
            return f.result()
        except Exception:
            return []

    def gvn(f):
        try:
            return f.result()
        except Exception:
            return None

    def gres(f):
        try:
            return f.result()
        except Exception as e:
            return None, _res_short(e, 180)

    def gb(v):
        try:
            return round(float(v) / (1024 ** 3), 2) if v is not None else None
        except Exception:
            return None

    def rnd(v, n=2):
        try:
            return round(float(v), n)
        except Exception:
            return None

    def iv(v):
        try:
            return int(float(v))
        except Exception:
            return None

    # ---- servers
    cpu_r = gv(scpu); mem_r = gv(smem); load_r = gv(sload); lpc_r = gv(slpc); disk_r = gv(sdisk)
    diskp_r = gv(sdiskp)

    def srv_new(host, ip):
        return {"host": host, "ip": ip, "cpu": None, "mem_gb": None, "load1": None,
                "load_per_core": None, "cpu_cores": None, "disk_gb": None, "disk_path": None,
                "disk_pct": None, "disk_pct_path": None, "host_mem_avail_pct": None}

    srv = {}
    load_rows = {}
    for r in cpu_r:
        ip = r.get("tag.host_ip") or ""
        x = srv.setdefault(ip, srv_new(r.get("tag.host") or "", ip))
        x["cpu"] = rnd(_ev_last([r]))
    for r in mem_r:
        ip = r.get("tag.host_ip") or ""
        x = srv.setdefault(ip, srv_new(r.get("tag.host") or "", ip))
        x["mem_gb"] = gb(_ev_last([r]))
    for r in load_r:
        ip = r.get("tag.host_ip") or ""
        x = srv.setdefault(ip, srv_new(r.get("tag.host") or "", ip))
        x["load1"] = rnd(_ev_last([r]))
        load_rows[ip] = r
    for r in lpc_r:
        ip = r.get("tag.host_ip") or ""
        x = srv.setdefault(ip, srv_new(r.get("tag.host") or "", ip))
        x["load_per_core"] = rnd(_ev_last([r]))
        x["cpu_cores"] = _ev_cores(load_rows.get(ip), r)
    for r in disk_r:
        ip = r.get("tag.host_ip") or ""
        x = srv.setdefault(ip, srv_new(r.get("tag.host") or "", ip))
        path = r.get("tag.path") or ""
        if path == "/" or x["disk_gb"] is None:
            x["disk_gb"] = gb(_ev_last([r])); x["disk_path"] = path
    for r in diskp_r:
        ip = r.get("tag.host_ip") or ""
        x = srv.setdefault(ip, srv_new(r.get("tag.host") or "", ip))
        pct = rnd(_ev_last([r]), 2)
        if pct is not None and (x["disk_pct"] is None or pct > x["disk_pct"]):
            x["disk_pct"] = pct
            x["disk_pct_path"] = r.get("tag.path") or ""
    # 主机可用内存率：按 IP 匹配同机 agent；匹配不到再按主机名（含 -Vxxx 后缀）兜底
    ahm_r = gv(ahostmem)
    mem_by_ip = {}
    mem_by_host = {}
    for r in ahm_r:
        ip = r.get("tag.ip") or ""
        h = r.get("tag.host") or ""
        v = rnd(r.get("c"))
        if v is None:
            continue
        if ip:
            mem_by_ip[ip] = v if ip not in mem_by_ip else min(mem_by_ip[ip], v)
        if h:
            mem_by_host[h] = v if h not in mem_by_host else min(mem_by_host[h], v)
    for v in srv.values():
        x = mem_by_ip.get(v.get("ip") or "")
        if x is None:
            h = v.get("host") or ""
            x = mem_by_host.get(h)
            if x is None and h:
                for ah, av in mem_by_host.items():
                    if ah.startswith(h + "-") or h.startswith(ah + "-"):
                        x = av
                        break
        v["host_mem_avail_pct"] = x
    servers = sorted(srv.values(), key=lambda v: (v.get("cpu") is None, -(v.get("cpu") or 0)))

    # ---- agents
    acpu_r = gv(acpu); amem_r = gv(amem); amem_trend_r = gv(amem_trend)
    ametrics_r = gv(ametrics); anet_r = gv(anet); aload_r = gv(aload); adisk_r = gv(adisk)
    window_sec = max(1, end - start)
    window_start_ms = start * 1000
    now_ms = int(time.time() * 1000)

    vtap_res = gres(vtap_f)
    if isinstance(vtap_res, tuple):
        vtap_j, vtap_err = vtap_res
    else:
        vtap_j, vtap_err = vtap_res, None
    vtap_rows = []
    if vtap_j and not vtap_err and isinstance(vtap_j, dict):
        vd = vtap_j.get("DATA")
        if isinstance(vd, list):
            vtap_rows = [r for r in vd if isinstance(r, dict)]
    vtap_by_name = {}
    vtap_by_ip = {}
    for r in vtap_rows:
        nm = r.get("NAME")
        if nm:
            vtap_by_name[nm] = r
        for k in (r.get("POD_IP"), r.get("NAT_IP"), r.get("CTRL_IP")):
            if k:
                vtap_by_ip.setdefault(str(k), r)

    def agent_new(host, ip):
        return {
            "host": host, "ip": ip, "cpu": None, "mem_gb": None,
            "mem_delta_gb": None, "mem_delta_pct": None,
            "mem_limit_ratio": None, "cpu_limit_ratio": None,
            "sys_mem_ratio": None, "sys_avail_pct": None,
            "load15_ratio": None, "free_disk_pct": None, "open_sockets": None,
            "create_time_ms": None, "uptime_sec": None, "restarted": False,
            "restart_reason": "",
            "kernel_version": "", "os": "", "agent_type": None, "agent_type_label": "",
            "exceptions": [], "exception_labels": [], "exception_description": "",
            "exception_count": 0,
            "nic_count": None, "rx_gbps": None, "tx_gbps": None,
            "nic_drop_total": None, "internal_drops": [],
        }

    ag = {}
    for r in acpu_r:
        k = (r.get("tag.host") or "", r.get("tag.ip") or "")
        x = ag.setdefault(k, agent_new(*k))
        x["cpu"] = rnd(_ev_last([r]))
    for r in amem_r:
        k = (r.get("tag.host") or "", r.get("tag.ip") or "")
        x = ag.setdefault(k, agent_new(*k))
        try:
            x["_mem_last"] = float(r.get("c")) if r.get("c") is not None else None
        except Exception:
            x["_mem_last"] = None
        x["mem_gb"] = gb(r.get("c"))

    for r in amem_trend_r:
        k = (r.get("tag.host") or "", r.get("tag.ip") or "")
        x = ag.setdefault(k, agent_new(*k))
        pts = []
        for h in (r.get("HISTORY") or []):
            try:
                v = float(h.get("c") or 0)
                toi = int(h.get("toi"))
            except Exception:
                continue
            if v > 0:
                pts.append((toi, v))
        if pts:
            pts.sort(key=lambda p: p[0])
            last_bytes = x.get("_mem_last")
            if last_bytes is not None:
                if len(pts) > 1:
                    pts = pts[:-1]
                pts.append((end, last_bytes))
        elif x.get("_mem_last") is not None:
            pts = [(end, x["_mem_last"])]
        if pts:
            first = pts[0][1]; last = pts[-1][1]
            x["mem_delta_gb"] = round((last - first) / (1024 ** 3), 2)
            x["mem_delta_pct"] = round((last - first) / first * 100, 1) if first else None
            x["_mem_points"] = pts
            x["_mem_series"] = _env_downsample(
                [round(v / (1024 ** 3), 3) for _, v in pts], 24)

    for r in ametrics_r:
        k = (r.get("tag.host") or "", r.get("tag.ip") or "")
        x = ag.setdefault(k, agent_new(*k))
        x["mem_limit_ratio"] = rnd(r.get("c"), 4)
        x["cpu_limit_ratio"] = rnd(r.get("c2"), 4)
        ratios = [v for v in (rnd(r.get("c3"), 4), rnd(r.get("c5"), 4))
                  if v is not None and v > 0]
        x["sys_mem_ratio"] = min(ratios) if ratios else 0.0
        x["sys_avail_pct"] = rnd(r.get("c10"), 2)
        x["open_sockets"] = iv(r.get("c6"))
        ct_max = iv(r.get("c8"))
        if ct_max:
            x["create_time_ms"] = ct_max
            x["uptime_sec"] = max(0, int((now_ms - ct_max) / 1000))
            x["restarted"] = bool(ct_max >= window_start_ms)

    for r in anet_r:
        k = (r.get("tag.host") or "", r.get("tag.ip") or "")
        x = ag.setdefault(k, agent_new(*k))
        x["nic_count"] = iv(r.get("c7"))
        x["rx_gbps"] = round(float(r.get("c") or 0) / window_sec * 8 / 1e9, 3)
        x["tx_gbps"] = round(float(r.get("c2") or 0) / window_sec * 8 / 1e9, 3)
        drop_in = float(r.get("c5") or 0)
        drop_out = float(r.get("c6") or 0)
        x["nic_drop_total"] = int(round(drop_in + drop_out))

    for r in aload_r:
        k = (r.get("tag.host") or "", r.get("tag.ip") or "")
        x = ag.setdefault(k, agent_new(*k))
        x["_load15"] = rnd(r.get("c"), 2)
    for r in adisk_r:
        k = (r.get("tag.host") or "", r.get("tag.ip") or "")
        x = ag.setdefault(k, agent_new(*k))
        x["free_disk_pct"] = rnd(r.get("c"), 1)

    for x in ag.values():
        vt = vtap_by_name.get(x.get("host") or "") or vtap_by_ip.get(str(x.get("ip") or ""))
        if vt:
            x["kernel_version"] = vt.get("KERNEL_VERSION") or ""
            x["os"] = vt.get("OS") or ""
            x["agent_type"] = _res_int(vt.get("TYPE"))
            x["agent_type_label"] = _VTAP_TYPE_LABEL.get(x["agent_type"], "")
            codes = _env_exception_codes(vt.get("EXCEPTIONS"))
            x["exceptions"] = codes
            x["exception_labels"] = [
                _AGENT_EXCEPTION_LABELS.get(c, "异常 %s" % c) for c in codes]
            x["exception_count"] = len(codes)
            x["exception_description"] = str(vt.get("EXCEPTION_DESCRIPTION") or "").strip()
            cores = _res_int(vt.get("CPU_NUM"))
            if cores and x.get("_load15") is not None:
                x["load15_ratio"] = round(x["_load15"] / cores, 2)
        x.pop("_load15", None)

    for x in ag.values():
        if not x.get("restarted"):
            continue
        codes = set(x.get("exceptions") or [])
        reasons = []
        if (x.get("mem_limit_ratio") or 0) >= 1.0 or 16777216 in codes:
            reasons.append("超过 max_memory（连续两次会重启）")
        if 0 < (x.get("sys_mem_ratio") or 0) < 0.7:
            reasons.append("系统空闲内存低于熔断阈值 70%")
        if 8192 in codes:
            reasons.append("系统空闲内存熔断")
        if 512 in codes:
            reasons.append("线程数超过阈值（>2 倍会重启）")
        if (x.get("open_sockets") or 0) > 1024:
            reasons.append("Socket 数超过默认 1024（持续 60s 会重启）")
        if not reasons:
            reasons.append("未上报明确原因（可能是 OOMKilled / watchdog / 人工重启）")
        x["restart_reason"] = "；".join(reasons)

    agents = sorted(ag.values(), key=lambda v: (v.get("cpu") is None, -(v.get("cpu") or 0)))
    all_tois = sorted({toi for x in ag.values()
                       for toi, _ in (x.get("_mem_points") or [])})
    total_mem = {toi: 0.0 for toi in all_tois}
    for x in ag.values():
        pts = x.get("_mem_points") or []
        if not pts:
            continue
        pmap = dict(pts)
        last = None
        for toi in all_tois:
            if toi in pmap:
                last = pmap[toi]
            if last is not None:
                total_mem[toi] += last
    total_series = []
    if total_mem:
        total_series = [{"t": int(t) * 1000, "gb": round(v / (1024 ** 3), 2)}
                        for t, v in sorted(total_mem.items())]
        total_series = _env_downsample(total_series, 120)

    # ---- alerts
    al = {"server": [], "agent": []}
    internal_drops = []
    agent_drops = {}
    for grp, title, f, cf in alert_futs:
        rows = gv(f)
        val = _ev_sum(rows)
        cnt = gvn(cf)
        fallback = sum(1 for r in rows
                       if any((h.get("c") or 0) > 0 for h in (r.get("HISTORY") or [])))
        if cnt is None or (cnt == 0 and val > 0):
            cnt = fallback
        al[grp].append({"name": title, "value": round(val, 2), "nonzero": val > 0,
                        "hosts": int(cnt or 0)})
        if val > 0 and _env_is_drop_title(title):
            internal_drops.append({
                "group": grp, "name": title, "value": round(val, 2),
                "hosts": int(cnt or 0)})
            if grp == "agent":
                for r in rows:
                    hv = _ev_sum([r])
                    if hv > 0:
                        host = r.get("tag.host") or ""
                        if host:
                            agent_drops.setdefault(host, []).append(
                                {"name": title, "value": round(hv, 2)})
    for g in ("server", "agent"):
        al[g].sort(key=lambda x: (not x["nonzero"], -x["value"]))
    for v in agents:
        host_drops = agent_drops.get(v.get("host") or "") or []
        v["internal_drops"] = host_drops[:8]
        v["internal_drop_count"] = len(host_drops)
    nz = sum(1 for g in al.values() for x in g if x["nonzero"])
    agent_internal = [x for x in internal_drops if x.get("group") == "agent"]
    agent_health = _build_agent_health(agents, vtap_rows, agent_internal, total_series)
    for v in agents:
        v.pop("_mem_series", None)
        v.pop("_mem_points", None)
    # ---- 瓶颈提示：CPU / load / 告警指标
    findings = []
    for v in servers:
        nm = v.get("host") or v.get("ip") or ""
        c = v.get("cpu")
        if c is not None:
            if c >= 80:
                findings.append({"level": "risk", "text": "服务器 %s 进程 CPU 使用率 %.1f%%（≥80%%）" % (nm, c)})
            elif c >= 60:
                findings.append({"level": "warn", "text": "服务器 %s 进程 CPU 使用率 %.1f%%（≥60%%）" % (nm, c)})
        ld = v.get("load1")
        if ld is not None:
            cores = v.get("cpu_cores")
            lpc = v.get("load_per_core")
            if cores and lpc is not None:
                if lpc >= 1.0:
                    findings.append({"level": "risk", "text": "服务器 %s load1 %.2f（%d 核，%.2f/核 ≥1.0）" % (nm, ld, cores, lpc)})
                elif lpc >= 0.5:
                    findings.append({"level": "warn", "text": "服务器 %s load1 %.2f（%d 核，%.2f/核 ≥0.5）" % (nm, ld, cores, lpc)})
            else:
                # 取不到真实核数时退回按 8 核对齐的绝对阈值
                if ld >= 8:
                    findings.append({"level": "risk", "text": "服务器 %s load1 %.2f（未取到 CPU 核数，按 8 核 ≥8）" % (nm, ld)})
                elif ld >= 4:
                    findings.append({"level": "warn", "text": "服务器 %s load1 %.2f（未取到 CPU 核数，按 8 核 ≥4）" % (nm, ld)})
    for v in agents:
        nm = v.get("host") or v.get("ip") or ""
        c = v.get("cpu")
        if c is not None:
            if c >= 80:
                findings.append({"level": "risk", "text": "采集器 %s 进程 CPU 使用率 %.1f%%（≥80%%）" % (nm, c)})
            elif c >= 60:
                findings.append({"level": "warn", "text": "采集器 %s 进程 CPU 使用率 %.1f%%（≥60%%）" % (nm, c)})
    for grp in ("server", "agent"):
        for a in al[grp]:
            if a["nonzero"]:
                findings.append({"level": "risk", "text": "告警指标 %s = %s" % (a["name"], ("%g" % a["value"]))})
    rh = agent_health.get("restarts") or {}
    if rh.get("count"):
        findings.append({"level": "warn",
                         "text": "%d 个采集器在窗口内重启" % rh["count"]})
    ch = agent_health.get("circuit_breakers") or {}
    if ch.get("count"):
        findings.append({"level": "risk",
                         "text": "%d 个采集器命中熔断 / 内存配额峰值" % ch["count"]})
    dh = agent_health.get("drops") or {}
    if dh.get("nic_agent_count"):
        findings.append({"level": "risk",
                         "text": "采集丢包：%d 个采集器网卡丢包" % dh["nic_agent_count"]})
    if dh.get("internal_count"):
        findings.append({"level": "risk",
                         "text": "数据丢包：告警分析-Agent %d 项丢弃指标非零" % dh["internal_count"]})
    maxcpu = None; maxhost = ""
    for v in servers + agents:
        if v.get("cpu") is not None and (maxcpu is None or v["cpu"] > maxcpu):
            maxcpu = v["cpu"]; maxhost = v.get("host") or v.get("ip") or ""
    ins = _build_env_inspection(
        servers, agents, al,
        gres(ctl_f), gres(ana_f), gres(vtap_f), gres(dom_f),
        gres(pcl_f), gres(pnd_f), gres(pex_f), gres(licinfo_f), gres(liccheck_f),
        agent_health, gres(maint_f), include_checks=include_checks)
    T.shutdown(wait=True)
    out = {
        "generated_at": int(time.time() * 1000), "range_minutes": minutes,
        "window": {"start": start * 1000, "end": end * 1000},
        "environment": {"id": env["id"], "name": env.get("name", env["id"]), "base": base_url(env)},
        "summary": {"servers": len(servers), "agents": len(agents), "alerts_nonzero": nz,
                    "max_cpu": maxcpu, "max_cpu_host": maxhost,
                    "alerts_total": len(_ENV_ALERT_DEFS)},
        "servers": servers, "agents": agents, "alerts": al, "findings": findings,
        "cloud": ins.get("cloud") or {}, "license": ins.get("license") or {},
    }
    if include_checks:
        out["inspection"] = ins
    return out


# ---------------------------------------------------- DeepFlow 依赖组件（开源组件监控）
# DeepFlow 的管理集群里，数据库 / 中间件 / 监控组件通常带有：
#   app:deepflow, component:mysql / redis / clickhouse / rabbitmq / grafana ...
# 这里从 DeepFlow 资源清单识别 DeepFlow 自己使用的组件，而不是把集群里其他业务的同名
# MySQL / Redis 也统计进来。Kubernetes 状态取 v2/pod-nodes + v2/pods。
_EV_DEP_DEFS = OrderedDict((
    ("mysql", "MySQL"),
    ("redis", "Redis"),
    ("clickhouse", "ClickHouse"),
    ("rabbitmq", "RabbitMQ"),
    ("grafana", "Grafana"),
    ("kafka", "Kafka"),
    ("zookeeper", "ZooKeeper"),
    ("elasticsearch", "Elasticsearch"),
    ("influxdb", "InfluxDB"),
    ("prometheus", "Prometheus"),
    ("minio", "MinIO"),
    ("etcd", "etcd"),
    ("kube-state-metrics", "Kube State Metrics"),
))
_EV_DEP_CORE = ("mysql", "redis", "clickhouse")
_EV_DEP_CACHE = OrderedDict()
_EV_DEP_CACHE_LOCK = threading.Lock()
_EV_DEP_LOCKS = {}
_EV_DEP_TTL = 60.0
_EV_DEP_CACHE_MAX = 16


def _ev_dep_parse_labels(raw):
    labels = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            labels[str(k).strip().lower()] = str(v).strip()
        return labels
    s = str(raw or "").strip()
    if not s:
        return labels
    if s.startswith("{"):
        try:
            j = json.loads(s)
            if isinstance(j, dict):
                for k, v in j.items():
                    labels[str(k).strip().lower()] = str(v).strip()
                return labels
        except Exception:
            pass
    for part in re.split(r",\s*", s):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        k = k.strip().lower()
        if k:
            labels[k] = v.strip()
    return labels


def _ev_dep_is_deepflow(labels):
    for k in ("app", "app.kubernetes.io/instance", "app.kubernetes.io/name"):
        if "deepflow" in str(labels.get(k) or "").lower():
            return True
    return False


def _ev_dep_component(labels):
    comp = str(labels.get("component")
               or labels.get("app.kubernetes.io/component")
               or labels.get("app.kubernetes.io/name") or "").strip().lower()
    return comp


def _ev_dep_pod(p, labels):
    state = _res_int(p.get("STATE"))
    if state == 1:
        state_label = "运行"
    elif state == 0:
        state_label = "异常"
    else:
        state_label = "未知"
    return {
        "name": _res_txt(p, "NAME") or "",
        "namespace": _res_txt(p, "POD_NAMESPACE_NAME") or "",
        "cluster": _res_txt(p, "POD_CLUSTER_NAME") or "",
        "node": _res_txt(p, "POD_NODE_NAME") or "",
        "ip": _res_txt(p, "POD_IP") or "",
        "group": _res_txt(p, "POD_GROUP_NAME") or "",
        "state": state if state in (0, 1) else None,
        "state_label": state_label,
        "labels": labels,
        "component": _ev_dep_component(labels),
        "is_deepflow": _ev_dep_is_deepflow(labels),
    }


def _ev_dep_pair(pod):
    return (pod.get("cluster") or "", pod.get("namespace") or "")


def _ev_dep_api(env, path):
    j = env_request(env, path)
    if isinstance(j, dict):
        st = j.get("OPT_STATUS")
        if st and st != "SUCCESS":
            raise ApiError((j.get("DESCRIPTION") or j.get("ERROR_MESSAGE")
                            or j.get("OPT_STATUS_CH") or st)[:300])
        return j.get("DATA")
    return j


def _build_env_dependency_snapshot(env):
    errors = []
    paths = (
        ("pods", "/api/deepflow-server/v2/pods"),
        ("nodes", "/api/deepflow-server/v2/pod-nodes"),
        ("clusters", "/api/deepflow-server/v2/pod-clusters"),
        ("ck", "/api/deepflow-server/v1/ck_version/"),
    )

    def fetch(item):
        key, path = item
        try:
            return key, _ev_dep_api(env, path), None
        except Exception as e:
            return key, None, str(e)[:300]

    got = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        for key, data, err in ex.map(fetch, paths):
            got[key] = data
            if err:
                errors.append({"source": key, "error": err})
    raw_pods = got.get("pods") if isinstance(got.get("pods"), list) else []
    raw_nodes = got.get("nodes") if isinstance(got.get("nodes"), list) else []
    raw_clusters = got.get("clusters") if isinstance(got.get("clusters"), list) else []
    raw_pods = [p for p in raw_pods if isinstance(p, dict) and not p.get("DELETED_AT")]
    raw_nodes = [p for p in raw_nodes if isinstance(p, dict) and not p.get("DELETED_AT")]
    raw_clusters = [p for p in raw_clusters if isinstance(p, dict) and not p.get("DELETED_AT")]
    pod_meta = [_ev_dep_pod(p, _ev_dep_parse_labels(p.get("LABEL"))) for p in raw_pods]
    management = set()
    method = ""
    server_pairs = set(_ev_dep_pair(p) for p in pod_meta
                       if p.get("component") == "deepflow-server")
    if server_pairs:
        management = server_pairs
        method = "component=deepflow-server"
    else:
        counts = Counter(_ev_dep_pair(p) for p in pod_meta
                         if p.get("is_deepflow")
                         and p.get("component") in _EV_DEP_DEFS)
        if counts:
            best = max(counts.values())
            management = set(k for k, v in counts.items() if v == best)
            method = "app=deepflow 的依赖组件（未发现 deepflow-server，取数量最多的命名空间）"
    clusters_used = sorted(set(pair[0] for pair in management if pair[0]))
    namespaces_used = sorted(set(pair[1] for pair in management if pair[1]))
    cluster_ids = set()
    for p in raw_pods:
        if _res_txt(p, "POD_CLUSTER_NAME") in clusters_used:
            cid = p.get("POD_CLUSTER_ID")
            if cid not in (None, ""):
                cluster_ids.add(str(cid))
    for c in raw_clusters:
        if (_res_txt(c, "NAME", "CLUSTER_NAME") in clusters_used):
            cid = c.get("ID")
            if cid not in (None, ""):
                cluster_ids.add(str(cid))

    # ---- Kubernetes 集群状态（管理集群的节点 / 全部 Pod）
    nodes = [n for n in raw_nodes
             if _res_txt(n, "POD_CLUSTER_NAME") in clusters_used]
    node_ready = [n for n in nodes if _res_int(n.get("STATE")) == 1]
    node_bad = [n for n in nodes if _res_int(n.get("STATE")) == 0]
    node_unknown = [n for n in nodes if _res_int(n.get("STATE")) not in (0, 1)]
    cluster_pods = [p for p in pod_meta if p.get("cluster") in clusters_used]
    pod_bad = [p for p in cluster_pods if p.get("state") == 0]
    pod_unknown = [p for p in cluster_pods if p.get("state") not in (0, 1)]
    k8s_state = "unknown"
    k8s_detail = ""
    versions = []
    for c in raw_clusters:
        if _res_txt(c, "NAME", "CLUSTER_NAME") in clusters_used:
            v = _res_txt(c, "VERSION")
            if v and v not in versions:
                versions.append(v)
    if not clusters_used:
        k8s_detail = "未从 DeepFlow 资源中找到 DeepFlow 管理集群（需要 DeepFlow 已同步自身所在 Kubernetes 集群）"
    elif (any(e.get("source") == "pods" for e in errors)
          and any(e.get("source") == "nodes" for e in errors)):
        k8s_detail = "DeepFlow 的 Pod / 节点资源接口均不可用，无法判断 Kubernetes 状态"
    elif node_bad or pod_bad:
        k8s_state = "bad"
        parts = []
        if node_bad:
            parts.append("NotReady 节点 " + "、".join(
                (_res_txt(n, "NAME", "HOSTNAME") or "?") for n in node_bad[:5]))
        if pod_bad:
            parts.append("异常 Pod %d 个（%s）" % (
                len(pod_bad), "、".join(
                    "%s/%s" % (p.get("namespace") or "?", p.get("name") or "?")
                    for p in pod_bad[:5])))
        k8s_detail = "；".join(parts)
    elif node_ready and not node_unknown and cluster_pods and not pod_unknown:
        k8s_state = "ok"
        k8s_detail = "节点 %d/%d Ready，Pod %d 个运行中" % (
            len(node_ready), len(nodes), len(cluster_pods))
    elif nodes and cluster_pods:
        k8s_state = "warn"
        k8s_detail = "节点 %d/%d Ready（状态未知 %d 个），Pod %d 个（状态未知 %d 个）" % (
            len(node_ready), len(nodes), len(node_unknown),
            len(cluster_pods), len(pod_unknown))
    elif nodes or cluster_pods:
        k8s_state = "warn"
        k8s_detail = "已识别管理集群，但节点 / Pod 资源不完整" + (
            "（节点 %d 个，Pod %d 个）" % (len(nodes), len(cluster_pods)))
    else:
        k8s_detail = "未获取到 DeepFlow 管理集群的节点和 Pod 信息"
    k8s = {
        "key": "kubernetes", "label": "Kubernetes",
        "state": k8s_state, "detail": k8s_detail,
        "clusters": clusters_used, "versions": versions,
        "nodes": {"total": len(nodes), "ready": len(node_ready),
                  "not_ready": [(_res_txt(n, "NAME", "HOSTNAME") or "") for n in node_bad],
                  "other": max(0, len(nodes) - len(node_ready) - len(node_bad))},
        "pods": {"total": len(cluster_pods), "running": len(cluster_pods) - len(pod_bad) - len(pod_unknown),
                 "abnormal": len(pod_bad),
                 "unknown": len(pod_unknown),
                 "abnormal_examples": [
                     "%s/%s" % (p.get("namespace") or "?", p.get("name") or "?")
                     for p in pod_bad[:10]]},
        "source": "DeepFlow v2/pod-nodes + v2/pods",
    }

    # ---- DeepFlow 使用的开源组件（只取管理集群 / 命名空间下 app:deepflow 的 Pod）
    dep_pods = []
    for p in pod_meta:
        if _ev_dep_pair(p) not in management:
            continue
        if not p.get("is_deepflow") or p.get("component") not in _EV_DEP_DEFS:
            continue
        dep_pods.append(p)
    by_key = {}
    for p in dep_pods:
        by_key.setdefault(p.get("component"), []).append(p)
    ck_version = got.get("ck") if isinstance(got.get("ck"), (str, int, float)) else ""
    ck_version = str(ck_version or "").strip()
    ck_err = ""
    for e in errors:
        if e.get("source") == "ck":
            ck_err = e.get("error") or ""
            break
    components = []
    for key, label in _EV_DEP_DEFS.items():
        pods = by_key.get(key) or []
        if not pods and key not in _EV_DEP_CORE:
            continue
        pods = sorted(pods, key=lambda x: (
            0 if x.get("state") == 0 else 1,
            str(x.get("name") or "").casefold()))
        bad = [p for p in pods if p.get("state") == 0]
        unknown = [p for p in pods if p.get("state") not in (0, 1)]
        state = "na"
        detail = ""
        if pods:
            if bad:
                state = "bad"
                detail = "%d 个 Pod，异常 %d 个" % (len(pods), len(bad))
            elif unknown:
                state = "unknown"
                detail = "%d 个 Pod，状态未知 %d 个" % (len(pods), len(unknown))
            else:
                state = "ok"
                detail = "%d 个 Pod 运行中" % len(pods)
            if key == "clickhouse":
                if ck_version:
                    detail += "；DeepFlow 查询引擎版本 %s" % ck_version
                elif ck_err:
                    if state == "ok":
                        state = "warn"
                    detail += "；v1/ck_version 失败：" + ck_err
        elif key == "clickhouse":
            if ck_version:
                state = "ok"
                detail = "未在 DeepFlow 组件命名空间发现 Pod；DeepFlow 查询引擎已连接 ClickHouse %s（可能为外部实例）" % ck_version
            else:
                state = "unknown"
                detail = "未发现 ClickHouse Pod；v1/ck_version 也未返回版本" + (
                    "：" + ck_err if ck_err else "")
        else:
            state = "na"
            detail = "未在 DeepFlow 组件命名空间发现 %s Pod（可能为外部实例或当前版本未使用）" % label
        component = {
            "key": key, "label": label, "state": state, "detail": detail,
            "pod_total": len(pods), "pod_ok": len(pods) - len(bad) - len(unknown),
            "pod_bad": len(bad), "pod_unknown": len(unknown),
            "pods": [{
                "name": p.get("name"), "namespace": p.get("namespace"),
                "cluster": p.get("cluster"), "node": p.get("node"),
                "ip": p.get("ip"), "group": p.get("group"),
                "state": p.get("state"), "state_label": p.get("state_label"),
            } for p in pods[:20]],
            "version": ck_version if key == "clickhouse" else "",
            "source": "DeepFlow Pod 标签（app:deepflow / component:%s）" % key,
        }
        if key == "clickhouse" and not pods and ck_version:
            component["source"] = "DeepFlow v1/ck_version（外部实例）"
        components.append(component)
    counts = {k: 0 for k in ("ok", "warn", "bad", "unknown", "na")}
    for c in components:
        counts[c.get("state")] = counts.get(c.get("state"), 0) + 1
    return {
        "environment": {"id": env.get("id"), "name": env.get("name") or env.get("id")},
        "generated_at": _opt_now_ms(),
        "management": {
            "clusters": clusters_used, "namespaces": namespaces_used,
            "method": method,
            "pod_count": len([p for p in pod_meta
                              if _ev_dep_pair(p) in management]),
        },
        "kubernetes": k8s,
        "components": components,
        "summary": {
            "total": len(components), "ok": counts["ok"], "warn": counts["warn"],
            "bad": counts["bad"], "unknown": counts["unknown"], "na": counts["na"],
        },
        "errors": errors,
        "notes": [
            "自动识别方式：DeepFlow v2/pods 中 app:deepflow 且带 component:* 标签的 Pod，并限定在存在 component=deepflow-server 的集群 / 命名空间；不会把集群里其他业务的同名 MySQL / Redis 计入。",
            "Kubernetes 状态来自 DeepFlow 的 v2/pod-nodes 与 v2/pods；不依赖额外的 kubectl / SSH。",
            "MySQL / Redis 等只显示 Pod 运行状态，不代表 SQL / Redis 连接可用；ClickHouse 另通过 v1/ck_version 验证查询引擎连接。",
            "未发现的组件可能是外部实例，或当前 DeepFlow 版本未使用 / 命名空间未标注；自动发现结果不会到集群外探测。",
        ],
    }


def _cm_component_cleaned(key, body, existing=None):
    if key not in _EV_DEP_DEFS and key != "kubernetes":
        raise ApiError("未知组件：%s" % key)
    body = body if isinstance(body, dict) else {}
    existing = existing if isinstance(existing, dict) else {}
    mode = _cm_txt(body.get("mode") if "mode" in body else existing.get("mode"), 30)
    if mode and mode not in _CM_MODES:
        raise ApiError("访问方式无效：%s" % mode)
    def pick(name, maxlen):
        v = body.get(name) if name in body else existing.get(name)
        return _cm_txt(v, maxlen)
    out = {
        "mode": mode,
        "namespace": pick("namespace", 253),
        "pod": pick("pod", 253),
        "container": pick("container", 253),
        "command": pick("command", 4000),
        "ssh_host": pick("ssh_host", 253),
        "ssh_user": pick("ssh_user", 64),
        "enabled": _cm_bool(
            body.get("enabled") if "enabled" in body else existing.get("enabled"), False),
        "updated_at": _opt_now_ms(),
    }
    if out["ssh_host"] and not re.match(r"^[A-Za-z0-9._:\-\[\]]{1,253}$", out["ssh_host"]):
        raise ApiError("组件执行的 SSH 主机格式无效")
    if out["ssh_user"] and not re.match(r"^[A-Za-z0-9._-]{1,64}$", out["ssh_user"]):
        raise ApiError("组件执行的 SSH 用户名格式无效")
    port_raw = body.get("ssh_port") if "ssh_port" in body else existing.get("ssh_port")
    if port_raw in (None, ""):
        out["ssh_port"] = None
    else:
        try:
            out["ssh_port"] = _cm_as_int(port_raw, 22, 1, 65535)
        except Exception:
            raise ApiError("组件执行的 SSH 端口必须是数字")
    if "\n" in out["ssh_host"] or "\n" in out["pod"] or "\n" in out["namespace"]:
        raise ApiError("主机 / 命名空间 / Pod 字段不能包含换行")
    return out


def _cm_save_access(env, body):
    env_id = str(env.get("id") or "")
    with _CM_LOCK:
        envs = _CM_STORE.setdefault("envs", {})
        rec = envs.setdefault(env_id, {})
        clean = _cm_access_cleaned(env, body, rec.get("access") or {})
        rec["access"] = clean
        rec["updated_at"] = _opt_now_ms()
        _cm_store_save_locked()
    return clean


def _cm_save_component(env, key, body):
    env_id = str(env.get("id") or "")
    with _CM_LOCK:
        envs = _CM_STORE.setdefault("envs", {})
        rec = envs.setdefault(env_id, {})
        comps = rec.setdefault("components", {})
        clean = _cm_component_cleaned(key, body, comps.get(key) or {})
        comps[key] = clean
        rec["updated_at"] = _opt_now_ms()
        results = _CM_STORE.setdefault("results", {}).setdefault(env_id, {})
        results.pop(key, None)
        _cm_store_save_locked()
    return clean


def _cm_execute(env, key, dep, cfg, access, source):
    t0 = time.time()
    mode = (cfg or {}).get("mode") or "ssh"
    command = (cfg or {}).get("command") or ""
    host = _cm_txt((cfg or {}).get("ssh_host"), 253)
    user = _cm_txt((cfg or {}).get("ssh_user"), 64) or "root"
    port = _cm_as_int((cfg or {}).get("ssh_port"), 22, 1, 65535)
    result = {
        "at": _opt_now_ms(), "ok": False, "exit_code": None,
        "stdout": "", "stderr": "", "elapsed_ms": 0,
        "mode": mode, "mode_label": _CM_MODE_LABELS.get(mode, mode),
        "command": command, "source": source, "target": "",
        "error": "", "truncated": False,
    }
    try:
        if not command.strip():
            raise ApiError("未配置状态命令")
        if not host:
            raise ApiError("未配置 SSH 执行主机（页面「访问配置」或组件级 SSH 主机）")
        if not re.match(r"^[A-Za-z0-9._:\-\[\]]{1,253}$", host):
            raise ApiError("SSH 执行主机格式无效：%s" % host)
        if not re.match(r"^[A-Za-z0-9._-]{1,64}$", user):
            raise ApiError("SSH 用户名格式无效：%s" % user)
        if mode in ("kubectl", "kubectl_exec"):
            kube = {
                "kubectl": access.get("kubectl") or "kubectl",
                "kubeconfig": access.get("kubeconfig") or "",
                "context": access.get("context") or "",
            }
            if mode == "kubectl":
                try:
                    args = shlex.split(command)
                except Exception as e:
                    raise ApiError("命令参数解析失败：%s" % e)
                if args and os.path.basename(args[0]) == "kubectl":
                    args = args[1:]
                if not args:
                    raise ApiError("kubectl 模式需要 kubectl 参数，例如 get nodes -o wide")
                remote_cmd = _inspection_kube_command(kube, args)
                result["target"] = "kubectl " + " ".join(args)
            else:
                pod = (cfg or {}).get("pod") or (cfg or {}).get("pod_auto") or ""
                namespace = (cfg or {}).get("namespace") or ""
                if not pod:
                    raise ApiError("没有可用的组件 Pod；请配置 Pod 或确认 DeepFlow 能发现该组件")
                if not namespace:
                    raise ApiError("缺少 Kubernetes 命名空间")
                args = ["-n", namespace, "exec", pod]
                container = (cfg or {}).get("container") or ""
                if container:
                    args += ["-c", container]
                args += ["--", "sh", "-c", command]
                remote_cmd = _inspection_kube_command(kube, args)
                result["target"] = "%s/%s" % (namespace, pod)
                if container:
                    result["target"] += "（容器 %s）" % container
        else:
            remote_cmd = command
            result["target"] = "SSH %s" % host
        res = _inspection_ssh_exec(
            host, user, port, remote_cmd, timeout=30, max_stdout=60000)
        result["elapsed_ms"] = res.get("elapsed_ms") or 0
        result["exit_code"] = res.get("exit_code")
        result["ok"] = bool(res.get("ok")) and res.get("exit_code") == 0
        result["stdout"] = (res.get("stdout") or "")[:_CM_OUTPUT_LIMIT]
        result["stderr"] = (res.get("stderr") or "")[:_CM_OUTPUT_LIMIT]
        result["truncated"] = bool(res.get("truncated"))
        if not result["ok"]:
            result["error"] = (
                result["stderr"] or result["stdout"] or
                ("退出码 %s" % result["exit_code"] if res.get("exit_code") is not None else "")
            )[:1000]
    except ApiError as e:
        result["error"] = str(e)[:1000]
    except Exception as e:
        result["error"] = str(e)[:1000]
    if not result["elapsed_ms"]:
        result["elapsed_ms"] = int((time.time() - t0) * 1000)
    return result


def _cm_collect_env(env, keys=None, source="manual"):
    env_id = str(env.get("id") or "")
    with _CM_RUN_LOCK:
        if env_id in _CM_RUNNING:
            raise ApiError("当前环境已有组件采集任务在执行，请稍后再试")
        _CM_RUNNING.add(env_id)
    try:
        dep_snap, _ = build_env_dependencies(env)
        dep_by_key = {}
        for c in dep_snap.get("components") or []:
            if isinstance(c, dict) and c.get("key"):
                dep_by_key[c["key"]] = c
        k8s_dep = dep_snap.get("kubernetes") or {}
        rec = _cm_env_record(env_id)
        stored = rec.get("components") if isinstance(rec.get("components"), dict) else {}
        access = _cm_access_view(env)
        keys = list(keys or [])
        if not keys:
            keys = [k for k, v in stored.items()
                    if isinstance(v, dict) and _cm_bool(v.get("enabled"), False)]
        if not keys:
            return {}
        clean_keys = []
        for k in keys:
            k = _cm_txt(k, 80)
            if k and k not in clean_keys:
                clean_keys.append(k)
        for k in clean_keys:
            if k not in _EV_DEP_DEFS and k != "kubernetes":
                raise ApiError("未知组件：%s" % k)

        def one(key):
            if key == "kubernetes":
                dep = {
                    "key": "kubernetes", "label": "Kubernetes",
                    "state": k8s_dep.get("state") or "unknown",
                    "pod_total": 0, "pod_ok": 0, "pod_bad": 0,
                    "pods": [], "detail": k8s_dep.get("detail") or "",
                }
            else:
                dep = dict(dep_by_key.get(key) or {})
            cfg = _cm_component_effective(env, key, dep, stored.get(key) or {}, access)
            return key, _cm_execute(env, key, dep, cfg, access, source)

        results = {}
        with ThreadPoolExecutor(max_workers=min(4, len(clean_keys))) as ex:
            futs = [ex.submit(one, k) for k in clean_keys]
            for f in futs:
                try:
                    key, result = f.result()
                    results[key] = result
                except Exception as e:
                    pass
        with _CM_LOCK:
            allres = _CM_STORE.setdefault("results", {})
            er = allres.setdefault(env_id, {})
            for key, result in results.items():
                er[key] = result
            if source == "auto":
                envs = _CM_STORE.setdefault("envs", {})
                er2 = envs.setdefault(env_id, {})
                er2["last_auto_at"] = _opt_now_ms()
            _cm_store_save_locked()
        return results
    finally:
        with _CM_RUN_LOCK:
            _CM_RUNNING.discard(env_id)


def _cm_auto_loop():
    time.sleep(15)
    while True:
        try:
            with _CM_LOCK:
                env_ids = list((_CM_STORE.get("envs") or {}).keys())
            for env_id in env_ids:
                rec = _cm_env_record(env_id)
                access = (rec.get("access") or {})
                if not _cm_bool(access.get("auto_enabled"), False):
                    continue
                interval = _cm_as_int(
                    access.get("interval_seconds"), _CM_DEFAULT_INTERVAL,
                    _CM_MIN_INTERVAL, _CM_MAX_INTERVAL)
                last = rec.get("last_auto_at") or 0
                if last and _opt_now_ms() - last < interval * 1000:
                    continue
                stored = rec.get("components") if isinstance(rec.get("components"), dict) else {}
                if not any(isinstance(v, dict) and _cm_bool(v.get("enabled"), False)
                           for v in stored.values()):
                    continue
                env = find_env(env_id)
                if not env or str(env.get("id") or "") != str(env_id):
                    continue
                try:
                    _cm_collect_env(env, None, source="auto")
                except Exception:
                    pass
        except Exception:
            pass
        time.sleep(20)


def build_env_dependencies(env, refresh=False):
    """返回 (snapshot, cache_hit)。仅缓存成功构建的快照 60 秒。"""
    eid = env.get("id") or ""
    key = (eid, _CACHE_CFG_VER)
    now = time.time()
    with _EV_DEP_CACHE_LOCK:
        item = _EV_DEP_CACHE.get(key)
        if item and not refresh and item["exp"] > now:
            _EV_DEP_CACHE.move_to_end(key)
            return item["snap"], True
    with _EV_DEP_CACHE_LOCK:
        lock = _EV_DEP_LOCKS.get(eid)
        if lock is None:
            lock = threading.Lock()
            _EV_DEP_LOCKS[eid] = lock
    with lock:
        with _EV_DEP_CACHE_LOCK:
            item = _EV_DEP_CACHE.get(key)
            if item and not refresh and item["exp"] > time.time():
                return item["snap"], True
        snap = _build_env_dependency_snapshot(env)
        with _EV_DEP_CACHE_LOCK:
            _EV_DEP_CACHE[key] = {"exp": time.time() + _EV_DEP_TTL, "snap": snap}
            _EV_DEP_CACHE.move_to_end(key)
            while len(_EV_DEP_CACHE) > _EV_DEP_CACHE_MAX:
                _EV_DEP_CACHE.popitem(last=False)
        return snap, False


# ---------------------------------------------------- 开源组件监控（独立功能）
# DeepFlow 管理集群中由 DeepFlow 使用的组件，除了看 Pod 状态，还要按页面配置的
# 访问方式到组件内部执行命令行查询（MySQL / Redis / ClickHouse / RabbitMQ / Grafana /
# Kubernetes 等），把命令输出与退出码展示出来。访问配置和最近结果存在
# DATA_DIR/component_monitor.json；默认不开启后台采集。
_CM_FILE = os.path.join(DATA_DIR, "component_monitor.json")
_CM_LOCK = threading.RLock()
_CM_RUN_LOCK = threading.Lock()
_CM_RUNNING = set()
_CM_DEFAULT_INTERVAL = 300
_CM_MIN_INTERVAL = 30
_CM_MAX_INTERVAL = 86400
_CM_OUTPUT_LIMIT = 40000
_CM_MODES = ("kubectl_exec", "kubectl", "ssh")
_CM_MODE_LABELS = {
    "kubectl_exec": "kubectl exec（SSH 到执行节点，进入 Pod 执行命令）",
    "kubectl": "kubectl（SSH 到执行节点，执行 kubectl 参数）",
    "ssh": "SSH 命令行（在目标主机执行完整 shell 命令）",
}
_CM_DEFAULT_COMMANDS = {
    "kubernetes": {
        "kubectl": "get nodes -o wide",
        "ssh": "kubectl get nodes -o wide",
    },
    "mysql": {
        "kubectl_exec": 'mysql -uroot -p"$MYSQL_ROOT_PASSWORD" -N -B -e "SELECT VERSION() AS version, @@hostname AS host, @@uptime AS uptime_seconds, @@threads_connected AS threads_connected, @@max_connections AS max_connections, @@read_only AS read_only"',
        "ssh": 'mysql -N -B -e "SELECT VERSION() AS version, @@hostname AS host, @@uptime AS uptime_seconds, @@threads_connected AS threads_connected, @@max_connections AS max_connections, @@read_only AS read_only"',
    },
    "redis": {
        "kubectl_exec": "redis-cli info server; redis-cli info clients; redis-cli info memory",
        "ssh": "redis-cli info server; redis-cli info clients; redis-cli info memory",
    },
    "clickhouse": {
        "kubectl_exec": 'clickhouse-client --query "SELECT version() AS version, uptime() AS uptime_seconds, (SELECT count() FROM system.processes) AS active_queries"',
        "ssh": 'clickhouse-client --query "SELECT version() AS version, uptime() AS uptime_seconds, (SELECT count() FROM system.processes) AS active_queries"',
    },
    "rabbitmq": {
        "kubectl_exec": "rabbitmq-diagnostics -q ping",
        "ssh": "rabbitmq-diagnostics -q ping",
    },
    "grafana": {
        "kubectl_exec": "wget -qO- http://127.0.0.1:3000/api/health",
        "ssh": "wget -qO- http://127.0.0.1:3000/api/health",
    },
    "kube-state-metrics": {
        "kubectl_exec": "wget -qO- http://127.0.0.1:8080/metrics | head -20",
        "ssh": "wget -qO- http://127.0.0.1:8080/metrics | head -20",
    },
    "kafka": {
        "kubectl_exec": "kafka-broker-api-versions.sh --bootstrap-server localhost:9092 | head -20",
        "ssh": "kafka-broker-api-versions.sh --bootstrap-server localhost:9092 | head -20",
    },
    "zookeeper": {
        "kubectl_exec": "echo ruok | nc 127.0.0.1 2181",
        "ssh": "echo ruok | nc 127.0.0.1 2181",
    },
    "elasticsearch": {
        "kubectl_exec": "wget -qO- 'http://127.0.0.1:9200/_cluster/health?pretty'",
        "ssh": "wget -qO- 'http://127.0.0.1:9200/_cluster/health?pretty'",
    },
    "influxdb": {
        "kubectl_exec": "wget -qO- http://127.0.0.1:8086/health",
        "ssh": "wget -qO- http://127.0.0.1:8086/health",
    },
    "prometheus": {
        "kubectl_exec": "wget -qO- http://127.0.0.1:9090/-/healthy",
        "ssh": "wget -qO- http://127.0.0.1:9090/-/healthy",
    },
    "minio": {
        "kubectl_exec": "wget -qO- http://127.0.0.1:9000/minio/health/live",
        "ssh": "wget -qO- http://127.0.0.1:9000/minio/health/live",
    },
    "etcd": {
        "kubectl_exec": "etcdctl endpoint health",
        "ssh": "etcdctl endpoint health",
    },
}


def _cm_txt(v, maxlen=300):
    return str(v if v is not None else "").strip()[:maxlen]


def _cm_bool(v, default=False):
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on", "y"):
        return True
    if s in ("0", "false", "no", "off", "n", ""):
        return False
    return default


def _cm_as_int(v, default, low, high):
    try:
        n = int(v)
    except Exception:
        n = default
    return max(low, min(high, n))


def _cm_store_load():
    data = {"version": 1, "envs": {}, "results": {}}
    try:
        with open(_CM_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            if isinstance(raw.get("envs"), dict):
                data["envs"] = raw.get("envs") or {}
            if isinstance(raw.get("results"), dict):
                data["results"] = raw.get("results") or {}
    except Exception:
        pass
    return data


def _cm_store_save_locked():
    tmp = _CM_FILE + ".tmp"
    payload = {
        "version": 1, "envs": _CM_STORE.get("envs") or {},
        "results": _CM_STORE.get("results") or {},
        "updated_at": int(time.time() * 1000),
    }
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    os.replace(tmp, _CM_FILE)


def _cm_store_save():
    with _CM_LOCK:
        try:
            _cm_store_save_locked()
        except Exception:
            pass


def _cm_env_record(env_id):
    with _CM_LOCK:
        rec = (_CM_STORE.get("envs") or {}).get(str(env_id or "")) or {}
        return json.loads(json.dumps(rec)) if rec else {}


def _cm_access_defaults(env):
    ssh = _inspection_ssh_config(env)
    kube = _inspection_kube_config(env)
    host = _cm_txt(env.get("kubeHost"), 253)
    if not host and ssh.get("extra_hosts"):
        host = ssh["extra_hosts"][0]
    return {
        "ssh_host": host, "ssh_user": ssh.get("user") or "root",
        "ssh_port": ssh.get("port") or 22,
        "kubectl": kube.get("kubectl") or "kubectl",
        "kubeconfig": kube.get("kubeconfig") or "/root/.kube/config",
        "context": kube.get("context") or "",
        "auto_enabled": False, "interval_seconds": _CM_DEFAULT_INTERVAL,
    }


def _cm_access_cleaned(env, body, existing=None):
    existing = existing if isinstance(existing, dict) else {}
    defaults = _cm_access_defaults(env)
    body = body if isinstance(body, dict) else {}
    out = {}
    for key, maxlen in (("ssh_host", 253), ("ssh_user", 64),
                        ("kubectl", 500), ("kubeconfig", 500), ("context", 200)):
        if key in body:
            out[key] = _cm_txt(body.get(key), maxlen)
        else:
            out[key] = _cm_txt(existing.get(key, defaults.get(key)), maxlen)
    if "ssh_port" in body:
        out["ssh_port"] = _cm_as_int(body.get("ssh_port"), defaults["ssh_port"], 1, 65535)
    else:
        out["ssh_port"] = _cm_as_int(existing.get("ssh_port", defaults["ssh_port"]),
                                    defaults["ssh_port"], 1, 65535)
    if "auto_enabled" in body:
        out["auto_enabled"] = _cm_bool(body.get("auto_enabled"), False)
    else:
        out["auto_enabled"] = _cm_bool(existing.get("auto_enabled"), False)
    if "interval_seconds" in body:
        out["interval_seconds"] = _cm_as_int(
            body.get("interval_seconds"), defaults["interval_seconds"],
            _CM_MIN_INTERVAL, _CM_MAX_INTERVAL)
    else:
        out["interval_seconds"] = _cm_as_int(
            existing.get("interval_seconds", defaults["interval_seconds"]),
            defaults["interval_seconds"], _CM_MIN_INTERVAL, _CM_MAX_INTERVAL)
    if out["ssh_host"] and not re.match(r"^[A-Za-z0-9._:\-\[\]]{1,253}$", out["ssh_host"]):
        raise ApiError("SSH 执行主机格式无效")
    if out["ssh_user"] and not re.match(r"^[A-Za-z0-9._-]{1,64}$", out["ssh_user"]):
        raise ApiError("SSH 用户名格式无效")
    for key, label in (("kubectl", "kubectl 路径"), ("kubeconfig", "kubeconfig 路径"),
                       ("context", "context")):
        if "\n" in out[key] or "\r" in out[key]:
            raise ApiError("%s不能包含换行" % label)
    if out["kubeconfig"] and not out["kubeconfig"].startswith("/"):
        raise ApiError("kubeconfig 路径必须是执行节点上的绝对路径")
    return out


def _cm_access_view(env):
    rec = _cm_env_record(env.get("id"))
    stored = rec.get("access") if isinstance(rec.get("access"), dict) else {}
    defaults = _cm_access_defaults(env)
    out = dict(defaults)
    for key in ("ssh_host", "ssh_user", "ssh_port", "kubectl", "kubeconfig",
                "context", "auto_enabled", "interval_seconds"):
        if key in stored:
            out[key] = stored.get(key)
    if not out.get("ssh_host"):
        out["ssh_host"] = defaults.get("ssh_host") or ""
    if not out.get("ssh_user"):
        out["ssh_user"] = defaults.get("ssh_user") or "root"
    out["auto_enabled"] = _cm_bool(out.get("auto_enabled"), False)
    out["interval_seconds"] = _cm_as_int(
        out.get("interval_seconds"), _CM_DEFAULT_INTERVAL,
        _CM_MIN_INTERVAL, _CM_MAX_INTERVAL)
    out["saved"] = bool(stored)
    out["defaults"] = defaults
    return out


def _cm_labels():
    out = dict(_EV_DEP_DEFS)
    out["kubernetes"] = "Kubernetes"
    return out


def _cm_default_mode(key, dep):
    if key == "kubernetes":
        return "kubectl"
    if dep and dep.get("pod_total"):
        return "kubectl_exec"
    return "ssh"


def _cm_default_command(key, mode):
    return (_CM_DEFAULT_COMMANDS.get(key) or {}).get(mode) or ""


def _cm_pick_pod(dep, namespace=""):
    pods = (dep or {}).get("pods") or []
    if namespace:
        pods = [p for p in pods if p.get("namespace") == namespace]
    for p in pods:
        if p.get("state") == 1:
            return p
    return pods[0] if pods else None


def _cm_component_effective(env, key, dep, stored, access):
    stored = stored if isinstance(stored, dict) else {}
    mode_default = _cm_default_mode(key, dep)
    mode = _cm_txt(stored.get("mode"), 30) or mode_default
    if mode not in _CM_MODES:
        mode = mode_default
    pod_auto = _cm_pick_pod(dep, _cm_txt(stored.get("namespace"), 253))
    namespace = _cm_txt(stored.get("namespace"), 253)
    if not namespace and pod_auto:
        namespace = _cm_txt(pod_auto.get("namespace"), 253)
    pod = _cm_txt(stored.get("pod"), 253)
    container = _cm_txt(stored.get("container"), 253)
    command = _cm_txt(stored.get("command"), 4000)
    if not command:
        command = _cm_default_command(key, mode)
    ssh_host = _cm_txt(stored.get("ssh_host"), 253) or access.get("ssh_host") or ""
    ssh_user = _cm_txt(stored.get("ssh_user"), 64) or access.get("ssh_user") or "root"
    try:
        ssh_port = int(stored.get("ssh_port") or access.get("ssh_port") or 22)
    except Exception:
        ssh_port = 22
    return {
        "mode": mode, "mode_default": mode_default,
        "command": command, "command_default": _cm_default_command(key, mode),
        "namespace": namespace, "pod": pod, "pod_auto": (pod_auto or {}).get("name") or "",
        "pod_auto_namespace": (pod_auto or {}).get("namespace") or "",
        "container": container,
        "ssh_host": ssh_host, "ssh_user": ssh_user, "ssh_port": max(1, min(65535, ssh_port)),
        "namespace_override": _cm_txt(stored.get("namespace"), 253),
        "pod_override": _cm_txt(stored.get("pod"), 253),
        "container_override": _cm_txt(stored.get("container"), 253),
        "ssh_host_override": _cm_txt(stored.get("ssh_host"), 253),
        "ssh_user_override": _cm_txt(stored.get("ssh_user"), 64),
        "ssh_port_override": stored.get("ssh_port"),
        "enabled": _cm_bool(stored.get("enabled"), False) if stored else False,
        "configured": bool(stored),
        "updated_at": stored.get("updated_at") or 0,
        "modes": [{"id": m, "label": _CM_MODE_LABELS[m]} for m in _CM_MODES],
    }


def _cm_store_component(env, key, item):
    env_id = str(env.get("id") or "")
    with _CM_LOCK:
        envs = _CM_STORE.setdefault("envs", {})
        rec = envs.setdefault(env_id, {})
        comps = rec.setdefault("components", {})
        comps[key] = item
        rec["updated_at"] = int(time.time() * 1000)
        _cm_store_save_locked()


def _cm_get_result(env_id, key):
    with _CM_LOCK:
        res = (((_CM_STORE.get("results") or {}).get(str(env_id or "")) or {})
               .get(key))
        return json.loads(json.dumps(res)) if isinstance(res, dict) else None


def _cm_put_result(env_id, key, result):
    with _CM_LOCK:
        allres = _CM_STORE.setdefault("results", {})
        er = allres.setdefault(str(env_id or ""), {})
        er[key] = result
        _cm_store_save_locked()


def _cm_view(env, refresh=False):
    dep_snap, _ = build_env_dependencies(env, refresh=refresh)
    rec = _cm_env_record(env.get("id"))
    access = _cm_access_view(env)
    stored_comps = rec.get("components") if isinstance(rec.get("components"), dict) else {}
    labels = _cm_labels()
    dep_by_key = {}
    for c in dep_snap.get("components") or []:
        if isinstance(c, dict) and c.get("key"):
            dep_by_key[c["key"]] = c
    k8s_dep = dep_snap.get("kubernetes") or {}
    keys = ["kubernetes"]
    for key in _EV_DEP_DEFS:
        if key in dep_by_key or key in stored_comps:
            keys.append(key)
    components = []
    for key in keys:
        stored = stored_comps.get(key) if isinstance(stored_comps.get(key), dict) else {}
        if key == "kubernetes":
            dep = {
                "key": "kubernetes", "label": "Kubernetes",
                "state": k8s_dep.get("state") or "unknown",
                "pod_total": ((k8s_dep.get("pods") or {}).get("total") or 0),
                "pod_ok": ((k8s_dep.get("pods") or {}).get("running") or 0),
                "pod_bad": ((k8s_dep.get("pods") or {}).get("abnormal") or 0),
                "pods": [],
                "detail": k8s_dep.get("detail") or "",
                "clusters": k8s_dep.get("clusters") or [],
                "versions": k8s_dep.get("versions") or [],
                "nodes": k8s_dep.get("nodes") or {},
            }
        else:
            dep = dict(dep_by_key.get(key) or {
                "key": key, "label": labels.get(key, key), "state": "na",
                "pod_total": 0, "pod_ok": 0, "pod_bad": 0, "pods": [], "detail": "",
            })
        cfg = _cm_component_effective(env, key, dep, stored, access)
        result = _cm_get_result(env.get("id"), key)
        item = {
            "key": key,
            "label": "Kubernetes" if key == "kubernetes" else (dep.get("label") or labels.get(key, key)),
            "pod_state": dep.get("state") or "na",
            "pod_total": dep.get("pod_total") or 0,
            "pod_ok": dep.get("pod_ok") or 0,
            "pod_bad": dep.get("pod_bad") or 0,
            "pod_detail": dep.get("detail") or "",
            "pods": dep.get("pods") or [],
            "detail": dep.get("detail") or "",
            "clusters": dep.get("clusters") or [],
            "versions": dep.get("versions") or [],
            "nodes": dep.get("nodes") or {},
            "config": cfg,
            "default_commands": dict(_CM_DEFAULT_COMMANDS.get(key) or {}),
            "result": result,
        }
        components.append(item)
    kpis = {
        "components": len(components),
        "pod_ok": len([c for c in components if c["pod_state"] == "ok"]),
        "pod_bad": len([c for c in components if c["pod_state"] == "bad"]),
        "pod_unknown": len([c for c in components
                            if c["pod_state"] not in ("ok", "bad")]),
        "internal_ok": len([c for c in components if c.get("result")
                            and c["result"].get("ok")]),
        "internal_bad": len([c for c in components if c.get("result")
                             and not c["result"].get("ok")]),
        "internal_none": len([c for c in components if not c.get("result")]),
        "configured": len([c for c in components if c["config"]["configured"]]),
        "enabled": len([c for c in components if c["config"]["enabled"]]),
    }
    last_auto = rec.get("last_auto_at") or 0
    auto = {
        "enabled": bool(access.get("auto_enabled")),
        "interval_seconds": access.get("interval_seconds") or _CM_DEFAULT_INTERVAL,
        "last_auto_at": last_auto,
        "next_auto_at": (last_auto + (access.get("interval_seconds") or _CM_DEFAULT_INTERVAL) * 1000)
        if last_auto else 0,
        "running": str(env.get("id") or "") in _CM_RUNNING,
    }
    return {
        "environment": {"id": env.get("id"), "name": env.get("name") or env.get("id")},
        "generated_at": _opt_now_ms(),
        "access": access,
        "auto": auto,
        "components": components,
        "kpis": kpis,
        "management": dep_snap.get("management") or {},
        "dependency_errors": dep_snap.get("errors") or [],
        "notes": [
            "Pod 状态仍来自 DeepFlow 资源清单（app:deepflow 标签，限定 DeepFlow 管理集群 / 命名空间）；它不依赖下面的命令访问方式。",
            "内部状态来自页面配置的命令行结果：退出码 0 记为采集成功，输出原文与退出码会保留；命令输出属于什么含义由你配置的命令决定。",
            "kubectl_exec / kubectl 模式会先从工作台通过免密 SSH 登录执行主机，再调用 kubectl（需要执行主机上有 kubeconfig 或页面配置的 kubeconfig 路径）；SSH 模式直接在执行主机执行完整 shell 命令。",
            "后台采集默认关闭；开启后按访问配置的间隔仅采集勾选了「启用」的组件，结果保存到 component_monitor.json。",
        ],
    }


_CM_STORE = _cm_store_load()
# ---------------------------------------------------- 资源资产清单（云资源 / Kubernetes / 采集器）
# 数据来自 deepflow-server 的资源清单接口（v2 资源列表 + v1 vtaps）。这些接口返回当前
# 资源快照，不是时间序列，所以资源资产清单页不提供时间范围选择；可选环境、刷新并展示生成时间。
# 所有列表都会过滤 DELETED_AT 非空的软删除记录，与 DeepFlow 控制台资源页保持一致。
_RESOURCE_TYPES = [
    {"key": "domains", "label": "云平台", "group": "platform", "inventory": False,
     "path": "/api/deepflow-server/v2/domains"},
    {"key": "regions", "label": "区域", "group": "platform", "inventory": False,
     "path": "/api/deepflow-server/v2/regions"},
    {"key": "azs", "label": "可用区", "group": "platform", "inventory": False,
     "path": "/api/deepflow-server/v2/azs"},
    {"key": "epcs", "label": "VPC / EPC", "group": "network", "inventory": True,
     "path": "/api/deepflow-server/v2/epcs"},
    {"key": "subnets", "label": "子网", "group": "network", "inventory": True,
     "path": "/api/deepflow-server/v2/subnets"},
    {"key": "routers", "label": "路由器", "group": "network", "inventory": True,
     "path": "/api/deepflow-server/v2/routers"},
    {"key": "lbs", "label": "负载均衡", "group": "network", "inventory": True,
     "path": "/api/deepflow-server/v2/lbs"},
    {"key": "nat_gateways", "label": "NAT 网关", "group": "network", "inventory": True,
     "path": "/api/deepflow-server/v2/nat-gateways"},
    {"key": "rds", "label": "RDS 实例", "group": "data", "inventory": True,
     "path": "/api/deepflow-server/v2/rds-instances"},
    {"key": "redis", "label": "Redis 实例", "group": "data", "inventory": True,
     "path": "/api/deepflow-server/v2/redis-instances"},
    {"key": "vms", "label": "云主机", "group": "compute", "inventory": True,
     "path": "/api/deepflow-server/v2/vms"},
    {"key": "hosts", "label": "宿主机", "group": "compute", "inventory": True,
     "path": "/api/deepflow-server/v2/hosts"},
    {"key": "pod_clusters", "label": "容器集群", "group": "k8s", "inventory": True,
     "path": "/api/deepflow-server/v2/pod-clusters"},
    {"key": "pod_nodes", "label": "容器节点", "group": "k8s", "inventory": True,
     "path": "/api/deepflow-server/v2/pod-nodes"},
    {"key": "pod_namespaces", "label": "命名空间", "group": "k8s", "inventory": True,
     "path": "/api/deepflow-server/v2/pod-namespaces"},
    {"key": "pod_groups", "label": "工作负载", "group": "k8s", "inventory": True,
     "path": "/api/deepflow-server/v2/pod-groups"},
    {"key": "pod_replica_sets", "label": "副本集", "group": "k8s", "inventory": True,
     "path": "/api/deepflow-server/v2/pod-replica-sets"},
    {"key": "pods", "label": "Pod", "group": "k8s", "inventory": True,
     "path": "/api/deepflow-server/v2/pods"},
    {"key": "pod_services", "label": "K8s 服务", "group": "k8s", "inventory": True,
     "path": "/api/deepflow-server/v2/pod-services"},
    {"key": "pod_ingresses", "label": "Ingress", "group": "k8s", "inventory": True,
     "path": "/api/deepflow-server/v2/pod-ingresses"},
    {"key": "processes", "label": "进程", "group": "runtime", "inventory": True,
     "path": "/api/deepflow-server/v2/processes/"},
    {"key": "vinterfaces", "label": "网卡", "group": "runtime", "inventory": True,
     "path": "/api/deepflow-server/v2/vinterfaces"},
    {"key": "vtaps", "label": "采集器", "group": "agent", "inventory": True,
     "path": "/api/deepflow-server/v1/vtaps/"},
]
_RESOURCE_TYPE_MAP = {x["key"]: x for x in _RESOURCE_TYPES}
# 资源清单的展示顺序：先计算 / Kubernetes，再网络 / 数据 / 运行时 / 采集器。
_RESOURCE_INVENTORY_ORDER = [
    "vms", "hosts", "pod_clusters", "pod_nodes", "pod_namespaces", "pod_groups",
    "pod_replica_sets", "pods", "pod_services", "pod_ingresses",
    "epcs", "subnets", "routers", "lbs", "nat_gateways", "rds", "redis",
    "processes", "vinterfaces", "vtaps",
]
_RESOURCE_GROUP_LABELS = [
    ("platform", "云平台与位置"), ("compute", "计算资源"), ("network", "网络资源"),
    ("data", "数据资源"), ("k8s", "Kubernetes"), ("runtime", "运行时"), ("agent", "采集器"),
]
_RESOURCE_GROUP_ORDER = {k: i for i, (k, _) in enumerate(_RESOURCE_GROUP_LABELS)}
# 每个维度的计数来源：响应字段 -> 资源类型 key
_RESOURCE_DIM_FIELDS = [
    ("azs", "azs"), ("epcs", "epcs"), ("subnets", "subnets"), ("routers", "routers"),
    ("lbs", "lbs"), ("nat_gateways", "nat_gateways"), ("rds", "rds"), ("redis", "redis"),
    ("vms", "vms"), ("hosts", "hosts"), ("clusters", "pod_clusters"),
    ("nodes", "pod_nodes"), ("namespaces", "pod_namespaces"),
    ("workloads", "pod_groups"), ("replica_sets", "pod_replica_sets"),
    ("pods", "pods"), ("services", "pod_services"), ("ingresses", "pod_ingresses"),
    ("processes", "processes"), ("vinterfaces", "vinterfaces"),
]

# DeepFlow 采集器状态 / 类型编码（server/controller/common/const.go）
_VTAP_STATE_LABEL = {0: "失联", 1: "运行", 2: "禁用", 3: "未注册"}
_VTAP_STATE_KEY = {0: "lost", 1: "running", 2: "disabled", 3: "pending"}
_VTAP_TYPE_LABEL = {
    1: "KVM", 2: "ESXi", 3: "云主机-V", 5: "云主机-P", 6: "专属采集器",
    7: "容器-P", 8: "容器-V", 9: "隧道解封装", 10: "Hyper-V", 11: "Hyper-V",
}
# Pod 工作负载类型（server/controller/common/const.go）
_WORKLOAD_TYPE_LABEL = {
    1: "Deployment", 2: "StatefulSet", 3: "ReplicationController",
    4: "DaemonSet", 5: "ReplicaSetController", 6: "CloneSet",
}


def _res_txt(row, *keys):
    """取第一个非空字符串字段；'-' / '--' 视为未上报。"""
    for k in keys:
        v = row.get(k)
        if v is None or isinstance(v, (list, tuple, dict)):
            continue
        s = str(v).strip()
        if s and s not in ("-", "--"):
            return s
    return ""


def _res_ips(row, *keys):
    vals = []
    for k in keys:
        v = row.get(k)
        if isinstance(v, (list, tuple)):
            vals.extend(str(x) for x in v
                        if x not in (None, "") and not isinstance(x, (dict, list, tuple)))
        elif v not in (None, "", "-", "--"):
            vals.append(str(v))
    return ", ".join(dict.fromkeys(vals))


def _res_networks(row):
    """v2/subnets 的 NETS 是对象数组（PREFIX + NETMASK），拼成 CIDR。"""
    vals = []
    for n in (row.get("NETS") or []):
        if not isinstance(n, dict):
            continue
        p = _res_txt(n, "PREFIX")
        mask = n.get("NETMASK")
        if p:
            vals.append("%s/%s" % (p, mask) if mask not in (None, "") else p)
    return ", ".join(dict.fromkeys(vals))


def _res_short(v, n=180):
    s = str(v if v is not None else "").strip()
    return s if len(s) <= n else s[:max(1, n - 1)] + "…"


def _res_int(v):
    try:
        return int(v)
    except Exception:
        return None


def _res_state_num(v):
    n = _res_int(v)
    return n if n is not None else -1


def _res_ctr(rows, fn):
    c = Counter()
    for r in rows:
        c[fn(r)] += 1
    return c


def _res_index(rows, *name_keys):
    out = {}
    for r in rows:
        name = _res_txt(r, *name_keys)
        if not name:
            continue
        for k in ("LCUUID", "ID"):
            v = r.get(k)
            if v is None:
                continue
            s = str(v).strip()
            if s and s not in ("0", "-1", "ffffffff-ffff-ffff-ffff-ffffffffffff"):
                out[s] = name
    return out


def _res_agent_type_label(v):
    n = _res_int(v)
    return _VTAP_TYPE_LABEL.get(n, "未知")


def _res_agent_state(v):
    n = _res_int(v)
    if n is None:
        return "未知", "unknown"
    return _VTAP_STATE_LABEL.get(n, "未知"), _VTAP_STATE_KEY.get(n, "unknown")


def _res_vtap_of(row):
    """资源行上的采集器状态：无 VTAP_LCUUID 表示未部署。"""
    if not _res_txt(row, "VTAP_LCUUID"):
        return "未部署", "not_deployed"
    return _res_agent_state(row.get("VTAP_STATE"))


def _res_coverage(rows):
    cov = {"total": len(rows), "deployed": 0, "not_deployed": 0, "running": 0,
           "lost": 0, "disabled": 0, "pending": 0, "unknown": 0}
    for r in rows:
        label, key = _res_vtap_of(r)
        if key == "not_deployed":
            cov["not_deployed"] += 1
        else:
            cov["deployed"] += 1
            if key in cov:
                cov[key] += 1
            else:
                cov["unknown"] += 1
    return cov


def _res_fetch_type(env, defn):
    path = defn["path"]
    try:
        j = env_request(env, path)
    except Exception as e:
        return defn["key"], [], str(e)
    if isinstance(j, dict):
        if j.get("OPT_STATUS") and j.get("OPT_STATUS") != "SUCCESS":
            return defn["key"], [], "DeepFlow 返回 %s：%s" % (
                j.get("OPT_STATUS"), j.get("DESCRIPTION") or "")
        data = j.get("DATA")
    else:
        data = j
    if data is None:
        data = []
    if not isinstance(data, list):
        return defn["key"], [], "DeepFlow 返回的数据不是数组"
    rows = []
    for r in data:
        if not isinstance(r, dict):
            continue
        if r.get("DELETED_AT"):
            continue
        rows.append(r)
    return defn["key"], rows, None


_RES_CACHE = {}
_RES_CACHE_LOCK = threading.Lock()
_RES_LOCKS = {}
_RES_CACHE_TTL = 120.0


def _res_env_lock(eid):
    with _RES_CACHE_LOCK:
        lk = _RES_LOCKS.get(eid)
        if lk is None:
            lk = threading.Lock()
            _RES_LOCKS[eid] = lk
        return lk


def _resource_snapshot(env, force=False):
    """返回 (snapshot, cache_hit)。同一环境并发请求只构建一次，缓存 2 分钟。"""
    eid = env["id"]
    now = time.time()
    ver = _CACHE_CFG_VER
    with _RES_CACHE_LOCK:
        item = _RES_CACHE.get(eid)
        if item and not force and item["exp"] > now and item["ver"] == ver:
            return item["snap"], True
    with _res_env_lock(eid):
        with _RES_CACHE_LOCK:
            item = _RES_CACHE.get(eid)
            if item and not force and item["exp"] > time.time() and item["ver"] == ver:
                return item["snap"], True
        snap = _build_resource_snapshot(env)
        with _RES_CACHE_LOCK:
            _RES_CACHE[eid] = {"exp": time.time() + _RES_CACHE_TTL,
                               "ver": ver, "snap": snap}
        return snap, False


# 资源清单不进入总览快照：总览只保留聚合结果；清单按类型懒加载并单独缓存，
# 避免大环境里 20 类资源的明细同时在内存和响应里保留两份。
_RES_MAPS = {}
_RES_MAPS_LOCK = threading.Lock()
_RES_MAPS_FETCH_LOCKS = {}
_RES_MAPS_TTL = 120.0
_INV_CACHE = OrderedDict()
_INV_CACHE_LOCK = threading.Lock()
_INV_LOCKS = {}
_INV_CACHE_TTL = 120.0
_INV_CACHE_MAX = 4
_RES_SERVICE_TYPE_LABEL = {1: "ClusterIP", 2: "NodePort"}


def _res_maps_from_rows(rows):
    return {
        "dom_idx": _res_index(rows.get("domains", []), "NAME", "DISPLAY_NAME"),
        "reg_idx": _res_index(rows.get("regions", []), "NAME", "LABEL"),
        "az_idx": _res_index(rows.get("azs", []), "NAME", "LABEL"),
        "cluster_idx": _res_index(rows.get("pod_clusters", []), "NAME", "CLUSTER_NAME"),
    }


def _res_maps_store(eid, rows):
    maps = _res_maps_from_rows(rows)
    with _RES_MAPS_LOCK:
        _RES_MAPS[eid] = {"exp": time.time() + _RES_MAPS_TTL,
                          "ver": _CACHE_CFG_VER, "maps": maps}
    return maps


def _resource_name_maps(env, force=False):
    eid = env["id"]
    ver = _CACHE_CFG_VER
    with _RES_MAPS_LOCK:
        item = _RES_MAPS.get(eid)
        if item and not force and item["exp"] > time.time() and item["ver"] == ver:
            return item["maps"]
    with _RES_MAPS_LOCK:
        lk = _RES_MAPS_FETCH_LOCKS.get(eid)
        if lk is None:
            lk = threading.Lock()
            _RES_MAPS_FETCH_LOCKS[eid] = lk
    with lk:
        with _RES_MAPS_LOCK:
            item = _RES_MAPS.get(eid)
            if item and not force and item["exp"] > time.time() and item["ver"] == ver:
                return item["maps"]
        defs = [_RESOURCE_TYPE_MAP[k] for k in ("domains", "regions", "azs", "pod_clusters")]
        got = {}
        with ThreadPoolExecutor(max_workers=4) as ex:
            for f in [ex.submit(_res_fetch_type, env, d) for d in defs]:
                key, rows, _err = f.result()
                got[key] = rows
        return _res_maps_store(eid, got)


def _inv_lock(eid, tkey):
    with _INV_CACHE_LOCK:
        lk = _INV_LOCKS.get((eid, tkey))
        if lk is None:
            lk = threading.Lock()
            _INV_LOCKS[(eid, tkey)] = lk
        return lk


def _resource_inventory(env, tkey, force=False):
    defn = _RESOURCE_TYPE_MAP.get(tkey)
    if not defn or not defn["inventory"]:
        raise ApiError("未知资源类型：%s" % tkey)
    eid = env["id"]
    ver = _CACHE_CFG_VER
    ckey = (eid, tkey)
    with _INV_CACHE_LOCK:
        item = _INV_CACHE.get(ckey)
        if item and not force and item["exp"] > time.time() and item["ver"] == ver:
            _INV_CACHE.move_to_end(ckey)
            return item["rows"]
    with _inv_lock(eid, tkey):
        with _INV_CACHE_LOCK:
            item = _INV_CACHE.get(ckey)
            if item and not force and item["exp"] > time.time() and item["ver"] == ver:
                _INV_CACHE.move_to_end(ckey)
                return item["rows"]
        key, raw, err = _res_fetch_type(env, defn)
        if err:
            raise ApiError("资源类型 %s 获取失败：%s" % (defn["label"], err))
        maps = _resource_name_maps(env, force=force)
        out = _res_inventory_rows(tkey, raw, maps)
        with _INV_CACHE_LOCK:
            _INV_CACHE[ckey] = {"exp": time.time() + _INV_CACHE_TTL,
                                "ver": ver, "rows": out}
            _INV_CACHE.move_to_end(ckey)
            while len(_INV_CACHE) > _INV_CACHE_MAX:
                _INV_CACHE.popitem(last=False)
        return out


def _res_inventory_rows(tkey, rows, maps):
    dom_idx = maps.get("dom_idx") or {}
    reg_idx = maps.get("reg_idx") or {}
    az_idx = maps.get("az_idx") or {}
    cluster_idx = maps.get("cluster_idx") or {}
    label = _RESOURCE_TYPE_MAP[tkey]["label"]

    def named(r, field, id_field, idx):
        v = _res_txt(r, field)
        if v:
            return v
        raw = r.get(id_field)
        if raw is None:
            return ""
        return idx.get(str(raw), "")

    def dom_of(r):
        return named(r, "DOMAIN_NAME", "DOMAIN", dom_idx)

    def reg_of(r):
        return named(r, "REGION_NAME", "REGION", reg_idx)

    def az_of(r):
        return named(r, "AZ_NAME", "AZ", az_idx)

    def cluster_of(r):
        v = _res_txt(r, "POD_CLUSTER_NAME")
        if v:
            return v
        raw = r.get("POD_CLUSTER_ID")
        return cluster_idx.get(str(raw), "") if raw is not None else ""

    def ns_of(r):
        return _res_txt(r, "POD_NAMESPACE_NAME")

    def nm_of(r, *keys):
        return _res_txt(r, *keys) or _res_txt(r, "LCUUID", "ID")

    def inv_row(r, *, name, domain=None, region=None, az=None, ip="",
                cluster=None, namespace=None, vtap="", vtap_state="", info=""):
        return {
            "type": tkey, "type_label": label,
            "id": _res_txt(r, "LCUUID") or _res_txt(r, "ID"),
            "name": _res_short(name, 200),
            "domain": dom_of(r) if domain is None else domain,
            "region": reg_of(r) if region is None else region,
            "az": az_of(r) if az is None else az,
            "ip": _res_short(ip, 160),
            "cluster": "" if cluster is None else cluster,
            "namespace": "" if namespace is None else namespace,
            "vtap": vtap, "vtap_state": vtap_state,
            "info": _res_short(info, 220),
        }

    out = []
    for r in rows:
        try:
            if tkey == "vms":
                vl, vk = _res_vtap_of(r)
                info = []
                if _res_txt(r, "EPC_NAME"):
                    info.append("VPC/EPC " + _res_txt(r, "EPC_NAME"))
                if r.get("INTERFACE_COUNT") is not None:
                    info.append("网卡 %s" % r.get("INTERFACE_COUNT"))
                out.append(inv_row(
                    r, name=nm_of(r, "NAME", "HOSTNAME"),
                    ip=_res_ips(r, "ALL_IPS", "IP", "LAN_IPS", "WAN_IPS"),
                    cluster=cluster_of(r), vtap=vl, vtap_state=vk,
                    info="; ".join(info)))
            elif tkey == "hosts":
                vl, vk = _res_vtap_of(r)
                out.append(inv_row(
                    r, name=nm_of(r, "NAME", "HOSTNAME"),
                    ip=_res_ips(r, "ALL_IPS", "IP"), vtap=vl, vtap_state=vk))
            elif tkey == "epcs":
                out.append(inv_row(r, name=nm_of(r, "NAME"), ip=_res_txt(r, "CIDR")))
            elif tkey == "subnets":
                out.append(inv_row(
                    r, name=nm_of(r, "NAME"),
                    ip=_res_txt(r, "CIDR") or _res_networks(r),
                    info=_res_txt(r, "EPC_NAME")))
            elif tkey == "routers":
                out.append(inv_row(
                    r, name=nm_of(r, "NAME"),
                    ip=_res_ips(r, "ALL_IPS", "LAN_IPS", "WAN_IPS"),
                    info=_res_txt(r, "EPC_NAME")))
            elif tkey == "lbs":
                out.append(inv_row(
                    r, name=nm_of(r, "NAME"),
                    ip=_res_ips(r, "VIP", "IPS", "WAN_IPS"),
                    info=_res_txt(r, "EPC_NAME")))
            elif tkey == "nat_gateways":
                out.append(inv_row(
                    r, name=nm_of(r, "NAME"),
                    ip=_res_ips(r, "FLOATING_IPS", "WAN_IPS"),
                    info=_res_txt(r, "EPC_NAME")))
            elif tkey in ("rds", "redis"):
                out.append(inv_row(
                    r, name=nm_of(r, "NAME", "HOSTNAME"),
                    ip=_res_ips(r, "IP", "IPS", "WAN_IPS"),
                    info=_res_txt(r, "ENGINE", "TYPE")))
            elif tkey == "pod_clusters":
                ver = _res_txt(r, "VERSION")
                out.append(inv_row(
                    r, name=nm_of(r, "NAME", "CLUSTER_NAME"),
                    info=("版本 " + ver) if ver else ""))
            elif tkey == "pod_nodes":
                vl, vk = _res_vtap_of(r)
                info = []
                if r.get("VCPU_NUM") is not None:
                    info.append("CPU %s 核" % r.get("VCPU_NUM"))
                if r.get("MEM_TOTAL") is not None:
                    try:
                        info.append("内存 %.1f GB" % (float(r.get("MEM_TOTAL")) / (1024 ** 3)))
                    except Exception:
                        pass
                out.append(inv_row(
                    r, name=nm_of(r, "NAME", "HOSTNAME"),
                    ip=_res_ips(r, "IP", "ALL_IPS"), cluster=cluster_of(r),
                    vtap=vl, vtap_state=vk, info="; ".join(info)))
            elif tkey == "pod_namespaces":
                out.append(inv_row(r, name=nm_of(r, "NAME"), cluster=cluster_of(r)))
            elif tkey == "pod_groups":
                _wt = _res_int(r.get("TYPE"))
                info = _WORKLOAD_TYPE_LABEL.get(_wt, "未知")
                if _wt == 4:
                    info += " · 随节点"
                elif r.get("POD_NUM") is not None:
                    info += " · 期望 %s" % r.get("POD_NUM")
                out.append(inv_row(
                    r, name=nm_of(r, "NAME"), cluster=cluster_of(r),
                    namespace=ns_of(r), info=info))
            elif tkey == "pod_replica_sets":
                out.append(inv_row(
                    r, name=nm_of(r, "NAME"), cluster=cluster_of(r),
                    namespace=ns_of(r),
                    info=("期望 %s" % r.get("POD_NUM")) if r.get("POD_NUM") is not None else ""))
            elif tkey == "pods":
                vl, vk = _res_vtap_of(r)
                info = _res_txt(r, "POD_GROUP_NAME")
                gt = _res_int(r.get("POD_GROUP_TYPE"))
                if gt is not None:
                    info = (info + " · " if info else "") + _WORKLOAD_TYPE_LABEL.get(gt, "未知")
                out.append(inv_row(
                    r, name=nm_of(r, "NAME"), ip=_res_ips(r, "IPS"),
                    cluster=cluster_of(r), namespace=ns_of(r), vtap=vl,
                    vtap_state=vk, info=info))
            elif tkey == "pod_services":
                st = _res_int(r.get("TYPE"))
                info = _RES_SERVICE_TYPE_LABEL.get(st, ("类型 %s" % st) if st is not None else "")
                out.append(inv_row(
                    r, name=nm_of(r, "NAME"),
                    ip=_res_ips(r, "SERVICE_CLUSTER_IP", "EXTERNAL_IP"),
                    cluster=cluster_of(r), namespace=ns_of(r), info=info))
            elif tkey == "pod_ingresses":
                info = []
                if r.get("POD_INGRESS_RULE_COUNT") is not None:
                    info.append("规则 %s" % r.get("POD_INGRESS_RULE_COUNT"))
                if r.get("POD_SERVICE_COUNT") is not None:
                    info.append("服务 %s" % r.get("POD_SERVICE_COUNT"))
                out.append(inv_row(
                    r, name=nm_of(r, "NAME"), cluster=cluster_of(r),
                    namespace=ns_of(r), info="; ".join(info)))
            elif tkey == "processes":
                info = []
                if r.get("USER_NAME"):
                    info.append("用户 %s" % _res_txt(r, "USER_NAME"))
                if r.get("RESOURCE_NAME"):
                    info.append("资源 %s" % _res_txt(r, "RESOURCE_NAME"))
                if r.get("CMD_LINE"):
                    info.append(_res_short(r.get("CMD_LINE"), 120))
                out.append(inv_row(
                    r, name=nm_of(r, "PROCESS_NAME", "NAME"),
                    cluster=cluster_of(r), info="; ".join(info)))
            elif tkey == "vinterfaces":
                info = []
                if r.get("DEVICE_NAME"):
                    info.append("设备 %s" % _res_txt(r, "DEVICE_NAME"))
                if r.get("SUBNET_NAME"):
                    info.append("子网 %s" % _res_txt(r, "SUBNET_NAME"))
                out.append(inv_row(
                    r, name=nm_of(r, "NAME"), ip=_res_ips(r, "IPS", "IP"),
                    info="; ".join(info)))
            elif tkey == "vtaps":
                st_label, st_key = _res_agent_state(r.get("STATE"))
                info = "类型 %s · %s" % (_res_agent_type_label(r.get("TYPE")), st_label)
                if r.get("VTAP_GROUP_NAME"):
                    info += " · 组 " + _res_txt(r, "VTAP_GROUP_NAME")
                if r.get("LAUNCH_SERVER"):
                    info += " · " + _res_txt(r, "LAUNCH_SERVER")
                out.append(inv_row(
                    r, name=nm_of(r, "NAME"), ip=_res_txt(r, "CTRL_IP"),
                    cluster=_res_txt(r, "POD_CLUSTER_NAME"),
                    vtap=st_label, vtap_state=st_key, info=info,
                    domain=dom_of(r), region=_res_txt(r, "REGION_NAME"),
                    az=_res_txt(r, "AZ_NAME")))
        except Exception:
            continue
    out.sort(key=lambda x: (not bool(x["name"]), (x["name"] or "").casefold(),
                            x["cluster"], x["namespace"]))
    return out


def _build_resource_snapshot(env):
    rows = {}
    errors = []
    with ThreadPoolExecutor(max_workers=min(10, max(1, len(_RESOURCE_TYPES)))) as ex:
        futs = [ex.submit(_res_fetch_type, env, d) for d in _RESOURCE_TYPES]
        for f in futs:
            key, data, err = f.result()
            rows[key] = data
            if err:
                errors.append({"key": key, "label": _RESOURCE_TYPE_MAP[key]["label"],
                               "error": _res_short(err, 300)})
    err_by_key = {e["key"]: e for e in errors}

    dom_idx = _res_index(rows["domains"], "NAME", "DISPLAY_NAME")
    reg_idx = _res_index(rows["regions"], "NAME", "LABEL")
    az_idx = _res_index(rows["azs"], "NAME", "LABEL")
    cluster_idx = _res_index(rows["pod_clusters"], "NAME", "CLUSTER_NAME")
    # 供按类型懒加载资源清单复用，避免清单接口重复拉取 4 个维度接口。
    _res_maps_store(env["id"], rows)

    def dom_of(r):
        return (_res_txt(r, "DOMAIN_NAME")
                or dom_idx.get(str(r.get("DOMAIN") or ""), "")
                or "未归属")

    def reg_of(r):
        return (_res_txt(r, "REGION_NAME")
                or reg_idx.get(str(r.get("REGION") or ""), "")
                or "未归属")

    def az_of(r):
        return (_res_txt(r, "AZ_NAME")
                or az_idx.get(str(r.get("AZ") or ""), "")
                or "未归属")

    def cluster_of(r):
        return (_res_txt(r, "POD_CLUSTER_NAME")
                or cluster_idx.get(str(r.get("POD_CLUSTER_ID") or ""), "")
                or "未归属")

    def ns_of(r):
        return _res_txt(r, "POD_NAMESPACE_NAME") or "未归属"

    def workload_of(r):
        return _res_txt(r, "POD_GROUP_NAME") or "未归属"

    def dim_counts(fn):
        return {field: _res_ctr(rows[src], fn) for field, src in _RESOURCE_DIM_FIELDS}

    def counts_for(ctrs, name):
        return {field: ctrs[field].get(name, 0) for field, _ in _RESOURCE_DIM_FIELDS}

    def all_names(ctrs):
        out = set()
        for ctr in ctrs.values():
            out.update(k for k in ctr if k)
        return out

    # ---------------- 云平台维度
    dom_ctrs = dim_counts(dom_of)
    dom_region_sets = defaultdict(set)
    region_dom_sets = defaultdict(set)
    for key in ("azs", "epcs", "subnets", "routers", "lbs", "nat_gateways", "rds",
                "redis", "vms", "hosts", "pod_clusters", "pod_nodes", "pod_namespaces",
                "pod_groups", "pod_replica_sets", "pods", "pod_services",
                "pod_ingresses", "processes", "vinterfaces"):
        for r in rows[key]:
            rn, dn = reg_of(r), dom_of(r)
            if rn != "未归属" and dn != "未归属":
                region_dom_sets[rn].add(dn)
    for rg in rows["regions"]:
        rn = _res_txt(rg, "NAME", "LABEL")
        if not rn:
            continue
        dset = set(region_dom_sets.get(rn, set()))
        for uid in (rg.get("DOMAIN_LCUUIDS") or []):
            if str(uid) in dom_idx:
                dset.add(dom_idx[str(uid)])
        for dn in dset:
            dom_region_sets[dn].add(rn)

    dom_names = []
    dom_seen = set()
    dom_rows = []
    for d in rows["domains"]:
        nm = _res_txt(d, "NAME", "DISPLAY_NAME")
        if not nm or nm in dom_seen:
            continue
        dom_seen.add(nm)
        dom_names.append(nm)
        item = {"name": nm, "id": _res_txt(d, "LCUUID", "ID"), "listed": True,
                "enabled": bool(d.get("ENABLED")), "type": d.get("TYPE"),
                "regions": len(dom_region_sets.get(nm, set()))}
        item.update(counts_for(dom_ctrs, nm))
        dom_rows.append(item)
    for nm in sorted(k for k in all_names(dom_ctrs) if k not in dom_seen and k != "未归属"):
        dom_seen.add(nm)
        item = {"name": nm, "id": "", "listed": False, "enabled": None, "type": None,
                "regions": len(dom_region_sets.get(nm, set()))}
        item.update(counts_for(dom_ctrs, nm))
        dom_rows.append(item)
    if any("未归属" in c for c in dom_ctrs.values()):
        if "未归属" not in dom_seen:
            item = {"name": "未归属", "id": "", "listed": False, "enabled": None,
                    "type": None, "regions": 0}
            item.update(counts_for(dom_ctrs, "未归属"))
            dom_rows.append(item)

    # ---------------- 区域维度
    reg_ctrs = dim_counts(reg_of)
    az_of_region = {}
    for az in rows["azs"]:
        an = _res_txt(az, "NAME", "LABEL")
        if an:
            az_of_region[an] = _res_txt(az, "REGION_NAME") or reg_idx.get(
                str(az.get("REGION") or ""), "")
    for key in ("azs", "pod_nodes", "pods", "vms", "subnets"):
        for r in rows[key]:
            an = az_of(r)
            if (an, "az") and an not in az_of_region:
                az_of_region[an] = reg_of(r)
    reg_names = []
    reg_seen = set()
    reg_rows = []
    for rg in rows["regions"]:
        nm = _res_txt(rg, "NAME", "LABEL")
        if not nm or nm in reg_seen:
            continue
        reg_seen.add(nm)
        reg_names.append(nm)
        doms = set(region_dom_sets.get(nm, set()))
        for uid in (rg.get("DOMAIN_LCUUIDS") or []):
            if str(uid) in dom_idx:
                doms.add(dom_idx[str(uid)])
        item = {"name": nm, "id": _res_txt(rg, "LCUUID", "ID"), "listed": True,
                "domains": sorted(doms), "azs": len([a for a, rn in az_of_region.items() if rn == nm])}
        item.update(counts_for(reg_ctrs, nm))
        reg_rows.append(item)
    for nm in sorted(k for k in all_names(reg_ctrs) if k not in reg_seen and k != "未归属"):
        reg_seen.add(nm)
        item = {"name": nm, "id": "", "listed": False,
                "domains": sorted(region_dom_sets.get(nm, set())),
                "azs": len([a for a, rn in az_of_region.items() if rn == nm])}
        item.update(counts_for(reg_ctrs, nm))
        reg_rows.append(item)
    if "未归属" in reg_ctrs["vms"] or "未归属" in reg_ctrs["pods"]:
        item = {"name": "未归属", "id": "", "listed": False, "domains": [],
                "azs": 0}
        item.update(counts_for(reg_ctrs, "未归属"))
        reg_rows.append(item)

    # ---------------- 可用区维度
    az_ctrs = dim_counts(az_of)
    az_dom_sets = defaultdict(set)
    for key in ("epcs", "subnets", "vms", "pods", "pod_nodes", "pod_groups",
                "pod_services", "pod_ingresses", "routers", "lbs", "nat_gateways"):
        for r in rows[key]:
            an, dn = az_of(r), dom_of(r)
            if an != "未归属" and dn != "未归属":
                az_dom_sets[an].add(dn)
    az_rows = []
    az_seen = set()
    for az in rows["azs"]:
        nm = _res_txt(az, "NAME", "LABEL")
        if not nm or nm in az_seen:
            continue
        az_seen.add(nm)
        rn = _res_txt(az, "REGION_NAME") or reg_idx.get(str(az.get("REGION") or ""), "")
        dn = _res_txt(az, "DOMAIN_NAME") or dom_idx.get(str(az.get("DOMAIN") or ""), "")
        item = {"name": nm, "id": _res_txt(az, "LCUUID", "ID"), "listed": True,
                "region": rn, "domain": dn,
                "domains": sorted(az_dom_sets.get(nm, set()))}
        item.update(counts_for(az_ctrs, nm))
        az_rows.append(item)
    for nm in sorted(k for k in all_names(az_ctrs) if k not in az_seen and k != "未归属"):
        az_seen.add(nm)
        item = {"name": nm, "id": "", "listed": False,
                "region": az_of_region.get(nm, ""), "domain": "",
                "domains": sorted(az_dom_sets.get(nm, set()))}
        item.update(counts_for(az_ctrs, nm))
        az_rows.append(item)
    if "未归属" in az_ctrs["vms"] or "未归属" in az_ctrs["pods"]:
        item = {"name": "未归属", "id": "", "listed": False, "region": "",
                "domain": "", "domains": []}
        item.update(counts_for(az_ctrs, "未归属"))
        az_rows.append(item)

    # ---------------- Kubernetes 集群维度
    cluster_ctrs = {
        field: _res_ctr(rows[src], cluster_of)
        for field, src in (("namespaces", "pod_namespaces"), ("nodes", "pod_nodes"),
                           ("workloads", "pod_groups"), ("replica_sets", "pod_replica_sets"),
                           ("pods", "pods"), ("services", "pod_services"),
                           ("ingresses", "pod_ingresses"))
    }
    pod_cov = defaultdict(lambda: {"total": 0, "deployed": 0, "running": 0, "lost": 0})
    for r in rows["pods"]:
        c = cluster_of(r)
        label, key = _res_vtap_of(r)
        pod_cov[c]["total"] += 1
        if key != "not_deployed":
            pod_cov[c]["deployed"] += 1
        if key == "running":
            pod_cov[c]["running"] += 1
        if key == "lost":
            pod_cov[c]["lost"] += 1
    cl_names = []
    cl_seen = set()
    cl_rows = []
    for cl in rows["pod_clusters"]:
        nm = _res_txt(cl, "NAME", "CLUSTER_NAME")
        if not nm or nm in cl_seen:
            continue
        cl_seen.add(nm)
        cl_names.append(nm)
        item = {"name": nm, "id": _res_txt(cl, "LCUUID", "ID"), "listed": True,
                "domain": _res_txt(cl, "DOMAIN_NAME") or dom_idx.get(
                    str(cl.get("DOMAIN") or ""), ""),
                "region": _res_txt(cl, "REGION_NAME") or reg_idx.get(
                    str(cl.get("REGION") or ""), ""),
                "version": _res_txt(cl, "VERSION")}
        item.update({f: ctr.get(nm, 0) for f, ctr in cluster_ctrs.items()})
        cov = pod_cov.get(nm, {"total": 0, "deployed": 0, "running": 0, "lost": 0})
        item.update({"pod_total": cov["total"], "pod_deployed": cov["deployed"],
                     "pod_running": cov["running"], "pod_lost": cov["lost"]})
        cl_rows.append(item)
    _cl_extra = set()
    for ctr in cluster_ctrs.values():
        _cl_extra.update(k for k in ctr if k)
    for nm in sorted(k for k in _cl_extra if k not in cl_seen and k != "未归属"):
        cl_seen.add(nm)
        item = {"name": nm, "id": "", "listed": False, "domain": "", "region": "",
                "version": ""}
        item.update({f: ctr.get(nm, 0) for f, ctr in cluster_ctrs.items()})
        cov = pod_cov.get(nm, {"total": 0, "deployed": 0, "running": 0, "lost": 0})
        item.update({"pod_total": cov["total"], "pod_deployed": cov["deployed"],
                     "pod_running": cov["running"], "pod_lost": cov["lost"]})
        cl_rows.append(item)
    if "未归属" in cluster_ctrs["pods"]:
        item = {"name": "未归属", "id": "", "listed": False, "domain": "",
                "region": "", "version": ""}
        item.update({f: ctr.get("未归属", 0) for f, ctr in cluster_ctrs.items()})
        cov = pod_cov.get("未归属", {"total": 0, "deployed": 0, "running": 0, "lost": 0})
        item.update({"pod_total": cov["total"], "pod_deployed": cov["deployed"],
                     "pod_running": cov["running"], "pod_lost": cov["lost"]})
        cl_rows.append(item)
    cl_rows.sort(key=lambda x: (-(x.get("pods") or 0), x.get("name") or ""))

    # ---------------- 命名空间维度
    ns_pods = _res_ctr(rows["pods"], lambda r: (cluster_of(r), ns_of(r)))
    ns_groups = _res_ctr(rows["pod_groups"], lambda r: (cluster_of(r), ns_of(r)))
    ns_svcs = _res_ctr(rows["pod_services"], lambda r: (cluster_of(r), ns_of(r)))
    ns_rs = _res_ctr(rows["pod_replica_sets"], lambda r: (cluster_of(r), ns_of(r)))
    ns_ing = _res_ctr(rows["pod_ingresses"], lambda r: (cluster_of(r), ns_of(r)))
    ns_info = {}
    for r in rows["pod_namespaces"]:
        nm = _res_txt(r, "NAME")
        if nm:
            k = (cluster_of(r), nm)
            ns_info.setdefault(k, {"listed": True, "domain": dom_of(r),
                                   "region": reg_of(r)})
    for key in ("pods", "pod_groups", "pod_services", "pod_replica_sets", "pod_ingresses"):
        for r in rows[key]:
            k = (cluster_of(r), ns_of(r))
            ns_info.setdefault(k, {"listed": False, "domain": dom_of(r),
                                   "region": reg_of(r)})
    ns_rows = []
    for (cl, nm), info in ns_info.items():
        if not nm:
            continue
        ns_rows.append({
            "name": nm, "cluster": cl, "listed": info["listed"],
            "domain": info["domain"], "region": info["region"],
            "pods": ns_pods.get((cl, nm), 0), "workloads": ns_groups.get((cl, nm), 0),
            "services": ns_svcs.get((cl, nm), 0), "replica_sets": ns_rs.get((cl, nm), 0),
            "ingresses": ns_ing.get((cl, nm), 0),
        })
    ns_rows.sort(key=lambda x: (-x["pods"], -(x["workloads"]), x["cluster"], x["name"]))

    # ---------------- 工作负载 Top（按实际 Pod 数）
    group_pods = _res_ctr(rows["pods"], lambda r: (cluster_of(r), ns_of(r), workload_of(r)))
    wl_info = {}
    for r in rows["pod_groups"]:
        nm = _res_txt(r, "NAME")
        if not nm:
            continue
        k = (cluster_of(r), ns_of(r), nm)
        _wl_type = _res_int(r.get("TYPE"))
        wl_info[k] = {"type": _wl_type,
                      # DaemonSet 的期望数随节点调度，DeepFlow 只上报 POD_NUM=0，不能当成 0 个期望。
                      "desired": None if _wl_type == 4 else _res_int(r.get("POD_NUM")),
                      "group_id": _res_int(r.get("ID")),
                      "listed": True}
    for key in ("pods",):
        for r in rows[key]:
            nm = workload_of(r)
            if nm == "未归属":
                continue
            k = (cluster_of(r), ns_of(r), nm)
            wl_info.setdefault(k, {"type": _res_int(r.get("POD_GROUP_TYPE")),
                                   "desired": None,
                                   "group_id": _res_int(r.get("POD_GROUP_ID")),
                                   "listed": False})
    wl_rows = []
    for (cl, ns, nm), info in wl_info.items():
        wl_rows.append({
            "name": nm, "cluster": cl, "namespace": ns, "listed": info["listed"],
            "type": info["type"],
            "type_label": _WORKLOAD_TYPE_LABEL.get(info["type"], "未知"),
            "pods": group_pods.get((cl, ns, nm), 0), "desired": info["desired"],
            "group_id": info.get("group_id"),
        })
    wl_rows.sort(key=lambda x: (-x["pods"], x["cluster"], x["namespace"], x["name"]))
    wl_total = len(wl_rows)

    # ---------------- 采集器
    agent_types = Counter()
    agent_states = Counter()
    agents = []
    for r in rows["vtaps"]:
        st_label, st_key = _res_agent_state(r.get("STATE"))
        tp_label = _res_agent_type_label(r.get("TYPE"))
        agent_types[tp_label] += 1
        agent_states[st_key] += 1
        agents.append({
            "name": _res_txt(r, "NAME") or _res_txt(r, "LCUUID"),
            "id": _res_txt(r, "LCUUID", "ID"),
            "type": _res_int(r.get("TYPE")), "type_label": tp_label,
            "state": _res_int(r.get("STATE")), "state_label": st_label,
            "state_key": st_key, "enabled": bool(r.get("ENABLE")),
            "ip": _res_txt(r, "CTRL_IP"), "host": _res_txt(r, "LAUNCH_SERVER"),
            "cluster": _res_txt(r, "POD_CLUSTER_NAME"),
            "group": _res_txt(r, "VTAP_GROUP_NAME"),
            "domain": dom_idx.get(str(r.get("DOMAIN") or ""), ""),
            "region": _res_txt(r, "REGION_NAME"), "az": _res_txt(r, "AZ_NAME"),
        })
    _st_order = {"lost": 0, "disabled": 1, "pending": 2, "unknown": 3, "running": 4}
    agents.sort(key=lambda x: (_st_order.get(x["state_key"], 9), x["name"]))
    agent_summary = {"total": len(rows["vtaps"]),
                     "running": agent_states.get("running", 0),
                     "lost": agent_states.get("lost", 0),
                     "disabled": agent_states.get("disabled", 0),
                     "pending": agent_states.get("pending", 0),
                     "unknown": agent_states.get("unknown", 0)}
    agent_type_list = [{"label": k, "count": v}
                       for k, v in sorted(agent_types.items(), key=lambda kv: (-kv[1], kv[0]))]

    coverage = {
        "vms": _res_coverage(rows["vms"]),
        "kvm": _res_coverage([r for r in rows["hosts"]
                              if _res_int(r.get("HTYPE")) == 3]),
        "pods": _res_coverage(rows["pods"]),
        "pod_nodes": _res_coverage(rows["pod_nodes"]),
    }

    # ---------------- 类型分布 / 汇总
    types = []
    counts = {}
    for d in _RESOURCE_TYPES:
        cnt = len(rows.get(d["key"], []))
        counts[d["key"]] = cnt
        types.append({"key": d["key"], "label": d["label"], "group": d["group"],
                      "group_label": dict(_RESOURCE_GROUP_LABELS).get(d["group"], d["group"]),
                      "count": cnt, "inventory": bool(d["inventory"]),
                      "status": "error" if d["key"] in err_by_key else "ok",
                      "error": (err_by_key.get(d["key"]) or {}).get("error")})
    types.sort(key=lambda x: (_RESOURCE_GROUP_ORDER.get(x["group"], 99),))
    summary = {
        "total": sum(counts.values()),
        "counts": counts,
        "failed": len(errors),
        "partial": bool(errors),
        "coverage": coverage,
        "agents": agent_summary,
        "workload_top_total": wl_total,
    }

    inv_types = [{"key": k, "label": _RESOURCE_TYPE_MAP[k]["label"],
                  "group": _RESOURCE_TYPE_MAP[k]["group"]}
                 for k in _RESOURCE_INVENTORY_ORDER]
    dimension_totals = {
        "domains": len(dom_rows), "regions": len(reg_rows), "azs": len(az_rows),
        "clusters": len(cl_rows), "namespaces": len(ns_rows),
        "workloads": wl_total, "agents": len(agents),
    }
    full_dims = {
        "domains": dom_rows, "regions": reg_rows, "azs": az_rows,
        "clusters": cl_rows, "namespaces": ns_rows, "workloads": wl_rows,
        "agents": agents,
    }
    # 大环境的总览响应只保留 Top 行；完整列表通过资源清单按类型分页查看。
    dom_rows = dom_rows[:500]
    reg_rows = reg_rows[:500]
    az_rows = az_rows[:500]
    cl_rows = cl_rows[:500]
    ns_rows = ns_rows[:200]
    wl_rows = wl_rows[:30]
    agents = agents[:200]

    return {
        "generated_at": int(time.time() * 1000),
        "environment": {"id": env["id"], "name": env.get("name", env["id"])},
        "summary": summary,
        "types": types,
        "dimensions": {
            "domains": dom_rows, "regions": reg_rows, "azs": az_rows,
            "clusters": cl_rows, "namespaces": ns_rows, "workloads": wl_rows,
        },
        "dimension_totals": dimension_totals,
        "agents": agents,
        "agent_types": agent_type_list,
        "agent_states": agent_summary,
        "coverage": coverage,
        "groups": [{"key": k, "label": label} for k, label in _RESOURCE_GROUP_LABELS],
        "inventory_types": inv_types,
        "errors": errors,
        "_full": full_dims,
    }


def build_resource_overview(env, refresh=False):
    snap, _hit = _resource_snapshot(env, force=refresh)
    out = {k: v for k, v in snap.items() if k not in ("inventory", "_full")}
    return out


def _res_inventory_search_hay(r):
    return " ".join(str(r.get(k) or "") for k in (
        "name", "id", "type_label", "domain", "region", "az", "ip",
        "cluster", "namespace", "vtap", "info")).casefold()


def build_resource_list(env, rtype="all", query="", page=1, page_size=50, refresh=False):
    try:
        page = max(1, int(page or 1))
    except Exception:
        page = 1
    try:
        page_size = max(1, min(200, int(page_size or 50)))
    except Exception:
        page_size = 50
    q = str(query or "").strip().casefold()
    inv_types = [{"key": k, "label": _RESOURCE_TYPE_MAP[k]["label"],
                  "group": _RESOURCE_TYPE_MAP[k]["group"]}
                 for k in _RESOURCE_INVENTORY_ORDER]
    env_meta = {"id": env["id"], "name": env.get("name", env["id"])}

    def respond(rows, total, errors=None, generated_at=None, sliced=False):
        pages = max(1, (total + page_size - 1) // page_size)
        p = min(page, pages)
        return {
            "generated_at": generated_at or int(time.time() * 1000),
            "environment": env_meta,
            "type": "all" if rtype in ("", None, "all", "__all__") else rtype,
            "types": inv_types,
            "query": str(query or ""),
            "page": p, "page_size": page_size, "pages": pages, "total": total,
            "rows": rows if sliced else rows[(p - 1) * page_size: p * page_size],
            "errors": errors or [],
        }

    if rtype in ("", None, "all", "__all__"):
        if q:
            # 全局搜索需要扫描全部类型。串行度限制在 3，控制大环境的峰值内存；
            # 页面会提示：特大环境建议先选择资源类型再搜索。
            errors = []
            matched = []
            def one(key):
                try:
                    return key, _resource_inventory(env, key, force=refresh), None
                except Exception as e:
                    return key, [], str(e)
            with ThreadPoolExecutor(max_workers=3) as ex:
                for key, trows, err in ex.map(one, _RESOURCE_INVENTORY_ORDER):
                    if err:
                        errors.append({"key": key,
                                       "label": _RESOURCE_TYPE_MAP[key]["label"],
                                       "error": _res_short(err, 300)})
                        continue
                    matched.extend(r for r in trows if q in _res_inventory_search_hay(r))
            return respond(matched, len(matched), errors)
        # 不带搜索的「全部资产」：用总览快照里的类型计数定位当前页落在哪些类型，
        # 只拉取覆盖该页的类型，避免为了显示 50 行而拉全量类型。
        snap, _hit = _resource_snapshot(env, force=refresh)
        counts = (snap.get("summary") or {}).get("counts") or {}
        total = sum(counts.get(k, 0) for k in _RESOURCE_INVENTORY_ORDER)
        pages = max(1, (total + page_size - 1) // page_size)
        p = min(page, pages)
        start = (p - 1) * page_size
        end = min(total, start + page_size)
        rows = []
        pos = 0
        for key in _RESOURCE_INVENTORY_ORDER:
            cnt = counts.get(key, 0) or 0
            if cnt <= 0:
                continue
            if pos >= end:
                break
            if start < pos + cnt:
                trows = _resource_inventory(env, key, force=refresh)
                lo = max(0, start - pos)
                hi = min(len(trows), end - pos)
                if hi > lo:
                    rows.extend(trows[lo:hi])
            pos += cnt
        return respond(rows, total, snap.get("errors") or [],
                       snap.get("generated_at"), sliced=True)

    if rtype not in _RESOURCE_TYPE_MAP or not _RESOURCE_TYPE_MAP[rtype]["inventory"]:
        raise ApiError("未知资源类型：%s" % rtype)
    rows = _resource_inventory(env, rtype, force=refresh)
    if q:
        rows = [r for r in rows if q in _res_inventory_search_hay(r)]
    return respond(rows, len(rows))


# 维度表分页 / 排序：总览缓存里保留完整维度行（_full，不下发），表格接口按需切片。
_RES_DIM_COMMON_NUM = {
    "regions", "azs", "epcs", "subnets", "routers", "lbs", "nat_gateways",
    "rds", "redis", "vms", "hosts", "clusters", "nodes", "namespaces",
    "workloads", "replica_sets", "pods", "services", "ingresses",
    "processes", "vinterfaces",
}
_RES_DIM_NUMERIC = {
    "domains": _RES_DIM_COMMON_NUM,
    "regions": _RES_DIM_COMMON_NUM,
    "azs": _RES_DIM_COMMON_NUM,
    "clusters": {"namespaces", "nodes", "workloads", "pods", "pod_total",
                 "pod_deployed", "pod_running", "pod_lost", "pod_coverage",
                 "services", "ingresses"},
    "namespaces": {"pods", "workloads", "services", "replica_sets", "ingresses"},
    "workloads": {"pods", "desired"},
    "agents": set(),
}


def build_resource_dimension(env, kind="clusters", page=1, page_size=20,
                             sort="", direction="", cluster="", namespace="",
                             domain="", query="", refresh=False):
    if kind not in _RES_DIM_NUMERIC:
        raise ApiError("未知资源维度：%s" % kind)
    try:
        page = max(1, int(page or 1))
    except Exception:
        page = 1
    try:
        page_size = max(1, min(200, int(page_size or 20)))
    except Exception:
        page_size = 20
    snap, _hit = _resource_snapshot(env, force=refresh)
    rows = list(((snap.get("_full") or {}).get(kind)) or [])
    cluster = str(cluster or "")
    namespace = str(namespace or "")
    domain = str(domain or "")
    query = str(query or "").strip().casefold()
    if cluster:
        rows = [r for r in rows if str(r.get("cluster") or "") == cluster]
    if namespace:
        rows = [r for r in rows if str(r.get("namespace") or "") == namespace]
    if domain:
        rows = [r for r in rows if str(r.get("domain") or "") == domain]
    if query:
        rows = [r for r in rows
                if query in (str(r.get("name") or "") + " " + str(r.get("version") or "")).casefold()]
    sort = str(sort or "").strip()
    direction = str(direction or "").strip().lower()
    if sort:
        if sort != "name" and sort not in _RES_DIM_NUMERIC[kind]:
            raise ApiError("该列不支持排序：%s" % sort)
        if direction not in ("asc", "desc"):
            direction = "asc" if sort == "name" else "desc"
        if sort == "name":
            rows.sort(key=lambda r: str(r.get("name") or "").casefold(),
                      reverse=direction == "desc")
        else:
            def _val(r):
                if kind == "clusters" and sort == "pod_coverage":
                    total = r.get("pod_total") or 0
                    try:
                        return (float(r.get("pod_deployed") or 0) / float(total) * 100) if total else None
                    except Exception:
                        return None
                v = r.get(sort)
                if v is None or isinstance(v, bool):
                    return None
                try:
                    return float(v)
                except Exception:
                    return None
            def _key(r):
                v = _val(r)
                nm = str(r.get("name") or "").casefold()
                if v is None:
                    return (1, 0.0, nm)
                return (0, -v if direction == "desc" else v, nm)
            rows.sort(key=_key)
    else:
        direction = ""
    total = len(rows)
    pages = max(1, (total + page_size - 1) // page_size)
    p = min(page, pages)
    return {
        "kind": kind,
        "generated_at": snap.get("generated_at"),
        "environment": snap.get("environment"),
        "page": p, "page_size": page_size, "pages": pages, "total": total,
        "sort": sort, "dir": direction,
        "cluster": cluster, "namespace": namespace, "domain": domain,
        "query": query,
        "rows": rows[(p - 1) * page_size: p * page_size],
        "errors": snap.get("errors") or [],
    }


_POD_GROUP_CACHE = OrderedDict()
_POD_GROUP_CACHE_LOCK = threading.Lock()
_POD_GROUP_CACHE_TTL = 120.0
_POD_GROUP_CACHE_MAX = 16
_POD_STATE_LABEL = {0: "异常", 1: "运行"}


def _res_pods_for_group(env, group_id, force=False):
    try:
        gid = int(group_id)
    except Exception:
        raise ApiError("工作负载 ID 无效")
    if gid <= 0:
        raise ApiError("工作负载 ID 无效")
    eid = env.get("id")
    ckey = (eid, gid)
    ver = _CACHE_CFG_VER
    with _POD_GROUP_CACHE_LOCK:
        item = _POD_GROUP_CACHE.get(ckey)
        if item and not force and item["exp"] > time.time() and item["ver"] == ver:
            _POD_GROUP_CACHE.move_to_end(ckey)
            return item["rows"]
    path = "/api/deepflow-server/v2/pods?pod_group_id=%d" % gid
    try:
        j = env_request(env, path)
    except Exception as e:
        raise ApiError("获取 Pod 失败：%s" % e)
    if isinstance(j, dict) and j.get("OPT_STATUS") and j.get("OPT_STATUS") != "SUCCESS":
        raise ApiError("获取 Pod 失败：%s" % (j.get("DESCRIPTION") or j.get("OPT_STATUS")))
    data = j.get("DATA") if isinstance(j, dict) else j
    if data is None:
        data = []
    if not isinstance(data, list):
        raise ApiError("获取 Pod 失败：DeepFlow 返回的数据不是数组")
    rows = []
    for r in data:
        if not isinstance(r, dict) or r.get("DELETED_AT"):
            continue
        vl, vk = _res_vtap_of(r)
        st = _res_int(r.get("STATE"))
        rows.append({
            "name": _res_txt(r, "NAME") or _res_txt(r, "LCUUID", "ID"),
            "id": _res_txt(r, "LCUUID", "ID"),
            "cluster": _res_txt(r, "POD_CLUSTER_NAME"),
            "namespace": _res_txt(r, "POD_NAMESPACE_NAME"),
            "node": _res_txt(r, "POD_NODE_NAME"),
            "ip": _res_ips(r, "IPS"),
            "state": st, "state_label": _POD_STATE_LABEL.get(st, "未知"),
            "vtap": vl, "vtap_state": vk,
        })
    rows.sort(key=lambda x: (not bool(x["name"]), x["name"].casefold()))
    with _POD_GROUP_CACHE_LOCK:
        _POD_GROUP_CACHE[ckey] = {"exp": time.time() + _POD_GROUP_CACHE_TTL,
                                  "ver": ver, "rows": rows}
        _POD_GROUP_CACHE.move_to_end(ckey)
        while len(_POD_GROUP_CACHE) > _POD_GROUP_CACHE_MAX:
            _POD_GROUP_CACHE.popitem(last=False)
    return rows


def build_resource_pods(env, group_id, page=1, page_size=20, refresh=False):
    try:
        page = max(1, int(page or 1))
    except Exception:
        page = 1
    try:
        page_size = max(1, min(200, int(page_size or 20)))
    except Exception:
        page_size = 20
    rows = _res_pods_for_group(env, group_id, force=refresh)
    total = len(rows)
    pages = max(1, (total + page_size - 1) // page_size)
    p = min(page, pages)
    return {
        "generated_at": int(time.time() * 1000),
        "environment": {"id": env["id"], "name": env.get("name", env["id"])},
        "group_id": int(group_id) if str(group_id).isdigit() else group_id,
        "page": p, "page_size": page_size, "pages": pages, "total": total,
        "rows": rows[(p - 1) * page_size: p * page_size],
    }


# ---------------------------------------------------- 链路主动拨测（DeepFlow 实时拨测）
# DeepFlow「实时拨测」是节点远程执行命令的一类：先
#   GET  /api/deepflow-server/v1/agent/<agent>/cmd?type=probe
# 拿到支持的命令列表与 command_ident，再
#   POST /api/deepflow-server/v1/agent/<agent>/cmd/run
# 执行 ping / tcping / curl / dig / traceroute。部分 DeepFlow 版本（企业版 / cloud 新版）会把
# 请求体和响应 DATA 做 AES-256-CBC 加密（密钥 PBKDF2(user_id, org_id)），旧版本是明文；
# 这里两种都兼容，首次失败时按响应自动探测并缓存模式。整个功能只用 Python 标准库。
_PROBE_FILE = os.path.join(DATA_DIR, "probe.json")
_PROBE_LOCK = threading.Lock()
_PROBE_STORE = {"version": 1, "tasks": [], "runs": {}}
_PROBE_RUNNING = set()
_PROBE_CYCLES = {}
_PROBE_SCHED_RUNNING = False
_PROBE_TICK_SECONDS = 5
_PROBE_RUNS_MAX = 12000
_PROBE_OUT_KEEP = 100
_PROBE_AGENT_STATS_LIMIT = 200
_PROBE_CERT_CACHE = {}
_PROBE_CERT_LOCKS = {}
_PROBE_CERT_LOCK = threading.Lock()
_PROBE_CERT_TTL = 300
_PROBE_CERT_FAIL_TTL = 60
_PROBE_CERT_TIMEOUT = 5

# 拨测执行 / 启动阶段失败（没有拿到目标观测结果）与目标拨测失败分开统计。
# 这些错误码 / 文案表示命令没有真正开始执行：节点不存在、不支持、无授权、API 参数 / 鉴权 / 网络错误等。
_PROBE_START_ERR_PATTERNS = (
    "failed to get agent by name",
    "invalid_parameters",
    "agent_unsupported",
    "no_license_function_legacy_probe",
    "未开启拨测功能",
    "获取拨测命令失败",
    "节点不支持",
    "节点不存在",
    "节点名称为空",
    "没有可用节点",
    "没有选择节点",
    "当前环境没有可用",
    "环境已不存在",
    "解析节点范围失败",
    "加密失败",
    "解析 deepflow 加密响应失败",
    "network_error",
    "auth_error",
    "invalid_response",
    "opt_status",
    "未找到 ping 统计信息",
    "未找到 tcping 统计信息",
    "未找到 dns 状态",
    "timed out",
)


def _probe_run_kind(rec):
    """返回 start（拨测启动 / 执行失败，没有目标观测）或 target（已执行的目标观测记录）。"""
    if not isinstance(rec, dict):
        return "target"
    kind = rec.get("failure_kind")
    if kind in ("start", "target"):
        return kind
    if rec.get("ok"):
        return "target"
    err = str(rec.get("err") or "").lower()
    if not err:
        return "target"
    for pat in _PROBE_START_ERR_PATTERNS:
        if pat in err:
            return "start"
    return "target"


_PROBE_EXECUTOR = None
_PROBE_EXECUTOR_LOCK = threading.Lock()
_PROBE_CACHE_LOCK = threading.Lock()
_PROBE_AGENT_CACHE = {}
_PROBE_CMD_CACHE = {}
_PROBE_USER_CACHE = {}
_PROBE_ENC_CACHE = {}
_PROBE_CMD_WHITELIST = ("ping", "tcping", "curl", "dig", "traceroute")
_PROBE_CMD_LABEL = {
    "ping": "Ping", "tcping": "TCP Ping", "curl": "HTTP(S)",
    "dig": "DNS", "traceroute": "Traceroute",
}
_PROBE_HOST_RE = re.compile(r"^[A-Za-z0-9_.,:\[\]%\-]+$")
_PROBE_DOMAIN_RE = re.compile(r"^[A-Za-z0-9_.\-*]+$")


# ---- 纯 Python AES-256-CBC（与 DeepFlow server/controller/common/aes.go 兼容）
_PAES_SBOX = (
    0x63, 0x7c, 0x77, 0x7b, 0xf2, 0x6b, 0x6f, 0xc5, 0x30, 0x01, 0x67, 0x2b, 0xfe, 0xd7, 0xab, 0x76,
    0xca, 0x82, 0xc9, 0x7d, 0xfa, 0x59, 0x47, 0xf0, 0xad, 0xd4, 0xa2, 0xaf, 0x9c, 0xa4, 0x72, 0xc0,
    0xb7, 0xfd, 0x93, 0x26, 0x36, 0x3f, 0xf7, 0xcc, 0x34, 0xa5, 0xe5, 0xf1, 0x71, 0xd8, 0x31, 0x15,
    0x04, 0xc7, 0x23, 0xc3, 0x18, 0x96, 0x05, 0x9a, 0x07, 0x12, 0x80, 0xe2, 0xeb, 0x27, 0xb2, 0x75,
    0x09, 0x83, 0x2c, 0x1a, 0x1b, 0x6e, 0x5a, 0xa0, 0x52, 0x3b, 0xd6, 0xb3, 0x29, 0xe3, 0x2f, 0x84,
    0x53, 0xd1, 0x00, 0xed, 0x20, 0xfc, 0xb1, 0x5b, 0x6a, 0xcb, 0xbe, 0x39, 0x4a, 0x4c, 0x58, 0xcf,
    0xd0, 0xef, 0xaa, 0xfb, 0x43, 0x4d, 0x33, 0x85, 0x45, 0xf9, 0x02, 0x7f, 0x50, 0x3c, 0x9f, 0xa8,
    0x51, 0xa3, 0x40, 0x8f, 0x92, 0x9d, 0x38, 0xf5, 0xbc, 0xb6, 0xda, 0x21, 0x10, 0xff, 0xf3, 0xd2,
    0xcd, 0x0c, 0x13, 0xec, 0x5f, 0x97, 0x44, 0x17, 0xc4, 0xa7, 0x7e, 0x3d, 0x64, 0x5d, 0x19, 0x73,
    0x60, 0x81, 0x4f, 0xdc, 0x22, 0x2a, 0x90, 0x88, 0x46, 0xee, 0xb8, 0x14, 0xde, 0x5e, 0x0b, 0xdb,
    0xe0, 0x32, 0x3a, 0x0a, 0x49, 0x06, 0x24, 0x5c, 0xc2, 0xd3, 0xac, 0x62, 0x91, 0x95, 0xe4, 0x79,
    0xe7, 0xc8, 0x37, 0x6d, 0x8d, 0xd5, 0x4e, 0xa9, 0x6c, 0x56, 0xf4, 0xea, 0x65, 0x7a, 0xae, 0x08,
    0xba, 0x78, 0x25, 0x2e, 0x1c, 0xa6, 0xb4, 0xc6, 0xe8, 0xdd, 0x74, 0x1f, 0x4b, 0xbd, 0x8b, 0x8a,
    0x70, 0x3e, 0xb5, 0x66, 0x48, 0x03, 0xf6, 0x0e, 0x61, 0x35, 0x57, 0xb9, 0x86, 0xc1, 0x1d, 0x9e,
    0xe1, 0xf8, 0x98, 0x11, 0x69, 0xd9, 0x8e, 0x94, 0x9b, 0x1e, 0x87, 0xe9, 0xce, 0x55, 0x28, 0xdf,
    0x8c, 0xa1, 0x89, 0x0d, 0xbf, 0xe6, 0x42, 0x68, 0x41, 0x99, 0x2d, 0x0f, 0xb0, 0x54, 0xbb, 0x16,
)
_PAES_INV_SBOX = [0] * 256
for _pgi, _pgv in enumerate(_PAES_SBOX):
    _PAES_INV_SBOX[_pgv] = _pgi
_PAES_INV_SBOX = tuple(_PAES_INV_SBOX)
_PAES_RCON = (0x00, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36, 0x6c, 0xd8, 0xab, 0x4d)


def _paes_xtime(a):
    return ((a << 1) ^ 0x1b) & 0xff if a & 0x80 else (a << 1) & 0xff


def _paes_gmul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _paes_xtime(a)
        b >>= 1
    return r


def _paes_expand_key(key):
    nk = len(key) // 4
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    for i in range(nk, 4 * (nr + 1)):
        temp = w[i - 1][:]
        if i % nk == 0:
            temp = temp[1:] + temp[:1]
            temp = [_PAES_SBOX[b] for b in temp]
            temp[0] ^= _PAES_RCON[i // nk]
        elif nk > 6 and i % nk == 4:
            temp = [_PAES_SBOX[b] for b in temp]
        w.append([w[i - nk][j] ^ temp[j] for j in range(4)])
    rks = [tuple(w[4 * r + c][row] for c in range(4) for row in range(4))
           for r in range(nr + 1)]
    return rks, nr


def _paes_add_rk(state, rk):
    return [state[i] ^ rk[i] for i in range(16)]


def _paes_sub_bytes(state, inv=False):
    box = _PAES_INV_SBOX if inv else _PAES_SBOX
    return [box[b] for b in state]


def _paes_shift_rows(state):
    out = [0] * 16
    for c in range(4):
        for r in range(4):
            out[4 * c + r] = state[4 * ((c + r) % 4) + r]
    return out


def _paes_inv_shift_rows(state):
    out = [0] * 16
    for c in range(4):
        for r in range(4):
            out[4 * c + r] = state[4 * ((c - r) % 4) + r]
    return out


def _paes_mix_columns(state):
    out = state[:]
    for c in range(4):
        i = 4 * c
        a0, a1, a2, a3 = state[i:i + 4]
        out[i] = _paes_gmul(a0, 2) ^ _paes_gmul(a1, 3) ^ a2 ^ a3
        out[i + 1] = a0 ^ _paes_gmul(a1, 2) ^ _paes_gmul(a2, 3) ^ a3
        out[i + 2] = a0 ^ a1 ^ _paes_gmul(a2, 2) ^ _paes_gmul(a3, 3)
        out[i + 3] = _paes_gmul(a0, 3) ^ a1 ^ a2 ^ _paes_gmul(a3, 2)
    return out


def _paes_inv_mix_columns(state):
    out = state[:]
    for c in range(4):
        i = 4 * c
        a0, a1, a2, a3 = state[i:i + 4]
        out[i] = _paes_gmul(a0, 14) ^ _paes_gmul(a1, 11) ^ _paes_gmul(a2, 13) ^ _paes_gmul(a3, 9)
        out[i + 1] = _paes_gmul(a0, 9) ^ _paes_gmul(a1, 14) ^ _paes_gmul(a2, 11) ^ _paes_gmul(a3, 13)
        out[i + 2] = _paes_gmul(a0, 13) ^ _paes_gmul(a1, 9) ^ _paes_gmul(a2, 14) ^ _paes_gmul(a3, 11)
        out[i + 3] = _paes_gmul(a0, 11) ^ _paes_gmul(a1, 13) ^ _paes_gmul(a2, 9) ^ _paes_gmul(a3, 14)
    return out


def _paes_encrypt_block(block, rks, nr):
    state = _paes_add_rk(list(block), rks[0])
    for r in range(1, nr):
        state = _paes_sub_bytes(state)
        state = _paes_shift_rows(state)
        state = _paes_mix_columns(state)
        state = _paes_add_rk(state, rks[r])
    state = _paes_sub_bytes(state)
    state = _paes_shift_rows(state)
    state = _paes_add_rk(state, rks[nr])
    return bytes(state)


def _paes_decrypt_block(block, rks, nr):
    state = _paes_add_rk(list(block), rks[nr])
    for r in range(nr - 1, 0, -1):
        state = _paes_inv_shift_rows(state)
        state = _paes_sub_bytes(state, inv=True)
        state = _paes_add_rk(state, rks[r])
        state = _paes_inv_mix_columns(state)
    state = _paes_inv_shift_rows(state)
    state = _paes_sub_bytes(state, inv=True)
    state = _paes_add_rk(state, rks[0])
    return bytes(state)


def _paes_key(key):
    if isinstance(key, str):
        key = key.encode("utf-8")
    if len(key) not in (16, 24, 32):
        raise ValueError("AES key must be 16/24/32 bytes")
    return bytes(key), _paes_expand_key(key)


def _paes_clean_b64(text):
    """与 decrypt_secret_key.py 一致：去掉所有空白，并剥离首尾引号。"""
    if isinstance(text, bytes):
        text = text.decode("ascii")
    elif not isinstance(text, str):
        text = "" if text is None else str(text)
    s = "".join(text.split())
    return s.strip("\"'")


def _paes_decrypt_cbc_bytes(ct, key):
    """AES-CBC + PKCS#7 解密，返回去掉填充后的原始明文字节；不强制 UTF-8。"""
    raw, (rks, nr) = _paes_key(key)
    if not ct or len(ct) % 16:
        raise ValueError("ciphertext is not a multiple of the AES block size")
    prev = raw[:16]
    out = bytearray()
    for i in range(0, len(ct), 16):
        blk = ct[i:i + 16]
        dec = _paes_decrypt_block(blk, rks, nr)
        out += bytes(a ^ b for a, b in zip(dec, prev))
        prev = blk
    pad = out[-1]
    if pad < 1 or pad > 16 or out[-pad:] != bytes([pad]) * pad:
        raise ValueError("invalid padding")
    return bytes(out[:-pad])


def _paes_decrypt_b64_bytes(text, key):
    s = _paes_clean_b64(text)
    if not s:
        raise ValueError("invalid base64 data")
    try:
        ct = base64.b64decode(s, validate=True)
    except Exception as e:
        raise ValueError("invalid base64 data") from e
    return _paes_decrypt_cbc_bytes(ct, key)


def _probe_aes_encrypt_b64(text, key):
    raw, (rks, nr) = _paes_key(key)
    data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    pad = 16 - (len(data) % 16)
    data += bytes([pad]) * pad
    prev = raw[:16]
    out = bytearray()
    for i in range(0, len(data), 16):
        blk = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
        enc = _paes_encrypt_block(blk, rks, nr)
        out += enc
        prev = enc
    return base64.b64encode(bytes(out)).decode("ascii")


def _probe_aes_decrypt_b64(text, key):
    return _paes_decrypt_b64_bytes(text, key).decode("utf-8")


def _paes_self_test():
    """NIST FIPS-197 附录 C.3 的 AES-256 单块测试向量（同 decrypt_secret_key.py --self-test）。"""
    key = bytes.fromhex("000102030405060708090a0b0c0d0e0f"
                        "101112131415161718191a1b1c1d1e1f")
    plain = bytes.fromhex("00112233445566778899aabbccddeeff")
    cipher = bytes.fromhex("8ea2b7ca516745bfeafc49904b496089")
    _, (rks, nr) = _paes_key(key)
    return {
        "ok": _paes_decrypt_block(cipher, rks, nr) == plain,
        "vector": "FIPS-197 C.3 AES-256",
    }


def _probe_key(env):
    uid, org_id = _probe_user_ids(env)
    return hashlib.pbkdf2_hmac("sha256", str(uid).encode(), (str(org_id) + "_deepflow").encode(), 10000, 32)


# ---- 缓存 / 小工具
def _probe_cache_get(store, key, ttl):
    with _PROBE_CACHE_LOCK:
        item = store.get(key)
        if item and time.time() - item.get("at", 0) < ttl:
            return item.get("value")
    return None


def _probe_cache_put(store, key, value):
    with _PROBE_CACHE_LOCK:
        store[key] = {"at": time.time(), "value": value}


def _probe_as_bool(v, default=True):
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() not in ("0", "false", "no", "off", "")


def _probe_default_thresholds(cmd):
    lat = {"ping": 300, "tcping": 300, "curl": 1000, "dig": 800, "traceroute": 0}.get(cmd, 500)
    return {"availability": 95, "latency": lat, "loss": 5}


def _probe_cmd_label(cmd):
    return _PROBE_CMD_LABEL.get(cmd, cmd or "-")


def _probe_norm_str_list(v):
    """把前端传来的字符串 / 数组规范化为去重排序后的字符串列表。"""
    if isinstance(v, str):
        vals = [x.strip() for x in re.split(r"[,，\n]+", v)]
    elif isinstance(v, (list, tuple, set)):
        vals = [str(x).strip() for x in v if x is not None]
    else:
        vals = []
    return sorted(dict.fromkeys([x for x in vals if x]))


def _probe_normalize_task(raw, existing=None):
    """校验并规范化一个任务；不改 store，不写盘。"""
    raw = raw if isinstance(raw, dict) else {}
    tid = str(raw.get("id") or (existing or {}).get("id") or uuid.uuid4().hex[:10])
    name = str(raw.get("name") or "").strip()
    if not name:
        raise ApiError("任务名称必填")
    if len(name) > 120:
        raise ApiError("任务名称不能超过 120 个字符")
    eid = str(raw.get("env") or "").strip()
    env = next((e for e in STORE.get("envs", []) if e.get("id") == eid), None)
    if not env:
        raise ApiError("环境不存在")
    cmd = str(raw.get("cmd") or "").strip().lower()
    if cmd not in _PROBE_CMD_WHITELIST:
        raise ApiError("不支持的拨测协议：%s" % cmd)

    # 节点范围：explicit（单个 / 多个 / 全选当前筛选）、all（全部节点，动态）、group（按组，动态）
    available = _probe_available(env)
    by_name = {a.get("name"): a for a in available if a.get("name")}
    group_names_available = {g.get("name") for g in _probe_groups(env, available) if g.get("name")}
    mode = str(raw.get("agent_mode") or "").strip().lower()
    if mode in ("single", "multi"):
        mode = "explicit"
    if mode not in ("explicit", "all", "group"):
        mode = "group" if raw.get("agent_groups") else "explicit"
    agent_names = _probe_norm_str_list(raw.get("agents"))
    if not agent_names:
        legacy = str(raw.get("agent") or "").strip()
        if legacy:
            agent_names = [legacy]
    agent_group_names = _probe_norm_str_list(raw.get("agent_groups"))
    old_agents = set()
    old_groups = set()
    if existing:
        old_agents = set(existing.get("agents") or [])
        if existing.get("agent"):
            old_agents.add(existing.get("agent"))
        old_groups = set(existing.get("agent_groups") or [])
    if mode == "explicit":
        if not agent_names:
            raise ApiError("请至少选择一个节点")
        missing = [n for n in agent_names if n not in by_name and n not in old_agents]
        if missing:
            raise ApiError("节点不存在、已禁用或为 Windows 节点：%s" % "、".join(missing[:8]))
        agent_group_names = []
        candidates = list(agent_names)
    elif mode == "group":
        if not agent_group_names:
            raise ApiError("请至少选择一个节点组")
        missing = [g for g in agent_group_names if g not in group_names_available and g not in old_groups]
        if missing:
            raise ApiError("节点组不存在或没有可用节点：%s" % "、".join(missing[:8]))
        agent_names = []
        gs = set(agent_group_names)
        cand = [a.get("name") for a in available
                if a.get("name") and (a.get("group") or "") in gs]
        if not cand:
            raise ApiError("所选节点组下没有可用节点，请确认节点在线且已加入该组")
        candidates = cand
    else:
        if not available:
            raise ApiError("当前环境没有可用的 Linux 节点")
        agent_names = []
        agent_group_names = []
        candidates = [a.get("name") for a in available if a.get("name")]

    params_in = raw.get("params") or {}
    if not isinstance(params_in, dict):
        raise ApiError("拨测参数格式错误")
    params = {}
    for k, v in params_in.items():
        if v is None:
            continue
        sv = str(v)
        if sv == "":
            continue
        params[str(k)] = sv
    # 用 DeepFlow 返回的命令参数定义校验必填 / 参数名 / 正则。
    # 多节点时逐个候选尝试（最多 20 个），避免第一个节点暂时不可达就拒绝整个任务。
    cmd_agent = None
    cmds = None
    last_cmd_err = None
    for _cand in candidates[:20]:
        try:
            cmds = _probe_commands(env, _cand)
            cmd_agent = _cand
            break
        except Exception as _e:
            last_cmd_err = _e
    if cmds is None:
        raise ApiError("无法获取所选节点的拨测命令：%s" %
                       str(last_cmd_err or "没有可用节点")[:300])
    info = cmds.get(cmd)
    if not info:
        raise ApiError("节点 %s 不支持 %s 拨测" % (cmd_agent, cmd))
    defs = info.get("params") or []
    allowed = {p.get("name") for p in defs if p.get("name")}
    unknown = sorted(set(params) - allowed)
    if unknown:
        raise ApiError("不支持的拨测参数：%s" % ", ".join(unknown))
    for p in defs:
        key = p.get("name")
        if not key:
            continue
        val = params.get(key)
        req = bool(p.get("required"))
        if req and not val:
            raise ApiError("缺少必填参数 %s" % key)
        if val is None:
            continue
        rx = p.get("regex") or ""
        if rx:
            try:
                if not re.match(r"^(?:%s)$" % rx, val):
                    raise ApiError("参数 %s 格式不正确" % key)
            except re.error:
                pass
    # 额外的安全约束：除 curl 的 body/headers 外，参数值不允许换行 / NUL
    for k, v in params.items():
        if k == "body" and cmd == "curl":
            continue
        if "\x00" in v or (k != "headers" and ("\n" in v or "\r" in v)):
            raise ApiError("参数 %s 包含非法字符" % k)
    if cmd in ("ping", "tcping", "traceroute"):
        host = params.get("host") or ""
        if not _PROBE_HOST_RE.match(host):
            raise ApiError("目标主机格式不正确")
    if cmd == "ping":
        if "size" in params:
            try:
                if not (1 <= int(params["size"]) <= 65500):
                    raise ValueError
            except Exception:
                raise ApiError("ping 包大小必须在 1–65500 字节之间")
        for k in ("count", "timeout"):
            if k in params and int(params[k]) > 60:
                raise ApiError("%s 不能超过 60" % k)
    if cmd == "tcping":
        try:
            if not (1 <= int(params.get("port", "0")) <= 65535):
                raise ValueError
        except Exception:
            raise ApiError("端口必须在 1–65535 之间")
        for k in ("count", "timeout"):
            if k in params and int(params[k]) > 60:
                raise ApiError("%s 不能超过 60" % k)
    if cmd == "curl":
        url = params.get("url") or ""
        if not re.match(r"^https?://", url, re.I) or len(url) > 2048:
            raise ApiError("URL 必须是 http:// 或 https:// 开头且不超过 2048 字符")
        if any(c in url for c in (" ", "\t", "\r", "\n")):
            raise ApiError("URL 不能包含空白字符")
        if len(params.get("headers") or "") > 16384:
            raise ApiError("请求头过长")
        if len(params.get("body") or "") > 65536:
            raise ApiError("请求体过长")
    if cmd == "dig":
        domain = params.get("domain") or ""
        if not domain or len(domain) > 255 or not _PROBE_DOMAIN_RE.match(domain):
            raise ApiError("域名格式不正确")
    if cmd == "traceroute":
        if "max_hops" in params:
            try:
                if not (1 <= int(params["max_hops"]) <= 64):
                    raise ValueError
            except Exception:
                raise ApiError("最大跳数必须在 1–64 之间")
    try:
        interval = int(float(raw.get("interval") or 60))
    except Exception:
        interval = 60
    interval = max(30, min(86400, interval))
    thr = _probe_default_thresholds(cmd)
    src_thr = raw.get("thresholds") if isinstance(raw.get("thresholds"), dict) else {}
    for k in ("availability", "latency", "loss"):
        if k in src_thr and src_thr[k] not in (None, ""):
            try:
                thr[k] = float(src_thr[k])
            except Exception:
                pass
    thr["availability"] = max(0.0, min(100.0, float(thr["availability"])))
    thr["latency"] = max(0.0, float(thr["latency"]))
    thr["loss"] = max(0.0, min(100.0, float(thr["loss"])))
    now = int(time.time())
    task = {
        "id": tid, "name": name, "env": eid,
        "agent": agent_names[0] if mode == "explicit" and agent_names else "",
        "agent_mode": mode, "agents": agent_names, "agent_groups": agent_group_names,
        "cmd": cmd, "params": params, "interval": interval, "thresholds": thr,
        "enabled": _probe_as_bool(raw.get("enabled"), (existing or {}).get("enabled", True)),
        "created": int((existing or {}).get("created") or raw.get("created") or now),
        "updated": now,
        "last_run": int((existing or {}).get("last_run") or 0) or None,
    }
    return task


def _probe_load_store():
    global _PROBE_STORE
    out = {"version": 1, "tasks": [], "runs": {}}
    try:
        with open(_PROBE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        raw = {}
    except Exception:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    tasks = []
    seen = set()
    for item in (raw.get("tasks") or []):
        if not isinstance(item, dict):
            continue
        tid = str(item.get("id") or "").strip() or uuid.uuid4().hex[:10]
        if tid in seen:
            continue
        if item.get("cmd") not in _PROBE_CMD_WHITELIST:
            continue
        try:
            task = _probe_normalize_loaded_task(item, tid)
        except Exception:
            continue
        seen.add(tid)
        tasks.append(task)
    runs = {}
    raw_runs = raw.get("runs") if isinstance(raw.get("runs"), dict) else {}
    task_by_id = {t["id"]: t for t in tasks}
    for tid in seen:
        arr = raw_runs.get(tid)
        if not isinstance(arr, list):
            runs[tid] = []
            continue
        task = task_by_id.get(tid) or {}
        fallback_agent = task.get("agent") or ""
        clean = []
        for r in arr:
            if not isinstance(r, dict):
                continue
            try:
                rec = {
                    "ts": int(r.get("ts") or 0),
                    "ok": bool(r.get("ok")),
                    "lat": float(r["lat"]) if r.get("lat") is not None else None,
                    "loss": float(r["loss"]) if r.get("loss") is not None else None,
                    "code": r.get("code"),
                    "err": str(r.get("err") or "")[:500],
                    "dur": float(r["dur"]) if r.get("dur") is not None else None,
                    "agent": str(r.get("agent") if r.get("agent") is not None else fallback_agent)[:200],
                }
                fk = r.get("failure_kind")
                rec["failure_kind"] = fk if fk in ("start", "target") else _probe_run_kind(r)
                ce = r.get("cert_expire")
                if ce is not None:
                    try:
                        rec["cert_expire"] = int(ce)
                    except Exception:
                        pass
                if r.get("cert_error"):
                    rec["cert_error"] = str(r.get("cert_error"))[:200]
                if r.get("out") is not None:
                    rec["out"] = str(r.get("out"))[:4000]
                clean.append(rec)
            except Exception:
                continue
        clean.sort(key=lambda x: x.get("ts") or 0)
        clean = clean[-_PROBE_RUNS_MAX:]
        # 只保留最近 N 条输出，避免 probe.json 无限增长
        if len(clean) > _PROBE_OUT_KEEP:
            for r in clean[:-_PROBE_OUT_KEEP]:
                if "out" in r:
                    r.pop("out", None)
        runs[tid] = clean
    out["tasks"] = tasks
    out["runs"] = runs
    _PROBE_STORE = out


def _probe_normalize_loaded_task(item, tid):
    """从磁盘加载时不做网络校验（DeepFlow 可能暂时不可达），只做本地规范化。"""
    cmd = str(item.get("cmd") or "").strip().lower()
    params = {}
    for k, v in (item.get("params") or {}).items():
        if v is not None and str(v) != "":
            params[str(k)] = str(v)
    thr = _probe_default_thresholds(cmd)
    src_thr = item.get("thresholds") if isinstance(item.get("thresholds"), dict) else {}
    for k in ("availability", "latency", "loss"):
        if k in src_thr and src_thr[k] not in (None, ""):
            try:
                thr[k] = float(src_thr[k])
            except Exception:
                pass
    try:
        interval = int(float(item.get("interval") or 60))
    except Exception:
        interval = 60
    last_run = item.get("last_run")
    try:
        last_run = int(last_run) if last_run else None
    except Exception:
        last_run = None
    mode = str(item.get("agent_mode") or "").strip().lower()
    if mode in ("single", "multi"):
        mode = "explicit"
    agent_names = _probe_norm_str_list(item.get("agents"))
    legacy_agent = str(item.get("agent") or "").strip()
    if not agent_names and legacy_agent:
        agent_names = [legacy_agent]
    agent_group_names = _probe_norm_str_list(item.get("agent_groups"))
    if mode not in ("explicit", "all", "group"):
        mode = "group" if agent_group_names else "explicit"
    if mode == "explicit":
        agent_group_names = []
    elif mode == "group":
        agent_names = []
    else:
        agent_names = []
        agent_group_names = []
    return {
        "id": tid,
        "name": str(item.get("name") or "未命名任务")[:120],
        "env": str(item.get("env") or ""),
        "agent": agent_names[0] if mode == "explicit" and agent_names else "",
        "agent_mode": mode,
        "agents": agent_names,
        "agent_groups": agent_group_names,
        "cmd": cmd,
        "params": params,
        "interval": max(30, min(86400, interval)),
        "thresholds": {
            "availability": max(0.0, min(100.0, float(thr["availability"]))),
            "latency": max(0.0, float(thr["latency"])),
            "loss": max(0.0, min(100.0, float(thr["loss"]))),
        },
        "enabled": _probe_as_bool(item.get("enabled"), True),
        "created": int(item.get("created") or 0) or None,
        "updated": int(item.get("updated") or 0) or None,
        "last_run": last_run,
    }


def _probe_save_store_locked():
    tmp = _PROBE_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_PROBE_STORE, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, _PROBE_FILE)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass


# ---- DeepFlow 实时拨测接口
def _probe_agents(env, force=False):
    key = env["id"]
    if not force:
        hit = _probe_cache_get(_PROBE_AGENT_CACHE, key, 60)
        if hit is not None:
            return hit
    j = env_request(env, "/api/deepflow-server/v1/vtaps/")
    if isinstance(j, dict) and j.get("OPT_STATUS") not in (None, "SUCCESS"):
        raise ApiError("获取节点列表失败：%s" % (j.get("DESCRIPTION") or j.get("OPT_STATUS") or "未知错误"))
    data = j.get("DATA") if isinstance(j, dict) else j
    if not isinstance(data, list):
        raise ApiError("节点列表返回格式异常")
    rows = []
    for a in data:
        if not isinstance(a, dict):
            continue
        if a.get("ENABLE") == 0:
            continue
        # OS_TYPE=5 是 Windows，实时拨测不支持；有些旧环境 OS_TYPE 缺失但 OS 名称含 Windows
        if a.get("OS_TYPE") == 5 or "windows" in str(a.get("OS") or "").lower():
            continue
        nm = str(a.get("NAME") or "").strip()
        if not nm:
            continue
        state = a.get("STATE")
        state_num = state if isinstance(state, int) else _res_int(state)
        # 只保留运行中（或状态未知）的节点；失联 / 禁用 / 未注册无法执行实时拨测
        if state_num in (0, 2, 3):
            continue
        rows.append({
            "name": nm,
            "id": a.get("ID"),
            "host": a.get("CTRL_IP") or a.get("LAUNCH_SERVER") or "",
            "os": a.get("OS") or "",
            "os_type": a.get("OS_TYPE"),
            "state": state,
            "state_label": _VTAP_STATE_LABEL.get(state, "未知") if isinstance(state, int) else "未知",
            "group": a.get("VTAP_GROUP_NAME") or "",
            "type": a.get("TYPE"),
            "type_label": _res_agent_type_label(a.get("TYPE")),
        })
    rows.sort(key=lambda x: x["name"].casefold())
    group_counts = {}
    for a in rows:
        g = a.get("group") or ""
        if g:
            group_counts[g] = group_counts.get(g, 0) + 1
    out = {
        "agents": rows, "count": len(rows),
        "groups": [{"name": k, "count": v} for k, v in sorted(group_counts.items())],
        "cached_at": int(time.time()),
    }
    _probe_cache_put(_PROBE_AGENT_CACHE, key, out)
    return out


def _probe_available(env, force=False):
    return _probe_agents(env, force=force).get("agents") or []


def _probe_groups(env, available=None):
    """当前环境可用的节点组（排除组名为空的节点）。"""
    avail = available if available is not None else _probe_available(env)
    counts = {}
    for a in avail:
        g = a.get("group") or ""
        if g:
            counts[g] = counts.get(g, 0) + 1
    return [{"name": k, "count": v} for k, v in sorted(counts.items())]


def _probe_resolve_agents(env, task, available=None):
    """把任务节点范围解析成实际要执行的节点名列表。

    - explicit：存储的节点列表（旧任务只有 agent 字段时兼容为单个）
    - all：当前环境所有可用 Linux 节点（动态）
    - group：所选组下所有可用节点（动态）
    """
    mode = task.get("agent_mode") or "explicit"
    if mode == "all":
        avail = available if available is not None else _probe_available(env)
        return [a.get("name") for a in avail if a.get("name")]
    if mode == "group":
        avail = available if available is not None else _probe_available(env)
        groups = set(task.get("agent_groups") or [])
        return [a.get("name") for a in avail if a.get("name") and (a.get("group") or "") in groups]
    names = task.get("agents")
    if not names:
        names = [task.get("agent")] if task.get("agent") else []
    out = []
    seen = set()
    for n in names:
        s = str(n or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _probe_agent_label(task, resolved):
    mode = task.get("agent_mode") or "explicit"
    if mode == "all":
        return "全部节点"
    if mode == "group":
        gs = task.get("agent_groups") or []
        if not gs:
            return "按节点组"
        if len(gs) <= 2:
            return "按组：" + "、".join(gs)
        return "按组：%s 等 %d 组" % (gs[0], len(gs))
    names = resolved or (task.get("agents") or [])
    if len(names) == 1:
        return names[0]
    if not names:
        return "未选择节点"
    return "%d 个节点" % len(names)


def _probe_commands(env, agent, force=False):
    key = (env["id"], agent)
    if not force:
        hit = _probe_cache_get(_PROBE_CMD_CACHE, key, 600)
        if hit is not None:
            return hit
    if not agent:
        raise ApiError("节点名称为空")
    path = "/api/deepflow-server/v1/agent/%s/cmd?type=probe" % urllib.parse.quote(agent, safe="")
    j = env_request(env, path)
    if isinstance(j, dict) and j.get("OPT_STATUS") not in (None, "SUCCESS"):
        desc = j.get("DESCRIPTION") or ""
        status = j.get("OPT_STATUS") or ""
        if "LICENSE" in str(status) or "拨测" in desc:
            desc = desc or "该节点未开启拨测功能"
        raise ApiError("获取拨测命令失败：%s" % (desc or status or "未知错误"))
    data = j.get("DATA") if isinstance(j, dict) else j
    cmds = data.get("remote_commands") if isinstance(data, dict) else None
    if not isinstance(cmds, list):
        raise ApiError("拨测命令列表返回格式异常")
    out = {}
    for c in cmds:
        if not isinstance(c, dict):
            continue
        nm = c.get("cmd")
        if nm in _PROBE_CMD_WHITELIST:
            out[nm] = c
    if not out:
        raise ApiError("该节点未开启拨测功能或没有可用的拨测命令")
    _probe_cache_put(_PROBE_CMD_CACHE, key, out)
    return out


def _probe_user_ids(env):
    key = env["id"]
    hit = _probe_cache_get(_PROBE_USER_CACHE, key, 1800)
    if hit is not None:
        return hit
    j = env_request(env, "/api/fuser/v1/users/current")
    if isinstance(j, dict) and j.get("OPT_STATUS") not in (None, "SUCCESS"):
        raise ApiError("获取 DeepFlow 当前用户失败：%s" % (j.get("DESCRIPTION") or j.get("OPT_STATUS") or "未知错误"))
    data = j.get("DATA") if isinstance(j, dict) else j
    if not isinstance(data, dict) or data.get("ID") is None or data.get("ORG_ID") is None:
        raise ApiError("DeepFlow 未返回当前用户 / 组织 ID，无法进行实时拨测加密通信")
    ids = (int(data["ID"]), int(data["ORG_ID"]))
    _probe_cache_put(_PROBE_USER_CACHE, key, ids)
    return ids


def _probe_http(env, path, body=None, method=None, raw_body=None, timeout=95):
    """带 DeepFlow 认证的原始 HTTP 调用；返回 (http_code, json_obj)，不抛 HTTP 错误。"""
    data = raw_body
    if data is None and body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    elif isinstance(data, str):
        data = data.encode("utf-8")
    method = method or ("POST" if data is not None else "GET")
    last_err = None
    for attempt in range(2):
        try:
            headers = _auth_headers(env, force=(attempt > 0))
        except Exception as e:
            return 0, {"OPT_STATUS": "AUTH_ERROR", "DESCRIPTION": str(e)}
        h = {"Content-Type": "application/json"}
        h.update(headers)
        req = urllib.request.Request(base_url(env) + path, data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                code = getattr(r, "status", 200)
                txt = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            code = e.code
            try:
                txt = e.read().decode("utf-8", "replace")
            except Exception:
                txt = ""
        except Exception as e:
            last_err = e
            if attempt == 0 and env.get("authType") != "apikey":
                continue
            return 0, {"OPT_STATUS": "NETWORK_ERROR", "DESCRIPTION": str(e)}
        try:
            obj = json.loads(txt) if txt else {}
        except Exception:
            obj = {"OPT_STATUS": "INVALID_RESPONSE", "DESCRIPTION": txt[:800]}
        if code == 401 and attempt == 0 and env.get("authType") != "apikey":
            continue
        return code, obj if isinstance(obj, dict) else {"DATA": obj}
    return 0, {"OPT_STATUS": "NETWORK_ERROR", "DESCRIPTION": str(last_err or "请求失败")}


def _probe_enc_mode(env, mode=None):
    key = env["id"]
    with _PROBE_CACHE_LOCK:
        if mode is None:
            item = _PROBE_ENC_CACHE.get(key)
            if item and time.time() - item.get("at", 0) < 1800:
                return item.get("value")
            return None
        _PROBE_ENC_CACHE[key] = {"at": time.time(), "value": mode}
    return None


def _probe_needs_encrypt(code, obj):
    if code != 400:
        return False
    txt = (str(obj.get("DESCRIPTION") or "") + " " + str(obj.get("OPT_STATUS") or "")).lower()
    return "base64" in txt or "crypted" in txt or "encrypt" in txt or "加密" in txt


def _probe_exec_command(env, agent, cmd, params):
    """执行一次实时拨测，返回 {ok, output, error, http_code, elapsed_ms, opt_status}。"""
    t0 = time.time()
    cmds = _probe_commands(env, agent)
    info = cmds.get(cmd)
    if not info:
        return {"ok": False, "output": "", "error": "节点不支持 %s 拨测" % cmd,
                "http_code": 0, "elapsed_ms": 0, "opt_status": ""}
    clean = {}
    for k, v in (params or {}).items():
        if v is None or str(v) == "":
            continue
        clean[str(k)] = str(v)
    # curl 强制开启 verbose，否则 DeepFlow 会隐藏响应正文之外的状态信息，拿不到 HTTP 状态码
    if cmd == "curl":
        clean["verbose"] = "true"
    req = {
        "output_format": int(info.get("output_format") or 0),
        "cmd": cmd,
        "command_ident": info.get("ident"),
        "params": [{"key": k, "value": v} for k, v in clean.items()],
    }
    path = "/api/deepflow-server/v1/agent/%s/cmd/run" % urllib.parse.quote(agent, safe="")
    mode = _probe_enc_mode(env)
    code = 0
    obj = {}
    if mode == "enc":
        keyb = _probe_key(env)
        raw = _probe_aes_encrypt_b64(json.dumps(req, ensure_ascii=False), keyb)
        code, obj = _probe_http(env, path, raw_body=raw, method="POST")
    elif mode == "plain":
        code, obj = _probe_http(env, path, body=req)
    else:
        code, obj = _probe_http(env, path, body=req)
        if _probe_needs_encrypt(code, obj):
            try:
                keyb = _probe_key(env)
                raw = _probe_aes_encrypt_b64(json.dumps(req, ensure_ascii=False), keyb)
                code, obj = _probe_http(env, path, raw_body=raw, method="POST")
                if not (code == 400 and _probe_needs_encrypt(code, obj)):
                    _probe_enc_mode(env, "enc")
            except Exception as e:
                return {"ok": False, "output": "", "error": "实时拨测加密失败：%s" % e,
                        "http_code": code, "elapsed_ms": round((time.time() - t0) * 1000, 1), "opt_status": ""}
        elif code and code != 400 and not _probe_needs_encrypt(code, obj):
            _probe_enc_mode(env, "plain")
    elapsed_ms = round((time.time() - t0) * 1000, 1)
    status = str(obj.get("OPT_STATUS") or "")
    data = obj.get("DATA")
    output = ""
    error = ""
    use_enc = (mode == "enc") or (_probe_enc_mode(env) == "enc")
    if use_enc and isinstance(data, str):
        try:
            keyb = _probe_key(env)
            output = _probe_aes_decrypt_b64(data, keyb)
        except Exception as e:
            return {"ok": False, "output": "", "error": "解析 DeepFlow 加密响应失败：%s" % e,
                    "http_code": code, "elapsed_ms": elapsed_ms, "opt_status": status}
    elif isinstance(data, str):
        output = data
    elif data is not None:
        output = json.dumps(data, ensure_ascii=False)
    if code >= 400 or (status and status != "SUCCESS"):
        desc = obj.get("DESCRIPTION") or obj.get("OPT_STATUS_EN") or status or ("HTTP %s" % code)
        if not error:
            error = str(desc)
        return {"ok": False, "output": output, "error": error,
                "http_code": code, "elapsed_ms": elapsed_ms, "opt_status": status}
    return {"ok": True, "output": output, "error": error,
            "http_code": code, "elapsed_ms": elapsed_ms, "opt_status": status}


def _probe_parse_duration(num, unit):
    try:
        v = float(num)
    except Exception:
        return None
    u = (unit or "ms").strip().lower()
    if u in ("ns",):
        return v / 1e6
    if u in ("us", "µs", "μs"):
        return v / 1e3
    if u in ("ms",):
        return v
    if u in ("s", "sec", "secs", "second", "seconds"):
        return v * 1e3
    return v


def _probe_parse_output(cmd, output, elapsed_ms):
    out = output or ""
    def num(x):
        try:
            return float(x)
        except Exception:
            return None

    if cmd == "ping":
        m = re.search(r"(\d+)\s+packets transmitted,\s*(\d+)\s+(?:packets\s+)?received", out)
        if not m:
            return {"ok": False, "lat": None, "loss": None, "code": None,
                    "err": "未找到 ping 统计信息", "out": out[:1200]}
        sent, recv = int(m.group(1)), int(m.group(2))
        loss = None
        lm = re.search(r"([\d.]+)%\s+packet loss", out)
        if lm:
            loss = num(lm.group(1))
        lat = None
        rm = re.search(r"(?:rtt|round-trip)\s+min/avg/max(?:/[A-Za-z]+)?\s*=\s*([\d.]+)/([\d.]+)/([\d.]+)", out)
        if rm:
            lat = num(rm.group(2))
        ok = sent > 0 and recv > 0
        err = "" if ok else ("目标无响应" if sent else "未发送数据包")
        if ok and loss is not None and loss >= 100:
            ok = False
            err = "100% 丢包"
        return {"ok": ok, "lat": lat, "loss": loss, "code": None, "err": err, "out": out[:1200]}

    if cmd == "tcping":
        m = re.search(r"(\d+)\s+probes sent,\s*(\d+)\s+successful", out)
        if not m:
            return {"ok": False, "lat": None, "loss": None, "code": None,
                    "err": "未找到 tcping 统计信息", "out": out[:1200]}
        sent, okn = int(m.group(1)), int(m.group(2))
        lm = re.search(r"([\d.]+)%\s+packet loss", out)
        loss = num(lm.group(1)) if lm else None
        lat = None
        rm = re.search(r"Round-trip\s+min/avg/max\s*=\s*([\d.]+)([A-Za-zµμ]+)/([\d.]+)([A-Za-zµμ]+)/([\d.]+)([A-Za-zµμ]+)", out)
        if rm:
            lat = _probe_parse_duration(rm.group(3), rm.group(4))
        ok = sent > 0 and okn > 0
        return {"ok": ok, "lat": lat, "loss": loss, "code": None,
                "err": "" if ok else "目标端口不可达或无响应", "out": out[:1200]}

    if cmd == "curl":
        code = None
        sm = re.search(r"(?m)^\s*<\s*HTTP/\S+\s+(\d{3})\b", out)
        if sm:
            try:
                code = int(sm.group(1))
            except Exception:
                code = None
        if code is None:
            # 兼容旧版本 / 极简输出：即使拿不到状态码，命令成功也算可达
            return {"ok": True, "lat": elapsed_ms, "loss": None, "code": None,
                    "err": "", "out": out[:1200]}
        ok = 100 <= code < 400
        return {"ok": ok, "lat": elapsed_ms, "loss": None, "code": code,
                "err": "" if ok else ("HTTP %s" % code), "out": out[:1200]}

    if cmd == "dig":
        st = None
        sm = re.search(r"status:\s*([A-Za-z][A-Za-z ]*)", out)
        if sm:
            st = " ".join(sm.group(1).strip().split()).upper()
            if st == "SERVER FAILURE":
                st = "SERVFAIL"
            elif st == "NAME ERROR":
                st = "NXDOMAIN"
        lat = None
        qm = re.search(r"Query time:\s*([\d.]+)\s*([A-Za-zµμ]+)", out)
        if qm:
            lat = _probe_parse_duration(qm.group(1), qm.group(2))
        ok = st == "NOERROR"
        return {"ok": ok, "lat": lat, "loss": None, "code": st,
                "err": "" if ok else (("DNS 状态：%s" % st) if st else "未找到 DNS 状态"), "out": out[:1200]}

    if cmd == "traceroute":
        st = None
        sm = re.search(r"Status:\s*(\w+)", out)
        if sm:
            st = sm.group(1)
        ok = (st or "").lower() == "done" if st is not None else True
        return {"ok": ok, "lat": None, "loss": None, "code": st,
                "err": "" if ok else ("Traceroute 未完成：%s" % (st or "未知")), "out": out[:1200]}

    return {"ok": True, "lat": None, "loss": None, "code": None, "err": "", "out": out[:1200]}


def _probe_cert_target(url):
    """HTTPS URL -> (host, port)；非 HTTPS / URL 非法返回 None。"""
    try:
        u = urllib.parse.urlsplit(str(url or "").strip())
    except Exception:
        return None
    if (u.scheme or "").lower() != "https":
        return None
    host = (u.hostname or "").strip()
    if not host:
        return None
    try:
        port = int(u.port or 443)
    except Exception:
        return None
    if not (1 <= port <= 65535):
        return None
    return host, port


def _probe_der_tlv(buf, pos):
    """读取一个 DER TLV，返回 (tag, value_start, value_end)。"""
    if pos < 0 or pos >= len(buf):
        raise ValueError("DER 数据不完整")
    tag = buf[pos]
    pos += 1
    if pos >= len(buf):
        raise ValueError("DER 数据不完整")
    ln = buf[pos]
    pos += 1
    if ln & 0x80:
        n = ln & 0x7F
        if not n or n > 4 or pos + n > len(buf):
            raise ValueError("DER 长度非法")
        ln = int.from_bytes(buf[pos:pos + n], "big")
        pos += n
    if ln < 0 or pos + ln > len(buf):
        raise ValueError("DER 长度越界")
    return tag, pos, pos + ln


def _probe_der_time(raw, tag):
    """DER UTCTime / GeneralizedTime -> UTC 秒级时间戳。"""
    s = raw.decode("ascii")
    if tag == 0x17:  # UTCTime: YYMMDDHHMMSSZ
        if len(s) < 13 or not s.endswith("Z") or not s[:-1].isdigit():
            raise ValueError("证书时间格式异常")
        year = int(s[0:2])
        year = 2000 + year if year < 50 else 1900 + year
        rest = s[2:12]
    elif tag == 0x18:  # GeneralizedTime: YYYYMMDDHHMMSS[.fff]Z
        if not s.endswith("Z") or not s[:-1].replace(".", "", 1).isdigit():
            raise ValueError("证书时间格式异常")
        body = s[:-1]
        if "." in body:
            body = body.split(".", 1)[0]
        if len(body) < 14:
            raise ValueError("证书时间格式异常")
        year = int(body[0:4])
        rest = body[4:14]
    else:
        raise ValueError("证书时间类型异常")
    dt = datetime.datetime(
        year, int(rest[0:2]), int(rest[2:4]), int(rest[4:6]),
        int(rest[6:8]), int(rest[8:10]), tzinfo=datetime.timezone.utc)
    return int(dt.timestamp())


def _probe_cert_not_after(der):
    """从 DER 证书中解析 notAfter（UTC 秒级时间戳）。"""
    if not der:
        raise ValueError("证书数据为空")
    tag, p, _ = _probe_der_tlv(der, 0)
    if tag != 0x30:
        raise ValueError("证书结构异常")
    tag, tbs_p, _ = _probe_der_tlv(der, p)
    if tag != 0x30:
        raise ValueError("证书结构异常")
    q = tbs_p
    tag, v, nxt = _probe_der_tlv(der, q)
    if tag == 0xA0:  # 可选 version
        q = nxt
        tag, v, nxt = _probe_der_tlv(der, q)
    if tag != 0x02:  # serialNumber
        raise ValueError("证书结构异常")
    q = nxt
    for _ in range(2):  # signatureAlgorithm + issuer
        tag, v, nxt = _probe_der_tlv(der, q)
        if tag != 0x30:
            raise ValueError("证书结构异常")
        q = nxt
    tag, v, nxt = _probe_der_tlv(der, q)  # validity
    if tag != 0x30:
        raise ValueError("证书结构异常")
    q = v
    tag, v, nxt = _probe_der_tlv(der, q)  # notBefore
    q = nxt
    tag, v, nxt = _probe_der_tlv(der, q)  # notAfter
    return _probe_der_time(der[v:nxt], tag)


def _probe_cert_fetch(host, port):
    """平台侧 TLS 握手读取目标证书有效期；不校验证书链，过期证书也能读到 notAfter。"""
    host_ascii = host
    try:
        host_ascii = host.encode("idna").decode("ascii")
    except Exception:
        pass
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((host_ascii, port), timeout=_PROBE_CERT_TIMEOUT) as sock:
            with ctx.wrap_socket(sock, server_hostname=host_ascii) as ss:
                der = ss.getpeercert(binary_form=True)
        if not der:
            return {"cert_error": "未获取到服务器证书"}
        return {"cert_expire": _probe_cert_not_after(der)}
    except Exception as e:
        msg = str(e) or e.__class__.__name__
        return {"cert_error": "证书检测失败：%s" % msg[:200]}


def _probe_cert_key_lock(key):
    with _PROBE_CERT_LOCK:
        lk = _PROBE_CERT_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _PROBE_CERT_LOCKS[key] = lk
        return lk


def _probe_cert_check(url):
    """检查 HTTPS 证书有效期；成功 / 失败结果短暂缓存，避免多节点重复握手。"""
    target = _probe_cert_target(url)
    if not target:
        return {}
    host, port = target
    key = (host.lower(), port)
    now = time.time()
    with _PROBE_CERT_LOCK:
        item = _PROBE_CERT_CACHE.get(key)
        if item and now - item.get("at", 0) < item.get("ttl", 0):
            return dict(item.get("value") or {})
    lk = _probe_cert_key_lock(key)
    with lk:
        now = time.time()
        with _PROBE_CERT_LOCK:
            item = _PROBE_CERT_CACHE.get(key)
            if item and now - item.get("at", 0) < item.get("ttl", 0):
                return dict(item.get("value") or {})
        value = _probe_cert_fetch(host, port)
        ttl = _PROBE_CERT_TTL if value.get("cert_expire") else _PROBE_CERT_FAIL_TTL
        with _PROBE_CERT_LOCK:
            _PROBE_CERT_CACHE[key] = {"at": time.time(), "value": value, "ttl": ttl}
            if len(_PROBE_CERT_CACHE) > 512:
                cutoff = time.time() - max(_PROBE_CERT_TTL, _PROBE_CERT_FAIL_TTL) * 4
                for k in [k for k, it in _PROBE_CERT_CACHE.items() if it.get("at", 0) < cutoff]:
                    _PROBE_CERT_CACHE.pop(k, None)
                    _PROBE_CERT_LOCKS.pop(k, None)
        return dict(value)


def _probe_target(task):
    p = task.get("params") or {}
    cmd = task.get("cmd") or ""
    if cmd in ("ping", "traceroute"):
        return p.get("host") or ""
    if cmd == "tcping":
        host = p.get("host") or ""
        return host + ((":" + str(p.get("port"))) if p.get("port") else "")
    if cmd == "curl":
        return p.get("url") or ""
    if cmd == "dig":
        s = p.get("domain") or ""
        if p.get("server"):
            s += " @" + str(p.get("server"))
        if p.get("query_type"):
            s += " " + str(p.get("query_type"))
        return s
    return ""


def _probe_cert_info(task, runs):
    """任务级证书信息：取最近一条带证书结果的拨测记录。"""
    if task.get("cmd") != "curl":
        return {"cert_https": False}
    url = (task.get("params") or {}).get("url") or ""
    if not _probe_cert_target(url):
        return {"cert_https": False}
    out = {"cert_https": True, "cert_expire": None, "cert_error": ""}
    for r in reversed(runs or []):
        if r.get("cert_expire") is not None:
            try:
                out["cert_expire"] = int(r["cert_expire"])
                return out
            except Exception:
                pass
        if r.get("cert_error"):
            out["cert_error"] = str(r.get("cert_error"))[:200]
            return out
    return out


def _probe_do_run(env, task, agent):
    """实际执行一个节点上的拨测并生成一条记录；不读写 store，不处理 running 集合。"""
    t0 = time.time()
    rec = {"ts": int(time.time()), "ok": False, "lat": None, "loss": None,
           "code": None, "err": "", "dur": None, "agent": str(agent or "")[:200]}
    try:
        res = _probe_exec_command(env, agent or "", task.get("cmd") or "",
                                  task.get("params") or {})
        rec["dur"] = res.get("elapsed_ms")
        if not res.get("ok"):
            rec["failure_kind"] = "start"
            rec["err"] = str(res.get("error") or "拨测失败")[:500]
            if res.get("output"):
                rec["out"] = res.get("output")[:1200]
            return rec
        parsed = _probe_parse_output(task.get("cmd") or "", res.get("output") or "",
                                     res.get("elapsed_ms") or 0)
        rec["failure_kind"] = "target"
        rec["ok"] = bool(parsed.get("ok"))
        rec["lat"] = parsed.get("lat")
        rec["loss"] = parsed.get("loss")
        rec["code"] = parsed.get("code")
        rec["err"] = str(parsed.get("err") or "")[:500]
        if parsed.get("out"):
            rec["out"] = parsed.get("out")[:1200]
        if task.get("cmd") == "curl":
            try:
                cert = _probe_cert_check((task.get("params") or {}).get("url") or "")
                if cert.get("cert_expire") is not None:
                    rec["cert_expire"] = int(cert["cert_expire"])
                elif cert.get("cert_error"):
                    rec["cert_error"] = str(cert["cert_error"])[:200]
            except Exception as e:
                rec["cert_error"] = ("证书检测失败：%s" % str(e))[:200]
        return rec
    except Exception as e:
        rec["failure_kind"] = "start"
        rec["err"] = str(e)[:500]
        return rec


def _probe_failure_record(agent, err):
    return {"ts": int(time.time()), "ok": False, "lat": None, "loss": None,
            "code": None, "err": str(err or "拨测失败")[:500], "dur": None,
            "agent": str(agent or "")[:200], "failure_kind": "start"}


def _probe_commit_run(tid, rec, save=True, update_last=False, sig=None):
    """追加一条记录。sig 与当前任务目标不一致时丢弃，避免改目标后旧任务结果混入。
    批量周期执行时 worker 传 save=False，由 _probe_cycle_done 统一写盘。"""
    with _PROBE_LOCK:
        task = next((t for t in _PROBE_STORE["tasks"] if t.get("id") == tid), None)
        if not task:
            return False
        if sig is not None and _probe_target_sig(task) != sig:
            return False
        runs = _PROBE_STORE["runs"].setdefault(tid, [])
        runs.append(rec)
        if len(runs) > _PROBE_RUNS_MAX:
            del runs[:len(runs) - _PROBE_RUNS_MAX]
        # 只保留最近 N 条输出：新记录追加后，刚好掉出窗口的那一条去掉 out 即可（O(1)）
        if len(runs) > _PROBE_OUT_KEEP:
            old = runs[-_PROBE_OUT_KEEP - 1]
            if "out" in old:
                old.pop("out", None)
        if update_last:
            task["last_run"] = rec.get("ts") or int(time.time())
        if save:
            _probe_save_store_locked()
    return True


def _probe_cycle_done(tid, cycle_id):
    with _PROBE_LOCK:
        cyc = _PROBE_CYCLES.get(tid)
        if not cyc or cyc.get("cycle") != cycle_id:
            return
        rem = int(cyc.get("remaining") or 0) - 1
        cyc["remaining"] = rem
        if rem > 0:
            return
        _PROBE_CYCLES.pop(tid, None)
        _PROBE_RUNNING.discard(tid)
        task = next((t for t in _PROBE_STORE["tasks"] if t.get("id") == tid), None)
        if task:
            # 目标没变才更新 last_run；目标改了说明用户刚编辑过，下一轮应尽快执行新目标
            if _probe_target_sig(task) == cyc.get("sig"):
                task["last_run"] = int(time.time())
            _probe_save_store_locked()


def _probe_cycle_worker(task_copy, agent, cycle_id, sig):
    tid = task_copy.get("id")
    try:
        env = next((e for e in STORE.get("envs", []) if e.get("id") == task_copy.get("env")), None)
        if not env:
            rec = _probe_failure_record(agent, "任务所属环境已不存在")
        else:
            rec = _probe_do_run(env, task_copy, agent)
        _probe_commit_run(tid, rec, save=False, sig=sig)
    except Exception as e:
        try:
            _probe_commit_run(tid, _probe_failure_record(agent, str(e)), save=False, sig=sig)
        except Exception:
            pass
    finally:
        _probe_cycle_done(tid, cycle_id)


def _probe_start_cycle(task):
    """开始一轮任务执行；调用方必须已经在 _PROBE_RUNNING 里为该任务占位。"""
    tid = task.get("id")
    env = next((e for e in STORE.get("envs", []) if e.get("id") == task.get("env")), None)
    if not env:
        rec = _probe_failure_record("", "任务所属环境已不存在")
        _probe_commit_run(tid, rec, save=True, update_last=True)
        with _PROBE_LOCK:
            _PROBE_RUNNING.discard(tid)
            _PROBE_CYCLES.pop(tid, None)
        return {"run": rec}
    mode = task.get("agent_mode") or "explicit"
    try:
        available = _probe_available(env) if mode in ("all", "group") else None
        agents = _probe_resolve_agents(env, task, available)
    except Exception as e:
        rec = _probe_failure_record("", "解析节点范围失败：%s" % e)
        _probe_commit_run(tid, rec, save=True, update_last=True)
        with _PROBE_LOCK:
            _PROBE_RUNNING.discard(tid)
            _PROBE_CYCLES.pop(tid, None)
        return {"run": rec}
    if not agents:
        if mode == "all":
            msg = "当前环境没有可用的 Linux 节点"
        elif mode == "group":
            msg = "所选节点组下没有可用节点"
        else:
            msg = "没有选择节点"
        rec = _probe_failure_record("", msg)
        _probe_commit_run(tid, rec, save=True, update_last=True)
        with _PROBE_LOCK:
            _PROBE_RUNNING.discard(tid)
            _PROBE_CYCLES.pop(tid, None)
        return {"run": rec}
    cycle_id = uuid.uuid4().hex
    sig = _probe_target_sig(task)
    with _PROBE_LOCK:
        _PROBE_CYCLES[tid] = {"cycle": cycle_id, "remaining": len(agents),
                              "sig": sig, "started": int(time.time())}
    ex = _probe_executor()
    for agent in agents:
        try:
            ex.submit(_probe_cycle_worker, task, agent, cycle_id, sig)
        except Exception:
            _probe_cycle_done(tid, cycle_id)
    return {"started": True, "agent_count": len(agents)}


def _probe_run_now(tid):
    with _PROBE_LOCK:
        task = next((t for t in _PROBE_STORE["tasks"] if t.get("id") == tid), None)
        if not task:
            raise ApiError("拨测任务不存在")
        if tid in _PROBE_RUNNING:
            raise ApiError("该任务正在拨测中，请稍候")
        _PROBE_RUNNING.add(tid)
        task_copy = json.loads(json.dumps(task, ensure_ascii=False))
    try:
        return _probe_start_cycle(task_copy)
    except Exception:
        with _PROBE_LOCK:
            _PROBE_RUNNING.discard(tid)
            _PROBE_CYCLES.pop(tid, None)
        raise


def _probe_executor():
    global _PROBE_EXECUTOR
    if _PROBE_EXECUTOR is None:
        with _PROBE_EXECUTOR_LOCK:
            if _PROBE_EXECUTOR is None:
                _PROBE_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="probe")
    return _PROBE_EXECUTOR


def _probe_schedule_due():
    now = time.time()
    due = []
    with _PROBE_LOCK:
        for t in _PROBE_STORE["tasks"]:
            if not t.get("enabled"):
                continue
            tid = t.get("id")
            if not tid or tid in _PROBE_RUNNING:
                continue
            last = t.get("last_run")
            try:
                interval = int(t.get("interval") or 60)
            except Exception:
                interval = 60
            if last and now - float(last) < interval:
                continue
            _PROBE_RUNNING.add(tid)
            due.append(json.loads(json.dumps(t, ensure_ascii=False)))
    for task in due:
        try:
            _probe_start_cycle(task)
        except Exception:
            with _PROBE_LOCK:
                _PROBE_RUNNING.discard(task.get("id"))
                _PROBE_CYCLES.pop(task.get("id"), None)


def _probe_scheduler_loop():
    global _PROBE_SCHED_RUNNING
    _PROBE_SCHED_RUNNING = True
    while True:
        try:
            _probe_schedule_due()
        except Exception:
            pass
        time.sleep(_PROBE_TICK_SECONDS)


def _probe_save_task(body):
    body = body if isinstance(body, dict) else {}
    tid = str(body.get("id") or "").strip()
    with _PROBE_LOCK:
        existing = next((json.loads(json.dumps(t, ensure_ascii=False))
                         for t in _PROBE_STORE["tasks"] if t.get("id") == tid), None) if tid else None
    if tid and not existing:
        raise ApiError("拨测任务不存在")
    task = _probe_normalize_task(body, existing)
    history_reset = False
    with _PROBE_LOCK:
        if existing:
            old_sig = _probe_target_sig(existing)
            new_sig = _probe_target_sig(task)
            idx = next((i for i, t in enumerate(_PROBE_STORE["tasks"]) if t.get("id") == tid), None)
            if idx is None:
                raise ApiError("拨测任务不存在")
            _PROBE_STORE["tasks"][idx] = task
            if old_sig != new_sig:
                _PROBE_STORE["runs"].pop(tid, None)
                task["last_run"] = None
                history_reset = True
        else:
            _PROBE_STORE["tasks"].append(task)
            _PROBE_STORE["runs"].setdefault(task["id"], [])
        _probe_save_store_locked()
    return task, history_reset


def _probe_target_sig(task):
    try:
        return json.dumps([
            task.get("env"), task.get("agent_mode") or "explicit",
            sorted(task.get("agents") or []),
            sorted(task.get("agent_groups") or []),
            task.get("cmd"), task.get("params") or {},
        ], ensure_ascii=False, sort_keys=True)
    except Exception:
        return ""


def _probe_delete_task(tid):
    with _PROBE_LOCK:
        before = len(_PROBE_STORE["tasks"])
        _PROBE_STORE["tasks"] = [t for t in _PROBE_STORE["tasks"] if t.get("id") != tid]
        _PROBE_STORE["runs"].pop(tid, None)
        if len(_PROBE_STORE["tasks"]) == before:
            raise ApiError("拨测任务不存在")
        _probe_save_store_locked()
    return True


def _probe_pct(v):
    try:
        return round(float(v), 2)
    except Exception:
        return None


def _probe_stat_values(runs):
    """窗口内记录 -> 目标质量指标；启动失败单独计数，不进入可用率 / 时延 / 丢包。"""
    total = len(runs)
    start_runs = [r for r in runs if _probe_run_kind(r) == "start"]
    target_runs = [r for r in runs if _probe_run_kind(r) != "start"]
    n = len(target_runs)
    oks = [r for r in target_runs if r.get("ok")]
    lats = [float(r["lat"]) for r in oks if r.get("lat") is not None]
    losses = [float(r["loss"]) for r in target_runs if r.get("loss") is not None]
    avail = (len(oks) / n * 100.0) if n else None
    avg_lat = (sum(lats) / len(lats)) if lats else None
    p95 = None
    if lats:
        ss = sorted(lats)
        idx = min(len(ss) - 1, max(0, int(round((len(ss) - 1) * 0.95))))
        p95 = ss[idx]
    max_lat = max(lats) if lats else None
    avg_loss = (sum(losses) / len(losses)) if losses else None
    max_loss = max(losses) if losses else None
    return {
        "runs": total,
        "exec_runs": n,
        "start_fail_runs": len(start_runs),
        "ok_runs": len(oks),
        "fail_runs": n - len(oks),
        "availability": round(avail, 2) if avail is not None else None,
        "avg_latency": round(avg_lat, 2) if avg_lat is not None else None,
        "p95_latency": round(p95, 2) if p95 is not None else None,
        "max_latency": round(max_lat, 2) if max_lat is not None else None,
        "avg_loss": round(avg_loss, 2) if avg_loss is not None else None,
        "max_loss": round(max_loss, 2) if max_loss is not None else None,
    }


def _probe_series(runs, start, end):
    span = max(1, int(end) - int(start))
    if span <= 3600:
        step = 60
    elif span <= 6 * 3600:
        step = 300
    elif span <= 24 * 3600:
        step = 900
    elif span <= 7 * 24 * 3600:
        step = 3600
    else:
        step = 6 * 3600
    # 对齐到 step 的整数倍，但第一桶从 start 所在桶开始
    first = int(start) - (int(start) % step)
    buckets = {}
    for r in runs:
        if _probe_run_kind(r) == "start":
            continue
        try:
            ts = int(r.get("ts") or 0)
        except Exception:
            continue
        if ts < start or ts > end:
            continue
        b = ts - (ts % step)
        cur = buckets.setdefault(b, {"n": 0, "ok": 0, "lat_sum": 0.0, "lat_n": 0,
                                      "loss_sum": 0.0, "loss_n": 0})
        cur["n"] += 1
        if r.get("ok"):
            cur["ok"] += 1
        if r.get("lat") is not None and r.get("ok"):
            try:
                cur["lat_sum"] += float(r["lat"])
                cur["lat_n"] += 1
            except Exception:
                pass
        if r.get("loss") is not None:
            try:
                cur["loss_sum"] += float(r["loss"])
                cur["loss_n"] += 1
            except Exception:
                pass
    out = []
    b = first
    while b <= end:
        cur = buckets.get(b)
        if cur and cur["n"]:
            out.append({
                "t": b, "n": cur["n"], "ok": cur["ok"],
                "lat": round(cur["lat_sum"] / cur["lat_n"], 2) if cur["lat_n"] else None,
                "loss": round(cur["loss_sum"] / cur["loss_n"], 2) if cur["loss_n"] else None,
            })
        else:
            out.append({"t": b, "n": 0, "ok": 0, "lat": None, "loss": None})
        b += step
    return out


def _probe_status(task, runs, stats):
    """按阈值判定目标质量状态 normal / warning / critical / nodata；启动失败不参与目标质量。"""
    target_runs = [r for r in runs if _probe_run_kind(r) != "start"]
    n = stats.get("exec_runs")
    if n is None:
        n = len(target_runs)
    if not n:
        if stats.get("start_fail_runs"):
            return "nodata", ["窗口内暂无目标拨测记录"]
        return "nodata", ["窗口内暂无拨测记录"]
    thr = task.get("thresholds") or {}
    avail_thr = float(thr.get("availability") or 0)
    lat_thr = float(thr.get("latency") or 0)
    loss_thr = float(thr.get("loss") or 0)
    avail = stats.get("availability")
    p95 = stats.get("p95_latency")
    avg_loss = stats.get("avg_loss")
    reasons = []
    level = 0  # 0 normal, 1 warning, 2 critical

    def bump(lv, msg):
        nonlocal level
        if lv > level:
            level = lv
        if msg not in reasons:
            reasons.append(msg)

    if avail is not None and avail_thr > 0 and avail < avail_thr:
        crit = avail < avail_thr * 0.8
        bump(2 if crit else 1, "目标可用率 %.1f%% 低于阈值 %.1f%%" % (avail, avail_thr))
    if lat_thr > 0 and p95 is not None and p95 > lat_thr:
        crit = p95 > lat_thr * 2
        bump(2 if crit else 1, "P95 时延 %.1fms 高于阈值 %.0fms" % (p95, lat_thr))
    if loss_thr > 0 and avg_loss is not None and avg_loss > loss_thr:
        crit = avg_loss > max(loss_thr * 2, 10)
        bump(2 if crit else 1, "平均丢包 %.1f%% 高于阈值 %.1f%%" % (avg_loss, loss_thr))
    # 连续失败（只看最近 5 条目标观测记录）
    tail = target_runs[-5:]
    consec = 0
    for r in reversed(tail):
        if r.get("ok"):
            break
        consec += 1
    if consec >= 3:
        bump(2 if consec >= 5 else 1, "最近连续失败 %d 次" % consec)
    last = target_runs[-1] if target_runs else None
    if last and not last.get("ok"):
        err = " ".join(str(last.get("err") or "").split())
        if len(err) > 160:
            err = err[:159] + "…"
        bump(1, "最近一次拨测失败" + (("：" + err) if err else ""))
    if level == 0:
        reasons = ["窗口内目标拨测质量正常"]
    return ("critical" if level >= 2 else ("warning" if level == 1 else "normal")), reasons


def _probe_window(minutes, start_ts=None, end_ts=None):
    """拨测窗口不按分钟对齐：刚完成的拨测记录需要立刻在页面上看到。"""
    minutes = max(1, int(minutes or 60))
    if start_ts and end_ts:
        start, end = int(start_ts), int(end_ts)
        if start >= end:
            raise ApiError("开始时间必须早于结束时间")
        return max(1, int(round((end - start) / 60))), start, end
    if start_ts:
        return minutes, int(start_ts), int(time.time())
    if end_ts:
        end = int(end_ts)
        return minutes, end - minutes * 60, end
    end = int(time.time())
    return minutes, end - minutes * 60, end


def _probe_agent_stats(task, runs, resolved=None, limit=None):
    """按节点分组计算质量；resolved 中当前无记录的节点也以无数据展示（数量不大时）。"""
    groups = {}
    for r in runs:
        name = str(r.get("agent") or "")
        groups.setdefault(name, []).append(r)
    if resolved and len(resolved) <= 500:
        for name in resolved:
            groups.setdefault(str(name or ""), [])
    items = []
    for name, rs in groups.items():
        st = _probe_stat_values(rs)
        status, reasons = _probe_status(task, rs, st)
        reasons = list(reasons)
        if st.get("start_fail_runs"):
            reasons.append("启动失败 %d 次" % st.get("start_fail_runs"))
        item = {"agent": name or "任务级", "agent_name": name}
        item.update(st)
        item["status"] = status
        item["reasons"] = reasons
        items.append(item)
    rank = {"critical": 0, "warning": 1, "normal": 2, "nodata": 3}
    items.sort(key=lambda x: (rank.get(x.get("status"), 9),
                              x.get("availability") if x.get("availability") is not None else 101,
                              str(x.get("agent")).casefold()))
    total = len(items)
    if limit and len(items) > limit:
        items = items[:limit]
    return items, total


def _probe_task_quality(task, runs, resolved):
    """任务级质量 = 所有节点聚合；多节点任务取最差节点状态（不让单个节点故障被平均掉）。"""
    stats = _probe_stat_values(runs)
    status, reasons = _probe_status(task, runs, stats)
    items, total = _probe_agent_stats(task, runs, resolved, limit=None)
    if stats.get("start_fail_runs"):
        start_nodes = sum(1 for a in items if (a.get("start_fail_runs") or 0) > 0)
        msg = "启动失败 %d 次（%d 个节点）" % (stats.get("start_fail_runs"), start_nodes)
        if msg not in reasons:
            reasons.append(msg)
        recent = runs[-5:]
        recent_start = sum(1 for r in recent if _probe_run_kind(r) == "start")
        total = stats.get("runs") or 0
        start_critical = (recent_start >= 5) or (
            stats.get("start_fail_runs", 0) >= 3 and total and stats["start_fail_runs"] / total >= 0.5)
        if start_critical:
            if status != "critical":
                status = "critical"
        elif status in ("normal", "nodata"):
            status = "warning"
    multi = (task.get("agent_mode") or "explicit") in ("all", "group") or len(task.get("agents") or []) > 1
    if multi:
        rank = {"critical": 0, "warning": 1, "normal": 2, "nodata": 3}
        abnormal = [a for a in items if a.get("status") in ("warning", "critical")]
        if abnormal:
            abnormal.sort(key=lambda x: (rank.get(x.get("status"), 9),
                                         x.get("availability") if x.get("availability") is not None else 101,
                                         str(x.get("agent")).casefold()))
            worst = abnormal[0]
            if rank.get(worst.get("status"), 9) < rank.get(status, 9):
                status = worst["status"]
            wr = worst.get("reasons") or []
            msg = "节点 %s：%s" % (worst.get("agent"), wr[0] if wr else "质量异常")
            if msg not in reasons:
                reasons.append(msg)
            if len(abnormal) > 1:
                more = "另有 %d 个节点质量异常" % (len(abnormal) - 1)
                if more not in reasons:
                    reasons.append(more)
    return stats, status, reasons, items, total


def _probe_agent_summary(items):
    out = {"total": len(items or []), "normal": 0, "warning": 0,
           "critical": 0, "nodata": 0, "start_failed": 0, "start_fail_runs": 0}
    for a in (items or []):
        st = a.get("status") or "nodata"
        if st in ("normal", "warning", "critical", "nodata"):
            out[st] += 1
        if (a.get("start_fail_runs") or 0) > 0:
            out["start_failed"] += 1
            out["start_fail_runs"] += int(a.get("start_fail_runs") or 0)
    return out


def _probe_overview(env, minutes=60, start_ts=None, end_ts=None, include_detail=False, only_task=None):
    minutes, start, end = _probe_window(minutes, start_ts, end_ts)
    if end - start > 30 * 24 * 3600:
        raise ApiError("时间范围不能超过 30 天")
    envs = list(env) if isinstance(env, (list, tuple)) else ([env] if env else [])
    env_by_id = {e.get("id"): e for e in envs if e.get("id")}
    env_ids = set(env_by_id)
    with _PROBE_LOCK:
        tasks = [json.loads(json.dumps(t, ensure_ascii=False))
                 for t in _PROBE_STORE["tasks"] if t.get("env") in env_ids]
        runs_map = {}
        for t in tasks:
            tid = t.get("id")
            runs_map[tid] = [dict(r) for r in (_PROBE_STORE["runs"].get(tid) or [])]
        running = set(_PROBE_RUNNING)
    if only_task:
        tasks = [t for t in tasks if t.get("id") == only_task]
        if not tasks:
            raise ApiError("拨测任务不存在")
    # 只为 all / group 范围的任务按环境解析当前可用节点；explicit 用任务自己的列表
    need_envs = set()
    for t in tasks:
        if (t.get("agent_mode") or "explicit") in ("all", "group"):
            need_envs.add(t.get("env"))
    avail_by_env = {}
    err_by_env = {}
    for eid in need_envs:
        e = env_by_id.get(eid)
        if not e:
            err_by_env[eid] = "任务所属环境已不存在"
            avail_by_env[eid] = []
            continue
        try:
            avail_by_env[eid] = _probe_available(e)
        except Exception as e:
            err_by_env[eid] = str(e)
            avail_by_env[eid] = []
    out_tasks = []
    total_runs = total_ok = total_exec = total_start = 0
    all_lats = []
    for t in tasks:
        eid = t.get("env")
        t_env = env_by_id.get(eid)
        runs_all = runs_map.get(t.get("id")) or []
        runs = [r for r in runs_all if start <= int(r.get("ts") or 0) <= end]
        mode = t.get("agent_mode") or "explicit"
        if mode in ("all", "group"):
            available = avail_by_env.get(eid, [])
            agent_error = err_by_env.get(eid)
            resolved = _probe_resolve_agents(t_env, t, available) if t_env else []
        else:
            resolved = _probe_resolve_agents(t_env, t, [])
            agent_error = None
        stats, status, reasons, agent_items, agent_total = _probe_task_quality(t, runs, resolved)
        last_rec = runs_all[-1] if runs_all else None
        item = dict(t)
        item.update(stats)
        item["status"] = status
        item["reasons"] = reasons
        item["target"] = _probe_target(t)
        item["cmd_label"] = _probe_cmd_label(t.get("cmd"))
        item.update(_probe_cert_info(t, runs_all))
        item["agent_mode"] = mode
        item["agent_label"] = _probe_agent_label(t, resolved)
        item["agent_count"] = len(resolved)
        item["agent_stats_summary"] = _probe_agent_summary(agent_items)
        item["env_name"] = (t_env or {}).get("name") or (eid or "-")
        if agent_error and mode in ("all", "group"):
            item["agent_error"] = agent_error
        item["running"] = t.get("id") in running
        item["series"] = _probe_series(runs_all, start, end)
        if last_rec:
            item["last"] = {k: v for k, v in last_rec.items() if k != "out"}
            item["last"]["failure_kind"] = _probe_run_kind(last_rec)
            item["last_kind"] = item["last"]["failure_kind"]
        else:
            item["last"] = None
            item["last_kind"] = None
        if include_detail:
            recent = runs_all[-20:]
            item["recent"] = [{**r, "failure_kind": _probe_run_kind(r)} for r in recent]
            item["failures"] = [
                {**{k: v for k, v in r.items() if k != "out"}, "failure_kind": _probe_run_kind(r)}
                for r in runs_all[-100:] if not r.get("ok")
            ][-10:]
            item["agent_stats"] = agent_items[:_PROBE_AGENT_STATS_LIMIT]
            item["agent_stats_total"] = agent_total
        total_runs += stats["runs"]
        total_exec += stats.get("exec_runs", 0)
        total_start += stats.get("start_fail_runs", 0)
        total_ok += stats["ok_runs"]
        if stats.get("exec_runs"):
            lats = [float(r["lat"]) for r in runs if r.get("ok") and r.get("lat") is not None]
            all_lats.extend(lats)
        out_tasks.append(item)
    rank = {"critical": 0, "warning": 1, "normal": 2, "nodata": 3}
    out_tasks.sort(key=lambda x: (rank.get(x.get("status"), 9),
                                  (x.get("name") or "").casefold(),
                                  (x.get("env_name") or "").casefold()))
    summary = {
        "tasks": len(out_tasks),
        "enabled": sum(1 for t in out_tasks if t.get("enabled")),
        "normal": sum(1 for t in out_tasks if t.get("status") == "normal"),
        "warning": sum(1 for t in out_tasks if t.get("status") == "warning"),
        "critical": sum(1 for t in out_tasks if t.get("status") == "critical"),
        "nodata": sum(1 for t in out_tasks if t.get("status") == "nodata"),
        "runs": total_runs,
        "exec_runs": total_exec,
        "start_fail_runs": total_start,
        "ok_runs": total_ok,
        "fail_runs": total_exec - total_ok,
        "availability": round(total_ok / total_exec * 100.0, 2) if total_exec else None,
        "start_failed": sum(1 for t in out_tasks if t.get("start_fail_runs")),
        "avg_latency": round(sum(all_lats) / len(all_lats), 2) if all_lats else None,
    }
    if len(envs) == 1:
        e = envs[0]
        env_meta = {"id": e.get("id"), "name": e.get("name") or e.get("id")}
    else:
        env_meta = {"id": "all", "name": "全部环境"}
    return {
        "generated_at": int(time.time() * 1000),
        "environment": env_meta,
        "environments": [{"id": e.get("id"), "name": e.get("name") or e.get("id")} for e in envs],
        "window": {"start": start, "end": end, "minutes": minutes},
        "summary": summary,
        "tasks": out_tasks,
        "scheduler": {"running": bool(_PROBE_SCHED_RUNNING), "tick_seconds": _PROBE_TICK_SECONDS,
                      "running_tasks": len(running)},
        "retention": {"runs": _PROBE_RUNS_MAX, "out": _PROBE_OUT_KEEP},
        "errors": sorted(set(err_by_env.values())),
    }


def _probe_runs(tid, limit=50, minutes=60, start_ts=None, end_ts=None):
    minutes, start, end = _probe_window(minutes, start_ts, end_ts)
    if end - start > 30 * 24 * 3600:
        raise ApiError("时间范围不能超过 30 天")
    with _PROBE_LOCK:
        task = next((json.loads(json.dumps(t, ensure_ascii=False))
                     for t in _PROBE_STORE["tasks"] if t.get("id") == tid), None)
        if not task:
            raise ApiError("拨测任务不存在")
        runs_all = []
        for r in (_PROBE_STORE["runs"].get(tid) or []):
            rr = dict(r)
            rr["failure_kind"] = _probe_run_kind(r)
            runs_all.append(rr)
    try:
        limit = max(1, min(200, int(limit)))
    except Exception:
        limit = 50
    env = next((e for e in STORE.get("envs", []) if e.get("id") == task.get("env")), None)
    mode = task.get("agent_mode") or "explicit"
    available = []
    agent_error = None
    if env and mode in ("all", "group"):
        try:
            available = _probe_available(env)
        except Exception as e:
            agent_error = str(e)
    resolved = _probe_resolve_agents(env, task, available) if env else []
    runs_win = [r for r in runs_all if start <= int(r.get("ts") or 0) <= end]
    stats, status, reasons, items, total = _probe_task_quality(task, runs_win, resolved)
    task.update(stats)
    task["status"] = status
    task["reasons"] = reasons
    task["target"] = _probe_target(task)
    task["cmd_label"] = _probe_cmd_label(task.get("cmd"))
    task.update(_probe_cert_info(task, runs_all))
    task["agent_label"] = _probe_agent_label(task, resolved)
    task["agent_count"] = len(resolved)
    task["agent_stats_summary"] = _probe_agent_summary(items)
    task["env_name"] = (env or {}).get("name") or task.get("env") or "-"
    return {
        "task": task,
        "runs": runs_all[-limit:],
        "agent_stats": items[:_PROBE_AGENT_STATS_LIMIT],
        "agent_stats_total": total,
        "window": {"start": start, "end": end, "minutes": minutes},
        "retention": {"runs": _PROBE_RUNS_MAX, "out": _PROBE_OUT_KEEP},
        "errors": [agent_error] if agent_error else [],
    }


def _probe_report_data(env, minutes=60, start_ts=None, end_ts=None, only_task=None):
    d = _probe_overview(env, minutes, start_ts, end_ts, include_detail=True, only_task=only_task)
    d["app_version"] = _app_version()
    d["retention"] = {"runs": _PROBE_RUNS_MAX, "out": _PROBE_OUT_KEEP}
    return d


def _probe_envs_param(qs):
    """链路主动拨测总览 / 报告的 env 参数：all / 空 = 全部环境，否则必须是已配置环境。"""
    raw = str(qs.get("env", ["all"])[0] or "all").strip()
    if raw in ("", "all", "*"):
        return list(STORE.get("envs") or [])
    env = next((e for e in STORE.get("envs", []) if e.get("id") == raw), None)
    if not env:
        raise ApiError("环境不存在")
    return [env]


_probe_load_store()


# ============================================================ 变更中心
# 变更单只记录变更计划、版本变化、检查快照、证据与门禁，不执行升级 / 备份 / 回滚。
CHANGE_FILE = os.path.join(DATA_DIR, "changes.json")
CHANGE_RUN_DIR = os.path.join(DATA_DIR, "change_runs")
CHANGE_SUITE_VERSION = "1"
CHANGE_CHECK_IDS = (
    "auth", "version", "control", "resources", "agents", "monitor",
    "application", "network", "l7", "distribution", "continuity",
    "errors", "capacity", "license",
)
CHANGE_POST_EXTRA_IDS = ("change_window",)
CHANGE_SUITE_HASH = hashlib.sha256(
    ("|".join(CHANGE_CHECK_IDS) + "|" + "|".join(CHANGE_POST_EXTRA_IDS)
     + "|" + CHANGE_SUITE_VERSION).encode("utf-8")).hexdigest()[:16]
CHANGE_PRECHECK_TTL = 3600
CHANGE_WINDOW_MIN = 15
CHANGE_DATA_GRACE = 180
CHANGE_FRESH_SEC = 300
CHANGE_GAP_LIMIT = 2
CHANGE_VOL_FAIL_RATIO = 0.25
CHANGE_VOL_WARN_RATIO = 0.50
CHANGE_AGENT_TYPES = ("server", "agent")
CHANGE_KINDS = {
    "server_upgrade": "平台大版本升级",
    "server_patch": "Server 补丁升级",
    "agent_upgrade": "采集器升级",
    "config_change": "配置变更",
}

_CHANGE_LOCK = threading.RLock()
_CHANGE_RUN_LOCK = threading.Lock()
_CHANGE_ACTIVE_LOCK = threading.Lock()
_CHANGE_ACTIVE = {}
_CHANGE_STORE = {"version": 1, "changes": []}
_CHANGE_VERSION_CACHE = {}
_CHANGE_VERSION_CACHE_LOCK = threading.Lock()


class _ChangeError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def _change_now():
    return int(time.time())


def _change_new_id():
    return "chg-" + uuid.uuid4().hex[:10]


def _change_new_run_id():
    return "run-" + uuid.uuid4().hex[:12]


def _change_copy(obj):
    try:
        return json.loads(json.dumps(obj, ensure_ascii=False))
    except Exception:
        return obj


def _change_store_load():
    global _CHANGE_STORE
    raw = {}
    try:
        with open(CHANGE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f) or {}
    except FileNotFoundError:
        raw = {}
    except Exception:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    changes = []
    for c in raw.get("changes") or []:
        if isinstance(c, dict) and c.get("id"):
            changes.append(c)
    _CHANGE_STORE = {"version": 1, "changes": changes}
    try:
        os.makedirs(CHANGE_RUN_DIR, exist_ok=True)
    except Exception:
        pass


def _change_store_save_locked():
    tmp = CHANGE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_CHANGE_STORE, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CHANGE_FILE)


def _change_store_save():
    with _CHANGE_LOCK:
        _change_store_save_locked()


def _change_run_path(rid):
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(rid or ""))
    return os.path.join(CHANGE_RUN_DIR, safe + ".json")


def _change_run_save(run):
    path = _change_run_path(run.get("id"))
    tmp = path + ".tmp"
    with _CHANGE_RUN_LOCK:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(run, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)


def _change_run_load(rid, repair=True):
    if not rid:
        return None
    path = _change_run_path(rid)
    try:
        with open(path, "r", encoding="utf-8") as f:
            run = json.load(f)
    except Exception:
        return None
    if not isinstance(run, dict):
        return None
    if repair and run.get("status") == "running":
        with _CHANGE_ACTIVE_LOCK:
            active = run.get("id") in _CHANGE_ACTIVE
        if not active:
            run["status"] = "error"
            run["error"] = run.get("error") or "检查进程中断或服务重启"
            run["finished_at"] = run.get("finished_at") or _change_now()
            try:
                _change_run_save(run)
            except Exception:
                pass
    return run


def _change_active_add(run_id, change_id):
    with _CHANGE_ACTIVE_LOCK:
        _CHANGE_ACTIVE[run_id] = change_id


def _change_active_remove(run_id):
    with _CHANGE_ACTIVE_LOCK:
        _CHANGE_ACTIVE.pop(run_id, None)


def _change_active_for(change_id):
    with _CHANGE_ACTIVE_LOCK:
        return next((rid for rid, cid in _CHANGE_ACTIVE.items() if cid == change_id), None)


def _change_parse_version(raw):
    s = str(raw or "").strip()
    out = {"raw": s, "normalized": s.lower(), "major": None, "minor": None,
           "patch": None, "build": None, "adapter": "unknown"}
    if s.lower() in ("v6", "v7"):
        out.update({"normalized": s.lower(), "major": int(s.lower()[1:]),
                    "adapter": s.lower()})
        return out
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?(?:[-_](\d+))?", s)
    if not m:
        return out
    major, minor = int(m.group(1)), int(m.group(2))
    patch = int(m.group(3)) if m.group(3) is not None else None
    build = m.group(4)
    parts = [str(major), str(minor)]
    if patch is not None:
        parts.append(str(patch))
    out.update({
        "normalized": ".".join(parts) + (("-" + build) if build else ""),
        "major": major, "minor": minor, "patch": patch, "build": build,
        "adapter": ("v6" if major == 6 else "v7" if major == 7 else "unknown"),
    })
    return out


def _change_norm_version(raw):
    return _change_parse_version(raw).get("normalized") or str(raw or "").strip().lower()


def _change_adapter_of(raw):
    return _change_parse_version(raw).get("adapter") or "unknown"


def _change_env_version(env):
    j = env_request(env, "/api/df-web/v1/config/system")
    if not isinstance(j, dict):
        raise ApiError("平台版本接口返回格式异常")
    st = j.get("OPT_STATUS")
    if st and st != "SUCCESS":
        raise ApiError("平台版本接口返回 %s：%s" % (
            st, str(j.get("DESCRIPTION") or j.get("OPT_STATUS_CH") or "")[:200]))
    d = j.get("DATA") or {}
    v = str(d.get("VERSION") or "").strip() if isinstance(d, dict) else ""
    if not v:
        raise ApiError("平台版本接口没有返回 VERSION")
    return v


def _change_env_version_cached(env, ttl=10):
    key = str(env.get("id") or "")
    now = time.time()
    with _CHANGE_VERSION_CACHE_LOCK:
        hit = _CHANGE_VERSION_CACHE.get(key)
    if hit and now - hit[0] < ttl:
        if hit[2]:
            raise ApiError(hit[2])
        return hit[1]
    try:
        v = _change_env_version(env)
    except Exception as e:
        with _CHANGE_VERSION_CACHE_LOCK:
            _CHANGE_VERSION_CACHE[key] = (now, "", str(e))
        raise
    with _CHANGE_VERSION_CACHE_LOCK:
        _CHANGE_VERSION_CACHE[key] = (now, v, "")
    return v


def _change_find_locked(cid):
    for c in _CHANGE_STORE.get("changes") or []:
        if str(c.get("id")) == str(cid):
            return c
    return None


def _change_find(cid):
    with _CHANGE_LOCK:
        c = _change_find_locked(cid)
        return _change_copy(c) if c else None


def _change_env_name(eid):
    for e in STORE.get("envs") or []:
        if str(e.get("id")) == str(eid):
            return str(e.get("name") or e.get("id") or "")
    return str(eid or "")


def _change_expected_server(change, phase):
    if phase == "post":
        return str(change.get("to_server_version") or "").strip()
    return str(change.get("from_server_version") or "").strip()


def _change_expected_agent(change, phase):
    if phase == "post":
        return str(change.get("to_agent_revision") or "").strip()
    return str(change.get("from_agent_revision") or "").strip()


def _change_agent_scope_values(change):
    raw = change.get("agent_scope_values")
    if isinstance(raw, str):
        raw = re.split(r"[\s,，;；]+", raw)
    if not isinstance(raw, (list, tuple)):
        raw = []
    out = []
    for x in raw:
        s = str(x or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def _change_need_drill(change):
    return (str(change.get("purpose") or "production") == "production"
            and str(change.get("kind") or "") == "server_upgrade")


def _change_components(change):
    out = change.get("components")
    if not isinstance(out, list):
        out = []
    return [x for x in out if x in CHANGE_AGENT_TYPES]


def _change_check_summary(run):
    checks = run.get("checks") or []
    counts = {k: 0 for k in ("ok", "warn", "fail", "unknown", "na", "manual")}
    blocking_failures = []
    for c in checks:
        st = str(c.get("status") or "unknown")
        if st not in counts:
            st = "unknown"
        counts[st] += 1
        if c.get("blocking") and st in ("fail", "unknown", "manual"):
            blocking_failures.append({
                "id": c.get("id"), "title": c.get("title"), "status": st,
                "detail": c.get("detail") or "",
            })
    return {
        "run_id": run.get("id") or "",
        "total": len(checks),
        "counts": counts,
        "blocking_failures": blocking_failures,
        "pass": bool(checks) and not blocking_failures,
        "started_at": run.get("started_at") or 0,
        "finished_at": run.get("finished_at") or 0,
        "detected_version": run.get("detected_version") or "",
        "adapter": run.get("adapter") or "unknown",
        "configured_version": run.get("configured_version") or "",
        "expected_version": run.get("expected_version") or "",
        "error": run.get("error") or "",
    }


def _change_public(change):
    pre = change.get("pre_check") or {}
    post = change.get("post_check") or {}
    rollback = change.get("rollback_check") or {}
    return {
        "id": change.get("id"),
        "title": change.get("title") or "",
        "env": change.get("env") or "",
        "env_name": _change_env_name(change.get("env")),
        "purpose": change.get("purpose") or "production",
        "kind": change.get("kind") or "server_upgrade",
        "kind_label": CHANGE_KINDS.get(change.get("kind") or "", change.get("kind") or ""),
        "components": _change_components(change),
        "from_server_version": change.get("from_server_version") or "",
        "to_server_version": change.get("to_server_version") or "",
        "from_agent_revision": change.get("from_agent_revision") or "",
        "to_agent_revision": change.get("to_agent_revision") or "",
        "agent_scope_mode": change.get("agent_scope_mode") or "all",
        "agent_scope_values": _change_agent_scope_values(change),
        "test_env": change.get("test_env") or "",
        "test_env_name": _change_env_name(change.get("test_env")) if change.get("test_env") else "",
        "linked_drill_id": change.get("linked_drill_id") or "",
        "change_content": change.get("change_content") or "",
        "attached_changes": change.get("attached_changes") or "",
        "rollback_plan": change.get("rollback_plan") or "",
        "rollback_evidence": change.get("rollback_evidence") or "",
        "rollback_note": change.get("rollback_note") or "",
        "operator": change.get("operator") or "",
        "created_by": change.get("created_by") or "",
        "created_at": change.get("created_at") or 0,
        "updated_at": change.get("updated_at") or 0,
        "status": change.get("status") or "draft",
        "suite_version": change.get("suite_version") or "",
        "suite_hash": change.get("suite_hash") or "",
        "need_drill": _change_need_drill(change),
        "pre_check": pre or None,
        "post_check": post or None,
        "rollback_check": rollback or None,
        "pre_pass": bool(pre.get("pass")),
        "post_pass": bool(post.get("pass")),
        "rollback_pass": bool(rollback.get("pass")),
        "execution_start": change.get("execution_start") or 0,
        "execution_end": change.get("execution_end") or 0,
        "baseline_run_id": change.get("baseline_run_id") or "",
        "rollback_at": change.get("rollback_at") or 0,
    }


def _change_api_data(env, path):
    j = env_request(env, path)
    if isinstance(j, dict):
        st = j.get("OPT_STATUS")
        if st and st != "SUCCESS":
            raise ApiError("DeepFlow 返回 %s：%s" % (
                st, str(j.get("DESCRIPTION") or j.get("OPT_STATUS_CH") or "")[:200]))
        return j.get("DATA")
    return j


def _change_top(env, db, table, metrics, group=None, where=None, start=None, end=None,
                interval=60, top="50", include_history=True, data_source=None, fill="null"):
    ms = ["%s AS `%s`" % (expr, alias) for expr, alias in metrics]
    if group:
        tags = [group]
        gb = group
        sel = "newTag('R1') as query_id, " + ", ".join(ms) + ", " + group
    else:
        tags = ["node_type('_') AS `node_type`", "-42 AS `icon_id`", "newTag('_') AS `_`"]
        gb = "_, `node_type`"
        sel = ("newTag('R1') as query_id, " + ", ".join(ms)
               + ", node_type('_') AS `node_type`, -42 AS `icon_id`, newTag('_') AS `_`")
    q = {
        "INCLUDE_HISTORY": bool(include_history),
        "SORT": {"ORDER_BY": "'" + metrics[0][1] + "'", "SORTED_BY": "DESC"},
        "TOP": str(top), "DATABASE": db, "TABLE": table,
        "QUERIES": [{
            "QUERY_ID": "R1", "ROLES": ["R"], "SELECT": sel,
            "TAGS": tags, "METRICS": ms, "GROUP_BY": gb,
        }],
        "time_start": start, "time_end": end,
        "interval": interval, "window_size": 1, "fill": fill,
    }
    if where:
        q["QUERIES"][0]["WHERE"] = where
    if data_source:
        q["DATA_SOURCE"] = data_source
    j = env_request(env, "/api/statistics/v1/stats/querier/Top", q)
    if not isinstance(j, dict):
        raise ApiError("DeepFlow statistics 返回格式异常")
    st = j.get("OPT_STATUS")
    if st and st != "SUCCESS":
        raise ApiError("DeepFlow statistics 返回 %s：%s" % (
            st, str(j.get("DESCRIPTION") or j.get("OPT_STATUS_CH") or "")[:240]))
    return j.get("DATA") or []


def _change_window(minutes=None, grace=None):
    minutes = CHANGE_WINDOW_MIN if minutes is None else int(minutes)
    grace = CHANGE_DATA_GRACE if grace is None else int(grace)
    now = int(time.time())
    end = now - (now % 60) - grace
    return end - minutes * 60, end


def _change_hist_pairs(rows, alias="c"):
    pairs = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        for h in r.get("HISTORY") or []:
            if not isinstance(h, dict):
                continue
            toi = h.get("toi")
            if toi is None:
                continue
            v = h.get(alias)
            if v is None:
                continue
            try:
                pairs.append((int(toi), float(v)))
            except Exception:
                continue
    return pairs


def _change_hist_total(rows, alias="c"):
    return sum(v for _, v in _change_hist_pairs(rows, alias))


def _change_hist_latest(rows, alias="c"):
    pairs = _change_hist_pairs(rows, alias)
    if not pairs:
        return None, None
    toi, val = max(pairs, key=lambda x: x[0])
    return toi, val


def _change_hist_buckets(rows, alias="c"):
    return {int(t): v for t, v in _change_hist_pairs(rows, alias)}


def _change_gap_stats(pairs, start, end):
    start = int(start)
    end = int(end)
    first = start - (start % 60)
    if first < start:
        first += 60
    expected = set(range(first, end, 60))
    present = {int(t) for t, _ in pairs}
    missing = sorted(expected - present)
    longest = 0
    run = 0
    prev = None
    for t in missing:
        if prev is not None and t == prev + 60:
            run += 1
        else:
            run = 1
        longest = max(longest, run)
        prev = t
    return {
        "expected": len(expected), "present": len(expected & present),
        "missing": len(missing), "longest_gap_min": longest,
        "missing_first": missing[:8],
    }


def _change_check(cid, group, title, status, detail, blocking=False, value=None, evidence=None):
    return {
        "id": cid, "group": group, "title": title, "status": status,
        "detail": str(detail or ""), "blocking": bool(blocking),
        "value": value if value is not None else "",
        "evidence": evidence if isinstance(evidence, dict) else {},
    }


def _change_baseline_check(baseline, cid):
    if not isinstance(baseline, dict):
        return None
    for c in baseline.get("checks") or []:
        if c.get("id") == cid:
            return c
    return None


def _change_rev_match(rev, expected):
    r = str(rev or "").strip()
    e = str(expected or "").strip()
    if not e:
        return True
    if not r:
        return False
    if r == e:
        return True
    if re.fullmatch(r"\d+", e):
        return re.search(r"(?<![0-9A-Za-z])" + re.escape(e) + r"(?![0-9A-Za-z])", r) is not None
    return e.casefold() in r.casefold()


def _change_check_auth(env):
    try:
        data = _change_api_data(env, "/api/fuser/v1/users/current")
        if not isinstance(data, dict):
            raise ApiError("当前用户接口返回格式异常")
        name = str(data.get("USERNAME") or data.get("USER_NAME") or "")
        return _change_check("auth", "入口", "认证与当前用户", "ok",
                             "登录 / API Key 认证通过；当前用户：%s" % (name or "未知"),
                             blocking=True, value={"user": name},
                             evidence={"user": name})
    except Exception as e:
        return _change_check("auth", "入口", "认证与当前用户", "fail",
                             "认证或当前用户接口不可用：%s" % str(e)[:260],
                             blocking=True, value="")


def _change_check_version(env, change, phase, detected, detect_error):
    expected = _change_expected_server(change, phase)
    configured = str(env.get("version") or "")
    det = _change_parse_version(detected)
    exp = _change_parse_version(expected)
    cfg_adapter = _change_adapter_of(configured)
    issues = []
    if detect_error:
        issues.append("平台版本探测失败：%s" % str(detect_error)[:220])
    elif not detected:
        issues.append("平台版本为空")
    elif det.get("adapter") not in ("v6", "v7"):
        issues.append("探测到的平台版本不属于 v6 / v7：%s" % detected)
    if expected and detected and exp.get("normalized") != det.get("normalized"):
        issues.append("版本不匹配：期望 %s，实际 %s" % (expected, detected))
    if expected and exp.get("major") is None:
        issues.append("期望版本无法解析：%s" % expected)
    if detected and det.get("adapter") in ("v6", "v7") and cfg_adapter != det.get("adapter"):
        issues.append("环境管理中的版本配置为 %s，探测为 %s；请更新版本配置后重跑检查" % (
            configured or "空", det.get("adapter")))
    status = "fail" if issues else "ok"
    detail = "；".join(issues) if issues else (
        "探测版本 %s；期望 %s；环境配置 %s" % (
            detected or "-", expected or "未限定", configured or "空"))
    return _change_check(
        "version", "入口", "平台版本", status, detail, blocking=True,
        value={"detected": detected or "", "expected": expected or "",
               "configured": configured, "normalized": det.get("normalized") or "",
               "adapter": det.get("adapter") or "unknown"},
        evidence={"detected": detected or "", "expected": expected or "",
                  "configured": configured, "configured_adapter": cfg_adapter,
                  "normalized": det.get("normalized") or "",
                  "adapter": det.get("adapter") or "unknown",
                  "detect_error": str(detect_error or "")},
    )


def _change_check_control(env):
    objects = {}
    errors = []
    bad = []
    for key, label, path in (
            ("controllers", "控制器", "/api/deepflow-server/v1/controllers"),
            ("analyzers", "数据节点", "/api/deepflow-server/v1/analyzers")):
        try:
            rows = _change_api_data(env, path) or []
            if not isinstance(rows, list):
                raise ApiError("返回数据不是数组")
            rows = [r for r in rows if isinstance(r, dict) and not r.get("DELETED_AT")]
            states = Counter(str(_res_int(r.get("STATE"))) for r in rows)
            names = []
            for r in rows:
                if _res_int(r.get("STATE")) != 2:
                    names.append(str(r.get("NAME") or r.get("IP") or "-"))
                    bad.append("%s %s（STATE=%s）" % (
                        label, r.get("NAME") or r.get("IP") or "-", r.get("STATE")))
            objects[key] = {"count": len(rows), "states": dict(states),
                            "names": names[:20]}
        except Exception as e:
            errors.append("%s接口失败：%s" % (label, str(e)[:180]))
            objects[key] = {"error": str(e)[:240]}
    if errors:
        status = "fail"
        detail = "；".join(errors)
    elif not objects.get("controllers", {}).get("count") or not objects.get("analyzers", {}).get("count"):
        status = "fail"
        detail = "未查询到控制器或数据节点"
    elif bad:
        status = "fail"
        detail = "存在非正常组件：%s" % "；".join(bad[:8])
    else:
        status = "ok"
        detail = "控制器 %d 台、数据节点 %d 台，状态均正常（STATE=2）" % (
            objects["controllers"]["count"], objects["analyzers"]["count"])
    return _change_check("control", "控制面", "控制器 / 数据节点", status, detail,
                         blocking=True, value=objects, evidence={"objects": objects,
                                                                  "errors": errors})


def _change_res_objects(env):
    specs = (
        ("agents", "采集器", "/api/deepflow-server/v1/vtaps/", "LCUUID", "NAME", False),
        ("clusters", "容器集群", "/api/deepflow-server/v2/pod-clusters", "LCUUID", "NAME", True),
        ("domains", "云平台", "/api/deepflow-server/v2/domains", "LCUUID", "NAME", True),
        ("npb_policies", "分发策略", "/api/talker/v1/deepflow/npb-policies/", "LCUUID", "NAME", False),
        ("npb_tunnels", "分发点", "/api/talker/v1/deepflow/npb-tunnels", "LCUUID", "NAME", False),
    )
    out = {}
    errors = {}
    for key, label, path, id_key, name_key, del_filter in specs:
        try:
            rows = _change_api_data(env, path) or []
            if not isinstance(rows, list):
                raise ApiError("返回数据不是数组")
            ids = []
            names = []
            for r in rows:
                if not isinstance(r, dict):
                    continue
                if del_filter and r.get("DELETED_AT"):
                    continue
                if key == "domains":
                    if not r.get("ENABLED"):
                        continue
                    if _res_int(r.get("TYPE")) == 23:
                        continue
                rid = str(r.get(id_key) or r.get("ID") or r.get(name_key) or "").strip()
                if not rid:
                    continue
                ids.append(rid)
                names.append(str(r.get(name_key) or r.get("NAME") or rid))
            out[key] = {"label": label, "count": len(ids), "ids": ids,
                        "names": dict(zip(ids, names))}
        except Exception as e:
            errors[key] = str(e)[:240]
            out[key] = {"label": label, "error": errors[key]}
    return out, errors


def _change_check_resources(env, phase, baseline):
    objects, errors = _change_res_objects(env)
    base = _change_baseline_check(baseline, "resources") if phase in ("post", "rollback") else None
    base_objects = ((base or {}).get("evidence") or {}).get("objects") if base else None
    issues = []
    warns = []
    if errors:
        issues.append("资源接口失败：%s" % "；".join(
            "%s=%s" % (k, v[:120]) for k, v in errors.items()))
    if phase in ("post", "rollback"):
        if not isinstance(base_objects, dict):
            issues.append("缺少前置资源基线")
        else:
            for key, cur in objects.items():
                if not isinstance(cur, dict) or cur.get("error"):
                    continue
                old = base_objects.get(key)
                if not isinstance(old, dict) or old.get("error"):
                    continue
                old_ids = set(str(x) for x in (old.get("ids") or []))
                cur_ids = set(str(x) for x in (cur.get("ids") or []))
                gone = sorted(old_ids - cur_ids)
                added = sorted(cur_ids - old_ids)
                cur["missing_ids"] = gone
                cur["added_ids"] = added
                if gone:
                    names = cur.get("names") or old.get("names") or {}
                    issues.append("%s 减少 %d 个：%s" % (
                        cur.get("label") or key, len(gone),
                        "、".join(str(names.get(x) or x) for x in gone[:5])))
                if added:
                    names = cur.get("names") or {}
                    warns.append("%s 新增 %d 个：%s" % (
                        cur.get("label") or key, len(added),
                        "、".join(str(names.get(x) or x) for x in added[:5])))
    if issues:
        status = "fail"
        detail = "；".join(issues)
    elif warns:
        status = "warn"
        detail = "；".join(warns)
    else:
        status = "ok"
        detail = "采集器 %d / 容器集群 %d / 云平台 %d / 分发策略 %d / 分发点 %d" % (
            objects.get("agents", {}).get("count", 0),
            objects.get("clusters", {}).get("count", 0),
            objects.get("domains", {}).get("count", 0),
            objects.get("npb_policies", {}).get("count", 0),
            objects.get("npb_tunnels", {}).get("count", 0),
        )
    return _change_check(
        "resources", "控制面", "资源对象完整性", status, detail, blocking=True,
        value={k: v.get("count") for k, v in objects.items() if isinstance(v, dict) and "count" in v},
        evidence={"objects": objects, "errors": errors},
    )


def _change_agent_rows(env):
    rows = _change_api_data(env, "/api/deepflow-server/v1/vtaps/") or []
    if not isinstance(rows, list):
        raise ApiError("采集器接口返回格式异常")
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        enable = _res_int(r.get("ENABLE"))
        if enable == 0:
            continue
        state = _res_int(r.get("STATE"))
        if state == 2:
            continue
        name = str(r.get("NAME") or r.get("HOSTNAME") or r.get("IP") or "").strip()
        if not name:
            continue
        out.append({
            "name": name,
            "state": state,
            "revision": str(r.get("REVISION") or "").strip(),
            "group": str(r.get("VTAP_GROUP_NAME") or "").strip(),
            "type": _res_int(r.get("TYPE")),
            "os": str(r.get("OS") or ""),
            "id": str(r.get("LCUUID") or r.get("ID") or ""),
        })
    out.sort(key=lambda x: x["name"].casefold())
    return out


def _change_check_agents(env, change, phase, baseline):
    components = _change_components(change)
    is_agent_change = "agent" in components
    try:
        rows = _change_agent_rows(env)
    except Exception as e:
        return _change_check("agents", "控制面", "采集器状态与版本", "fail",
                             "采集器接口不可用：%s" % str(e)[:240],
                             blocking=is_agent_change, value="")
    mode = str(change.get("agent_scope_mode") or "all").strip().lower()
    values = _change_agent_scope_values(change)
    base = _change_baseline_check(baseline, "agents")
    base_scope = []
    if base:
        base_scope = [str(x) for x in ((base.get("evidence") or {}).get("scope") or [])]
    if phase in ("post", "rollback") and base_scope:
        scope_names = base_scope
        mode_note = "baseline"
    else:
        if mode == "running":
            selected = [r for r in rows if r.get("state") == 1]
        elif mode == "groups":
            selected = [r for r in rows if r.get("group") in values]
        elif mode == "names":
            selected = [r for r in rows if r.get("name") in values]
        else:
            selected = rows
        scope_names = [r["name"] for r in selected]
        mode_note = mode
    rows_by_name = {r["name"]: r for r in rows}
    target = _change_expected_agent(change, phase)
    target_label = target
    issues = []
    warn = []
    missing = []
    mismatches = []
    if mode in ("groups", "names") and not values:
        issues.append("采集器范围模式为 %s，但没有填写范围值" % mode)
    if not scope_names:
        if is_agent_change:
            issues.append("采集器范围内没有可用节点")
        else:
            warn.append("没有采集器")
    for name in scope_names:
        r = rows_by_name.get(name)
        if not r:
            missing.append(name)
            continue
        if r.get("state") != 1:
            issues.append("%s 状态非运行（STATE=%s）" % (name, r.get("state")))
        if phase in ("post", "rollback") and target and not _change_rev_match(r.get("revision"), target):
            mismatches.append({"name": name, "revision": r.get("revision") or ""})
    if is_agent_change:
        if missing:
            issues.append("范围内采集器缺失 %d 个：%s" % (
                len(missing), "、".join(missing[:5])))
        if mismatches:
            issues.append("范围内 %d 个采集器版本未达到 %s" % (len(mismatches), target))
    # pre 阶段记录目标版本，但不把混合旧版本当成失败；只有 post/rollback 才 verificar 目标版本。
    if phase == "pre" and target:
        bad = []
        for name in scope_names:
            r = rows_by_name.get(name)
            if r and not _change_rev_match(r.get("revision"), target):
                bad.append("%s=%s" % (name, r.get("revision") or "-"))
        if bad and is_agent_change:
            warn.append("范围内当前版本与目标 %s 不一致 %d 个：%s" % (
                target, len(bad), "、".join(bad[:5])))
    scope_set = set(scope_names)
    out_lost = [r["name"] for r in rows if r.get("state") == 0 and r["name"] not in scope_set]
    if out_lost:
        warn.append("范围外失联 %d 个：%s" % (len(out_lost), "、".join(out_lost[:5])))
    state_counts = Counter(str(r.get("state")) for r in rows)
    rev_counts = Counter(r.get("revision") or "-" for r in rows)
    in_states = Counter(str((rows_by_name.get(n) or {}).get("state")) for n in scope_names)
    if issues:
        status = "fail" if is_agent_change else "warn"
        parts = list(issues)
        if warn:
            parts += warn[:3]
        detail = "；".join(parts[:6])
    elif warn:
        status = "warn"
        detail = "；".join(warn[:6])
    else:
        detail = "范围内 %d 个采集器均为运行状态" % len(scope_names)
        if target:
            detail += "，目标版本 %s（post / 回滚阶段校验）" % target
    return _change_check(
        "agents", "控制面", "采集器状态与版本", status, detail,
        blocking=is_agent_change,
        value={"scope_count": len(scope_names),
               "states": dict(state_counts),
               "target": target_label},
        evidence={
            "scope_mode": mode, "scope_values": values, "scope_resolved_by": mode_note,
            "scope": scope_names, "scope_count": len(scope_names),
            "expected_revision": target, "state_counts": dict(state_counts),
            "in_scope_states": dict(in_states), "revision_counts": dict(rev_counts),
            "mismatches": mismatches[:100], "missing": missing[:100],
            "out_of_scope_lost": out_lost[:100], "issues": issues, "warnings": warn,
        },
    )


def _change_check_monitor(env):
    start, end = _change_window()
    now = int(time.time())
    server = {"status": "warn", "error": "", "latest_toi": 0, "latest_age": None, "points": 0}
    agent = {"status": "warn", "error": "", "latest_toi": 0, "latest_age": None, "points": 0}
    try:
        rows = _change_top(env, "deepflow_admin", "deepflow_server_monitor",
                           [("Avg(`metrics.cpu_percent`)", "c")], group=None,
                           start=start, end=end, interval=60, top="1", include_history=True)
        toi, _ = _change_hist_latest(rows, "c")
        server["points"] = len(_change_hist_pairs(rows, "c"))
        if toi:
            server["latest_toi"] = toi
            server["latest_age"] = now - toi
            server["status"] = "ok" if server["latest_age"] <= CHANGE_FRESH_SEC else "warn"
        else:
            server["status"] = "warn"
            server["error"] = "窗口内没有 server monitor 数据"
    except Exception as e:
        server["error"] = str(e)[:240]
    try:
        rows = _change_top(env, "deepflow_tenant", "deepflow_agent_monitor",
                           [("Avg(`metrics.cpu_percent`)", "c")], group=None,
                           start=start, end=end, interval=60, top="1", include_history=True)
        toi, _ = _change_hist_latest(rows, "c")
        agent["points"] = len(_change_hist_pairs(rows, "c"))
        if toi:
            agent["latest_toi"] = toi
            agent["latest_age"] = now - toi
            agent["status"] = "ok" if agent["latest_age"] <= CHANGE_FRESH_SEC else "fail"
            if agent["status"] == "fail":
                agent["error"] = "agent monitor 最新数据超过 %d 秒" % agent["latest_age"]
        else:
            agent["status"] = "fail"
            agent["error"] = "窗口内没有 agent monitor 数据"
    except Exception as e:
        agent["status"] = "fail"
        agent["error"] = str(e)[:240]
    if agent["status"] == "fail":
        status = "fail"
        detail = "采集器监控数据不可用：%s" % (agent.get("error") or "无数据")
    elif server["status"] == "fail":
        status = "fail"
        detail = "Server 监控数据不可用：%s" % (server.get("error") or "无数据")
    elif server["status"] != "ok":
        status = "warn"
        detail = "采集器监控正常；Server 监控数据未取到（%s）" % (
            server.get("error") or "无数据")
    else:
        status = "ok"
        detail = "Server / Agent 监控均在窗口内上报（最新数据 %s / %s 秒前）" % (
            server.get("latest_age"), agent.get("latest_age"))
    return _change_check(
        "monitor", "数据链路", "自身监控数据", status, detail, blocking=True,
        value={"server_age": server.get("latest_age"), "agent_age": agent.get("latest_age")},
        evidence={"server": server, "agent": agent, "window": {"start": start, "end": end}},
    )


def _change_series_rows(env, db, table, metric, start, end):
    rows = top_series(env, db, table, [(metric, "c")], start, end, 60,
                      group=None, top="1")
    if not isinstance(rows, list):
        raise ApiError("statistics 返回格式异常")
    pairs = _change_hist_pairs(rows, "c")
    latest_toi = max((t for t, _ in pairs), default=0)
    return {
        "rows": len(rows), "points": len(pairs),
        "total": sum(v for _, v in pairs),
        "latest_toi": latest_toi,
        "pairs": pairs,
        "history_count": sum(len(r.get("HISTORY") or []) for r in rows if isinstance(r, dict)),
    }


def _change_data_metric_check(env, change, phase, baseline, cid, title, db, table, metric):
    start, end = _change_window()
    now = int(time.time())
    base = _change_baseline_check(baseline, cid) if phase in ("post", "rollback") else None
    base_total = None
    if base:
        be = base.get("evidence") or {}
        if isinstance(be.get("total"), (int, float)):
            base_total = float(be.get("total") or 0)
    try:
        data = _change_series_rows(env, db, table, metric, start, end)
    except Exception as e:
        return _change_check(cid, "数据链路", title, "fail",
                             "数据查询失败：%s" % str(e)[:260], blocking=True,
                             evidence={"window": {"start": start, "end": end}})
    total = float(data.get("total") or 0)
    latest = int(data.get("latest_toi") or 0)
    age = (now - latest) if latest else None
    points = int(data.get("points") or 0)
    expected = max(1, int((end - start) / 60))
    issues = []
    warns = []
    if not points or total <= 0:
        if phase == "pre":
            issues.append("窗口内没有%s数据（%d 个采样点）" % (title, points))
        else:
            if base_total and base_total > 0:
                issues.append("窗口内没有%s数据（前置基线有数据）" % title)
            else:
                warns.append("窗口内没有%s数据，无法验证" % title)
    if age is None:
        issues.append("没有可用的最新数据时间")
    elif age > CHANGE_FRESH_SEC:
        issues.append("最新数据已是 %d 秒前（阈值 %d 秒）" % (age, CHANGE_FRESH_SEC))
    if base_total is not None:
        if base_total > 0 and total > 0:
            ratio = total / base_total
            if ratio < CHANGE_VOL_FAIL_RATIO:
                issues.append("数据量仅为前置的 %.0f%%（阈值 %.0f%%）" % (
                    ratio * 100, CHANGE_VOL_FAIL_RATIO * 100))
            elif ratio < CHANGE_VOL_WARN_RATIO:
                warns.append("数据量仅为前置的 %.0f%%（提醒阈值 %.0f%%）" % (
                    ratio * 100, CHANGE_VOL_WARN_RATIO * 100))
        elif base_total == 0 and total > 0:
            pass
    if issues:
        status = "fail"
        detail = "；".join(issues)
    elif warns:
        status = "warn"
        detail = "；".join(warns)
    else:
        status = "ok"
        detail = "窗口内 %d 个采样点，最新数据 %s 秒前" % (points, age)
        if base_total is not None and base_total > 0:
            detail += "；数据量 %.1f%% 前置" % (total / base_total * 100)
    return _change_check(
        cid, "数据链路", title, status, detail, blocking=True,
        value={"total": round(total, 2), "baseline_total": base_total,
               "points": points, "latest_age": age},
        evidence={"window": {"start": start, "end": end},
                  "total": total, "baseline_total": base_total,
                  "points": points, "expected_points": expected,
                  "latest_toi": latest, "latest_age": age,
                  "table": "%s.%s" % (db, table), "metric": metric},
    )


def _change_check_l7(env, change, phase, baseline):
    start, end = _change_window()
    base = _change_baseline_check(baseline, "l7") if phase in ("post", "rollback") else None
    base_total = None
    if base:
        be = base.get("evidence") or {}
        if isinstance(be.get("total"), (int, float)):
            base_total = float(be.get("total") or 0)
    try:
        rows = _l7_top(env, [("Sum(`response`)", "cnt")], "response_status",
                       "observation_point = 's'", start, end, "20")
        total = sum(float(r.get("cnt") or 0) for r in rows if isinstance(r, dict))
    except Exception as e:
        return _change_check("l7", "数据链路", "调用日志（L7）", "fail",
                             "L7 日志查询失败：%s" % str(e)[:260], blocking=True,
                             evidence={"window": {"start": start, "end": end}})
    issues = []
    warns = []
    if total <= 0:
        if phase == "pre":
            warns.append("窗口内没有 L7 日志数据，无法验证调用链；如环境不接 L7 可忽略")
        elif base_total and base_total > 0:
            issues.append("窗口内没有 L7 日志数据（前置基线有数据）")
        else:
            warns.append("窗口内没有 L7 日志数据，无法验证")
    if base_total is not None and base_total > 0 and total > 0:
        ratio = total / base_total
        if ratio < CHANGE_VOL_FAIL_RATIO:
            issues.append("L7 日志量仅为前置的 %.0f%%" % (ratio * 100))
        elif ratio < CHANGE_VOL_WARN_RATIO:
            warns.append("L7 日志量仅为前置的 %.0f%%" % (ratio * 100))
    if issues:
        status = "fail"
        detail = "；".join(issues)
    elif warns:
        status = "warn"
        detail = "；".join(warns)
    else:
        status = "ok"
        detail = "窗口内 L7 日志响应数 %.0f" % total
        if base_total and base_total > 0:
            detail += "（%.1f%% 前置）" % (total / base_total * 100)
    return _change_check(
        "l7", "数据链路", "调用日志（L7）", status, detail,
        blocking=bool(issues) or total > 0 or (base_total is not None and base_total > 0),
        value={"total": round(total, 2), "baseline_total": base_total},
        evidence={"window": {"start": start, "end": end}, "total": total,
                  "baseline_total": base_total, "top": rows[:20]},
    )


def _change_check_distribution(env, change, phase, baseline):
    start, end = _change_window()
    try:
        policies = _change_api_data(env, "/api/talker/v1/deepflow/npb-policies/") or []
        if not isinstance(policies, list):
            raise ApiError("分发策略返回格式异常")
    except Exception as e:
        return _change_check("distribution", "数据链路", "流量分发流量", "warn",
                             "分发策略接口不可用，无法验证分发流量：%s" % str(e)[:240],
                             blocking=False)
    if not policies:
        return _change_check("distribution", "数据链路", "流量分发流量", "na",
                             "当前环境没有配置分发策略", blocking=False)
    base = _change_baseline_check(baseline, "distribution") if phase in ("post", "rollback") else None
    base_total = None
    if base:
        be = base.get("evidence") or {}
        if isinstance(be.get("total"), (int, float)):
            base_total = float(be.get("total") or 0)
    try:
        rows = _change_top(env, "deepflow_tenant", "deepflow_agent_fragmenter",
                           [("Sum(`metrics.out`)", "c")], group=None,
                           start=start, end=end, interval=60, top="1",
                           include_history=True)
        total = _change_hist_total(rows, "c")
        latest, _ = _change_hist_latest(rows, "c")
    except Exception as e:
        return _change_check("distribution", "数据链路", "流量分发流量", "warn",
                             "分发流量指标不可用：%s" % str(e)[:240], blocking=False,
                             evidence={"policies": len(policies)})
    warns = []
    issues = []
    if total <= 0:
        if phase != "pre" and base_total and base_total > 0:
            issues.append("配置了 %d 条分发策略，但窗口内分发流量为 0（前置有流量）" % len(policies))
        else:
            warns.append("配置了 %d 条分发策略，但窗口内分发流量为 0，无法验证分发链路" % len(policies))
    if base_total and base_total > 0 and total > 0:
        ratio = total / base_total
        if ratio < CHANGE_VOL_FAIL_RATIO:
            issues.append("分发流量仅为前置的 %.0f%%" % (ratio * 100))
        elif ratio < CHANGE_VOL_WARN_RATIO:
            warns.append("分发流量仅为前置的 %.0f%%" % (ratio * 100))
    if issues:
        status = "fail"
        detail = "；".join(issues)
    elif warns:
        status = "warn"
        detail = "；".join(warns)
    else:
        status = "ok"
        detail = "分发策略 %d 条；窗口内分发流量 %d（按 metrics.out）" % (len(policies), total)
    return _change_check(
        "distribution", "数据链路", "流量分发流量", status, detail,
        blocking=bool(issues),
        value={"policies": len(policies), "total": total, "baseline_total": base_total},
        evidence={"window": {"start": start, "end": end}, "policies": len(policies),
                  "total": total, "baseline_total": base_total, "latest_toi": latest},
    )


def _change_check_continuity(env, change, phase, baseline):
    start, end = _change_window()
    series = {}
    issues = []
    notices = []
    any_data = False
    for key, label, db, table, metric in (
            ("application", "应用指标", "flow_metrics", "application", "Sum(`request`)"),
            ("network", "网络指标", "flow_metrics", "network", "Sum(`byte`)")):
        try:
            data = _change_series_rows(env, db, table, metric, start, end)
            gap = _change_gap_stats(data["pairs"], start, end)
            gap["points"] = data["points"]
            series[key] = {"label": label, "gap": gap}
            if data["pairs"]:
                any_data = True
            if gap["longest_gap_min"] > CHANGE_GAP_LIMIT:
                issues.append("%s存在连续 %d 分钟无数据（阈值 %d 分钟）" % (
                    label, gap["longest_gap_min"], CHANGE_GAP_LIMIT))
        except Exception as e:
            series[key] = {"label": label, "error": str(e)[:240]}
            issues.append("%s连续性查询失败：%s" % (label, str(e)[:180]))
    if not any_data and not issues:
        notices.append("窗口内没有可用于连续性检查的数据")
    base_issue = False
    if phase in ("post", "rollback") and not any_data:
        for cid in ("application", "network"):
            base = _change_baseline_check(baseline, cid)
            if base and (base.get("evidence") or {}).get("total", 0) > 0:
                base_issue = True
                break
    if base_issue:
        issues.append("前置有数据，但当前窗口没有可用的应用 / 网络指标")
    if issues:
        status = "fail"
        detail = "；".join(issues)
    elif notices:
        status = "warn"
        detail = "；".join(notices)
    else:
        status = "ok"
        detail = "窗口内应用 / 网络指标未发现超过 %d 分钟的连续缺口" % CHANGE_GAP_LIMIT
    return _change_check(
        "continuity", "数据链路", "数据连续性", status, detail, blocking=True,
        value={k: (v.get("gap") or {}).get("longest_gap_min") for k, v in series.items()},
        evidence={"window": {"start": start, "end": end}, "series": series},
    )


def _change_check_change_window(env, change, baseline):
    exec_start = int(change.get("execution_start") or 0)
    exec_end = int(change.get("execution_end") or 0)
    if not exec_start or not exec_end:
        return _change_check("change_window", "变更窗口", "变更期间数据连续性",
                             "na", "没有实施开始 / 结束时间，无法扫描变更窗口",
                             blocking=False)
    now = int(time.time())
    scan_end = min(exec_end, now - CHANGE_DATA_GRACE)
    scan_start = exec_start
    if scan_end - scan_start > 2 * 3600:
        scan_start = scan_end - 2 * 3600
    if scan_end - scan_start < 60:
        return _change_check("change_window", "变更窗口", "变更期间数据连续性",
                             "warn", "变更窗口太短或数据尚未就绪，无法扫描",
                             blocking=False,
                             evidence={"execution_start": exec_start,
                                       "execution_end": exec_end})
    series = {}
    issues = []
    notices = []
    any_data = False
    for key, label, db, table, metric in (
            ("application", "应用指标", "flow_metrics", "application", "Sum(`request`)"),
            ("network", "网络指标", "flow_metrics", "network", "Sum(`byte`)")):
        try:
            data = _change_series_rows(env, db, table, metric, scan_start, scan_end)
            gap = _change_gap_stats(data["pairs"], scan_start, scan_end)
            gap["points"] = data["points"]
            series[key] = {"label": label, "gap": gap}
            if data["pairs"]:
                any_data = True
            if gap["longest_gap_min"] > CHANGE_GAP_LIMIT:
                issues.append("%s在变更窗口内连续 %d 分钟无数据（阈值 %d 分钟）" % (
                    label, gap["longest_gap_min"], CHANGE_GAP_LIMIT))
        except Exception as e:
            series[key] = {"label": label, "error": str(e)[:240]}
            issues.append("%s变更窗口查询失败：%s" % (label, str(e)[:180]))
    if not any_data and not issues:
        notices.append("变更窗口内没有可扫描的数据")
    if issues:
        status = "fail"
        detail = "；".join(issues)
    elif notices:
        status = "warn"
        detail = "；".join(notices)
    else:
        status = "ok"
        detail = "变更窗口内未发现超过 %d 分钟的连续数据缺口" % CHANGE_GAP_LIMIT
    return _change_check(
        "change_window", "变更窗口", "变更期间数据连续性", status, detail,
        blocking=True,
        value={k: (v.get("gap") or {}).get("longest_gap_min") for k, v in series.items()},
        evidence={"execution_start": exec_start, "execution_end": exec_end,
                  "scan_start": scan_start, "scan_end": scan_end, "series": series},
    )


def _change_check_errors(env, change, phase, baseline):
    start, end = _change_window()
    base = _change_baseline_check(baseline, "errors") if phase in ("post", "rollback") else None
    base_items = {}
    if base:
        for item in (base.get("evidence") or {}).get("items") or []:
            try:
                base_items[str(item.get("name"))] = float(item.get("value") or 0)
            except Exception:
                pass
    defs = list(_ENV_ALERT_DEFS)
    results = {}
    errors = []
    def one(defn):
        grp, title, db, table, metric, where = defn
        try:
            rows = _change_top(env, db, table, [(metric, "c")], group=None,
                               where=where, start=start, end=end, interval=60,
                               top="1", include_history=True)
            return title, grp, _change_hist_total(rows, "c"), None
        except Exception as e:
            return title, grp, 0.0, str(e)[:180]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for title, grp, val, err in pool.map(one, defs):
            if err:
                errors.append({"name": title, "group": grp, "error": err})
                continue
            results[title] = {"name": title, "group": grp, "value": round(val, 2),
                              "nonzero": val > 0}
    items = list(results.values())
    new = []
    if phase != "pre":
        for item in items:
            val = float(item.get("value") or 0)
            old = base_items.get(item.get("name"))
            if val > 0 and (old is None or old <= 0):
                new.append(item)
    critical_new = [x for x in new if x.get("group") == "server"]
    agent_new = [x for x in new if x.get("group") != "server"]
    issues = []
    warns = []
    if critical_new:
        issues.append("新增 Server 侧异常指标：%s" % "、".join(
            "%s=%s" % (x.get("name"), x.get("value")) for x in critical_new[:5]))
    if agent_new:
        warns.append("新增 Agent 侧异常指标 %d 项：%s" % (
            len(agent_new), "、".join(x.get("name") or "" for x in agent_new[:5])))
    if errors:
        warns.append("%d 个异常指标查询失败" % len(errors))
    existing = [x for x in items if x.get("nonzero")]
    if existing and phase == "pre":
        warns.append("窗口内 %d 项告警指标非零：%s" % (
            len(existing), "、".join((x.get("name") or "") for x in existing[:6])))
    elif existing:
        warns.append("窗口内仍有 %d 项非零告警指标" % len(existing))
    if issues:
        status = "fail"
        detail = "；".join(issues + warns)
    elif warns:
        status = "warn"
        detail = "；".join(warns)
    else:
        status = "ok"
        detail = "26 项 ingester / agent 异常指标窗口内均为 0"
    return _change_check(
        "errors", "健康", "异常指标", status, detail, blocking=bool(issues),
        value={"new": len(new), "nonzero": len(existing), "query_errors": len(errors)},
        evidence={"window": {"start": start, "end": end}, "items": items,
                  "baseline": base_items, "new": new, "errors": errors},
    )


def _change_check_capacity(env):
    start, end = _change_window()
    disks = []
    loads = []
    errors = []
    try:
        rows = _change_top(env, "deepflow_admin", "deepflow_server_monitor_disk",
                           [("Last(`metrics.used_percent`)", "c")],
                           group="`tag.host`, `tag.path`",
                           where="exist(`tag.host_ip`)", start=start, end=end,
                           interval=60, top="200", include_history=True)
        for r in rows:
            if not isinstance(r, dict):
                continue
            hist = r.get("HISTORY") or []
            vals = [float(h.get("c")) for h in hist
                    if isinstance(h, dict) and h.get("c") is not None]
            if vals:
                disks.append({"host": r.get("tag.host"), "path": r.get("tag.path"),
                              "pct": max(vals)})
    except Exception as e:
        errors.append(str(e)[:220])
    try:
        rows = _change_top(env, "deepflow_admin", "deepflow_server_monitor",
                           [("Avg(`metrics.load1_by_cpu_num`)", "c")],
                           group="`tag.host_ip`, `tag.host`",
                           where="`tag.host_ip` != ''", start=start, end=end,
                           interval=60, top="200", include_history=True)
        for r in rows:
            if not isinstance(r, dict):
                continue
            hist = r.get("HISTORY") or []
            vals = [float(h.get("c")) for h in hist
                    if isinstance(h, dict) and h.get("c") is not None]
            if vals:
                loads.append({"host": r.get("tag.host"), "ratio": max(vals)})
    except Exception as e:
        errors.append(str(e)[:220])
    issues = []
    warns = []
    if not disks and not loads:
        return _change_check("capacity", "健康", "容量与负载", "warn",
                             "没有 server monitor 数据，无法检查容量；请确认 deepflow_admin 数据源",
                             blocking=False,
                             evidence={"window": {"start": start, "end": end},
                                       "errors": errors})
    if disks:
        topd = max(disks, key=lambda x: x["pct"])
        if topd["pct"] >= 90:
            issues.append("磁盘使用率 %.1f%%（%s %s）" % (
                topd["pct"], topd.get("host") or "-", topd.get("path") or "/"))
        elif topd["pct"] >= 80:
            warns.append("磁盘使用率 %.1f%%（%s %s）" % (
                topd["pct"], topd.get("host") or "-", topd.get("path") or "/"))
    if loads:
        topl = max(loads, key=lambda x: x["ratio"])
        if topl["ratio"] >= 1.0:
            warns.append("load/核 %.2f（%s）" % (topl["ratio"], topl.get("host") or "-"))
        elif topl["ratio"] >= 0.5:
            warns.append("load/核 %.2f（%s）" % (topl["ratio"], topl.get("host") or "-"))
    if errors:
        warns.append("server monitor 查询失败：%s" % "; ".join(errors)[:180])
    if issues:
        status = "fail"
        detail = "；".join(issues + warns)
    elif warns:
        status = "warn"
        detail = "；".join(warns)
    else:
        status = "ok"
        detail = "Server 磁盘与 load/核 未发现超阈值项"
    return _change_check(
        "capacity", "健康", "容量与负载", status, detail, blocking=bool(issues),
        value={"disk_max_pct": max([x["pct"] for x in disks], default=None),
               "load_max_ratio": max([x["ratio"] for x in loads], default=None)},
        evidence={"window": {"start": start, "end": end}, "disks": disks,
                  "loads": loads, "errors": errors},
    )


def _change_check_license(env, change, phase):
    li = {}
    lc = {}
    errors = []
    try:
        li = _change_api_data(env, "/api/warrant/license") or {}
        if not isinstance(li, dict):
            li = {}
    except Exception as e:
        errors.append("license 接口：%s" % str(e)[:180])
    try:
        lc = _change_api_data(env, "/api/warrant/check/license") or {}
        if not isinstance(lc, dict):
            lc = {}
    except Exception as e:
        errors.append("license 校验接口：%s" % str(e)[:180])
    ldata = li.get("LICENSE_DATA") or lc.get("LICENSE_DATA")
    if isinstance(ldata, dict):
        ldata = [ldata]
    if not isinstance(ldata, list):
        ldata = []
    if not ldata:
        return _change_check(
            "license", "健康", "License 授权", "manual",
            "未获取到本地 License 数据（可能是 DeepFlow Cloud / V7 无本地授权，或未导入 License）；请人工确认授权状态。",
            blocking=False,
            evidence={"errors": errors, "available": False},
        )
    entry = ldata[0] if isinstance(ldata[0], dict) else {}
    lic = entry.get("LICENSE") if isinstance(entry.get("LICENSE"), dict) else {}
    exp_raw = entry.get("EXPIRATION_DATE") or lc.get("EXPIRATION_DATE") or ""
    exp_txt = ""
    expired = False
    if exp_raw and str(exp_raw).strip() not in ("0", "-"):
        exp_txt = str(exp_raw).strip()
        try:
            t = _env_parse_day(exp_txt)
            expired = bool(t is not None and t < time.time())
        except Exception:
            expired = False
    lc_flags = {k: v for k, v in lc.items()
                if isinstance(k, str) and k.startswith("CHECK_") and isinstance(v, bool)}
    failed = [label for key, label in _ENV_LICENSE_CHECKS
              if lc_flags.get(key) is False]
    issues = []
    warns = []
    if expired:
        issues.append("License 已过期（%s）" % exp_txt)
    if failed:
        issues.append("License 能力未通过：%s" % "、".join(failed[:8]))
    if errors:
        warns.append("；".join(errors))
    status = "fail" if issues else ("warn" if warns else "ok")
    detail = "；".join(issues + warns) if (issues or warns) else "License 有效"
    if not issues and not warns:
        detail += "（客户 %s / 版本 %s / 到期 %s）" % (
            lic.get("customer") or "未上报",
            lic.get("product_version") or "未上报",
            exp_txt or "长期 / 未设置")
    return _change_check(
        "license", "健康", "License 授权", status, detail, blocking=bool(issues),
        value={"customer": lic.get("customer") or "",
               "product_version": lic.get("product_version") or "",
               "expired": expired, "failed_capabilities": failed},
        evidence={"available": True, "customer": lic.get("customer") or "",
                  "product_version": lic.get("product_version") or "",
                  "expiration": exp_txt, "expired": expired,
                  "failed": failed, "errors": errors},
    )


def _change_evaluate(env, change, phase, baseline):
    detected = ""
    detect_error = ""
    try:
        detected = _change_env_version(env)
    except Exception as e:
        detect_error = str(e)[:300]
    checks = []
    def run_check(fn, *args):
        try:
            checks.append(fn(*args))
        except Exception as e:
            try:
                checks.append(_change_check(
                    getattr(fn, "__name__", "check"), "检查", "检查执行",
                    "fail", str(e)[:280], blocking=True))
            except Exception:
                pass
    run_check(_change_check_auth, env)
    run_check(_change_check_version, env, change, phase, detected, detect_error)
    run_check(_change_check_control, env)
    run_check(_change_check_resources, env, phase, baseline)
    run_check(_change_check_agents, env, change, phase, baseline)
    run_check(_change_check_monitor, env)
    run_check(_change_data_metric_check, env, change, phase, baseline,
              "application", "应用指标", "flow_metrics", "application", "Sum(`request`)")
    run_check(_change_data_metric_check, env, change, phase, baseline,
              "network", "网络指标", "flow_metrics", "network", "Sum(`byte`)")
    run_check(_change_check_l7, env, change, phase, baseline)
    run_check(_change_check_distribution, env, change, phase, baseline)
    run_check(_change_check_continuity, env, change, phase, baseline)
    run_check(_change_check_errors, env, change, phase, baseline)
    run_check(_change_check_capacity, env)
    run_check(_change_check_license, env, change, phase)
    if phase == "post":
        run_check(_change_check_change_window, env, change, baseline)
    return checks, detected, detect_error


def _change_commit_run(change_id, run):
    phase = run.get("phase") or ""
    summary = _change_check_summary(run)
    with _CHANGE_LOCK:
        c = _change_find_locked(change_id)
        if not c:
            return
        key = {"pre": "pre_check", "post": "post_check", "rollback": "rollback_check"}.get(phase)
        if not key:
            return
        c[key] = summary
        cur = c.get("status") or "draft"
        if phase == "pre":
            if cur in ("draft", "precheck_failed", "pre_checked"):
                c["status"] = "pre_checked" if summary.get("pass") else "precheck_failed"
        elif phase == "post":
            if cur in ("executed", "postcheck_failed", "post_checked"):
                c["status"] = "post_checked" if summary.get("pass") else "postcheck_failed"
        elif phase == "rollback":
            if cur in ("rolled_back", "rollback_checked"):
                c["status"] = "rollback_checked" if summary.get("pass") else "rolled_back"
        c["updated_at"] = _change_now()
        _change_store_save_locked()


def _change_check_worker(change_id, run_id, phase):
    run = _change_run_load(run_id, repair=False)
    if not run:
        run = {"id": run_id, "change_id": change_id, "phase": phase,
               "status": "error", "started_at": _change_now(), "checks": []}
    try:
        change = _change_find(change_id)
        if not change:
            raise _ChangeError("变更单不存在")
        env = find_env(change.get("env"))
        if not env:
            raise _ChangeError("变更单环境不存在")
        baseline = None
        if phase != "pre":
            bid = change.get("baseline_run_id") or ""
            baseline = _change_run_load(bid) if bid else None
            if not baseline:
                raise _ChangeError("缺少前置基线检查快照")
            if baseline.get("suite_hash") and baseline.get("suite_hash") != run.get("suite_hash"):
                raise _ChangeError("前置基线的检查套件与当前不一致")
        checks, detected, detect_error = _change_evaluate(env, change, phase, baseline)
        run["checks"] = checks
        run["detected_version"] = detected
        run["adapter"] = _change_adapter_of(detected) if detected else _change_adapter_of(env.get("version"))
        run["detect_error"] = detect_error
        run["status"] = "complete"
    except Exception as e:
        run["status"] = "error"
        run["error"] = str(e)[:500]
        if not run.get("checks"):
            run["checks"] = []
        run["detected_version"] = run.get("detected_version") or ""
        run["adapter"] = run.get("adapter") or "unknown"
    finally:
        run["finished_at"] = _change_now()
        run["summary"] = _change_check_summary(run)
        try:
            _change_run_save(run)
        except Exception:
            pass
        try:
            _change_commit_run(change_id, run)
        except Exception:
            pass
        _change_active_remove(run_id)


def _change_env_by_id(eid):
    for e in STORE.get("envs") or []:
        if str(e.get("id")) == str(eid):
            return e
    return None


def _change_list_values(raw):
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = re.split(r"[\s,，;；]+", raw)
    if not isinstance(raw, (list, tuple)):
        return []
    out = []
    for x in raw:
        s = str(x or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def _change_build(raw, existing, user):
    if not isinstance(raw, dict):
        raise _ChangeError("请求格式不正确")
    old = existing or {}
    title = str(raw.get("title", old.get("title", "")) or "").strip()
    if not title:
        raise _ChangeError("请填写变更标题")
    env_id = str(raw.get("env", old.get("env", "")) or "").strip()
    env = _change_env_by_id(env_id)
    if not env:
        raise _ChangeError("请选择已配置的 DeepFlow 环境")
    purpose = str(raw.get("purpose", old.get("purpose", "production")) or "production")
    if purpose not in ("production", "drill"):
        raise _ChangeError("用途只能是生产变更或测试/回滚演练")
    kind = str(raw.get("kind", old.get("kind", "server_upgrade")) or "server_upgrade")
    if kind not in CHANGE_KINDS:
        raise _ChangeError("不支持的变更类型")
    components = _change_list_values(raw.get("components", old.get("components")))
    if not components:
        components = {
            "server_upgrade": ["server", "agent"],
            "server_patch": ["server"],
            "agent_upgrade": ["agent"],
            "config_change": ["server"],
        }.get(kind, [])
    components = [x for x in components if x in CHANGE_AGENT_TYPES]
    if not components:
        raise _ChangeError("至少选择一个变更组件（Server / Agent）")
    components = [x for x in ("server", "agent") if x in components]
    from_ver = str(raw.get("from_server_version", old.get("from_server_version", "")) or "").strip()
    to_ver = str(raw.get("to_server_version", old.get("to_server_version", "")) or "").strip()
    if not from_ver:
        try:
            from_ver = _change_env_version_cached(env, ttl=5)
        except Exception as e:
            if kind in ("server_upgrade", "server_patch"):
                raise _ChangeError("无法探测当前 Server 版本（%s），请手动填写" % str(e)[:160])
    if kind in ("server_upgrade", "server_patch") and not to_ver:
        raise _ChangeError("请填写目标 Server 版本")
    to_rev = str(raw.get("to_agent_revision", old.get("to_agent_revision", "")) or "").strip()
    from_rev = str(raw.get("from_agent_revision", old.get("from_agent_revision", "")) or "").strip()
    if "agent" in components and kind in ("server_upgrade", "agent_upgrade") and not to_rev:
        raise _ChangeError("变更包含 Agent 时请填写目标 Agent 版本")
    scope_mode = str(raw.get("agent_scope_mode", old.get("agent_scope_mode", "all")) or "all").strip().lower()
    if scope_mode not in ("all", "running", "groups", "names"):
        raise _ChangeError("不支持的 Agent 范围模式")
    scope_values = _change_list_values(raw.get("agent_scope_values", old.get("agent_scope_values")))
    if scope_mode in ("groups", "names") and not scope_values:
        raise _ChangeError("Agent 范围选择按组 / 指定节点时，需要填写范围值")
    test_env = str(raw.get("test_env", old.get("test_env", "")) or "").strip()
    linked = str(raw.get("linked_drill_id", old.get("linked_drill_id", "")) or "").strip()
    if purpose == "drill":
        test_env = ""
        linked = ""
    if test_env:
        te = _change_env_by_id(test_env)
        if not te:
            raise _ChangeError("测试环境不存在")
        if str(te.get("id")) == str(env.get("id")):
            raise _ChangeError("测试环境不能与变更环境相同")
    if linked:
        with _CHANGE_LOCK:
            d = _change_find_locked(linked)
            d = _change_copy(d) if d else None
        if not d:
            raise _ChangeError("关联的测试/回滚演练单不存在")
        if d.get("purpose") != "drill":
            raise _ChangeError("关联记录不是测试/回滚演练单")
    content = str(raw.get("change_content", old.get("change_content", "")) or "").strip()
    if not content:
        raise _ChangeError("请填写变更内容")
    rollback_plan = str(raw.get("rollback_plan", old.get("rollback_plan", "")) or "").strip()
    if kind in ("server_upgrade", "server_patch", "agent_upgrade") and not rollback_plan:
        raise _ChangeError("请填写回滚方案")
    now = _change_now()
    out = {
        "id": old.get("id") or _change_new_id(),
        "title": title, "env": env_id, "purpose": purpose, "kind": kind,
        "components": components,
        "from_server_version": from_ver, "to_server_version": to_ver,
        "from_agent_revision": from_rev, "to_agent_revision": to_rev,
        "agent_scope_mode": scope_mode, "agent_scope_values": scope_values,
        "test_env": test_env, "linked_drill_id": linked,
        "change_content": content,
        "attached_changes": str(raw.get("attached_changes", old.get("attached_changes", "")) or "").strip(),
        "rollback_plan": rollback_plan,
        "rollback_evidence": str(raw.get("rollback_evidence", old.get("rollback_evidence", "")) or "").strip(),
        "rollback_note": str(raw.get("rollback_note", old.get("rollback_note", "")) or "").strip(),
        "operator": str(raw.get("operator", user or old.get("operator", "")) or "").strip(),
        "created_by": old.get("created_by") or user or "",
        "created_at": old.get("created_at") or now,
        "updated_at": now,
        "suite_version": old.get("suite_version") or CHANGE_SUITE_VERSION,
        "suite_hash": old.get("suite_hash") or CHANGE_SUITE_HASH,
        "status": old.get("status") or "draft",
        "pre_check": old.get("pre_check"),
        "post_check": old.get("post_check"),
        "rollback_check": old.get("rollback_check"),
        "baseline_run_id": old.get("baseline_run_id") or "",
        "execution_start": old.get("execution_start") or 0,
        "execution_end": old.get("execution_end") or 0,
        "rollback_at": old.get("rollback_at") or 0,
    }
    return out


def _change_reset_checks(change):
    change["pre_check"] = None
    change["post_check"] = None
    change["rollback_check"] = None
    change["baseline_run_id"] = ""
    change["execution_start"] = 0
    change["execution_end"] = 0
    change["rollback_at"] = 0
    change["status"] = "draft"
    return change


def _change_drill_validation(change):
    """验证关联的测试 / 回滚演练单是否覆盖同一个升级并已验证回滚。"""
    if not _change_need_drill(change):
        return {"required": False, "ok": True, "reason": "", "drill": None}
    did = str(change.get("linked_drill_id") or "").strip()
    if not did:
        return {"required": True, "ok": False,
                "reason": "大版本升级必须先关联一张已通过的测试 / 回滚演练单",
                "drill": None}
    with _CHANGE_LOCK:
        d = _change_find_locked(did)
        d = _change_copy(d) if d else None
    if not d:
        return {"required": True, "ok": False,
                "reason": "关联的测试 / 回滚演练单不存在", "drill": None}
    reasons = []
    if d.get("purpose") != "drill":
        reasons.append("关联记录不是测试 / 回滚演练单")
    if str(d.get("env") or "") != str(change.get("test_env") or ""):
        reasons.append("演练单环境与生产变更选择的测试环境不一致")
    if d.get("kind") != change.get("kind"):
        reasons.append("演练单的变更类型不一致")
    if set(d.get("components") or []) != set(change.get("components") or []):
        reasons.append("演练单的变更组件不一致")
    if _change_norm_version(d.get("from_server_version")) != _change_norm_version(change.get("from_server_version")):
        reasons.append("演练单的升级前 Server 版本不一致")
    if _change_norm_version(d.get("to_server_version")) != _change_norm_version(change.get("to_server_version")):
        reasons.append("演练单的目标 Server 版本不一致")
    if str(d.get("from_agent_revision") or "").strip() != str(change.get("from_agent_revision") or "").strip():
        reasons.append("演练单的升级前 Agent 版本不一致")
    if str(d.get("to_agent_revision") or "").strip() != str(change.get("to_agent_revision") or "").strip():
        reasons.append("演练单的目标 Agent 版本不一致")
    if d.get("suite_hash") and change.get("suite_hash") and d.get("suite_hash") != change.get("suite_hash"):
        reasons.append("演练单的检查套件版本不一致")
    post = d.get("post_check") or {}
    rollback = d.get("rollback_check") or {}
    if not post.get("pass"):
        reasons.append("演练单的后置检查未通过")
    if not rollback.get("pass"):
        reasons.append("演练单的回滚后检查未通过")
    if not str(d.get("rollback_evidence") or "").strip():
        reasons.append("演练单缺少回滚 / 恢复证据")
    target = change.get("to_server_version")
    if target and post.get("detected_version") and _change_norm_version(post.get("detected_version")) != _change_norm_version(target):
        reasons.append("演练单后置检查实际版本不是目标版本")
    source = change.get("from_server_version")
    if source and rollback.get("detected_version") and _change_norm_version(rollback.get("detected_version")) != _change_norm_version(source):
        reasons.append("演练单回滚后实际版本不是升级前版本")
    return {"required": True, "ok": not reasons, "reason": "；".join(reasons),
            "drill": {"id": d.get("id"), "title": d.get("title") or "",
                      "env": d.get("env") or "", "status": d.get("status") or "",
                      "post_pass": bool(post.get("pass")),
                      "rollback_pass": bool(rollback.get("pass")),
                      "rollback_evidence": bool(str(d.get("rollback_evidence") or "").strip())}}


def _change_detect_gate(env, fresh):
    try:
        if fresh:
            return _change_env_version(env), ""
        return _change_env_version_cached(env, ttl=10), ""
    except Exception as e:
        return "", str(e)[:240]


def _change_gate_info(change, fresh=False):
    env = _change_env_by_id(change.get("env"))
    active = _change_active_for(change.get("id"))
    pre = change.get("pre_check") or {}
    post = change.get("post_check") or {}
    rollback = change.get("rollback_check") or {}
    status = change.get("status") or "draft"
    now = _change_now()
    pre_finished = int(pre.get("finished_at") or 0)
    pre_stale = bool(pre_finished and now - pre_finished > CHANGE_PRECHECK_TTL)
    suite_ok = (change.get("suite_hash") or "") == CHANGE_SUITE_HASH
    env_version = {"configured": "", "detected": "", "adapter": "unknown",
                   "configured_adapter": "unknown", "match": False, "error": ""}
    test_version = {"set": bool(change.get("test_env")), "detected": "",
                    "expected": change.get("from_server_version") or "",
                    "match": False, "error": ""}
    if env:
        env_version["configured"] = str(env.get("version") or "")
        env_version["configured_adapter"] = _change_adapter_of(env.get("version"))
        v, err = _change_detect_gate(env, fresh)
        if err:
            env_version["error"] = err
        else:
            env_version["detected"] = v
            env_version["adapter"] = _change_adapter_of(v)
            env_version["match"] = (bool(v) and env_version["configured_adapter"] == env_version["adapter"])
    else:
        env_version["error"] = "环境不存在"
    te = _change_env_by_id(change.get("test_env")) if change.get("test_env") else None
    if te:
        tv, terr = _change_detect_gate(te, fresh)
        test_version["detected"] = tv
        if terr:
            test_version["error"] = terr
        else:
            expected = change.get("from_server_version") or ""
            test_version["match"] = (not expected or _change_norm_version(tv) == _change_norm_version(expected))
    elif change.get("test_env"):
        test_version["error"] = "测试环境不存在"
    drill = _change_drill_validation(change)
    reasons = []
    if not suite_ok:
        reasons.append("检查套件已更新，请新建变更单后再检查")
    if active:
        reasons.append("当前有环境检查正在运行")
    if not pre.get("pass"):
        reasons.append("前置检查未通过或尚未运行")
    if pre_stale:
        reasons.append("前置检查已超过 %d 分钟，需要重跑" % (CHANGE_PRECHECK_TTL // 60))
    if env_version.get("error"):
        reasons.append("无法读取当前环境版本：%s" % env_version["error"])
    elif change.get("from_server_version") and env_version.get("detected") and \
            _change_norm_version(env_version["detected"]) != _change_norm_version(change.get("from_server_version")):
        reasons.append("当前环境版本与变更单的升级前版本不一致")
    if env_version.get("detected") and not env_version.get("match"):
        reasons.append("环境管理中的版本配置与探测版本不一致，请更新配置")
    if change.get("purpose") == "production" and change.get("test_env"):
        if test_version.get("error"):
            reasons.append("无法读取测试环境版本：%s" % test_version["error"])
        elif not test_version.get("match"):
            reasons.append("测试环境版本与变更单的升级前版本不一致")
    if drill.get("required"):
        if not change.get("test_env"):
            reasons.append("大版本升级必须选择测试环境")
        if not drill.get("ok"):
            reasons.append(drill.get("reason") or "回滚演练未通过")
    can_pre = status in ("draft", "precheck_failed", "pre_checked") and not active
    can_start = (status == "pre_checked" and not active and bool(pre.get("pass"))
                 and not pre_stale and not reasons)
    can_end = status == "executing" and not active
    can_post = (status in ("executed", "postcheck_failed", "post_checked")
                and not active and bool(change.get("execution_end"))
                and bool(change.get("baseline_run_id")))
    can_close = (status == "post_checked" and not active and bool(post.get("pass"))
                 and change.get("purpose") != "drill")
    can_rollback = (status in ("executed", "postcheck_failed", "post_checked")
                    and not active and bool(change.get("execution_end")))
    can_rollback_check = (status == "rolled_back" and not active
                          and bool(change.get("baseline_run_id")))
    can_edit = status in ("draft", "precheck_failed", "pre_checked") and not active
    can_delete = can_edit
    return {
        "pre_pass": bool(pre.get("pass")),
        "post_pass": bool(post.get("pass")),
        "rollback_pass": bool(rollback.get("pass")),
        "pre_stale": pre_stale,
        "pre_finished_at": pre_finished,
        "pre_ttl_seconds": CHANGE_PRECHECK_TTL,
        "suite_ok": suite_ok,
        "active_run": active or "",
        "need_drill": bool(drill.get("required")),
        "drill": drill,
        "test_env_version": test_version,
        "env_version": env_version,
        "reasons": reasons,
        "can_pre": can_pre,
        "can_start": can_start,
        "can_end": can_end,
        "can_post": can_post,
        "can_close": can_close,
        "can_rollback": can_rollback,
        "can_rollback_check": can_rollback_check,
        "can_edit": can_edit,
        "can_delete": can_delete,
        "can_sync_env_version": bool(env_version.get("detected") and not env_version.get("match")),
    }


def _change_start_check(change_id, phase):
    phase = str(phase or "pre").strip().lower()
    if phase not in ("pre", "post", "rollback"):
        raise _ChangeError("检查阶段只能是 pre / post / rollback")
    with _CHANGE_LOCK:
        c = _change_find_locked(change_id)
        if not c:
            raise _ChangeError("变更单不存在", 404)
        if _change_active_for(c.get("id")):
            raise _ChangeError("该变更单已有检查正在运行", 409)
        status = c.get("status") or "draft"
        if phase == "pre":
            if status not in ("draft", "precheck_failed", "pre_checked"):
                raise _ChangeError("当前状态不允许运行前置检查", 409)
        elif phase == "post":
            if status not in ("executed", "postcheck_failed", "post_checked"):
                raise _ChangeError("当前状态不允许运行后置检查", 409)
            if not c.get("execution_end"):
                raise _ChangeError("尚未登记实施结束时间", 409)
            if not (c.get("baseline_run_id") or "").strip():
                raise _ChangeError("缺少锁定前置基线", 409)
        else:
            if status != "rolled_back":
                raise _ChangeError("当前状态不允许运行回滚后检查", 409)
            if not (c.get("baseline_run_id") or "").strip():
                raise _ChangeError("缺少锁定前置基线", 409)
            if c.get("purpose") == "drill" and not str(c.get("rollback_evidence") or "").strip():
                raise _ChangeError("演练单需要先在回滚操作中登记回滚 / 恢复证据", 400)
        if (c.get("suite_hash") or "") != CHANGE_SUITE_HASH:
            raise _ChangeError("检查套件已更新，请新建变更单", 409)
        env = _change_env_by_id(c.get("env"))
        if not env:
            raise _ChangeError("环境不存在", 400)
        rid = _change_new_run_id()
        run = {
            "id": rid, "change_id": c.get("id"), "phase": phase,
            "env_id": c.get("env"), "env_name": env.get("name") or c.get("env") or "",
            "suite_version": CHANGE_SUITE_VERSION,
            "suite_hash": CHANGE_SUITE_HASH,
            "expected_version": _change_expected_server(c, phase),
            "configured_version": str(env.get("version") or ""),
            "detected_version": "", "adapter": "unknown",
            "status": "running", "started_at": _change_now(),
            "finished_at": 0, "checks": [], "summary": None, "error": "",
        }
        _change_active_add(rid, c.get("id"))
        try:
            _change_run_save(run)
        except Exception:
            _change_active_remove(rid)
            raise
    threading.Thread(target=_change_check_worker,
                     args=(c.get("id"), rid, phase), daemon=True).start()
    return run


def _change_create(body, user):
    c = _change_build(body, None, user)
    c["status"] = "draft"
    with _CHANGE_LOCK:
        _CHANGE_STORE.setdefault("changes", []).append(c)
        _change_store_save_locked()
    return c


def _change_update(body, user):
    cid = str((body or {}).get("id") or "").strip()
    if not cid:
        raise _ChangeError("缺少变更单 ID")
    with _CHANGE_LOCK:
        old = _change_find_locked(cid)
        if not old:
            raise _ChangeError("变更单不存在", 404)
        if _change_active_for(cid):
            raise _ChangeError("检查运行中，不能修改变更单", 409)
        if (old.get("status") or "draft") not in ("draft", "precheck_failed", "pre_checked"):
            raise _ChangeError("已开始实施或已关闭的变更单不能修改", 409)
        old_copy = _change_copy(old)
    new = _change_build(body, old_copy, user)
    _change_reset_checks(new)
    with _CHANGE_LOCK:
        cur = _change_find_locked(cid)
        if not cur:
            raise _ChangeError("变更单不存在", 404)
        if _change_active_for(cid):
            raise _ChangeError("检查运行中，不能修改变更单", 409)
        if (cur.get("status") or "draft") not in ("draft", "precheck_failed", "pre_checked"):
            raise _ChangeError("已开始实施或已关闭的变更单不能修改", 409)
        idx = _CHANGE_STORE["changes"].index(cur)
        _CHANGE_STORE["changes"][idx] = new
        _change_store_save_locked()
    return new


def _change_delete(cid):
    with _CHANGE_LOCK:
        c = _change_find_locked(cid)
        if not c:
            raise _ChangeError("变更单不存在", 404)
        if _change_active_for(cid):
            raise _ChangeError("检查运行中，不能删除变更单", 409)
        if (c.get("status") or "draft") not in ("draft", "precheck_failed", "pre_checked"):
            raise _ChangeError("已开始实施的变更单不能删除", 409)
        _CHANGE_STORE["changes"] = [x for x in _CHANGE_STORE.get("changes") or []
                                     if x is not c]
        _change_store_save_locked()
    return True


def _change_execute_start(cid):
    change = _change_find(cid)
    if not change:
        raise _ChangeError("变更单不存在", 404)
    if (change.get("status") or "draft") != "pre_checked":
        raise _ChangeError("请先通过前置检查", 409)
    gates = _change_gate_info(change, fresh=True)
    if not gates.get("can_start"):
        reasons = list(gates.get("reasons") or [])
        if not reasons:
            reasons = ["当前不满足开始实施条件"]
        raise _ChangeError("还不能开始实施：" + "；".join(reasons[:8]), 409)
    pre = change.get("pre_check") or {}
    baseline = str(pre.get("run_id") or "").strip()
    if not baseline:
        raise _ChangeError("前置检查快照缺少 run_id", 409)
    with _CHANGE_LOCK:
        cur = _change_find_locked(cid)
        if not cur:
            raise _ChangeError("变更单不存在", 404)
        if _change_active_for(cid):
            raise _ChangeError("检查运行中，不能开始实施", 409)
        if (cur.get("status") or "draft") != "pre_checked":
            raise _ChangeError("状态已变化，不能开始实施", 409)
        cur["status"] = "executing"
        cur["execution_start"] = _change_now()
        cur["execution_end"] = 0
        cur["baseline_run_id"] = baseline
        cur["updated_at"] = _change_now()
        _change_store_save_locked()
    return _change_find(cid)


def _change_execute_end(cid):
    with _CHANGE_LOCK:
        c = _change_find_locked(cid)
        if not c:
            raise _ChangeError("变更单不存在", 404)
        if _change_active_for(cid):
            raise _ChangeError("检查运行中，不能结束实施", 409)
        if (c.get("status") or "draft") != "executing":
            raise _ChangeError("当前状态不是实施中", 409)
        c["status"] = "executed"
        c["execution_end"] = _change_now()
        c["updated_at"] = _change_now()
        _change_store_save_locked()
    return _change_find(cid)


def _change_rollback(body):
    cid = str((body or {}).get("id") or "").strip()
    with _CHANGE_LOCK:
        c = _change_find_locked(cid)
        if not c:
            raise _ChangeError("变更单不存在", 404)
        if _change_active_for(cid):
            raise _ChangeError("检查运行中，不能登记回滚", 409)
        if not c.get("execution_end"):
            raise _ChangeError("请先登记实施结束", 409)
        st = c.get("status") or "draft"
        if st not in ("executed", "postcheck_failed", "post_checked", "rolled_back"):
            raise _ChangeError("当前状态不能登记回滚", 409)
        if st == "rolled_back" and (c.get("rollback_check") or {}).get("pass"):
            raise _ChangeError("回滚后检查已通过，不能再次登记回滚", 409)
        ev = str((body or {}).get("evidence") or "").strip()
        note = str((body or {}).get("note") or "").strip()
        if c.get("purpose") == "drill" and not ev and not str(c.get("rollback_evidence") or "").strip():
            raise _ChangeError("请填写回滚 / 数据库恢复证据", 400)
        if ev:
            c["rollback_evidence"] = ev
        if note:
            c["rollback_note"] = note
        c["rollback_at"] = c.get("rollback_at") or _change_now()
        c["status"] = "rolled_back"
        c["updated_at"] = _change_now()
        _change_store_save_locked()
    return _change_find(cid)


def _change_close(cid):
    with _CHANGE_LOCK:
        c = _change_find_locked(cid)
        if not c:
            raise _ChangeError("变更单不存在", 404)
        if _change_active_for(cid):
            raise _ChangeError("检查运行中，不能关闭变更", 409)
        if c.get("purpose") == "drill":
            raise _ChangeError("演练单不使用关闭操作；请先登记回滚并运行回滚后检查", 409)
        if (c.get("status") or "draft") != "post_checked":
            raise _ChangeError("后置检查未通过或尚未完成，不能关闭", 409)
        if not (c.get("post_check") or {}).get("pass"):
            raise _ChangeError("后置检查未通过，不能关闭", 409)
        c["status"] = "closed"
        c["updated_at"] = _change_now()
        _change_store_save_locked()
    return _change_find(cid)


def _change_sync_env_version(cid):
    change = _change_find(cid)
    if not change:
        raise _ChangeError("变更单不存在", 404)
    env = _change_env_by_id(change.get("env"))
    if not env:
        raise _ChangeError("环境不存在", 400)
    try:
        detected = _change_env_version(env)
    except Exception as e:
        raise _ChangeError("无法读取当前平台版本：%s" % str(e)[:220], 502)
    adapter = _change_adapter_of(detected)
    if adapter not in ("v6", "v7"):
        raise _ChangeError("探测到的版本不属于 v6 / v7：%s" % detected, 400)
    env["version"] = adapter
    save_store(STORE)
    for name in ("_BIZ_CACHE", "_BIZ_V6"):
        try:
            d = globals().get(name)
            if isinstance(d, dict):
                d.pop(env.get("id"), None)
        except Exception:
            pass
    with _CHANGE_VERSION_CACHE_LOCK:
        _CHANGE_VERSION_CACHE.pop(str(env.get("id")), None)
    return {"env": env.get("id"), "env_version": adapter,
            "detected_version": detected}


def _change_compare(pre_run, post_run):
    if not isinstance(pre_run, dict) or not isinstance(post_run, dict):
        return []
    pre_checks = {c.get("id"): c for c in (pre_run.get("checks") or []) if c.get("id")}
    post_checks = {c.get("id"): c for c in (post_run.get("checks") or []) if c.get("id")}
    order = []
    for c in pre_run.get("checks") or []:
        if c.get("id") and c["id"] not in order:
            order.append(c["id"])
    for c in post_run.get("checks") or []:
        if c.get("id") and c["id"] not in order:
            order.append(c["id"])
    rank = {"na": 0, "ok": 0, "warn": 1, "manual": 2, "unknown": 2, "fail": 3}
    rows = []
    for cid in order:
        a = pre_checks.get(cid)
        b = post_checks.get(cid)
        pa = (a or {}).get("status") or None
        pb = (b or {}).get("status") or None
        if a is None and b is None:
            continue
        if a is None:
            verdict = "post_only"
        elif b is None:
            verdict = "missing"
        elif (b or {}).get("blocking") and pb in ("fail", "unknown", "manual"):
            verdict = "blocking"
        elif rank.get(str(pb), 2) > rank.get(str(pa), 2):
            verdict = "worse"
        elif rank.get(str(pb), 2) < rank.get(str(pa), 2):
            verdict = "better"
        else:
            verdict = "same"
        rows.append({
            "id": cid,
            "title": (b or a).get("title") or cid,
            "group": (b or a).get("group") or "",
            "pre_status": pa, "post_status": pb,
            "pre_detail": (a or {}).get("detail") or "",
            "post_detail": (b or {}).get("detail") or "",
            "pre_blocking": bool((a or {}).get("blocking")),
            "post_blocking": bool((b or {}).get("blocking")),
            "verdict": verdict,
            "pre_value": (a or {}).get("value"),
            "post_value": (b or {}).get("value"),
        })
    return rows


def _change_api_list(qs):
    env_filter = str((qs.get("env") or [""])[0] or "").strip()
    with _CHANGE_LOCK:
        changes = [_change_public(c) for c in _CHANGE_STORE.get("changes") or []]
        envs = [public_env(e) for e in STORE.get("envs") or []]
    if env_filter:
        changes = [c for c in changes if c.get("env") == env_filter]
    changes.sort(key=lambda c: c.get("created_at") or 0, reverse=True)
    return {"ok": True, "suite_version": CHANGE_SUITE_VERSION,
            "suite_hash": CHANGE_SUITE_HASH, "changes": changes,
            "environments": envs, "precheck_ttl": CHANGE_PRECHECK_TTL}


def _change_api_detail(cid):
    change = _change_find(cid)
    if not change:
        raise _ChangeError("变更单不存在", 404)
    pre = _change_run_load((change.get("pre_check") or {}).get("run_id"))
    post = _change_run_load((change.get("post_check") or {}).get("run_id"))
    rollback = _change_run_load((change.get("rollback_check") or {}).get("run_id"))
    compare = []
    if pre and post:
        compare = _change_compare(pre, post)
    rollback_compare = []
    if pre and rollback:
        rollback_compare = _change_compare(pre, rollback)
    gates = _change_gate_info(change)
    return {"ok": True, "change": _change_public(change),
            "runs": {"pre": pre, "post": post, "rollback": rollback},
            "compare": compare, "rollback_compare": rollback_compare,
            "gates": gates}


def _change_api_run(rid):
    run = _change_run_load(rid)
    if not run:
        raise _ChangeError("检查记录不存在", 404)
    return {"ok": True, "run": run, "running": run.get("status") == "running"}


def _change_api_env_info(eid):
    env = _change_env_by_id(eid)
    if not env:
        raise _ChangeError("环境不存在", 400)
    version = ""
    version_error = ""
    try:
        version = _change_env_version_cached(env, ttl=5)
    except Exception as e:
        version_error = str(e)[:240]
    agents = []
    agent_error = ""
    try:
        agents = _change_agent_rows(env)
    except Exception as e:
        agent_error = str(e)[:240]
    groups = Counter(a.get("group") or "" for a in agents if a.get("group"))
    states = Counter(str(a.get("state")) for a in agents)
    revisions = Counter(a.get("revision") or "-" for a in agents)
    parsed = _change_parse_version(version) if version else {}
    return {
        "ok": True, "env": public_env(env),
        "platform_version": version, "normalized": parsed.get("normalized") or "",
        "adapter": parsed.get("adapter") or "unknown",
        "configured_version": str(env.get("version") or ""),
        "configured_adapter": _change_adapter_of(env.get("version")),
        "version_error": version_error,
        "agent_error": agent_error,
        "agent_count": len(agents), "agent_states": dict(states),
        "agent_revisions": dict(revisions.most_common(12)),
        "agent_groups": [{"name": k, "count": v} for k, v in sorted(groups.items())],
    }


def _change_handle_get(handler, path, qs):
    if not (path == "/api/changes" or path.startswith("/api/changes/")):
        return False
    try:
        if path == "/api/changes":
            out = _change_api_list(qs)
        elif path == "/api/changes/detail":
            out = _change_api_detail(str((qs.get("id") or [""])[0] or ""))
        elif path == "/api/changes/run":
            out = _change_api_run(str((qs.get("id") or [""])[0] or ""))
        elif path == "/api/changes/env-info":
            out = _change_api_env_info(str((qs.get("env") or [""])[0] or ""))
        else:
            raise _ChangeError("接口不存在", 404)
        handler._send(200, json.dumps(out, ensure_ascii=False))
    except _ChangeError as e:
        handler._send(e.code, json.dumps({"error": str(e)}, ensure_ascii=False))
    except ApiError as e:
        handler._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
    except Exception as e:
        handler._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
    return True


def _change_handle_post(handler, path, body):
    if not (path == "/api/changes" or path.startswith("/api/changes/")):
        return False
    body = body if isinstance(body, dict) else {}
    user = handler._auth_user() or ""
    try:
        if path == "/api/changes/create":
            c = _change_create(body, user)
            out = {"ok": True, "change": _change_public(c)}
        elif path == "/api/changes/update":
            c = _change_update(body, user)
            out = {"ok": True, "change": _change_public(c)}
        elif path == "/api/changes/delete":
            _change_delete(str(body.get("id") or ""))
            out = {"ok": True}
        elif path == "/api/changes/check":
            run = _change_start_check(str(body.get("id") or ""),
                                      str(body.get("phase") or "pre"))
            out = {"ok": True, "run_id": run.get("id"), "run": run}
        elif path == "/api/changes/execute/start":
            out = {"ok": True, "change": _change_public(
                _change_execute_start(str(body.get("id") or "")))}
        elif path == "/api/changes/execute/end":
            out = {"ok": True, "change": _change_public(
                _change_execute_end(str(body.get("id") or "")))}
        elif path == "/api/changes/rollback":
            out = {"ok": True, "change": _change_public(
                _change_rollback(body))}
        elif path == "/api/changes/close":
            out = {"ok": True, "change": _change_public(
                _change_close(str(body.get("id") or "")))}
        elif path == "/api/changes/sync-env-version":
            out = _change_sync_env_version(str(body.get("id") or ""))
            out["ok"] = True
        else:
            raise _ChangeError("接口不存在", 404)
        handler._send(200, json.dumps(out, ensure_ascii=False))
    except _ChangeError as e:
        handler._send(e.code, json.dumps({"error": str(e)}, ensure_ascii=False))
    except ApiError as e:
        handler._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
    except Exception as e:
        handler._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
    return True


_change_store_load()


# ============================================================ 版本变更比对
# 只做两件事：记录升级前环境快照，升级后取第二次快照并比较差异。
# 不执行备份 / 升级 / 回滚，不要求测试环境、演练单或任何审批。
UPGRADE_COMPARE_FILE = os.path.join(DATA_DIR, "upgrade_compare.json")
_UPGRADE_COMPARE_LOCK = threading.RLock()
_UPGRADE_COMPARE_ACTIVE_LOCK = threading.Lock()
_UPGRADE_COMPARE_ACTIVE = set()
_UPGRADE_COMPARE_STORE = {"version": 1, "records": []}
_UPGRADE_RANK = {"na": 0, "ok": 0, "warn": 1, "manual": 2, "unknown": 2, "fail": 3}
_UPGRADE_DATA_LABELS = {
    "application": ("应用请求量", "请求"),
    "network": ("网络指标", "字节"),
    "l7": ("调用日志（L7）", "响应"),
    "distribution": ("分发流量", "包"),
}


def _upgrade_now():
    return int(time.time())


def _upgrade_id():
    return "cmp-" + uuid.uuid4().hex[:10]


def _upgrade_num(v):
    try:
        if v is None or v == "":
            return None
        return float(v)
    except Exception:
        return None


def _upgrade_store_load():
    global _UPGRADE_COMPARE_STORE
    raw = {}
    try:
        with open(UPGRADE_COMPARE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f) or {}
    except FileNotFoundError:
        raw = {}
    except Exception:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    records = []
    changed = False
    for r in raw.get("records") or []:
        if not isinstance(r, dict) or not r.get("id"):
            continue
        if r.get("status") == "collecting_before":
            r["status"] = "error"
            r["error"] = "快照进程中断或服务重启"
            changed = True
        elif r.get("status") == "collecting_after":
            r["status"] = "baseline_ready"
            r["after_error"] = "快照进程中断或服务重启"
            changed = True
        records.append(r)
    _UPGRADE_COMPARE_STORE = {"version": 1, "records": records}
    if changed:
        try:
            _upgrade_store_save()
        except Exception:
            pass


def _upgrade_store_save_locked():
    tmp = UPGRADE_COMPARE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_UPGRADE_COMPARE_STORE, f, ensure_ascii=False, indent=2)
    os.replace(tmp, UPGRADE_COMPARE_FILE)


def _upgrade_store_save():
    with _UPGRADE_COMPARE_LOCK:
        _upgrade_store_save_locked()


def _upgrade_find_locked(rid):
    for r in _UPGRADE_COMPARE_STORE.get("records") or []:
        if str(r.get("id")) == str(rid):
            return r
    return None


def _upgrade_find(rid):
    with _UPGRADE_COMPARE_LOCK:
        r = _upgrade_find_locked(rid)
        return _change_copy(r) if r else None


def _upgrade_active_add(rid):
    with _UPGRADE_COMPARE_ACTIVE_LOCK:
        _UPGRADE_COMPARE_ACTIVE.add(rid)


def _upgrade_active_remove(rid):
    with _UPGRADE_COMPARE_ACTIVE_LOCK:
        _UPGRADE_COMPARE_ACTIVE.discard(rid)


def _upgrade_is_active(rid):
    with _UPGRADE_COMPARE_ACTIVE_LOCK:
        return rid in _UPGRADE_COMPARE_ACTIVE


def _upgrade_checks(checks):
    return {str(c.get("id")): c for c in (checks or [])
            if isinstance(c, dict) and c.get("id")}


def _upgrade_snapshot(env):
    """读取环境当前状态，复用变更中心的 14 项检查采集数据。"""
    taken = _upgrade_now()
    detected = ""
    detect_error = ""
    try:
        detected = _change_env_version(env)
    except Exception as e:
        detect_error = str(e)[:300]
    adapter = _change_adapter_of(detected) if detected else _change_adapter_of(env.get("version"))
    eval_env = dict(env)
    if adapter in ("v6", "v7"):
        eval_env["version"] = adapter
    ver = detected or str(env.get("version") or "")
    change = {
        "id": "upgrade-compare",
        "env": env.get("id"),
        "purpose": "production",
        "kind": "server_patch",
        "components": ["server"],
        "from_server_version": ver,
        "to_server_version": ver,
        "from_agent_revision": "",
        "to_agent_revision": "",
        "agent_scope_mode": "all",
        "agent_scope_values": [],
        "suite_hash": CHANGE_SUITE_HASH,
        "execution_start": 0,
        "execution_end": 0,
    }
    checks, det2, derr2 = _change_evaluate(eval_env, change, "pre", None)
    if det2:
        detected = det2
    if derr2 and not detect_error:
        detect_error = derr2
    parsed = _change_parse_version(detected) if detected else {}
    adapter = parsed.get("adapter") or adapter
    cm = _upgrade_checks(checks)
    try:
        agent_rows = _change_agent_rows(eval_env)
        agent_error = ""
    except Exception as e:
        agent_rows = []
        agent_error = str(e)[:240]
    compact_checks = []
    for c in checks or []:
        if not isinstance(c, dict):
            continue
        compact_checks.append({
            "id": c.get("id"), "title": c.get("title") or c.get("id"),
            "group": c.get("group") or "", "status": c.get("status") or "unknown",
            "blocking": bool(c.get("blocking")), "detail": str(c.get("detail") or "")[:600],
        })
    control_c = cm.get("control") or {}
    control_ev = control_c.get("evidence") or {}
    control_objs = control_ev.get("objects") or {}
    control = {
        "status": control_c.get("status") or "",
        "controllers": control_objs.get("controllers") or {},
        "analyzers": control_objs.get("analyzers") or {},
    }
    resources_c = cm.get("resources") or {}
    resources_ev = resources_c.get("evidence") or {}
    objects = resources_ev.get("objects") if isinstance(resources_ev.get("objects"), dict) else {}
    data = {}
    for cid in ("application", "network", "l7", "distribution"):
        c = cm.get(cid) or {}
        ev = c.get("evidence") or {}
        data[cid] = {
            "status": c.get("status") or "",
            "detail": str(c.get("detail") or "")[:300],
            "total": _upgrade_num(ev.get("total")),
            "latest_age": ev.get("latest_age"),
            "points": ev.get("points"),
            "policies": ev.get("policies"),
            "window": ev.get("window") or {},
        }
    monitor_c = cm.get("monitor") or {}
    monitor_ev = monitor_c.get("evidence") or {}
    monitor = {"status": monitor_c.get("status") or "",
               "server": monitor_ev.get("server") or {},
               "agent": monitor_ev.get("agent") or {}}
    errors_c = cm.get("errors") or {}
    errors_ev = errors_c.get("evidence") or {}
    errors = {"status": errors_c.get("status") or "",
              "items": errors_ev.get("items") or [],
              "query_errors": errors_ev.get("errors") or []}
    cap_c = cm.get("capacity") or {}
    cap_ev = cap_c.get("evidence") or {}
    disks = [d for d in (cap_ev.get("disks") or []) if isinstance(d, dict)]
    loads = [l for l in (cap_ev.get("loads") or []) if isinstance(l, dict)]
    capacity = {
        "status": cap_c.get("status") or "",
        "disk_max_pct": max((_upgrade_num(x.get("pct")) or 0 for x in disks), default=None),
        "load_max_ratio": max((_upgrade_num(x.get("ratio")) or 0 for x in loads), default=None),
        "errors": cap_ev.get("errors") or [],
    }
    lic_c = cm.get("license") or {}
    lic_ev = lic_c.get("evidence") or {}
    license_info = {
        "status": lic_c.get("status") or "",
        "available": bool(lic_ev.get("available")),
        "expired": bool(lic_ev.get("expired")),
        "failed": lic_ev.get("failed") or [],
        "errors": lic_ev.get("errors") or [],
    }
    states = Counter(str(a.get("state")) for a in agent_rows)
    revisions = Counter(str(a.get("revision") or "-") for a in agent_rows)
    return {
        "taken_at": taken,
        "platform_version": detected,
        "adapter": adapter,
        "configured_version": str(env.get("version") or ""),
        "detect_error": detect_error,
        "suite_version": CHANGE_SUITE_VERSION,
        "checks": compact_checks,
        "control": control,
        "agents": {
            "rows": agent_rows, "states": dict(states),
            "revisions": dict(revisions), "error": agent_error,
        },
        "resources": {"objects": objects},
        "data": data,
        "monitor": monitor,
        "errors": errors,
        "capacity": capacity,
        "license": license_info,
    }


def _upgrade_fmt_int(v):
    if v is None:
        return "—"
    try:
        return "{:,.0f}".format(float(v))
    except Exception:
        return str(v)


def _upgrade_fmt_bytes(v):
    if v is None:
        return "—"
    try:
        n = float(v)
    except Exception:
        return str(v)
    units = ["B", "KB", "MB", "GB", "TB"]
    i = 0
    while abs(n) >= 1024 and i < len(units) - 1:
        n /= 1024.0
        i += 1
    return ("%.2f %s" % (n, units[i])) if i else ("%.0f %s" % (n, units[i]))


def _upgrade_data_value(key, v):
    if v is None:
        return "—"
    if key == "network":
        return _upgrade_fmt_bytes(v)
    return _upgrade_fmt_int(v)


def _upgrade_data_row(res, key, before, after):
    label, unit = _UPGRADE_DATA_LABELS.get(key, (key, ""))
    b = before.get(key) or {}
    a = after.get(key) or {}
    bt = b.get("total")
    at = a.get("total")
    bstatus = b.get("status") or ""
    astatus = a.get("status") or ""
    issues = []
    notes = []
    level = "ok"
    if bt is None and at is None:
        notes.append("前后均未取到数据")
        level = "info"
    elif bt is not None and bt > 0:
        if at is None or at <= 0:
            issues.append("升级后没有数据")
            level = "bad"
        else:
            ratio = at / bt
            if ratio < 0.5:
                issues.append("数据量为基线的 %.0f%%" % (ratio * 100))
                level = "warn"
            elif ratio > 2:
                notes.append("数据量为基线的 %.0f%%" % (ratio * 100))
            else:
                notes.append("数据量为基线的 %.0f%%" % (ratio * 100))
        # 最新数据时间
        bage = b.get("latest_age")
        aage = a.get("latest_age")
        if bage is not None and aage is not None and bage <= 300 and aage > 300:
            issues.append("最新数据超过 300 秒未更新")
            level = "bad"
        elif bage is None and aage is not None and aage > 300:
            issues.append("最新数据超过 300 秒未更新")
            level = "warn"
    elif bt is not None and bt == 0 and at is not None and at > 0:
        notes.append("升级后开始有数据")
    if astatus in ("fail", "unknown") and bstatus not in ("fail", "unknown"):
        if not issues:
            issues.append("升级后检查状态为 %s" % astatus)
            level = "bad"
    elif astatus == "warn" and bstatus == "ok":
        if not issues:
            issues.append("升级后检查出现提醒")
            level = "warn"
    bval = _upgrade_fmt_int(bt) if key != "network" else _upgrade_fmt_bytes(bt)
    aval = _upgrade_fmt_int(at) if key != "network" else _upgrade_fmt_bytes(at)
    if bt is None and at is None:
        bval = aval = "—"
    detail = "；".join(issues + notes)
    _upgrade_row(res, "数据", label, bval, aval, level, detail)
    if issues:
        res["issues"].append({
            "level": level if level in ("warn", "bad") else "warn",
            "category": "数据", "title": label, "detail": "；".join(issues),
            "before": bval, "after": aval,
        })


def _upgrade_row(res, category, name, before, after, level="ok", detail=""):
    res["rows"].append({
        "category": category, "name": name, "before": before or "—",
        "after": after or "—", "level": level or "ok", "detail": detail or "",
    })


def _upgrade_issue(res, level, category, title, detail="", before="", after=""):
    res["issues"].append({
        "level": level if level in ("bad", "warn", "info") else "warn",
        "category": category, "title": title, "detail": detail or "",
        "before": before if before is not None else "",
        "after": after if after is not None else "",
    })


def _upgrade_status_rank(st):
    return _UPGRADE_RANK.get(str(st or "unknown"), 2)


def _upgrade_status_cn(st):
    return {"ok": "正常", "warn": "提醒", "fail": "异常",
            "unknown": "无法检查", "manual": "人工确认", "na": "不适用"}.get(
                str(st or ""), st or "—")


def _upgrade_agent_brief(rows):
    states = {"running": 0, "lost": 0, "pending": 0, "other": 0}
    for r in rows or []:
        s = r.get("state")
        if s == 1:
            states["running"] += 1
        elif s == 0:
            states["lost"] += 1
        elif s == 3:
            states["pending"] += 1
        else:
            states["other"] += 1
    return states


def _upgrade_rev_brief(revisions):
    if not isinstance(revisions, dict):
        return "—"
    items = sorted(revisions.items(), key=lambda kv: (-(kv[1] or 0), str(kv[0])))
    if not items:
        return "—"
    return "、".join("%s(%d)" % (k or "-", v) for k, v in items[:6]) + (
        " 等" if len(items) > 6 else "")


def _upgrade_compare(before, after):
    res = {"issues": [], "rows": [], "check_rows": [], "baseline_issue_count": 0,
           "baseline_warn_count": 0, "baseline_issue_titles": []}
    if not isinstance(before, dict) or not isinstance(after, dict):
        return res
    bmap = _upgrade_checks(before.get("checks") or [])
    amap = _upgrade_checks(after.get("checks") or [])

    # 基线本身已有多少问题（只提示，不计入升级回归）
    for cid, c in bmap.items():
        st = c.get("status")
        if st in ("fail", "unknown"):
            res["baseline_issue_count"] += 1
            res["baseline_issue_titles"].append(c.get("title") or cid)
        elif st == "warn":
            res["baseline_warn_count"] += 1

    # 几个通用的功能/容量/授权检查：只对状态变差报警
    for cid in ("auth", "version", "control", "continuity", "capacity", "license"):
        b = bmap.get(cid) or {}
        a = amap.get(cid) or {}
        bs, as_ = b.get("status") or "", a.get("status") or ""
        if _upgrade_status_rank(as_) > _upgrade_status_rank(bs):
            lvl = "bad" if as_ in ("fail", "unknown") else "warn"
            _upgrade_issue(res, lvl, "功能",
                           (a.get("title") or b.get("title") or cid) + "检查",
                           "状态由 %s 变为 %s。%s" % (
                               bs or "未运行", as_ or "未运行", a.get("detail") or ""),
                           bs, as_)

    # 平台版本
    bver = before.get("platform_version") or ""
    aver = after.get("platform_version") or ""
    if bver and aver and bver != aver:
        _upgrade_row(res, "版本", "平台版本", bver, aver, "info", "版本已变化")
    elif aver or bver:
        _upgrade_row(res, "版本", "平台版本", bver, aver, "ok", "版本未变化")
    else:
        _upgrade_row(res, "版本", "平台版本", "—", "—", "warn", "前后均未取到平台版本")
    if after.get("detect_error") and not after.get("platform_version"):
        _upgrade_issue(res, "bad", "版本", "平台版本探测失败",
                       after.get("detect_error") or "", bver, aver)
    b_adapt = before.get("adapter") or "unknown"
    a_adapt = after.get("adapter") or "unknown"
    b_cfg = _change_adapter_of(before.get("configured_version"))
    a_cfg = _change_adapter_of(after.get("configured_version"))
    if (b_cfg == b_adapt) and a_adapt in ("v6", "v7") and a_cfg != a_adapt:
        _upgrade_issue(res, "warn", "版本", "环境版本配置未更新",
                       "环境管理配置为 %s，实际探测为 %s；其他页面可能仍按 %s 调用 DeepFlow API，请在系统设置 → 环境管理更新版本。" % (
                           after.get("configured_version") or "空", a_adapt, a_cfg or "未知"),
                       before.get("configured_version") or "空",
                       after.get("configured_version") or "空")

    # 认证 / 控制面
    bctl = before.get("control") or {}
    actl = after.get("control") or {}
    bbc = (bctl.get("controllers") or {}).get("count")
    bac = (bctl.get("analyzers") or {}).get("count")
    abc = (actl.get("controllers") or {}).get("count")
    aac = (actl.get("analyzers") or {}).get("count")
    if bbc is not None and abc is not None and abc < bbc:
        _upgrade_issue(res, "bad", "功能", "控制器数量减少",
                       "控制器 %s → %s" % (bbc, abc), bbc, abc)
    if bac is not None and aac is not None and aac < bac:
        _upgrade_issue(res, "bad", "功能", "数据节点数量减少",
                       "数据节点 %s → %s" % (bac, aac), bac, aac)
    auth_b = (bmap.get("auth") or {}).get("status") or "—"
    auth_a = (amap.get("auth") or {}).get("status") or "—"
    _upgrade_row(res, "功能", "认证 / 控制器 / 数据节点",
                 "认证 %s；控制器 %s；数据节点 %s" % (
                     _upgrade_status_cn(auth_b), _upgrade_fmt_int(bbc), _upgrade_fmt_int(bac)),
                 "认证 %s；控制器 %s；数据节点 %s" % (
                     _upgrade_status_cn(auth_a), _upgrade_fmt_int(abc), _upgrade_fmt_int(aac)),
                 "bad" if (auth_a == "fail" or
                           (bbc is not None and abc is not None and abc < bbc) or
                           (bac is not None and aac is not None and aac < bac))
                 else ("warn" if auth_a in ("warn", "unknown") else "ok"))

    # 采集器
    ba = before.get("agents") or {}
    aa = after.get("agents") or {}
    brows = [x for x in (ba.get("rows") or []) if isinstance(x, dict)]
    arows = [x for x in (aa.get("rows") or []) if isinstance(x, dict)]
    bnames = {x.get("name"): x for x in brows if x.get("name")}
    anames = {x.get("name"): x for x in arows if x.get("name")}
    bbrief = _upgrade_agent_brief(brows)
    abrief = _upgrade_agent_brief(arows)
    agent_issue = False
    if aa.get("error") and not ba.get("error"):
        _upgrade_issue(res, "bad", "采集器", "采集器接口失败", aa.get("error"), "", "")
        agent_issue = True
    missing = sorted(set(bnames) - set(anames))
    if missing:
        _upgrade_issue(res, "bad", "采集器", "采集器缺失 %d 个" % len(missing),
                       "、".join(missing[:10]), "有", "无")
        agent_issue = True
    degraded = []
    for name, br in bnames.items():
        ar = anames.get(name)
        if not ar:
            continue
        if br.get("state") == 1 and ar.get("state") != 1:
            degraded.append("%s（%s→%s）" % (
                name, br.get("state"), ar.get("state")))
    if degraded:
        _upgrade_issue(res, "bad", "采集器", "运行中采集器状态变差 %d 个" % len(degraded),
                       "、".join(degraded[:10]), "运行", "非运行")
        agent_issue = True
    b_rev = _upgrade_rev_brief(ba.get("revisions") or {})
    a_rev = _upgrade_rev_brief(aa.get("revisions") or {})
    _upgrade_row(res, "采集器", "采集器",
                 "运行 %s / 失联 %s / 未注册 %s（共 %d）" % (
                     bbrief["running"], bbrief["lost"], bbrief["pending"], len(brows)),
                 "运行 %s / 失联 %s / 未注册 %s（共 %d）" % (
                     abrief["running"], abrief["lost"], abrief["pending"], len(arows)),
                 "bad" if agent_issue else ("info" if b_rev != a_rev else "ok"),
                 "运行中的采集器按名称对比")
    _upgrade_row(res, "采集器", "Agent 版本分布", b_rev, a_rev,
                 "info" if b_rev != a_rev else "ok", "版本变化属于预期差异")

    # 资源对象（采集器由上面的采集器检查单独负责）
    bres = ((before.get("resources") or {}).get("objects") or {})
    ares = ((after.get("resources") or {}).get("objects") or {})
    keys = [k for k in ("clusters", "domains", "npb_policies", "npb_tunnels") if k in bres or k in ares]
    bcounts = []
    acounts = []
    missing_objs = 0
    for k in keys:
        bo = bres.get(k) or {}
        ao = ares.get(k) or {}
        label = bo.get("label") or ao.get("label") or k
        bc = bo.get("count")
        ac = ao.get("count")
        if bc is not None or ac is not None:
            bcounts.append("%s %s" % (label, _upgrade_fmt_int(bc)))
            acounts.append("%s %s" % (label, _upgrade_fmt_int(ac)))
        b_ids = set(str(x) for x in (bo.get("ids") or []))
        a_ids = set(str(x) for x in (ao.get("ids") or []))
        gone = sorted(b_ids - a_ids)
        added = sorted(a_ids - b_ids)
        if gone:
            names = bo.get("names") or ao.get("names") or {}
            missing_objs += len(gone)
            _upgrade_issue(res, "bad", "资源", "%s减少 %d 个" % (label, len(gone)),
                           "、".join(str(names.get(x) or x) for x in gone[:10]),
                           _upgrade_fmt_int(bc), _upgrade_fmt_int(ac))
        if added:
            names = ao.get("names") or bo.get("names") or {}
            _upgrade_issue(res, "info", "资源", "%s新增 %d 个" % (label, len(added)),
                           "、".join(str(names.get(x) or x) for x in added[:10]),
                           _upgrade_fmt_int(bc), _upgrade_fmt_int(ac))
    res_status = (amap.get("resources") or {}).get("status") or ""
    res_bstatus = (bmap.get("resources") or {}).get("status") or ""
    if res_status in ("fail", "unknown") and res_bstatus not in ("fail", "unknown"):
        _upgrade_issue(res, "bad", "资源", "升级后资源清单接口不可用",
                       (amap.get("resources") or {}).get("detail") or "",
                       res_bstatus, res_status)
    _upgrade_row(res, "资源", "资源对象",
                 "；".join(bcounts) or "—", "；".join(acounts) or "—",
                 "bad" if missing_objs else ("warn" if res_status in ("fail", "unknown") else "ok"),
                 ("资源对象缺失 %d 个" % missing_objs) if missing_objs else "按对象 ID 对比")

    # 数据链路
    for key in ("application", "network", "l7", "distribution"):
        _upgrade_data_row(res, key, before.get("data") or {}, after.get("data") or {})

    # 异常指标
    berr = before.get("errors") or {}
    aerr = after.get("errors") or {}
    bitems = {str(x.get("name")): x for x in (berr.get("items") or []) if isinstance(x, dict)}
    aitems = {str(x.get("name")): x for x in (aerr.get("items") or []) if isinstance(x, dict)}
    new_errors = []
    for name, x in aitems.items():
        if not x.get("nonzero"):
            continue
        old = bitems.get(name)
        if not old or not old.get("nonzero"):
            new_errors.append(x)
    b_nz = sum(1 for x in bitems.values() if x.get("nonzero"))
    a_nz = sum(1 for x in aitems.values() if x.get("nonzero"))
    err_level = "ok"
    for x in new_errors:
        lvl = "bad" if x.get("group") == "server" else "warn"
        err_level = "bad" if lvl == "bad" else ("warn" if err_level != "bad" else err_level)
        _upgrade_issue(res, lvl, "告警", "新增异常指标" if lvl == "bad" else "新增 Agent 侧异常指标",
                       str(x.get("name") or "") + " = " + str(x.get("value") or ""),
                       "0", x.get("value"))
    if aerr.get("query_errors") and not berr.get("query_errors"):
        err_level = "warn" if err_level == "ok" else err_level
        _upgrade_issue(res, "warn", "告警", "异常指标查询有失败",
                       "%d 项未取到" % len(aerr.get("query_errors") or []), "", "")
    _upgrade_row(res, "告警", "非零异常指标", "%d 项" % b_nz, "%d 项" % a_nz,
                 err_level, "新增 %d 项" % len(new_errors) if new_errors else "未新增非零项")

    # 自身监控
    bmon = before.get("monitor") or {}
    amon = after.get("monitor") or {}
    bage = (bmon.get("agent") or {}).get("latest_age")
    aage = (amon.get("agent") or {}).get("latest_age")
    bserver = (bmon.get("server") or {}).get("latest_age")
    aserver = (amon.get("server") or {}).get("latest_age")
    mon_bad = False
    if bage is not None and bage <= 300 and (aage is None or aage > 300):
        _upgrade_issue(res, "bad", "自身监控", "采集器监控数据中断",
                       "最新数据 %s 秒前 → %s" % (bage, aage if aage is not None else "无"),
                       bage, aage)
        mon_bad = True
    elif aage is not None and aage > 300 and bage is None:
        _upgrade_issue(res, "warn", "自身监控", "采集器监控数据超过 300 秒",
                       "最新数据 %s 秒前" % aage, bage, aage)
        mon_bad = True
    if bserver is not None and bserver <= 300 and (aserver is None or aserver > 300):
        _upgrade_issue(res, "warn", "自身监控", "Server 监控数据不可用",
                       "最新数据 %s 秒前 → %s" % (bserver, aserver if aserver is not None else "无"),
                       bserver, aserver)
    _upgrade_row(res, "自身监控", "Server / Agent 最新数据",
                 "Server %s 秒前 / Agent %s 秒前" % (
                     _upgrade_fmt_int(bserver) if bserver is not None else "无",
                     _upgrade_fmt_int(bage) if bage is not None else "无"),
                 "Server %s 秒前 / Agent %s 秒前" % (
                     _upgrade_fmt_int(aserver) if aserver is not None else "无",
                     _upgrade_fmt_int(aage) if aage is not None else "无"),
                 "bad" if mon_bad else "ok")

    # 容量（状态变化已经由通用检查报警，这里给出数值）
    bcap = before.get("capacity") or {}
    acap = after.get("capacity") or {}
    _upgrade_row(res, "容量", "Server 磁盘 / load",
                 "磁盘 %s%% / load %s" % (
                     ("%.1f" % bcap.get("disk_max_pct")) if bcap.get("disk_max_pct") is not None else "—",
                     ("%.2f" % bcap.get("load_max_ratio")) if bcap.get("load_max_ratio") is not None else "—"),
                 "磁盘 %s%% / load %s" % (
                     ("%.1f" % acap.get("disk_max_pct")) if acap.get("disk_max_pct") is not None else "—",
                     ("%.2f" % acap.get("load_max_ratio")) if acap.get("load_max_ratio") is not None else "—"),
                 "ok", "数值越大越接近风险阈值")

    # License
    blic = before.get("license") or {}
    alic = after.get("license") or {}
    def lic_text(x):
        if not x.get("available"):
            return "未获取本地 License"
        if x.get("expired"):
            return "已过期"
        if x.get("failed"):
            return "能力未通过 %d 项" % len(x.get("failed") or [])
        return "有效"
    _upgrade_row(res, "授权", "License", lic_text(blic), lic_text(alic),
                 "bad" if alic.get("available") and (alic.get("expired") or alic.get("failed")) and
                 not blic.get("expired") and not blic.get("failed") else "ok")

    # 检查项状态表（页面可折叠）
    for cid in [c.get("id") for c in (before.get("checks") or [])]:
        b = bmap.get(cid) or {}
        a = amap.get(cid) or {}
        res["check_rows"].append({
            "id": cid, "title": a.get("title") or b.get("title") or cid,
            "before": b.get("status") or "", "after": a.get("status") or "",
            "level": "bad" if _upgrade_status_rank(a.get("status")) > _upgrade_status_rank(b.get("status"))
                     and a.get("status") in ("fail", "unknown") else
                     ("warn" if _upgrade_status_rank(a.get("status")) > _upgrade_status_rank(b.get("status")) else "ok"),
        })

    bad = sum(1 for x in res["issues"] if x.get("level") == "bad")
    warn = sum(1 for x in res["issues"] if x.get("level") == "warn")
    if bad:
        res["verdict"] = "bad"
        res["verdict_text"] = "发现 %d 项升级后新异常" % bad
    elif warn:
        res["verdict"] = "warn"
        res["verdict_text"] = "发现 %d 项需关注的变化" % warn
    else:
        res["verdict"] = "ok"
        res["verdict_text"] = "未发现升级后新异常或数据缺失"
    res["compared_at"] = _upgrade_now()
    res["window_minutes"] = CHANGE_WINDOW_MIN
    res["bad_count"] = bad
    res["warn_count"] = warn
    return res


def _upgrade_worker(rid, stage):
    try:
        rec = _upgrade_find(rid)
        if not rec:
            raise _ChangeError("对比记录不存在")
        env = _change_env_by_id(rec.get("env"))
        if not env:
            raise _ChangeError("环境不存在")
        snap = _upgrade_snapshot(env)
        with _UPGRADE_COMPARE_LOCK:
            cur = _upgrade_find_locked(rid)
            if not cur:
                return
            if stage == "before":
                cur["before"] = snap
                cur["status"] = "baseline_ready"
                cur["error"] = ""
            else:
                cur["after"] = snap
                cur["after_error"] = ""
                cur["result"] = _upgrade_compare(cur.get("before") or {}, snap)
                cur["status"] = "done"
            cur["updated_at"] = _upgrade_now()
            _upgrade_store_save_locked()
    except Exception as e:
        with _UPGRADE_COMPARE_LOCK:
            cur = _upgrade_find_locked(rid)
            if cur:
                if stage == "before":
                    cur["status"] = "error"
                    cur["error"] = str(e)[:500]
                else:
                    cur["status"] = "baseline_ready"
                    cur["after_error"] = str(e)[:500]
                cur["updated_at"] = _upgrade_now()
                _upgrade_store_save_locked()
    finally:
        _upgrade_active_remove(rid)


def _upgrade_start_before(env_id, user):
    env = _change_env_by_id(env_id)
    if not env:
        raise _ChangeError("环境不存在", 400)
    rid = _upgrade_id()
    now = _upgrade_now()
    rec = {
        "id": rid, "env": env.get("id"), "env_name": env.get("name") or env.get("id") or "",
        "created_at": now, "updated_at": now, "created_by": user or "",
        "status": "collecting_before", "before": None, "after": None,
        "result": None, "error": "", "after_error": "",
    }
    with _UPGRADE_COMPARE_LOCK:
        _UPGRADE_COMPARE_STORE.setdefault("records", []).append(rec)
        _upgrade_store_save_locked()
    _upgrade_active_add(rid)
    threading.Thread(target=_upgrade_worker, args=(rid, "before"), daemon=True).start()
    return _upgrade_find(rid)


def _upgrade_start_after(rid):
    with _UPGRADE_COMPARE_LOCK:
        rec = _upgrade_find_locked(rid)
        if not rec:
            raise _ChangeError("对比记录不存在", 404)
        if _upgrade_is_active(rid):
            raise _ChangeError("对比正在运行", 409)
        if rec.get("status") != "baseline_ready" or not rec.get("before"):
            raise _ChangeError("还没有可用的升级前基线", 409)
        rec["status"] = "collecting_after"
        rec["after_error"] = ""
        rec["updated_at"] = _upgrade_now()
        _upgrade_store_save_locked()
    _upgrade_active_add(rid)
    threading.Thread(target=_upgrade_worker, args=(rid, "after"), daemon=True).start()
    return _upgrade_find(rid)


def _upgrade_record_summary(r):
    before = r.get("before") or {}
    after = r.get("after") or {}
    result = r.get("result") or {}
    return {
        "id": r.get("id"), "env": r.get("env") or "",
        "env_name": r.get("env_name") or _change_env_name(r.get("env")),
        "created_at": r.get("created_at") or 0, "updated_at": r.get("updated_at") or 0,
        "created_by": r.get("created_by") or "",
        "status": r.get("status") or "",
        "before_at": before.get("taken_at") or 0,
        "after_at": after.get("taken_at") or 0,
        "before_version": before.get("platform_version") or "",
        "after_version": after.get("platform_version") or "",
        "verdict": result.get("verdict") or "",
        "verdict_text": result.get("verdict_text") or "",
        "error": r.get("error") or "", "after_error": r.get("after_error") or "",
    }


def _upgrade_api_list(qs):
    ef = str((qs.get("env") or [""])[0] or "").strip()
    with _UPGRADE_COMPARE_LOCK:
        recs = [_upgrade_record_summary(r) for r in _UPGRADE_COMPARE_STORE.get("records") or []]
        envs = [public_env(e) for e in STORE.get("envs") or []]
    if ef:
        recs = [r for r in recs if r.get("env") == ef]
    recs.sort(key=lambda r: r.get("created_at") or 0, reverse=True)
    return {"ok": True, "records": recs[:100], "environments": envs,
            "window_minutes": CHANGE_WINDOW_MIN}


def _upgrade_api_detail(rid):
    with _UPGRADE_COMPARE_LOCK:
        rec = _upgrade_find_locked(rid)
        rec = _change_copy(rec) if rec else None
    if not rec:
        raise _ChangeError("对比记录不存在", 404)
    return {"ok": True, "record": rec, "summary": _upgrade_record_summary(rec)}


def _upgrade_handle_get(handler, path, qs):
    if not (path == "/api/upgrade-compare" or path.startswith("/api/upgrade-compare/")):
        return False
    try:
        if path == "/api/upgrade-compare":
            out = _upgrade_api_list(qs)
        elif path == "/api/upgrade-compare/detail":
            out = _upgrade_api_detail(str((qs.get("id") or [""])[0] or ""))
        else:
            raise _ChangeError("接口不存在", 404)
        handler._send(200, json.dumps(out, ensure_ascii=False))
    except _ChangeError as e:
        handler._send(e.code, json.dumps({"error": str(e)}, ensure_ascii=False))
    except ApiError as e:
        handler._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
    except Exception as e:
        handler._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
    return True


def _upgrade_handle_post(handler, path, body):
    if not (path == "/api/upgrade-compare" or path.startswith("/api/upgrade-compare/")):
        return False
    body = body if isinstance(body, dict) else {}
    user = handler._auth_user() or ""
    try:
        if path == "/api/upgrade-compare/before":
            env_id = str(body.get("env") or "").strip()
            if not env_id:
                raise _ChangeError("请选择环境", 400)
            rec = _upgrade_start_before(env_id, user)
            out = {"ok": True, "id": rec.get("id"), "record": rec}
        elif path == "/api/upgrade-compare/after":
            rid = str(body.get("id") or "").strip()
            if not rid:
                raise _ChangeError("缺少对比记录 ID", 400)
            rec = _upgrade_start_after(rid)
            out = {"ok": True, "id": rec.get("id"), "record": rec}
        else:
            raise _ChangeError("接口不存在", 404)
        handler._send(200, json.dumps(out, ensure_ascii=False))
    except _ChangeError as e:
        handler._send(e.code, json.dumps({"error": str(e)}, ensure_ascii=False))
    except ApiError as e:
        handler._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
    except Exception as e:
        handler._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
    return True


_upgrade_store_load()



# ---------------------------------------------------- 登录 / 会话
AUTH_COOKIE = "df_session"
_AUTH_SESSIONS = {}
_AUTH_LOCK = threading.Lock()
_AUTH_TTL = 7 * 24 * 3600
# 首页「当前访问人数」展示口径（0.212 起）：最近 5 分钟内活跃的访客数，按浏览器匿名 Cookie
# df_visitor 去重（包含未登录浏览产品介绍页的访客）。只保存随机访客 ID 与最近活跃时间（内存），
# 不关联账号 / IP，服务重启后重新计起。登录会话数仍保留在 online 字段，供兼容 / 排查。
VISITOR_COOKIE = "df_visitor"
_VISITOR_TTL = 365 * 24 * 3600
_VISITOR_RE = re.compile(r"^[0-9a-f]{32}$")
_VISITORS = {}
_VISITOR_LOCK = threading.Lock()
_ONLINE_WINDOW = 5 * 60
AUTH_SESSION_FILE = os.path.join(DATA_DIR, "sessions.json")


def _auth_sessions_load():
    try:
        with open(AUTH_SESSION_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            now = time.time()
            for k, v in d.items():
                if isinstance(v, dict) and v.get("exp", 0) > now:
                    # 活跃时间只保留在进程内，重启后从下一次请求重新计起
                    v["seen"] = 0
                    _AUTH_SESSIONS[k] = v
    except Exception:
        pass


def _auth_sessions_save():
    try:
        tmp = AUTH_SESSION_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_AUTH_SESSIONS, f)
        os.replace(tmp, AUTH_SESSION_FILE)
    except Exception:
        pass


_auth_sessions_load()


def _auth_cfg():
    a = SETTINGS.get("auth")
    if not isinstance(a, dict) or not a.get("username") or not a.get("password"):
        a = {"username": "admin", "password": "Yunshan@3302"}
        SETTINGS["auth"] = a
        save_settings()
    return a


def _auth_new_session(username):
    import secrets
    tok = secrets.token_hex(24)
    now = time.time()
    with _AUTH_LOCK:
        for k in [k for k, v in _AUTH_SESSIONS.items() if v.get("exp", 0) < now]:
            _AUTH_SESSIONS.pop(k, None)
        _AUTH_SESSIONS[tok] = {"user": username, "exp": now + _AUTH_TTL, "seen": now}
    _auth_sessions_save()
    return tok


def _auth_session_user(tok):
    if not tok:
        return None
    with _AUTH_LOCK:
        v = _AUTH_SESSIONS.get(tok)
        if not v:
            return None
        now = time.time()
        if v.get("exp", 0) < now:
            _AUTH_SESSIONS.pop(tok, None)
            return None
        v["seen"] = now
        return v.get("user")


def _visitor_touch(vid):
    now = time.time()
    with _VISITOR_LOCK:
        _VISITORS[vid] = now
        cutoff = now - _ONLINE_WINDOW
        for k in [k for k, t in _VISITORS.items() if t < cutoff]:
            _VISITORS.pop(k, None)


def _visitor_count():
    now = time.time()
    with _VISITOR_LOCK:
        cutoff = now - _ONLINE_WINDOW
        for k in [k for k, t in _VISITORS.items() if t < cutoff]:
            _VISITORS.pop(k, None)
        return len(_VISITORS)


def _visitor_cookie(vid):
    return "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d" % (VISITOR_COOKIE, vid, _VISITOR_TTL)


def _online_info(include_sessions=True):
    info = {"visitors": _visitor_count(), "window_seconds": _ONLINE_WINDOW}
    if include_sessions:
        now = time.time()
        with _AUTH_LOCK:
            for k in [k for k, v in _AUTH_SESSIONS.items() if v.get("exp", 0) < now]:
                _AUTH_SESSIONS.pop(k, None)
            info["online"] = sum(1 for v in _AUTH_SESSIONS.values()
                                 if v.get("seen", 0) >= now - _ONLINE_WINDOW)
    return info


def _app_version():
    try:
        with open(os.path.join(ROOT, "VERSION"), "r", encoding="utf-8") as _vf:
            return _vf.read().strip()
    except Exception:
        return ""


# ---------------------------------------------------- 平台运维工具箱
# 分发策略备份 / 云资源录入 / 采集器批量升级与安装 / 开源组件监控 /
# 数据盘与数据库表容量 / 云平台密钥解密。后台批量动作使用统一任务记录，
# 所有接口仍需登录；组件监控后台线程仅在存在启用的组件时发起探测。
_OPT_FILE = os.path.join(DATA_DIR, "ops_tools.json")
_OPT_LOCK = threading.RLock()
_OPT_JOBS = OrderedDict()
_OPT_JOB_KEEP = 40
_OPT_JOB_RESULT_KEEP = 2000
_OPT_CLOUD_CA_PATH = (os.environ.get("DF_CLOUD_CA_PATH") or
                      "/run/secrets/kubernetes.io/serviceaccount/ca.crt")
_OPT_KEY_CA_MAX = 1024 * 1024
_OPT_KEY_CIPHER_MAX = 20000
_OPT_COMPONENT_PROBE_LOCK = threading.Lock()
_OPT_COMPONENT_LOOP_INTERVAL = 60.0
_OPT_COMPONENT_KINDS = OrderedDict((
    ("mysql", {"label": "MySQL", "port": 3306, "path": "", "probe": "mysql"}),
    ("redis", {"label": "Redis", "port": 6379, "path": "", "probe": "redis"}),
    ("clickhouse", {"label": "ClickHouse", "port": 8123, "path": "/ping", "probe": "http"}),
    ("prometheus", {"label": "Prometheus", "port": 9090, "path": "/-/healthy", "probe": "http"}),
    ("grafana", {"label": "Grafana", "port": 3000, "path": "/api/health", "probe": "http"}),
    ("elasticsearch", {"label": "Elasticsearch", "port": 9200, "path": "/_cluster/health", "probe": "http"}),
    ("nginx", {"label": "Nginx", "port": 80, "path": "/", "probe": "http"}),
    ("kafka", {"label": "Kafka", "port": 9092, "path": "", "probe": "tcp"}),
    ("zookeeper", {"label": "ZooKeeper", "port": 2181, "path": "", "probe": "tcp"}),
    ("rabbitmq", {"label": "RabbitMQ", "port": 5672, "path": "", "probe": "tcp"}),
    ("postgresql", {"label": "PostgreSQL", "port": 5432, "path": "", "probe": "tcp"}),
    ("mongodb", {"label": "MongoDB", "port": 27017, "path": "", "probe": "tcp"}),
    ("etcd", {"label": "etcd", "port": 2379, "path": "/health", "probe": "http"}),
    ("minio", {"label": "MinIO", "port": 9000, "path": "/minio/health/live", "probe": "http"}),
    ("custom_tcp", {"label": "自定义 TCP", "port": 8000, "path": "", "probe": "tcp"}),
))
_OPT_STORAGE_DISK_CMD = "df -P -k -x tmpfs -x devtmpfs"
_OPT_STORAGE_MYSQL_CMD = (
    "mysql -N -B -e \"SELECT table_schema, table_name, table_rows, "
    "data_length, index_length FROM information_schema.tables WHERE "
    "table_schema NOT IN ('mysql','information_schema','performance_schema','sys') "
    "ORDER BY (data_length+index_length) DESC\"")
_OPT_STORAGE_CH_CMD = (
    "clickhouse-client --query \"SELECT database, table, sum(bytes_on_disk), "
    "sum(rows), count() FROM system.parts WHERE active GROUP BY database, table "
    "ORDER BY sum(bytes_on_disk) DESC FORMAT TSV\"")
_OPT_NPB_REF_SPECS = OrderedDict((
    ("NPB_TUNNEL_ID", ("tunnels", False)),
    ("SRC_POD_CLUSTER_ID", ("pod_clusters", False)),
    ("DST_POD_CLUSTER_ID", ("pod_clusters", False)),
    ("SRC_POD_NAMESPACE_ID", ("pod_namespaces", False)),
    ("DST_POD_NAMESPACE_ID", ("pod_namespaces", False)),
    ("SRC_POD_GROUP_ID", ("pod_groups", True)),
    ("DST_POD_GROUP_ID", ("pod_groups", True)),
    ("SRC_POD_SERVICE_ID", ("pod_services", True)),
    ("DST_POD_SERVICE_ID", ("pod_services", True)),
    ("SRC_POD_ID", ("pods", True)),
    ("DST_POD_ID", ("pods", True)),
    ("SRC_VM_ID", ("vms", True)),
    ("DST_VM_ID", ("vms", True)),
    ("SRC_EPC_ID", ("epcs", False)),
    ("DST_EPC_ID", ("epcs", False)),
    ("SRC_VL2_ID", ("vl2s", True)),
    ("DST_VL2_ID", ("vl2s", True)),
    ("VTAP_IDS", ("vtaps", True)),
    ("VTAP_GROUP_IDS", ("vtap_groups", True)),
))
_OPT_NPB_CREATE_FIELDS = (
    "NAME", "SRC_TYPE", "DST_TYPE", "SRC_SUB_TYPE", "DST_SUB_TYPE", "PROTOCOL",
    "SRC_PORTS", "DST_PORTS", "SRC_IP", "DST_IP", "SRC_EPC_ID", "DST_EPC_ID",
    "SRC_VM_ID", "DST_VM_ID", "SRC_VL2_ID", "DST_VL2_ID",
    "SRC_POD_GROUP_ID", "DST_POD_GROUP_ID", "SRC_POD_SERVICE_ID",
    "DST_POD_SERVICE_ID", "SRC_POD_CLUSTER_ID", "DST_POD_CLUSTER_ID",
    "DST_POD_ID", "SRC_POD_ID", "SRC_POD_GROUP_NAME", "DST_POD_GROUP_NAME",
    "SRC_POD_NAMESPACE_ID", "DST_POD_NAMESPACE_ID", "SRC_POD_SERVICE_NAME",
    "DST_POD_SERVICE_NAME", "DISTRIBUTE", "PAYLOAD_SLICE", "NPB_TUNNEL_ID",
    "TEAM_ID", "DIRECTION", "TAP_TYPE", "VTAP_TYPE", "VTAP_IDS",
    "VTAP_GROUP_IDS", "BUSINESS_ID", "VNI", "STATE",
)
_OPT_NPB_PATHS = {
    "tunnels": "/api/talker/v1/deepflow/npb-tunnels/",
    "pod_clusters": "/api/deepflow-server/v2/pod-clusters",
    "pod_namespaces": "/api/deepflow-server/v2/pod-namespaces",
    "pod_groups": "/api/deepflow-server/v2/pod-groups",
    "pod_services": "/api/deepflow-server/v2/pod-services",
    "pods": "/api/deepflow-server/v2/pods",
    "vms": "/api/deepflow-server/v2/vms",
    "epcs": "/api/deepflow-server/v2/epcs",
    "vl2s": "/api/deepflow-server/v2/subnets",
    "azs": "/api/deepflow-server/v2/azs/",
    "vtaps": "/api/deepflow-server/v1/vtaps/",
    "vtap_groups": "/api/deepflow-server/v1/vtap-groups/",
}
# 分发策略 CSV 使用同一套列导出 / 模板 / 导入：策略字段一个一列，资源引用写名称，
# 带上下文的引用写成「名称 (集群=xxx / 命名空间=yyy)」。旧版四列 CSV 仍可导入。
_OPT_NPB_CSV_COLUMNS = (
    ("策略名称", "NAME", "name"),
    ("源类型", "SRC_TYPE", "int"),
    ("目的类型", "DST_TYPE", "int"),
    ("源子类型", "SRC_SUB_TYPE", "int"),
    ("目的子类型", "DST_SUB_TYPE", "int"),
    ("协议", "PROTOCOL", "int"),
    ("源端口", "SRC_PORTS", "ports"),
    ("目的端口", "DST_PORTS", "ports"),
    ("源IP", "SRC_IP", "list"),
    ("目的IP", "DST_IP", "list"),
    ("源VPC", "SRC_EPC_ID", "ref"),
    ("目的VPC", "DST_EPC_ID", "ref"),
    ("源云主机", "SRC_VM_ID", "refs"),
    ("目的云主机", "DST_VM_ID", "refs"),
    ("源子网", "SRC_VL2_ID", "refs"),
    ("目的子网", "DST_VL2_ID", "refs"),
    ("源容器集群", "SRC_POD_CLUSTER_ID", "ref"),
    ("目的容器集群", "DST_POD_CLUSTER_ID", "ref"),
    ("源命名空间", "SRC_POD_NAMESPACE_ID", "ref"),
    ("目的命名空间", "DST_POD_NAMESPACE_ID", "ref"),
    ("源工作负载", "SRC_POD_GROUP_ID", "refs"),
    ("目的工作负载", "DST_POD_GROUP_ID", "refs"),
    ("源工作负载名称", "SRC_POD_GROUP_NAME", "list"),
    ("目的工作负载名称", "DST_POD_GROUP_NAME", "list"),
    ("源服务", "SRC_POD_SERVICE_ID", "refs"),
    ("目的服务", "DST_POD_SERVICE_ID", "refs"),
    ("源服务名称", "SRC_POD_SERVICE_NAME", "list"),
    ("目的服务名称", "DST_POD_SERVICE_NAME", "list"),
    ("源Pod", "SRC_POD_ID", "refs"),
    ("目的Pod", "DST_POD_ID", "refs"),
    ("采集器", "VTAP_IDS", "refs"),
    ("采集器组", "VTAP_GROUP_IDS", "refs"),
    ("采集器类型", "VTAP_TYPE", "int"),
    ("分发开关", "DISTRIBUTE", "int"),
    ("负载切片", "PAYLOAD_SLICE", "int"),
    ("分发点", "NPB_TUNNEL_ID", "ref"),
    ("团队ID", "TEAM_ID", "int"),
    ("方向", "DIRECTION", "int"),
    ("TAP类型", "TAP_TYPE", "int"),
    ("业务ID", "BUSINESS_ID", "int"),
    ("流量标签", "VNI", "vni"),
    ("状态", "STATE", "int"),
)
_OPT_NPB_CSV_ALIASES = {}
for _label, _field, _kind in _OPT_NPB_CSV_COLUMNS:
    for _alias in (_label, _field, "%s(%s)" % (_label, _field),
                   "%s（%s）" % (_label, _field)):
        _OPT_NPB_CSV_ALIASES[_alias] = _field
_OPT_NPB_REF_CTX = {
    "pod_namespaces": ("cluster",),
    "pod_groups": ("cluster", "namespace"),
    "pod_services": ("cluster", "namespace"),
    "pods": ("cluster", "namespace"),
    "vms": ("epc", "az"),
    "epcs": ("epc", "az"),
    "vl2s": ("epc", "az"),
}
_OPT_NPB_CTX_LABEL = {
    "cluster": "集群", "namespace": "命名空间", "epc": "VPC", "az": "可用区",
}
_OPT_NPB_CTX_ALIAS = {
    "集群": "cluster", "cluster": "cluster",
    "命名空间": "namespace", "namespace": "namespace",
    "vpc": "epc", "epc": "epc",
    "可用区": "az", "az": "az",
}


def _opt_as_bool(v, default=False):
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on", "y"):
        return True
    if s in ("0", "false", "no", "off", "n", ""):
        return False
    return default


def _opt_text(v, maxlen=200):
    s = str(v if v is not None else "").strip()
    return s[:maxlen]


def _opt_now_ms():
    return int(time.time() * 1000)


def _opt_store_load():
    data = {"version": 1, "components": [], "storage": {}, "jobs": [],
            "agent_packages": []}
    try:
        with open(_OPT_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            comps = raw.get("components")
            if isinstance(comps, list):
                data["components"] = [c for c in comps if isinstance(c, dict)]
            storage = raw.get("storage")
            if isinstance(storage, dict):
                data["storage"] = storage
            jobs = raw.get("jobs")
            if isinstance(jobs, list):
                data["jobs"] = [j for j in jobs if isinstance(j, dict)]
            pkgs = raw.get("agent_packages")
            if isinstance(pkgs, list):
                data["agent_packages"] = [p for p in pkgs if isinstance(p, dict)]
    except Exception:
        pass
    with _OPT_LOCK:
        _OPT_JOBS.clear()
        for job in data.get("jobs") or []:
            jid = str(job.get("id") or "")
            if not jid:
                continue
            if job.get("status") == "running":
                job["status"] = "interrupted"
                job["finished_at"] = job.get("finished_at") or _opt_now_ms()
                job["message"] = "服务重启后该任务已中断；如仍需要请重新发起"
            _OPT_JOBS[jid] = job
        while len(_OPT_JOBS) > _OPT_JOB_KEEP:
            _OPT_JOBS.popitem(last=False)
    return data


def _opt_store_save_locked():
    tmp = _OPT_FILE + ".tmp"
    payload = {
        "version": 1,
        "components": _OPT_STORE.get("components") or [],
        "storage": _OPT_STORE.get("storage") or {},
        "jobs": list(_OPT_JOBS.values()),
        "agent_packages": _OPT_STORE.get("agent_packages") or [],
        "updated_at": _opt_now_ms(),
    }
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    os.replace(tmp, _OPT_FILE)


def _opt_store_save():
    with _OPT_LOCK:
        try:
            _opt_store_save_locked()
        except Exception:
            pass


def _opt_job_public(job):
    return {
        "id": job.get("id") or "",
        "kind": job.get("kind") or "",
        "env": job.get("env") or "",
        "env_name": job.get("env_name") or "",
        "title": job.get("title") or "",
        "status": job.get("status") or "running",
        "dry_run": bool(job.get("dry_run")),
        "created_at": job.get("created_at") or 0,
        "finished_at": job.get("finished_at") or 0,
        "total": job.get("total") or 0,
        "done": job.get("done") or 0,
        "success": job.get("success") or 0,
        "skipped": job.get("skipped") or 0,
        "failed": job.get("failed") or 0,
        "message": job.get("message") or "",
        "error": job.get("error") or "",
        "results_total": job.get("results_total") or len(job.get("results") or []),
        "results": list(job.get("results") or []),
        "meta": job.get("meta") or {},
    }


def _opt_jobs_list(env_id=None, limit=20):
    with _OPT_LOCK:
        jobs = list(_OPT_JOBS.values())
    if env_id:
        jobs = [j for j in jobs if str(j.get("env") or "") == str(env_id)]
    jobs = list(reversed(jobs))[:max(1, min(100, int(limit or 20)))]
    return [_opt_job_public(j) for j in jobs]


def _opt_job_get(job_id):
    with _OPT_LOCK:
        job = _OPT_JOBS.get(str(job_id or ""))
        return _opt_job_public(job) if job else None


def _opt_job_running(kind, env_id):
    with _OPT_LOCK:
        for j in _OPT_JOBS.values():
            if (j.get("status") == "running" and j.get("kind") == kind
                    and str(j.get("env") or "") == str(env_id or "")):
                return _opt_job_public(j)
    return None


def _opt_job_start(kind, env, title, worker, dry_run=False, meta=None):
    env_id = str(env.get("id") or "")
    running = _opt_job_running(kind, env_id)
    if running:
        raise ApiError("同类任务正在执行中（%s），请等待完成" % (running.get("id") or ""))
    jid = "opt_%s_%s" % (int(time.time() * 1000), uuid.uuid4().hex[:6])
    job = {
        "id": jid, "kind": kind, "env": env_id,
        "env_name": env.get("name") or env_id,
        "title": title, "status": "running", "dry_run": bool(dry_run),
        "created_at": _opt_now_ms(), "finished_at": 0,
        "total": 0, "done": 0, "success": 0, "skipped": 0, "failed": 0,
        "message": "", "error": "", "results": [], "results_total": 0,
        "meta": meta or {},
    }
    with _OPT_LOCK:
        _OPT_JOBS[jid] = job
        while len(_OPT_JOBS) > _OPT_JOB_KEEP:
            _OPT_JOBS.popitem(last=False)
        try:
            _opt_store_save_locked()
        except Exception:
            pass

    def run():
        try:
            worker(jid)
            with _OPT_LOCK:
                j = _OPT_JOBS.get(jid)
                if j and j.get("status") == "running":
                    j["status"] = "done"
                    j["finished_at"] = _opt_now_ms()
                    if not j.get("message"):
                        j["message"] = "任务完成：成功 %s，跳过 %s，失败 %s" % (
                            j.get("success") or 0, j.get("skipped") or 0,
                            j.get("failed") or 0)
        except Exception as e:
            with _OPT_LOCK:
                j = _OPT_JOBS.get(jid)
                if j:
                    j["status"] = "error"
                    j["finished_at"] = _opt_now_ms()
                    j["error"] = _opt_text(e, 800)
        _opt_store_save()

    t = threading.Thread(target=run)
    t.daemon = True
    t.start()
    return _opt_job_public(job)


def _opt_job_set(job_id, **kw):
    with _OPT_LOCK:
        j = _OPT_JOBS.get(job_id)
        if j:
            j.update(kw)


def _opt_job_add(job_id, item, status, message="", action="", extra=None):
    with _OPT_LOCK:
        j = _OPT_JOBS.get(job_id)
        if not j:
            return
        j["done"] = int(j.get("done") or 0) + 1
        j["results_total"] = int(j.get("results_total") or 0) + 1
        if status == "ok":
            j["success"] = int(j.get("success") or 0) + 1
        elif status == "skip":
            j["skipped"] = int(j.get("skipped") or 0) + 1
        else:
            j["failed"] = int(j.get("failed") or 0) + 1
            status = "fail"
        results = j.setdefault("results", [])
        if len(results) < _OPT_JOB_RESULT_KEEP:
            row = {
                "object": _opt_text(item, 180),
                "action": _opt_text(action, 40),
                "status": status,
                "message": _opt_text(message, 500),
            }
            # 可选附加字段（如采集器升级的 lcuuid / 架构 / 目标镜像），
            # 供前端把结果映射回原采集器行；不能覆盖 object / action / status / message。
            if isinstance(extra, dict):
                for k, v in extra.items():
                    k = str(k if k is not None else "").strip()
                    if not k or k in row:
                        continue
                    if v is None or isinstance(v, (int, float, bool)):
                        row[k] = v
                    else:
                        row[k] = _opt_text(v, 500)
            results.append(row)
        if int(j["done"]) % 20 == 0:
            try:
                _opt_store_save_locked()
            except Exception:
                pass


def _opt_component_clean(body, existing=None):
    body = body if isinstance(body, dict) else {}
    name = _opt_text(body.get("name"), 80)
    kind = _opt_text(body.get("kind"), 30)
    if not name:
        return None, "组件名称必填"
    if kind not in _OPT_COMPONENT_KINDS:
        return None, "不支持的组件类型"
    host = _opt_text(body.get("host"), 253)
    if not host or not re.match(r"^[A-Za-z0-9._:\-\[\]]{1,253}$", host):
        return None, "主机 / IP 格式无效"
    try:
        port = int(body.get("port") or _OPT_COMPONENT_KINDS[kind]["port"])
    except Exception:
        return None, "端口必须是数字"
    if port < 1 or port > 65535:
        return None, "端口必须在 1-65535 之间"
    path = _opt_text(body.get("path") or _OPT_COMPONENT_KINDS[kind]["path"], 300)
    if path and not path.startswith("/"):
        path = "/" + path
    tls = _opt_as_bool(body.get("tls"), False)
    insecure = _opt_as_bool(body.get("insecure"), False)
    enabled = _opt_as_bool(body.get("enabled"), True)
    note = _opt_text(body.get("note"), 300)
    cid = _opt_text(body.get("id") or (existing or {}).get("id"), 40) or (
        "c_" + uuid.uuid4().hex[:10])
    comp = {
        "id": cid, "name": name, "kind": kind, "host": host, "port": port,
        "path": path, "tls": tls, "insecure": insecure, "enabled": enabled,
        "note": note, "updated_at": _opt_now_ms(),
    }
    if existing:
        comp["created_at"] = existing.get("created_at") or comp["updated_at"]
        if (existing.get("host") == host and existing.get("port") == port
                and existing.get("kind") == kind and existing.get("path") == path
                and bool(existing.get("tls")) == tls
                and bool(existing.get("insecure")) == insecure):
            if existing.get("last") is not None:
                comp["last"] = existing.get("last")
    else:
        comp["created_at"] = comp["updated_at"]
    return comp, None


def _opt_component_public(c):
    out = dict(c)
    kind = _OPT_COMPONENT_KINDS.get(out.get("kind") or "", {})
    out["kind_label"] = kind.get("label") or out.get("kind") or ""
    out["probe"] = kind.get("probe") or "tcp"
    if not isinstance(out.get("last"), dict):
        out["last"] = None
    return out


def _opt_components_view():
    with _OPT_LOCK:
        comps = [dict(c) for c in (_OPT_STORE.get("components") or [])]
    comps = [_opt_component_public(c) for c in comps]
    comps.sort(key=lambda x: (not bool(x.get("enabled")), str(x.get("name") or "").casefold()))
    status_count = {"up": 0, "warn": 0, "down": 0, "unknown": 0}
    for c in comps:
        last = c.get("last") or {}
        st = last.get("status") if c.get("enabled") else "unknown"
        if st not in status_count:
            st = "unknown"
        status_count[st] += 1
    return {
        "components": comps,
        "summary": {
            "total": len(comps),
            "enabled": len([c for c in comps if c.get("enabled")]),
            "up": status_count["up"], "warn": status_count["warn"],
            "down": status_count["down"], "unknown": status_count["unknown"],
        },
        "kinds": [dict(id=k, **v) for k, v in _OPT_COMPONENT_KINDS.items()],
        "generated_at": _opt_now_ms(),
    }


def _opt_http_probe(host, port, path, tls, insecure):
    h = host.strip()
    if ":" in h and not h.startswith("["):
        h = "[" + h + "]"
    scheme = "https" if tls else "http"
    url = "%s://%s:%d%s" % (scheme, h, int(port), path or "/")
    ctx = None
    if tls:
        ctx = ssl._create_unverified_context() if insecure else ssl.create_default_context()
    req = urllib.request.Request(url, headers={
        "User-Agent": "DeepFlow-Dashboard/" + (_app_version() or "unknown"),
        "Accept": "*/*",
    })
    try:
        r = urllib.request.urlopen(req, timeout=4, context=ctx) if ctx else urllib.request.urlopen(req, timeout=4)
        code = getattr(r, "status", 200) or 200
        body = r.read(4096)
        detail = "HTTP %s" % code
        if body:
            try:
                j = json.loads(body.decode("utf-8", "replace"))
                if isinstance(j, dict):
                    if j.get("status"):
                        detail += " · " + str(j.get("status"))
                    elif j.get("database"):
                        detail += " · database=" + str(j.get("database"))
            except Exception:
                pass
        return "up" if 200 <= code < 400 else "down", code, detail
    except urllib.error.HTTPError as e:
        code = getattr(e, "code", 0) or 0
        txt = ""
        try:
            txt = e.read(300).decode("utf-8", "replace")
        except Exception:
            pass
        detail = "HTTP %s" % code
        if code in (401, 403):
            detail += "（需要认证）"
            return "warn", code, detail
        if txt:
            detail += " · " + txt.strip().replace("\n", " ")[:160]
        return "down", code, detail
    except Exception as e:
        return "down", 0, str(e)[:300]


def _opt_probe_component(c):
    kind = c.get("kind") or "custom_tcp"
    meta = _OPT_COMPONENT_KINDS.get(kind) or {}
    probe = meta.get("probe") or "tcp"
    host = c.get("host") or ""
    port = int(c.get("port") or 0)
    t0 = time.time()
    status = "down"
    detail = ""
    code = 0
    try:
        if probe == "http":
            status, code, detail = _opt_http_probe(
                host, port, c.get("path") or "/", bool(c.get("tls")),
                bool(c.get("insecure")))
        elif probe == "mysql":
            s = socket.create_connection((host, port), timeout=4)
            try:
                s.settimeout(4)
                hdr = s.recv(4)
                if len(hdr) < 4:
                    raise ValueError("MySQL 握手响应为空")
                total = hdr[0] | (hdr[1] << 8) | (hdr[2] << 16)
                if total <= 0 or total > 65535:
                    raise ValueError("MySQL 握手包长度异常")
                data = b""
                while len(data) < total:
                    chunk = s.recv(total - len(data))
                    if not chunk:
                        break
                    data += chunk
                if not data or data[0] != 0x0a:
                    raise ValueError("不是 MySQL 协议握手")
                ver = data[1:].split(b"\0", 1)[0].decode("utf-8", "replace")
                status = "up"
                detail = "MySQL " + (ver or "版本未知")
            finally:
                s.close()
        elif probe == "redis":
            s = socket.create_connection((host, port), timeout=4)
            try:
                s.settimeout(4)
                s.sendall(b"*1\r\n$4\r\nPING\r\n")
                data = s.recv(256)
                txt = data.decode("utf-8", "replace") if data else ""
                if "NOAUTH" in txt:
                    status = "warn"
                    detail = "需要认证（NOAUTH）"
                elif txt.startswith("+PONG"):
                    status = "up"
                    detail = "PONG"
                else:
                    status = "warn"
                    detail = "Redis 响应：" + (txt[:120] or "空")
            finally:
                s.close()
        else:
            s = socket.create_connection((host, port), timeout=4)
            s.close()
            status = "up"
            detail = "TCP 端口可达"
    except Exception as e:
        status = "down"
        detail = str(e)[:300]
    return {
        "status": status,
        "latency_ms": int((time.time() - t0) * 1000),
        "detail": detail,
        "code": code,
        "checked_at": _opt_now_ms(),
    }


def _opt_probe_components(ids=None, background=False):
    if not _OPT_COMPONENT_PROBE_LOCK.acquire(False):
        if background:
            return None
        raise ApiError("组件检测正在进行，请稍后再试")
    try:
        wanted = None
        if ids is not None:
            wanted = set(str(x) for x in ids if str(x))
        with _OPT_LOCK:
            comps = [dict(c) for c in (_OPT_STORE.get("components") or [])
                     if isinstance(c, dict)]
        if wanted is not None:
            comps = [c for c in comps if str(c.get("id") or "") in wanted]
        elif background:
            comps = [c for c in comps if c.get("enabled")]
        if not comps:
            return _opt_components_view()
        results = {}

        def one(c):
            return c.get("id"), _opt_probe_component(c)

        with ThreadPoolExecutor(max_workers=min(8, len(comps))) as ex:
            futs = [ex.submit(one, c) for c in comps]
            for f in futs:
                try:
                    cid, res = f.result()
                    results[cid] = res
                except Exception:
                    continue
        with _OPT_LOCK:
            for c in (_OPT_STORE.get("components") or []):
                if isinstance(c, dict) and c.get("id") in results:
                    c["last"] = results[c["id"]]
            try:
                _opt_store_save_locked()
            except Exception:
                pass
        return _opt_components_view()
    finally:
        _OPT_COMPONENT_PROBE_LOCK.release()


def _opt_component_loop():
    time.sleep(10)
    while True:
        try:
            with _OPT_LOCK:
                any_enabled = any(c.get("enabled") for c in
                                  (_OPT_STORE.get("components") or [])
                                  if isinstance(c, dict))
            if any_enabled:
                _opt_probe_components(background=True)
        except Exception:
            pass
        time.sleep(_OPT_COMPONENT_LOOP_INTERVAL)


_OPT_STORE = _opt_store_load()


# ---- 分发策略：名称化导出、模板、按名称映射导入（兼容原 npb-pod / npb-vm CSV）
def _opt_df_rows(env, path):
    j = env_request(env, path)
    if isinstance(j, dict):
        st = j.get("OPT_STATUS")
        if st and st != "SUCCESS":
            raise ApiError((j.get("DESCRIPTION") or j.get("ERROR_MESSAGE")
                            or j.get("OPT_STATUS_CH") or st)[:300])
        data = j.get("DATA")
    else:
        data = j
    if data is None:
        data = []
    if not isinstance(data, list):
        raise ApiError("DeepFlow 返回的数据不是数组")
    return [r for r in data if isinstance(r, dict) and not r.get("DELETED_AT")]


def _opt_npb_fetch_resources(env):
    rows = {}
    errors = []
    keys = list(_OPT_NPB_PATHS.keys())

    def one(key):
        try:
            if key == "tunnels":
                data = _npb_data(env, _OPT_NPB_PATHS[key]) or []
            else:
                data = _opt_df_rows(env, _OPT_NPB_PATHS[key])
            if not isinstance(data, list):
                raise ApiError("返回数据不是数组")
            return key, data, None
        except Exception as e:
            return key, [], str(e)[:300]

    with ThreadPoolExecutor(max_workers=min(8, len(keys))) as ex:
        for key, data, err in ex.map(one, keys):
            rows[key] = data
            if err:
                errors.append({"resource": key, "error": err})
    return rows, errors


def _opt_npb_name_map(rows):
    by_id = {}
    for r in rows or []:
        name = _res_txt(r, "NAME", "HOSTNAME", "DISPLAY_NAME")
        if not name:
            continue
        for k in ("ID", "LCUUID"):
            v = r.get(k)
            if v not in (None, ""):
                by_id[str(v)] = name
    return by_id


def _opt_npb_entries(rows):
    cluster = _opt_npb_name_map(rows.get("pod_clusters") or [])
    namespace = _opt_npb_name_map(rows.get("pod_namespaces") or [])
    epc = _opt_npb_name_map(rows.get("epcs") or [])
    az = _opt_npb_name_map(rows.get("azs") or [])
    out = {}
    for key, data in (rows or {}).items():
        entries = []
        for r in data or []:
            if not isinstance(r, dict):
                continue
            rid = r.get("ID")
            if rid in (None, "", 0, "0"):
                rid = r.get("LCUUID")
            if rid in (None, ""):
                continue
            name = _res_txt(r, "NAME", "HOSTNAME", "DISPLAY_NAME")
            if not name:
                continue
            e = {"id": rid, "name": name}
            if key in ("pod_namespaces", "pod_groups", "pod_services", "pods"):
                cl = _res_txt(r, "POD_CLUSTER_NAME")
                if not cl and r.get("POD_CLUSTER_ID") not in (None, ""):
                    cl = cluster.get(str(r.get("POD_CLUSTER_ID")), "")
                if cl:
                    e["cluster"] = cl
            if key in ("pod_groups", "pod_services", "pods"):
                ns = _res_txt(r, "POD_NAMESPACE_NAME")
                if not ns and r.get("POD_NAMESPACE_ID") not in (None, ""):
                    ns = namespace.get(str(r.get("POD_NAMESPACE_ID")), "")
                if ns:
                    e["namespace"] = ns
            if key in ("vms", "epcs", "vl2s"):
                ep = _res_txt(r, "EPC_NAME")
                if not ep and r.get("EPC_ID") not in (None, ""):
                    ep = epc.get(str(r.get("EPC_ID")), "")
                if ep:
                    e["epc"] = ep
            if key in ("vms", "epcs", "vl2s"):
                azn = _res_txt(r, "AZ_NAME")
                if not azn and r.get("AZ") not in (None, ""):
                    azn = az.get(str(r.get("AZ")), "")
                if azn:
                    e["az"] = azn
            entries.append(e)
        out[key] = entries
    return out


def _opt_npb_ref_value(entry, key):
    d = {"name": entry.get("name") or ""}
    for ctx in ("cluster", "namespace", "epc", "az"):
        if entry.get(ctx):
            d[ctx] = entry.get(ctx)
    if len(d) == 1:
        return d["name"]
    return d


def _opt_npb_export(env):
    policies = _npb_data(env, "/api/talker/v1/deepflow/npb-policies/") or []
    rows, errors = _opt_npb_fetch_resources(env)
    entries = _opt_npb_entries(rows)
    by_id = {}
    for key, items in entries.items():
        idx = {}
        for e in items:
            idx[str(e.get("id"))] = e
        by_id[key] = idx
    out = []
    for p in policies:
        if not isinstance(p, dict):
            continue
        item = {}
        for k in _OPT_NPB_CREATE_FIELDS:
            if k in p:
                item[k] = p.get(k)
        refs = {}
        for field, spec in _OPT_NPB_REF_SPECS.items():
            if field not in p:
                continue
            res_key, is_list = spec
            raw = p.get(field)
            vals = raw if isinstance(raw, list) else ([] if raw in (None, "") else [raw])
            names = []
            for v in vals:
                e = (by_id.get(res_key) or {}).get(str(v))
                if not e:
                    # 源环境找不到名称时保留 ID 占位，导入时会明确报错而不是静默丢引用
                    names.append("ID:%s" % v)
                else:
                    names.append(_opt_npb_ref_value(e, res_key))
            refs[field] = names if is_list else (names[0] if names else None)
        if refs:
            item["ref_names"] = refs
        out.append(item)
    return out, errors


def _opt_npb_ref_text(ref, res_key):
    if isinstance(ref, dict):
        name = _opt_text(ref.get("name"), 300)
        ctx = []
        for k in _OPT_NPB_REF_CTX.get(res_key, ()):
            v = _opt_text(ref.get(k), 300)
            if v:
                ctx.append("%s=%s" % (_OPT_NPB_CTX_LABEL[k], v))
        return name + (" (" + " / ".join(ctx) + ")" if ctx else "")
    return _opt_text(ref, 300)


def _opt_npb_ref_from_text(text, res_key, label):
    token = _opt_text(text, 600)
    if not token:
        raise ApiError("%s 引用不能为空" % label)
    if re.match(r"^ID:\d+$", token):
        raise ApiError("%s 引用「%s」在导出环境中未解析为资源名称，"
                       "请改成目标环境中的资源名称" % (label, token))
    m = re.match(r"^(.*?)\s*\(([^()]*=[^()]*)\)$", token)
    if not m:
        return token
    name = m.group(1).strip()
    if not name:
        raise ApiError("%s 引用名称不能为空" % label)
    ctx = {}
    for part in re.split(r"\s+/\s+|[;；]", m.group(2)):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise ApiError("%s 引用上下文格式应为「集群=xxx / 命名空间=yyy」：%s"
                           % (label, token))
        k, v = part.split("=", 1)
        key = _OPT_NPB_CTX_ALIAS.get(k.strip().lower()) or _OPT_NPB_CTX_ALIAS.get(k.strip())
        if not key:
            raise ApiError("%s 引用上下文标签无法识别：%s" % (label, k.strip()))
        if key not in _OPT_NPB_REF_CTX.get(res_key, ()):
            raise ApiError("%s 不支持上下文标签「%s」" % (label, k.strip()))
        val = v.strip()
        if not val:
            raise ApiError("%s 引用上下文「%s」为空" % (label, k.strip()))
        ctx[key] = val
    ref = {"name": name}
    ref.update(ctx)
    return ref


def _opt_npb_csv_row(item):
    refs = item.get("ref_names") if isinstance(item.get("ref_names"), dict) else {}
    row = []
    for label, field, kind in _OPT_NPB_CSV_COLUMNS:
        raw = item.get(field)
        if kind == "name":
            row.append(_opt_text(raw, 300))
        elif kind in ("ref", "refs"):
            res_key = _OPT_NPB_REF_SPECS[field][0]
            if field in refs:
                v = refs.get(field)
                if kind == "ref":
                    row.append(_opt_npb_ref_text(v, res_key)
                               if v not in (None, "") else "")
                else:
                    vals = v if isinstance(v, list) else ([] if v in (None, "") else [v])
                    row.append("; ".join(_opt_npb_ref_text(x, res_key) for x in vals))
            else:
                vals = raw if isinstance(raw, list) else ([] if raw in (None, "") else [raw])
                row.append("; ".join("ID:%s" % x for x in vals))
        elif kind == "list":
            if isinstance(raw, list):
                row.append("; ".join(str(x) for x in raw))
            elif raw in (None, ""):
                row.append("")
            else:
                row.append(str(raw))
        else:
            if raw is None:
                row.append("")
            elif isinstance(raw, (dict, list)):
                row.append(json.dumps(raw, ensure_ascii=False))
            else:
                row.append(str(raw))
    return row


def _opt_npb_csv_text(items):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([c[0] for c in _OPT_NPB_CSV_COLUMNS])
    for item in items or []:
        w.writerow(_opt_npb_csv_row(item))
    return "\ufeff" + buf.getvalue()


def _opt_npb_export_csv(env):
    items, _errors = _opt_npb_export(env)
    return _opt_npb_csv_text(items)


def _opt_npb_resolve_one(entries, ref, label):
    if isinstance(ref, dict):
        name = _opt_text(ref.get("name"), 300)
        ctx = {}
        for k in ("cluster", "namespace", "epc", "az"):
            v = _opt_text(ref.get(k), 300)
            if v:
                ctx[k] = v
    else:
        name = _opt_text(ref, 300)
        ctx = {}
    if not name:
        raise ApiError("%s 引用名称为空" % label)
    cands = [e for e in (entries or []) if str(e.get("name") or "") == name]
    if not cands:
        cands = [e for e in (entries or [])
                 if str(e.get("name") or "").casefold() == name.casefold()]
    for k, v in ctx.items():
        cands = [e for e in cands
                 if not e.get(k) or str(e.get(k)).casefold() == v.casefold()]
    if not cands:
        hint = ""
        if ctx:
            hint = "（上下文：%s）" % "，".join("%s=%s" % (k, v) for k, v in ctx.items())
        raise ApiError("目标环境不存在%s「%s」%s" % (label, name, hint))
    if len(cands) > 1:
        raise ApiError("目标环境存在多个同名%s「%s」，请补充 cluster / namespace / epc / az 上下文"
                       % (label, name))
    return cands[0].get("id")


def _opt_npb_resolve_policy(item, entries):
    if not isinstance(item, dict):
        raise ApiError("策略条目必须是对象")
    payload = {}
    for k in _OPT_NPB_CREATE_FIELDS:
        if k in item:
            payload[k] = item.get(k)
    if not payload.get("NAME"):
        payload["NAME"] = item.get("name")
    if not _opt_text(payload.get("NAME"), 300):
        raise ApiError("策略名称 NAME 不能为空")
    refs = item.get("ref_names") if isinstance(item.get("ref_names"), dict) else {}
    for field, (res_key, is_list) in _OPT_NPB_REF_SPECS.items():
        if field not in refs:
            continue
        raw = refs.get(field)
        if is_list:
            vals = raw if isinstance(raw, list) else ([] if raw in (None, "") else [raw])
            ids = []
            for v in vals:
                ids.append(_opt_npb_resolve_one(entries.get(res_key) or [], v, field))
            payload[field] = ids
        else:
            if raw in (None, ""):
                payload[field] = None
            else:
                payload[field] = _opt_npb_resolve_one(
                    entries.get(res_key) or [], raw, field)
    return payload


def _opt_npb_pod_payload(name, ports, cluster_id, ns_id, pg_id, pg_name, tunnel_id, vni):
    return {
        "NAME": name,
        "SRC_TYPE": 3, "DST_TYPE": None, "SRC_SUB_TYPE": 32, "DST_SUB_TYPE": None,
        "PROTOCOL": None,
        "SRC_PORTS": ",".join(ports or []), "DST_PORTS": "",
        "SRC_IP": [], "DST_IP": [],
        "SRC_EPC_ID": None, "DST_EPC_ID": None,
        "SRC_VM_ID": [], "DST_VM_ID": [],
        "SRC_VL2_ID": [], "DST_VL2_ID": [],
        "SRC_POD_GROUP_ID": [pg_id], "DST_POD_GROUP_ID": [],
        "SRC_POD_SERVICE_ID": [], "DST_POD_SERVICE_ID": [],
        "SRC_POD_CLUSTER_ID": cluster_id, "DST_POD_CLUSTER_ID": None,
        "DST_POD_ID": [], "SRC_POD_ID": [],
        "SRC_POD_GROUP_NAME": [pg_name] if pg_name else [],
        "DST_POD_GROUP_NAME": [],
        "SRC_POD_NAMESPACE_ID": ns_id, "DST_POD_NAMESPACE_ID": None,
        "SRC_POD_SERVICE_NAME": [], "DST_POD_SERVICE_NAME": [],
        "DISTRIBUTE": 1, "PAYLOAD_SLICE": None,
        "NPB_TUNNEL_ID": tunnel_id, "TEAM_ID": 1, "DIRECTION": 1,
        "TAP_TYPE": 3, "VTAP_IDS": [], "BUSINESS_ID": 1,
        "VNI": str(vni), "STATE": 1,
    }


def _opt_npb_vm_payload(name, ports, epc_id, vm_ids, tunnel_id, vni):
    return {
        "NAME": name,
        "SRC_TYPE": 1, "DST_TYPE": None, "SRC_SUB_TYPE": 11, "DST_SUB_TYPE": None,
        "PROTOCOL": None,
        "SRC_PORTS": ",".join(ports or []), "DST_PORTS": "",
        "SRC_IP": [], "DST_IP": [],
        "SRC_EPC_ID": epc_id, "DST_EPC_ID": None,
        "SRC_VM_ID": list(vm_ids or []), "DST_VM_ID": [],
        "SRC_VL2_ID": [], "DST_VL2_ID": [],
        "SRC_POD_GROUP_ID": [], "DST_POD_GROUP_ID": [],
        "SRC_POD_SERVICE_ID": [], "DST_POD_SERVICE_ID": [],
        "SRC_POD_CLUSTER_ID": None, "DST_POD_CLUSTER_ID": None,
        "DST_POD_ID": [], "SRC_POD_ID": [],
        "SRC_POD_GROUP_NAME": [], "DST_POD_GROUP_NAME": [],
        "SRC_POD_NAMESPACE_ID": None, "DST_POD_NAMESPACE_ID": None,
        "SRC_POD_SERVICE_NAME": [], "DST_POD_SERVICE_NAME": [],
        "DISTRIBUTE": 1, "PAYLOAD_SLICE": None,
        "NPB_TUNNEL_ID": tunnel_id, "TEAM_ID": 1, "DIRECTION": 1,
        "TAP_TYPE": 3, "VTAP_IDS": [], "BUSINESS_ID": 1,
        "VNI": str(vni), "STATE": 1,
    }


def _opt_npb_parse_rule(rule):
    text = _opt_text(rule, 2000)
    out = {"ports": [], "cluster": "", "pod_group": "", "namespace": "",
           "vpc": "", "az": "", "vms": []}
    m = re.search(r"端口[：:]\s*([0-9\s]+)", text)
    if m:
        out["ports"] = [x for x in m.group(1).split() if x]
    m = re.search(r"集群[：:]\s*([^\s]+)", text)
    if m:
        out["cluster"] = m.group(1).strip()
    m = re.search(r"工作负载[：:]\s*([^\(（]+)[\(（]([^\)）]+)[\)）]", text)
    if m:
        out["pod_group"] = m.group(1).strip()
        out["namespace"] = m.group(2).strip()
    m = re.search(r"VPC[：:]\s*([^\(（]+)[\(（]([^\)）]+)[\)）]", text)
    if m:
        out["vpc"] = m.group(1).strip()
        out["az"] = m.group(2).strip()
    vpc_end = text.rfind(")")
    if vpc_end < 0:
        vpc_end = text.rfind("）")
    port_at = text.find("端口")
    if port_at < 0:
        port_at = text.find("端口:")
    if port_at < 0:
        port_at = text.find("端口：")
    section = text[vpc_end + 1:] if vpc_end >= 0 else text
    if port_at >= 0 and vpc_end >= 0:
        section = text[vpc_end + 1:port_at]
    elif port_at >= 0:
        section = text[:port_at]
    m = re.search(r"云服务器[：:]\s*(.+)", section)
    if m:
        out["vms"] = [x for x in m.group(1).split() if x]
    return out


def _opt_npb_csv_read(text):
    try:
        reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
        headers = [(h or "").strip() for h in (reader.fieldnames or [])]
        rows = []
        for raw in reader:
            row = {}
            for k, v in raw.items():
                row[(k or "").strip()] = v if v is not None else ""
            rows.append(row)
        return headers, rows
    except Exception as e:
        raise ApiError("CSV 解析失败：%s" % e)


def _opt_npb_csv_header_fields(headers):
    hmap = {}
    unknown = []
    for h in headers:
        if not h:
            continue
        field = _OPT_NPB_CSV_ALIASES.get(h)
        if not field:
            unknown.append(h)
            continue
        if field in hmap:
            raise ApiError("CSV 列重复：%s 与 %s 都对应 %s"
                           % (hmap[field], h, field))
        hmap[field] = h
    if unknown:
        raise ApiError("CSV 存在无法识别的列：%s；请使用 CSV 模板或导出文件"
                       % "、".join(unknown))
    return hmap


def _opt_npb_csv_int(text, label, minv=None, maxv=None):
    s = str(text if text is not None else "").strip()
    if not s:
        raise ApiError("%s 不能为空" % label)
    try:
        n = int(s, 10)
    except Exception:
        raise ApiError("%s 必须是整数：%s" % (label, s))
    if minv is not None and n < minv:
        raise ApiError("%s 不能小于 %d：%s" % (label, minv, s))
    if maxv is not None and n > maxv:
        raise ApiError("%s 不能大于 %d：%s" % (label, maxv, s))
    return n


def _opt_npb_csv_ports(text, label):
    parts = [x for x in re.split(r"[,\s;；，]+", str(text or "")) if x]
    out = []
    for p in parts:
        out.append(str(_opt_npb_csv_int(p, label, 0, 65535)))
    return ",".join(out)


def _opt_npb_split_list(text):
    return [x.strip() for x in re.split(r"[;；,，\n]+", str(text or ""))
            if x.strip()]


def _opt_npb_split_refs(text):
    return [x.strip() for x in re.split(r"[;；\n]+", str(text or ""))
            if x.strip()]


def _opt_npb_csv_row_item(row, hmap):
    def cell(field):
        h = hmap.get(field)
        return row.get(h, "") if h is not None else ""

    name = _opt_text(cell("NAME"), 300)
    if not name:
        raise ApiError("策略名称不能为空")
    item = {"NAME": name}
    refs = {}
    for label, field, kind in _OPT_NPB_CSV_COLUMNS:
        if field == "NAME" or field not in hmap:
            continue
        text = str(row.get(hmap[field], "") or "").strip()
        if not text:
            continue
        if kind == "int":
            item[field] = _opt_npb_csv_int(text, label)
        elif kind == "ports":
            item[field] = _opt_npb_csv_ports(text, label)
        elif kind == "vni":
            item[field] = str(_opt_npb_csv_int(text, label, 0, 16777215))
        elif kind == "list":
            item[field] = _opt_npb_split_list(text)
        elif kind in ("ref", "refs"):
            res_key = _OPT_NPB_REF_SPECS[field][0]
            tokens = _opt_npb_split_refs(text)
            if kind == "ref":
                if len(tokens) != 1:
                    raise ApiError("%s 只能填写一个资源：%s" % (label, text))
                refs[field] = _opt_npb_ref_from_text(tokens[0], res_key, label)
            else:
                refs[field] = [_opt_npb_ref_from_text(x, res_key, label)
                               for x in tokens]
    if refs:
        item["ref_names"] = refs
    return item


def _opt_npb_csv_payload(row, entries):
    name = _opt_text(row.get("名称"), 300)
    rule = _opt_text(row.get("采集点过滤规则"), 2000)
    tunnel_name = _opt_text(row.get("分发点"), 300)
    vni_raw = _opt_text(row.get("流量标签"), 30)
    if not name:
        raise ApiError("名称不能为空")
    if not tunnel_name:
        raise ApiError("分发点不能为空")
    try:
        vni = int(vni_raw)
    except Exception:
        raise ApiError("流量标签 VNI 必须是整数")
    if vni < 0 or vni > 16777215:
        raise ApiError("流量标签 VNI 超出 0-16777215")
    info = _opt_npb_parse_rule(rule)
    for p in info["ports"]:
        try:
            pn = int(p)
        except Exception:
            raise ApiError("端口格式无效：%s" % p)
        if pn < 0 or pn > 65535:
            raise ApiError("端口超出范围：%s" % p)
    tunnel_id = _opt_npb_resolve_one(entries.get("tunnels") or [],
                                     tunnel_name, "分发点")
    if info["cluster"] and info["pod_group"] and info["namespace"]:
        cluster_id = _opt_npb_resolve_one(entries.get("pod_clusters") or [],
                                          info["cluster"], "容器集群")
        ns_id = _opt_npb_resolve_one(entries.get("pod_namespaces") or [],
                                     {"name": info["namespace"], "cluster": info["cluster"]},
                                     "命名空间")
        pg_id = _opt_npb_resolve_one(entries.get("pod_groups") or [],
                                     {"name": info["pod_group"],
                                      "cluster": info["cluster"],
                                      "namespace": info["namespace"]},
                                     "工作负载")
        return _opt_npb_pod_payload(name, info["ports"], cluster_id, ns_id,
                                    pg_id, info["pod_group"], tunnel_id, vni)
    if info["vpc"] and info["vms"]:
        epc_id = _opt_npb_resolve_one(entries.get("epcs") or [],
                                      info["vpc"], "VPC / EPC")
        vm_ids = []
        for vm in info["vms"]:
            ctx = {"name": vm, "epc": info["vpc"]}
            if info["az"]:
                ctx["az"] = info["az"]
            vm_ids.append(_opt_npb_resolve_one(entries.get("vms") or [],
                                               ctx, "云主机"))
        return _opt_npb_vm_payload(name, info["ports"], epc_id, vm_ids,
                                   tunnel_id, vni)
    raise ApiError("采集点过滤规则无法识别：需要「集群 + 工作负载(命名空间)」"
                   "或「VPC (可用区) + 云服务器」")


def _opt_npb_import_payloads(text):
    t = str(text or "").lstrip("\ufeff").strip()
    if not t:
        raise ApiError("CSV 文件内容为空")
    if t[0] in "[{":
        raise ApiError("仅支持 CSV 格式导入；请使用 CSV 模板或本平台导出的 CSV 文件")
    headers, rows = _opt_npb_csv_read(t)
    header_set = set(h for h in headers if h)
    if "采集点过滤规则" in header_set:
        need = ["名称", "采集点过滤规则", "分发点", "流量标签"]
        missing = [k for k in need if k not in header_set]
        if missing:
            raise ApiError("CSV 缺少必需列：%s（当前列：%s）"
                           % ("、".join(missing), "、".join(headers)))
        return "legacy", rows
    hmap = _opt_npb_csv_header_fields(headers)
    if "NAME" not in hmap:
        raise ApiError("CSV 缺少必需列：策略名称（或 NAME）；"
                       "旧版四列 CSV 需要：名称,采集点过滤规则,分发点,流量标签")
    items = []
    for idx, row in enumerate(rows, start=1):
        try:
            items.append(_opt_npb_csv_row_item(row, hmap))
        except ApiError as e:
            raise ApiError("第 %d 条策略：%s" % (idx, e))
    return "csv", items


def _opt_npb_template_csv():
    def row(values):
        return [values.get(field, "") for _label, field, _kind in _OPT_NPB_CSV_COLUMNS]

    common = {
        "DISTRIBUTE": 1, "TEAM_ID": 1, "DIRECTION": 1, "TAP_TYPE": 3,
        "BUSINESS_ID": 1, "STATE": 1, "NPB_TUNNEL_ID": "分发点名称",
    }
    pod = dict(common)
    pod.update({
        "NAME": "示例-工作负载分发", "SRC_TYPE": 3, "SRC_SUB_TYPE": 32,
        "SRC_PORTS": "80,443",
        "SRC_POD_CLUSTER_ID": "集群名称",
        "SRC_POD_NAMESPACE_ID": "命名空间名称 (集群=集群名称)",
        "SRC_POD_GROUP_ID": "工作负载名称 (集群=集群名称 / 命名空间=命名空间名称)",
        "VNI": "1",
    })
    vm = dict(common)
    vm.update({
        "NAME": "示例-云主机分发", "SRC_TYPE": 1, "SRC_SUB_TYPE": 11,
        "SRC_PORTS": "80",
        "SRC_EPC_ID": "VPC名称",
        "SRC_VM_ID": ("云主机1 (VPC=VPC名称 / 可用区=可用区名称); "
                      "云主机2 (VPC=VPC名称 / 可用区=可用区名称)"),
        "VNI": "2",
    })
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([c[0] for c in _OPT_NPB_CSV_COLUMNS])
    w.writerow(row(pod))
    w.writerow(row(vm))
    return "\ufeff" + buf.getvalue()


def _opt_npb_create(env, payload):
    j = env_request(env, "/api/talker/v1/deepflow/npb-policies/", payload, method="POST")
    if isinstance(j, dict):
        st = j.get("OPT_STATUS")
        if st and st != "SUCCESS":
            raise ApiError((j.get("DESCRIPTION") or j.get("ERROR_MESSAGE")
                            or j.get("OPT_STATUS_CH") or st)[:300])
    return j


def _opt_npb_policies(env):
    data = _npb_data(env, "/api/talker/v1/deepflow/npb-policies/") or []
    return [p for p in data if isinstance(p, dict)]


def _opt_npb_import_worker(job_id, env, text, dry_run=False, delay=0.2):
    rows, res_errors = _opt_npb_fetch_resources(env)
    entries = _opt_npb_entries(rows)
    fmt, items = _opt_npb_import_payloads(text)
    existing = set(str(p.get("NAME") or "") for p in _opt_npb_policies(env))
    _opt_job_set(job_id, total=len(items),
                 meta={"format": fmt, "resource_errors": res_errors,
                       "dry_run": bool(dry_run)})
    for item in items:
        name = ""
        try:
            if fmt == "legacy":
                name = _opt_text((item or {}).get("名称"), 300)
                payload = _opt_npb_csv_payload(item or {}, entries)
            else:
                name = _opt_text((item or {}).get("NAME"), 300)
                payload = _opt_npb_resolve_policy(item, entries)
            if not name:
                name = _opt_text(payload.get("NAME"), 300)
            if name in existing:
                _opt_job_add(job_id, name, "skip", "目标环境已存在同名策略，已跳过", "导入策略")
                continue
            if dry_run:
                _opt_job_add(job_id, name, "ok", "演练：名称和资源引用解析通过，未创建", "导入策略")
                continue
            _opt_npb_create(env, payload)
            existing.add(name)
            _opt_job_add(job_id, name, "ok", "已创建分发策略", "导入策略")
            if delay > 0:
                time.sleep(min(2.0, delay))
        except Exception as e:
            _opt_job_add(job_id, name or "未命名策略", "fail", str(e)[:400], "导入策略")


# ---- 云资源录入：按云平台 / 区域 / 可用区 / VPC / 子网批量创建云主机与网口
def _opt_cloud_options(env):
    defs = [
        ("domains", "/api/deepflow-server/v2/domains/"),
        ("regions", "/api/deepflow-server/v2/regions/"),
        ("azs", "/api/deepflow-server/v2/azs/"),
        ("epcs", "/api/deepflow-server/v2/epcs/"),
        ("subnets", "/api/deepflow-server/v2/subnets/"),
    ]
    rows = {}
    errors = []

    def one(item):
        key, path = item
        try:
            return key, _opt_df_rows(env, path), None
        except Exception as e:
            return key, [], str(e)[:300]

    with ThreadPoolExecutor(max_workers=5) as ex:
        for key, data, err in ex.map(one, defs):
            rows[key] = data
            if err:
                errors.append({"resource": key, "error": err})
    dom_idx = {}
    for r in rows["domains"]:
        for k in ("LCUUID", "ID"):
            if r.get(k) not in (None, ""):
                dom_idx[str(r.get(k))] = (r.get("NAME") or r.get("DISPLAY_NAME") or "")
    reg_idx = {}
    for r in rows["regions"]:
        for k in ("LCUUID", "ID"):
            if r.get(k) not in (None, ""):
                reg_idx[str(r.get(k))] = r.get("NAME") or r.get("LABEL") or ""
    az_idx = {}
    for r in rows["azs"]:
        for k in ("LCUUID", "ID"):
            if r.get(k) not in (None, ""):
                az_idx[str(r.get(k))] = r.get("NAME") or r.get("LABEL") or ""
    domains = []
    for r in rows["domains"]:
        if _res_int(r.get("TYPE")) == 23:
            continue
        did = r.get("LCUUID") or r.get("ID")
        if did in (None, ""):
            continue
        domains.append({
            "id": did, "name": r.get("NAME") or r.get("DISPLAY_NAME") or str(did),
            "type": r.get("TYPE"), "enabled": _res_int(r.get("ENABLED")) != 0,
        })
    regions = []
    for r in rows["regions"]:
        rid = r.get("LCUUID") or r.get("ID")
        if rid in (None, ""):
            continue
        doms = []
        for x in (r.get("DOMAIN_LCUUIDS") or []):
            if x not in (None, ""):
                doms.append(x)
        if r.get("DOMAIN") not in (None, ""):
            doms.append(r.get("DOMAIN"))
        regions.append({
            "id": rid, "name": r.get("NAME") or r.get("LABEL") or str(rid),
            "domains": list(dict.fromkeys(doms)),
        })
    azs = []
    for r in rows["azs"]:
        aid = r.get("LCUUID") or r.get("ID")
        if aid in (None, ""):
            continue
        azs.append({
            "id": aid, "name": r.get("NAME") or r.get("LABEL") or str(aid),
            "region": r.get("REGION") or "", "domain": r.get("DOMAIN") or "",
        })
    epcs = []
    for r in rows["epcs"]:
        eid = r.get("ID")
        if eid in (None, "", 0, "0"):
            continue
        epcs.append({
            "id": eid, "lcuuid": r.get("LCUUID") or "",
            "name": r.get("NAME") or str(eid),
            "domain": r.get("DOMAIN") or "", "region": r.get("REGION") or "",
            "az": r.get("AZ") or "", "subnets": r.get("SUBNETS") or [],
            "cidr": r.get("CIDR") or "", "subnet_count": r.get("SUBNET_COUNT"),
        })
    subnets = []
    for r in rows["subnets"]:
        sid = r.get("ID")
        if sid in (None, "", 0, "0"):
            continue
        subnets.append({
            "id": sid, "lcuuid": r.get("LCUUID") or "",
            "name": r.get("NAME") or str(sid),
            "epc_id": r.get("EPC_ID"), "epc_name": r.get("EPC_NAME") or "",
            "az": r.get("AZ") or "", "region": r.get("REGION") or "",
            "domain": r.get("DOMAIN") or "",
            "cidr": _res_networks(r) or r.get("CIDR") or "",
        })
    domains.sort(key=lambda x: str(x.get("name") or "").casefold())
    regions.sort(key=lambda x: str(x.get("name") or "").casefold())
    azs.sort(key=lambda x: str(x.get("name") or "").casefold())
    epcs.sort(key=lambda x: str(x.get("name") or "").casefold())
    subnets.sort(key=lambda x: str(x.get("name") or "").casefold())
    return {
        "environment": {"id": env.get("id"), "name": env.get("name") or env.get("id")},
        "domains": domains, "regions": regions, "azs": azs,
        "epcs": epcs, "subnets": subnets,
        "errors": errors, "generated_at": _opt_now_ms(),
    }


def _opt_cloud_find(items, value, label):
    for x in items or []:
        if str(x.get("id")) == str(value):
            return x
    raise ApiError("%s不存在或已被删除" % label)


def _opt_cloud_norm_mac(v):
    s = _opt_text(v, 40).replace("-", ":").lower()
    if not s or not re.match(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$", s):
        raise ApiError("MAC 格式无效（示例 00:00:00:00:00:01）")
    return s


def _opt_cloud_norm_ip(v):
    s = _opt_text(v, 80)
    try:
        return str(ipaddress.ip_address(s))
    except Exception:
        raise ApiError("IP 格式无效：%s" % s)


def _opt_cloud_post(env, path, payload, label):
    try:
        j = env_request(env, path, payload, method="POST")
    except Exception as e:
        raise ApiError("%s失败：%s" % (label, str(e)[:300]))
    if isinstance(j, dict):
        st = j.get("OPT_STATUS")
        if st and st != "SUCCESS":
            raise ApiError("%s失败：%s" % (
                label, str(j.get("DESCRIPTION") or j.get("ERROR_MESSAGE")
                           or j.get("OPT_STATUS_CH") or st)[:300]))
        return j
    return j


def _opt_cloud_import_worker(job_id, env, body):
    rows_in = body.get("rows")
    if not isinstance(rows_in, list) or not rows_in:
        raise ApiError("没有待录入的云主机 / IP")
    if len(rows_in) > 2000:
        raise ApiError("单次最多录入 2000 条，请分批执行")
    dry_run = _opt_as_bool(body.get("dry_run"), False)
    reuse = _opt_as_bool(body.get("reuse_existing_vm"), True)
    try:
        delay = max(0.0, min(5.0, float(body.get("delay_seconds") or 0.2)))
    except Exception:
        delay = 0.2
    ifname = _opt_text(body.get("ifname") or "eth0", 32) or "eth0"
    if not re.match(r"^[A-Za-z0-9_.:-]{1,32}$", ifname):
        raise ApiError("网卡名称格式无效")
    opts = _opt_cloud_options(env)
    domain = _opt_cloud_find(opts["domains"], body.get("domain_id"), "云平台")
    region = _opt_cloud_find(opts["regions"], body.get("region_id"), "区域")
    az = _opt_cloud_find(opts["azs"], body.get("az_id"), "可用区")
    epc = _opt_cloud_find(opts["epcs"], body.get("epc_id"), "VPC / EPC")
    subnet = _opt_cloud_find(opts["subnets"], body.get("subnet_id"), "子网")
    if region.get("domains") and str(domain.get("id")) not in [str(x) for x in region["domains"]]:
        raise ApiError("所选区域不属于该云平台")
    if az.get("region") and str(az.get("region")) != str(region.get("id")):
        raise ApiError("所选可用区不属于该区域")
    if epc.get("region") and str(epc.get("region")) != str(region.get("id")):
        raise ApiError("所选 VPC / EPC 不属于该区域")
    if epc.get("domain") and str(epc.get("domain")) != str(domain.get("id")):
        raise ApiError("所选 VPC / EPC 不属于该云平台")
    if str(subnet.get("epc_id")) != str(epc.get("id")):
        raise ApiError("所选子网不属于该 VPC / EPC")
    htype = 1
    try:
        htype = int(body.get("htype") or 1)
    except Exception:
        htype = 1
    rows = []
    seen_names = set()
    seen_ips = set()
    for idx, raw in enumerate(rows_in, 1):
        if not isinstance(raw, dict):
            raise ApiError("第 %d 行格式无效" % idx)
        name = _opt_text(raw.get("name"), 200)
        if not name or re.search(r"[\x00-\x1f]", name):
            raise ApiError("第 %d 行云主机名称无效" % idx)
        mac = _opt_cloud_norm_mac(raw.get("mac"))
        ip = _opt_cloud_norm_ip(raw.get("ip"))
        old_name = name.casefold()
        if old_name in seen_names:
            raise ApiError("批次内云主机名称重复：%s" % name)
        if ip in seen_ips:
            raise ApiError("批次内 IP 重复：%s" % ip)
        seen_names.add(old_name)
        seen_ips.add(ip)
        rows.append({"name": name, "ip": ip, "mac": mac})
    try:
        vms0 = _opt_df_rows(env, "/api/deepflow-server/v2/vms")
        vifs0 = _opt_df_rows(env, "/api/deepflow-server/v2/vinterfaces")
    except Exception as e:
        raise ApiError("读取现有云资源失败：%s" % str(e)[:300])
    existing_vms = {}
    for v in vms0:
        nm = _res_txt(v, "NAME", "HOSTNAME")
        if nm:
            existing_vms.setdefault(nm, []).append(v)
    existing_ips = set()
    for v in vifs0:
        for ip in (v.get("IPS") or []):
            existing_ips.add(str(ip))
    before_ids = set(str(v.get("ID")) for v in vms0)
    _opt_job_set(job_id, total=len(rows),
                 meta={"domain": domain.get("name"), "region": region.get("name"),
                       "az": az.get("name"), "epc": epc.get("name"),
                       "subnet": subnet.get("name"),
                       "dry_run": bool(dry_run)})
    results = {}

    def put(i, status, message, action=""):
        results[i] = (status, message, action)

    pending = []
    for idx, r in enumerate(rows):
        name, ip = r["name"], r["ip"]
        if ip in existing_ips:
            put(idx, "skip", "IP %s 已存在网卡，跳过" % ip, "录入网口")
            continue
        olds = existing_vms.get(name)
        if olds and not reuse:
            put(idx, "skip", "云主机已存在，未复用（已关闭复用选项）", "创建云主机")
            continue
        if dry_run:
            if olds:
                put(idx, "ok", "演练：复用已存在云主机，并创建网口 %s / %s" % (ip, r["mac"]),
                    "复用云主机+网口")
            else:
                put(idx, "ok", "演练：创建云主机与网口 %s / %s" % (ip, r["mac"]),
                    "创建云主机+网口")
            continue
        pending.append(idx)

    # 第一阶段：创建不存在的云主机；已存在的按复用处理。
    new_names = []
    created_names = {}
    for idx in pending:
        r = rows[idx]
        olds = existing_vms.get(r["name"])
        if olds:
            try:
                vid = max(olds, key=lambda x: int(x.get("ID") or 0)).get("ID")
            except Exception:
                vid = olds[0].get("ID")
            if vid in (None, ""):
                put(idx, "fail", "已存在云主机但没有可用 ID", "复用云主机")
            else:
                r["vm_id"] = vid
                r["reused"] = True
            continue
        payload = {
            "NAME": r["name"], "REGION": region.get("id"),
            "AZ": az.get("id"), "DOMAIN": domain.get("id"),
            "EPC_ID": epc.get("id"), "HTYPE": htype,
        }
        try:
            j = _opt_cloud_post(env, "/api/deepflow-server/v2/vms", payload, "创建云主机")
            data = j.get("DATA") if isinstance(j, dict) else None
            vid = data.get("ID") if isinstance(data, dict) else None
            if vid not in (None, ""):
                r["vm_id"] = vid
            else:
                new_names.append(idx)
            r["created"] = True
            r["vm_name"] = r["name"]
        except Exception as e:
            put(idx, "fail", str(e)[:400], "创建云主机")
            continue
        if delay > 0:
            time.sleep(min(2.0, delay))

    # 云主机创建接口未返回 ID 时，重新拉一次列表，按「新增且同名」定位。
    if new_names:
        locate = {}
        for attempt in range(4):
            try:
                vms1 = _opt_df_rows(env, "/api/deepflow-server/v2/vms")
                for v in vms1:
                    if str(v.get("ID")) in before_ids:
                        continue
                    nm = _res_txt(v, "NAME", "HOSTNAME")
                    if not nm:
                        continue
                    old = locate.get(nm)
                    if old is None or int(v.get("ID") or 0) > int(old.get("ID") or 0):
                        locate[nm] = v
            except Exception:
                pass
            missing = [i for i in new_names if rows[i]["name"] not in locate]
            if not missing:
                break
            time.sleep(0.8)
        for idx in new_names:
            v = locate.get(rows[idx]["name"])
            if v and v.get("ID") not in (None, ""):
                rows[idx]["vm_id"] = v.get("ID")
            else:
                put(idx, "fail", "云主机创建请求成功，但未在资源清单中找到新 ID；"
                                  "请稍后刷新资源确认，避免重复创建", "创建云主机")

    # 第二阶段：创建网口。
    for idx in pending:
        if idx in results:
            continue
        r = rows[idx]
        vid = r.get("vm_id")
        if vid in (None, ""):
            put(idx, "fail", "未取得云主机 ID，无法创建网口", "创建网口")
            continue
        payload = {
            "DEVICE_ID": vid, "DEVICE_TYPE": 1,
            "SUBNET_ID": subnet.get("id"), "IPS": [r["ip"]],
            "MAC": r["mac"], "NAME": ifname,
        }
        try:
            _opt_cloud_post(env, "/api/deepflow-server/v2/vinterfaces", payload, "创建网口")
            msg = ("复用云主机" if r.get("reused") else "创建云主机") + \
                  "并创建网口 %s / %s" % (r["ip"], r["mac"])
            put(idx, "ok", msg, "创建/复用云主机+网口")
        except Exception as e:
            if r.get("created"):
                msg = "云主机已创建，但网口创建失败：%s" % str(e)[:300]
            else:
                msg = str(e)[:400]
            put(idx, "fail", msg, "创建网口")
        if delay > 0:
            time.sleep(min(2.0, delay))
    for idx, r in enumerate(rows):
        st, msg, action = results.get(idx, ("fail", "未处理", ""))
        _opt_job_add(job_id, "%s / %s" % (r["name"], r["ip"]), st, msg, action)
    if not dry_run:
        with _RES_CACHE_LOCK:
            _RES_CACHE.pop(env.get("id"), None)
        with _INV_CACHE_LOCK:
            for k in [k for k in _INV_CACHE if k and k[0] == env.get("id")]:
                _INV_CACHE.pop(k, None)


# ---- 云资源 CSV 全量录入：复用云平台，按需创建区域 / 可用区 / VPC / 子网 / 云主机 / 网口
_OPT_CLOUD_CSV_COLUMNS = (
    ("云平台", "domain"),
    ("区域", "region"),
    ("可用区", "az"),
    ("VPC", "epc"),
    ("子网", "subnet"),
    ("子网CIDR", "cidr"),
    ("云主机", "vm"),
    ("IP", "ip"),
    ("MAC", "mac"),
    ("网卡名称", "ifname"),
    ("云主机类型", "htype"),
    ("子网类型", "net_type"),
    ("子网是否VIP", "is_vip"),
)
_OPT_CLOUD_CSV_LABELS = dict((field, label) for label, field in _OPT_CLOUD_CSV_COLUMNS)
_OPT_CLOUD_CSV_REQUIRED = ("domain", "region", "az", "epc", "subnet", "vm", "ip", "mac")
_OPT_CLOUD_CSV_ALIASES = {}
for _label, _field in _OPT_CLOUD_CSV_COLUMNS:
    _aliases = set([_label, _field.upper()])
    if _label.casefold() != _field.upper().casefold():
        _aliases.add("%s(%s)" % (_label, _field.upper()))
        _aliases.add("%s（%s）" % (_label, _field.upper()))
    for _alias in _aliases:
        _OPT_CLOUD_CSV_ALIASES[_alias] = _field
_OPT_CLOUD_CSV_ALIASES.update({
    "云平台名称": "domain", "区域名称": "region", "可用区名称": "az",
    "VPC名称": "epc", "EPC名称": "epc", "VPC / EPC": "epc", "VPC/EPC": "epc",
    "VPC（EPC）": "epc", "EPC": "epc",
    "子网名称": "subnet", "子网网段": "cidr", "CIDR": "cidr", "NETS": "cidr",
    "云主机名称": "vm", "云服务器": "vm", "云服务器名称": "vm", "VM名称": "vm",
    "IP地址": "ip", "IPS": "ip", "MAC地址": "mac",
    "网卡": "ifname", "网卡名": "ifname", "IFNAME": "ifname",
    "HTYPE": "htype", "NET_TYPE": "net_type", "IS_VIP": "is_vip",
})
_OPT_CLOUD_CSV_ALIASES_CI = dict(
    (k.casefold(), v) for k, v in _OPT_CLOUD_CSV_ALIASES.items())
_OPT_CLOUD_CSV_PATHS = (
    ("domains", "/api/deepflow-server/v2/domains/", "云平台"),
    ("regions", "/api/deepflow-server/v2/regions/", "区域"),
    ("azs", "/api/deepflow-server/v2/azs/", "可用区"),
    ("epcs", "/api/deepflow-server/v2/epcs/", "VPC / EPC"),
    ("subnets", "/api/deepflow-server/v2/subnets/", "子网"),
    ("vms", "/api/deepflow-server/v2/vms", "云主机"),
    ("vifs", "/api/deepflow-server/v2/vinterfaces", "网口"),
)
_OPT_CLOUD_KINDS = ("domains", "regions", "azs", "epcs", "subnets", "vms", "vifs")


def _opt_cloud_txt(v):
    return str(v if v is not None else "").strip()


def _opt_cloud_name_match(row, value):
    return _opt_cloud_txt(row.get("NAME")).casefold() == _opt_cloud_txt(value).casefold()


def _opt_cloud_id_match(row, value):
    v = _opt_cloud_txt(value).casefold()
    if not v:
        return False
    for k in ("LCUUID", "ID"):
        if _opt_cloud_txt(row.get(k)).casefold() == v:
            return True
    return False


def _opt_cloud_idnum(row):
    try:
        return int(row.get("ID") or 0)
    except Exception:
        return 0


def _opt_cloud_ukey(row):
    return _opt_cloud_txt(row.get("LCUUID")) or _opt_cloud_txt(row.get("ID"))


def _opt_cloud_num(v):
    s = _opt_cloud_txt(v)
    if not s:
        return ""
    try:
        return int(s)
    except Exception:
        return s


def _opt_cloud_parent_ok(row, **expected):
    for k, v in expected.items():
        ev = _opt_cloud_txt(v).casefold()
        rv = _opt_cloud_txt(row.get(k)).casefold()
        if ev and rv and ev != rv:
            return False
    return True


def _opt_cloud_idx_add(index, key, row):
    if key is None:
        return
    index.setdefault(key, []).append(row)


def _opt_cloud_build_index(state):
    idx = {}
    for kind in _OPT_CLOUD_KINDS:
        idx[kind + "_name"] = {}
        idx[kind + "_id"] = {}
    idx["vifs_ip"] = {}
    idx["vifs_mac"] = {}
    idx["vifs_dev_name"] = {}
    for kind in _OPT_CLOUD_KINDS:
        for r in state[kind]:
            name = _opt_cloud_txt(r.get("NAME")).casefold()
            if name:
                _opt_cloud_idx_add(idx[kind + "_name"], name, r)
            for k in ("LCUUID", "ID"):
                v = _opt_cloud_txt(r.get(k)).casefold()
                if v:
                    idx[kind + "_id"][v] = r
    for r in state["vifs"]:
        for ip in _opt_cloud_vif_ips(r):
            _opt_cloud_idx_add(idx["vifs_ip"], ip, r)
        mac = _opt_cloud_mac_soft(r.get("MAC"))
        if mac:
            _opt_cloud_idx_add(idx["vifs_mac"], mac, r)
        dev = _opt_cloud_txt(r.get("DEVICE_ID"))
        nm = _opt_cloud_txt(r.get("NAME"))
        if dev and nm:
            _opt_cloud_idx_add(idx["vifs_dev_name"], (dev, nm.casefold()), r)
    return idx


def _opt_cloud_state_add(state, kind, row):
    if not row:
        return
    ukey = _opt_cloud_ukey(row)
    if ukey and ukey in state["known"][kind]:
        return
    state[kind].append(row)
    if ukey:
        state["known"][kind].add(ukey)
    idx = state["index"]
    name = _opt_cloud_txt(row.get("NAME")).casefold()
    if name:
        _opt_cloud_idx_add(idx[kind + "_name"], name, row)
    for k in ("LCUUID", "ID"):
        v = _opt_cloud_txt(row.get(k)).casefold()
        if v:
            idx[kind + "_id"][v] = row
    if kind == "vifs":
        for ip in _opt_cloud_vif_ips(row):
            _opt_cloud_idx_add(idx["vifs_ip"], ip, row)
        mac = _opt_cloud_mac_soft(row.get("MAC"))
        if mac:
            _opt_cloud_idx_add(idx["vifs_mac"], mac, row)
        dev = _opt_cloud_txt(row.get("DEVICE_ID"))
        nm = _opt_cloud_txt(row.get("NAME"))
        if dev and nm:
            _opt_cloud_idx_add(idx["vifs_dev_name"], (dev, nm.casefold()), row)


def _opt_cloud_find_one(state, kind, value, label, parent_ok=None):
    v = _opt_cloud_txt(value)
    if not v:
        return None, 0, []
    idx = state["index"]
    r = idx.get(kind + "_id", {}).get(v.casefold())
    if r:
        if parent_ok and not parent_ok(r):
            raise ApiError("%s %s 已存在，但属于其他父级，不能复用" % (label, v))
        return r, 1, []
    hits = idx.get(kind + "_name", {}).get(v.casefold(), [])
    if not hits:
        return None, 0, []
    if parent_ok:
        same = [x for x in hits if parent_ok(x)]
        others = [x for x in hits if not parent_ok(x)]
        if same:
            return max(same, key=_opt_cloud_idnum), len(same), others
        return None, 0, others
    return max(hits, key=_opt_cloud_idnum), len(hits), []


def _opt_cloud_find_domain(state, value):
    v = _opt_cloud_txt(value)
    idx = state["index"]
    r = idx["domains_id"].get(v.casefold())
    if r:
        return r
    hits = idx["domains_name"].get(v.casefold(), [])
    if not hits:
        raise ApiError("云平台 %s 不存在；DeepFlow 创建云平台需要类型、凭据或同步配置，"
                       "请先在 DeepFlow 中创建云平台" % v)
    if len(hits) > 1:
        raise ApiError("云平台名称 %s 不唯一（匹配到 %d 个），请改用云平台 LCUUID"
                       % (v, len(hits)))
    return hits[0]


def _opt_cloud_vif_ips(row):
    raw = row.get("IPS")
    if isinstance(raw, (list, tuple)):
        return [_opt_cloud_txt(x) for x in raw if _opt_cloud_txt(x)]
    s = _opt_cloud_txt(raw)
    return [s] if s else []


def _opt_cloud_mac_soft(v):
    return _opt_cloud_txt(v).replace("-", ":").lower()


def _opt_cloud_vif_desc(row):
    parts = []
    for k, label in (("DEVICE_NAME", "云主机"), ("DEVICE_ID", "DEVICE_ID"),
                     ("SUBNET_NAME", "子网"), ("SUBNET_ID", "SUBNET_ID")):
        v = _opt_cloud_txt(row.get(k))
        if v:
            parts.append("%s=%s" % (label, v))
    ips = _opt_cloud_vif_ips(row)
    if ips:
        parts.append("IP=" + ",".join(ips))
    mac = _opt_cloud_mac_soft(row.get("MAC"))
    if mac:
        parts.append("MAC=" + mac)
    name = _opt_cloud_txt(row.get("NAME"))
    if name:
        parts.append("网卡=" + name)
    return " / ".join(parts) or "未知"


def _opt_cloud_vif_match(row, subnet_id, ip, mac, device_id, ifname):
    if _opt_cloud_txt(row.get("SUBNET_ID")) != _opt_cloud_txt(subnet_id):
        return False
    if ip not in _opt_cloud_vif_ips(row):
        return False
    if _opt_cloud_mac_soft(row.get("MAC")) != _opt_cloud_mac_soft(mac):
        return False
    if device_id not in (None, ""):
        rdev = _opt_cloud_txt(row.get("DEVICE_ID"))
        if rdev and rdev != _opt_cloud_txt(device_id):
            return False
    rname = _opt_cloud_txt(row.get("NAME"))
    if rname and ifname and rname.casefold() != ifname.casefold():
        return False
    return True


def _opt_cloud_check_vif(state, subnet_id, ip, mac, device_id, ifname):
    idx = state["index"]
    candidates = []
    seen = set()
    for r in idx.get("vifs_ip", {}).get(ip, []):
        if id(r) not in seen:
            seen.add(id(r))
            candidates.append(r)
    for r in idx.get("vifs_mac", {}).get(_opt_cloud_mac_soft(mac), []):
        if id(r) not in seen:
            seen.add(id(r))
            candidates.append(r)
    can_reuse = bool(_opt_cloud_txt(subnet_id)) and bool(_opt_cloud_txt(device_id))
    exact = []
    for r in candidates:
        ip_hit = ip in _opt_cloud_vif_ips(r)
        mac_hit = bool(mac) and _opt_cloud_mac_soft(r.get("MAC")) == _opt_cloud_mac_soft(mac)
        if can_reuse and _opt_cloud_vif_match(r, subnet_id, ip, mac, device_id, ifname):
            exact.append(r)
            continue
        if ip_hit and mac_hit and _opt_cloud_txt(r.get("SUBNET_ID")) == _opt_cloud_txt(subnet_id):
            rdev = _opt_cloud_txt(r.get("DEVICE_ID"))
            if not device_id or not rdev or rdev == _opt_cloud_txt(device_id):
                return None, "网口 %s / %s 已存在，但网卡名称为 %s，与输入 %s 不一致（%s）" % (
                    ip, mac, _opt_cloud_txt(r.get("NAME")) or "空", ifname,
                    _opt_cloud_vif_desc(r))
        if ip_hit:
            return None, "IP %s 已被其他网口占用（%s）" % (ip, _opt_cloud_vif_desc(r))
        if mac_hit:
            return None, "MAC %s 已被其他网口占用（%s）" % (mac, _opt_cloud_vif_desc(r))
    if len(exact) > 1:
        return None, "存在 %d 个相同 IP / MAC 的网口，无法确定复用哪一个" % len(exact)
    if exact:
        target = exact[0]
        if device_id and ifname:
            for r in idx.get("vifs_dev_name", {}).get(
                    (_opt_cloud_txt(device_id), ifname.casefold()), []):
                if r is target:
                    continue
                return None, "云主机已存在同名网卡 %s（%s），请为新增网卡指定不同名称" % (
                    ifname, _opt_cloud_vif_desc(r))
        return target, None
    if device_id and ifname:
        for r in idx.get("vifs_dev_name", {}).get(
                (_opt_cloud_txt(device_id), ifname.casefold()), []):
            return None, "云主机已存在同名网卡 %s（%s），请为新增网卡指定不同名称" % (
                ifname, _opt_cloud_vif_desc(r))
    return None, None


def _opt_cloud_subnet_cidrs(row):
    raw = row.get("NETS")
    out = []
    if isinstance(raw, (list, tuple)):
        for n in raw:
            if isinstance(n, dict):
                p = _opt_cloud_txt(n.get("PREFIX"))
                mask = n.get("NETMASK")
                if p:
                    s = "%s/%s" % (p, mask) if mask not in (None, "") else p
                    try:
                        out.append(str(ipaddress.ip_network(s, strict=False)))
                    except Exception:
                        out.append(s)
            else:
                s = _opt_cloud_txt(n)
                if s:
                    try:
                        out.append(str(ipaddress.ip_network(s, strict=False)))
                    except Exception:
                        out.append(s)
    elif raw:
        s = _opt_cloud_txt(raw)
        try:
            out.append(str(ipaddress.ip_network(s, strict=False)))
        except Exception:
            out.append(s)
    return list(dict.fromkeys(out))


def _opt_cloud_synth(kind, key, name, **kw):
    ident = "dry:%s:%s" % (kind, key)
    row = {"ID": ident, "LCUUID": ident, "NAME": name, "_dry": True}
    row.update(kw)
    return row


def _opt_cloud_already_exists(msg):
    s = str(msg or "").lower()
    return "already exist" in s or "已存在" in s


def _opt_cloud_candidates(data):
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        return [data]
    return []


def _opt_cloud_create_locate(env, path, payload, list_path, label, match, known,
                             require_lcuuid=True, require_id=False):
    def usable(row):
        if not row:
            return False
        if require_lcuuid and not _opt_cloud_txt(row.get("LCUUID")):
            return False
        if require_id and not _opt_cloud_txt(row.get("ID")):
            return False
        return bool(_opt_cloud_ukey(row))

    def pick(rows):
        hits = [r for r in rows if match(r)]
        if not hits:
            return None, False
        new = [r for r in hits if _opt_cloud_ukey(r) not in known]
        if new:
            return max(new, key=_opt_cloud_idnum), True
        return max(hits, key=_opt_cloud_idnum), False

    try:
        j = _opt_cloud_post(env, path, payload, label)
        data = j.get("DATA") if isinstance(j, dict) else j
        row, created = pick(_opt_cloud_candidates(data))
        if usable(row):
            return row, created
    except ApiError as e:
        if not _opt_cloud_already_exists(str(e)):
            raise
    last = None
    for _attempt in range(4):
        try:
            rows = _opt_df_rows(env, list_path)
        except Exception:
            rows = []
        row, created = pick(rows)
        if usable(row):
            return row, created
        if row:
            last = row
        time.sleep(0.5)
    if usable(last):
        return last, False
    raise ApiError("%s请求成功，但未在资源清单中找到新资源；请稍后刷新确认" % label)


def _opt_cloud_create_region(env, state, name):
    return _opt_cloud_create_locate(
        env, "/api/deepflow-server/v2/regions", {"NAME": name},
        "/api/deepflow-server/v2/regions/", "创建区域",
        lambda r: _opt_cloud_name_match(r, name), state["known"]["regions"])


def _opt_cloud_create_az(env, state, name, region, domain):
    payload = {"NAME": name, "REGION": _opt_cloud_txt(region.get("LCUUID")),
               "DOMAIN": _opt_cloud_txt(domain.get("LCUUID"))}
    row, created = _opt_cloud_create_locate(
        env, "/api/deepflow-server/v2/azs", payload,
        "/api/deepflow-server/v2/azs/", "创建可用区",
        lambda r: _opt_cloud_name_match(r, name) and _opt_cloud_parent_ok(
            r, REGION=region.get("LCUUID"), DOMAIN=domain.get("LCUUID")),
        state["known"]["azs"])
    if not _opt_cloud_txt(row.get("REGION")):
        row["REGION"] = region.get("LCUUID")
    if not _opt_cloud_txt(row.get("DOMAIN")):
        row["DOMAIN"] = domain.get("LCUUID")
    if not _opt_cloud_txt(row.get("REGION_NAME")):
        row["REGION_NAME"] = region.get("NAME")
    if not _opt_cloud_txt(row.get("DOMAIN_NAME")):
        row["DOMAIN_NAME"] = domain.get("NAME")
    return row, created


def _opt_cloud_create_epc(env, state, name, region, domain):
    payload = {"NAME": name, "REGION": _opt_cloud_txt(region.get("LCUUID")),
               "DOMAIN": _opt_cloud_txt(domain.get("LCUUID"))}
    row, created = _opt_cloud_create_locate(
        env, "/api/deepflow-server/v2/epcs", payload,
        "/api/deepflow-server/v2/epcs/", "创建 VPC",
        lambda r: _opt_cloud_name_match(r, name) and _opt_cloud_parent_ok(
            r, REGION=region.get("LCUUID"), DOMAIN=domain.get("LCUUID")),
        state["known"]["epcs"], require_id=True)
    if not _opt_cloud_txt(row.get("REGION")):
        row["REGION"] = region.get("LCUUID")
    if not _opt_cloud_txt(row.get("DOMAIN")):
        row["DOMAIN"] = domain.get("LCUUID")
    if not _opt_cloud_txt(row.get("REGION_NAME")):
        row["REGION_NAME"] = region.get("NAME")
    if not _opt_cloud_txt(row.get("DOMAIN_NAME")):
        row["DOMAIN_NAME"] = domain.get("NAME")
    return row, created


def _opt_cloud_create_subnet(env, state, row, region, az, epc):
    payload = {
        "NAME": row["subnet"],
        "REGION": _opt_cloud_txt(region.get("LCUUID")),
        "AZ": _opt_cloud_txt(az.get("LCUUID")),
        "EPC_ID": _opt_cloud_num(epc.get("ID")),
        "NET_TYPE": row["net_type"],
        "NETS": list(row["cidrs"]),
        "IS_VIP": row["is_vip"],
    }
    sub, created = _opt_cloud_create_locate(
        env, "/api/deepflow-server/v2/subnets", payload,
        "/api/deepflow-server/v2/subnets/", "创建子网",
        lambda r: _opt_cloud_name_match(r, row["subnet"]) and _opt_cloud_parent_ok(
            r, EPC_ID=epc.get("ID")),
        state["known"]["subnets"], require_id=True)
    if not _opt_cloud_txt(sub.get("EPC_ID")):
        sub["EPC_ID"] = epc.get("ID")
    if not _opt_cloud_txt(sub.get("AZ")):
        sub["AZ"] = az.get("LCUUID")
    if not _opt_cloud_txt(sub.get("REGION")):
        sub["REGION"] = region.get("LCUUID")
    if not _opt_cloud_txt(sub.get("EPC_NAME")):
        sub["EPC_NAME"] = epc.get("NAME")
    if not _opt_cloud_txt(sub.get("AZ_NAME")):
        sub["AZ_NAME"] = az.get("NAME")
    if not _opt_cloud_txt(sub.get("REGION_NAME")):
        sub["REGION_NAME"] = region.get("NAME")
    if not sub.get("NETS"):
        sub["NETS"] = list(row["cidrs"])
    return sub, created


def _opt_cloud_create_vm(env, state, row, domain, region, az, epc):
    payload = {
        "NAME": row["vm"],
        "REGION": _opt_cloud_txt(region.get("LCUUID")),
        "DOMAIN": _opt_cloud_txt(domain.get("LCUUID")),
        "AZ": _opt_cloud_txt(az.get("LCUUID")),
        "EPC_ID": _opt_cloud_num(epc.get("ID")),
        "HTYPE": row["htype"],
    }
    vm, created = _opt_cloud_create_locate(
        env, "/api/deepflow-server/v2/vms", payload,
        "/api/deepflow-server/v2/vms", "创建云主机",
        lambda r: _opt_cloud_name_match(r, row["vm"]) and _opt_cloud_parent_ok(
            r, DOMAIN=domain.get("LCUUID"), REGION=region.get("LCUUID"),
            AZ=az.get("LCUUID"), EPC_ID=epc.get("ID")),
        state["known"]["vms"], require_id=True)
    if not _opt_cloud_txt(vm.get("DOMAIN")):
        vm["DOMAIN"] = domain.get("LCUUID")
    if not _opt_cloud_txt(vm.get("REGION")):
        vm["REGION"] = region.get("LCUUID")
    if not _opt_cloud_txt(vm.get("AZ")):
        vm["AZ"] = az.get("LCUUID")
    if not _opt_cloud_txt(vm.get("EPC_ID")):
        vm["EPC_ID"] = epc.get("ID")
    if not _opt_cloud_txt(vm.get("DOMAIN_NAME")):
        vm["DOMAIN_NAME"] = domain.get("NAME")
    if not _opt_cloud_txt(vm.get("REGION_NAME")):
        vm["REGION_NAME"] = region.get("NAME")
    if not _opt_cloud_txt(vm.get("AZ_NAME")):
        vm["AZ_NAME"] = az.get("NAME")
    if not _opt_cloud_txt(vm.get("EPC_NAME")):
        vm["EPC_NAME"] = epc.get("NAME")
    return vm, created


def _opt_cloud_create_vif(env, payload, known):
    def find_in(rows):
        for r in rows:
            if _opt_cloud_vif_match(
                    r, payload.get("SUBNET_ID"), payload["IPS"][0], payload["MAC"],
                    payload.get("DEVICE_ID"), payload.get("NAME")):
                return r
        return None
    try:
        j = _opt_cloud_post(env, "/api/deepflow-server/v2/vinterfaces", payload, "创建网口")
        data = j.get("DATA") if isinstance(j, dict) else j
        r = find_in(_opt_cloud_candidates(data))
        if r:
            ukey = _opt_cloud_ukey(r)
            return r, (ukey not in known if ukey else True)
        return {
            "ID": "", "LCUUID": "",
            "DEVICE_ID": payload.get("DEVICE_ID"), "DEVICE_TYPE": payload.get("DEVICE_TYPE"),
            "SUBNET_ID": payload.get("SUBNET_ID"), "IPS": list(payload.get("IPS") or []),
            "MAC": payload.get("MAC"), "NAME": payload.get("NAME"),
            "_synthetic": True,
        }, True
    except ApiError as e:
        if not _opt_cloud_already_exists(str(e)):
            raise
        rows = _opt_df_rows(env, "/api/deepflow-server/v2/vinterfaces")
        r = find_in(rows)
        if r:
            return r, False
        raise


def _opt_cloud_csv_headers(headers):
    hmap = {}
    unknown = []
    for h in headers:
        if not h:
            continue
        field = _OPT_CLOUD_CSV_ALIASES_CI.get(h.casefold())
        if not field:
            unknown.append(h)
            continue
        if field in hmap:
            raise ApiError("CSV 列重复：%s 与 %s 都对应 %s" % (hmap[field], h, field))
        hmap[field] = h
    if unknown:
        raise ApiError("CSV 存在无法识别的列：%s；请使用 CSV 模板" % "、".join(unknown))
    missing = [_OPT_CLOUD_CSV_LABELS[f] for f in _OPT_CLOUD_CSV_REQUIRED if f not in hmap]
    if missing:
        raise ApiError("CSV 缺少必需列：%s" % "、".join(missing))
    return hmap


def _opt_cloud_csv_int(text, default, minv, maxv, label, line):
    s = _opt_cloud_txt(text)
    if not s:
        return default
    try:
        n = int(s, 10)
    except Exception:
        raise ApiError("第 %d 行：%s 必须是整数：%s" % (line, label, s))
    if n < minv or n > maxv:
        raise ApiError("第 %d 行：%s 必须在 %d-%d 之间：%s" % (line, label, minv, maxv, s))
    return n


def _opt_cloud_csv_cidrs(text, line):
    s = _opt_cloud_txt(text)
    if not s:
        return []
    out = []
    for part in re.split(r"[,;\s]+", s):
        if not part:
            continue
        try:
            out.append(str(ipaddress.ip_network(part, strict=False)))
        except Exception:
            raise ApiError("第 %d 行：子网CIDR 格式无效：%s" % (line, part))
    return list(dict.fromkeys(out))


def _opt_cloud_csv_parse(text):
    t = str(text or "").lstrip("\ufeff").strip()
    if not t:
        raise ApiError("CSV 内容为空")
    if t[0] in "[{":
        raise ApiError("仅支持 CSV 格式，请使用 CSV 模板或上传 .csv 文件")
    headers, rows = _opt_npb_csv_read(t)
    hmap = _opt_cloud_csv_headers(headers)
    out = []
    for idx, raw in enumerate(rows, start=1):
        row = {}
        for field, header in hmap.items():
            row[field] = _opt_cloud_txt(raw.get(header))
        if not any(row.values()):
            continue
        for field in _OPT_CLOUD_CSV_REQUIRED:
            if not row.get(field):
                raise ApiError("第 %d 行：%s 不能为空" % (idx, _OPT_CLOUD_CSV_LABELS[field]))
        for field in ("domain", "region", "az", "epc", "subnet", "vm"):
            if re.search(r"[\x00-\x1f]", row.get(field) or ""):
                raise ApiError("第 %d 行：%s 含有控制字符" % (idx, _OPT_CLOUD_CSV_LABELS[field]))
        try:
            row["ip"] = _opt_cloud_norm_ip(row["ip"])
            row["mac"] = _opt_cloud_norm_mac(row["mac"])
        except ApiError as e:
            raise ApiError("第 %d 行：%s" % (idx, e))
        row["ifname"] = row.get("ifname") or "eth0"
        if not re.match(r"^[A-Za-z0-9_.:-]{1,32}$", row["ifname"]):
            raise ApiError("第 %d 行：网卡名称格式无效（最多 32 个字母 / 数字 / . _ : -）" % idx)
        row["htype"] = _opt_cloud_csv_int(row.get("htype"), 1, 1, 6, "云主机类型", idx)
        raw_net_type = _opt_cloud_txt(row.get("net_type"))
        if raw_net_type in ("内网", "LAN", "lan"):
            row["net_type"] = 4
        elif raw_net_type in ("外网", "WAN", "wan"):
            row["net_type"] = 3
        else:
            row["net_type"] = _opt_cloud_csv_int(
                raw_net_type, 4, 3, 4, "子网类型", idx)
        raw_vip = _opt_cloud_txt(row.get("is_vip"))
        if raw_vip == "是":
            row["is_vip"] = 1
        elif raw_vip == "否":
            row["is_vip"] = 0
        else:
            row["is_vip"] = 1 if _opt_as_bool(raw_vip, False) else 0
        row["cidrs"] = _opt_cloud_csv_cidrs(row.get("cidr"), idx)
        row["line"] = idx
        out.append(row)
    if not out:
        raise ApiError("CSV 没有数据行")
    if len(out) > 2000:
        raise ApiError("单次最多录入 2000 行，请分批执行")
    seen = {}
    for row in out:
        sig = (
            row["ip"], row["mac"], row["domain"].casefold(), row["region"].casefold(),
            row["az"].casefold(), row["epc"].casefold(), row["subnet"].casefold(),
            row["vm"].casefold(), row["ifname"].casefold(),
        )
        for key, label in ((row["ip"], "IP"), (row["mac"], "MAC")):
            old = seen.get((label, key))
            if old is not None and old[0] != sig:
                raise ApiError("第 %d 行与第 %d 行 %s %s 重复，"
                               "但所属层级 / 云主机 / 网卡不同" % (
                                   row["line"], old[1], label, key))
            if old is None:
                seen[(label, key)] = (sig, row["line"])
    subnet_specs = {}
    vm_specs = {}
    for row in out:
        skey = (row["domain"].casefold(), row["region"].casefold(),
                row["az"].casefold(), row["epc"].casefold(),
                row["subnet"].casefold())
        spec = (row["net_type"], row["is_vip"])
        if skey in subnet_specs:
            old_spec, old_line, old_cidrs = subnet_specs[skey]
            if old_spec != spec:
                raise ApiError("第 %d 行与第 %d 行子网 %s 的类型 / VIP 不一致" % (
                    row["line"], old_line, row["subnet"]))
            if row["cidrs"] and old_cidrs and set(row["cidrs"]) != old_cidrs:
                raise ApiError("第 %d 行与第 %d 行子网 %s 的 CIDR 不一致" % (
                    row["line"], old_line, row["subnet"]))
            if row["cidrs"]:
                subnet_specs[skey] = (old_spec, old_line, set(row["cidrs"]))
        else:
            subnet_specs[skey] = (spec, row["line"], set(row["cidrs"]))
        vkey = skey + (row["vm"].casefold(),)
        if vkey in vm_specs and vm_specs[vkey][0] != row["htype"]:
            raise ApiError("第 %d 行与第 %d 行云主机 %s 的类型不一致" % (
                row["line"], vm_specs[vkey][1], row["vm"]))
        if vkey not in vm_specs:
            vm_specs[vkey] = (row["htype"], row["line"])
    return out


def _opt_cloud_csv_state(env):
    def one(item):
        key, path, label = item
        try:
            return key, _opt_df_rows(env, path), None
        except Exception as e:
            return key, [], "%s：%s" % (label, str(e)[:300])
    state = {}
    errors = []
    with ThreadPoolExecutor(max_workers=7) as ex:
        for key, rows, err in ex.map(one, _OPT_CLOUD_CSV_PATHS):
            state[key] = rows
            if err:
                errors.append(err)
    if errors:
        raise ApiError("读取现有云资源失败：" + "；".join(errors))
    state["known"] = {}
    for kind in _OPT_CLOUD_KINDS:
        state["known"][kind] = set(
            _opt_cloud_ukey(r) for r in state[kind] if _opt_cloud_ukey(r))
    state["index"] = _opt_cloud_build_index(state)
    return state


def _opt_cloud_csv_sim_state(state):
    sim = {}
    for kind in _OPT_CLOUD_KINDS:
        sim[kind] = list(state[kind])
    sim["known"] = dict((kind, set(state["known"][kind])) for kind in _OPT_CLOUD_KINDS)
    sim["index"] = _opt_cloud_build_index(sim)
    return sim


def _opt_cloud_csv_plan(row, state, domain):
    warnings = []
    domain_lcuuid = _opt_cloud_txt(domain.get("LCUUID"))
    region, n, _others = _opt_cloud_find_one(state, "regions", row["region"], "区域")
    if region:
        if n > 1:
            warnings.append("同名区域 %d 个，复用 ID 最大的一条" % n)
        region_lcuuid = _opt_cloud_txt(region.get("LCUUID"))
        raw_doms = region.get("DOMAIN_LCUUIDS")
        if isinstance(raw_doms, (list, tuple)):
            dom_ids = [_opt_cloud_txt(x) for x in raw_doms if _opt_cloud_txt(x)]
        else:
            dom_ids = [_opt_cloud_txt(raw_doms)] if _opt_cloud_txt(raw_doms) else []
        if dom_ids and domain_lcuuid and domain_lcuuid not in dom_ids:
            warnings.append("区域 %s 未关联云平台 %s，将按名称继续创建下级资源" % (
                _opt_cloud_txt(region.get("NAME")) or row["region"],
                _opt_cloud_txt(domain.get("NAME")) or row["domain"]))
    else:
        region_lcuuid = ""

    if region:
        az, n, others = _opt_cloud_find_one(
            state, "azs", row["az"], "可用区",
            parent_ok=lambda r: _opt_cloud_parent_ok(
                r, REGION=region_lcuuid, DOMAIN=domain_lcuuid))
        if az and n > 1:
            warnings.append("同名可用区 %d 个，复用 ID 最大的一条" % n)
        if not az and others:
            warnings.append("同名可用区已存在于其他区域 / 云平台，本次在指定父级下新建")
    else:
        az, n, others = None, 0, []

    if region:
        epc, n, others = _opt_cloud_find_one(
            state, "epcs", row["epc"], "VPC",
            parent_ok=lambda r: _opt_cloud_parent_ok(
                r, REGION=region_lcuuid, DOMAIN=domain_lcuuid))
        if epc and n > 1:
            warnings.append("同名 VPC %d 个，复用 ID 最大的一条" % n)
        if not epc and others:
            warnings.append("同名 VPC 已存在于其他区域 / 云平台，本次在指定父级下新建")
    else:
        epc, n, others = None, 0, []

    if epc:
        epc_id = _opt_cloud_txt(epc.get("ID"))
        subnet, n, others = _opt_cloud_find_one(
            state, "subnets", row["subnet"], "子网",
            parent_ok=lambda r: _opt_cloud_parent_ok(r, EPC_ID=epc_id))
        if subnet and n > 1:
            warnings.append("同名子网 %d 个，复用 ID 最大的一条" % n)
        if subnet:
            old_net_type = _opt_cloud_txt(subnet.get("NET_TYPE"))
            if old_net_type and old_net_type != str(row["net_type"]):
                warnings.append("子网 %s 已存在，类型为 %s，与输入 %s 不一致（不修改）" % (
                    _opt_cloud_txt(subnet.get("NAME")) or row["subnet"],
                    old_net_type, row["net_type"]))
            old_vip = _opt_cloud_txt(subnet.get("IS_VIP"))
            if old_vip and old_vip != str(row["is_vip"]):
                warnings.append("子网 %s 已存在，VIP 为 %s，与输入 %s 不一致（不修改）" % (
                    _opt_cloud_txt(subnet.get("NAME")) or row["subnet"],
                    old_vip, row["is_vip"]))
        if not subnet and others:
            warnings.append("同名子网已存在于其他 VPC，本次在指定 VPC 下新建")
    else:
        epc_id = ""
        subnet, n, others = None, 0, []

    if subnet and row["cidrs"]:
        existing_cidrs = _opt_cloud_subnet_cidrs(subnet)
        if set(existing_cidrs) != set(row["cidrs"]):
            warnings.append("子网 %s 已存在，CIDR 为 %s，与输入 %s 不一致（不修改）" % (
                _opt_cloud_txt(subnet.get("NAME")) or row["subnet"],
                ",".join(existing_cidrs) or "空", ",".join(row["cidrs"])))
    if not subnet and not row["cidrs"]:
        raise ApiError("子网 %s 不存在，需要填写 子网CIDR" % row["subnet"])

    if region and az and epc:
        vm, n, others = _opt_cloud_find_one(
            state, "vms", row["vm"], "云主机",
            parent_ok=lambda r: _opt_cloud_parent_ok(
                r, DOMAIN=domain_lcuuid, REGION=region_lcuuid,
                AZ=_opt_cloud_txt(az.get("LCUUID")), EPC_ID=epc_id))
        if vm and n > 1:
            warnings.append("同名云主机 %d 个，复用 ID 最大的一条" % n)
        if vm:
            old_htype = _opt_cloud_txt(vm.get("HTYPE"))
            if old_htype and old_htype != str(row["htype"]):
                warnings.append("云主机 %s 已存在，类型为 %s，与输入 %s 不一致（不修改）" % (
                    _opt_cloud_txt(vm.get("NAME")) or row["vm"],
                    old_htype, row["htype"]))
        if not vm and others:
            warnings.append("同名云主机已存在于其他 VPC / 区域，本次在指定父级下新建")
    else:
        vm, n, others = None, 0, []

    subnet_id = _opt_cloud_txt(subnet.get("ID")) if subnet else ""
    vm_id = _opt_cloud_txt(vm.get("ID")) if vm else ""
    vif, conflict = _opt_cloud_check_vif(
        state, subnet_id if subnet and vm else "", row["ip"], row["mac"],
        vm_id, row["ifname"])
    if conflict:
        raise ApiError(conflict)
    return {
        "row": row, "domain": domain, "region": region, "az": az, "epc": epc,
        "subnet": subnet, "vm": vm, "vif": vif, "warnings": warnings,
    }


def _opt_cloud_csv_apply(env, state, plan, dry_run, delay=0.1):
    row = plan["row"]
    domain = plan["domain"]
    actions = ["复用云平台 %s" % (
        _opt_cloud_txt(domain.get("NAME")) or row["domain"])]
    warnings = list(plan["warnings"])

    def pause():
        if not dry_run and delay > 0:
            time.sleep(min(2.0, delay))

    region = plan["region"]
    if region:
        actions.append("复用区域 %s" % (
            _opt_cloud_txt(region.get("NAME")) or row["region"]))
    else:
        if dry_run:
            region = _opt_cloud_synth("region", row["region"], row["region"])
            actions.append("将创建区域 %s" % row["region"])
        else:
            region, created = _opt_cloud_create_region(env, state, row["region"])
            actions.append(("创建" if created else "复用") + "区域 %s" % (
                _opt_cloud_txt(region.get("NAME")) or row["region"]))
            pause()
        _opt_cloud_state_add(state, "regions", region)

    az = plan["az"]
    if az:
        actions.append("复用可用区 %s" % (
            _opt_cloud_txt(az.get("NAME")) or row["az"]))
    else:
        if dry_run:
            az = _opt_cloud_synth(
                "az", "%s:%s" % (_opt_cloud_txt(region.get("LCUUID")), row["az"]),
                row["az"],
                REGION=_opt_cloud_txt(region.get("LCUUID")),
                DOMAIN=_opt_cloud_txt(domain.get("LCUUID")),
                REGION_NAME=_opt_cloud_txt(region.get("NAME")),
                DOMAIN_NAME=_opt_cloud_txt(domain.get("NAME")))
            actions.append("将创建可用区 %s" % row["az"])
        else:
            az, created = _opt_cloud_create_az(env, state, row["az"], region, domain)
            actions.append(("创建" if created else "复用") + "可用区 %s" % (
                _opt_cloud_txt(az.get("NAME")) or row["az"]))
            pause()
        _opt_cloud_state_add(state, "azs", az)

    epc = plan["epc"]
    if epc:
        actions.append("复用 VPC %s" % (_opt_cloud_txt(epc.get("NAME")) or row["epc"]))
    else:
        if dry_run:
            epc = _opt_cloud_synth(
                "epc", "%s:%s:%s" % (
                    _opt_cloud_txt(domain.get("LCUUID")),
                    _opt_cloud_txt(region.get("LCUUID")), row["epc"]),
                row["epc"],
                REGION=_opt_cloud_txt(region.get("LCUUID")),
                DOMAIN=_opt_cloud_txt(domain.get("LCUUID")),
                REGION_NAME=_opt_cloud_txt(region.get("NAME")),
                DOMAIN_NAME=_opt_cloud_txt(domain.get("NAME")))
            actions.append("将创建 VPC %s" % row["epc"])
        else:
            epc, created = _opt_cloud_create_epc(env, state, row["epc"], region, domain)
            actions.append(("创建" if created else "复用") + " VPC %s" % (
                _opt_cloud_txt(epc.get("NAME")) or row["epc"]))
            pause()
        _opt_cloud_state_add(state, "epcs", epc)

    subnet = plan["subnet"]
    if subnet:
        actions.append("复用子网 %s" % (
            _opt_cloud_txt(subnet.get("NAME")) or row["subnet"]))
    else:
        if dry_run:
            subnet = _opt_cloud_synth(
                "subnet", "%s:%s" % (_opt_cloud_txt(epc.get("ID")), row["subnet"]),
                row["subnet"], EPC_ID=_opt_cloud_txt(epc.get("ID")),
                AZ=_opt_cloud_txt(az.get("LCUUID")),
                REGION=_opt_cloud_txt(region.get("LCUUID")),
                NETS=list(row["cidrs"]),
                EPC_NAME=_opt_cloud_txt(epc.get("NAME")),
                AZ_NAME=_opt_cloud_txt(az.get("NAME")),
                REGION_NAME=_opt_cloud_txt(region.get("NAME")))
            actions.append("将创建子网 %s（%s）" % (row["subnet"], ",".join(row["cidrs"])))
        else:
            subnet, created = _opt_cloud_create_subnet(
                env, state, row, region, az, epc)
            actions.append(("创建" if created else "复用") + "子网 %s" % (
                _opt_cloud_txt(subnet.get("NAME")) or row["subnet"]))
            pause()
        _opt_cloud_state_add(state, "subnets", subnet)

    vm = plan["vm"]
    if vm:
        actions.append("复用云主机 %s" % (_opt_cloud_txt(vm.get("NAME")) or row["vm"]))
    else:
        if dry_run:
            vm = _opt_cloud_synth(
                "vm", "%s:%s:%s:%s:%s" % (
                    _opt_cloud_txt(domain.get("LCUUID")),
                    _opt_cloud_txt(region.get("LCUUID")),
                    _opt_cloud_txt(az.get("LCUUID")),
                    _opt_cloud_txt(epc.get("ID")), row["vm"]),
                row["vm"],
                DOMAIN=_opt_cloud_txt(domain.get("LCUUID")),
                REGION=_opt_cloud_txt(region.get("LCUUID")),
                AZ=_opt_cloud_txt(az.get("LCUUID")),
                EPC_ID=_opt_cloud_txt(epc.get("ID")),
                HTYPE=row["htype"],
                DOMAIN_NAME=_opt_cloud_txt(domain.get("NAME")),
                REGION_NAME=_opt_cloud_txt(region.get("NAME")),
                AZ_NAME=_opt_cloud_txt(az.get("NAME")),
                EPC_NAME=_opt_cloud_txt(epc.get("NAME")))
            actions.append("将创建云主机 %s" % row["vm"])
        else:
            vm, created = _opt_cloud_create_vm(
                env, state, row, domain, region, az, epc)
            actions.append(("创建" if created else "复用") + "云主机 %s" % (
                _opt_cloud_txt(vm.get("NAME")) or row["vm"]))
            pause()
        _opt_cloud_state_add(state, "vms", vm)

    vif = plan["vif"]
    if vif:
        actions.append("复用网口 %s / %s" % (row["ip"], row["mac"]))
    else:
        if dry_run:
            vif = _opt_cloud_synth(
                "vif", "%s:%s" % (_opt_cloud_txt(subnet.get("ID")), row["ip"]),
                row["ifname"], DEVICE_ID=_opt_cloud_txt(vm.get("ID")),
                DEVICE_TYPE=1, SUBNET_ID=_opt_cloud_txt(subnet.get("ID")),
                IPS=[row["ip"]], MAC=row["mac"], NAME=row["ifname"],
                DEVICE_NAME=_opt_cloud_txt(vm.get("NAME")),
                SUBNET_NAME=_opt_cloud_txt(subnet.get("NAME")))
            actions.append("将创建网口 %s / %s" % (row["ip"], row["mac"]))
        else:
            vif, created = _opt_cloud_create_vif(env, {
                "DEVICE_ID": _opt_cloud_num(vm.get("ID")),
                "DEVICE_TYPE": 1,
                "SUBNET_ID": _opt_cloud_num(subnet.get("ID")),
                "IPS": [row["ip"]], "MAC": row["mac"],
                "NAME": row["ifname"],
            }, state["known"]["vifs"])
            actions.append(("创建" if created else "复用") + "网口 %s / %s" % (
                row["ip"], row["mac"]))
            pause()
        _opt_cloud_state_add(state, "vifs", vif)

    return actions, warnings


def _opt_cloud_csv_worker(job_id, env, text, dry_run=False, delay=0.1):
    rows = _opt_cloud_csv_parse(text)
    state = _opt_cloud_csv_state(env)
    domains = []
    errors = []
    for row in rows:
        try:
            domains.append(_opt_cloud_find_domain(state, row["domain"]))
        except ApiError as e:
            errors.append("第 %d 行：%s" % (row["line"], e))
            domains.append(None)
    if errors:
        raise ApiError("；".join(errors[:5]) +
                       ("；等共 %d 条错误" % len(errors) if len(errors) > 5 else ""))
    _opt_job_set(job_id, total=len(rows),
                 meta={"mode": "csv", "dry_run": bool(dry_run), "rows": len(rows)})

    # 先做一次纯内存演练，发现格式 / 冲突 / 缺少 CIDR 等问题时直接终止，不创建任何资源。
    sim = _opt_cloud_csv_sim_state(state)
    for row, domain in zip(rows, domains):
        try:
            plan = _opt_cloud_csv_plan(row, sim, domain)
            _opt_cloud_csv_apply(env, sim, plan, True, 0)
        except ApiError as e:
            raise ApiError("导入前校验失败（第 %d 行，%s）：%s" % (
                row["line"], row["vm"], e))

    for row, domain in zip(rows, domains):
        label = "%s / %s / %s / %s / %s / %s %s" % (
            row["domain"], row["region"], row["az"], row["epc"], row["subnet"],
            row["vm"], row["ip"])
        try:
            plan = _opt_cloud_csv_plan(row, state, domain)
            actions, warnings = _opt_cloud_csv_apply(env, state, plan, dry_run, delay)
            msg = "；".join(actions)
            if warnings:
                msg = "注意：" + "；".join(warnings) + "。" + msg
            if dry_run:
                msg = "演练：" + msg
            all_exist = plan["vif"] is not None and all(
                plan.get(k) is not None for k in ("region", "az", "epc", "subnet", "vm"))
            _opt_job_add(job_id, label, "skip" if all_exist else "ok", msg, "CSV 全量录入")
        except Exception as e:
            _opt_job_add(job_id, label, "fail", str(e)[:500], "CSV 全量录入")
    if not dry_run:
        with _RES_CACHE_LOCK:
            _RES_CACHE.pop(env.get("id"), None)
        with _INV_CACHE_LOCK:
            for k in [k for k in _INV_CACHE if k and k[0] == env.get("id")]:
                _INV_CACHE.pop(k, None)


def _opt_cloud_template_csv():
    headers = [label for label, _field in _OPT_CLOUD_CSV_COLUMNS]
    samples = [
        {
            "domain": "示例云平台", "region": "示例区域", "az": "示例可用区",
            "epc": "示例VPC", "subnet": "示例子网", "cidr": "10.0.0.0/24",
            "vm": "示例云主机", "ip": "10.0.0.1", "mac": "00:00:00:00:00:01",
            "ifname": "eth0", "htype": "1", "net_type": "4", "is_vip": "0",
        },
        {
            "domain": "示例云平台", "region": "示例区域", "az": "示例可用区",
            "epc": "示例VPC", "subnet": "示例子网", "cidr": "10.0.0.0/24",
            "vm": "示例云主机", "ip": "10.0.0.2", "mac": "00:00:00:00:00:02",
            "ifname": "eth1", "htype": "1", "net_type": "4", "is_vip": "0",
        },
    ]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(headers)
    for item in samples:
        w.writerow([item.get(field, "") for _label, field in _OPT_CLOUD_CSV_COLUMNS])
    return "\ufeff" + buf.getvalue()

# ---- 采集器：镜像 / 版本列表、批量升级、安装命令与配置生成
def _opt_rev_num(v):
    m = re.search(r"(\d+)(?!.*\d)", str(v or ""))
    return int(m.group(1)) if m else None


def _opt_arch_norm(v):
    s = str(v or "").strip().lower()
    if s in ("x86", "x86_64", "amd64", "x64"):
        return "x86_64"
    if s in ("aarch", "aarch64", "arm64"):
        return "aarch64"
    return s


_OPT_IMAGE_KIND_LABEL = {"container": "容器镜像", "host": "非容器镜像"}


def _opt_image_kind(name, k8s_image=""):
    """采集器仓库条目类型：容器镜像 / 非容器（主机）镜像。

    DeepFlow 仓库里容器镜像通常填了 K8S_IMAGE（如
    hub.example.com/dev/deepflow-agent:v6.6.5886），主机安装包 K8S_IMAGE 为空
    （如 deepflow-agent-x86-5886）。部分条目只填 NAME，名称带仓库路径、tag
    或 digest 时也按容器镜像识别。
    """
    k8s = _opt_text(k8s_image, 500)
    if k8s in ("-", "--"):
        k8s = ""
    # K8S_IMAGE 非空是权威判定；只有它为空时才用名称启发式兜底。
    if k8s:
        return "container"
    nm = _opt_text(name, 500)
    if not nm:
        return "host"
    if re.search(r"@sha256:[0-9a-fA-F]{8,}", nm):
        return "container"
    if "/" in nm:
        return "container"
    if re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*:[A-Za-z0-9_][A-Za-z0-9._-]*$", nm):
        return "container"
    return "host"


def _opt_agent_image_kind(typ):
    """采集器类型对应的升级包类型：TYPE 7/8 为容器采集器。"""
    return "container" if _res_int(typ) in (7, 8) else "host"


def _opt_image_kind_label(kind):
    return _OPT_IMAGE_KIND_LABEL.get(str(kind or ""), str(kind or ""))


def _opt_agents_overview(env):
    defs = [
        ("vtaps", "/api/deepflow-server/v1/vtaps/"),
        ("repo", "/api/deepflow-server/v1/vtap-repo/"),
        ("groups", "/api/deepflow-server/v1/vtap-groups/"),
        ("controllers", "/api/deepflow-server/v1/controllers/"),
    ]
    rows = {}
    errors = {}

    def one(item):
        key, path = item
        try:
            return key, _opt_df_rows(env, path), None
        except Exception as e:
            return key, [], str(e)[:300]

    with ThreadPoolExecutor(max_workers=4) as ex:
        for key, data, err in ex.map(one, defs):
            rows[key] = data
            if err:
                errors[key] = err
    if errors.get("vtaps"):
        raise ApiError("读取 DeepFlow 采集器列表失败：" + errors["vtaps"])
    agents = []
    for r in rows["vtaps"]:
        nm = _opt_text(r.get("NAME"), 200)
        if not nm:
            continue
        typ = _res_int(r.get("TYPE"))
        st = _res_int(r.get("STATE"))
        cur_image = _res_txt(r, "CURRENT_K8S_IMAGE")
        agents.append({
            "name": nm, "id": r.get("ID"), "lcuuid": r.get("LCUUID") or "",
            "type": typ, "type_label": _VTAP_TYPE_LABEL.get(typ, "未知"),
            "image_kind": _opt_agent_image_kind(typ),
            "arch": _opt_arch_norm(r.get("ARCH")), "arch_raw": r.get("ARCH") or "",
            "state": st, "state_label": _VTAP_STATE_LABEL.get(st, "未知"),
            "revision": r.get("REVISION") or "",
            "revision_num": _opt_rev_num(r.get("REVISION")),
            "complete_revision": r.get("COMPLETE_REVISION") or "",
            "expected_revision": r.get("EXPECTED_REVISION") or "",
            "upgrade_package": r.get("UPGRADE_PACKAGE") or "",
            "group": r.get("VTAP_GROUP_NAME") or "",
            "group_lcuuid": r.get("VTAP_GROUP_LCUUID") or "",
            "cluster": r.get("POD_CLUSTER_NAME") or "",
            "controller": r.get("CONTROLLER_IP") or r.get("CUR_CONTROLLER_IP") or "",
            "os": r.get("OS") or "",
            "current_image": cur_image,
            "current_k8s_image": cur_image,
            "boot_time": r.get("BOOT_TIME") or 0,
        })
    agents.sort(key=lambda x: str(x.get("name") or "").casefold())
    images = []
    for r in rows["repo"]:
        nm = _opt_text(r.get("NAME"), 500)
        if not nm:
            continue
        k8s_image = _res_txt(r, "K8S_IMAGE")
        kind = _opt_image_kind(nm, k8s_image)
        images.append({
            "name": nm, "arch": _opt_arch_norm(r.get("ARCH")),
            "kind": kind, "kind_label": _opt_image_kind_label(kind),
            "arch_raw": r.get("ARCH") or "", "os": r.get("OS") or "",
            "branch": r.get("BRANCH") or "", "rev_count": r.get("REV_COUNT") or "",
            "revision_num": _opt_rev_num(r.get("REV_COUNT")),
            "commit_id": r.get("COMMIT_ID") or "",
            "k8s_image": k8s_image,
            "updated_at": r.get("UPDATED_AT") or "",
        })
    images.sort(key=lambda x: (-(x.get("revision_num") or 0), x.get("name") or ""))
    groups = []
    for r in rows["groups"]:
        groups.append({
            "id": r.get("ID"), "name": r.get("NAME") or "",
            "short_uuid": r.get("SHORT_UUID") or "",
            "lcuuid": r.get("LCUUID") or "",
            "team_id": r.get("TEAM_ID"),
        })
    groups.sort(key=lambda x: str(x.get("name") or "").casefold())
    group_counts = Counter(a.get("group") for a in agents if a.get("group"))
    for g in groups:
        g["count"] = group_counts.get(g.get("name"), 0)
    controllers = []
    for r in rows["controllers"]:
        controllers.append({
            "ip": r.get("IP") or "", "nat_ip": r.get("NAT_IP") or "",
            "nat_ip_enabled": bool(_res_int(r.get("NAT_IP_ENABLED"))),
            "name": r.get("NAME") or "", "state": r.get("STATE"),
            "pod_ip": r.get("POD_IP") or "",
        })
    host_count = len([a for a in agents if (a.get("type") or 0) <= 6])
    container_count = len([a for a in agents if (a.get("type") or 0) in (7, 8)])
    host_images = len([i for i in images if i.get("kind") == "host"])
    container_images = len([i for i in images if i.get("kind") == "container"])
    return {
        "environment": {"id": env.get("id"), "name": env.get("name") or env.get("id")},
        "agents": agents, "images": images, "groups": groups,
        "controllers": controllers,
        "summary": {
            "agents": len(agents),
            "host_agents": host_count,
            "container_agents": container_count,
            "running": len([a for a in agents if a.get("state") == 1]),
            "images": len(images),
            "host_images": host_images,
            "container_images": container_images,
        },
        "errors": errors,
        "generated_at": _opt_now_ms(),
    }


def _opt_api_patch(env, path, payload, label):
    try:
        j = env_request(env, path, payload, method="PATCH")
    except Exception as e:
        raise ApiError("%s失败：%s" % (label, str(e)[:300]))
    if isinstance(j, dict):
        st = j.get("OPT_STATUS")
        if st and st != "SUCCESS":
            raise ApiError("%s失败：%s" % (
                label, str(j.get("DESCRIPTION") or j.get("ERROR_MESSAGE")
                           or j.get("OPT_STATUS_CH") or st)[:300]))
    return j


def _opt_str_set(v):
    """把数组或逗号 / 分号分隔字符串规范化为去重字符串集合。"""
    if isinstance(v, str):
        raw = re.split(r"[,;，；\n\r]+", v)
    elif isinstance(v, (list, tuple, set)):
        raw = list(v)
    else:
        raw = []
    out = set()
    for x in raw:
        if x is None or isinstance(x, (dict, list, tuple, set)):
            continue
        s = str(x).strip()
        if s:
            out.add(s)
    return out


def _opt_agent_selected(a, id_keys, names_filter):
    """按 agent_ids（优先）或 agents 名称判断采集器是否被勾选。"""
    if not id_keys:
        if names_filter:
            return a.get("name") in names_filter
        return True
    keys = set()
    for field in ("lcuuid", "id"):
        v = a.get(field)
        if v is not None and str(v).strip():
            keys.add(str(v).strip().casefold())
    if keys & id_keys:
        return True
    # ids 优先；只有缺少 LCUUID 的采集器才用名称兜底（前端会同时传 agents 名称）
    if names_filter and not str(a.get("lcuuid") or "").strip():
        return a.get("name") in names_filter
    return False


def _opt_agent_image_entries(raw_images):
    """规范化 images 参数，返回 [{declared_kind, arch, name, key}]。

    兼容三种写法：
      {"host": {"x86_64": "pkg"}, "container": {"x86_64": "img"}}
      {"host:x86_64": "pkg", "container:x86_64": "img"}
      {"x86_64": "pkg"}  # 旧结构，不限定镜像类型
    """
    if raw_images is None:
        return []
    if not isinstance(raw_images, dict):
        raise ApiError("images 必须是对象")
    entries = []
    for key, val in raw_images.items():
        k = str(key if key is not None else "").strip()
        if not k:
            continue
        if isinstance(val, dict):
            kind = k.lower()
            if kind not in ("host", "container"):
                raise ApiError("未知的镜像类型：%s" % k)
            for akey, aval in val.items():
                nm = _opt_text(aval, 500)
                if not nm:
                    continue
                arch = _opt_arch_norm(akey)
                if not arch:
                    raise ApiError("镜像映射缺少架构：%s" % k)
                entries.append({"declared_kind": kind, "arch": arch,
                                "name": nm, "key": "%s.%s" % (k, akey)})
            continue
        nm = _opt_text(val, 500)
        if not nm:
            continue
        if ":" in k:
            prefix, rest = k.split(":", 1)
            kind = prefix.strip().lower()
            if kind in ("host", "container"):
                arch = _opt_arch_norm(rest)
                if not arch:
                    raise ApiError("镜像映射缺少架构：%s" % k)
                entries.append({"declared_kind": kind, "arch": arch,
                                "name": nm, "key": k})
                continue
        if k.lower() in ("host", "container"):
            raise ApiError("images.%s 必须是架构到镜像名的映射" % k)
        arch = _opt_arch_norm(k)
        if not arch:
            raise ApiError("镜像映射缺少架构：%s" % k)
        entries.append({"declared_kind": "", "arch": arch, "name": nm,
                        "key": k})
    seen = {}
    for e in entries:
        sig = (e["declared_kind"], e["arch"])
        if sig in seen and seen[sig] != e["name"]:
            raise ApiError("镜像映射冲突：%s 与 %s 指向同一架构" % (
                seen[sig], e["name"]))
        seen[sig] = e["name"]
    return entries


def _opt_agent_images_meta(entries):
    """任务 meta 中的 images 摘要：旧式扁平请求保持旧结构。"""
    if any(e["declared_kind"] for e in entries):
        out = {}
        for e in entries:
            kind = e["declared_kind"] or "*"
            out.setdefault(kind, {})[e["arch"]] = e["name"]
        return out
    return {e["arch"]: e["name"] for e in entries}


def _opt_validate_agent_images(entries, images_by_name, scope):
    """升级开始前校验镜像配置，错误直接抛 ApiError（任务 error）。

    只校验调用方明确给出的镜像项；未选择的架构 / 类型留给逐条 fail 结果。
    """
    allowed = {"host": {"host"}, "container": {"container"},
               "all": {"host", "container"}}.get(scope, {"host"})
    scope_label = {"host": "非容器（TYPE ≤ 6）",
                   "container": "容器（TYPE 7 / 8）",
                   "all": "全部类型"}.get(scope, scope)
    for e in entries:
        nm = e["name"]
        img = images_by_name.get(nm)
        if not img:
            raise ApiError("升级镜像不存在：%s" % nm)
        actual_kind = img.get("kind") or "host"
        declared = e["declared_kind"]
        if declared:
            if declared not in allowed:
                raise ApiError("处理范围 %s 不允许使用%s：%s" % (
                    scope_label, _opt_image_kind_label(declared), nm))
            if actual_kind != declared:
                raise ApiError("镜像类型与配置不符：%s 是%s，不能配置为%s" % (
                    nm, _opt_image_kind_label(actual_kind),
                    _opt_image_kind_label(declared)))
        elif actual_kind not in allowed:
            raise ApiError("处理范围 %s 不允许使用%s：%s" % (
                scope_label, _opt_image_kind_label(actual_kind), nm))
        img_arch = img.get("arch") or ""
        if img_arch and img_arch != e["arch"]:
            raise ApiError("镜像架构与配置不符：%s 是 %s，不能配置到 %s" % (
                nm, img_arch, e["arch"]))


def _opt_agent_upgrade_worker(job_id, env, body):
    """按勾选批量升级采集器；未显式传 dry_run 时默认只演练（不 PATCH）。"""
    body = body if isinstance(body, dict) else {}
    scope = str(body.get("scope") or "host").strip().lower()
    if scope not in ("host", "container", "all"):
        scope = "host"
    state_scope = str(body.get("state_scope") or "running").strip().lower()
    arch_filter = _opt_arch_norm(body.get("arch")) if body.get("arch") else ""
    # 只有三个选择键都不存在时才表示“全部匹配”；显式传空列表/空字符串
    # 表示没有勾选任何采集器，不能静默回退为全量升级。
    selection_given = any(
        k in body for k in ("agents", "agent_ids", "agent_lcuuids"))
    names_filter = _opt_str_set(body.get("agents"))
    ids_filter = (_opt_str_set(body.get("agent_ids"))
                  | _opt_str_set(body.get("agent_lcuuids")))
    if selection_given and not names_filter and not ids_filter:
        raise ApiError("未选择要升级的采集器")
    id_keys = set(x.casefold() for x in ids_filter)
    dry_run = _opt_as_bool(body.get("dry_run"), True)
    raw_delay = body.get("delay_seconds")
    try:
        delay = max(0.0, min(10.0, float(
            1.0 if raw_delay in (None, "") else raw_delay)))
    except Exception:
        delay = 1.0
    # 镜像配置先整体校验；配置错误在任务开始前抛 ApiError，不做任何 PATCH，
    # 避免只升级了一部分采集器才发现镜像选错。
    entries = _opt_agent_image_entries(body.get("images"))
    if not entries:
        raise ApiError("未选择升级镜像：请至少为一个架构选择镜像")
    info = _opt_agents_overview(env)
    images_by_name = {}
    for i in info.get("images") or []:
        nm = _opt_text(i.get("name"), 500)
        if nm:
            images_by_name[nm] = i
    _opt_validate_agent_images(entries, images_by_name, scope)
    kind_map = {}
    flat_map = {}
    for e in entries:
        if e["declared_kind"]:
            kind_map[(e["declared_kind"], e["arch"])] = e["name"]
        else:
            flat_map[e["arch"]] = e["name"]
    target_fallback = None
    try:
        target_fallback = int(body.get("target_revision")) if body.get("target_revision") not in (None, "") else None
    except Exception:
        target_fallback = None
    selected = []
    for a in info.get("agents") or []:
        if not _opt_agent_selected(a, id_keys, names_filter):
            continue
        typ = _res_int(a.get("type")) or 0
        if scope == "host" and typ > 6:
            continue
        if scope == "container" and typ not in (7, 8):
            continue
        if arch_filter and a.get("arch") != arch_filter:
            continue
        if state_scope == "running" and a.get("state") != 1:
            continue
        selected.append(a)
    meta = {
        "scope": scope, "state_scope": state_scope,
        "arch": arch_filter, "images": _opt_agent_images_meta(entries),
        "dry_run": bool(dry_run),
        "selection": {
            "explicit": bool(ids_filter or names_filter),
            "agent_ids": len(ids_filter),
            "agents": len(names_filter),
        },
    }
    _opt_job_set(job_id, total=len(selected), meta=meta)
    for a in selected:
        arch = a.get("arch") or ""
        kind = a.get("image_kind") or _opt_agent_image_kind(a.get("type"))
        kind_label = "容器采集器" if kind == "container" else "非容器采集器"
        extra = {
            "lcuuid": str(a.get("lcuuid") or "").strip(),
            "arch": arch,
            "image_kind": kind,
            "target_revision": None,
            "from_revision": a.get("revision_num"),
            "target_image": "",
        }
        try:
            if (kind, arch) in kind_map:
                img_name = kind_map[(kind, arch)]
            else:
                img_name = flat_map.get(arch, "")
            extra["target_image"] = img_name
            if not img_name:
                raise ApiError("没有为%s（架构 %s）选择升级镜像" % (
                    kind_label, arch or "未知"))
            img = images_by_name.get(img_name)
            if not img:
                raise ApiError("升级镜像不存在：%s" % img_name)
            target = img.get("revision_num") or target_fallback
            extra["target_revision"] = target
            img_kind = img.get("kind") or "host"
            if img_kind != kind:
                raise ApiError("镜像类型不匹配：%s 是%s，不能用于%s" % (
                    img_name, _opt_image_kind_label(img_kind), kind_label))
            if img.get("arch") and img.get("arch") != arch:
                raise ApiError("镜像架构 %s 与采集器架构 %s 不一致" % (
                    img.get("arch"), arch or "未知"))
            if target is None:
                raise ApiError("镜像没有 REV_COUNT，且未填写目标版本")
            cur = a.get("revision_num")
            if cur is None:
                raise ApiError("当前版本无法解析：%s" % (a.get("revision") or "未上报"))
            if cur >= target:
                _opt_job_add(job_id, a.get("name"), "skip",
                             "当前版本 %s 已不低于目标 %s" % (cur, target),
                             "升级采集器", extra=extra)
                continue
            if not str(a.get("lcuuid") or "").strip():
                raise ApiError("采集器缺少 LCUUID，无法下发升级")
            if dry_run:
                _opt_job_add(job_id, a.get("name"), "ok",
                             "演练：%s → %s，镜像 %s" % (cur, target, img_name),
                             "升级采集器", extra=extra)
                continue
            path = "/api/deepflow-server/v1/upgrade/vtap/%s/" % urllib.parse.quote(
                str(a.get("lcuuid") or ""), safe="")
            _opt_api_patch(env, path, {"image_name": img_name}, "下发升级")
            _opt_job_add(job_id, a.get("name"), "ok",
                         "%s → %s，镜像 %s" % (cur, target, img_name),
                         "升级采集器", extra=extra)
            if delay > 0:
                time.sleep(delay)
        except Exception as e:
            _opt_job_add(job_id, a.get("name"), "fail", str(e)[:400],
                         "升级采集器", extra=extra)


def _opt_install_config(env, body):
    """解析采集器组 / 控制器 / 端口，生成 deepflow-agent.yaml。

    仅生成配置，不触发远程操作；手动脚本与 SSH 批量安装共用同一份配置。
    控制器端口默认 30035（DeepFlow Agent 的默认 controller-port，对应 K8s Controller NodePort）。
    """
    body = body if isinstance(body, dict) else {}

    def load(path):
        try:
            return _opt_df_rows(env, path), ""
        except Exception as e:
            return [], str(e)[:300]

    with ThreadPoolExecutor(max_workers=2) as ex:
        fg = ex.submit(load, "/api/deepflow-server/v1/vtap-groups/")
        fc = ex.submit(load, "/api/deepflow-server/v1/controllers/")
        groups_raw, gerr = fg.result()
        controllers_raw, cerr = fc.result()

    group_ref = _opt_text(body.get("group"), 200)
    group = None
    if group_ref:
        for r in groups_raw:
            cand = {
                "id": r.get("ID"), "name": r.get("NAME") or "",
                "short_uuid": r.get("SHORT_UUID") or "",
                "lcuuid": r.get("LCUUID") or "",
                "team_id": r.get("TEAM_ID"),
            }
            if group_ref in (cand["name"], cand["short_uuid"], cand["lcuuid"],
                             str(cand["id"])):
                group = cand
                break
        if not group:
            if gerr:
                raise ApiError("读取采集器组失败，无法解析所选采集器组：%s" % gerr)
            raise ApiError("采集器组不存在：%s" % group_ref)

    raw_ctrls = body.get("controllers")
    if isinstance(raw_ctrls, str):
        raw_ctrls = re.split(r"[\s,;，；]+", raw_ctrls)
    if not isinstance(raw_ctrls, list):
        raw_ctrls = []
    controllers = []
    for c in raw_ctrls:
        ip = _opt_text(c, 253)
        if not ip:
            continue
        ok = False
        try:
            ipaddress.ip_address(ip)
            ok = True
        except Exception:
            if re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,252}$", ip):
                ok = True
        if not ok:
            raise ApiError("控制器地址格式无效：%s" % ip)
        if ip not in controllers:
            controllers.append(ip)
    if not controllers:
        if cerr:
            raise ApiError("读取控制器地址失败，请手动填写控制器地址：%s" % cerr)
        raise ApiError("至少选择一个控制器 IP")
    try:
        cport = int(body.get("controller_port") or _OPT_CONTROLLER_PORT_DEFAULT)
    except Exception:
        cport = _OPT_CONTROLLER_PORT_DEFAULT
    if cport < 1 or cport > 65535:
        raise ApiError("控制器端口必须在 1-65535 之间")
    yaml_lines = ["controller-ips:"]
    for ip in controllers:
        yaml_lines.append("  - %s" % ip)
    if cport != _OPT_CONTROLLER_PORT_DEFAULT:
        yaml_lines.append("controller-port: %d" % cport)
    if group:
        yaml_lines.append('vtap-group-id-request: "%s"' % (group.get("short_uuid") or ""))
    yaml_text = "\n".join(yaml_lines) + "\n"
    warnings = []
    if gerr and not group_ref:
        warnings.append("读取采集器组失败（不影响不指定组）：%s" % gerr)
    return {
        "group": group,
        "controllers": controllers,
        "controller_port": cport,
        "yaml": yaml_text,
        "warnings": warnings,
    }


def _opt_install_script(env, body):
    cfg = _opt_install_config(env, body)
    group = cfg["group"]
    controllers = cfg["controllers"]
    cport = cfg["controller_port"]
    yaml_text = cfg["yaml"]
    script_lines = [
        "#!/usr/bin/env bash",
        "# 在目标主机上执行；需要 root 权限与 systemd（仅非容器主机）。",
        "# 用法：bash install-deepflow-agent.sh [安装包路径，默认 /tmp/deepflow-agent.rpm]",
        "set -euo pipefail",
        'PKG="${1:-/tmp/deepflow-agent.rpm}"',
        'YAML="/etc/deepflow-agent.yaml"',
        'if [ "$(id -u)" -ne 0 ]; then echo "请使用 root 或 sudo 执行" >&2; exit 1; fi',
        'if [ ! -f "$PKG" ]; then',
        '  echo "未找到安装包：$PKG" >&2',
        '  echo "请先把 deepflow-agent 的 rpm/deb 包传到目标主机，或在第一个参数传入路径" >&2',
        '  exit 1',
        "fi",
        'case "$PKG" in',
        '  *.deb) DEB=1 ;;',
        '  *.rpm) DEB=0 ;;',
        '  *) if command -v dpkg >/dev/null 2>&1; then DEB=1; else DEB=0; fi ;;',
        "esac",
        'if [ "$DEB" = "1" ]; then',
        '  command -v dpkg >/dev/null 2>&1 || { echo "缺少 dpkg" >&2; exit 1; }',
        '  dpkg -i "$PKG"',
        "else",
        '  command -v rpm >/dev/null 2>&1 || { echo "缺少 rpm" >&2; exit 1; }',
        '  rpm -Uvh --replacepkgs --oldpackage "$PKG"',
        "fi",
        'if [ -f "$YAML" ]; then cp -a "$YAML" "$YAML.bak.$(date +%s)"; fi',
        'cat > "$YAML" <<\'EOF_DF_AGENT\'',
        yaml_text.rstrip("\n"),
        "EOF_DF_AGENT",
        "systemctl daemon-reload || true",
        "systemctl enable deepflow-agent",
        "systemctl restart deepflow-agent",
        "sleep 2",
        "systemctl --no-pager --full status deepflow-agent || true",
        'echo "安装完成。可用 systemctl status deepflow-agent / journalctl -u deepflow-agent -n 50 检查。"',
    ]
    return {
        "environment": {"id": env.get("id"), "name": env.get("name") or env.get("id")},
        "group": group,
        "controllers": controllers,
        "controller_port": cport,
        "yaml": yaml_text,
        "script": "\n".join(script_lines) + "\n",
        "notes": [
            "该脚本只生成安装命令与配置，不会在平台侧自动执行；可改用本页「检测目标节点 / 开始安装」通过 SSH 批量安装。",
            "仅支持非容器主机（systemd + rpm / dpkg）；容器类型采集器请通过 K8s / Docker 方式安装。",
            "安装包需提前传到目标主机；脚本默认读取 /tmp/deepflow-agent.rpm，可按参数传入实际路径（.deb 也可）。",
            "脚本会覆盖 /etc/deepflow-agent.yaml，覆盖前会按时间戳备份。",
            "控制器端口默认 30035（DeepFlow Agent 默认 controller-port）；若服务器直接暴露其它端口请修改端口字段。",
            "vtap-group-id-request 使用采集器组的 SHORT_UUID；不选组时不下发该字段。",
        ],
        "warnings": cfg.get("warnings") or [],
    }


# ---- 采集器安装（非容器）：安装包管理、SSH 探测与批量安装（0.319 起）
# 设计约束：
# - 只支持非容器主机（systemd + rpm/dpkg）；容器类型采集器由 K8s DaemonSet / Docker 等方式部署。
# - 安装包持久化到 DATA_DIR/agent_packages/，元数据写入 ops_tools.json；root / sudo 密码只在
#   当前请求和后台任务内存中使用，不落盘、不写入任务记录、不写日志。
# - 平台用本机 OpenSSH 客户端 + SSH_ASKPASS 完成密码登录（不依赖 sshpass / paramiko）；
#   Windows 部署无法使用该方式，只保留「生成手动安装脚本」。
_OPT_PKG_DIR = os.path.join(DATA_DIR, "agent_packages")
_OPT_PKG_MAX_BYTES = 200 * 1024 * 1024
_OPT_PKG_TOTAL_MAX = 2 * 1024 * 1024 * 1024
_OPT_INSTALL_MAX_TARGETS = 200
_OPT_INSTALL_ARCHES = ("x86_64", "aarch64")
_OPT_INSTALL_KNOWN_HOSTS = os.path.join(DATA_DIR, "agent_install_known_hosts")
_OPT_INSTALL_SSH_TIMEOUT = 25
_OPT_INSTALL_SSH_CONNECT_TIMEOUT = 8
_OPT_INSTALL_TRANSFER_TIMEOUT = 300
_OPT_INSTALL_EXEC_TIMEOUT = 180
_OPT_CONTROLLER_PORT_DEFAULT = 30035
_OPT_PKG_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,31}$")
_OPT_INSTALL_HOST_RE = re.compile(
    r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*"
    r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_OPT_INSTALL_USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$")
_OPT_ARCH_ALIASES = {
    "x86_64": "x86_64", "x86-64": "x86_64", "amd64": "x86_64", "x64": "x86_64",
    "aarch64": "aarch64", "arm64": "aarch64", "armv8": "aarch64", "armv8l": "aarch64",
}

_OPT_INSTALL_PROBE_SCRIPT = r'''export LC_ALL=C
echo "DF_UID=$(id -u 2>/dev/null || echo '')"
echo "DF_ARCH=$(uname -m 2>/dev/null || echo '')"
if [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1; then echo "DF_SYSTEMD=yes"; else echo "DF_SYSTEMD=no"; fi
ct=no
virt=""
if command -v systemd-detect-virt >/dev/null 2>&1; then
  virt=$(systemd-detect-virt -c 2>/dev/null || true)
fi
if [ -n "$virt" ] && [ "$virt" != "none" ]; then ct=yes; fi
if [ -f /.dockerenv ] || [ -f /run/.containerenv ]; then ct=yes; fi
if grep -qE 'docker|kubepods|containerd|lxc' /proc/1/cgroup 2>/dev/null; then ct=yes; fi
echo "DF_CONTAINER=$ct"
echo "DF_VIRT=$virt"
os_id=""; os_like=""; distro="unknown"
if [ -r /etc/os-release ]; then
  . /etc/os-release 2>/dev/null || true
  os_id="${ID:-}"; os_like="${ID_LIKE:-}"
fi
case " $os_id $os_like " in
  *" debian "*|*" ubuntu "*|*" mint "*|*" raspbian "*) distro=deb ;;
  *" rhel "*|*" centos "*|*" fedora "*|*" rocky "*|*" almalinux "*|*" ol "*|*" openeuler "*|*" kylin "*|*" anolis "*|*" tencentos "*|*" suse "*|*" opensuse "*) distro=rpm ;;
esac
if [ "$distro" = "unknown" ]; then
  if [ -f /etc/debian_version ]; then distro=deb
  elif [ -f /etc/redhat-release ] || [ -f /etc/system-release ]; then distro=rpm
  fi
fi
echo "DF_OS=$os_id|$os_like"
echo "DF_DISTRO=$distro"
echo "DF_RPM=$(command -v rpm >/dev/null 2>&1 && echo yes || echo no)"
echo "DF_DPKG=$(command -v dpkg >/dev/null 2>&1 && echo yes || echo no)"
echo "DF_HAS_YAML=$([ -f /etc/deepflow-agent.yaml ] && echo yes || echo no)"
echo "DF_SERVICE=$(systemctl is-active deepflow-agent 2>/dev/null || true)"
inst=""
if command -v rpm >/dev/null 2>&1; then
  v=$(rpm -q --qf '%{VERSION}-%{RELEASE}' deepflow-agent 2>/dev/null || true)
  case "$v" in ""|*"not installed"*|*"is not installed"*) ;; *) inst="rpm:$v" ;; esac
fi
if [ -z "$inst" ] && command -v dpkg-query >/dev/null 2>&1; then
  v=$(dpkg-query -W -f='${Status}|${Version}' deepflow-agent 2>/dev/null || true)
  case "$v" in *"install ok installed|"*) inst="deb:$(printf '%s' "$v" | cut -d'|' -f2)" ;; esac
fi
if [ -z "$inst" ] && [ -x /usr/sbin/deepflow-agent ]; then
  bv=$(timeout 5 /usr/sbin/deepflow-agent --version 2>/dev/null | grep -m1 'RevCount' | tr -d '\r' || true)
  if [ -n "$bv" ]; then inst="binary:${bv#*: }"; fi
fi
echo "DF_INSTALLED=$inst"
free=""
if command -v df >/dev/null 2>&1; then free=$(df -Pk /tmp 2>/dev/null | awk 'NR==2 {print $4}' || true); fi
echo "DF_TMP_FREE_KB=$free"
np=no
if [ "$(id -u)" != "0" ] && command -v sudo >/dev/null 2>&1; then
  if sudo -n true >/dev/null 2>&1; then np=yes; fi
fi
echo "DF_SUDO_NOPASSWD=$np"
echo "DF_PROBE_DONE=yes"
'''


def _opt_version_key(v):
    nums = [int(x) for x in re.findall(r"\d+", str(v or ""))]
    padded = tuple(nums + [0] * (6 - len(nums)))[:6]
    return (1 if nums else 0, padded, str(v or "").casefold())


def _opt_version_major(v):
    m = re.search(r"(\d+)", str(v or ""))
    return int(m.group(1)) if m else None


def _opt_int_or_none(v):
    try:
        return int(str(v).strip())
    except Exception:
        return None


def _opt_pkg_arch_norm(raw):
    s = str(raw or "").strip().lower()
    return _OPT_ARCH_ALIASES.get(s, s)


def _opt_pkg_rev(version_text):
    m = re.search(r"(\d+)(?!.*\d)", str(version_text or ""))
    return int(m.group(1)) if m else None


def _opt_pkg_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _opt_rpm_header_read(f, off):
    """读取一个 RPM header（signature 或 main），返回 (entries, store, end_offset)。"""
    f.seek(off)
    magic = f.read(8)
    if len(magic) < 8 or magic[:4] != b"\x8e\xad\xe8\x01":
        raise ValueError("rpm 头部格式无效")
    raw = f.read(8)
    if len(raw) < 8:
        raise ValueError("rpm 头部不完整")
    n, hsize = struct.unpack(">II", raw)
    if n > 200000 or hsize > 64 * 1024 * 1024:
        raise ValueError("rpm 头部异常")
    entries_raw = f.read(n * 16)
    if len(entries_raw) < n * 16:
        raise ValueError("rpm 头部不完整")
    entries = {}
    for i in range(n):
        tag, typ, offset, count = struct.unpack(">IIII", entries_raw[i * 16:(i + 1) * 16])
        entries[tag] = (typ, offset, count)
    store = f.read(hsize)
    if len(store) < hsize:
        raise ValueError("rpm 头部不完整")
    return entries, store, off + 16 + n * 16 + hsize


def _opt_pkg_parse_rpm(path):
    with open(path, "rb") as f:
        lead = f.read(96)
        if len(lead) < 96 or lead[:4] != b"\xed\xab\xee\xdb":
            raise ValueError("不是有效的 rpm 包")
        _sig_entries, _sig_store, end = _opt_rpm_header_read(f, 96)
        end = (end + 7) & ~7
        entries, store, _end = _opt_rpm_header_read(f, end)

    def s(tag):
        item = entries.get(tag)
        if not item:
            return ""
        typ, off, _cnt = item
        if typ in (6, 8, 9) and off < len(store):
            return store[off:].split(b"\x00", 1)[0].decode("utf-8", "replace")
        return ""

    version = s(1001).strip()
    release = s(1002).strip()
    pkg_version = version + (("-" + release) if release else "")
    return {
        "name": s(1000).strip(),
        "version": version,
        "release": release,
        "arch": _opt_pkg_arch_norm(s(1022)),
        "pkg_version": pkg_version,
    }


def _opt_deb_control_bytes(path):
    with open(path, "rb") as f:
        if f.read(8) != b"!<arch>\n":
            raise ValueError("不是有效的 deb 包")
        while True:
            hdr = f.read(60)
            if not hdr:
                break
            if len(hdr) < 60 or hdr[58:60] != b"`\n":
                raise ValueError("deb 归档格式无效")
            name = hdr[0:16].decode("ascii", "replace").strip().rstrip("/")
            try:
                size = int(hdr[48:58].decode("ascii", "replace").strip() or "0")
            except Exception:
                raise ValueError("deb 归档成员长度无效")
            if size < 0 or size > _OPT_PKG_MAX_BYTES * 2:
                raise ValueError("deb 归档成员过大")
            if name.startswith("control.tar"):
                return f.read(size)
            f.seek(size + (size % 2), 1)
    raise ValueError("deb 包中未找到 control.tar")


def _opt_pkg_parse_deb(path):
    control = None
    try:
        data = _opt_deb_control_bytes(path)
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tf:
            for m in tf.getmembers():
                if m.isfile() and os.path.basename(m.name) == "control":
                    f = tf.extractfile(m)
                    if f is not None:
                        control = f.read(65536)
                    break
    except Exception:
        control = None
    if not control:
        # 新格式 deb 的 control.tar.zst 标准库无法解压，尝试系统 dpkg-deb。
        dpkg = shutil.which("dpkg-deb")
        if dpkg:
            try:
                p = subprocess.run([dpkg, "-f", path, "Package", "Version", "Architecture"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
                if p.returncode == 0:
                    fields = {}
                    for line in (p.stdout or b"").decode("utf-8", "replace").splitlines():
                        k, sep, v = line.partition(":")
                        if sep:
                            fields[k.strip().lower()] = v.strip()
                    control = ("Package: %s\nVersion: %s\nArchitecture: %s\n" % (
                        fields.get("package", ""), fields.get("version", ""),
                        fields.get("architecture", ""))).encode("utf-8")
            except Exception:
                control = None
    if not control:
        raise ValueError("无法解析 deb 控制信息（control.tar 压缩格式不受支持；可在服务器安装 dpkg 后重试）")
    fields = {}
    for line in control.decode("utf-8", "replace").splitlines():
        if line[:1] in (" ", "\t"):
            continue
        k, sep, v = line.partition(":")
        if sep:
            fields[k.strip().lower()] = v.strip()
    return {
        "name": fields.get("package", ""),
        "pkg_version": fields.get("version", ""),
        "arch": _opt_pkg_arch_norm(fields.get("architecture", "")),
    }


def _opt_pkg_inspect_file(path):
    """按文件头识别 rpm / deb，读取并校验安装包元数据。"""
    with open(path, "rb") as f:
        head = f.read(8)
    try:
        if head.startswith(b"\xed\xab\xee\xdb"):
            meta = _opt_pkg_parse_rpm(path)
            fmt = "rpm"
        elif head == b"!<arch>\n":
            meta = _opt_pkg_parse_deb(path)
            fmt = "deb"
        else:
            raise ValueError("不是有效的 rpm / deb 安装包")
    except ValueError:
        raise
    except Exception as e:
        raise ValueError("解析安装包失败：%s" % str(e)[:200])
    name = str(meta.get("name") or "").strip()
    if name != "deepflow-agent":
        if name.startswith("deepflow-agent"):
            raise ValueError("安装包是 %s，不是 deepflow-agent 主程序包" % name)
        raise ValueError("安装包名称不是 deepflow-agent（实际：%s）" % (name or "未知"))
    arch = str(meta.get("arch") or "")
    if arch not in _OPT_INSTALL_ARCHES:
        raise ValueError("不支持的安装包架构：%s（当前支持 %s）" % (
            arch or "未知", " / ".join(_OPT_INSTALL_ARCHES)))
    pkg_version = str(meta.get("pkg_version") or "").strip()
    if not pkg_version:
        raise ValueError("安装包缺少版本信息")
    return {"name": name, "format": fmt, "arch": arch,
            "pkg_version": pkg_version, "rev": _opt_pkg_rev(pkg_version)}


def _opt_pkg_extract_zip(zip_path, workdir):
    """从官方 zip 中挑选并解出 deepflow-agent 的 rpm/deb，返回 (路径, 文件名)。"""
    try:
        zf = zipfile.ZipFile(zip_path)
    except Exception:
        raise ValueError("不是有效的 zip 压缩包")
    with zf:
        infos = []
        for zi in zf.infolist():
            if zi.is_dir():
                continue
            base = os.path.basename(zi.filename.replace("\\", "/")).lower()
            if base.endswith((".rpm", ".deb")):
                if "upstart" in base:
                    continue
                infos.append(zi)
        if not infos:
            raise ValueError("zip 中没有可用的 systemd 版 rpm / deb 安装包；仅支持官方 deepflow-agent-rpm.zip / deepflow-agent-deb.zip（二进制 tar.gz 暂不支持）")

        def score(zi):
            base = os.path.basename(zi.filename.replace("\\", "/")).lower()
            s = 0
            if "deepflow-agent" in base and "tools" not in base:
                s -= 20
            if "tools" in base:
                s += 100
            if base.endswith(".deb"):
                if "systemd" in base and "upstart" not in base:
                    s -= 10
                if "upstart" in base:
                    s += 50
            return s

        infos.sort(key=score)
        errors = []
        for zi in infos:
            if zi.file_size > _OPT_PKG_MAX_BYTES:
                errors.append("%s 过大" % os.path.basename(zi.filename))
                continue
            member = zi.filename.replace("\\", "/")
            if member.startswith("/") or ".." in member.split("/"):
                continue
            base = os.path.basename(member)
            dest = os.path.join(workdir, re.sub(r"[^A-Za-z0-9_.-]", "_", base)[:120])
            try:
                with zf.open(zi) as src, open(dest, "wb") as dst:
                    written = 0
                    while True:
                        chunk = src.read(1024 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > _OPT_PKG_MAX_BYTES:
                            raise ValueError("解压后安装包超过单包大小上限")
                        dst.write(chunk)
                _opt_pkg_inspect_file(dest)
                return dest, base
            except Exception as e:
                errors.append("%s：%s" % (base, str(e)[:120]))
                try:
                    os.remove(dest)
                except Exception:
                    pass
        raise ValueError("zip 中没有可用的 deepflow-agent 安装包（%s）" % ("；".join(errors[:3]) or "不支持的文件"))


def _opt_pkg_public(p):
    return {
        "id": p.get("id") or "", "name": p.get("name") or "",
        "version": p.get("version") or "", "arch": p.get("arch") or "",
        "format": p.get("format") or "", "pkg_version": p.get("pkg_version") or "",
        "rev": p.get("rev"), "filename": p.get("filename") or "",
        "source": p.get("source") or "", "size": p.get("size") or 0,
        "sha256": p.get("sha256") or "", "uploaded_at": p.get("uploaded_at") or 0,
        "uploaded_by": p.get("uploaded_by") or "", "note": p.get("note") or "",
    }


def _opt_pkg_all():
    with _OPT_LOCK:
        return [dict(p) for p in (_OPT_STORE.get("agent_packages") or [])
                if isinstance(p, dict)]


def _opt_pkg_view():
    pkgs = _opt_pkg_all()
    pkgs.sort(key=lambda p: (str(p.get("arch") or ""), str(p.get("format") or "")))
    pkgs.sort(key=lambda p: _opt_version_key(str(p.get("version") or "")), reverse=True)
    versions = OrderedDict()
    for p in pkgs:
        v = str(p.get("version") or "")
        g = versions.get(v)
        if not g:
            g = {"version": v, "count": 0, "arches": OrderedDict(),
                 "formats": [], "revs": []}
            versions[v] = g
        g["count"] += 1
        fmts = g["arches"].setdefault(str(p.get("arch") or ""), [])
        f = str(p.get("format") or "")
        if f and f not in fmts:
            fmts.append(f)
        if f and f not in g["formats"]:
            g["formats"].append(f)
        if p.get("rev") is not None and p.get("rev") not in g["revs"]:
            g["revs"].append(p.get("rev"))
    vlist = []
    for v, g in versions.items():
        vlist.append({
            "version": v, "count": g["count"],
            "arches": {k: sorted(vv) for k, vv in g["arches"].items()},
            "formats": sorted(g["formats"]), "revs": sorted(g["revs"]),
        })
    total = sum(int(p.get("size") or 0) for p in pkgs)
    return {
        "ok": True,
        "packages": [_opt_pkg_public(p) for p in pkgs],
        "versions": vlist,
        "summary": {"packages": len(pkgs), "versions": len(vlist), "total_bytes": total},
        "limits": {"max_bytes": _OPT_PKG_MAX_BYTES,
                   "total_max_bytes": _OPT_PKG_TOTAL_MAX,
                   "max_targets": _OPT_INSTALL_MAX_TARGETS,
                   "arches": list(_OPT_INSTALL_ARCHES),
                   "controller_port_default": _OPT_CONTROLLER_PORT_DEFAULT},
        "capabilities": _opt_install_capabilities(),
        "generated_at": _opt_now_ms(),
    }


def _opt_running_install_pkg_ids():
    out = set()
    with _OPT_LOCK:
        for j in _OPT_JOBS.values():
            if j.get("status") == "running" and j.get("kind") == "agent_install":
                for x in (j.get("meta") or {}).get("package_ids") or []:
                    out.add(str(x))
    return out


def _opt_pkg_delete(pid):
    pid = _opt_text(pid, 40)
    if not pid:
        raise ApiError("缺少安装包 ID")
    if pid in _opt_running_install_pkg_ids():
        raise ApiError("该安装包正在被安装 / 检测任务使用，请等待任务结束")
    with _OPT_LOCK:
        pkgs = _OPT_STORE.setdefault("agent_packages", [])
        rec = next((p for p in pkgs if str(p.get("id")) == pid), None)
        if not rec:
            raise ApiError("安装包不存在")
        pkgs.remove(rec)
        _opt_store_save_locked()
    try:
        fp = os.path.join(_OPT_PKG_DIR, os.path.basename(str(rec.get("stored") or "")))
        if rec.get("stored") and os.path.isfile(fp):
            os.remove(fp)
    except Exception:
        pass
    return _opt_pkg_view()


def _opt_pkg_rename(pid, version):
    version = str(version or "").strip()
    if not _OPT_PKG_VERSION_RE.match(version):
        raise ApiError("版本标识无效：请填写 1-32 位字母 / 数字 / . _ + -，例如 v7.0")
    pid = _opt_text(pid, 40)
    if pid in _opt_running_install_pkg_ids():
        raise ApiError("该安装包正在被安装 / 检测任务使用，请等待任务结束")
    with _OPT_LOCK:
        pkgs = _OPT_STORE.setdefault("agent_packages", [])
        rec = next((p for p in pkgs if str(p.get("id")) == pid), None)
        if not rec:
            raise ApiError("安装包不存在")
        for p in pkgs:
            if p is not rec and p.get("version") == version \
                    and p.get("arch") == rec.get("arch") \
                    and p.get("format") == rec.get("format"):
                raise ApiError("版本 %s 已存在相同架构 / 格式的安装包" % version)
        rec["version"] = version
        rec["updated_at"] = _opt_now_ms()
        _opt_store_save_locked()
    return _opt_pkg_view()


def _opt_pkg_upload(handler, parsed):
    if not handler._auth_user():
        handler._send(401, json.dumps({"ok": False, "error": "未登录", "login": True},
                                      ensure_ascii=False))
        return
    qs = urllib.parse.parse_qs(parsed.query)
    version = str((qs.get("version") or [""])[0] or "").strip()
    filename = str((qs.get("filename") or [""])[0] or "").strip()
    filename = os.path.basename(filename.replace("\\", "/"))[:200]
    try:
        if not _OPT_PKG_VERSION_RE.match(version):
            raise ValueError("版本标识无效：请填写 1-32 位字母 / 数字 / . _ + -，例如 v7.0")
        if not filename:
            raise ValueError("缺少文件名")
        low = filename.lower()
        if low.endswith((".tar.gz", ".tgz", ".tar")):
            raise ValueError("暂不支持二进制 tar.gz 安装包；请上传官方 rpm / deb 文件，或包含它们的 deepflow-agent-rpm.zip / deepflow-agent-deb.zip")
        if not low.endswith((".rpm", ".deb", ".zip")):
            raise ValueError("仅支持 .rpm / .deb / .zip 安装包")
        if low.endswith(".deb") and "upstart" in low:
            raise ValueError("该 .deb 是 upstart 版本；当前仅支持 systemd 主机，请上传 *.systemd.deb 或官方 deepflow-agent-deb.zip")
        try:
            length = int(handler.headers.get("Content-Length") or 0)
        except Exception:
            length = 0
        if length <= 0:
            raise ValueError("上传内容为空")
        if length > _OPT_PKG_MAX_BYTES:
            raise ValueError("安装包超过单包大小上限 %d MB" % (_OPT_PKG_MAX_BYTES // (1024 * 1024)))
        pkgs = _opt_pkg_all()
        total = sum(int(p.get("size") or 0) for p in pkgs)
        if total + length > _OPT_PKG_TOTAL_MAX:
            raise ValueError("安装包存储空间不足：总上限 %d MB，当前已用约 %d MB" % (
                _OPT_PKG_TOTAL_MAX // (1024 * 1024), total // (1024 * 1024)))
        os.makedirs(_OPT_PKG_DIR, exist_ok=True)
        tmpdir = tempfile.mkdtemp(prefix=".upload-", dir=_OPT_PKG_DIR)
        raw_path = os.path.join(tmpdir, "upload.bin")
        got = 0
        try:
            sha = hashlib.sha256()
            with open(raw_path, "wb") as out:
                while got < length:
                    chunk = handler.rfile.read(min(1024 * 1024, length - got))
                    if not chunk:
                        break
                    out.write(chunk)
                    sha.update(chunk)
                    got += len(chunk)
            if got != length:
                raise ValueError("上传中断：只收到 %d / %d 字节，请重试" % (got, length))
            with open(raw_path, "rb") as f:
                head = f.read(8)
            if low.endswith(".zip") or head[:2] == b"PK":
                if head[:2] != b"PK":
                    raise ValueError("文件扩展名为 .zip，但内容不是有效 zip")
                pkg_path, source_name = _opt_pkg_extract_zip(raw_path, tmpdir)
                meta = _opt_pkg_inspect_file(pkg_path)
            else:
                meta = _opt_pkg_inspect_file(raw_path)
                pkg_path = raw_path
                source_name = filename
            size = os.path.getsize(pkg_path)
            if size <= 0 or size > _OPT_PKG_MAX_BYTES:
                raise ValueError("安装包大小异常（%d 字节）" % size)
            pkg_sha = sha.hexdigest() if pkg_path == raw_path else _opt_pkg_sha256(pkg_path)
            with _OPT_LOCK:
                all_pkgs = _OPT_STORE.setdefault("agent_packages", [])
                dup = next((p for p in all_pkgs
                            if p.get("version") == version
                            and p.get("arch") == meta["arch"]
                            and p.get("format") == meta["format"]), None)
                if dup:
                    raise ValueError("已存在相同版本 / 架构 / 格式的安装包：%s / %s / %s；如需替换请先在列表中删除" % (
                        version, meta["arch"], meta["format"]))
                if sum(int(p.get("size") or 0) for p in all_pkgs) + size > _OPT_PKG_TOTAL_MAX:
                    raise ValueError("安装包存储空间不足，请先删除旧安装包")
                pid = "pkg_" + uuid.uuid4().hex[:12]
                stored = pid + "." + meta["format"]
                final_path = os.path.join(_OPT_PKG_DIR, stored)
                try:
                    os.replace(pkg_path, final_path)
                except OSError:
                    shutil.move(pkg_path, final_path)
                rec = {
                    "id": pid, "name": meta["name"], "version": version,
                    "arch": meta["arch"], "format": meta["format"],
                    "pkg_version": meta["pkg_version"], "rev": meta.get("rev"),
                    "filename": source_name, "source": filename,
                    "stored": stored, "size": size, "sha256": pkg_sha,
                    "uploaded_at": _opt_now_ms(),
                    "uploaded_by": handler._auth_user() or "",
                    "note": "",
                }
                all_pkgs.append(rec)
                try:
                    _opt_store_save_locked()
                except Exception:
                    all_pkgs.remove(rec)
                    try:
                        os.remove(final_path)
                    except Exception:
                        pass
                    raise
            handler._send(200, json.dumps({
                "ok": True, "package": _opt_pkg_public(rec), **_opt_pkg_view(),
            }, ensure_ascii=False))
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    except ValueError as e:
        handler._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
    except Exception as e:
        handler._send(500, json.dumps({
            "ok": False, "error": "上传安装包失败：%s" % str(e)[:300],
        }, ensure_ascii=False))


def _opt_pkg_init():
    """启动时清理缺失文件对应的元数据与残留上传临时目录。"""
    changed = False
    with _OPT_LOCK:
        pkgs = _OPT_STORE.get("agent_packages") or []
        kept = []
        for p in pkgs:
            if not isinstance(p, dict):
                continue
            stored = os.path.basename(str(p.get("stored") or ""))
            if stored and os.path.isfile(os.path.join(_OPT_PKG_DIR, stored)):
                kept.append(p)
            else:
                changed = True
        _OPT_STORE["agent_packages"] = kept
        if changed:
            try:
                _opt_store_save_locked()
            except Exception:
                pass
    try:
        if os.path.isdir(_OPT_PKG_DIR):
            cutoff = time.time() - 3600
            for name in os.listdir(_OPT_PKG_DIR):
                if name.startswith(".upload-") or name.startswith(".tmp-"):
                    fp = os.path.join(_OPT_PKG_DIR, name)
                    try:
                        if os.path.getmtime(fp) < cutoff:
                            if os.path.isdir(fp):
                                shutil.rmtree(fp, ignore_errors=True)
                            else:
                                os.remove(fp)
                    except Exception:
                        pass
    except Exception:
        pass


# ---- 新版本号语法：3.6 兼容；SSH 能力探测
_OPT_SSH_INFO = {"at": 0.0, "data": None}
_OPT_SSH_LOCK = threading.Lock()


def _opt_ssh_version():
    try:
        p = subprocess.run(["ssh", "-V"], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=5)
        text = (p.stderr or b"").decode("utf-8", "replace") + \
            (p.stdout or b"").decode("utf-8", "replace")
        m = re.search(r"OpenSSH_(\d+)\.(\d+)", text)
        return (int(m.group(1)), int(m.group(2))) if m else None
    except Exception:
        return None


def _opt_install_capabilities():
    now = time.time()
    with _OPT_SSH_LOCK:
        cached = _OPT_SSH_INFO.get("data")
        if cached and now - _OPT_SSH_INFO.get("at", 0) < 60:
            return dict(cached)
    ssh = shutil.which("ssh")
    ver = _opt_ssh_version() if ssh else None
    reasons = []
    if os.name == "nt":
        reasons.append("当前平台为 Windows，密码 SSH 直连安装仅支持 Linux 服务器；可改用「生成手动安装脚本」")
    if not ssh:
        reasons.append("运行环境未安装 OpenSSH 客户端（ssh）")
    elif ver is not None and ver < (7, 6):
        reasons.append("OpenSSH 客户端版本过低（%d.%d），需要 7.6+ 以支持 accept-new；请升级或使用手动安装脚本" % ver)
    data = {
        "platform": "windows" if os.name == "nt" else "posix",
        "ssh": ssh or "",
        "ssh_version": ("%d.%d" % ver) if ver else "",
        "askpass": os.name != "nt",
        "ready": not reasons,
        "reason": "；".join(reasons),
    }
    with _OPT_SSH_LOCK:
        _OPT_SSH_INFO.update({"at": now, "data": data})
    return dict(data)


def _opt_target_host_valid(host):
    h = str(host or "").strip()
    if not h or len(h) > 253:
        return False
    if any(c in h for c in " \t\r\n'\"`$;&|<>\\"):
        return False
    try:
        ipaddress.ip_address(h)
        return True
    except Exception:
        pass
    return bool(_OPT_INSTALL_HOST_RE.match(h))


def _opt_install_target_clean(raw, idx, default_port=22, default_user="root"):
    if not isinstance(raw, dict):
        raise ApiError("第 %d 个目标节点格式无效" % (idx + 1))
    host = str(raw.get("host") or raw.get("ip") or "").strip()
    h = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    if not h:
        raise ApiError("第 %d 个目标节点缺少 IP / 主机名" % (idx + 1))
    if not _opt_target_host_valid(h):
        raise ApiError("目标节点格式无效：%s" % host[:80])
    try:
        port = int(raw.get("port") if raw.get("port") not in (None, "") else default_port)
    except Exception:
        raise ApiError("目标节点 %s 的 SSH 端口无效" % host[:80])
    if port < 1 or port > 65535:
        raise ApiError("目标节点 %s 的 SSH 端口必须在 1-65535 之间" % host[:80])
    user = str(raw.get("user") or default_user or "root").strip()
    if not _OPT_INSTALL_USER_RE.match(user):
        raise ApiError("目标节点 %s 的用户名格式无效" % host[:80])
    pw = raw.get("password")
    if not isinstance(pw, str) or pw == "":
        raise ApiError("目标节点 %s 缺少登录密码" % host[:80])
    if len(pw) > 1024 or any(c in pw for c in ("\x00", "\n", "\r")):
        raise ApiError("目标节点 %s 的登录密码无效（过长或包含换行 / NUL）" % host[:80])
    sudo_pw = raw.get("sudo_password")
    if sudo_pw is None:
        sudo_pw = ""
    if not isinstance(sudo_pw, str):
        raise ApiError("目标节点 %s 的 sudo 密码格式无效" % host[:80])
    if len(sudo_pw) > 1024 or any(c in sudo_pw for c in ("\x00", "\n", "\r")):
        raise ApiError("目标节点 %s 的 sudo 密码无效（过长或包含换行 / NUL）" % host[:80])
    return {"host": h, "port": port, "user": user,
            "password": pw, "sudo_password": sudo_pw}


def _opt_install_targets_clean(raw_targets):
    if not isinstance(raw_targets, list) or not raw_targets:
        raise ApiError("请至少填写一个目标节点")
    if len(raw_targets) > _OPT_INSTALL_MAX_TARGETS:
        raise ApiError("目标节点最多 %d 个，请分批执行" % _OPT_INSTALL_MAX_TARGETS)
    out = []
    seen = set()
    for i, raw in enumerate(raw_targets):
        t = _opt_install_target_clean(raw, i)
        key = "%s:%d" % (t["host"].lower(), t["port"])
        if key in seen:
            raise ApiError("目标节点重复：%s:%d（同一主机端口只需填写一次）" % (t["host"], t["port"]))
        seen.add(key)
        out.append(t)
    return out


def _opt_target_label(t):
    return "%s:%d" % (t.get("host") or "", int(t.get("port") or 22))


def _opt_install_pick_format(info):
    has_rpm = bool(info.get("rpm"))
    has_dpkg = bool(info.get("dpkg"))
    distro = info.get("distro") or ""
    if distro == "deb" and has_dpkg:
        return "deb"
    if distro == "rpm" and has_rpm:
        return "rpm"
    if has_rpm and not has_dpkg:
        return "rpm"
    if has_dpkg and not has_rpm:
        return "deb"
    if has_rpm and has_dpkg:
        return "deb" if distro == "deb" else "rpm"
    return ""


def _opt_parse_probe_output(text):
    d = {}
    for line in str(text or "").splitlines():
        if line.startswith("DF_") and "=" in line:
            k, _, v = line.partition("=")
            k = k.strip()
            if k and k not in d:
                d[k] = v.strip()
    return {
        "probe_done": d.get("DF_PROBE_DONE") == "yes",
        "uid": _opt_int_or_none(d.get("DF_UID")),
        "arch": d.get("DF_ARCH") or "",
        "systemd": d.get("DF_SYSTEMD") == "yes",
        "container": d.get("DF_CONTAINER") == "yes",
        "virt": d.get("DF_VIRT") or "",
        "os": d.get("DF_OS") or "",
        "distro": d.get("DF_DISTRO") or "",
        "rpm": d.get("DF_RPM") == "yes",
        "dpkg": d.get("DF_DPKG") == "yes",
        "has_yaml": d.get("DF_HAS_YAML") == "yes",
        "service": d.get("DF_SERVICE") or "",
        "installed": d.get("DF_INSTALLED") or "",
        "tmp_free_kb": _opt_int_or_none(d.get("DF_TMP_FREE_KB")),
        "sudo_nopasswd": d.get("DF_SUDO_NOPASSWD") == "yes",
    }


def _opt_installed_info(raw):
    raw = str(raw or "").strip()
    if not raw:
        return {}
    kind, _, ver = raw.partition(":")
    if not ver:
        return {}
    if kind == "binary":
        return {"kind": "binary", "version": ver, "rev": _opt_pkg_rev(ver),
                "display": "rev " + ver}
    return {"kind": kind, "version": ver, "rev": _opt_pkg_rev(ver),
            "display": ver}


def _opt_installed_same(inst, pkg):
    if not inst or not inst.get("version"):
        return False
    if inst.get("kind") in ("rpm", "deb"):
        return str(inst.get("version")) == str(pkg.get("pkg_version") or "")
    if inst.get("kind") == "binary":
        return inst.get("rev") is not None and inst.get("rev") == pkg.get("rev")
    return False


def _opt_parse_markers(text):
    out = {}
    for line in str(text or "").splitlines():
        if line.startswith("DF_") and "=" in line:
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip()
    return out


def _opt_tail_text(text, limit=320):
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s[-limit:]


def _opt_ssh_error_text(res):
    if res.get("timed_out"):
        return "SSH 连接或远程命令执行超时"
    err = (res.get("stderr") or "").strip() or (res.get("stdout") or "").strip()
    if not err:
        return "SSH 退出码 %s" % res.get("exit_code")
    low = err.lower()
    if "permission denied" in low:
        return "认证失败：用户名或密码错误，或目标 sshd 未开启密码登录"
    if "connection refused" in low:
        return "连接被拒绝：请检查目标 IP、SSH 端口与 sshd 是否启动"
    if "no route to host" in low or "network is unreachable" in low:
        return "网络不可达：请检查目标 IP 与网络连通性"
    if "connection timed out" in low or "operation timed out" in low:
        return "连接超时：请检查网络、防火墙与 SSH 端口"
    if "host key verification failed" in low:
        return "目标主机密钥与已记录值不一致（可能重装过系统）；请删除平台数据目录下 agent_install_known_hosts 中该主机记录后重试"
    if "kex_exchange_identification" in low or "connection closed" in low:
        return "SSH 握手失败或连接被关闭：请确认目标是标准 sshd 且未限制来源"
    lines = [x.strip() for x in err.splitlines() if x.strip()]
    return " / ".join(lines[-3:])[:300]


def _opt_ssh_run(target, command, stdin_bytes=None, stdin_file=None,
                 timeout=30, max_stdout=8192):
    """通过 OpenSSH 客户端 + SSH_ASKPASS 以密码登录执行远程命令。

    密码只写入本次调用创建的 0600 临时文件，由 askpass helper 读取；执行完立即删除。
    """
    caps = _opt_install_capabilities()
    if not caps.get("ready"):
        return {"ok": False, "exit_code": None, "stdout": "", "stderr": caps.get("reason") or "SSH 不可用",
                "timed_out": False, "elapsed_ms": 0}
    ssh_bin = caps.get("ssh") or "ssh"
    host = target.get("host") or ""
    port = int(target.get("port") or 22)
    user = target.get("user") or "root"
    password = target.get("password") or ""
    t0 = time.time()
    tmpdir = None
    try:
        tmpdir = tempfile.mkdtemp(prefix="df-ssh-")
        os.chmod(tmpdir, 0o700)
        passfile = os.path.join(tmpdir, "askpass.pass")
        helper = os.path.join(tmpdir, "askpass.sh")
        with open(passfile, "wb") as f:
            f.write((password + "\n").encode("utf-8"))
        os.chmod(passfile, 0o600)
        with open(helper, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\ncat \"$DF_ASKPASS_FILE\"\n")
        os.chmod(helper, 0o700)
        env = dict(os.environ)
        env["DF_ASKPASS_FILE"] = passfile
        env["SSH_ASKPASS"] = helper
        env["SSH_ASKPASS_REQUIRE"] = "force"
        env["DISPLAY"] = env.get("DISPLAY") or ":0"
        env.pop("SSH_AUTH_SOCK", None)
        try:
            os.makedirs(os.path.dirname(_OPT_INSTALL_KNOWN_HOSTS), exist_ok=True)
        except Exception:
            pass
        cmd = [ssh_bin,
               "-o", "PubkeyAuthentication=no",
               "-o", "PreferredAuthentications=password,keyboard-interactive",
               "-o", "NumberOfPasswordPrompts=1",
               "-o", "ConnectTimeout=%d" % _OPT_INSTALL_SSH_CONNECT_TIMEOUT,
               "-o", "StrictHostKeyChecking=accept-new",
               "-o", "UserKnownHostsFile=%s" % _OPT_INSTALL_KNOWN_HOSTS,
               "-o", "LogLevel=ERROR",
               "-o", "ServerAliveInterval=5",
               "-o", "ServerAliveCountMax=3",
               "-p", str(port),
               "%s@%s" % (user, host),
               command]
        kwargs = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE,
                  "stderr": subprocess.PIPE, "env": env}
        if os.name != "nt":
            kwargs["start_new_session"] = True
        p = subprocess.Popen(cmd, **kwargs)
        out_chunks = []
        err_chunks = []

        def read_stream(stream, chunks, limit):
            total = 0
            try:
                while True:
                    b = stream.read(4096)
                    if not b:
                        break
                    if total < limit:
                        chunks.append(b[:limit - total])
                    total += len(b)
            except Exception:
                pass

        def write_stdin():
            try:
                if stdin_bytes is not None:
                    p.stdin.write(stdin_bytes)
                elif stdin_file:
                    with open(stdin_file, "rb") as f:
                        while True:
                            b = f.read(262144)
                            if not b:
                                break
                            p.stdin.write(b)
                p.stdin.close()
            except Exception:
                pass

        t_out = threading.Thread(target=read_stream, args=(p.stdout, out_chunks, max_stdout))
        t_err = threading.Thread(target=read_stream, args=(p.stderr, err_chunks, 4096))
        t_in = threading.Thread(target=write_stdin)
        for th in (t_out, t_err, t_in):
            th.daemon = True
            th.start()
        timed_out = False
        try:
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                p.kill()
            except Exception:
                pass
            try:
                rc = p.wait(timeout=5)
            except Exception:
                rc = None
        for th in (t_out, t_err, t_in):
            th.join(timeout=2)
        out = b"".join(out_chunks).decode("utf-8", "replace")
        err = b"".join(err_chunks).decode("utf-8", "replace")
        return {"ok": (not timed_out) and rc == 0, "exit_code": rc,
                "stdout": out, "stderr": err, "timed_out": timed_out,
                "elapsed_ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"ok": False, "exit_code": None, "stdout": "",
                "stderr": str(e)[:300], "timed_out": False,
                "elapsed_ms": int((time.time() - t0) * 1000)}
    finally:
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)


def _opt_install_exec_remote(target, script, is_root, sudo_pw="", nopasswd=False):
    b64 = base64.b64encode(script.encode("utf-8")).decode("ascii")
    inner = "echo %s | base64 -d | bash" % b64
    if is_root:
        remote = "bash -c '%s'" % inner
        stdin_bytes = b""
    elif sudo_pw:
        remote = "sudo -S -p '' bash -c '%s'" % inner
        stdin_bytes = (sudo_pw + "\n").encode("utf-8")
    elif nopasswd:
        remote = "sudo -n bash -c '%s'" % inner
        stdin_bytes = b""
    else:
        return {"ok": False, "exit_code": None, "stdout": "", "stderr": "",
                "timed_out": False, "elapsed_ms": 0, "need_sudo": True}
    return _opt_ssh_run(target, remote, stdin_bytes=stdin_bytes,
                        timeout=_OPT_INSTALL_EXEC_TIMEOUT, max_stdout=16384)


def _opt_build_remote_install_script(pkg, remote_pkg, yaml_text, overwrite):
    fmt = str(pkg.get("format") or "rpm")
    delim = "EOF_DF_AGENT_" + uuid.uuid4().hex[:8].upper()
    lines = [
        "#!/bin/bash",
        "set -euo pipefail",
        "export LC_ALL=C",
        "PKG='%s'" % remote_pkg,
        "YAML='/etc/deepflow-agent.yaml'",
        "OVERWRITE='%s'" % ("yes" if overwrite else "no"),
        "HAD_YAML=no",
        "WROTE_CONFIG=no",
        "BACKUP=''",
        'cleanup() { rm -f "$PKG"; }',
        "trap cleanup EXIT",
        'if [ -f "$YAML" ]; then',
        "  HAD_YAML=yes",
        '  BACKUP="$YAML.bak.$(date +%s)"',
        '  cp -a "$YAML" "$BACKUP"',
        "fi",
        "if [ '%s' = 'deb' ]; then" % fmt,
        "  if ! command -v dpkg >/dev/null 2>&1; then echo 'DF_ERR=missing_dpkg'; exit 11; fi",
        '  if ! dpkg -i "$PKG"; then echo \'DF_ERR=package_install_failed\'; exit 12; fi',
        "else",
        "  if ! command -v rpm >/dev/null 2>&1; then echo 'DF_ERR=missing_rpm'; exit 11; fi",
        '  if ! rpm -Uvh --replacepkgs --oldpackage "$PKG"; then echo \'DF_ERR=package_install_failed\'; exit 12; fi',
        "fi",
        'if [ "$OVERWRITE" = "yes" ] || [ "$HAD_YAML" = "no" ]; then',
        '  cat > "$YAML" <<' + "'" + delim + "'",
        yaml_text.rstrip("\n"),
        delim,
        '  chmod 644 "$YAML" 2>/dev/null || true',
        "  WROTE_CONFIG=yes",
        "else",
        '  if [ -n "$BACKUP" ] && [ -f "$BACKUP" ]; then cp -a "$BACKUP" "$YAML"; fi',
        "fi",
        "systemctl daemon-reload >/dev/null 2>&1 || true",
        "if ! systemctl enable deepflow-agent >/dev/null 2>&1; then echo 'DF_ERR=enable_failed'; exit 13; fi",
        "if ! systemctl restart deepflow-agent; then echo 'DF_ERR=restart_failed'; exit 13; fi",
        "sleep 2",
        'SVC=$(systemctl is-active deepflow-agent 2>/dev/null || true)',
        'echo "DF_SERVICE=$SVC"',
        'echo "DF_CONFIG_WRITTEN=$WROTE_CONFIG"',
        'echo "DF_BACKUP=$BACKUP"',
        'if [ "$SVC" != \'active\' ]; then',
        "  echo 'DF_ERR=service_not_active'",
        "  systemctl --no-pager -l status deepflow-agent 2>&1 | head -30 || true",
        "  exit 14",
        "fi",
        "echo 'DF_INSTALL_OK=yes'",
    ]
    return "\n".join(lines) + "\n"


def _opt_remote_install_error(res):
    markers = _opt_parse_markers(res.get("stdout") or "")
    code = markers.get("DF_ERR") or ""
    text = (res.get("stderr") or "") + "\n" + (res.get("stdout") or "")
    low = text.lower()
    if "incorrect password" in low or "sorry, try again" in low:
        return "sudo 密码错误"
    if "not in the sudoers" in low or "is not allowed to execute" in low:
        return "该用户没有 sudo 权限"
    if code == "package_install_failed":
        return "安装包安装失败：" + (_opt_tail_text(text) or "rpm / dpkg 返回失败")
    if code == "service_not_active":
        return "服务未能启动：" + (_opt_tail_text(text) or "systemctl 未返回 active")
    if code:
        return "安装失败（%s）：%s" % (code, _opt_tail_text(text))
    return "安装失败：" + (_opt_tail_text(text) or ("退出码 %s" % res.get("exit_code")))


def _opt_agent_install_node(target, plan, spec):
    dry_run = bool(spec.get("dry_run"))
    version = spec.get("version") or ""
    force = bool(spec.get("force"))
    overwrite = bool(spec.get("overwrite_config"))
    probe = _opt_ssh_run(target, _OPT_INSTALL_PROBE_SCRIPT,
                         timeout=_OPT_INSTALL_SSH_TIMEOUT, max_stdout=16384)
    if not probe.get("ok"):
        return "fail", "SSH 登录 / 探测失败：" + _opt_ssh_error_text(probe)
    info = _opt_parse_probe_output(probe.get("stdout") or "")
    if not info.get("probe_done"):
        return "fail", "目标主机探测输出不完整（需为可用的 Linux 主机，且登录 shell 能执行 POSIX sh）"
    if info.get("container"):
        v = info.get("virt") or "容器环境"
        return "fail", "检测到容器环境（%s），本页仅支持非容器主机；容器类型采集器请通过 K8s / Docker 方式安装" % v
    if not info.get("systemd"):
        return "fail", "目标主机未使用 systemd 或缺少 systemctl；当前仅支持 systemd 非容器主机"
    raw_arch = info.get("arch") or ""
    arch = _OPT_ARCH_ALIASES.get(raw_arch.lower(), raw_arch.lower())
    if arch not in _OPT_INSTALL_ARCHES:
        return "fail", "目标架构 %s 不在支持范围（当前仅支持 %s）；缺少对应安装包" % (
            raw_arch or "未知", " / ".join(_OPT_INSTALL_ARCHES))
    fmt = _opt_install_pick_format(info)
    if not fmt:
        return "fail", "目标主机找不到可用的包管理器（需要 rpm 或 dpkg）"
    avail = sorted(set("%s/%s" % (p.get("arch"), p.get("format"))
                       for p in (spec.get("packages") or [])))
    pkg = plan.get((arch, fmt))
    if not pkg:
        same_arch = sorted(set(str(p.get("format") or "") for p in (spec.get("packages") or [])
                               if p.get("arch") == arch and p.get("format")))
        if same_arch:
            return "fail", "目标架构 %s 缺少版本 %s 的 %s 安装包（该架构已有：%s；当前已上传：%s）；请上传对应格式的安装包" % (
                arch, version, fmt, ", ".join(same_arch), ", ".join(avail) or "无")
        return "fail", "目标架构 %s 缺少版本 %s 的安装包（需要 %s/%s；当前已上传：%s）；请上传对应架构的安装包" % (
            arch, version, arch, fmt, ", ".join(avail) or "无")
    inst = _opt_installed_info(info.get("installed") or "")
    svc = (info.get("service") or "").strip()
    same = _opt_installed_same(inst, pkg)
    summary = "架构 %s · %s · 包 %s（rev %s）" % (
        arch, fmt, pkg.get("filename") or pkg.get("pkg_version"),
        pkg.get("rev") if pkg.get("rev") is not None else "?")
    free_kb = info.get("tmp_free_kb")
    if free_kb is not None and free_kb >= 0:
        need_kb = int(pkg.get("size") or 0) // 1024 + 50 * 1024
        if free_kb < need_kb:
            return "fail", "目标 /tmp 可用空间不足（需要约 %d MB，剩余 %d MB）；%s" % (
                need_kb // 1024, free_kb // 1024, summary)
    if same and svc == "active":
        if force:
            if dry_run:
                return "ok", "%s；已安装同版本且服务运行中，将强制重装" % summary
        else:
            msg = "已安装同版本（%s）且服务运行中" % (inst.get("display") or inst.get("version"))
            if dry_run:
                return "ok", "%s；%s；检测通过，安装时会跳过（勾选「强制重装」可重装）" % (summary, msg)
            return "skip", "%s；%s；跳过（勾选「强制重装」可重装）" % (summary, msg)
    cur_note = ""
    if inst.get("version"):
        cur_note = "；当前已安装 %s" % (inst.get("display") or inst.get("version"))
        if inst.get("rev") is not None and pkg.get("rev") is not None:
            if inst.get("rev") < pkg.get("rev"):
                cur_note += "，将升级到 rev %s" % pkg.get("rev")
            elif inst.get("rev") > pkg.get("rev"):
                cur_note += "，将降级到 rev %s" % pkg.get("rev")
    elif svc and svc != "inactive":
        cur_note = "；当前服务状态 %s" % svc
    if dry_run:
        return "ok", "%s；检测通过%s；%s" % (
            summary, cur_note,
            "将写入 /etc/deepflow-agent.yaml（已有配置会先备份）" if overwrite else "将保留已有 /etc/deepflow-agent.yaml")
    # 实际安装：先传包并校验 SHA256
    local_path = os.path.join(_OPT_PKG_DIR, os.path.basename(str(pkg.get("stored") or "")))
    if not pkg.get("stored") or not os.path.isfile(local_path):
        return "fail", "安装包文件丢失（%s），请重新上传" % (pkg.get("filename") or pkg.get("id"))
    remote_pkg = "/tmp/df-agent-%s.%s" % (uuid.uuid4().hex[:12], str(pkg.get("format") or "pkg"))
    transfer_cmd = "cat > '%s' && sha256sum '%s'" % (remote_pkg, remote_pkg)
    tr = _opt_ssh_run(target, transfer_cmd, stdin_file=local_path,
                      timeout=_OPT_INSTALL_TRANSFER_TIMEOUT, max_stdout=4096)
    if not tr.get("ok"):
        return "fail", "传输安装包失败：" + _opt_ssh_error_text(tr)
    got = (tr.get("stdout") or "").strip().split()
    remote_sha = got[0] if got else ""
    if remote_sha != pkg.get("sha256"):
        _opt_ssh_run(target, "rm -f '%s'" % remote_pkg, timeout=10, max_stdout=100)
        return "fail", "目标主机校验安装包 SHA256 不一致（本地 %s，远端 %s），已中止安装" % (
            (pkg.get("sha256") or "")[:12], (remote_sha or "无")[:16])
    is_root = info.get("uid") == 0
    sudo_pw = target.get("sudo_password") or ""
    nopasswd = bool(info.get("sudo_nopasswd"))
    if not is_root and not sudo_pw and not nopasswd:
        _opt_ssh_run(target, "rm -f '%s'" % remote_pkg, timeout=10, max_stdout=100)
        return "fail", "用户 %s 不是 root，且未提供 sudo 密码（目标也未配置 NOPASSWD）；%s" % (
            target.get("user"), summary)
    script = _opt_build_remote_install_script(pkg, remote_pkg,
                                              (spec.get("config") or {}).get("yaml") or "",
                                              overwrite)
    ex = _opt_install_exec_remote(target, script, is_root, sudo_pw, nopasswd)
    if not ex.get("ok"):
        _opt_ssh_run(target, "rm -f '%s'" % remote_pkg, timeout=10, max_stdout=100)
        return "fail", "%s；%s" % (summary, _opt_remote_install_error(ex))
    markers = _opt_parse_markers(ex.get("stdout") or "")
    config_written = markers.get("DF_CONFIG_WRITTEN") == "yes"
    backup = markers.get("DF_BACKUP") or ""
    if markers.get("DF_INSTALL_OK") != "yes":
        return "fail", "%s；安装脚本未返回成功标记（%s）" % (
            summary, _opt_tail_text((ex.get("stdout") or "") + " " + (ex.get("stderr") or "")) or "无输出")
    msg = "%s；安装完成" % summary
    if config_written:
        msg += "，已写入 /etc/deepflow-agent.yaml" + ("（原配置备份：%s）" % backup if backup else "")
    else:
        msg += "，保留已有 /etc/deepflow-agent.yaml" + ("（已备份：%s）" % backup if backup else "")
    msg += "；服务 active"
    return "ok", msg


def _opt_agent_install_worker(job_id, spec):
    targets = spec.get("targets") or []
    pkgs = spec.get("packages") or []
    plan = {}
    for p in pkgs:
        plan[(str(p.get("arch") or ""), str(p.get("format") or ""))] = p
    current = _opt_job_get(job_id) or {}
    meta = dict(current.get("meta") or {})
    meta.update({"package_ids": [p.get("id") for p in pkgs],
                 "target_count": len(targets)})
    _opt_job_set(job_id, total=len(targets), meta=meta)
    action = "检测目标" if spec.get("dry_run") else "安装采集器"

    def one(t):
        label = _opt_target_label(t)
        secrets = [t.get("password") or "", t.get("sudo_password") or ""]

        def redact(msg):
            s = str(msg or "")
            for sec in secrets:
                if sec:
                    s = s.replace(sec, "***")
            return re.sub(r"\s+", " ", s).strip()[:400]

        try:
            status, msg = _opt_agent_install_node(t, plan, spec)
            _opt_job_add(job_id, label, status, redact(msg), action)
        except Exception as e:
            _opt_job_add(job_id, label, "fail", redact(str(e)) or "未知错误", action)

    with ThreadPoolExecutor(max_workers=max(1, min(4, len(targets) or 1))) as ex:
        futs = [ex.submit(one, t) for t in targets]
        for f in futs:
            try:
                f.result()
            except Exception as e:
                _opt_job_add(job_id, "未知节点", "fail", str(e)[:400], action)


def _opt_install_start(env, body, mode):
    body = body if isinstance(body, dict) else {}
    dry_run = (mode == "check")
    caps = _opt_install_capabilities()
    if not caps.get("ready"):
        raise ApiError("无法执行远程安装：%s；仍可使用「生成手动安装脚本」" % (caps.get("reason") or "当前平台不支持"))
    version = str(body.get("version") or "").strip()
    if not _OPT_PKG_VERSION_RE.match(version):
        raise ApiError("请选择安装包版本")
    pkgs = [p for p in _opt_pkg_all() if str(p.get("version") or "") == version]
    if not pkgs:
        raise ApiError("版本 %s 没有可用安装包，请先上传" % version)
    targets = _opt_install_targets_clean(body.get("targets"))
    # 先校验本地参数并快速失败，再读取 DeepFlow 的采集器组 / 控制器地址。
    cfg = _opt_install_config(env, body)
    force = _opt_as_bool(body.get("force"), False)
    overwrite_config = _opt_as_bool(body.get("overwrite_config"), True)
    warnings = list(cfg.get("warnings") or [])
    env_ver = str(env.get("version") or "")
    sm = _opt_version_major(version)
    em = _opt_version_major(env_ver)
    if sm is not None and em is not None and sm > em:
        warnings.append("所选采集器版本 %s 高于环境配置的 DeepFlow 版本 %s；采集器版本不得高于 Server 版本，否则可能注册失败" % (version, env_ver))
    spec = {
        "version": version, "packages": [dict(p) for p in pkgs],
        "targets": targets, "config": cfg,
        "force": force, "overwrite_config": overwrite_config,
        "dry_run": dry_run,
    }
    title = ("检测目标节点（不安装）" if dry_run else "批量安装采集器 %s" % version)
    meta = {
        "version": version, "package_ids": [p.get("id") for p in pkgs],
        "target_count": len(targets), "force": force,
        "overwrite_config": overwrite_config, "mode": mode,
        "warnings": warnings,
    }
    job = _opt_job_start("agent_install", env, title,
                         lambda jid: _opt_agent_install_worker(jid, spec),
                         dry_run=dry_run, meta=meta)
    return {"ok": True, "job": job, "warnings": warnings}


_opt_pkg_init()

# ---- 数据盘容量与数据库表大小（通过免密 SSH 在目标存储 / DeepFlow 节点执行命令）
def _opt_storage_clean(env, body, existing=None):
    body = body if isinstance(body, dict) else {}
    existing = existing if isinstance(existing, dict) else {}
    ssh_cfg = _inspection_ssh_config(env)
    host = _opt_text(body.get("host") if "host" in body else existing.get("host"), 253)
    if not host:
        raise ApiError("执行主机不能为空")
    if not re.match(r"^[A-Za-z0-9._:\-\[\]]{1,253}$", host):
        raise ApiError("执行主机格式无效")
    user = _opt_text(body.get("user") if "user" in body else existing.get("user")
                     or ssh_cfg["user"], 64)
    if not re.match(r"^[A-Za-z0-9._-]{1,64}$", user or ""):
        raise ApiError("SSH 用户名格式无效")
    try:
        port = int(body.get("port") if "port" in body else existing.get("port")
                   or ssh_cfg["port"])
    except Exception:
        raise ApiError("SSH 端口必须是数字")
    if port < 1 or port > 65535:
        raise ApiError("SSH 端口必须在 1-65535 之间")
    out = {"host": host, "user": user, "port": port}
    for key, default in (
            ("disk_command", _OPT_STORAGE_DISK_CMD),
            ("mysql_command", _OPT_STORAGE_MYSQL_CMD),
            ("clickhouse_command", _OPT_STORAGE_CH_CMD)):
        val = body.get(key) if key in body else existing.get(key)
        out[key] = _opt_text(val if val not in (None,) else default, 4000)
    if not any(out.get(k) for k in ("disk_command", "mysql_command", "clickhouse_command")):
        raise ApiError("至少保留一条采集命令")
    return out


def _opt_storage_suggest_host(env, stored=None):
    stored = stored if isinstance(stored, dict) else {}
    if stored.get("host"):
        return stored.get("host")
    ssh_cfg = _inspection_ssh_config(env)
    if ssh_cfg.get("extra_hosts"):
        return ssh_cfg["extra_hosts"][0]
    if env.get("kubeHost"):
        return env.get("kubeHost")
    try:
        rows = _opt_df_rows(env, "/api/deepflow-server/v1/controllers/")
        for r in rows:
            if r.get("IP"):
                return r.get("IP")
    except Exception:
        pass
    return ""


def _opt_storage_view(env):
    with _OPT_LOCK:
        stored = dict((_OPT_STORE.get("storage") or {}).get(env.get("id")) or {})
    ssh_cfg = _inspection_ssh_config(env)
    default_host = _opt_storage_suggest_host(env, stored)
    cfg = {
        "host": stored.get("host") or default_host or "",
        "user": stored.get("user") or ssh_cfg["user"],
        "port": stored.get("port") or ssh_cfg["port"],
        "disk_command": stored.get("disk_command") or _OPT_STORAGE_DISK_CMD,
        "mysql_command": stored.get("mysql_command") or _OPT_STORAGE_MYSQL_CMD,
        "clickhouse_command": stored.get("clickhouse_command") or _OPT_STORAGE_CH_CMD,
    }
    return {
        "environment": {"id": env.get("id"), "name": env.get("name") or env.get("id")},
        "config": cfg,
        "stored": bool(stored),
        "suggested_host": default_host,
        "ssh_enabled": bool(ssh_cfg.get("enabled")),
        "ssh_client": bool(shutil.which("ssh")),
        "defaults": {
            "disk_command": _OPT_STORAGE_DISK_CMD,
            "mysql_command": _OPT_STORAGE_MYSQL_CMD,
            "clickhouse_command": _OPT_STORAGE_CH_CMD,
        },
        "generated_at": _opt_now_ms(),
    }


def _opt_storage_save(env, body):
    with _OPT_LOCK:
        existing = dict((_OPT_STORE.get("storage") or {}).get(env.get("id")) or {})
    cfg = _opt_storage_clean(env, body, existing)
    with _OPT_LOCK:
        st = _OPT_STORE.setdefault("storage", {})
        st[env.get("id")] = cfg
        _opt_store_save_locked()
    return cfg


def _opt_parse_df(stdout):
    rows = []
    invalid = 0
    for line in str(stdout or "").splitlines():
        if not line.strip() or line.startswith("Filesystem"):
            continue
        parts = line.split(None, 5)
        if len(parts) < 6:
            invalid += 1
            continue
        try:
            size = int(parts[1]) * 1024
            used = int(parts[2]) * 1024
            avail = int(parts[3]) * 1024
        except Exception:
            invalid += 1
            continue
        pct = None
        try:
            pct = float(str(parts[4]).rstrip("%"))
        except Exception:
            pass
        rows.append({
            "filesystem": parts[0], "mount": parts[5],
            "size_bytes": size, "used_bytes": used, "avail_bytes": avail,
            "use_pct": pct,
        })
    rows.sort(key=lambda x: -(x.get("used_bytes") or 0))
    if not rows and str(stdout or "").strip():
        raise ValueError("df 输出格式无法解析")
    return rows


def _opt_parse_mysql(stdout):
    rows = []
    invalid = 0
    for line in str(stdout or "").splitlines():
        if not line.strip() or line.startswith("mysql:"):
            continue
        parts = line.split("\t")
        if len(parts) < 5:
            invalid += 1
            continue
        try:
            data_bytes = int(parts[3])
        except Exception:
            data_bytes = 0
        try:
            index_bytes = int(parts[4])
        except Exception:
            index_bytes = 0
        try:
            nrows = int(parts[2])
        except Exception:
            nrows = 0
        rows.append({
            "database": parts[0], "table": parts[1],
            "rows": nrows, "data_bytes": data_bytes, "index_bytes": index_bytes,
            "total_bytes": data_bytes + index_bytes,
        })
    rows.sort(key=lambda x: -(x.get("total_bytes") or 0))
    if not rows and str(stdout or "").strip() and invalid:
        raise ValueError("MySQL 输出格式无法解析")
    return rows


def _opt_parse_clickhouse(stdout):
    rows = []
    invalid = 0
    for line in str(stdout or "").splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 5:
            invalid += 1
            continue
        try:
            size = int(float(parts[2]))
        except Exception:
            size = 0
        try:
            nrows = int(float(parts[3]))
        except Exception:
            nrows = 0
        try:
            parts_n = int(float(parts[4]))
        except Exception:
            parts_n = 0
        rows.append({
            "database": parts[0], "table": parts[1],
            "total_bytes": size, "rows": nrows, "parts": parts_n,
        })
    rows.sort(key=lambda x: -(x.get("total_bytes") or 0))
    if not rows and str(stdout or "").strip() and invalid:
        raise ValueError("ClickHouse 输出格式无法解析")
    return rows


def _opt_storage_run(env, cfg):
    if not cfg.get("host"):
        raise ApiError("请先填写执行主机")
    if not shutil.which("ssh"):
        return {"ok": False, "error": "运行环境未安装 ssh 客户端", "host": cfg.get("host")}
    user = _opt_text(cfg.get("user"), 64)
    host = _opt_text(cfg.get("host"), 253)
    if not re.match(r"^[A-Za-z0-9._-]{1,64}$", user) or not re.match(
            r"^[A-Za-z0-9._:\-\[\]]{1,253}$", host):
        raise ApiError("SSH 主机或用户名格式无效")
    try:
        port = int(cfg.get("port") or 22)
    except Exception:
        port = 22
    probe = _inspection_ssh_exec(host, user, port, "true", timeout=10, max_stdout=100)
    if not probe.get("ok"):
        return {
            "ok": False, "host": host, "user": user, "port": port,
            "error": "SSH 连接失败：" + (probe.get("stderr") or probe.get("stdout") or "未知错误"),
            "ssh": probe, "generated_at": _opt_now_ms(),
        }
    commands = {
        "disk": ("disk", cfg.get("disk_command") or "", _opt_parse_df),
        "mysql": ("mysql", cfg.get("mysql_command") or "", _opt_parse_mysql),
        "clickhouse": ("clickhouse", cfg.get("clickhouse_command") or "",
                       _opt_parse_clickhouse),
    }

    def one(item):
        key, cmd, parser = item
        if not cmd.strip():
            return key, {"ok": True, "skipped": True, "rows": [], "command": ""}
        res = _inspection_ssh_exec(host, user, port, cmd, timeout=35,
                                   max_stdout=1000000)
        out = {"ok": bool(res.get("ok")), "rows": [],
               "command": cmd, "exit_code": res.get("exit_code"),
               "elapsed_ms": res.get("elapsed_ms"), "skipped": False}
        if not res.get("ok"):
            out["error"] = (res.get("stderr") or res.get("stdout") or "命令执行失败")[:800]
        raw = res.get("stdout") or ""
        try:
            rows = parser(raw)
            out["rows"] = rows
            if key == "disk":
                out["total_bytes"] = sum(r.get("size_bytes") or 0 for r in rows)
                out["max_pct"] = max([r.get("use_pct") or 0 for r in rows] or [0])
            else:
                out["total_bytes"] = sum(r.get("total_bytes") or 0 for r in rows)
            if res.get("truncated"):
                out["truncated"] = True
        except Exception as e:
            out["rows"] = []
            out["ok"] = False
            out["error"] = str(e)[:500]
            out["stdout_sample"] = raw[:1000]
        return key, out

    result = {"ok": True, "host": host, "user": user, "port": port,
              "ssh": probe, "generated_at": _opt_now_ms()}
    with ThreadPoolExecutor(max_workers=3) as ex:
        for key, out in ex.map(one, commands.values()):
            result[key] = out
    return result


# ---- 云平台密钥解密（DeepFlow 控制器使用 MD5(ca.crt) 作为 AES-256-CBC 密钥）
def _opt_key_info():
    path = _OPT_CLOUD_CA_PATH
    out = {
        "default_path": path, "available": False, "size": 0,
        "algorithm": "AES-256-CBC；key=MD5(ca.crt)，IV=key 前 16 字节；PKCS#7 填充",
        "max_ca_bytes": _OPT_KEY_CA_MAX,
        "max_ciphertext_chars": _OPT_KEY_CIPHER_MAX,
        "self_test": _paes_self_test(),
    }
    try:
        st = os.stat(path)
        if os.path.isfile(path):
            out["available"] = os.access(path, os.R_OK)
            out["size"] = st.st_size
    except Exception:
        pass
    return out


def _opt_key_decrypt(body):
    body = body if isinstance(body, dict) else {}
    cipher = _paes_clean_b64(body.get("ciphertext"))
    if not cipher:
        raise ApiError("请输入密文")
    if len(cipher) > _OPT_KEY_CIPHER_MAX:
        raise ApiError("密文过长（Base64 字符数上限 %d）；本工具用于解密云平台凭据，通常不会这么长"
                       % _OPT_KEY_CIPHER_MAX)
    ca_bytes = None
    source = "default_ca_file"
    ca_b64 = body.get("ca_b64")
    if ca_b64:
        s = str(ca_b64).strip()
        if s.startswith("data:") and "," in s:
            s = s.split(",", 1)[1]
        s = _paes_clean_b64(s)
        if len(s) > _OPT_KEY_CA_MAX * 4 // 3 + 16:
            raise ApiError("CA 证书文件过大（上限 1 MB）")
        try:
            ca_bytes = base64.b64decode(s, validate=True)
        except Exception:
            raise ApiError("CA 证书文件编码无效")
        source = "uploaded_ca_file"
    elif body.get("ca_content") is not None:
        ca_text = str(body.get("ca_content") or "")
        if len(ca_text) > _OPT_KEY_CA_MAX:
            raise ApiError("CA 证书内容过大（上限 1 MB）")
        ca_bytes = ca_text.encode("utf-8")
        source = "provided_ca_text"
    if ca_bytes is None:
        try:
            with open(_OPT_CLOUD_CA_PATH, "rb") as f:
                ca_bytes = f.read(_OPT_KEY_CA_MAX + 1)
        except Exception as e:
            raise ApiError("无法读取平台默认 CA 文件 %s：%s；请在页面粘贴 CA 内容或上传 ca.crt"
                           % (_OPT_CLOUD_CA_PATH, e))
    if not ca_bytes:
        raise ApiError("CA 证书内容为空")
    if len(ca_bytes) > _OPT_KEY_CA_MAX:
        raise ApiError("CA 证书内容过大（上限 1 MB）；请确认选择的是 DeepFlow 控制器使用的 ca.crt")
    key = hashlib.md5(ca_bytes).hexdigest().encode("ascii")
    try:
        ct = base64.b64decode(cipher, validate=True)
    except Exception:
        raise ApiError("密文不是有效的 Base64；请去掉空白与引号后重新复制")
    if not ct or len(ct) % 16:
        raise ApiError("密文长度不正确：Base64 解码后应为 16 字节的整数倍，请确认密文完整")
    try:
        plain_bytes = _paes_decrypt_cbc_bytes(ct, key)
    except ValueError:
        raise ApiError("解密失败：PKCS#7 填充校验失败，通常是 ca.crt 与控制器加密时使用的不一致，或密文不完整")
    out = {
        "ok": True,
        "plaintext": "",
        "utf8": True,
        "byte_length": len(plain_bytes),
        "key_source": source,
        "key_source_label": {
            "default_ca_file": "平台默认 CA 文件",
            "uploaded_ca_file": "上传的 ca.crt",
            "provided_ca_text": "粘贴的 CA 文本",
        }.get(source, source),
        "default_path": _OPT_CLOUD_CA_PATH,
        "algorithm": "AES-256-CBC；key=MD5(ca.crt)，IV=key 前 16 字节；PKCS#7 填充",
    }
    try:
        out["plaintext"] = plain_bytes.decode("utf-8")
    except UnicodeDecodeError:
        # 与脚本一致：原始字节不一定是 UTF-8。JSON 不能承载任意字节，另给 Base64 以便前端无损展示。
        out["utf8"] = False
        out["plaintext"] = plain_bytes.decode("utf-8", "replace")
        out["plaintext_b64"] = base64.b64encode(plain_bytes).decode("ascii")
    return out


# 首页（未登录产品介绍页）公开的安装包信息；只暴露文件名、大小、更新时间与 SHA256。
_PUBLIC_PACKAGES = (
    ("linux", "deepflow-dashboard.tar.gz", "/api/download-package?platform=linux"),
    ("windows", "DeepFlowDashboard-Setup.exe", "/api/download-package?platform=windows"),
    ("windows-portable", "DeepFlowDashboard-Portable.exe", "/api/download-package?platform=windows-portable"),
    ("windows-zip", "deepflow-dashboard-windows.zip", "/api/download-package?platform=windows-zip"),
)
_PACKAGE_META_CACHE = {}
_PACKAGE_META_LOCK = threading.Lock()
# 需要统计访客活跃的页面（HTML）；其它 static 资源（help-content 等）不单独计为一次页面访问。
_PAGE_FILES = frozenset((
    "index.html", "landing.html", "dashboard.html",
    "business-wall.html", "service-wall.html", "operations.html", "environment.html",
    "probe.html", "npb-check.html", "changes.html", "ops-tools.html",
    "ops-npb.html", "ops-cloud.html", "ops-agents.html", "ops-install.html",
    "ops-storage.html", "ops-key.html", "component-monitor.html",
))


def _public_package_info(platform, filename, url):
    fp = os.path.join(ROOT, "dist", filename)
    out = {"platform": platform, "file": filename, "url": url, "available": False,
           "size": 0, "sha256": "", "updated": ""}
    try:
        st = os.stat(fp)
    except OSError:
        return out
    out["available"] = True
    out["size"] = st.st_size
    out["updated"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))
    key = (int(st.st_mtime_ns), st.st_size)
    with _PACKAGE_META_LOCK:
        cached = _PACKAGE_META_CACHE.get(fp)
    if cached and cached[0] == key:
        out["sha256"] = cached[1]
        return out
    try:
        h = hashlib.sha256()
        with open(fp, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        digest = h.hexdigest()
    except OSError:
        return out
    with _PACKAGE_META_LOCK:
        _PACKAGE_META_CACHE[fp] = (key, digest)
    out["sha256"] = digest
    return out


def _landing_info():
    return {
        "app": "DeepFlow Dashboard",
        "version": _app_version(),
        "packages": {p: _public_package_info(p, fn, url) for p, fn, url in _PUBLIC_PACKAGES},
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra_headers=None):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for _k, _v in (extra_headers or {}).items():
            self.send_header(_k, _v)
        self.end_headers()
        self.wfile.write(data)

    def _cookie_val(self, name):
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def _auth_user(self):
        return _auth_session_user(self._cookie_val(AUTH_COOKIE))

    def _touch_visitor(self):
        vid = self._cookie_val(VISITOR_COOKIE)
        is_new = not (vid and _VISITOR_RE.match(vid))
        if is_new:
            vid = uuid.uuid4().hex
        _visitor_touch(vid)
        return vid, is_new

    def _redirect(self, loc):
        self.send_response(302)
        self.send_header("Location", loc)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode())
        except Exception:
            return {}

    # -------- GET
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        # ---- 登录校验（产品介绍页 / 安装包下载 / 静态资源放行；登录在产品介绍页弹窗完成）
        _authed = bool(self._auth_user())
        if not _authed:
            if path == "/login.html":
                self._redirect("/?login=1")
                return
            if path in ("/", "/index.html"):
                path = "/landing.html"
            elif not (path == "/landing.html"
                      or path.startswith("/static/") or path == "/favicon.ico"
                      or path in ("/api/landing", "/api/download-package", "/api/online")):
                if path.startswith("/api/"):
                    self._send(401, json.dumps({"error": "未登录", "login": True}, ensure_ascii=False))
                else:
                    self._redirect("/?login=1")
                return
        elif path in ("/landing.html", "/login.html"):
            self._redirect("/")
            return
        if path == "/api/me":
            self._send(200, json.dumps({"username": self._auth_user() or ""}, ensure_ascii=False))
            return

        if path == "/api/version":
            self._send(200, json.dumps({"version": _app_version()}, ensure_ascii=False))
            return
        if _change_handle_get(self, path, qs):
            return
        if _upgrade_handle_get(self, path, qs):
            return


        if path == "/api/online":
            vid, is_new = self._touch_visitor()
            extra = {"Set-Cookie": _visitor_cookie(vid)} if is_new else None
            # 公开心跳只返回访客数；登录用户额外返回登录会话数（online）
            self._send(200, json.dumps(_online_info(include_sessions=_authed), ensure_ascii=False),
                       extra_headers=extra)
            return

        if path == "/api/landing":
            self._send(200, json.dumps(_landing_info(), ensure_ascii=False))
            return

        if path == "/api/service/status":
            _local = _is_local_request(self.client_address[0] if self.client_address else "", self.headers)
            _service_mode = os.name == "nt" and bool(SERVICE_NAME)
            _available = _local and _service_mode
            _out = {"available": _available, "local": _local, "platform": "windows" if os.name == "nt" else "other"}
            if _available:
                _out.update({
                    "service": SERVICE_NAME,
                    "state": "running",
                    "port": PORT,
                    "host": HOST,
                    "dataDir": DATA_DIR,
                    "installDir": ROOT,
                    "pid": os.getpid(),
                    "startedAt": _PROCESS_STARTED_AT,
                })
            else:
                if not _local:
                    _out["reason"] = "服务管理仅允许本机访问"
                elif not _service_mode:
                    _out["reason"] = "当前不是 Windows 服务模式"
            self._send(200, json.dumps(_out, ensure_ascii=False))
            return

        if path == "/api/download-package":
            _platform = (qs.get("platform", ["linux"])[0] or "linux").strip().lower()
            if _platform in ("windows", "win", "exe"):
                _fp = os.path.join(ROOT, "dist", "DeepFlowDashboard-Setup.exe")
                _fn = "DeepFlowDashboard-Setup.exe"
                _ct = "application/vnd.microsoft.portable-executable"
            elif _platform in ("windows-portable", "win-portable", "portable"):
                _fp = os.path.join(ROOT, "dist", "DeepFlowDashboard-Portable.exe")
                _fn = "DeepFlowDashboard-Portable.exe"
                _ct = "application/vnd.microsoft.portable-executable"
            elif _platform in ("windows-zip", "win-zip", "zip"):
                _fp = os.path.join(ROOT, "dist", "deepflow-dashboard-windows.zip")
                _fn = "deepflow-dashboard-windows.zip"
                _ct = "application/zip"
            else:
                _fp = os.path.join(ROOT, "dist", "deepflow-dashboard.tar.gz")
                _fn = "deepflow-dashboard.tar.gz"
                _ct = "application/gzip"
            if not os.path.isfile(_fp):
                self._send(404, json.dumps({"error": "安装包不存在: " + _fn}, ensure_ascii=False))
                return
            with open(_fp, "rb") as _f:
                _data = _f.read()
            self._send(200, _data, _ct,
                       extra_headers={"Content-Disposition": "attachment; filename=\"%s\"" % _fn})
            return

        if path == "/api/env-overview":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                minutes = int(qs.get("minutes", ["60"])[0])
            except ValueError:
                minutes = 60
            s_ts = qs.get("start", [None])[0]
            e_ts = qs.get("end", [None])[0]
            try:
                s_ts = float(s_ts) if s_ts else None
                e_ts = float(e_ts) if e_ts else None
            except ValueError:
                s_ts = e_ts = None
            if s_ts and s_ts > 1e11:
                s_ts /= 1000
            if e_ts and e_ts > 1e11:
                e_ts /= 1000
            minutes = max(1, min(1440 * 30, minutes))
            try:
                minutes, start_ts, end_ts = _resolve_window(minutes, s_ts, e_ts)
            except ApiError as e:
                self._send(400, json.dumps({"error": str(e)}, ensure_ascii=False))
                return
            minutes = max(1, min(1440 * 30, minutes))
            try:
                # 只缓存「平台运行状态」页面使用的 include_checks=False 整页结果；
                # 巡检 _run_env_inspection 仍直接调用 build_env_overview(include_checks=True)，不受影响。
                key = _cache_key("env-overview", env, minutes, start_ts, end_ts)
                payload, cache_hit = _cached_json(key, lambda: json.dumps(build_env_overview(
                    env, minutes, start_ts=start_ts, end_ts=end_ts,
                    include_checks=False), ensure_ascii=False))
                self._send(200, payload, extra_headers={"X-Cache": "HIT" if cache_hit else "MISS"})
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/component-monitor":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            refresh = str(qs.get("refresh", ["0"])[0]).lower() in ("1", "true", "yes")
            try:
                self._send(200, json.dumps(_cm_view(env, refresh=refresh), ensure_ascii=False))
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/env-inspection/config":
            self._send(200, json.dumps(_inspection_config(), ensure_ascii=False))
            return

        if path == "/api/env-inspection":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                limit = int(qs.get("limit", ["200"])[0] or 200)
            except ValueError:
                limit = 200
            run = _inspection_get_run(env["id"])
            history_all = _inspection_get_history(env["id"], 0)
            self._send(200, json.dumps({
                "available": bool(run),
                "env_id": env["id"],
                "run": run,
                "history": history_all[:max(1, min(1000, limit))],
                "history_total": len(history_all),
                "ssh": _inspection_ssh_config(env),
                "kube": _inspection_kube_config(env),
                "config": _inspection_config(),
            }, ensure_ascii=False))
            return

        if path == "/api/env-inspection/run":
            env = find_env(qs.get("env", [None])[0])
            run_id = qs.get("id", [None])[0]
            if not env or not run_id:
                self._send(400, json.dumps({"error": "缺少环境或巡检记录 ID"}, ensure_ascii=False))
                return
            run = _inspection_get_run_by_id(env["id"], run_id)
            if not run:
                self._send(404, json.dumps({"error": "巡检记录不存在"}, ensure_ascii=False))
                return
            self._send(200, json.dumps({"run": run}, ensure_ascii=False))
            return

        if path == "/api/env-inspection/report":
            env = find_env(qs.get("env", [None])[0])
            run_id = qs.get("id", [None])[0]
            if not env or not run_id:
                self._send(400, json.dumps({"error": "缺少环境或巡检记录 ID"}, ensure_ascii=False))
                return
            run = _inspection_get_run_by_id(env["id"], run_id)
            if not run:
                self._send(404, json.dumps({"error": "巡检记录不存在"}, ensure_ascii=False))
                return
            try:
                from report_render import render_inspection_html
                html = render_inspection_html(run)
            except Exception as e:
                self._send(500, json.dumps({"error": "生成巡检报告失败：%s" % str(e)[:200]},
                                           ensure_ascii=False))
                return
            download = str(qs.get("download", ["0"])[0]).lower() in ("1", "true", "yes")
            headers = {}
            if download:
                safe = re.sub(r"[^A-Za-z0-9_.-]", "_",
                              str(run.get("env_name") or env.get("id") or "env"))
                headers["Content-Disposition"] = (
                    'attachment; filename="deepflow-inspection-%s-%s.html"' % (
                        safe, time.strftime("%Y%m%d-%H%M",
                                            time.localtime((run.get("generated_at") or 0) / 1000))))
            self._send(200, html, "text/html; charset=utf-8", extra_headers=headers)
            return

        if path == "/api/envs":
            self._send(200, json.dumps({
                "envs": [public_env(e) for e in STORE["envs"]],
                "active": STORE.get("active")}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/npb/export":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                payload = _opt_npb_export_csv(env)
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
                return
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
                return
            safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(env.get("id") or "env"))
            fn = "npb-policies-%s-%s.csv" % (safe, time.strftime("%Y%m%d-%H%M"))
            self._send(200, payload, "text/csv; charset=utf-8",
                       extra_headers={"Content-Disposition": 'attachment; filename="%s"' % fn})
            return

        if path == "/api/ops-tools/npb/template":
            self._send(200, _opt_npb_template_csv(), "text/csv; charset=utf-8",
                       extra_headers={"Content-Disposition":
                                      'attachment; filename="npb-policies-template.csv"'})
            return

        if path == "/api/ops-tools/cloud/template":
            self._send(200, _opt_cloud_template_csv(), "text/csv; charset=utf-8",
                       extra_headers={"Content-Disposition":
                                      'attachment; filename="cloud-resources-template.csv"'})
            return

        if path == "/api/ops-tools/cloud-options":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                self._send(200, json.dumps(_opt_cloud_options(env), ensure_ascii=False))
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/agents":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                self._send(200, json.dumps(_opt_agents_overview(env), ensure_ascii=False))
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/agent-packages":
            try:
                self._send(200, json.dumps(_opt_pkg_view(), ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/components":
            self._send(200, json.dumps(_opt_components_view(), ensure_ascii=False))
            return

        if path == "/api/ops-tools/storage":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                self._send(200, json.dumps(_opt_storage_view(env), ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/cloud-key":
            self._send(200, json.dumps(_opt_key_info(), ensure_ascii=False))
            return

        if path == "/api/ops-tools/jobs":
            jid = qs.get("id", [None])[0]
            if jid:
                job = _opt_job_get(jid)
                if not job:
                    self._send(404, json.dumps({"error": "任务不存在"}, ensure_ascii=False))
                    return
                self._send(200, json.dumps({"ok": True, "job": job}, ensure_ascii=False))
                return
            try:
                limit = int(qs.get("limit", ["20"])[0] or 20)
            except ValueError:
                limit = 20
            self._send(200, json.dumps({
                "ok": True,
                "jobs": _opt_jobs_list(qs.get("env", [None])[0] or None, limit),
            }, ensure_ascii=False))
            return

        if path in ("/api/npb-policies", "/api/npb-check"):
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            if path == "/api/npb-policies":
                try:
                    self._send(200, json.dumps(build_npb_policy_list(env), ensure_ascii=False))
                except ApiError as e:
                    self._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
                except Exception as e:
                    self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
                return
            try:
                minutes = int(qs.get("minutes", ["60"])[0])
            except ValueError:
                minutes = 60
            s_ts = qs.get("start", [None])[0]
            e_ts = qs.get("end", [None])[0]
            try:
                s_ts = float(s_ts) if s_ts else None
                e_ts = float(e_ts) if e_ts else None
            except ValueError:
                s_ts = e_ts = None
            if s_ts and s_ts > 1e11:
                s_ts /= 1000
            if e_ts and e_ts > 1e11:
                e_ts /= 1000
            try:
                out = build_npb_check(
                    env,
                    policy_name=qs.get("policy", [None])[0],
                    policy_id=qs.get("policy_id", [None])[0],
                    minutes=minutes, start_ts=s_ts, end_ts=e_ts)
                self._send(200, json.dumps(out, ensure_ascii=False))
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path in ("/api/resource-overview", "/api/resources", "/api/resource-dimension",
                    "/api/resource-pods"):
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            _refresh = str(qs.get("refresh", ["0"])[0]).lower() in ("1", "true", "yes")
            try:
                if path == "/api/resource-overview":
                    out = build_resource_overview(env, refresh=_refresh)
                elif path == "/api/resources":
                    out = build_resource_list(
                        env,
                        rtype=qs.get("type", ["all"])[0] or "all",
                        query=qs.get("q", [""])[0] or "",
                        page=qs.get("page", ["1"])[0],
                        page_size=qs.get("page_size", ["50"])[0],
                        refresh=_refresh)
                elif path == "/api/resource-dimension":
                    out = build_resource_dimension(
                        env,
                        kind=qs.get("kind", ["clusters"])[0] or "clusters",
                        page=qs.get("page", ["1"])[0],
                        page_size=qs.get("page_size", ["20"])[0],
                        sort=qs.get("sort", [""])[0] or "",
                        direction=(qs.get("dir", [qs.get("order", [""])[0]])[0] or ""),
                        cluster=qs.get("cluster", [""])[0] or "",
                        namespace=qs.get("namespace", [""])[0] or "",
                        domain=qs.get("domain", [""])[0] or "",
                        query=qs.get("q", [""])[0] or "",
                        refresh=_refresh)
                else:
                    out = build_resource_pods(
                        env,
                        group_id=qs.get("group_id", [""])[0] or "",
                        page=qs.get("page", ["1"])[0],
                        page_size=qs.get("page_size", ["20"])[0],
                        refresh=_refresh)
                self._send(200, json.dumps(out, ensure_ascii=False))
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/mysql-resources":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                minutes = int(qs.get("minutes", ["60"])[0])
            except ValueError:
                minutes = 60
            start_ts = qs.get("start", [None])[0]
            end_ts = qs.get("end", [None])[0]
            try:
                start_ts = float(start_ts) if start_ts else None
                end_ts = float(end_ts) if end_ts else None
            except ValueError:
                start_ts = end_ts = None
            if start_ts and start_ts > 1e11:
                start_ts /= 1000
            if end_ts and end_ts > 1e11:
                end_ts /= 1000
            biz = qs.get("biz", [None])[0] or None
            service = qs.get("service", [None])[0] or None
            try:
                minutes, start_ts, end_ts = _resolve_window(minutes, start_ts, end_ts)
                key = _cache_key("mysql-resources", env, minutes, start_ts, end_ts,
                                 biz=biz, service=service)
                payload, cache_hit = _cached_json(key, lambda: json.dumps(
                    build_mysql_resources(env, minutes, start_ts, end_ts,
                                          biz=biz, service=service),
                    ensure_ascii=False))
                self._send(200, payload, extra_headers={"X-Cache": "HIT" if cache_hit else "MISS"})
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/http-resources":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                minutes = int(qs.get("minutes", ["60"])[0])
            except ValueError:
                minutes = 60
            start_ts = qs.get("start", [None])[0]
            end_ts = qs.get("end", [None])[0]
            try:
                start_ts = float(start_ts) if start_ts else None
                end_ts = float(end_ts) if end_ts else None
            except ValueError:
                start_ts = end_ts = None
            if start_ts and start_ts > 1e11:
                start_ts /= 1000
            if end_ts and end_ts > 1e11:
                end_ts /= 1000
            biz = qs.get("biz", [None])[0] or None
            service = qs.get("service", [None])[0] or None
            try:
                minutes, start_ts, end_ts = _resolve_window(minutes, start_ts, end_ts)
                key = _cache_key("http-resources", env, minutes, start_ts, end_ts,
                                 biz=biz, service=service)
                payload, cache_hit = _cached_json(key, lambda: json.dumps(
                    build_http_resources(env, minutes, start_ts, end_ts,
                                         biz=biz, service=service),
                    ensure_ascii=False))
                self._send(200, payload, extra_headers={"X-Cache": "HIT" if cache_hit else "MISS"})
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/report-mail":
            self._send(200, json.dumps(_report_mail_public(), ensure_ascii=False))
            return

        if path == "/api/alert-push":
            self._send(200, json.dumps(_alert_push_public(), ensure_ascii=False))
            return

        if path == "/api/probe/agents":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                _force = str(qs.get("refresh", ["0"])[0]).lower() in ("1", "true", "yes")
                out = _probe_agents(env, force=_force)
                out["environment"] = {"id": env["id"], "name": env.get("name") or env["id"]}
                self._send(200, json.dumps(out, ensure_ascii=False))
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/probe/commands":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                _force = str(qs.get("refresh", ["0"])[0]).lower() in ("1", "true", "yes")
                cmds = _probe_commands(env, qs.get("agent", [""])[0], force=_force)
                self._send(200, json.dumps({
                    "environment": {"id": env["id"], "name": env.get("name") or env["id"]},
                    "commands": cmds,
                }, ensure_ascii=False))
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/probe/overview":
            try:
                envs = _probe_envs_param(qs)
            except ApiError as e:
                self._send(400, json.dumps({"error": str(e)}, ensure_ascii=False))
                return
            try:
                minutes = int(qs.get("minutes", ["60"])[0] or 60)
            except ValueError:
                minutes = 60
            try:
                start_ts = float(qs.get("start", [""])[0]) if qs.get("start", [""])[0] else None
                end_ts = float(qs.get("end", [""])[0]) if qs.get("end", [""])[0] else None
            except ValueError:
                self._send(400, json.dumps({"error": "时间参数格式不正确"}, ensure_ascii=False))
                return
            try:
                out = _probe_overview(envs, minutes, start_ts, end_ts)
                self._send(200, json.dumps(out, ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/probe/runs":
            try:
                minutes = int(qs.get("minutes", ["60"])[0] or 60)
            except ValueError:
                minutes = 60
            try:
                start_ts = float(qs.get("start", [""])[0]) if qs.get("start", [""])[0] else None
                end_ts = float(qs.get("end", [""])[0]) if qs.get("end", [""])[0] else None
            except ValueError:
                self._send(400, json.dumps({"error": "时间参数格式不正确"}, ensure_ascii=False))
                return
            try:
                out = _probe_runs(qs.get("id", [""])[0], qs.get("limit", ["50"])[0],
                                  minutes, start_ts, end_ts)
                self._send(200, json.dumps(out, ensure_ascii=False))
            except ApiError as e:
                _code = 404 if "不存在" in str(e) else 400
                self._send(_code, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/probe/report.html":
            try:
                envs = _probe_envs_param(qs)
            except ApiError as e:
                self._send(400, json.dumps({"error": str(e)}, ensure_ascii=False))
                return
            try:
                minutes = int(qs.get("minutes", ["60"])[0] or 60)
            except ValueError:
                minutes = 60
            try:
                start_ts = float(qs.get("start", [""])[0]) if qs.get("start", [""])[0] else None
                end_ts = float(qs.get("end", [""])[0]) if qs.get("end", [""])[0] else None
            except ValueError:
                self._send(400, json.dumps({"error": "时间参数格式不正确"}, ensure_ascii=False))
                return
            task_id = qs.get("task", [None])[0] or None
            download = str(qs.get("download", ["0"])[0]).lower() in ("1", "true", "yes")
            try:
                data = _probe_report_data(envs, minutes, start_ts, end_ts, only_task=task_id)
                env_param = envs[0].get("id") if len(envs) == 1 else "all"
                params = [("env", env_param), ("minutes", minutes)]
                if data.get("window", {}).get("start") and start_ts is not None:
                    params.append(("start", int(data["window"]["start"])))
                    params.append(("end", int(data["window"]["end"])))
                if task_id:
                    params.append(("task", task_id))
                params.append(("download", 1))
                data["download_url"] = "/api/probe/report.html?" + urllib.parse.urlencode(params)
                from report_render import render_probe_html
                html = render_probe_html(data)
                headers = {}
                if download:
                    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(env_param or "env"))
                    headers["Content-Disposition"] = 'attachment; filename="probe-report-%s-%s.html"' % (
                        safe, time.strftime("%Y%m%d-%H%M"))
                self._send(200, html, "text/html; charset=utf-8", extra_headers=headers)
            except ApiError as e:
                self._send(400, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                minutes = int(qs.get("minutes", ["1440"])[0])
            except ValueError:
                minutes = 1440
            s_ts = qs.get("start", [None])[0]
            e_ts = qs.get("end", [None])[0]
            try:
                s_ts = float(s_ts) if s_ts else None
                e_ts = float(e_ts) if e_ts else None
            except ValueError:
                s_ts = e_ts = None
            if s_ts and s_ts > 1e11:
                s_ts /= 1000
            if e_ts and e_ts > 1e11:
                e_ts /= 1000
            minutes = max(1, min(1440 * 30, minutes))
            try:
                minutes, start_ts, end_ts = _resolve_window(minutes, s_ts, e_ts)
            except ApiError as e:
                self._send(400, json.dumps({"error": str(e)}, ensure_ascii=False))
                return
            minutes = max(1, min(1440 * 30, minutes))
            module_user = (qs.get("module_user", [""])[0] or "").strip() or None
            api_user = (qs.get("api_user", [""])[0] or "").strip() or None
            only = (qs.get("only", [""])[0] or "").strip()
            try:
                if only == "module":
                    if module_user:
                        payload = build_operations_module(env, minutes, start_ts=start_ts, end_ts=end_ts,
                                                          module_user=module_user)
                        self._send(200, json.dumps(payload, ensure_ascii=False))
                    else:
                        # 切回「全部用户」时优先复用同窗口的整页基础缓存，不再重跑功能查询。
                        hit = _cache_get(_cache_key("ops", env, minutes, start_ts, end_ts))
                        if hit:
                            base = json.loads(hit)
                            payload = {"partial": "module", "generated_at": base.get("generated_at"),
                                       "range_minutes": base.get("range_minutes"),
                                       "window": base.get("window"),
                                       "environment": base.get("environment"),
                                       "module_user": None,
                                       "modules": base.get("modules") or [],
                                       "module_error": base.get("module_error")}
                            self._send(200, json.dumps(payload, ensure_ascii=False),
                                       extra_headers={"X-Cache": "HIT"})
                        else:
                            payload = build_operations_module(env, minutes, start_ts=start_ts, end_ts=end_ts)
                            self._send(200, json.dumps(payload, ensure_ascii=False))
                elif only == "api":
                    if api_user:
                        payload = build_operations_api(env, minutes, start_ts=start_ts, end_ts=end_ts,
                                                       api_user=api_user)
                        self._send(200, json.dumps(payload, ensure_ascii=False))
                    else:
                        hit = _cache_get(_cache_key("ops", env, minutes, start_ts, end_ts))
                        if hit:
                            base = json.loads(hit)
                            payload = {"partial": "api", "generated_at": base.get("generated_at"),
                                       "range_minutes": base.get("range_minutes"),
                                       "window": base.get("window"),
                                       "environment": base.get("environment"),
                                       "api_user": None,
                                       "apis": base.get("apis") or [],
                                       "api_stats": base.get("api_stats") or {},
                                       "api_error": base.get("api_error"),
                                       "api_total_error": base.get("api_total_error")}
                            self._send(200, json.dumps(payload, ensure_ascii=False),
                                       extra_headers={"X-Cache": "HIT"})
                        else:
                            payload = build_operations_api(env, minutes, start_ts=start_ts, end_ts=end_ts)
                            self._send(200, json.dumps(payload, ensure_ascii=False))
                elif module_user or api_user:
                    payload = build_operations(env, minutes, start_ts=start_ts, end_ts=end_ts,
                                               module_user=module_user, api_user=api_user)
                    self._send(200, json.dumps(payload, ensure_ascii=False))
                else:
                    key = _cache_key("ops", env, minutes, start_ts, end_ts)
                    payload, cache_hit = _cached_json(key, lambda: json.dumps(
                        build_operations(env, minutes, start_ts=start_ts, end_ts=end_ts),
                        ensure_ascii=False))
                    self._send(200, payload, extra_headers={"X-Cache": "HIT" if cache_hit else "MISS"})
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/settings":
            self._send(200, json.dumps({"thresholds": SETTINGS["thresholds"],
                                        "defaults": DEFAULT_THRESHOLDS,
                                        "exclude_services": SETTINGS.get("exclude_services", [])},
                                       ensure_ascii=False))
            return

        if path == "/api/biz-systems":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(200, json.dumps({"supported": False, "list": []}, ensure_ascii=False))
                return
            try:
                self._send(200, json.dumps({"supported": True, "list": list_biz_systems(env)},
                                           ensure_ascii=False))
            except Exception as e:
                self._send(200, json.dumps({"supported": False, "list": [], "error": str(e)},
                                           ensure_ascii=False))
            return

        if path == "/api/business-wall":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                minutes = int(qs.get("minutes", ["60"])[0])
            except ValueError:
                minutes = 60
            start_ts = qs.get("start", [None])[0]
            end_ts = qs.get("end", [None])[0]
            try:
                start_ts = float(start_ts) if start_ts else None
                end_ts = float(end_ts) if end_ts else None
            except ValueError:
                self._send(400, json.dumps({"error": "start/end 需要对 Unix 时间戳"}, ensure_ascii=False))
                return
            if start_ts and start_ts > 1e11:
                start_ts /= 1000
            if end_ts and end_ts > 1e11:
                end_ts /= 1000
            try:
                minutes, start_ts, end_ts = _resolve_window(minutes, start_ts, end_ts)
                interval = 60 if minutes <= 120 else (300 if minutes <= 1440 else 900)
                # 与业务健康看板共用同一份响应缓存：先看总览、再看业务全景状态不会重复查询 DeepFlow。
                key = _cache_key("overview", env, minutes, start_ts, end_ts)
                payload, cache_hit = _cached_json(key, lambda: json.dumps(
                    build_report(env, minutes, interval, start_ts=start_ts, end_ts=end_ts),
                    ensure_ascii=False))
                wall = _wall_from_overview(env, json.loads(payload))
                self._send(200, json.dumps(wall, ensure_ascii=False),
                           extra_headers={"X-Cache": "HIT" if cache_hit else "MISS"})
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e), "env": env["id"]}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/service-wall":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            biz = qs.get("biz", [None])[0] or None
            if not biz:
                self._send(400, json.dumps({"error": "缺少业务系统参数（biz）"}, ensure_ascii=False))
                return
            try:
                minutes = int(qs.get("minutes", ["60"])[0])
            except ValueError:
                minutes = 60
            start_ts = qs.get("start", [None])[0]
            end_ts = qs.get("end", [None])[0]
            try:
                start_ts = float(start_ts) if start_ts else None
                end_ts = float(end_ts) if end_ts else None
            except ValueError:
                self._send(400, json.dumps({"error": "start/end 需要对 Unix 时间戳"}, ensure_ascii=False))
                return
            if start_ts and start_ts > 1e11:
                start_ts /= 1000
            if end_ts and end_ts > 1e11:
                end_ts /= 1000
            try:
                minutes, start_ts, end_ts = _resolve_window(minutes, start_ts, end_ts)
                interval = 60 if minutes <= 120 else (300 if minutes <= 1440 else 900)
                # 与业务健康看板（biz=...、不选服务）共用同一份响应缓存。
                key = _cache_key("overview", env, minutes, start_ts, end_ts, biz=biz)
                payload, cache_hit = _cached_json(key, lambda: json.dumps(
                    build_report(env, minutes, interval, biz=biz,
                                 start_ts=start_ts, end_ts=end_ts),
                    ensure_ascii=False))
                wall = _service_wall_from_overview(json.loads(payload))
                self._send(200, json.dumps(wall, ensure_ascii=False),
                           extra_headers={"X-Cache": "HIT" if cache_hit else "MISS"})
            except ApiError as e:
                # 业务在当前窗口没有流量时，build_report 会抛「无数据」；服务墙展示空态而不是报错。
                if _service_wall_no_data_error(e):
                    biz_name = _service_wall_biz_name(env, biz)
                    if biz_name:
                        wall = _service_wall_empty(env, biz, biz_name, minutes,
                                                   start_ts, end_ts)
                        self._send(200, json.dumps(wall, ensure_ascii=False),
                                   extra_headers={"X-Cache": "MISS"})
                        return
                self._send(502, json.dumps({"error": str(e), "env": env["id"]}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/overview":
            env = find_env(qs.get("env", [None])[0])
            if not env:
                self._send(400, json.dumps({"error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            minutes = int(qs.get("minutes", ["60"])[0])
            biz = qs.get("biz", [None])[0] or None
            service = qs.get("service", [None])[0] or None
            cmp = qs.get("cmp", [None])[0] or None
            if cmp not in (None, "day", "week"):
                cmp = None
            start_ts = qs.get("start", [None])[0]
            end_ts = qs.get("end", [None])[0]
            try:
                start_ts = float(start_ts) if start_ts else None
                end_ts = float(end_ts) if end_ts else None
            except ValueError:
                self._send(400, json.dumps({"error": "start/end 需要对 Unix 时间戳"}, ensure_ascii=False))
                return
            # 兼容毫秒时间戳
            if start_ts and start_ts > 1e11:
                start_ts /= 1000
            if end_ts and end_ts > 1e11:
                end_ts /= 1000
            try:
                minutes, start_ts, end_ts = _resolve_window(minutes, start_ts, end_ts)
                interval = 60 if minutes <= 120 else (300 if minutes <= 1440 else 900)
                key = _cache_key("overview", env, minutes, start_ts, end_ts,
                                 biz=biz, service=service, cmp=cmp)
                payload, cache_hit = _cached_json(key, lambda: json.dumps(
                    build_report(env, minutes, interval, biz=biz,
                                 start_ts=start_ts, end_ts=end_ts, cmp=cmp,
                                 service=service), ensure_ascii=False))
                self._send(200, payload, extra_headers={"X-Cache": "HIT" if cache_hit else "MISS"})
            except ApiError as e:
                self._send(502, json.dumps({"error": str(e), "env": env["id"]}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
            return

        if path == "/":
            path = "/index.html"
        rel = path[len("/static/"):] if path.startswith("/static/") else path.lstrip("/")
        file = os.path.normpath(os.path.join(STATIC, rel))
        if not file.startswith(STATIC) or not os.path.isfile(file):
            self._send(404, "not found", "text/plain; charset=utf-8")
            return
        ctype = {".html": "text/html; charset=utf-8",
                 ".css": "text/css; charset=utf-8",
                 ".js": "application/javascript; charset=utf-8",
                 ".svg": "image/svg+xml"}.get(
                     os.path.splitext(file)[1], "application/octet-stream")
        with open(file, "rb") as f:
            data = f.read()
        extra = None
        if ctype.startswith("text/html") and rel in _PAGE_FILES:
            vid, is_new = self._touch_visitor()
            if is_new:
                extra = {"Set-Cookie": _visitor_cookie(vid)}
        self._send(200, data, ctype, extra_headers=extra)

    # -------- POST
    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        # 安装包上传走原始二进制流（不解析 JSON）；鉴权在 _opt_pkg_upload 内完成。
        if path == "/api/ops-tools/agent-packages/upload":
            _opt_pkg_upload(self, parsed)
            return
        body = self._json_body()

        if path == "/api/login":
            u = str(body.get("username") or "").strip()
            p = str(body.get("password") or "")
            a = _auth_cfg()
            if not (u == a.get("username") and p == a.get("password")):
                self._send(401, json.dumps({"ok": False, "error": "用户名或密码错误"}, ensure_ascii=False))
                return
            tok = _auth_new_session(u)
            self._send(200, json.dumps({"ok": True, "username": u}, ensure_ascii=False),
                       extra_headers={"Set-Cookie": "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d" % (AUTH_COOKIE, tok, _AUTH_TTL)})
            return

        if path == "/api/logout":
            tok = self._cookie_val(AUTH_COOKIE)
            if tok:
                with _AUTH_LOCK:
                    _AUTH_SESSIONS.pop(tok, None)
                _auth_sessions_save()
            self._send(200, json.dumps({"ok": True}, ensure_ascii=False),
                       extra_headers={"Set-Cookie": "%s=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax" % AUTH_COOKIE})
            return

        if not self._auth_user():
            self._send(401, json.dumps({"error": "未登录"}, ensure_ascii=False))
            return

        if path == "/api/env-inspection/config":
            try:
                patch = body if isinstance(body, dict) else {}
                # next_run_at / interval_anchor 只由服务端维护，忽略客户端提交值。
                patch = {k: v for k, v in patch.items()
                         if k not in ("next_run_at", "interval_anchor")}
                with _INSPECTION_CFG_LOCK:
                    old_cfg = _inspection_config()
                    new_cfg = _inspection_normalize({**old_cfg, **patch})
                    schedule_changed = any(
                        old_cfg.get(k) != new_cfg.get(k)
                        for k in ("enabled", "schedule_mode",
                                  "interval_minutes", "weekday", "time"))
                    if schedule_changed:
                        _inspection_schedule_reset(new_cfg)
                    elif not new_cfg.get("enabled"):
                        new_cfg["next_run_at"] = 0
                        new_cfg["interval_anchor"] = 0
                    else:
                        new_cfg["next_run_at"] = old_cfg.get("next_run_at", 0)
                        new_cfg["interval_anchor"] = old_cfg.get("interval_anchor", 0)
                        if not new_cfg.get("next_run_at"):
                            _inspection_schedule_reset(new_cfg)
                        elif (new_cfg.get("schedule_mode") == "interval"
                              and not new_cfg.get("interval_anchor")):
                            new_cfg["interval_anchor"] = int(time.time())
                    cfg = _inspection_config_save(new_cfg)
                self._send(200, json.dumps({"ok": True, "config": cfg}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/env-inspection/ssh":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            fields, err = _ssh_env_fields(body, env)
            if err:
                self._send(400, json.dumps({"ok": False, "error": err}, ensure_ascii=False))
                return
            env.update(fields)
            save_store(STORE)
            self._send(200, json.dumps({"ok": True, "ssh": _inspection_ssh_config(env)},
                                       ensure_ascii=False))
            return

        if path == "/api/env-inspection/kube":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            fields, err = _kube_env_fields(body, env)
            if err:
                self._send(400, json.dumps({"ok": False, "error": err}, ensure_ascii=False))
                return
            env.update(fields)
            save_store(STORE)
            self._send(200, json.dumps({"ok": True, "kube": _inspection_kube_config(env)},
                                       ensure_ascii=False))
            return

        if path == "/api/env-inspection/kube/test":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            fields, err = _kube_env_fields(body, env, require=True)
            if err:
                self._send(400, json.dumps({"ok": False, "error": err}, ensure_ascii=False))
                return
            ssh_fields, ssh_err = _ssh_env_fields(body, env)
            if ssh_err:
                self._send(400, json.dumps({"ok": False, "error": ssh_err}, ensure_ascii=False))
                return
            if not shutil.which("ssh"):
                self._send(200, json.dumps({"ok": False, "error": "运行环境未安装 ssh 客户端", "steps": []}, ensure_ascii=False))
                return
            kube = _inspection_kube_config({**env, **fields})
            result = _inspection_kube_test(kube, ssh_fields["sshUser"],
                                           ssh_fields["sshPort"])
            self._send(200, json.dumps(result, ensure_ascii=False))
            return

        if path == "/api/env-inspection/run":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                minutes = int((body or {}).get("minutes") or 60)
            except Exception:
                minutes = 60
            s_ts = (body or {}).get("start")
            e_ts = (body or {}).get("end")
            try:
                s_ts = float(s_ts) if s_ts not in (None, "") else None
                e_ts = float(e_ts) if e_ts not in (None, "") else None
            except Exception:
                s_ts = e_ts = None
            if s_ts and s_ts > 1e11:
                s_ts /= 1000
            if e_ts and e_ts > 1e11:
                e_ts /= 1000
            if s_ts and e_ts:
                minutes = max(1, int(round((e_ts - s_ts) / 60)))
            minutes = max(1, min(1440 * 30, minutes))
            try:
                run = _run_env_inspection(env, minutes, start_ts=s_ts, end_ts=e_ts,
                                          trigger="manual")
                self._send(200, json.dumps({"ok": True, "run": run}, ensure_ascii=False))
            except ApiError as e:
                self._send(502, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if _change_handle_post(self, path, body):
            return
        if _upgrade_handle_post(self, path, body):
            return

        if path == "/api/component-monitor/access":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                _cm_save_access(env, body)
                self._send(200, json.dumps({"ok": True, "view": _cm_view(env)}, ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/component-monitor/save":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            key = _cm_txt((body or {}).get("key"), 80)
            if not key:
                self._send(400, json.dumps({"ok": False, "error": "缺少组件 key"}, ensure_ascii=False))
                return
            try:
                _cm_save_component(env, key, body)
                result = None
                if _cm_bool((body or {}).get("collect"), False):
                    result = _cm_collect_env(env, [key], source="manual").get(key)
                self._send(200, json.dumps({
                    "ok": True, "view": _cm_view(env), "result": result,
                }, ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/component-monitor/collect":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            raw_keys = body.get("keys")
            if "key" in body and body.get("key") not in (None, ""):
                raw_keys = [body.get("key")]
            if raw_keys is not None and not isinstance(raw_keys, list):
                self._send(400, json.dumps({"ok": False, "error": "keys 必须是数组"}, ensure_ascii=False))
                return
            try:
                results = _cm_collect_env(env, raw_keys, source="manual")
                self._send(200, json.dumps({
                    "ok": True, "results": results, "view": _cm_view(env),
                }, ensure_ascii=False))
            except ApiError as e:
                self._send(409, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/npb/import":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            raw = body.get("data")
            if isinstance(raw, (dict, list)):
                self._send(400, json.dumps({"ok": False, "error": "仅支持 CSV 文件，请上传 CSV 文件"}, ensure_ascii=False))
                return
            text = str(raw or "")
            if not text.strip():
                self._send(400, json.dumps({"ok": False, "error": "请上传 CSV 文件"}, ensure_ascii=False))
                return
            if len(text.encode("utf-8")) > 2 * 1024 * 1024:
                self._send(400, json.dumps({"ok": False, "error": "导入文件不能超过 2MB"}, ensure_ascii=False))
                return
            dry_run = _opt_as_bool(body.get("dry_run"), False)
            try:
                job = _opt_job_start(
                    "npb_import", env,
                    ("演练导入分发策略" if dry_run else "导入分发策略"),
                    lambda jid: _opt_npb_import_worker(
                        jid, env, text, dry_run=dry_run,
                        delay=float(body.get("delay_seconds") or 0.2)),
                    dry_run=dry_run)
                self._send(200, json.dumps({"ok": True, "job": job}, ensure_ascii=False))
            except ApiError as e:
                self._send(409, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/cloud/import":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            dry_run = _opt_as_bool(body.get("dry_run"), False)
            try:
                job = _opt_job_start(
                    "cloud_import", env,
                    ("演练录入云资源" if dry_run else "录入云资源"),
                    lambda jid: _opt_cloud_import_worker(jid, env, body),
                    dry_run=dry_run)
                self._send(200, json.dumps({"ok": True, "job": job}, ensure_ascii=False))
            except ApiError as e:
                self._send(409, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/cloud/import-csv":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            text = str((body or {}).get("data") or (body or {}).get("csv") or "")
            if not text.strip():
                self._send(400, json.dumps({"ok": False, "error": "请上传或粘贴 CSV 内容"}, ensure_ascii=False))
                return
            if len(text.encode("utf-8")) > 4 * 1024 * 1024:
                self._send(400, json.dumps({"ok": False, "error": "CSV 文件不能超过 4MB"}, ensure_ascii=False))
                return
            dry_run = _opt_as_bool((body or {}).get("dry_run"), False)
            try:
                delay = max(0.0, min(5.0, float((body or {}).get("delay_seconds") or 0.1)))
            except Exception:
                delay = 0.1
            try:
                job = _opt_job_start(
                    "cloud_import", env,
                    ("演练 CSV 云资源录入" if dry_run else "CSV 云资源录入"),
                    lambda jid: _opt_cloud_csv_worker(
                        jid, env, text, dry_run=dry_run, delay=delay),
                    dry_run=dry_run)
                self._send(200, json.dumps({"ok": True, "job": job}, ensure_ascii=False))
            except ApiError as e:
                self._send(409, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/agents/upgrade":
            req_body = body if isinstance(body, dict) else {}
            raw_env = str(req_body.get("env") or "").strip()
            if raw_env:
                # 显式 env 必须真实存在；不要像 find_env 那样静默回退到第一个环境。
                env = next((e for e in STORE.get("envs") or []
                            if e.get("id") == raw_env), None)
                if not env:
                    self._send(400, json.dumps({"ok": False, "error": "环境不存在或已删除"}, ensure_ascii=False))
                    return
            else:
                env = find_env("")
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            # 破坏性批量升级：未显式传 dry_run 时默认演练，避免误触发真实升级。
            dry_run = _opt_as_bool(req_body.get("dry_run"), True)
            try:
                job = _opt_job_start(
                    "agent_upgrade", env,
                    ("演练批量升级采集器" if dry_run else "批量升级采集器"),
                    lambda jid: _opt_agent_upgrade_worker(jid, env, body),
                    dry_run=dry_run)
                self._send(200, json.dumps({"ok": True, "job": job}, ensure_ascii=False))
            except ApiError as e:
                self._send(409, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/agents/install":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                self._send(200, json.dumps(_opt_install_script(env, body), ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path in ("/api/ops-tools/agents/install/check",
                    "/api/ops-tools/agents/install/run"):
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            mode = "check" if path.endswith("/check") else "install"
            try:
                out = _opt_install_start(env, body, mode)
                self._send(200, json.dumps(out, ensure_ascii=False))
            except ApiError as e:
                code = 409 if "同类任务正在执行中" in str(e) else 400
                self._send(code, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/agent-packages/delete":
            try:
                out = _opt_pkg_delete((body or {}).get("id"))
                self._send(200, json.dumps(out, ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/agent-packages/rename":
            try:
                out = _opt_pkg_rename((body or {}).get("id"),
                                      (body or {}).get("version"))
                self._send(200, json.dumps(out, ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/components/save":
            with _OPT_LOCK:
                cid = _opt_text(body.get("id"), 40)
                comps = _OPT_STORE.setdefault("components", [])
                existing = next((c for c in comps if str(c.get("id")) == cid), None) if cid else None
            comp, err = _opt_component_clean(body, existing)
            if err:
                self._send(400, json.dumps({"ok": False, "error": err}, ensure_ascii=False))
                return
            with _OPT_LOCK:
                comps = _OPT_STORE.setdefault("components", [])
                if existing:
                    for i, c in enumerate(comps):
                        if str(c.get("id")) == str(existing.get("id")):
                            comps[i] = comp
                            break
                else:
                    comps.append(comp)
                _opt_store_save_locked()
            self._send(200, json.dumps({
                "ok": True, "component": _opt_component_public(comp),
                **_opt_components_view(),
            }, ensure_ascii=False))
            return

        if path == "/api/ops-tools/components/delete":
            cid = _opt_text(body.get("id"), 40)
            if not cid:
                self._send(400, json.dumps({"ok": False, "error": "缺少组件 ID"}, ensure_ascii=False))
                return
            with _OPT_LOCK:
                comps = _OPT_STORE.get("components") or []
                before = len(comps)
                _OPT_STORE["components"] = [c for c in comps if str(c.get("id")) != cid]
                _opt_store_save_locked()
            self._send(200, json.dumps({
                "ok": True, "removed": before - len(_OPT_STORE.get("components") or []),
                **_opt_components_view(),
            }, ensure_ascii=False))
            return

        if path == "/api/ops-tools/components/probe":
            ids = body.get("ids")
            if ids is not None and not isinstance(ids, list):
                self._send(400, json.dumps({"ok": False, "error": "ids 必须是数组"}, ensure_ascii=False))
                return
            try:
                view = _opt_probe_components(ids=ids)
                self._send(200, json.dumps({"ok": True, **view}, ensure_ascii=False))
            except ApiError as e:
                self._send(409, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/storage/save":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                cfg = _opt_storage_save(env, body)
                self._send(200, json.dumps({"ok": True, "config": cfg}, ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/storage/run":
            env = find_env(str((body or {}).get("env") or ""))
            if not env:
                self._send(400, json.dumps({"ok": False, "error": "还没有配置任何环境"}, ensure_ascii=False))
                return
            try:
                has_fields = any(k in body for k in (
                    "host", "user", "port", "disk_command", "mysql_command",
                    "clickhouse_command"))
                if has_fields:
                    cfg = _opt_storage_save(env, body)
                else:
                    with _OPT_LOCK:
                        stored = dict((_OPT_STORE.get("storage") or {}).get(env.get("id")) or {})
                    cfg = stored if stored else _opt_storage_view(env).get("config") or {}
                result = _opt_storage_run(env, cfg)
                self._send(200, json.dumps({"ok": True, "config": cfg,
                                            "result": result}, ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/ops-tools/cloud-key/decrypt":
            try:
                self._send(200, json.dumps(_opt_key_decrypt(body), ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/probe/tasks":
            try:
                task, history_reset = _probe_save_task(body)
                self._send(200, json.dumps({"ok": True, "task": task,
                                            "history_reset": history_reset},
                                           ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/probe/tasks/update":
            # 编辑必须带 id；缺少 id 或 id 不存在时绝不退化成新建，避免误创建任务
            if not str(body.get("id") or "").strip():
                self._send(400, json.dumps({"ok": False, "error": "缺少任务 ID，无法保存修改"},
                                           ensure_ascii=False))
                return
            try:
                task, history_reset = _probe_save_task(body)
                self._send(200, json.dumps({"ok": True, "task": task,
                                            "history_reset": history_reset},
                                           ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/probe/tasks/delete":
            try:
                _probe_delete_task(str(body.get("id") or ""))
                self._send(200, json.dumps({"ok": True}, ensure_ascii=False))
            except ApiError as e:
                self._send(404, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/probe/run":
            try:
                res = _probe_run_now(str(body.get("id") or ""))
                out = {"ok": True}
                if isinstance(res, dict):
                    out.update(res)
                else:
                    out["run"] = res
                self._send(200, json.dumps(out, ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return



        if path == "/api/service/action":
            if not _is_local_request(self.client_address[0] if self.client_address else "", self.headers):
                self._send(403, json.dumps({"ok": False, "error": "服务管理仅允许本机访问"}, ensure_ascii=False))
                return
            if os.name != "nt" or not SERVICE_NAME:
                self._send(400, json.dumps({"ok": False, "error": "当前不是 Windows 服务模式"}, ensure_ascii=False))
                return
            action = str(body.get("action") or "").strip().lower()
            if action == "start":
                self._send(409, json.dumps({"ok": False, "error": "服务停止后本页面不可用，请用系统托盘图标或 Windows 服务管理器启动"}, ensure_ascii=False))
                return
            if action not in ("restart", "stop"):
                self._send(400, json.dumps({"ok": False, "error": "不支持的操作"}, ensure_ascii=False))
                return
            try:
                _take_service_action_slot()
                _spawn_service_control(action)
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
                return
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
                return
            _msg = "正在重启服务，页面会短暂断开" if action == "restart" else "正在停止服务，页面会断开"
            self._send(200, json.dumps({"ok": True, "action": action, "message": _msg}, ensure_ascii=False))
            return

        if path == "/api/service/port":
            if not _is_local_request(self.client_address[0] if self.client_address else "", self.headers):
                self._send(403, json.dumps({"ok": False, "error": "服务管理仅允许本机访问"}, ensure_ascii=False))
                return
            if os.name != "nt" or not SERVICE_NAME:
                self._send(400, json.dumps({"ok": False, "error": "当前不是 Windows 服务模式"}, ensure_ascii=False))
                return
            try:
                new_port = int(body.get("port"))
            except Exception:
                self._send(400, json.dumps({"ok": False, "error": "端口必须是数字"}, ensure_ascii=False))
                return
            if new_port < 1 or new_port > 65535:
                self._send(400, json.dumps({"ok": False, "error": "端口必须在 1-65535 之间"}, ensure_ascii=False))
                return
            if new_port == PORT:
                self._send(400, json.dumps({"ok": False, "error": "新端口与当前端口相同"}, ensure_ascii=False))
                return
            if not _port_is_free(HOST, new_port):
                self._send(409, json.dumps({"ok": False, "error": "端口 %d 已被占用" % new_port}, ensure_ascii=False))
                return
            try:
                _take_service_action_slot()
                _spawn_service_control("apply-port", new_port)
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
                return
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
                return
            self._send(200, json.dumps({
                "ok": True, "port": new_port, "host": HOST,
                "message": "已提交，服务正在切换端口并重启",
            }, ensure_ascii=False))
            return

        if path == "/api/auth/password":
            a = _auth_cfg()
            oldp = str(body.get("oldPassword") or "")
            newp = str(body.get("newPassword") or "")
            if oldp != a.get("password"):
                self._send(400, json.dumps({"ok": False, "error": "原密码不正确"}, ensure_ascii=False))
                return
            if len(newp) < 6:
                self._send(400, json.dumps({"ok": False, "error": "新密码至少 6 位"}, ensure_ascii=False))
                return
            if newp == oldp:
                self._send(400, json.dumps({"ok": False, "error": "新密码不能与原密码相同"}, ensure_ascii=False))
                return
            a2 = dict(a); a2["password"] = newp
            SETTINGS["auth"] = a2
            save_settings()
            tok = self._cookie_val(AUTH_COOKIE)
            with _AUTH_LOCK:
                for k in list(_AUTH_SESSIONS):
                    if k != tok:
                        _AUTH_SESSIONS.pop(k, None)
            _auth_sessions_save()
            self._send(200, json.dumps({"ok": True}, ensure_ascii=False))
            return

        if path == "/api/report-mail":
            try:
                _report_mail_save(body)
                self._send(200, json.dumps({"ok": True, **_report_mail_public()}, ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/report-mail/send":
            try:
                msg = _report_mail_send()
                self._send(200, json.dumps({"ok": True, "message": msg}, ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/alert-push/test":
            try:
                m = _alert_push_test(body)
                self._send(200, json.dumps({"ok": True, "message": m}, ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/alert-push":
            try:
                _alert_push_save(body)
                self._send(200, json.dumps({"ok": True, **_alert_push_public()}, ensure_ascii=False))
            except ApiError as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/settings":
            th = body.get("thresholds") or {}
            new = dict(SETTINGS["thresholds"])
            for k in DEFAULT_THRESHOLDS:
                if k not in th:
                    continue
                try:
                    v = float(th[k])
                except (TypeError, ValueError):
                    self._send(400, json.dumps({"ok": False, "error": f"{k} 必须是数字"}, ensure_ascii=False))
                    return
                if v < 0 or v != v or v == float("inf"):
                    self._send(400, json.dumps({"ok": False, "error": f"{k} 必须是非负有限数字"}, ensure_ascii=False))
                    return
                new[k] = v
            for k in ("err_ratio", "p95_ratio", "req_low", "req_high", "tout_ratio", "retr_ratio"):
                if new[k] <= 0:
                    self._send(400, json.dumps({"ok": False, "error": "倍数/比例阈值必须大于 0"}, ensure_ascii=False))
                    return
            SETTINGS["thresholds"] = new
            if "exclude_services" in body:
                raw = body.get("exclude_services") or []
                if not isinstance(raw, list):
                    self._send(400, json.dumps({"ok": False, "error": "exclude_services 必须是字符串数组"}, ensure_ascii=False))
                    return
                ex = [str(x).strip() for x in raw if str(x).strip()]
                if len(ex) > 200 or any(len(x) > 200 for x in ex):
                    self._send(400, json.dumps({"ok": False, "error": "过滤规则太多或太长"}, ensure_ascii=False))
                    return
                SETTINGS["exclude_services"] = ex
            save_settings()
            self._send(200, json.dumps({"ok": True, "thresholds": new,
                                        "exclude_services": SETTINGS.get("exclude_services", [])},
                                       ensure_ascii=False))
            return

        if path == "/api/envs":
            err = self._save_env(body)
            if err:
                self._send(400, json.dumps({"ok": False, "error": err}, ensure_ascii=False))
            else:
                self._send(200, json.dumps({"ok": True, "envs": [public_env(e) for e in STORE["envs"]],
                                            "active": STORE.get("active")}, ensure_ascii=False))
            return

        if path.startswith("/api/envs/") and path.endswith("/test"):
            eid = path.split("/")[3]
            env = find_env(eid)
            if not env:
                self._send(404, json.dumps({"ok": False, "error": "环境不存在"}, ensure_ascii=False))
                return
            try:
                t0 = time.time()
                env_request(env, "/api/df-web/v1/dashboards")
                self._send(200, json.dumps({"ok": True,
                                            "message": f"连接成功（{int((time.time()-t0)*1000)} ms）"},
                                           ensure_ascii=False))
            except Exception as e:
                self._send(200, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        if path == "/api/active":
            eid = body.get("id")
            if any(e["id"] == eid for e in STORE["envs"]):
                STORE["active"] = eid
                save_store(STORE)
                self._send(200, json.dumps({"ok": True}))
            else:
                self._send(404, json.dumps({"ok": False, "error": "环境不存在"}))
            return

        self._send(404, json.dumps({"error": "not found"}))

    # -------- DELETE
    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        if not self._auth_user():
            self._send(401, json.dumps({"error": "未登录"}, ensure_ascii=False))
            return
        parts = parsed.path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "envs":
            eid = parts[2]
            before = len(STORE["envs"])
            STORE["envs"] = [e for e in STORE["envs"] if e["id"] != eid]
            if STORE.get("active") == eid:
                STORE["active"] = STORE["envs"][0]["id"] if STORE["envs"] else None
            save_store(STORE)
            _TOKEN.pop(eid, None)
            self._send(200, json.dumps({"ok": True, "removed": before - len(STORE["envs"])}))
            return
        self._send(404, json.dumps({"error": "not found"}))

    # -------- save env helper
    def _save_env(self, b):
        if not b.get("name") or not b.get("host"):
            return "名称和主机/域名必填"
        host = str(b["host"]).strip()
        # accept a pasted full URL in host
        if host.startswith("http://") or host.startswith("https://"):
            u = urllib.parse.urlparse(host)
            b["scheme"] = u.scheme
            host = u.hostname or ""
            if u.port:
                b["port"] = str(u.port)
        host = host.rstrip("/")
        auth = b.get("authType", "password")
        eid = b.get("id") or uuid.uuid4().hex[:8]
        cur = next((e for e in STORE["envs"] if e["id"] == eid), None)
        ver = str(b.get("version") or (cur.get("version") if cur else "") or "v7").lower()
        if ver not in ("v6", "v7"):
            return "版本只能是 V6.6.9 或 V7.x.x"
        env = {
            "id": eid, "name": b["name"].strip(),
            "scheme": b.get("scheme", "https"), "host": host,
            "port": str(b.get("port") or ""), "authType": auth,
            "username": b.get("username", "").strip(),
            "password": b.get("password", ""),
            "apiKey": b.get("apiKey", "").strip(),
            "version": ver,
        }
        ssh_fields, ssh_err = _ssh_env_fields(b, cur)
        if ssh_err:
            return ssh_err
        env.update(ssh_fields)
        kube_fields, kube_err = _kube_env_fields(b, cur)
        if kube_err:
            return kube_err
        env.update(kube_fields)
        if auth == "password" and env["password"] == "" and cur:
            env["password"] = cur.get("password", "")
        if auth == "apikey" and env["apiKey"] == "" and cur:
            env["apiKey"] = cur.get("apiKey", "")
        if auth == "password" and (not env["username"] or not env["password"]):
            return "账号密码模式需要用户名和密码"
        if auth == "apikey" and not env["apiKey"]:
            return "API Key 模式需要填写 API Key"
        if cur:
            cur.update(env)
        else:
            STORE["envs"].append(env)
            STORE["active"] = env["id"]
        save_store(STORE)
        _TOKEN.pop(eid, None)
        _BIZ_CACHE.pop(eid, None)
        return None


def _open_browser(url):
    try:
        import webbrowser
        webbrowser.open(url)
    except Exception:
        pass


if __name__ == "__main__":
    try:
        _httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as _e:
        print(f"DeepFlow dashboard failed to listen on {HOST}:{PORT}: {_e}")
        print("The port is already in use or not permitted. Close the other program or set PORT and try again.")
        raise SystemExit(1)
    print(f"DeepFlow dashboard -> http://127.0.0.1:{PORT}  ({len(STORE['envs'])} environment(s))")
    if not STORE["envs"]:
        print("No DeepFlow environment configured. Log in and add one in System Settings -> Environment Management.")
    threading.Thread(target=_report_mail_loop, daemon=True).start()
    threading.Thread(target=_probe_scheduler_loop, daemon=True).start()
    threading.Thread(target=_inspection_scheduler_loop, daemon=True).start()
    threading.Thread(target=_cm_auto_loop, daemon=True).start()
    if os.environ.get("DF_OPEN_BROWSER", "").strip() == "1":
        # start.bat 专用：确认端口已成功绑定后再打开浏览器，失败时不会误开页面
        t = threading.Timer(0.4, _open_browser, args=(f"http://127.0.0.1:{PORT}/",))
        t.daemon = True
        t.start()
    _httpd.serve_forever()
