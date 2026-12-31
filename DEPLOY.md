# DeepFlow Dashboard — 服务器部署记录（运维参考）

> 更新：2026-12-31（0.419）。**源码以 Git `main` 与 [`skills/SKILL.md`](skills/SKILL.md) 为准**；本文件只记录当前生产机的部署事实与常用操作。安装、升级、回滚、备份与安全口径以 [`install_README.md`](install_README.md) 第 5、7、8 节与 `skills/SKILL.md` 为准，本文与二者冲突时以二者为准并及时修正本文。
>
> 历史说明：2026-12-21 部署时曾写“后续修改以服务器上的版本为准（本地工作区只是当时的镜像）”，现已不是流程——现在先改 Git 仓库并提交 / 推送，再按 `install_README.md` 第 7 节部署到服务器；不要只改 `/opt/DeepFlow-dashboard` 造成仓库与线上分叉。

## 服务器

- SSH：`ssh root@ls-lh.cn -p 61209`（凭据 / 跳板访问由运维另行提供，不要写进仓库文档）
- 系统：Ubuntu 22.04.5 LTS，Python 3.10.12（`/usr/bin/python3`）
- 部署目录：`/opt/DeepFlow-dashboard`（权限 `0700`）
  - 代码：`server.py`（约 2.5 万行，单文件后端）、`report_render.py`、`static/`、`skills/SKILL.md` 等
  - 配置：`environments.json`（当前 3 个环境：`DeepFlow Demo`（v6）/ `DeepFlow Cloud Sandbox`（v7）/ `DeepFlow Cloud Default`（v7），`active=3c9373a6`）、`settings.json`（当前阈值 `err_ratio = 5.0`）；0.344 起权限应为 `0600`（升级前的实测情况见下）
  - 运行时数据（0.344 起敏感 JSON 写入后及服务启动时收紧为 `0600`；安装目录 `0700` 由安装脚本 / 部署设定）：`sessions.json`、`ops_tools.json`、`probe.json`、`inspections.json`、`usage_stats.json`（0.417 起：首页「当前平台使用统计」）、`upgrade_compare.json`、`clickhouse_capacity.json`、`component_monitor.json`、`agent_packages/`、`install_records/`、`inspection_runs/`、`agent_install_known_hosts`；历史数据 `changes.json` / `change_runs/` 保留
  - 发布包：`dist/deepflow-dashboard.tar.gz`（Linux 最新版）、`dist/DeepFlowDashboard-Setup-<版本>.exe` / `Portable-<版本>.exe` / `deepflow-dashboard-<版本>-windows.zip`（保留最近 3 个版本）与稳定别名、`dist/SHA256SUMS-windows-<版本>.txt`
  - 说明：0.343 及以前 `settings.json` / `environments.json` / `sessions.json` 等实测为 `644`；0.344 部署并重启后应为 `600`（尚未升级时以实际为准），升级验收时用 `stat -c '%a %n'` 核对（见下）。

## 运行

- systemd 服务：`deepflow-dashboard.service`（已 enable，开机自启）
  - 单元文件：`/etc/systemd/system/deepflow-dashboard.service`
  - `WorkingDirectory=/opt/DeepFlow-dashboard`
  - `ExecStart=/usr/bin/python3 /opt/DeepFlow-dashboard/server.py`
  - `Environment=PORT=18573`、`Environment=TZ=Asia/Shanghai`、`Environment=PYTHONUNBUFFERED=1`
  - unit **未显式设置 `HOST`**，`server.py` 默认 `HOST=127.0.0.1`；`install.sh` 自 0.344 起默认也写 `HOST=127.0.0.1`。如升级时用 `install.sh` 重写 unit，须先备份并核对 `Environment=HOST=127.0.0.1` 与自定义项（见 `install_README.md` §7.2）。
  - `Restart=always`，`RestartSec=3`
- 监听：`127.0.0.1:18573`（仅本机；外网访问需 SSH 隧道或反向代理）
  - 隧道：`ssh -L 18573:127.0.0.1:18573 -p 61209 root@ls-lh.cn`
  - 浏览器：`http://127.0.0.1:18573/`
  - 如需反代，示例见 `install_README.md` 第 5 节（`X-Forwarded-Proto: https` 时 Cookie 自动加 `Secure`；安装包上传需放开 `client_max_body_size`）。
  - 在线安装 / 升级命令见 `install_README.md` §2.2：`curl -fsSL http://<本系统地址>/install.sh | sudo bash`（非 root 去掉 `sudo`）。当前生产机经 SSH 隧道访问时，页面生成的命令会填 `127.0.0.1:18573`，给其他节点执行前必须替换为节点可达地址（公网域名或内网 IP），否则那些节点无法下载安装包。只有能访问本系统的 Linux 节点才能使用该命令。
