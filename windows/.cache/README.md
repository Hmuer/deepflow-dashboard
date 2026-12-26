# windows/.cache — 第三方构建依赖

本目录随仓库提交，用于离线 / 可重复构建 Windows 安装包。`windows/build_windows.sh` 每次使用前都会校验 SHA256（见脚本里的 `PY_SHA` / `WINSW_SHA`），文件缺失或校验失败时会自动重新下载。

| 文件 | 版本 | 来源 | 许可 |
|---|---|---|---|
| `python-3.12.8-embed-amd64.zip` | 3.12.8 | https://www.python.org/ftp/python/3.12.8/ | PSF License（压缩包内 `LICENSE.txt`） |
| `WinSW-x64.exe` | v2.15.0 | https://github.com/winsw/winsw/releases/tag/v2.15.0 | MIT（见 `WinSW-LICENSE.txt`） |
| `sample-allOptions.xml` | v2.15.0 示例 | WinSW | MIT |
