#!/usr/bin/env bash
# DeepFlow Dashboard 一键安装脚本（Linux / systemd）
# 用法:
#   root:     sudo bash install.sh
#   非 root:  bash install.sh          （默认装到 ~/DeepFlow-dashboard，全程不需要 sudo）
# 可选环境变量:
#   APP_DIR       安装目录（root 默认 /opt/DeepFlow-dashboard；非 root 默认 $HOME/DeepFlow-dashboard）
#   PORT          端口（默认 18573；非 root 必须 >=1024）
#   HOST          监听地址（默认 127.0.0.1）
#   SERVICE_NAME  服务名（默认 deepflow-dashboard）
#   PYTHON_BIN    Python 解释器（默认 python3）
#   非 root 且可用 systemd --user 并已开启 linger 时注册用户级服务；否则后台启动，
#   PID 记在 APP_DIR/deepflow-dashboard.pid，日志在 APP_DIR/deepflow-dashboard.log。
#   如需不经反代直接对外访问，显式传 HOST=0.0.0.0 并配置防火墙 / HTTPS。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

IS_ROOT=0
if [ "$(id -u)" -eq 0 ]; then
  IS_ROOT=1
fi

APP_DIR="${APP_DIR:-}"
if [ -z "$APP_DIR" ]; then
  if [ "$IS_ROOT" -eq 1 ]; then
    APP_DIR="/opt/DeepFlow-dashboard"
  else
    if [ -z "${HOME:-}" ] || [ ! -d "$HOME" ]; then
      echo "无法确定当前用户 HOME，请显式指定可写目录，例如 APP_DIR=/home/<用户>/DeepFlow-dashboard" >&2
      exit 1
    fi
    APP_DIR="$HOME/DeepFlow-dashboard"
  fi
