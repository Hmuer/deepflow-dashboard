#!/usr/bin/env bash
# DeepFlow Dashboard 在线安装 / 升级引导脚本（Linux）。
#
# 用法:
#   curl -fsSL https://<本系统地址>/install.sh | sudo bash
#   非 root 安装（不要加 sudo）:
#   curl -fsSL https://<本系统地址>/install.sh | bash
#
# 自动判断：未检测到已有安装 -> 首次安装；已检测到安装 -> 安全升级。
# 升级流程：停服务 -> 备份运行时数据 / 旧代码 / 现有 unit -> 只替换代码 -> 重启服务。
# 不会改写 systemd unit、监听地址、端口、自定义 Environment 或运行时配置。
#
# 可用参数:
#   --base-url URL       本系统地址（默认使用页面生成命令时写入的地址）
#   --app-dir DIR        安装目录（默认按 SYSTEMD unit / 安装模式推导）
#   --service-name NAME  systemd 服务名（默认 deepflow-dashboard）
#   --port N             首次安装端口（升级后台模式时作为缺失值的回退）
#   --host ADDR          首次安装监听地址（升级后台模式时作为缺失值的回退）
#   --python-bin PATH    首次安装 Python 解释器
#   --force              同版本也强制执行升级 / 覆盖安装
#   -h, --help           显示帮助
#
# 环境变量：DF_BASE_URL / DF_BACKUP_DIR / APP_DIR / PORT / HOST / SERVICE_NAME /
#           PYTHON_BIN；DF_FORCE=1 等价于 --force。
set -euo pipefail

DEFAULT_BASE_URL=__DF_ONLINE_INSTALL_BASE__
TMP_DIR=""
BACKUP_PATH=""

usage() {
  cat <<'EOF'
DeepFlow Dashboard 在线安装 / 升级（Linux）

用法：
  curl -fsSL https://<本系统地址>/install.sh | sudo bash
  curl -fsSL https://<本系统地址>/install.sh | bash    # 非 root 安装 / 升级，不要加 sudo

参数：
  --base-url URL       本系统地址（默认使用页面命令中写入的地址）
  --app-dir DIR        安装目录（默认按现有 systemd unit / 安装模式推导）
  --service-name NAME  systemd 服务名（默认 deepflow-dashboard）
  --port N             首次安装端口（升级后台模式时作为缺失值的回退）
  --host ADDR          首次安装监听地址（升级后台模式时作为缺失值的回退）
  --python-bin PATH    首次安装 Python 解释器
  --force              同版本也强制执行升级 / 覆盖安装
  -h, --help           显示本帮助

环境变量：
  DF_BASE_URL / DF_BACKUP_DIR / APP_DIR / PORT / HOST / SERVICE_NAME / PYTHON_BIN
  DF_FORCE=1 等价于 --force

说明：
  1. 首次安装调用安装包内的 install.sh，沿用其 root / 非 root 规则与安全默认值。
  2. 已安装时自动安全升级：先停服务，再备份运行时数据、旧代码与现有 systemd unit，
     然后只替换代码文件，最后按原方式重启。不会改写 unit / nginx / 防火墙配置。
  3. 升级备份默认放在 root 的 /var/backups/deepflow-dashboard/ 或非 root 的
     $HOME/.local/share/deepflow-dashboard/backups/；可用 DF_BACKUP_DIR 指定目录。
     备份含明文凭据与客户数据，请妥善保管并另存异机。
  4. 只支持 Linux；Windows 请从页面下载安装器。
EOF
}

log() { printf '%s\n' "$*"; }
warn() { printf '警告: %s\n' "$*" >&2; }
die() { printf '错误: %s\n' "$*" >&2; exit 1; }

fetch_file() {
  local out="$1" url="$2"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --connect-timeout 15 --retry 2 --retry-delay 1 -o "$out" "$url"
  elif command -v wget >/dev/null 2>&1; then
    wget -q -T 15 -O "$out" "$url"
  else
    warn "未找到 curl 或 wget，无法下载"
    return 127
  fi
}

