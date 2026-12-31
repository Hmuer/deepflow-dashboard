# DeepFlow Dashboard 安装说明

DeepFlow 业务健康 / 运营数据 / 运行环境观测平台（单文件 Python 服务 + 静态前端）。

> 本文适用于 Linux 一键安装、运维升级与排障。开发交接、接口与数据口径以 [`skills/SKILL.md`](skills/SKILL.md) 为准；本文与 SKILL 冲突时以 SKILL 为准并请反馈修正本文。

## 1. 环境要求

| 项目 | 要求 |
|---|---|
| 操作系统 | Linux（Debian/Ubuntu/CentOS 等）；root 或普通用户均可安装（非 root 免 sudo，见 §2.1） |
| Python | **3.6+**（只用标准库，**无需 `pip install`**）；推荐 3.10+（3.6 / 3.7 官方已停止安全更新，仅用于兼容已有环境） |
| 进程托管 | systemd（root 注册系统服务；非 root 注册用户级 `systemd --user`，不可用时后台运行，见 §2.1） |
| 磁盘 | 可写安装目录（`settings.json` / `environments.json` / `sessions.json`、安装记录、巡检记录等运行时数据会写入） |
| 出向网络 | ① 能访问客户 DeepFlow API（HTTPS，通常 443）；② 能访问 SMTP 服务器（465/587/25） |
| 入向访问 | **默认只监听 `127.0.0.1:18573`（仅本机）**；内网直接访问需显式 `HOST=0.0.0.0`，并建议只对可信网段放行或使用 nginx 反代 + HTTPS |
| 文件权限 | 安装目录 `APP_DIR` 为 `0700`；运行时敏感数据文件写入后为 `0600`（服务启动时也会把已存在的敏感文件收紧为 `0600`） |

**不需要**：Node.js / npm / Chrome / 数据库 / Redis / cron / Pillow / 中文字体

> 注：`report_render.py` 里还保留着一个旧的 PNG 渲染函数（当前报表走 HTML 邮件正文，不使用它）。
> 如果一定要用 PNG，需要额外 `pip install pillow` 并安装 Noto CJK 字体；正常部署不需要。

## 2. 快速安装

> 没有 sudo / `sudo` 提示「用户 xxx 无权以 root 的身份执行 ...」的普通用户，可直接免 sudo 安装，见 §2.1（默认装到 `~/DeepFlow-dashboard`）。

```bash
tar xzf deepflow-dashboard.tar.gz
cd deepflow-dashboard
sudo bash install.sh
```

默认行为：安装到 `/opt/DeepFlow-dashboard`、监听 `127.0.0.1:18573`、注册并启动 systemd 服务 `deepflow-dashboard`。**默认只允许本机访问**；要直接对内网开放请显式传 `HOST=0.0.0.0` 并阅读第 5、8 节（优先使用 nginx 反代 + HTTPS + 防火墙）。

可选参数（环境变量**必须写在 `sudo` 后面**；`HOST=... sudo bash` 在默认 `env_reset` 的 sudo 下不会传入）：

```bash
# 安装到别的目录 / 端口
sudo APP_DIR=/opt/DeepFlow-dashboard PORT=18573 bash install.sh

# 明确保持仅本机监听（默认即如此；配合 nginx 反代）
sudo HOST=127.0.0.1 PORT=18573 bash install.sh

# 直接暴露到内网（不推荐裸 HTTP 长期使用；请同时配置防火墙，必要时上 HTTPS 反代）
sudo HOST=0.0.0.0 PORT=18573 bash install.sh

# 指定 python 解释器
sudo PYTHON_BIN=/usr/bin/python3.10 bash install.sh
```

> 若 sudo 配置允许保留环境变量，也可写 `HOST=127.0.0.1 PORT=18573 sudo -E bash install.sh`；用 `sudo env HOST=127.0.0.1 PORT=18573 bash install.sh` 同样可靠。

`PYTHON_BIN` 也可以传命令名（如 `python3` / `python3.6`），安装脚本会解析成绝对路径后写入 systemd unit（systemd 要求 `ExecStart` 必须是绝对路径）。

`install.sh` 会：
1. 复制 `server.py`、`report_render.py`、`VERSION`、`static/`（以及包内 `windows/`、文档等）到 `APP_DIR`（已有 `environments.json` / `settings.json` 不会被覆盖，便于升级）
2. 首次安装时从 `*.example` 生成初始配置（已有不覆盖）；把 `APP_DIR` 设为 `0700`、`settings.json` / `environments.json` 设为 `0600`
3. 注册服务并启动：root 写 `/etc/systemd/system/deepflow-dashboard.service` 并 `enable --now`；非 root 写用户级服务或后台启动（见 §2.1）
4. 提示默认登录**账号 `admin`**（初始密码见第 4.1 节 / 本文档，不再在安装输出里打印明文口令），并要求首次登录后立即修改密码；同时提示监听地址与后续配置位置

> 升级时**不要**把 `install.sh` 当成“直接重跑即可”的命令：它会按 `HOST` 默认值重写 systemd unit。请先阅读第 7 节，先备份、停服务、再升级并核对 unit。

安装后检查（root）：

```bash
systemctl status deepflow-dashboard --no-pager
journalctl -u deepflow-dashboard -n 50 --no-pager
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:18573/     # 期望 200（未登录产品介绍页）
cat /opt/DeepFlow-dashboard/VERSION                                  # 版本号
stat -c '%a %n' /opt/DeepFlow-dashboard /opt/DeepFlow-dashboard/settings.json /opt/DeepFlow-dashboard/environments.json  # 期望 700 / 600 / 600
```

### 2.1 非 root 安装（免 sudo）

如果当前用户不在 sudoers 中（`sudo` 提示「用户 xxx 无权以 root 的身份执行 ...」，或 sudo 密码始终无法通过），或者只是不想用 root 运行，可以直接用普通用户安装：

