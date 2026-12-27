# DeepFlow Dashboard Windows 安装说明

支持 64 位 Windows Server 2016/2019/2022 与 Windows 10/11。包内自带 Python 与 WinSW，
**不需要**提前安装 Python、Node.js、数据库或 Pillow。

## 1. 交付物

| 文件 | 用途 |
|---|---|
| `DeepFlowDashboard-Setup-<版本>.exe` | 安装器：装到 `Program Files`、注册 Windows 服务、开机自启（推荐） |
| `DeepFlowDashboard-Portable-<版本>.exe` | 单文件便携版：免安装、无需管理员权限，首次运行解压到用户目录，双击即用 |
| `deepflow-dashboard-<版本>-windows.zip` | 便携包：解压后双击 `start.bat` 直接运行，不注册服务 |

每个版本目录同时提供稳定别名（`DeepFlowDashboard-Setup.exe`、`DeepFlowDashboard-Portable.exe`、`deepflow-dashboard-windows.zip`）和 `SHA256SUMS-windows-<版本>.txt`。发布物目前未做 Authenticode 代码签名，从网络下载后 Windows SmartScreen 可能提示未知发布者；请用校验和核对文件完整性。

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
默认保留数据目录，卸载时会询问是否同时删除（默认选中“否”）。如需无人值守安装/卸载：

```powershell
# 管理员 PowerShell；/D= 必须是最后一个参数，路径含空格时整体放在引号内
Start-Process .\DeepFlowDashboard-Setup-0.323.exe -ArgumentList '/S', '/D=D:\Program Files\DeepFlow Dashboard' -Wait
# 静默卸载：默认保留 ProgramData 数据
Start-Process 'D:\Program Files\DeepFlow Dashboard\Uninstall.exe' -ArgumentList '/S' -Wait
# 静默卸载并删除 ProgramData 数据（不可恢复，确认已备份）
Start-Process 'D:\Program Files\DeepFlow Dashboard\Uninstall.exe' -ArgumentList '/S /REMOVEDATA' -Wait
```

静默安装已有安装时沿用 `C:\ProgramData\DeepFlow Dashboard\service.ini` 的端口与监听范围；全新静默安装默认 `127.0.0.1:18573`。
安装前会检查端口：若被其他程序占用，`windows\install.ps1` 以退出码 6 失败且不会停止已有服务或改写 `service.ini`；启动后健康检查必须从 `/api/landing` 读到 DeepFlow Dashboard 与对应版本号，失败时会移除未就绪的新服务注册并保留日志。

### 2.1 桌面图标与托盘助手

- 桌面快捷方式指向 `http://127.0.0.1:<端口>/`，图标来自 `windows\deepflow.ico`；修改端口后快捷方式会同步更新。
- 系统托盘助手在用户登录后运行，右键菜单提供：打开页面、启动服务、停止服务、重启服务、打开数据目录、打开日志目录、退出托盘助手。
- 托盘助手通过安装包内的 `pythonw.exe` 无控制台启动，不会出现 PowerShell / Windows Terminal 黑窗；升级成功时安装器会结束旧的托盘进程，再启动新的托盘助手。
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

1. 双击 `DeepFlowDashboard-Portable-<版本>.exe`，不需要管理员权限，也不注册服务、不写注册表。
2. 首次运行把内置 Python 与程序文件解压到 `%LOCALAPPDATA%\DeepFlowDashboard`（通常几秒），随后由
   `windows\portable_launcher.py` 启动服务；确认本版本 `/api/landing` 健康后才自动打开浏览器
   `http://127.0.0.1:8787/`。可用绝对路径环境变量 `DF_PORTABLE_HOME` 指定其他解压位置（升级/测试时有用）。
3. 数据在 `%LOCALAPPDATA%\DeepFlowDashboard\data`（`settings.json` / `environments.json` / `sessions.json`）。
   缺失配置由启动器原子生成：`settings.json` 含默认排除项 `["kube*", "*dns*"]`，`environments.json` 为空环境；
   已有配置（包括损坏文件）不会被自动覆盖。关闭命令行窗口 / Ctrl+C 即停止服务。
4. **再次双击**：同一解压目录由 Windows 命名互斥量保证只运行一个实例；再次运行或同版本双击会直接打开已有页面，
   不会出现第二个绑定端口失败的命令行窗口。上次被强制结束留下的运行时状态文件会被自动忽略并覆盖。
5. **升级**：建议先关闭旧版命令行窗口，再双击新版 exe。NSIS 用版本标记和核心文件完整性判断是否需要解压：
   核心文件缺失会自修复；升级只覆盖程序文件，`data` 原样保留。若旧版仍在运行，启动器生成的 `portable.port`
   会记录实际端口（包括自定义端口）；新版会识别它、提示先关闭旧窗口并打开现有页面，不会半覆盖正在运行的程序。
6. **端口**：默认 `8787`，环境变量 `PORT` 必须为 1–65535 的数字，`HOST` 不得含空白/控制字符，否则启动器在
   启动进程前给出明确错误并保留窗口（`pause`）。端口被 DeepFlow Dashboard 自己占用→打开已有页面；被其他程序
   占用→明确提示是其他程序并退出，不会误判为已运行。可在 `cmd` 中先 `set PORT=8788` 再运行本 exe，或用
   `DF_OPEN_BROWSER=0` 禁止自动打开浏览器。
7. 便携 exe 会解压到用户目录并写入 `%LOCALAPPDATA%`；zip 与 exe 解压目录都不含可直接双击的
   `*.example` 模板。旧版残留模板会在升级时清除，无需手工处理。

### 3.2 便携包（zip）

1. 解压到任意可写目录，例如 `D:\DeepFlow-dashboard`；支持空格、中文等路径（已做自动验收）。
2. 双击 `start.bat`，窗口保持打开。首次运行由同一启动器原子生成 `data\settings.json` 与 `data\environments.json`，
   健康检查通过后自动打开 `http://127.0.0.1:8787/`。关闭窗口即停止；注册为服务前不需要这个窗口保持运行。
3. 端口、单实例、配置不覆盖、陈旧状态恢复、浏览器开关行为与便携 exe 相同。zip 不向系统目录安装程序、
   不注册服务或写注册表；默认在解压目录 `data\` 写数据，因此目录必须可写。如必须从只读介质运行，请先把
   `DF_DATA_DIR` 设为可写目录（例如 `set DF_DATA_DIR=%LOCALAPPDATA%\DeepFlowDashboard\data`）再启动。
4. 需要开机自启时可在解压目录右键 `install-service.bat` → 以管理员身份运行：默认服务监听 `127.0.0.1:18573`、
   数据仍在解压目录 `data\`。Windows 会以服务方式托管；注册后不要移动/删除解压目录。zip 注册服务同样会
   写入 WinSW 服务配置并授予交互用户启停权限，但不会创建桌面快捷方式或托盘登录项（托盘助手只随 Setup.exe 安装）。
5. 为便携目录注册服务时如需自定义端口/监听范围，可在解压目录用管理员 PowerShell 直接重新运行安装脚本：
   `powershell -ExecutionPolicy Bypass -File .\windows\install.ps1 -Port 19000`；要允许内网访问可加
   `-ListenHost 0.0.0.0 -Firewall`。`install-service.bat` 本身固定使用默认端口 `18573`。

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