sha256_of() {
  local file="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$file" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$file" | awk '{print $1}'
  elif command -v openssl >/dev/null 2>&1; then
    openssl dgst -sha256 "$file" | awk '{print $NF}'
  else
    return 1
  fi
}

pid_is_server() {
  local pid="$1" app="$2" cmd=""
  [ -n "$pid" ] || return 1
  kill -0 "$pid" 2>/dev/null || return 1
  if [ -r "/proc/$pid/cmdline" ]; then
    cmd="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)"
    case "$cmd" in
      *"$app/server.py"*) return 0 ;;
      *) return 1 ;;
    esac
  fi
  return 0
}

proc_env() {
  local pid="$1" key="$2"
  tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null | sed -n "s/^${key}=//p" | head -n 1 || true
}

proc_python() {
  local pid="$1"
  readlink -f "/proc/$pid/exe" 2>/dev/null || true
}

stop_background() {
  local app="$1" pid_file="$1/deepflow-dashboard.pid" pid=""
  if [ -f "$pid_file" ]; then
    pid="$(cat "$pid_file" 2>/dev/null || true)"
  fi
  if [ -n "$pid" ] && pid_is_server "$pid" "$app"; then
    log "停止后台进程（PID $pid）"
    kill "$pid" 2>/dev/null || return 1
    local i=0
    while [ "$i" -lt 100 ] && kill -0 "$pid" 2>/dev/null; do
      sleep 0.1
      i=$((i + 1))
    done
    if kill -0 "$pid" 2>/dev/null; then
      kill -9 "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pid_file" 2>/dev/null || true
  return 0
}

stop_service() {
  local mode="$1" app="$2" service="$3"
  case "$mode" in
    systemd)
      if systemctl is-active --quiet "$service"; then
        systemctl stop "$service" || return 1
      fi
      ;;
    user-systemd)
      if systemctl --user is-active --quiet "$service"; then
        systemctl --user stop "$service" || return 1
      fi
      ;;
    background)
      stop_background "$app" || return 1
      ;;
    *)
      return 1
      ;;
  esac
  return 0
}

start_service() {
  local mode="$1" app="$2" service="$3" host="$4" port="$5" python="$6"
  case "$mode" in
    systemd)
      systemctl daemon-reload || return 1
      systemctl restart "$service" || return 1
      local i=0
      while [ "$i" -lt 10 ]; do
        if systemctl is-active --quiet "$service"; then
          return 0
        fi
        sleep 1
        i=$((i + 1))
      done
      return 1
      ;;
    user-systemd)
      systemctl --user daemon-reload || return 1
      systemctl --user restart "$service" || return 1
      local j=0
      while [ "$j" -lt 10 ]; do
        if systemctl --user is-active --quiet "$service"; then
          return 0
        fi
        sleep 1
        j=$((j + 1))
      done
      return 1
      ;;
    background)
      [ -n "$host" ] && [ -n "$port" ] && [ -n "$python" ] || return 1
      (
        cd "$app" || exit 1
        exec nohup env HOST="$host" PORT="$port" PYTHONUNBUFFERED=1 \
          PYTHONIOENCODING=utf-8 TZ=Asia/Shanghai \
          "$python" "$app/server.py" </dev/null >>"$app/deepflow-dashboard.log" 2>&1
      ) &
      local pid=$!
      echo "$pid" > "$app/deepflow-dashboard.pid"
      sleep 1
      kill -0 "$pid" 2>/dev/null
      ;;
    *)
      return 1
      ;;
  esac
}

