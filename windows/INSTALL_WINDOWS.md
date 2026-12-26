# DeepFlow Dashboard Windows 安装说明

支持 64 位 Windows Server 2016/2019/2022 与 Windows 10/11。包内自带 Python 与 WinSW，
**不需要**提前安装 Python、Node.js、数据库或 Pillow。

## 1. 交付物

| 文件 | 用途 |
|---|---|
| `DeepFlowDashboard-Setup-<版本>.exe` | 安装器：装到 `Program Files`、注册 Windows 服务、开机自启（推荐） |
| `DeepFlowDashboard-Portable-<版本>.exe` | 单文件便携版：免安装、无需管理员权限，首次运行解压到用户目录，双击即用 |
| `deepflow-dashboard-<版本>-windows.zip` | 便携包：解压后双击 `start.bat` 直接运行，不注册服务 |

## 2. 安装器（Setup.exe）

1. 右键 `DeepFlowDashboard-Setup-<版本>.exe` → 以管理员身份运行。
2. 选择安装目录（默认 `C:\Program Files\DeepFlow Dashboard`）。
3. 设置监听端口（默认 `18573`）。
   - 默认只监听 `127.0.0.1`，本机访问或由 nginx 反向代理。
   - 勾选“允许内网访问”后会监听 `0.0.0.0` 并添加名为 `DeepFlow Dashboard` 的入站防火墙规则。
4. 安装完成后服务 `DeepFlowDashboard` 自动启动，并打开 `http://127.0.0.1:<端口>/`；桌面和开始菜单会创建带 DeepFlow 图标的快捷方式。
5. 安装完成后会尝试启动系统托盘助手；如果当前会话没有出现托盘图标，可从开始菜单运行
   **DeepFlow Dashboard → 启动托盘图标**，或注销后重新登录（登录时会自动启动）。
6. 默认登录：`admin / Yunshan@3302`，首次登录后请在 **系统设置 → 登录密码** 修改。

路径说明：

| 内容 | 位置 |
|---|---|
| 程序代码 | `<安装目录>`（升级时可整体替换） |
| 配置与会话 | `C:\ProgramData\DeepFlow Dashboard`（`settings.json` / `environments.json` / `sessions.json`） |
| 服务日志 | `C:\ProgramData\DeepFlow Dashboard\logs` |
| 服务配置文件 | `C:\ProgramData\DeepFlow Dashboard\service.ini` |

升级：直接运行新版本 Setup.exe，配置和数据保留。卸载：从“应用和功能”或开始菜单卸载，
默认保留数据目录，卸载时会询问是否同时删除。

### 2.1 桌面图标与托盘助手

- 桌面快捷方式指向 `http://127.0.0.1:<端口>/`，图标来自 `windows\deepflow.ico`；修改端口后快捷方式会同步更新。
- 系统托盘助手在用户登录后运行，右键菜单提供：打开页面、启动服务、停止服务、重启服务、打开数据目录、打开日志目录、退出托盘助手。
- 托盘助手本身以普通用户权限运行；服务启停默认免 UAC（安装时给交互登录用户授予了该服务的启停权限），权限不足时会回退为 UAC 提权操作。
- 托盘助手只存在于有桌面会话的 Windows；Windows Server Core 没有托盘区，服务仍可正常运行，请用服务管理器或 PowerShell 启停。
- **安全说明**：为支持托盘免 UAC 启停，安装器授予了交互登录用户 `DeepFlowDashboard` 服务的启动/停止权限；任何能登录这台 Windows 并进入桌面会话的用户都可以启停该服务。若不接受，可在服务属性的安全设置中收紧权限，此时托盘操作会改用 UAC。

### 2.2 页面内服务管理

登录后进入 **功能首页 → 系统设置 → 服务管理**（仅本机 `127.0.0.1` 访问时可见）：

- 查看服务名、运行状态、监听地址与数据目录；
- **重启服务**、**停止服务**；
- 修改监听端口：保存后自动重启并切换到新端口，同时更新桌面/开始菜单快捷方式和防火墙规则；失败会自动回滚旧端口。

注意：

- “停止服务”会立即断开当前页面，之后无法在当前页面重新启动，请用系统托盘图标或 Windows 服务管理器启动。
- 页面管理接口只接受本机请求（经 nginx 等反代带来的远程请求不可用）；不提供远程启停。
- 端口切换、重启和停止都会写入 `C:\ProgramData\DeepFlow Dashboard\logs\service-control.log`。
- 页面通过 WMI 启动独立的服务控制进程，即使 Python 服务进程被停止，重启/换端口操作也会继续完成。