```bash
tar xzf deepflow-dashboard.tar.gz
cd deepflow-dashboard
bash install.sh
```

> **不要加 `sudo`。** 脚本按当前用户自动选择模式；`sudo bash install.sh` 仍是 root 安装，目录 / 服务归 root，普通用户依旧不能直接管理。

- **安装目录**：默认 `$HOME/DeepFlow-dashboard`，可用 `APP_DIR=/path bash install.sh` 指定（必须对当前用户可写）。若就在 `~/DeepFlow-dashboard` 解压并运行，脚本会跳过文件复制、原地安装。
- **端口**：默认仍为 `18573`、监听 `127.0.0.1`。非 root 不能监听 1024 以下端口（脚本会直接报错）；可换端口，如 `PORT=18673 bash install.sh`。若同一台机器已有 root 安装占用 18573，请先停掉系统服务或换端口。
- **服务方式**（自动选择）：
  1. 能连接 `systemd --user` 且当前用户已开启 linger 时，注册用户级服务 `${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/deepflow-dashboard.service`，并 `systemctl --user enable --now`（注销 / 重启后也能常驻）。
  2. 否则（用户级 systemd 不可用，或未开启 linger——此时用户级服务会在注销时停止）自动 `nohup` 后台启动；PID 写 `APP_DIR/deepflow-dashboard.pid`，日志写 `APP_DIR/deepflow-dashboard.log`。后台模式不会随服务器重启自动拉起。
- **开启用户级服务 / 常驻**：systemd 用户级服务默认在注销 / 服务器重启后停止。需要未登录 / 重启后也运行，由有权限的账号执行（通常需要 root）：
  ```bash
  sudo loginctl enable-linger "$USER"
  ```
  然后再重新运行 `bash install.sh`，脚本会自动注册用户级服务。**未开启 linger 时安装脚本会改用后台模式**，避免注销后服务被停止；没有 sudo 时只能保持登录会话，或使用后台模式（重启后需重新启动）。
- **非 root 能做什么**：配置 DeepFlow 环境、查询数据、巡检 / 拨测 / 报表等页面功能都由服务进程完成，不需要 root；但**防火墙放行、nginx 反代、linger、系统级依赖安装**仍需要 root / sudo。监听 `HOST=0.0.0.0` 时请让管理员放行端口。
- **不改系统目录**：非 root 安装不会写 `/etc/systemd/system/`，也不需要 `/opt/DeepFlow-dashboard` 的写权限；所有运行时数据都在 `APP_DIR`。

安装后检查（非 root）：

```bash
# 用户级 systemd 模式
systemctl --user status deepflow-dashboard --no-pager
journalctl --user -u deepflow-dashboard -n 50 --no-pager

# 后台模式（APP_DIR 按实际路径调整）
PID=$(cat "$HOME/DeepFlow-dashboard/deepflow-dashboard.pid")
kill -0 "$PID" && tail -n 50 "$HOME/DeepFlow-dashboard/deepflow-dashboard.log"

curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:18573/   # 期望 200
stat -c '%a %n' "$HOME/DeepFlow-dashboard" "$HOME/DeepFlow-dashboard/settings.json"   # 期望 700 / 600
```

升级 / 备份 / 回滚 / 卸载的非 root 差异见 §7.6。

### 2.2 在线安装 / 升级（Linux，节点可访问本系统）

产品介绍页「部署与下载」和功能首页「下载安装包」菜单会提供并复制一条命令（默认地址取自当前浏览器访问本系统的地址）：

```bash
curl -fsSL http://<本系统地址>/install.sh | sudo bash
```

- 节点需要能访问该地址（有互联网或内网可达均可）；如命令中的地址不是目标节点可达地址，请替换为可达地址。普通用户免 sudo 时用 `curl -fsSL http://<本系统地址>/install.sh | bash`，**不要加 sudo**。
- `GET /install.sh` 是公开的引导脚本接口；安装包与 SHA256 来自同一实例的 `/api/download-package` 与 `/api/landing`。脚本会校验 SHA256（系统缺少 sha256sum / shasum / openssl 时跳过并提示）。
- **首次执行**（未检测到已有安装）调用安装包内的 `install.sh`，遵循 §2 / §2.1 的 root / 非 root 规则与安全默认值。
- **已安装**（能识别到 systemd system / user 服务或后台 PID）时执行自动升级：先停服务 → 备份运行时数据、旧代码与现有 systemd unit → 只替换代码 → 按原方式重启。**不会改写 systemd unit / nginx / 防火墙，不会覆盖 `settings.json`、`environments.json`、`sessions.json` 与运行时记录**。启动失败会自动回滚旧代码并尝试恢复旧服务。
- 相同版本默认跳过；加 `--force`（或 `DF_FORCE=1`）可强制同版本覆盖。可用 `--app-dir`、`--service-name` 指定安装目录 / 服务名；完整参数见 `curl -fsSL http://<本系统地址>/install.sh | bash -s -- --help`。
- 自动备份默认位于 root 的 `/var/backups/deepflow-dashboard/upgrade-<版本>-<时间>/` 或非 root 的 `$HOME/.local/share/deepflow-dashboard/backups/...`，包含 `runtime-data.tar.gz`、`code.tar.gz`、现有 unit 与旧 Linux tar（存在时）；`DF_BACKUP_DIR` 可指定目录。备份含明文凭据与客户数据，请妥善保管并另存异机。
- 升级只适用于能自动识别的安装；找不到可管理的 systemd 服务或后台 PID 时会报错中止，不会盲改文件。手动升级仍按 §7.2。
- 仅支持 Linux；Windows 请下载安装器 / 便携版。

## 3. 包内容

