#!/usr/bin/env bash
# 在 Linux 或 WSL2 上构建 Windows 交付物：
#   dist/DeepFlowDashboard-Setup-<VERSION>.exe      NSIS 安装器（内置 Python + WinSW 服务）
#   dist/deepflow-dashboard-<VERSION>-windows.zip   便携包（解压后 start.bat 直接运行）
# 依赖：makensis（sudo apt-get install -y nsis）、curl、unzip、python3。
# windows/.cache 已随仓库提供 Python embeddable 与 WinSW；脚本仍会校验 SHA256，缺失或校验失败时自动下载。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
VERSION="$(tr -d '[:space:]' < "$ROOT/VERSION")"
DIST="$ROOT/dist"
CACHE="$HERE/.cache"

PY_VER="3.12.8"
PY_ZIP="python-${PY_VER}-embed-amd64.zip"
PY_URL="https://www.python.org/ftp/python/${PY_VER}/${PY_ZIP}"
PY_SHA="8d3f33be9eb810f23c102f08475af2854e50484b8e4e06275e937be61ce3d2fb"

WINSW_VER="v2.15.0"
WINSW_URL="https://github.com/winsw/winsw/releases/download/${WINSW_VER}/WinSW-x64.exe"
WINSW_SHA="224bc2a25e9a7897cd465fa77e1e042d8fe317e48ab45c6f8ae1f15452f8f99a"

if ! command -v makensis >/dev/null 2>&1; then
  echo "缺少 makensis，请先安装：sudo apt-get install -y nsis" >&2
  exit 1
fi
if ! command -v unzip >/dev/null 2>&1; then
  echo "缺少 unzip，请先安装：sudo apt-get install -y unzip" >&2
  exit 1
fi

mkdir -p "$DIST" "$CACHE"

fetch() {
  local url="$1" out="$2" sha="$3"
  if [ ! -f "$out" ] || ! echo "${sha}  ${out}" | sha256sum -c --status; then
    echo "下载 $url"
    curl -fsSL --retry 3 -o "$out.part" "$url"
    echo "${sha}  ${out}.part" | sha256sum -c --status || { echo "SHA256 校验失败: $out" >&2; rm -f "$out.part"; exit 1; }
    mv "$out.part" "$out"
  fi
}

fetch "$PY_URL" "$CACHE/$PY_ZIP" "$PY_SHA"
fetch "$WINSW_URL" "$CACHE/WinSW-x64.exe" "$WINSW_SHA"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
APP="$WORK/deepflow-dashboard-${VERSION}-windows"
mkdir -p "$APP/windows" "$APP/python"

cp "$ROOT/server.py" "$ROOT/report_render.py" "$ROOT/VERSION" "$APP/"
cp "$ROOT/settings.json.example" "$ROOT/environments.json.example" "$APP/"
cp -a "$ROOT/static" "$APP/static"
for doc in README.md DEPLOY.md export-monitoring.md AGENTS.md; do
  [ -f "$ROOT/$doc" ] && cp "$ROOT/$doc" "$APP/"
done

unzip -q "$CACHE/$PY_ZIP" -d "$APP/python"
PTH="$(find "$APP/python" -maxdepth 1 -name 'python*._pth' | head -1)"
if [ -z "$PTH" ]; then
  echo "找不到 embeddable Python 的 ._pth 文件" >&2
  exit 1
fi
if ! grep -qx '\.\.' "$PTH"; then
  printf '\n..\n' >> "$PTH"
fi
if ! grep -q '^import site' "$PTH"; then
  sed -i 's/^#\s*import site/import site/' "$PTH"
fi

cp "$HERE/install.ps1" "$HERE/uninstall.ps1" "$HERE/tray.ps1" "$HERE/service-control.ps1" \
   "$HERE/INSTALL_WINDOWS.md" "$HERE/deepflow.ico" "$APP/windows/"
cp "$HERE/start.bat" "$HERE/install-service.bat" "$HERE/uninstall-service.bat" "$APP/"
cp "$CACHE/WinSW-x64.exe" "$APP/windows/DeepFlowDashboardService.exe"

EXE_NAME="DeepFlowDashboard-Setup-${VERSION}.exe"
makensis -V2 \
  "-DVERSION=${VERSION}" \
  "-DVERSION4=${VERSION}.0.0" \
  "-DOUTFILE=$DIST/$EXE_NAME" \
  "-DAPP_SRC=$APP" \
  "-DICON_FILE=$HERE/deepflow.ico" \
  "$HERE/DeepFlowDashboard.nsi"
cp "$DIST/$EXE_NAME" "$DIST/DeepFlowDashboard-Setup.exe"

PORTABLE_NAME="DeepFlowDashboard-Portable-${VERSION}.exe"
makensis -V2 \
  "-DVERSION=${VERSION}" \
  "-DVERSION4=${VERSION}.0.0" \
  "-DOUTFILE=$DIST/$PORTABLE_NAME" \
  "-DAPP_SRC=$APP" \
  "-DICON_FILE=$HERE/deepflow.ico" \
  "$HERE/DeepFlowDashboardPortable.nsi"
cp "$DIST/$PORTABLE_NAME" "$DIST/DeepFlowDashboard-Portable.exe"

# 安装器（install.ps1）需要 *.example 模板来初始化 ProgramData；
# 便携 exe 已在构建时把模板嵌进启动器并从解压目录排除，只落到 data\*.json；
# 便携 zip 不带模板，start.bat 直接生成默认 data\*.json（空环境），
# 避免用户误双击 *.example 触发 Windows「打开方式」弹窗。
rm -f "$APP/settings.json.example" "$APP/environments.json.example"

ZIP_NAME="deepflow-dashboard-${VERSION}-windows.zip"
python3 - "$APP" "$DIST/$ZIP_NAME" <<'PY'
import os, sys, zipfile
src, out = sys.argv[1], sys.argv[2]
base = os.path.basename(src)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for root, dirs, files in os.walk(src):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(root, name)
            arc = os.path.join(base, os.path.relpath(path, src)).replace(os.sep, "/")
            z.write(path, arc)
PY
cp "$DIST/$ZIP_NAME" "$DIST/deepflow-dashboard-windows.zip"

(
  cd "$DIST"
  sha256sum "$EXE_NAME" "$PORTABLE_NAME" "$ZIP_NAME" > "SHA256SUMS-windows-${VERSION}.txt"
)

echo
echo "构建完成（版本 $VERSION）："
echo "  $DIST/$EXE_NAME"
echo "  $DIST/$PORTABLE_NAME"
echo "  $DIST/deepflow-dashboard-${VERSION}-windows.zip"
echo "  $DIST/SHA256SUMS-windows-${VERSION}.txt"