print_diagnostics() {
  local mode="$1" service="$2" app="$3"
  case "$mode" in
    systemd)
      systemctl --no-pager --full status "$service" 2>&1 | head -n 20 || true
      journalctl -u "$service" -n 30 --no-pager 2>&1 || true
      ;;
    user-systemd)
      systemctl --user --no-pager --full status "$service" 2>&1 | head -n 20 || true
      journalctl --user -u "$service" -n 30 --no-pager 2>&1 || true
      ;;
    background)
      [ -f "$app/deepflow-dashboard.log" ] && tail -n 30 "$app/deepflow-dashboard.log" || true
      ;;
  esac
}

backup_existing() {
  local app="$1" unit_file="$2" new_version="$3"
  local backup="${DF_BACKUP_DIR:-}"
  if [ -z "$backup" ]; then
    if [ "$(id -u)" -eq 0 ]; then
      backup="/var/backups/deepflow-dashboard/upgrade-${new_version}-$(date +%Y%m%d-%H%M%S)"
    else
      [ -n "${HOME:-}" ] || return 1
      backup="${XDG_DATA_HOME:-$HOME/.local/share}/deepflow-dashboard/backups/upgrade-${new_version}-$(date +%Y%m%d-%H%M%S)"
    fi
  fi
  mkdir -p "$backup" || return 1
  chmod 700 "$backup" 2>/dev/null || true
  BACKUP_PATH="$backup"

  local runtime_items=(
    settings.json environments.json sessions.json ops_tools.json probe.json
    inspections.json usage_stats.json upgrade_compare.json clickhouse_capacity.json
    component_monitor.json component_metrics.json
    agent_packages install_records inspection_runs agent_install_known_hosts
    changes.json change_runs
  )
  local code_items=(
    server.py report_render.py VERSION static install.sh online-install.sh
    install_README.md README.md CHANGELOG.md DEPLOY.md skills windows
  )
  local have=() item=""
  for item in "${runtime_items[@]}"; do
    [ -e "$app/$item" ] && have+=("$item")
  done
  if [ "${#have[@]}" -gt 0 ]; then
    tar -czf "$backup/runtime-data.tar.gz" -C "$app" "${have[@]}" || return 1
  fi
  have=()
  for item in "${code_items[@]}"; do
    [ -e "$app/$item" ] && have+=("$item")
  done
  if [ "${#have[@]}" -gt 0 ]; then
    tar -czf "$backup/code.tar.gz" -C "$app" "${have[@]}" || return 1
  fi
  if [ -n "$unit_file" ] && [ -f "$unit_file" ]; then
    cp -a "$unit_file" "$backup/" || return 1
  fi
  if [ -f "$app/dist/deepflow-dashboard.tar.gz" ]; then
    if ! cp -a "$app/dist/deepflow-dashboard.tar.gz" "$backup/deepflow-dashboard-old.tar.gz"; then
      warn "旧 Linux 安装包复制失败，继续使用代码备份回滚"
    fi
  fi
  chmod -R go-rwx "$backup" 2>/dev/null || true
  return 0
}

restore_code() {
  local app="$1" backup="$2"
  [ -f "$backup/code.tar.gz" ] || return 1
  tar -xzf "$backup/code.tar.gz" -C "$app" || return 1
  return 0
}

copy_new_code() {
  local app="$1" new="$2" f=""
  local files=(
    server.py report_render.py VERSION online-install.sh install.sh
    install_README.md README.md CHANGELOG.md DEPLOY.md export-monitoring.md
    environments.json.example settings.json.example
  )
  mkdir -p "$app/static" || return 1
  for f in "${files[@]}"; do
    [ -f "$new/$f" ] || continue
    cp -a "$new/$f" "$app/" || return 1
  done
  if [ -d "$new/static" ]; then
    cp -a "$new/static/." "$app/static/" || return 1
  else
    return 1
  fi
  local dirs=(skills windows)
  local d=""
  for d in "${dirs[@]}"; do
    if [ -d "$new/$d" ]; then
      mkdir -p "$app/$d" || return 1
      cp -a "$new/$d/." "$app/$d/" || return 1
    fi
  done
  chmod 700 "$app" 2>/dev/null || true
  local sensitive=(
    settings.json environments.json sessions.json ops_tools.json probe.json
    inspections.json usage_stats.json changes.json upgrade_compare.json
    component_monitor.json component_metrics.json
    clickhouse_capacity.json agent_install_known_hosts
  )
  for f in "${sensitive[@]}"; do
    [ -f "$app/$f" ] && chmod 600 "$app/$f" 2>/dev/null || true
  done
  return 0
}