| 文件 | 说明 |
|---|---|
| `server.py` | 后端（标准库：http.server / urllib / ssl / smtplib / email / json / threading ...，单文件约 2.5 万行） |
| `report_render.py` | 报表渲染：`render_operations_html`（HTML 邮件正文）、`render_probe_html`（拨测 HTML 报告）；旧 PNG 函数仅备用 |
| `static/` | 前端：landing（未登录产品介绍页）、index（功能首页）、dashboard（业务健康看板）、business-wall（业务全景状态）、service-wall（服务墙）、operations（运营数据总览）、environment（运行环境总览）、inspection（自动定时巡检）、resource（资源资产清单）、probe（链路主动拨测）、npb-check（流量分发分析）、changes（版本变更比对）、ops-tools 六个独立运维工具页、component-monitor（开源组件监控）、login、style.css、app.js、home-settings.js、help.js、help-content.html、logout.js、logo、loading.gif 等 |
| `environments.json.example` | DeepFlow 环境配置模板（复制为 `environments.json` 使用） |
| `settings.json.example` | 平台配置模板：异常阈值、资源过滤、登录 auth、邮件推送 alert_push、报表推送 report_mail、巡检配置 inspection |
| `CHANGELOG.md` | 版本更新记录（每次发布在顶部追加 `## <版本> (YYYY-MM-DD HH:MM)` 与变更内容，发布时间为本地时间）；帮助手册「版本更新说明」直接读取本文件 |
| `install.sh` | 本地安装包的一键安装脚本（root / 非 root；不用于在线升级） |
| `online-install.sh` | 在线安装 / 升级引导脚本（由公开的 `GET /install.sh` 提供） |
| `install_README.md` | 本文件 |
| `skills/SKILL.md`、`AGENTS.md` | 开发交接与协作说明（运维也可参考其中的安全、接口与踩坑记录） |
| `README.md` / `DEPLOY.md` | 历史正文与当前部署记录（部分历史内容已过时，以本文件与 `skills/SKILL.md` 为准） |

运行时会在 `APP_DIR`（或 `DF_DATA_DIR` 指定的数据目录）自动生成：`sessions.json`（登录会话，7 天有效）、`environments.json`、`settings.json`、`ops_tools.json`、`probe.json`、`inspections.json`、`usage_stats.json`（0.417 起：首页「当前平台使用统计」的模块点击 / 邮件推送 / 巡检与拨测累计计数）、`upgrade_compare.json`、`clickhouse_capacity.json`、`component_monitor.json`、`component_metrics.json`、`agent_packages/`、`install_records/`、`inspection_runs/`、`agent_install_known_hosts` 等（均不随安装包分发）。其中配置与记录类 JSON 文件含凭据 / 客户数据，写入后权限为 `0600`（服务启动时也会收紧已存在文件）；`agent_packages/` 中的安装包文件受 `APP_DIR` / 数据目录权限保护。非 root 的后台启动模式还会在 `APP_DIR` 生成 `deepflow-dashboard.pid` / `deepflow-dashboard.log`。升级前务必备份（见第 7 节）。

## 4. 首次配置

### 4.1 登录

默认账号：**admin / Yunshan@3302**（`settings.json` 的 `auth`；安装脚本不再打印明文口令，请以本文档 / README 为准）。
**首次登录后请立即到 功能首页 → 系统设置 → 登录密码 修改密码。**
（也可以直接改 `settings.json` 的 `auth.password` 后 `systemctl restart deepflow-dashboard`；改密码后其他已登录会话失效。）

登录与接口安全（0.344 起）：
- **登录限速**：同一来源 IP 在 10 分钟窗口内连续失败达到 8 次时（**第 8 次失败即返回 `429`**）锁定 5 分钟，锁定期内登录返回 `429` + `Retry-After`（即使密码正确也返回 429），成功登录后失败计数清零。经 nginx 反代时，只有连接来自本机（`127.0.0.1` / `::1`）才信任代理头：优先取 `X-Real-IP`（nginx 用 `$remote_addr` 覆盖，客户端无法伪造），没有时取 `X-Forwarded-For` 的最后一跳（最靠近反代的地址）；请让反代覆盖而非透传客户端伪造的这两个头。
- **CSRF 防护**：所有 `POST` / `DELETE`（含登录、安装包上传）如带 `Sec-Fetch-Site: cross-site` / `same-site`，或 `Origin` 与当前 `Host` 不一致，返回 `403`「跨站请求被拒绝」。不带 `Origin` / `Sec-Fetch-Site` 的 CLI / API 调用不受影响；浏览器侧与 `SameSite=Lax` 的会话 Cookie 组合防护。第三方系统集成请使用服务端调用（不要从浏览器跨站 POST）。
- **安全响应头**：`X-Content-Type-Options: nosniff`、`X-Frame-Options: SAMEORIGIN`、`Referrer-Policy: same-origin`。
- **Cookie Secure**：经本机反代且携带 `X-Forwarded-Proto: https` 时，登录 / 访客 Cookie 自动加 `Secure`（见第 5 节 nginx 配置）。
- **HTTPS 下**请确保反代传 `X-Forwarded-Proto: https`，否则 Cookie 不带 `Secure`；不要同时用 HTTP 与 HTTPS 混访同一浏览器会话。

### 4.2 接入 DeepFlow（environments.json 或网页「环境管理」）

`APP_DIR/environments.json` 示例：

```json
{
  "envs": [
    {
      "id": "prod",
      "name": "客户生产",
      "scheme": "https",
      "host": "deepflow.example.com",
      "port": "",
      "authType": "password",
      "username": "admin@example.com",
      "password": "换成真实密码",
      "apiKey": "",
      "version": "v7"
    }
  ],
  "active": "prod"
}
```

- `version`: `v7` → V7.x.x（cloud 模式）；`v6` → V6.6.9（demo 模式）
- `authType`: `password`（填 username/password）或 `apikey`（填 apiKey）
- `port` 留空使用默认（https=443 / http=80）
- 也可以登录网页后在 **系统设置 → 环境管理** 里添加 / 编辑 / 测试

### 4.3 邮件推送（首页 → 系统设置 → 邮件推送）

