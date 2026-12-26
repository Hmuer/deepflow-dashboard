# DeepFlow Dashboard 安装说明

DeepFlow 业务健康 / 运营数据 / 运行环境观测平台（单文件 Python 服务 + 静态前端）。

## 1. 环境要求

| 项目 | 要求 |
|---|---|
| 操作系统 | Linux（Debian/Ubuntu/CentOS 等），root 或 sudo |
| Python | **3.6+**（只用标准库，**无需 `pip install`**）；推荐 3.10+（3.6 / 3.7 官方已停止安全更新，仅用于兼容已有环境） |
| 进程托管 | systemd（推荐，安装脚本会自动注册服务） |
| 磁盘 | 可写安装目录（`settings.json` / `environments.json` / `sessions.json` 会写入） |
| 出向网络 | ① 能访问客户 DeepFlow API（HTTPS，通常 443）；② 能访问 SMTP 服务器（465/587/25） |
| 入向访问 | 服务默认监听 `0.0.0.0:18573`（安装脚本默认 `HOST=0.0.0.0`，内网可直接访问）；如需仅监听本机或走 nginx 反代，安装时设置 `HOST=127.0.0.1` |

**不需要**：Node.js / npm / Chrome / 数据库 / Redis / cron / Pillow / 中文字体

> 注：`report_render.py` 里还保留着一个旧的 PNG 渲染函数（当前报表走 HTML 邮件正文，不使用它）。
> 如果一定要用 PNG，需要额外 `pip install pillow` 并安装 Noto CJK 字体；正常部署不需要。

## 2. 快速安装

```bash
tar xzf deepflow-dashboard.tar.gz
cd deepflow-dashboard
sudo bash install.sh
```

可选参数（环境变量）：

```bash
# 安装到别的目录 / 端口
sudo APP_DIR=/opt/DeepFlow-dashboard PORT=18573 bash install.sh

# 安装默认监听 0.0.0.0；仅监听本机（配合 nginx 反代）时
sudo HOST=127.0.0.1 PORT=18573 bash install.sh

# 指定 python 解释器
sudo PYTHON_BIN=/usr/bin/python3.10 bash install.sh
```

`PYTHON_BIN` 也可以传命令名（如 `python3` / `python3.6`），安装脚本会解析成绝对路径后写入 systemd unit（systemd 要求 `ExecStart` 必须是绝对路径）。

`install.sh` 会：
1. 复制 `server.py`、`report_render.py`、`static/` 到 `APP_DIR`（已有 `environments.json` / `settings.json` 不会覆盖，方便升级）
2. 首次安装时从 `*.example` 生成初始配置
3. 写 `/etc/systemd/system/deepflow-dashboard.service` 并 `enable --now`
4. 提示默认登录账号与后续配置位置

安装后检查：

```bash
systemctl status deepflow-dashboard --no-pager
journalctl -u deepflow-dashboard -n 50 --no-pager
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:18573/     # 期望 200（未登录产品介绍页）
```

## 3. 包内容

| 文件 | 说明 |
|---|---|
| `server.py` | 后端（标准库：http.server / urllib / ssl / smtplib / email / json / threading ...） |
| `report_render.py` | 报表渲染：`render_operations_html`（HTML 邮件正文）；旧 PNG 函数仅备用 |
| `static/` | 前端：landing（未登录产品介绍页）、index（功能首页）、dashboard（业务健康总览）、operations（运营数据总览）、environment（运行环境总览）、login、style.css、app.js、home-settings.js、help.js、help-content.html、logout.js、logo、loading.gif |
| `environments.json.example` | DeepFlow 环境配置模板（复制为 `environments.json` 使用） |
| `settings.json.example` | 平台配置模板：异常阈值、资源过滤、登录 auth、邮件推送 alert_push、报表推送 report_mail |
| `install.sh` | 一键安装脚本 |
| `install_README.md` | 本文件 |
| `README.md` / `DEPLOY.md` | 原项目文档（可能较旧，以本文件为准） |