## 3. 便携版（exe / zip）

### 3.1 单文件便携版 exe（推荐免安装）

1. 双击 `DeepFlowDashboard-Portable-<版本>.exe`，不需要管理员权限，也不注册服务。
2. 首次运行会把内置的 Python 与程序文件解压到 `%LOCALAPPDATA%\DeepFlowDashboard`
   （约 40 MB，通常几秒钟；期间不显示安装界面），随后启动服务并自动打开浏览器
   `http://127.0.0.1:8787/`。以后每次双击就是启动。
3. 数据写在 `%LOCALAPPDATA%\DeepFlowDashboard\data`（`settings.json` / `environments.json` /
   `sessions.json`）；首次运行会自动生成默认的 `settings.json`（含默认排除服务）和空的 `environments.json`，
   关闭命令行窗口即停止服务。
4. 升级：先关闭旧命令行窗口，再双击新版 exe；程序文件会覆盖更新，`data` 保留。
5. 端口默认 `8787`（可用环境变量 `PORT` 覆盖）。端口已被监听时不会再启动第二个实例，
   而是直接打开现有页面；如果该端口被别的程序占用，请先关闭它或改 `PORT`。
6. 便携 exe 本质是自解压启动器，首次运行会写入 `%LOCALAPPDATA%`；需要真正零写入、
   可直接拷贝到 U 盘 / 只读场景时请使用 zip 便携包。
7. 便携 exe / zip 包内**不再包含** `settings.json.example` / `environments.json.example`
   模板；不要双击旧版本解压目录里残留的 `.example` 文件（那是配置模板，不是要打开的程序），
   直接删掉旧目录即可。配置请在登录后的 **系统设置** 里修改，或编辑 `data\*.json`。

### 3.2 便携包（zip）

1. 解压到任意可写目录，建议路径不含空格（例如 `D:\DeepFlow-dashboard`）。
2. 双击 `start.bat`，窗口保持打开，浏览器会自动打开 `http://127.0.0.1:8787/`（也可手动访问）。
3. 数据写在 `data\` 子目录（`settings.json` / `environments.json` / `sessions.json`）；
   首次运行自动生成默认的 `settings.json` / 空的 `environments.json`，包内不再带 `.example` 模板。
4. 关闭命令行窗口即停止服务。需要开机自启时：
   - 右键 `install-service.bat` → 以管理员身份运行（默认端口 `18573`，数据在 `data\`）；
   - 或使用 Setup.exe 获得完整安装体验。
   - 关闭命令行窗口前无特别要求；注册服务后服务由 Windows 托管，不依赖这个窗口。
   - 便携包注册服务后不要移动或删除解压目录，否则服务会找不到程序。

如需修改便携包服务的端口，先运行 `uninstall-service.bat`，再用 Setup.exe 安装，或手动编辑
`windows\DeepFlowDashboardService.xml` 中的 `PORT` 环境变量后重新注册服务。

## 4. 首次配置

- 环境接入：登录网页后在 **系统设置 → 环境管理** 添加 DeepFlow 地址与账号，或直接编辑
  `C:\ProgramData\DeepFlow Dashboard\environments.json` 后重启服务。
- 邮件 / 报表推送：首页 **系统设置 → 邮件推送** 配置 SMTP；运营页右上角 **报表推送** 配置接收人与定时。
- Windows 上报表定时按服务器系统本地时区执行，请确认服务器时区设置正确（如中国标准时间）。
- 出向网络需要能访问 DeepFlow API（HTTPS）与 SMTP（465/587/25）；公司代理或自签名证书需导入 Windows 证书存储。

## 5. 常见检查

```powershell
Get-Service DeepFlowDashboard
Start-Service DeepFlowDashboard
Stop-Service DeepFlowDashboard
Restart-Service DeepFlowDashboard
Invoke-WebRequest http://127.0.0.1:18573/ -UseBasicParsing
```

服务日志在 `C:\ProgramData\DeepFlow Dashboard\logs`（`*.out.log` / `*.err.log` / wrapper 日志 / `service-control.log`）。
若端口被占用，服务会启动失败并写入日志；卸载后重新选择端口即可。