- SMTP 服务器 / 端口 / 加密方式（SSL/TLS=465、STARTTLS=587、无）
- 用户名（通常为完整邮箱地址）、密码（**邮箱授权码 / 客户端专用密码**，不是网页登录密码）
- 发件人邮箱、发件人名称、主题前缀
- 接收人列表（添加 / 编辑 / 删除 / 启用）
- 保存后可点「测试 SMTP」验证

### 4.4 报表推送（运营数据总览 → 右上角「报表推送」）

- 启用 / 环境 / 每周几 + HH:MM / 数据范围（15 分钟…30 天）/ 接收人
- **接收人发送范围**：默认勾选「发送给全部启用的接收人」（`#rptAllRcpts`，`recipient_mode: "all"`）；取消勾选后可逐个勾选接收人（`recipient_mode: "selected"`，保存 `recipient_ids`；后端只保留当前启用且存在的接收人 id）。校验口径：`selected` 且未勾选任何接收人时——**启用报表（启用=是）的保存与「测试发送」都会被前端拦截**（提示「请至少选择一个接收人，或勾选「发送给全部启用的接收人」。」）；**仅关闭报表（启用=否）时允许保存**（方便只关闭报表、不强制选接收人）；后端同样只拒绝“启用且按指定接收人发送、但没有任何有效接收人”的配置（400），关闭状态允许保存空接收人；「测试发送」没有有效接收人时由前端拦截 / 后端返回无收件人错误。
- 旧配置兼容：旧版 `report_mail` 没有 `recipient_mode` 字段时，`recipient_ids` 非空按「指定接收人（selected）」、为空按「全部启用接收人（all）」处理；未传 `recipient_mode` 的旧接口调用保持旧语义。
- 到点由后台线程自动把「运营数据总览」的数据渲染成 **HTML 邮件正文** 发送（无图片附件）
- 可点「测试发送」立即发一封（测试同样校验接收人范围）
- 定时按服务器本地时间：systemd 单元里已设 `TZ=Asia/Shanghai`

### 4.5 运行环境总览

需要环境同时具备 DeepFlow 的 `deepflow_admin` 与 `deepflow_tenant` 数据源/权限：
- 控制器 / 数据节点、Server 告警在 `deepflow_admin`
- 采集器、Agent 告警在 `deepflow_tenant`
- 若某数据源无权限，对应区块为空（页面会显示暂无数据）

### 4.6 0.344 前端行为修正（安装 / 运维相关）

- **无 DeepFlow 环境时仍可上传安装包**：安装页「上传安装包」弹窗（`#installPkgModal`）`z-index:48` 高于空环境引导层（45），空环境下可正常打开上传 / 管理安装包；环境引导层仍会显示并引导配置环境，同时提供「先管理安装包（无需环境）」按钮（`[data-env-guide-install-pkgs]`），点击直接打开安装包弹窗，无需控制台或先建环境；确认框仍在最上层（50）。
- **报表推送接收人**：如 4.4 所述，新增「发送给全部启用的接收人」与逐个勾选两种模式，前后端均校验；`selected` 且无接收人时启用保存 / 测试被拦截、仅关闭报表时保存允许。
- **组件监控**：复制 stdout 在 Clipboard 不可用 / 失败时降级为 `execCommand` 并给出失败提示；切换环境立即清空旧数据，加载失败显示错误 / 空态，切回成功会清除旧错误；配置 / 输出弹窗与轮询逻辑不变。
- **平台使用统计**：查询失败的错误态会同时清空 `searchSummary` / `searchNotes` / `apiMeta` / `userUsageErr`，不残留上一个窗口的数据。页面仍为单页（0.341 的五标签页已在 0.342 回退）。
- **自动定时巡检**：加载失败时在跨标签页可见位置显示错误提示（`#insLoadError`，`role="alert"`），同时清空当前选中记录并禁用「导出报告」；重新加载成功后恢复。

## 5. nginx 反向代理示例（推荐）

默认安装只监听 `127.0.0.1:18573`，推荐用 nginx 反代到内网 / HTTPS：

```nginx
server {
    listen 80;
    server_name df.example.com;
    # 建议 301 到 HTTPS（略）

    # 安装包单包上限 200 MB；若经反代上传安装包，需放开请求体上限（略大于 200 MB）
    client_max_body_size 210m;

    location / {
        proxy_pass http://127.0.0.1:18573;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;   # HTTPS 时让登录 / 访客 Cookie 带 Secure
        # 长窗口查询与安装包上传可能较慢；反代超时需大于服务端处理时间
        proxy_read_timeout 180s;
        proxy_send_timeout 180s;
    }
}
```

注意：
- 保留 Cookie（登录态 `df_session`、访客 `df_visitor`），不要做会剥离 Cookie 的改写；反代需覆盖 `X-Forwarded-For` / `X-Real-IP`（登录限速只有在本机反代时才信任代理头，优先 `X-Real-IP`，否则取 `X-Forwarded-For` 最后一跳；示例中的 `X-Real-IP $remote_addr` 不可省略为透传客户端原值）。
- 建议上 HTTPS 并只在内网开放；自签证书需让浏览器信任，或使用受信任证书。
- 若直接把服务暴露到内网（`HOST=0.0.0.0`），请限制防火墙只放行可信网段到实际 `PORT`，并优先改为 nginx 反代 + HTTPS。
- 修改 unit 的监听地址：在 `/etc/systemd/system/deepflow-dashboard.service` 的 `[Service]` 中**添加 / 修改** `Environment=HOST=...`（旧 unit 可能未显式设置 `HOST`），然后 `systemctl daemon-reload && systemctl restart deepflow-dashboard`；或使用 `sudo HOST=127.0.0.1 PORT=18573 bash install.sh` 重新生成（注意会重写 unit，见第 7 节）。

## 6. 服务管理