- 安全口径（0.344 起，详见 `install_README.md` §4.1 / §8）：默认登录 `admin`，初始密码见 `install_README.md` §4.1，**首次登录后立即修改**；登录 10 分钟内连续失败达 8 次锁定 5 分钟（第 8 次失败即 429；仅本机反代才信任代理头，优先 `X-Real-IP`）；CSRF 校验（`Origin` / `Sec-Fetch-Site`）；慢请求 / 慢 body 超时 15s、并发上限 64（`DF_MAX_CONNECTIONS`）、JSON 请求体上限 32MB；安全头 `nosniff` / `SAMEORIGIN` / `Referrer-Policy: same-origin`。

## 常用命令

```bash
# 服务与日志
systemctl status deepflow-dashboard --no-pager
systemctl restart deepflow-dashboard
journalctl -u deepflow-dashboard -n 50 --no-pager
journalctl -u deepflow-dashboard -f
ss -ltnp | grep 18573

# 健康检查 / 版本（/api/version 需登录；/api/landing 公开，含版本与安装包信息）
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18573/
curl -s http://127.0.0.1:18573/api/landing | python3 -m json.tool | head -20
curl -s -D - -o /dev/null http://127.0.0.1:18573/ | grep -Ei 'x-content-type-options|x-frame-options|referrer-policy'
cat /opt/DeepFlow-dashboard/VERSION

# 登录后验证接口（用当前管理员密码；curl 不带 Origin / Sec-Fetch-Site，不受 CSRF 影响）
curl -s -c /tmp/df.cookie -H 'Content-Type: application/json' \
     -d '{"username":"admin","password":"<当前密码>"}' http://127.0.0.1:18573/api/login
curl -s -b /tmp/df.cookie http://127.0.0.1:18573/api/version
curl -s -b /tmp/df.cookie http://127.0.0.1:18573/api/envs | head -c 300
rm -f /tmp/df.cookie

# 文件权限（期望目录 700、敏感数据文件 600）
stat -c '%a %n' /opt/DeepFlow-dashboard /opt/DeepFlow-dashboard/settings.json \
     /opt/DeepFlow-dashboard/environments.json /opt/DeepFlow-dashboard/sessions.json \
     /opt/DeepFlow-dashboard/ops_tools.json /opt/DeepFlow-dashboard/probe.json
```

> 旧记录中的匿名 `curl 'http://127.0.0.1:18573/api/overview?minutes=15&env=b6e28087'` 现在会返回 401：当前接口需要登录 Cookie（`b6e28087` 为 Cloud Sandbox 环境 id；接口路径 / 参数以 `skills/SKILL.md` §3 为准）。远程一次 `/api/overview` 约 6–7 秒（首次含 DeepFlow 登录更久），属服务器到 DeepFlow 的网络耗时。

## 修改与发布流程

1. 在 Git 仓库（`main`）修改并验证；`VERSION` +1，按 `skills/SKILL.md` §0 重新打包并同步 `dist/`；提交并 `git push origin main`。
2. 升级生产机：按 `install_README.md` §7.1 先备份运行时数据、旧 tar、systemd unit 与反代配置；停服务；只替换代码文件（推荐，保留现有 unit / 反代）或显式 `HOST=127.0.0.1` 运行 `install.sh` 并核对 unit；启动。
3. 验证：`/api/version`、页面登录、任务 / 记录数据、日志、文件权限与安全头（见上）。
4. 注意：`server.py` 改后必须 restart；改 `static/*` 刷新页面即可（`Cache-Control: no-store`）；只改 `install.sh` / 文档无需重启服务，但需同步发布包。
   - 0.346 起 `install.sh` 支持非 root 免 sudo 安装（默认 `$HOME/DeepFlow-dashboard`；有 `systemd --user` 且已开启 linger 时注册用户级服务，否则后台 PID / 日志运行）。生产机当前仍为 root 系统服务（`/opt/DeepFlow-dashboard`），两种安装不要在同一端口混用；客户现场 sudo 不可用时按 `install_README.md` §2.1 安装。
5. 回滚：保留上一版安装包 / git 版本与升级前数据备份，按 `install_README.md` §7.3 停服务 → 恢复旧代码 / 旧包 → 恢复数据备份 → 启动验证。