fi
case "$APP_DIR" in
  /*) ;;
  *) APP_DIR="$(pwd)/$APP_DIR" ;;
esac
PORT="${PORT:-18573}"
HOST="${HOST:-127.0.0.1}"
SERVICE_NAME="${SERVICE_NAME:-deepflow-dashboard}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

# 参数校验：避免 unit / 命令里混入换行或异常字符
case "$APP_DIR" in
  *$'\n'*|*$'\r'*) echo "APP_DIR 不能包含换行符" >&2; exit 1 ;;
esac
if ! printf '%s' "$SERVICE_NAME" | grep -Eq '^[A-Za-z0-9_.@-]+$'; then
  echo "SERVICE_NAME 只能包含字母、数字和 ._@-: $SERVICE_NAME" >&2; exit 1
fi
if ! printf '%s' "$HOST" | grep -Eq '^[][A-Za-z0-9._:%-]+$'; then
  echo "HOST 只支持 IPv4 / IPv6 / 主机名形式（不能含空格）: $HOST" >&2; exit 1
fi
case "$PORT" in
  ''|*[!0-9]*) echo "PORT 必须是数字: $PORT" >&2; exit 1 ;;
esac
if [ "$PORT" -lt 1 ] || [ "$PORT" -gt 65535 ]; then
  echo "PORT 必须在 1-65535 之间: $PORT" >&2; exit 1
fi
if [ "$IS_ROOT" -eq 0 ] && [ "$PORT" -lt 1024 ]; then
  echo "非 root 用户不能监听 1024 以下端口（当前 PORT=$PORT），请改用 >=1024 的端口，例如 PORT=18573" >&2
  exit 1
fi

# systemd 的 ExecStart 必须是绝对路径：把 python3 / python3.6 等解析成实际可执行文件。
PYTHON_CMD="$PYTHON_BIN"
PYTHON_ABS="$(command -v "$PYTHON_CMD" 2>/dev/null || true)"
if [ -z "$PYTHON_ABS" ] || [ ! -x "$PYTHON_ABS" ]; then
  echo "未找到 $PYTHON_CMD，请先安装 Python 3.6+（仅需标准库，不需要 pip 包）" >&2
  exit 1
fi
case "$PYTHON_ABS" in
  /*) PYTHON_BIN="$PYTHON_ABS" ;;
  *) PYTHON_BIN="$(cd "$(dirname "$PYTHON_ABS")" && pwd)/$(basename "$PYTHON_ABS")" ;;
esac
"$PYTHON_BIN" - <<'PY'
import sys
if sys.version_info < (3, 6):
    raise SystemExit("需要 Python 3.6+（建议 3.10+），当前 %s" % sys.version.split()[0])
print("Python:", sys.version.split()[0])
PY

echo "[1/3] 安装文件到 $APP_DIR"
if ! mkdir -p "$APP_DIR" "$APP_DIR/static" 2>/dev/null; then
  echo "无法创建安装目录 $APP_DIR（当前用户 $(id -un)）。请检查权限，或改用可写目录: APP_DIR=\$HOME/DeepFlow-dashboard" >&2
  exit 1
fi
if [ ! -w "$APP_DIR" ] || [ ! -w "$APP_DIR/static" ]; then
  echo "安装目录不可写: $APP_DIR（当前用户 $(id -un)）" >&2
  exit 1
fi
chmod 700 "$APP_DIR" 2>/dev/null || true

if [ "$APP_DIR" = "$HERE" ]; then
  echo "  = 安装目录与当前包目录相同，跳过文件复制"
else
  cp -a "$HERE/server.py" "$HERE/report_render.py" "$HERE/VERSION" "$APP_DIR/"
  if [ -f "$HERE/online-install.sh" ]; then cp -a "$HERE/online-install.sh" "$APP_DIR/"; fi
  cp -a "$HERE/static/." "$APP_DIR/static/"
  if [ -d "$HERE/windows" ]; then cp -a "$HERE/windows" "$APP_DIR/"; fi
  for f in README.md DEPLOY.md CHANGELOG.md install_README.md; do
    [ -f "$HERE/$f" ] && cp -a "$HERE/$f" "$APP_DIR/" || true
  done
fi

# 已有配置不覆盖（升级安全）；首次安装用模板
if [ ! -f "$APP_DIR/environments.json" ]; then
  if [ -f "$HERE/environments.json.example" ]; then
    cp "$HERE/environments.json.example" "$APP_DIR/environments.json"
    echo "  + 已生成 $APP_DIR/environments.json（请填入 DeepFlow 地址/账号）"
  fi
fi
if [ ! -f "$APP_DIR/settings.json" ]; then
  if [ -f "$HERE/settings.json.example" ]; then
    cp "$HERE/settings.json.example" "$APP_DIR/settings.json"
    echo "  + 已生成 $APP_DIR/settings.json（默认登录账号 admin，密码见 README / 安装说明；首次登录后请立即修改）"
  fi
fi
if [ "$APP_DIR" != "$HERE" ]; then
  cp -a "$HERE/environments.json.example" "$HERE/settings.json.example" "$APP_DIR/" 2>/dev/null || true
fi
chmod 600 "$APP_DIR/settings.json" "$APP_DIR/environments.json" 2>/dev/null || true

PID_FILE="$APP_DIR/deepflow-dashboard.pid"
LOG_FILE="$APP_DIR/deepflow-dashboard.log"

check_unit_paths() {
  local value="$1"
  local label="$2"
  case "$value" in
    *\"*|*\\*|*%*|*$'\n'*|*$'\r'*)
      echo "$label 含有 systemd unit 不支持的字符（双引号、反斜杠、% 或换行）: $value" >&2
      exit 1
      ;;
  esac
}

write_unit() {
  local wanted_by="$1"
  cat <<EOF
[Unit]
Description=DeepFlow Dashboard
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${APP_DIR}
Environment="PORT=${PORT}"
Environment="HOST=${HOST}"
Environment="PYTHONUNBUFFERED=1"
Environment="PYTHONIOENCODING=utf-8"
Environment="TZ=Asia/Shanghai"
ExecStart="${PYTHON_BIN}" "${APP_DIR}/server.py"
Restart=always
RestartSec=3

[Install]
WantedBy=${wanted_by}
EOF
}

stop_background() {
  local pid="$1"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    local i=0
    while [ "$i" -lt 100 ] && kill -0 "$pid" 2>/dev/null; do
      sleep 0.1
      i=$((i + 1))
    done
    if kill -0 "$pid" 2>/dev/null; then
      kill -9 "$pid" 2>/dev/null || true
    fi
  fi
}

pid_is_server() {
  local pid="$1"
  if [ -z "$pid" ] || ! kill -0 "$pid" 2>/dev/null; then
    return 1
  fi
  if [ -r "/proc/$pid/cmdline" ]; then
    local cmd=""
    cmd="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)"
    case "$cmd" in
      *"$APP_DIR/server.py"*) return 0 ;;
      *) return 1 ;;
    esac
  fi
  return 0
}

start_background() {
  if [ -f "$PID_FILE" ]; then
    local old=""
    old="$(cat "$PID_FILE" 2>/dev/null || true)"
    if pid_is_server "$old"; then
      echo "  = 停止旧的后台进程（PID $old）"
      stop_background "$old"
    elif [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
      echo "  ! PID $old 不是本安装目录的 DeepFlow Dashboard 进程，忽略旧 PID 文件" >&2
    fi
    rm -f "$PID_FILE"
  fi
  (
    cd "$APP_DIR"
    exec nohup env HOST="$HOST" PORT="$PORT" PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 TZ=Asia/Shanghai \
      "$PYTHON_BIN" "$APP_DIR/server.py" </dev/null >>"$LOG_FILE" 2>&1
  ) &
  local pid="$!"
  echo "$pid" > "$PID_FILE"
  sleep 1
  if kill -0 "$pid" 2>/dev/null; then
    echo "  + 已后台启动（PID $pid）"
    return 0
  fi
  echo "启动失败，日志末尾:" >&2
  tail -n 20 "$LOG_FILE" >&2 || true
  rm -f "$PID_FILE"
  return 1
}

SYSTEMD_PID1=0
if command -v systemctl >/dev/null 2>&1 && [ "$(ps -p 1 -o comm= 2>/dev/null || true)" = "systemd" ]; then
  SYSTEMD_PID1=1
fi

if [ "$IS_ROOT" -eq 1 ]; then
  echo "[2/3] 写入 systemd 服务"
  if [ "$SYSTEMD_PID1" -eq 1 ]; then
    check_unit_paths "$APP_DIR" "APP_DIR"
    check_unit_paths "$PYTHON_BIN" "PYTHON_BIN"
    write_unit multi-user.target > "/etc/systemd/system/${SERVICE_NAME}.service"
    systemctl daemon-reload
    systemctl enable --now "${SERVICE_NAME}.service"
    sleep 1
    systemctl --no-pager --full status "${SERVICE_NAME}.service" | head -20 || true
    echo
    echo "已启动。本机健康检查: curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:${PORT}/"
    if [ "$HOST" = "127.0.0.1" ]; then
      echo "当前只监听 127.0.0.1:${PORT}；内网访问请用 nginx 反向代理（见 install_README.md）。"
      echo "若想直接暴露，可: HOST=0.0.0.0 PORT=${PORT} sudo -E bash install.sh"
    else
      echo "已监听 ${HOST}:${PORT}，内网访问: http://<服务器IP>:${PORT}/"
      if [ "$HOST" = "0.0.0.0" ]; then
        echo "注意：已监听所有网卡，请限制防火墙只放行可信网段到 ${PORT}/tcp，并尽快修改默认登录密码。"
        echo "若其他机器仍无法访问，请在防火墙放行 ${PORT}/tcp（如 firewalld: firewall-cmd --permanent --add-port=${PORT}/tcp && firewall-cmd --reload）。"
      fi
    fi
  else
    echo "[3/3] 未检测到 systemd，可手动启动:"
    echo "  cd $APP_DIR && HOST=$HOST PORT=$PORT $PYTHON_BIN server.py &"
    exit 0
  fi
else
  echo "[2/3] 安装服务（非 root）"
  USER_SYSTEMD=0
  LINGER=0
  if [ "$SYSTEMD_PID1" -eq 1 ]; then
    if [ -z "${XDG_RUNTIME_DIR:-}" ] && [ -d "/run/user/$(id -u)" ]; then
      XDG_RUNTIME_DIR="/run/user/$(id -u)"
      export XDG_RUNTIME_DIR
    fi
    if systemctl --user show-environment >/dev/null 2>&1; then
      USER_SYSTEMD=1
      linger=""
      if command -v loginctl >/dev/null 2>&1; then
        linger="$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null || true)"
      fi
      if [ "$linger" = "yes" ] || [ -e "/var/lib/systemd/linger/$(id -un)" ]; then
        LINGER=1
      fi
    fi
  fi
  if [ "$USER_SYSTEMD" -eq 1 ] && [ "$LINGER" -eq 1 ]; then
    check_unit_paths "$APP_DIR" "APP_DIR"
    check_unit_paths "$PYTHON_BIN" "PYTHON_BIN"
    UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
    mkdir -p "$UNIT_DIR"
    write_unit default.target > "$UNIT_DIR/${SERVICE_NAME}.service"
    systemctl --user daemon-reload
    if ! systemctl --user enable --now "${SERVICE_NAME}.service"; then
      echo "systemd --user 启动失败。可查看日志: journalctl --user -u ${SERVICE_NAME}.service -n 50 --no-pager" >&2
      echo "常见原因: 端口 ${PORT} 已被占用（换 PORT 后重试），或当前登录会话不支持用户级 systemd。" >&2
      exit 1
    fi
    sleep 1
    systemctl --user --no-pager --full status "${SERVICE_NAME}.service" | head -20 || true
    echo
    echo "已注册用户级服务 ${SERVICE_NAME}.service: $UNIT_DIR/${SERVICE_NAME}.service"
    echo "  状态: systemctl --user status ${SERVICE_NAME}.service --no-pager"
    echo "  日志: journalctl --user -u ${SERVICE_NAME}.service -n 50 --no-pager"
    echo "  重启: systemctl --user restart ${SERVICE_NAME}.service"
    echo
    echo "本机健康检查: curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:${PORT}/"
    if [ "$HOST" = "127.0.0.1" ]; then
      echo "当前只监听 127.0.0.1:${PORT}；内网访问请用 nginx 反向代理（见 install_README.md）。"
      echo "若想直接暴露，可: HOST=0.0.0.0 PORT=${PORT} bash install.sh（需在防火墙放行，防火墙操作通常要 root）"
    else
      echo "已监听 ${HOST}:${PORT}，内网访问: http://<服务器IP>:${PORT}/"
      if [ "$HOST" = "0.0.0.0" ]; then
        echo "注意：已监听所有网卡，请限制防火墙只放行可信网段到 ${PORT}/tcp，并尽快修改默认登录密码。"
        echo "防火墙放行通常需要 root / sudo，例如: firewall-cmd --permanent --add-port=${PORT}/tcp && firewall-cmd --reload"
      fi
    fi
  else
    if [ "$USER_SYSTEMD" -eq 1 ]; then
      echo "  用户级 systemd 可用，但当前用户未开启 linger（注销后服务会停止），改用后台方式启动"
      echo "  需要用户级服务常驻时，由有权限的账号执行: sudo loginctl enable-linger $(id -un)，再重新运行本脚本"
    else
      echo "  未检测到可用的用户级 systemd，改用后台方式启动"
    fi
    if ! start_background; then
      exit 1
    fi
    echo "  查看日志: tail -f $LOG_FILE"
    echo "  停止: kill \$(cat $PID_FILE)"
    echo "  说明: 后台方式不会随服务器重启自动拉起；若用户级 systemd 可用且已开启 linger，可重新运行本脚本注册用户级服务。"
    echo
    echo "本机健康检查: curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:${PORT}/"
    if [ "$HOST" = "127.0.0.1" ]; then
      echo "当前只监听 127.0.0.1:${PORT}；内网访问请用 nginx 反向代理（见 install_README.md）。"
      echo "若想直接暴露，可: HOST=0.0.0.0 PORT=${PORT} bash install.sh（需在防火墙放行，防火墙操作通常要 root）"
    else
      echo "已监听 ${HOST}:${PORT}，内网访问: http://<服务器IP>:${PORT}/"
      if [ "$HOST" = "0.0.0.0" ]; then
        echo "注意：已监听所有网卡，请限制防火墙只放行可信网段到 ${PORT}/tcp，并尽快修改默认登录密码。"
        echo "防火墙放行通常需要 root / sudo，例如: firewall-cmd --permanent --add-port=${PORT}/tcp && firewall-cmd --reload"
      fi
    fi
  fi
fi

echo
echo "[3/3] 下一步:"
echo "  1) 编辑 $APP_DIR/environments.json 添加客户 DeepFlow 环境（或登录网页后在 系统设置 → 环境管理 中添加）"
echo "  2) 登录后到 系统设置 → 邮件推送 配置 SMTP 与接收人"
echo "  3) 默认登录账号 admin（默认密码见 README / 安装说明）—— 请首次登录后立即到 系统设置 → 登录密码 修改"
echo "  4) 当前默认只监听 127.0.0.1:$PORT（推荐 nginx 反代 + HTTPS）；如直接对外访问请显式 HOST=0.0.0.0 并配置防火墙/HTTPS"