upgrade_existing() {
  local app="$1" new="$2" mode="$3" unit_file="$4" service="$5"
  local run_host="$6" run_port="$7" run_python="$8"
  local old_version="$9" new_version="${10}"
  local owner_uid=""

  owner_uid="$(stat -c '%u' "$app" 2>/dev/null || true)"
  if [ -n "$owner_uid" ] && [ "$owner_uid" != "$(id -u)" ]; then
    die "安装目录 $app 属于 UID $owner_uid，当前用户无法安全升级；请用安装目录所属用户运行（不要加 sudo）"
  fi

  log "检测到已有安装：$app（服务方式：$mode）"
  log "停止服务..."
  if ! stop_service "$mode" "$app" "$service"; then
    die "停止服务失败，未修改任何文件"
  fi

  log "备份运行时数据、旧代码与 unit（服务已停止）..."
  if ! backup_existing "$app" "$unit_file" "$new_version"; then
    log "备份失败，尝试恢复启动旧服务..."
    start_service "$mode" "$app" "$service" "$run_host" "$run_port" "$run_python" >/dev/null 2>&1 || true
    die "备份失败，已取消升级并尝试恢复旧服务"
  fi
  log "备份位置：$BACKUP_PATH"

  log "替换代码（保留配置、数据、unit、nginx 与防火墙）..."
  if ! copy_new_code "$app" "$new"; then
    log "替换代码失败，正在回滚旧代码..."
    stop_service "$mode" "$app" "$service" >/dev/null 2>&1 || true
    if restore_code "$app" "$BACKUP_PATH" && start_service "$mode" "$app" "$service" "$run_host" "$run_port" "$run_python"; then
      die "代码替换失败，已回滚到 v${old_version} 并恢复服务；备份在 $BACKUP_PATH"
    fi
    die "代码替换失败，且自动回滚后启动失败；请立即人工处理。备份在 $BACKUP_PATH"
  fi

  if ! start_service "$mode" "$app" "$service" "$run_host" "$run_port" "$run_python"; then
    log "新版本启动失败，正在回滚旧代码..."
    print_diagnostics "$mode" "$service" "$app"
    stop_service "$mode" "$app" "$service" >/dev/null 2>&1 || true
    if restore_code "$app" "$BACKUP_PATH" && start_service "$mode" "$app" "$service" "$run_host" "$run_port" "$run_python"; then
      die "新版本 v${new_version} 启动失败，已回滚到 v${old_version} 并恢复服务；备份在 $BACKUP_PATH"
    fi
    die "新版本 v${new_version} 启动失败，且自动回滚后仍未能启动；请立即人工处理。备份在 $BACKUP_PATH"
  fi

  log "升级完成：v${old_version} -> v${new_version}"
  case "$mode" in
    systemd|user-systemd)
      log "服务已重启；当前 systemd unit 未改动，监听配置、Environment 与数据均保留"
      ;;
    background)
      log "后台进程已重启；PID 记录在 $app/deepflow-dashboard.pid"
      ;;
  esac
  log "备份位置：$BACKUP_PATH（含明文凭据，请妥善保管并另存异机）"
  log "回滚示例：停服务后 tar -xzf \"$BACKUP_PATH/code.tar.gz\" -C \"$app\" && tar -xzf \"$BACKUP_PATH/runtime-data.tar.gz\" -C \"$app\"，再启动服务"
  log "注意：升级不会修改 nginx / systemd unit / 防火墙配置。"
  return 0
}