```bash
systemctl status deepflow-dashboard
systemctl restart deepflow-dashboard
systemctl stop deepflow-dashboard
journalctl -u deepflow-dashboard -f
```

修改 `settings.json` / `environments.json` 后需重启服务；页面里修改的配置（阈值、邮件、环境、登录密码等）即时生效并落盘。

非 root 安装（见 §2.1）：

```bash
# 用户级 systemd 模式
systemctl --user status deepflow-dashboard
systemctl --user restart deepflow-dashboard
journalctl --user -u deepflow-dashboard -f

# 后台模式：停止后重新运行 install.sh 会先停旧 PID 再启动
kill "$(cat "$HOME/DeepFlow-dashboard/deepflow-dashboard.pid")"
```

## 7. 升级、回滚、备份与卸载

> 0.344 起默认监听 `127.0.0.1`、安装目录 `0700`、敏感数据文件 `0600`。升级前请先备份；**不要**直接在生产环境重跑 `install.sh` 而不停服务、不备份 unit、不核对监听地址。

> 非 root 安装的 `APP_DIR` 默认是 `$HOME/DeepFlow-dashboard`，用户级 unit 在 `${XDG_CONFIG_HOME:-~/.config}/systemd/user/deepflow-dashboard.service`，命令用 `systemctl --user` 且不需要 sudo；完整差异见 §7.6。下面 §7.1–§7.5 以 root 系统服务为例。

### 7.1 升级前备份（必做）

> 使用 §2.2 的在线升级命令时，脚本会自动备份运行时数据、旧代码与现有 systemd unit（不会备份 nginx 配置，因为升级不会修改它），并打印备份路径；手动升级仍需按下表自行备份。

至少备份以下运行时数据与配置（含凭据，备份文件请 `chmod 600` 并妥善保存；建议再复制一份到异机 / 加密存储）：

`settings.json`、`environments.json`、`sessions.json`（可选，备份可保留登录态）、`ops_tools.json`、`probe.json`、`inspections.json`、`usage_stats.json`（0.417 起：首页「当前平台使用统计」计数；不回填历史任务与巡检记录本身）、`upgrade_compare.json`、`clickhouse_capacity.json`、`component_monitor.json`、`component_metrics.json`、`agent_packages/`、`install_records/`、`inspection_runs/`、`agent_install_known_hosts`、`dist/deepflow-dashboard.tar.gz`（旧版 Linux 包，回滚用），以及自定义的 systemd unit 与 nginx 反代配置。旧数据 `changes.json` / `change_runs/` 如仍在使用也一并备份。

以下命令以 root 身份执行（先 `sudo -i`；普通 sudo 用户直接跑 `cd /opt/DeepFlow-dashboard` 会因目录 `0700` 被拒绝）：

```bash
APP_DIR=/opt/DeepFlow-dashboard
BK=/root/df-dashboard-backup-$(date +%Y%m%d-%H%M%S)
sudo mkdir -p "$BK" && sudo chmod 700 "$BK"
cd "$APP_DIR" || exit 1

# 1) 运行时数据与配置（只打包存在的项）
items=(settings.json environments.json sessions.json ops_tools.json probe.json
       inspections.json usage_stats.json upgrade_compare.json clickhouse_capacity.json
       component_monitor.json component_metrics.json
       agent_packages install_records inspection_runs agent_install_known_hosts
       changes.json change_runs)
have=(); for x in "${items[@]}"; do [ -e "$x" ] && have+=("$x"); done
sudo tar czf "$BK/runtime-data.tar.gz" "${have[@]}"

# 2) 旧版安装包（Linux 回滚用；dist 只保留最新 Linux tar，必须在升级前复制）
[ -f "$APP_DIR/dist/deepflow-dashboard.tar.gz" ] && \
  sudo cp -a "$APP_DIR/dist/deepflow-dashboard.tar.gz" "$BK/deepflow-dashboard-old.tar.gz"

# 3) systemd unit 与 nginx 反代配置（按实际路径调整）
sudo cp -a /etc/systemd/system/deepflow-dashboard.service "$BK/" 2>/dev/null || true
sudo cp -a /etc/nginx/conf.d "$BK/nginx-conf.d" 2>/dev/null || true
sudo cp -a /etc/nginx/sites-enabled "$BK/nginx-sites-enabled" 2>/dev/null || true

# 4) 收紧备份权限并核对
sudo chmod -R go-rwx "$BK"
sudo tar tzf "$BK/runtime-data.tar.gz" | head -30
ls -la "$BK"
```

Windows 部署请在升级前备份数据目录 `C:\ProgramData\DeepFlow Dashboard`（含 `settings.json` / `environments.json` / `sessions.json` / 安装记录 / 巡检记录等）与旧版安装器 / 便携包。

### 7.2 升级步骤

> 可访问本系统的 Linux 节点优先使用 §2.2 的在线升级命令：自动备份、只替换代码、保留 unit，并在启动失败时自动回滚。以下为手动升级步骤。

1. **备份**（见 7.1），并保留旧版安装包 / 旧代码（回滚用）。
2. **停服务**：`sudo systemctl stop deepflow-dashboard`（停服务后再替换 `server.py`；运行中直接覆盖文件可能导致新旧代码 / 静态资源不一致）。
3. **解压新包**到临时目录（如 `/tmp/deepflow-dashboard-new`），确认 `VERSION` 与内容：
   ```bash
   sudo rm -rf /tmp/deepflow-dashboard-new
   sudo mkdir -p /tmp/deepflow-dashboard-new
   sudo tar xzf /path/to/deepflow-dashboard.tar.gz -C /tmp/deepflow-dashboard-new
   cat /tmp/deepflow-dashboard-new/deepflow-dashboard/VERSION
   ```
