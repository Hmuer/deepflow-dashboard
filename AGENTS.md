# AGENTS.md

接手 DeepFlow Dashboard 的 Agent 请先读：

- **`skills/SKILL.md`** —— 项目全景 / 页面清单 / 后端接口与数据口径 / UI 设计规范 / 代码约定 / 踩过的坑 / 测试与部署流程
- `install_README.md` —— 客户内网安装说明（Linux）
- `windows/INSTALL_WINDOWS.md` —— Windows 安装 / 卸载说明
- `README.md` / `DEPLOY.md` 是早期文档，部分已过时；以 `skills/SKILL.md` 为准

一句话：单文件 Python 标准库后端 + 原生 JS/SVG 静态前端（无构建、无第三方运行依赖）；所有页面需登录（默认 admin / Yunshan@3302）。

## 在开发机（从 GitHub 克隆）开发

- 这是标准源码仓库：改本地文件 → 提交 → 推送即可。`skills/SKILL.md` 里“本地镜像与服务器 `/opt/DeepFlow-dashboard` 双写 / `systemctl restart` / sftp 上传”只适用于生产服务器，不要在个人 PC 上照做。
- **只要有更新就必须推送 GitHub**：每次修改完成后都要 `git commit` 并 `git push origin main`，只留本地或只更新服务器都不算完成；推送后确认 `git status -sb` 没有 ahead / behind。GitHub 仓库不含 `dist/` 安装包，真实配置与运行时数据也不提交（详见 `skills/SKILL.md` §0）。
- 直接运行：`python3 server.py`（默认 `127.0.0.1:8787`；首次运行会生成 `settings.json` / `environments.json`）。
- 构建 Windows 安装包：Windows 原生用 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File windows\build_windows.ps1 -MakeNSIS <makensis.exe 路径>`（PowerShell 5.1+、NSIS 3.x）；Linux/WSL2 仍可用 `bash windows/build_windows.sh`（bash、python3、curl、unzip、makensis）。两套构建共用 NSIS 脚本与 `windows/package_windows_zip.py`，产物写到 `dist/`。仓库已附带 `windows/.cache/` 的 Python embeddable 与 WinSW，脚本每次使用前校验 SHA256，缺失或校验失败时自动下载。Linux 只能验证构建；Windows 服务 / 安装 / 卸载 / 托盘行为必须上 Windows 实测，可先用 `python windows\tests\test_portable_launcher.py`、`python windows\tests\smoke_windows_packages.py`（详见 `windows\INSTALL_WINDOWS.md` 与 `skills\SKILL.md` §10）。
- 绝不提交：`environments.json`、`settings.json`、`sessions.json`、`probe.json`、`inspections.json`、`usage_stats.json`、`changes.json`、`upgrade_compare.json`、`component_monitor.json`、`component_metrics.json`、`change_runs/`、`inspection_runs/`、`dist/`（真实凭据、客户数据、构建产物）；`.gitignore` 已覆盖。新增运行时数据文件时同步更新 `.gitignore`。
- 上线部署：生产机 `/opt/DeepFlow-dashboard` 的 systemd 服务 / 双写流程见 `skills/SKILL.md`。

## 环境同步规则

- **所有涉及按环境保存的改动，必须同时同步到 `environments.json` 中 `id=demo` 的 DeepFlow Demo 环境**（2026-12-28 用户明确要求，后续所有改动有效）。适用于巡检项执行设置 `checkSettings`、SSH / kubeconfig、开源组件监控、ClickHouse 容量采集、探针任务等；纯页面 / 后端代码改动本身对所有环境生效，无需重复写入。同步后切换到 demo 环境验证对应页面 / 接口。

## 版本更新说明（每次发版必做）

- 每次更新版本前，必须在 `CHANGELOG.md` **顶部**追加一条 `## <VERSION> (YYYY-MM-DD HH:MM)`，写实际发版时间（本地时间，精确到分钟），并在下面写清「这个版本更新了什么」。只改 `VERSION` 不写 CHANGELOG 不算完成。
- 帮助手册的「版本更新说明」章节由 `GET /api/help-changelog` 直接读取 `CHANGELOG.md`（按文件修改时间缓存），**不需要也不应该**再复制一份到 `static/help-content.html`。
- `tests/test_help_manual.py` 会校验最新 CHANGELOG 条目的版本等于 `VERSION`、带 `YYYY-MM-DD HH:MM` 发布时间；提交前跑全量测试。历史版本能补的已补在 `CHANGELOG.md`（从 0.180 起及 v1 基线），更早没有逐版本记录的不编造日期，没有分钟级记录的历史条目保持仅日期。