main() {
  umask 077

  local base_url="${DF_BASE_URL:-$DEFAULT_BASE_URL}"
  local app_arg="${APP_DIR:-}"
  local port_arg="${PORT:-}"
  local host_arg="${HOST:-}"
  local python_arg="${PYTHON_BIN:-}"
  local service="${SERVICE_NAME:-deepflow-dashboard}"
  local force="${DF_FORCE:-0}"

  while [ "$#" -gt 0 ]; do
    case "$1" in
      -h|--help)
        usage
        return 0
        ;;
      --base-url)
        [ "$#" -ge 2 ] || die "--base-url 需要参数"
        base_url="$2"
        shift 2
        ;;
      --app-dir)
        [ "$#" -ge 2 ] || die "--app-dir 需要参数"
        app_arg="$2"
        shift 2
        ;;
      --service-name)
        [ "$#" -ge 2 ] || die "--service-name 需要参数"
        service="$2"
        shift 2
        ;;
      --port)
        [ "$#" -ge 2 ] || die "--port 需要参数"
        port_arg="$2"
        shift 2
        ;;
      --host)
        [ "$#" -ge 2 ] || die "--host 需要参数"
        host_arg="$2"
        shift 2
        ;;
      --python-bin)
        [ "$#" -ge 2 ] || die "--python-bin 需要参数"
        python_arg="$2"
        shift 2
        ;;
      --force)
        force=1
        shift
        ;;
      *)
        die "未知参数：$1（--help 查看用法）"
        ;;
    esac
  done

  base_url="${base_url%/}"
  case "$base_url" in
    __DF_ONLINE_INSTALL_BASE__|"")
      die "未提供本系统地址：请使用 Web 页面提供的命令，或传 --base-url"
      ;;
    http://*|https://*)
      ;;
    *)
      die "下载地址必须以 http:// 或 https:// 开头：$base_url"
      ;;
  esac
  case "$service" in
    *$'\n'*|*$'\r'*)
      die "SERVICE_NAME 不能包含换行符"
      ;;
  esac
  if ! printf '%s' "$service" | grep -Eq '^[A-Za-z0-9_.@-]+$'; then
    die "SERVICE_NAME 只能包含字母、数字和 ._@-：$service"
  fi
  if [ -n "$port_arg" ]; then
    case "$port_arg" in
      ''|*[!0-9]*) die "PORT 必须是数字：$port_arg" ;;
    esac
    if [ "$port_arg" -lt 1 ] || [ "$port_arg" -gt 65535 ]; then
      die "PORT 必须在 1-65535 之间：$port_arg"
    fi
  fi
  if [ "$(uname -s 2>/dev/null || true)" != "Linux" ]; then
    die "本在线安装脚本仅支持 Linux；Windows 请从页面下载安装器"
  fi
  command -v tar >/dev/null 2>&1 || die "缺少 tar，无法解压安装包"

  local is_root=0
  [ "$(id -u)" -eq 0 ] && is_root=1
  local systemd_pid1=0
  if command -v systemctl >/dev/null 2>&1 && [ "$(ps -p 1 -o comm= 2>/dev/null || true)" = "systemd" ]; then
    systemd_pid1=1
  fi
  if [ "$is_root" -eq 0 ] && [ -z "${XDG_RUNTIME_DIR:-}" ] && [ -d "/run/user/$(id -u)" ]; then
    XDG_RUNTIME_DIR="/run/user/$(id -u)"
    export XDG_RUNTIME_DIR
  fi

  local unit_file=""
  if [ "$is_root" -eq 1 ]; then
    unit_file="/etc/systemd/system/${service}.service"
  else
    unit_file="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/${service}.service"
  fi
  local unit_app=""
  if [ -f "$unit_file" ]; then
    unit_app="$(sed -n 's/^WorkingDirectory=//p' "$unit_file" | head -n 1 | tr -d '\r')"
    case "$unit_app" in
      \"*\")
        unit_app="${unit_app#\"}"
        unit_app="${unit_app%\"}"
        ;;
    esac
  fi

  local app_dir="$app_arg"
  if [ -z "$app_dir" ] && [ -n "$unit_app" ]; then
    app_dir="$unit_app"
  fi
  if [ -z "$app_dir" ]; then
    if [ "$is_root" -eq 1 ]; then
      app_dir="/opt/DeepFlow-dashboard"
    else
      [ -n "${HOME:-}" ] || die "无法确定 HOME，请用 --app-dir 指定安装目录"
      app_dir="$HOME/DeepFlow-dashboard"
    fi
  fi
  case "$app_dir" in
    /*) ;;
    *) app_dir="$(pwd)/$app_dir" ;;
  esac
  app_dir="${app_dir%/}"

  local existing=0
  [ -f "$app_dir/server.py" ] && existing=1
  local mode="none"
  if [ "$existing" -eq 1 ]; then
    local same_unit=0
    if [ -f "$unit_file" ] && [ -n "$unit_app" ]; then
      local unit_real="" app_real=""
      unit_real="$(cd "$unit_app" 2>/dev/null && pwd -P || true)"
      app_real="$(cd "$app_dir" 2>/dev/null && pwd -P || true)"
      if [ -n "$unit_real" ] && [ "$unit_real" = "$app_real" ]; then
        same_unit=1
      fi
    fi
    if [ "$same_unit" -eq 1 ]; then
      if [ "$is_root" -eq 1 ]; then
        if [ "$systemd_pid1" -eq 1 ]; then
          mode="systemd"
        elif [ -f "$app_dir/deepflow-dashboard.pid" ]; then
          mode="background"
        else
          die "检测到 systemd unit 但当前系统没有 systemd，且未找到后台 PID；无法安全自动升级"
        fi
      else
        if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
          mode="user-systemd"
        elif [ -f "$app_dir/deepflow-dashboard.pid" ]; then
          mode="background"
        else
          die "检测到用户级 systemd unit 但 systemd --user 不可用，且未找到后台 PID；无法安全自动升级"
        fi
      fi
    elif [ -f "$app_dir/deepflow-dashboard.pid" ]; then
      mode="background"
    else
      die "检测到已有安装目录 $app_dir，但找不到可管理的 systemd 服务或后台 PID；请先按常规方式启动 / 修复后重试，或显式传入 --app-dir / --service-name"
    fi
  fi

  local run_host="$host_arg" run_port="$port_arg" run_python="$python_arg"
  if [ "$existing" -eq 1 ] && [ "$mode" = "background" ]; then
    local pid_file="$app_dir/deepflow-dashboard.pid" bg_pid=""
    if [ -f "$pid_file" ]; then
      bg_pid="$(cat "$pid_file" 2>/dev/null || true)"
    fi
    if [ -n "$bg_pid" ] && pid_is_server "$bg_pid" "$app_dir"; then
      local env_host="" env_port="" env_python=""
      env_host="$(proc_env "$bg_pid" HOST || true)"
      env_port="$(proc_env "$bg_pid" PORT || true)"
      env_python="$(proc_python "$bg_pid" || true)"
      [ -n "$run_host" ] || run_host="$env_host"
      [ -n "$run_port" ] || run_port="$env_port"
      [ -n "$run_python" ] || run_python="$env_python"
    fi
    if [ -z "$run_host" ] || [ -z "$run_port" ] || [ -z "$run_python" ]; then
      die "已有后台安装 $app_dir，但无法读取当前运行的 HOST / PORT / Python；请先启动旧服务，或传入 HOST / PORT / PYTHON_BIN 后重试"
    fi
    case "$run_port" in
      ''|*[!0-9]*) die "后台安装的 PORT 无法识别：$run_port" ;;
    esac
    if [ ! -x "$run_python" ]; then
      die "后台安装的 Python 解释器不可用：$run_python"
    fi
  fi

  local old_version=""
  if [ "$existing" -eq 1 ]; then
    old_version="$(cat "$app_dir/VERSION" 2>/dev/null || true)"
  fi

  TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/df-online-install.XXXXXX")" || die "无法创建临时目录"
  trap 'rm -rf "$TMP_DIR"' EXIT

  local expected_version="" expected_sha=""
  local landing_json="$TMP_DIR/landing.json"
  if fetch_file "$landing_json" "$base_url/api/landing"; then
    expected_version="$(sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$landing_json" | head -n 1)"
    expected_sha="$(sed -n 's/.*"linux"[[:space:]]*:[[:space:]]*{[^}]*"sha256"[[:space:]]*:[[:space:]]*"\([0-9a-fA-F]\{64\}\)".*/\1/p' "$landing_json" | head -n 1)"
  else
    warn "无法读取版本信息，将直接下载安装包"
  fi

  if [ "$existing" -eq 1 ] && [ -n "$expected_version" ] && [ "$expected_version" = "$old_version" ] && [ "$force" != "1" ]; then
    log "已安装版本 v$old_version 已是当前最新版本，无需升级。"
    return 0
  fi

  local tar_path="$TMP_DIR/deepflow-dashboard.tar.gz"
  log "下载最新 Linux 安装包：$base_url/api/download-package?platform=linux"
  if ! fetch_file "$tar_path" "$base_url/api/download-package?platform=linux"; then
    die "下载安装包失败：$base_url/api/download-package?platform=linux"
  fi
  [ -s "$tar_path" ] || die "下载的安装包为空"

  if [ -n "$expected_sha" ]; then
    local actual_sha=""
    actual_sha="$(sha256_of "$tar_path" 2>/dev/null || true)"
    if [ -n "$actual_sha" ]; then
      if [ "$actual_sha" != "$expected_sha" ]; then
        die "安装包 SHA256 校验失败（下载内容可能损坏或被篡改），已取消安装"
      fi
      log "SHA256 校验通过"
    else
      warn "系统缺少 sha256sum / shasum / openssl，跳过 SHA256 校验"
    fi
  else
    warn "未取得安装包 SHA256，跳过校验"
  fi

  log "解压安装包..."
  tar -xzf "$tar_path" -C "$TMP_DIR" || die "解压安装包失败"
  local new="$TMP_DIR/deepflow-dashboard"
  local need=""
  for need in server.py report_render.py VERSION static/index.html online-install.sh install.sh; do
    [ -e "$new/$need" ] || die "安装包缺少必要文件：$need"
  done
  local new_version=""
  new_version="$(cat "$new/VERSION" 2>/dev/null || true)"
  [ -n "$new_version" ] || new_version="未知"

  if [ "$existing" -eq 1 ] && [ "$new_version" = "$old_version" ] && [ "$force" != "1" ]; then
    log "已安装版本 v$old_version 与最新包一致，无需升级。"
    return 0
  fi

  if [ "$existing" -eq 1 ]; then
    upgrade_existing "$app_dir" "$new" "$mode" "$unit_file" "$service" \
      "$run_host" "$run_port" "$run_python" "$old_version" "$new_version"
  else
    log "未检测到已有安装，执行首次安装（v$new_version）..."
    export APP_DIR="$app_dir"
    export SERVICE_NAME="$service"
    if [ -n "$host_arg" ]; then export HOST="$host_arg"; fi
    if [ -n "$port_arg" ]; then export PORT="$port_arg"; fi
    if [ -n "$python_arg" ]; then export PYTHON_BIN="$python_arg"; fi
    bash "$new/install.sh"
    log "在线安装完成：v$new_version"
  fi
}

main "$@"