4. **替换代码**（二选一）：
   - **推荐（生产 / 自定义 unit / 反代场景）**：只替换代码文件，保留现有 unit / nginx / 运行时数据：
     ```bash
     NEW=/tmp/deepflow-dashboard-new/deepflow-dashboard
     APP_DIR=/opt/DeepFlow-dashboard
     sudo cp -a "$NEW/server.py" "$NEW/report_render.py" "$NEW/VERSION" "$APP_DIR/"
     sudo cp -a "$NEW/static/." "$APP_DIR/static/"
     # 需要时同步安装脚本 / 文档 / windows（不会动 settings.json / environments.json 等运行时数据）
     sudo cp -a "$NEW/install.sh" "$NEW/install_README.md" "$NEW/README.md" "$APP_DIR/" 2>/dev/null || true
     sudo chmod 700 "$APP_DIR"
     ```
   - **用安装脚本**：先确认已备份 unit；**显式**传 `HOST` / `PORT`，避免按默认值重写监听配置：
     ```bash
     cd /tmp/deepflow-dashboard-new/deepflow-dashboard
     sudo HOST=127.0.0.1 PORT=18573 bash install.sh
     ```
     注意：`install.sh` 会按 `HOST` 默认（0.344 起为 `127.0.0.1`）和脚本内默认值重写 `/etc/systemd/system/deepflow-dashboard.service`，原 unit 里自定义的 `Environment=`（例如 `DF_DATA_DIR`、额外 `HOST` / `PYTHON_BIN`）会丢失；若原 unit 有自定义项，请先备份 unit，装完对照恢复，或改用“只替换代码文件”。**不要直接无参数重跑 `install.sh`**，尤其生产反代场景必须显式 `HOST=127.0.0.1` 并核对 unit，防止监听地址被意外改动。
5. **核对 unit 与反代**：
   ```bash
   systemctl cat deepflow-dashboard
   nginx -t && systemctl reload nginx   # 如使用 nginx，且配置有变更
   ```
   确认 `Environment=HOST=127.0.0.1`（不要被改成 `0.0.0.0`）、`PORT`、`ExecStart` 的 Python 路径 / `APP_DIR` 与升级前一致；nginx 的 `proxy_pass` / `Host` / `X-Forwarded-*` 未被改动。
