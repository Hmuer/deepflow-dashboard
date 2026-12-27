#!/usr/bin/env bash
# DeepFlow Dashboard 一键安装脚本（Linux / systemd）
# 用法:  sudo bash install.sh
# 可选环境变量: APP_DIR(默认 /opt/DeepFlow-dashboard) PORT(默认 18573) HOST(默认 127.0.0.1)
#               如需不经反代直接对外访问，显式传 HOST=0.0.0.0 并配置防火墙 / HTTPS。
#               SERVICE_NAME(默认 deepflow-dashboard) PYTHON_BIN(默认 python3)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${APP_DIR:-/opt/DeepFlow-dashboard}"
PORT="${PORT:-18573}"
HOST="${HOST:-127.0.0.1}"
SERVICE_NAME="${SERVICE_NAME:-deepflow-dashboard}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

if [ "$(id -u)" -ne 0 ]; then
  echo "请用 root 运行: sudo bash install.sh" >&2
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
mkdir -p "$APP_DIR" "$APP_DIR/static"
chmod 700 "$APP_DIR" 2>/dev/null || true
cp -a "$HERE/server.py" "$HERE/report_render.py" "$HERE/VERSION" "$APP_DIR/"
cp -a "$HERE/static/." "$APP_DIR/static/"
if [ -d "$HERE/windows" ]; then cp -a "$HERE/windows" "$APP_DIR/"; fi
for f in README.md DEPLOY.md CHANGELOG.md install_README.md; do
  [ -f "$HERE/$f" ] && cp -a "$HERE/$f" "$APP_DIR/" || true
done

# 已有配置不覆盖（升级安全）；首次安装用模板
if [ ! -f "$APP_DIR/environments.json" ]; then
  cp "$HERE/environments.json.example" "$APP_DIR/environments.json"
  echo "  + 已生成 $APP_DIR/environments.json（请填入 DeepFlow 地址/账号）"
fi
if [ ! -f "$APP_DIR/settings.json" ]; then
  cp "$HERE/settings.json.example" "$APP_DIR/settings.json"
  echo "  + 已生成 $APP_DIR/settings.json（默认登录账号 admin，密码见 README / 安装说明；首次登录后请立即修改）"
fi
cp -a "$HERE/environments.json.example" "$HERE/settings.json.example" "$APP_DIR/" 2>/dev/null || true
chmod 600 "$APP_DIR/settings.json" "$APP_DIR/environments.json" 2>/dev/null || true

echo "[2/3] 写入 systemd 服务"
if command -v systemctl >/dev/null 2>&1 && [ "$(ps -p 1 -o comm= 2>/dev/null || true)" = "systemd" ]; then
  cat > "/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=DeepFlow Dashboard
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${APP_DIR}
Environment=PORT=${PORT}
Environment=HOST=${HOST}
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONIOENCODING=utf-8
Environment=TZ=Asia/Shanghai
ExecStart=${PYTHON_BIN} ${APP_DIR}/server.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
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

echo
echo "[3/3] 下一步:"
echo "  1) 编辑 $APP_DIR/environments.json 添加客户 DeepFlow 环境（或登录网页后在 系统设置 → 环境管理 中添加）"
echo "  2) 登录后到 系统设置 → 邮件推送 配置 SMTP 与接收人"
echo "  3) 默认登录账号 admin（默认密码见 README / 安装说明）—— 请首次登录后立即到 系统设置 → 登录密码 修改"
echo "  4) 当前默认只监听 127.0.0.1:$PORT（推荐 nginx 反代 + HTTPS）；如直接对外访问请显式 HOST=0.0.0.0 并配置防火墙/HTTPS"