运行时会在 `APP_DIR` 自动生成：`sessions.json`（登录会话，7 天有效）、`environments.json`、`settings.json`。

## 4. 首次配置

### 4.1 登录

默认账号：**admin / Yunshan@3302**（`settings.json` 的 `auth`）。
首次登录后请到 **功能首页 → 系统设置 → 登录密码** 修改密码。
（也可以直接改 `settings.json` 的 `auth.password` 后 `systemctl restart deepflow-dashboard`。）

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

- 启用 / 环境 / 每周几 + HH:MM / 数据范围（15 分钟…30 天）/ 接收人勾选
- 到点由后台线程自动把「运营数据总览」的数据渲染成 **HTML 邮件正文** 发送（无图片附件）
- 可点「测试发送」立即发一封
- 定时按服务器本地时间：systemd 单元里已设 `TZ=Asia/Shanghai`

### 4.5 运行环境总览

需要环境同时具备 DeepFlow 的 `deepflow_admin` 与 `deepflow_tenant` 数据源/权限：
- 控制器 / 数据节点、Server 告警在 `deepflow_admin`
- 采集器、Agent 告警在 `deepflow_tenant`
- 若某数据源无权限，对应区块为空（页面会显示暂无数据）

## 5. nginx 反向代理示例（推荐）

```nginx
server {
    listen 80;
    server_name df.example.com;
    location / {
        proxy_pass http://127.0.0.1:18573;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

注意保留 Cookie（登录态 `df_session`），不要做会剥离 Cookie 的改写。建议上 HTTPS 并只在内网开放。

安装脚本默认已使用 `HOST=0.0.0.0`，不需要额外参数即可内网访问。如需只监听本机并配合 nginx，重新执行 `sudo HOST=127.0.0.1 PORT=18573 bash install.sh`，或把 `/etc/systemd/system/deepflow-dashboard.service` 里的 `Environment=HOST=127.0.0.1` 后执行 `systemctl daemon-reload && systemctl restart deepflow-dashboard`。

## 6. 服务管理

```bash
systemctl status deepflow-dashboard
systemctl restart deepflow-dashboard
systemctl stop deepflow-dashboard
journalctl -u deepflow-dashboard -f
```

修改 `settings.json` / `environments.json` 后需重启服务；页面里修改的配置（阈值、邮件、环境、登录密码等）即时生效并落盘。

## 7. 升级与卸载

升级：解压新包，`sudo bash install.sh` 即可（不会覆盖已有 `environments.json` / `settings.json`）；建议先备份这两个文件。

卸载：

```bash
systemctl disable --now deepflow-dashboard
rm -f /etc/systemd/system/deepflow-dashboard.service
systemctl daemon-reload
rm -rf /opt/DeepFlow-dashboard
```

## 8. 注意事项

- `settings.json` / `environments.json` 中 SMTP 密码、登录密码、DeepFlow 密码是**明文**保存的（文件权限已设 600），请限制服务器访问
- 安装默认监听 `0.0.0.0:18573`，内网任何能访问该端口的主机都能打开登录页；请尽快修改默认登录密码，并只对可信网段放行。CentOS 7 启用 firewalld 时可执行 `firewall-cmd --permanent --add-port=18573/tcp && firewall-cmd --reload`（端口按实际 `PORT` 调整）
- 若客户 DeepFlow 使用自签证书，需要把 CA 加到系统信任（`update-ca-certificates`）或使用受信任证书，否则请求会 SSL 校验失败
- 登录会话保存在 `sessions.json`（7 天有效），多端可同时登录；改登录密码会使其他会话失效
- 内网若不允许外网：请把 SMTP 指向客户内网邮件服务器，DeepFlow 地址也填内网地址
- 旧 PNG 渲染需要 Pillow + Noto CJK 字体（当前 HTML 报表不需要）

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

系统设置中可通过环境变量 `DF_DATA_DIR` 把 `settings.json` / `environments.json` /
`sessions.json` 指向代码目录之外；未设置时仍与旧版一致，写在代码目录。