6. **启动**：
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl start deepflow-dashboard
   sudo systemctl status deepflow-dashboard --no-pager
   ```
7. **验证**（版本、接口、页面、任务 / 记录）：
   ```bash
   APP_DIR=/opt/DeepFlow-dashboard
   cat "$APP_DIR/VERSION"
   # /api/version 需登录；用当前管理员密码登录并带 Cookie（CSRF 不影响不带 Origin 的 CLI 调用）
   curl -s -c /tmp/df.cookie -H 'Content-Type: application/json' \
        -d '{"username":"admin","password":"<当前登录密码>"}' \
        http://127.0.0.1:18573/api/login
   curl -s -b /tmp/df.cookie http://127.0.0.1:18573/api/version
   rm -f /tmp/df.cookie          # 登录 Cookie 含会话令牌，验证后删除
   curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18573/    # 期望 200
   # 数据文件权限应收紧为 0600，目录 0700
   stat -c '%a %n' "$APP_DIR" "$APP_DIR/settings.json" "$APP_DIR/environments.json" \
        "$APP_DIR/ops_tools.json" "$APP_DIR/probe.json" "$APP_DIR/inspections.json" \
        "$APP_DIR/usage_stats.json"
   ```
   浏览器登录后确认：页面可打开、登录密码 / 环境配置仍在、采集器安装记录 / 巡检记录 / 拨测任务 / 版本变更比对记录等历史数据可读；`journalctl -u deepflow-dashboard -n 100 --no-pager` 无异常。若使用 nginx + HTTPS，请确认登录 Cookie 带 `Secure`、从浏览器访问正常。

> 说明：0.344 起服务启动时会把已存在的敏感数据文件收紧为 `0600`（目录权限由安装脚本 / 部署设为 `0700`），升级后首次启动即生效；若发现文件仍是旧权限，请检查是否有其他进程以不同用户改写，或手工 `chmod 600`。

### 7.3 回滚

保留上一版安装包（Linux tar / Windows Setup 或 Portable）或 git 版本；Linux 旧包可从升级前备份的 `deepflow-dashboard-old.tar.gz` 获取，或从 git 对应提交（tag / commit）重新打包（`dist` 目前只保留最新 Linux tar，不保留旧 Linux 包）。

步骤：
1. **停服务**：`sudo systemctl stop deepflow-dashboard`。
2. **恢复旧代码 / 旧包**：解压旧 tar 到临时目录后，按 7.2 第 4 步只替换 `server.py` / `report_render.py` / `VERSION` / `static/`（保留 unit）；或从 git 检出旧提交后复制同样文件。Windows 直接运行旧版 Setup / Portable 安装器（默认保留数据目录）。
3. **恢复升级前数据备份**（若升级后已写入新数据，先另行备份当前数据）：
   ```bash
   sudo tar xzf /root/df-dashboard-backup-<时间>/runtime-data.tar.gz -C /opt/DeepFlow-dashboard
   sudo chown -R root:root /opt/DeepFlow-dashboard
   sudo chmod 700 /opt/DeepFlow-dashboard
   # 敏感文件：服务启动时会自动收紧为 0600；也可立即手工收紧
   sudo find /opt/DeepFlow-dashboard -maxdepth 1 -type f \( -name '*.json' -o -name 'agent_install_known_hosts' \) -exec chmod 600 {} +
   sudo chmod 600 /opt/DeepFlow-dashboard/install_records/*.json /opt/DeepFlow-dashboard/inspection_runs/*.json 2>/dev/null || true
   ```
4. **启动并验证**：`sudo systemctl start deepflow-dashboard`；核对 `VERSION` / 登录后 `/api/version` 回到旧版本、页面 / 接口正常、任务与记录（采集器安装记录、巡检记录、拨测任务等）与备份时刻一致。

### 7.4 定期备份建议

- 建议至少每日（或每次升级 / 变更前）备份运行时数据，并将备份复制到异机或加密存储；`agent_packages/`、`install_records/`、`inspection_runs/` 体积会持续增长，按需保留周期。
- 备份包含明文凭据（SMTP 密码、DeepFlow 账号密码、API Key 等），必须限制访问权限（`0700` 目录 / `0600` 文件），不要随工单 / 聊天群外发。
- 例：用 cron 每日 02:30 执行与 7.1 相同的 tar 命令并把备份目录同步到备份服务器；保留最近 N 份，避免磁盘写满。恢复前先核对备份文件可解压（`tar tzf`）。

### 7.5 卸载

**先备份运行时数据（含 `install_records/` 等客户数据），再删除程序目录**，不要直接 `rm -rf` 丢掉客户配置与历史记录。以下命令以 root 身份执行（先 `sudo -i`）：

```bash
APP_DIR=/opt/DeepFlow-dashboard
BK=/root/df-dashboard-uninstall-$(date +%Y%m%d-%H%M%S)
sudo mkdir -p "$BK" && sudo chmod 700 "$BK"
cd "$APP_DIR" || exit 1
items=(settings.json environments.json sessions.json ops_tools.json probe.json
       inspections.json usage_stats.json upgrade_compare.json clickhouse_capacity.json
       component_monitor.json component_metrics.json
       agent_packages install_records inspection_runs agent_install_known_hosts
       changes.json change_runs)
have=(); for x in "${items[@]}"; do [ -e "$x" ] && have+=("$x"); done
sudo tar czf "$BK/runtime-data.tar.gz" "${have[@]}"
sudo cp -a /etc/systemd/system/deepflow-dashboard.service "$BK/" 2>/dev/null || true
sudo chmod -R go-rwx "$BK"
ls -la "$BK"   # 确认备份完成并已另存

sudo systemctl disable --now deepflow-dashboard
sudo rm -f /etc/systemd/system/deepflow-dashboard.service
sudo systemctl daemon-reload
sudo rm -rf "$APP_DIR"
# 如使用 nginx 反代 / 防火墙规则，请一并手工清理对应 server 配置与端口放行
```

若只是重装 / 升级并希望保留数据，不要执行 `rm -rf`；按 7.2 / 7.3 替换代码并保留 `APP_DIR` 中的运行时数据即可。

### 7.6 非 root 安装的升级 / 回滚 / 卸载

流程与 §7.1–§7.5 相同，差异如下：

- **路径**：`APP_DIR=$HOME/DeepFlow-dashboard`；用户级 unit 为 `~/.config/systemd/user/deepflow-dashboard.service`（若设置了 `XDG_CONFIG_HOME` 则为 `$XDG_CONFIG_HOME/systemd/user/`）。
- **服务命令**：`systemctl --user stop|start|restart|status deepflow-dashboard`、`journalctl --user -u deepflow-dashboard -n 50 --no-pager`；后台模式用 `kill "$(cat "$APP_DIR/deepflow-dashboard.pid")"` 停止。
- **不要加 sudo**：备份 / 升级 / 回滚命令都不要用 sudo，否则文件可能变成 root 所有、普通用户之后无法改写。备份目录放在用户家目录，保持 `0700` 目录 / `0600` 文件。
- **升级**：停服务 → 解压新包 → 只替换代码（推荐），或重新运行 `bash install.sh`（会重写用户级 unit，注意先备份）；启动后验证 `VERSION` / 登录后 `/api/version` / 页面与记录。与 root 安装一样，`install.sh` 的 `enable --now` **不会重启已运行的服务**，替换代码后必须 `systemctl --user restart deepflow-dashboard`；后台模式重新运行脚本会自动停旧 PID 并启动新进程。
- **回滚**：停服务 → 恢复旧代码 / 旧 tar → 恢复升级前数据备份 → 启动验证；数据权限在 `$APP_DIR` 内同样为目录 `0700` / 敏感文件 `0600`。
- **卸载**（先备份数据）：
  ```bash
  APP_DIR="$HOME/DeepFlow-dashboard"
  systemctl --user disable --now deepflow-dashboard 2>/dev/null || true
  rm -f ~/.config/systemd/user/deepflow-dashboard.service
  systemctl --user daemon-reload 2>/dev/null || true
  # 后台模式另需: kill "$(cat "$APP_DIR/deepflow-dashboard.pid")" 2>/dev/null || true
  # 确认已备份后再删除: rm -rf "$APP_DIR"
  ```

## 8. 安全与注意事项

- **默认监听与暴露面**：`install.sh` 默认 `HOST=127.0.0.1`（仅本机）；直接对内网开放必须显式 `sudo HOST=0.0.0.0 PORT=18573 bash install.sh`，并建议 nginx 反代 + HTTPS + 防火墙只放行可信网段。CentOS 7 启用 firewalld 时可执行 `firewall-cmd --permanent --add-port=18573/tcp && firewall-cmd --reload`（端口按实际 `PORT` 调整）；Ubuntu ufw 可用 `ufw allow from <可信网段> to any port 18573 proto tcp`。
- **默认口令与改密**：默认账号 `admin / Yunshan@3302`（见 4.1）；安装脚本不再打印明文口令。首次登录后请立即修改登录密码，并在安全评估 / 交付检查中确认已修改。默认口令写在各文档中，不应在对外暴露且未改密的实例上长期运行。
- **明文凭据与文件权限**：`settings.json` / `environments.json` 中 SMTP 密码、登录密码、DeepFlow 密码 / API Key 是**明文**保存的；0.344 起敏感运行时文件写入后为 `0600`（服务启动时也会收紧已存在文件），`APP_DIR` 为 `0700`。请限制服务器访问，备份文件同样按敏感数据处理。`agent_packages/`、`install_records/`、`inspection_runs/`、`probe.json`、`ops_tools.json`、`usage_stats.json` 等也含客户数据或使用统计，勿外发。
- **HTTP 安全加固（0.344 起）**：
  - 慢请求 / 慢 body 超时 15 秒（读取请求体超时返回 408）；并发连接上限 64，超限返回 `503`（可通过环境变量 `DF_MAX_CONNECTIONS` 调整，下限 8；需在 unit 的 `Environment=` 中设置并重启）。
  - JSON 请求体上限 32 MB，超限返回 `413`「请求体过大」；`Content-Length` 为负数 / 非法时返回 `400`。
  - 除 `/api/login`、`/api/logout` 与安装包原始流上传外，未登录 `POST` 在读取请求体前直接返回 `401`。
  - 登录限速：同一来源 IP 10 分钟内连续失败达到 8 次（第 8 次失败即返回 `429`）→ 锁定 5 分钟，期间返回 `429` + `Retry-After`（成功登录清零，锁定期内密码正确也 429）；仅当连接来自本机时才信任代理头：优先 `X-Real-IP`，否则取 `X-Forwarded-For` 最后一跳（反代场景请让 nginx 用 `$remote_addr` 覆盖这两个头）。
  - CSRF：`POST` / `DELETE`（含登录、上传）若 `Sec-Fetch-Site` 为 `cross-site` / `same-site` 或 `Origin` 与当前 `Host` 不一致 → `403`「跨站请求被拒绝」；不带 `Origin` / `Sec-Fetch-Site` 的 CLI / API 调用不受影响。这是浏览器侧防护 + `SameSite=Lax` 会话 Cookie 的组合。
  - 安全响应头：`X-Content-Type-Options: nosniff`、`X-Frame-Options: SAMEORIGIN`、`Referrer-Policy: same-origin`。
  - 经本机反代且 `X-Forwarded-Proto: https` 时，登录 / 访客 Cookie 加 `Secure`（见第 5 节）。
- **会话**：登录会话保存在 `sessions.json`（7 天有效），多端可同时登录；改登录密码会使其他会话失效。退出登录只移除当前会话。
- **反向代理**：保留 Cookie，覆盖 `X-Forwarded-For` / `X-Real-IP`；HTTPS 终止在 nginx 时传 `X-Forwarded-Proto: https`；安装包上传需放开 `client_max_body_size`（单包上限 200 MB）与足够的 `proxy_read_timeout` / `proxy_send_timeout`。
- **自签证书**：若客户 DeepFlow 使用自签证书，需要把 CA 加到系统信任（`update-ca-certificates`）或使用受信任证书，否则请求会 SSL 校验失败。
- **内网隔离**：若内网不允许外网：请把 SMTP 指向客户内网邮件服务器，DeepFlow 地址也填内网地址。
- **旧 PNG 渲染**：需要 Pillow + Noto CJK 字体（当前 HTML 报表不需要）。
- **升级 / 回滚 / 卸载**：按第 7 节先备份、保留旧包、核对 unit / 反代；不要无准备直接重跑安装脚本或删除数据目录。
- **非 root 安装**：服务以普通用户运行，只能监听 ≥1024 端口，默认装到 `$HOME/DeepFlow-dashboard`；防火墙放行、nginx 反代、`loginctl enable-linger` 仍需 root 或 sudo。用户级 unit 与 root 系统服务互不替代，不要在同一端口混用；后台模式（PID / 日志文件）无自动重启保护。

## 9. Windows 安装包

Windows 交付物不在本 tar 包内，而是单独发布：

- `DeepFlowDashboard-Setup-<版本>.exe`：安装器（内置 Python 3.12.8 与 WinSW，安装为 Windows 服务）
- `DeepFlowDashboard-Portable-<版本>.exe`：单文件便携版（免管理员、免安装，首次解压到用户目录）
- `deepflow-dashboard-<版本>-windows.zip`：便携包（解压后双击 `start.bat` 运行）

Windows 原生由 `windows/build_windows.ps1` 构建，Linux/WSL2 由 `windows/build_windows.sh` 构建（需要
`makensis`，首次会下载并校验 Python embeddable 与 WinSW），产物输出到 `dist/`；Windows 侧说明见
`windows/INSTALL_WINDOWS.md`。便携 exe/zip 共用 `windows/portable_launcher.py` 做端口/配置预检和单实例管理。
安装器默认把配置与数据放在 `C:\ProgramData\DeepFlow Dashboard`，升级与卸载默认保留数据。
Windows 安装器会创建桌面 / 开始菜单快捷方式与登录启动的托盘助手（`windows/tray.ps1`）；
托盘可启停 / 重启服务，首页「系统设置 → 服务管理」可在本机查看状态、重启 / 停止服务并修改监听端口
（仅本机访问、仅 Windows 服务模式；服务停止后页面会断开，需从托盘或服务管理器重新启动）。
服务控制脚本为 `windows/service-control.ps1`，日志在数据目录的 `logs\service-control.log`。

Windows 升级 / 回滚 / 卸载：升级前备份数据目录 `C:\ProgramData\DeepFlow Dashboard`；回滚时运行上一版 Setup / Portable 安装器（默认保留数据）并按需恢复数据备份；卸载时如需保留数据请在卸载向导选择保留（静默卸载默认保留数据，只有 `/S /REMOVEDATA` 或交互确认才删除），**不要直接删除 `ProgramData` 数据目录**。`dist` 中通常保留最近 3 个 Windows 版本的安装包 / 便携包与 `SHA256SUMS-windows-<版本>.txt`，请自备上一版安装包用于回滚。

系统设置中可通过环境变量 `DF_DATA_DIR` 把 `settings.json` / `environments.json` / `sessions.json` 等运行时数据指向代码目录之外；未设置时仍与旧版一致，写在代码目录。Linux 的 `install.sh` 不设置 `DF_DATA_DIR`（数据默认就在 `APP_DIR`）；如自定义 unit 设置了 `DF_DATA_DIR`，升级 / 重装时请保留该环境变量并同步备份对应目录。
