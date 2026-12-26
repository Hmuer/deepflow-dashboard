#requires -Version 3.0
<#
DeepFlow Dashboard —— 安装为 Windows 服务（WinSW）。
用法（管理员 PowerShell / 右键以管理员身份运行）：
  powershell -NoProfile -ExecutionPolicy Bypass -File windows\install.ps1
可选参数：
  -InstallDir <目录>   默认：脚本上级目录
  -DataDir <目录>      默认：<InstallDir>\data
  -Port <端口>         默认：18573
  -ListenHost <地址>   默认：127.0.0.1；填 0.0.0.0 表示允许内网访问
  -Firewall            监听 0.0.0.0 时添加到站防火墙规则
#>
[CmdletBinding()]
param(
  [string]$InstallDir = "",
  [string]$DataDir = "",
  [int]$Port = 18573,
  [string]$ListenHost = "127.0.0.1",
  [switch]$Firewall
)

$ErrorActionPreference = "Stop"
$ServiceId = "DeepFlowDashboard"

function Write-Step([string]$Message) {
  Write-Host "[DeepFlow] $Message"
}

function Invoke-Wrapper([string]$Action) {
  try {
    $p = Start-Process -FilePath $script:svcExe -ArgumentList $Action -Wait -PassThru -ErrorAction Stop
    return $p.ExitCode
  } catch {
    return -1
  }
}

function Esc([string]$s) {
  return [System.Security.SecurityElement]::Escape($s)
}

function Enable-InteractiveServiceControl {
  # 允许交互登录用户启停本服务（托盘助手可免 UAC 操作）；失败时托盘会自动回退到 UAC。
  try {
    $raw = ((& sc.exe sdshow $ServiceId 2>$null) -join '').Trim()
    if (-not $raw) { return }
    $m = [regex]::Match($raw, 'D:[A-Z]*')
    if (-not $m.Success) { return }
    if ($raw -match '\(A;;[^)]*RPWP[^)]*;;;IU\)') { return }
    $sddl = $m.Value + '(A;;LCRPWP;;;IU)' + $raw.Substring($m.Index + $m.Length)
    & sc.exe sdset $ServiceId $sddl | Out-Null
    if ($LASTEXITCODE -ne 0) {
      Write-Host "警告：未能授予交互用户启停服务权限（托盘助手仍可通过 UAC 操作）。" -ForegroundColor Yellow
    }
  } catch {
    Write-Host "警告：设置服务启停权限失败（托盘助手仍可通过 UAC 操作）。" -ForegroundColor Yellow
  }
}

function Update-UrlShortcut([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path)) { return }
  $icon = Join-Path $InstallDir "windows\deepflow.ico"
  $content = "[InternetShortcut]`r`nURL=http://127.0.0.1:$Port/`r`nIconFile=$icon`r`nIconIndex=0`r`n"
  try { [IO.File]::WriteAllText($Path, $content, [Text.Encoding]::Default) } catch {}
}

function Stop-RunningTray {
  # 升级时结束旧的托盘助手，避免旧的控制台窗口常驻并让新快捷方式被互斥量挡住。
  try {
    $oldTrays = @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
      Where-Object { $_.CommandLine -like '*windows\tray.ps1*' })
    foreach ($old in $oldTrays) {
      Stop-Process -Id $old.ProcessId -Force -ErrorAction SilentlyContinue
    }
    if ($oldTrays.Count -gt 0) { Start-Sleep -Milliseconds 500 }
  } catch {}
}

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) -and -not $identity.IsSystem) {
  Write-Host "需要管理员权限：请右键“以管理员身份运行”。" -ForegroundColor Red
  exit 1
}

if (-not $InstallDir) { $InstallDir = Split-Path -Parent $PSScriptRoot }
$InstallDir = [IO.Path]::GetFullPath($InstallDir)
if (-not $DataDir) { $DataDir = Join-Path $InstallDir "data" }
$DataDir = [IO.Path]::GetFullPath($DataDir)

$pythonExe = Join-Path $InstallDir "python\python.exe"
$serverPy = Join-Path $InstallDir "server.py"
$svcExe = Join-Path $InstallDir "windows\DeepFlowDashboardService.exe"
$svcXml = Join-Path $InstallDir "windows\DeepFlowDashboardService.xml"
$logsDir = Join-Path $DataDir "logs"
$script:svcExe = $svcExe
$existing = Get-Service -Name $ServiceId -ErrorAction SilentlyContinue

if ($Port -lt 1 -or $Port -gt 65535) {
  Write-Host "端口无效：$Port（应为 1-65535）" -ForegroundColor Red
  exit 1
}
if ($ListenHost -ne "127.0.0.1" -and $ListenHost -ne "0.0.0.0") {
  Write-Host "监听地址只支持 127.0.0.1 或 0.0.0.0，当前：$ListenHost" -ForegroundColor Red
  exit 1
}
if (-not (Test-Path -LiteralPath $pythonExe)) {
  Write-Host "找不到内置 Python：$pythonExe" -ForegroundColor Red
  exit 1
}
if (-not (Test-Path -LiteralPath $serverPy)) {
  Write-Host "找不到 server.py：$serverPy" -ForegroundColor Red
  exit 1
}
if (-not (Test-Path -LiteralPath $svcExe)) {
  Write-Host "找不到服务包装器：$svcExe" -ForegroundColor Red
  exit 1
}

# 先检查目标端口是否被其他程序占用。已有 DeepFlowDashboard 服务自己的内置 Python
# 占用该端口属于正常升级；其他监听者一律在改动服务注册前拒绝，避免装出一个永远
# 起不来的服务（Get-NetTCPConnection 不可用时跳过，后面的健康检查仍会兜底）。
if ($Port -ne 0) {
  try {
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
    if ($listeners.Count -gt 0) {
      $ownedByUs = $false
      $owners = @()
      foreach ($listener in $listeners) {
        $ownerPid = [int]$listener.OwningProcess
        $owners += [string]$ownerPid
        if ($existing) {
          try {
            $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$ownerPid" -ErrorAction Stop
            if ($proc.ExecutablePath -and ([IO.Path]::GetFullPath([string]$proc.ExecutablePath) -ieq $pythonExe)) {
              $ownedByUs = $true
            }
          } catch {}
        }
      }
      if (-not $ownedByUs) {
        Write-Host "端口 $Port 已被其他程序占用（PID: $($owners -join ', ')）。请关闭占用端口的程序，或改用其他端口后重试。" -ForegroundColor Red
        exit 6
      }
    }
  } catch {}
}

New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
New-Item -ItemType Directory -Force -Path $logsDir | Out-Null

foreach ($name in @("settings.json", "environments.json")) {
  $dst = Join-Path $DataDir $name
  $src = Join-Path $InstallDir ($name + ".example")
  if (Test-Path -LiteralPath $dst) { continue }
  if (Test-Path -LiteralPath $src) {
    Copy-Item -LiteralPath $src -Destination $dst
  } else {
    # 便携 zip/exe 不再带 *.example 模板；没有模板时写最小默认值（空环境）
    $default = if ($name -eq "environments.json") { '{"envs": [], "active": null}' } else { '{"exclude_services": ["kube*", "*dns*"]}' }
    [IO.File]::WriteAllText($dst, $default, (New-Object System.Text.UTF8Encoding($false)))
  }
  Write-Step "已生成数据文件：$dst"
}

$iniPath = Join-Path $DataDir "service.ini"
$iniLines = @(
  "[service]",
  "port=$Port",
  "host=$ListenHost",
  "data=$DataDir"
)
[IO.File]::WriteAllLines($iniPath, $iniLines, (New-Object System.Text.UTF8Encoding($false)))

$xml = @"
<service>
  <id>$ServiceId</id>
  <name>DeepFlow Dashboard</name>
  <description>DeepFlow business health and operations dashboard</description>
  <executable>$(Esc $pythonExe)</executable>
  <arguments>&quot;$(Esc $serverPy)&quot;</arguments>
  <workingdirectory>$(Esc $InstallDir)</workingdirectory>
  <startmode>Automatic</startmode>
  <stoptimeout>15 sec</stoptimeout>
  <env name="PORT" value="$Port"/>
  <env name="HOST" value="$(Esc $ListenHost)"/>
  <env name="DF_DATA_DIR" value="$(Esc $DataDir)"/>
  <env name="DF_SERVICE_NAME" value="$ServiceId"/>
  <env name="PYTHONUTF8" value="1"/>
  <env name="PYTHONDONTWRITEBYTECODE" value="1"/>
  <env name="PYTHONUNBUFFERED" value="1"/>
  <onfailure action="restart" delay="10 sec"/>
  <logpath>$(Esc $logsDir)</logpath>
  <log mode="roll-by-size">
    <sizeThreshold>10240</sizeThreshold>
    <keepFiles>5</keepFiles>
  </log>
</service>
"@
[IO.File]::WriteAllText($svcXml, $xml, (New-Object System.Text.UTF8Encoding($false)))

# 写入新配置后再停掉并卸掉旧服务注册（升级时保留 DataDir 内数据）
if ($existing) {
  Write-Step "停止并移除已有服务 ..."
  $null = Invoke-Wrapper "stop"
  Start-Sleep -Seconds 2
  $null = Invoke-Wrapper "uninstall"
  for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Milliseconds 500
    if (-not (Get-Service -Name $ServiceId -ErrorAction SilentlyContinue)) { break }
  }
  if (Get-Service -Name $ServiceId -ErrorAction SilentlyContinue) {
    & sc.exe stop $ServiceId | Out-Null
    Start-Sleep -Seconds 1
    & sc.exe delete $ServiceId | Out-Null
    Start-Sleep -Seconds 1
  }
}
if (Get-Service -Name $ServiceId -ErrorAction SilentlyContinue) {
  Write-Host "无法移除已有服务 $ServiceId（可能仍在停止或被服务管理器标记为待删除）。请稍后重试或重启系统。" -ForegroundColor Red
  exit 7
}

Write-Step "安装 Windows 服务 $ServiceId ..."
$rc = Invoke-Wrapper "install"
if ($rc -ne 0) {
  Write-Host "服务安装失败（WinSW 退出码 $rc）。请确认以管理员身份运行，且系统为 64 位 Windows Server 2016+。" -ForegroundColor Red
  exit 2
}
Enable-InteractiveServiceControl
$rc = Invoke-Wrapper "start"
if ($rc -ne 0) {
  Write-Host "服务已安装但启动失败（WinSW 退出码 $rc）。日志目录：$logsDir" -ForegroundColor Red
  exit 3
}

# 防火墙规则归本程序维护：每次先删同名规则，再按需添加
& netsh advfirewall firewall delete rule name="DeepFlow Dashboard" | Out-Null
if ($Firewall -or $ListenHost -eq "0.0.0.0") {
  & netsh advfirewall firewall add rule name="DeepFlow Dashboard" dir=in action=allow protocol=TCP localport=$Port profile=any | Out-Null
  if ($LASTEXITCODE -ne 0) {
    Write-Host "警告：防火墙规则添加失败（服务本身已启动）。" -ForegroundColor Yellow
  } else {
    Write-Step "已添加防火墙规则：TCP $Port"
  }
}

$ok = $false
$expectedVersion = ""
try { $expectedVersion = [IO.File]::ReadAllText((Join-Path $InstallDir "VERSION")).Trim() } catch {}
for ($i = 0; $i -lt 30; $i++) {
  Start-Sleep -Milliseconds 500
  try {
    $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/landing" -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
    if ($resp.StatusCode -eq 200) {
      $landing = $resp.Content | ConvertFrom-Json
      if ($landing.app -eq "DeepFlow Dashboard" -and (-not $expectedVersion -or [string]$landing.version -eq $expectedVersion)) {
        $ok = $true
        break
      }
    }
  } catch {
  }
}

if ($ok) {
  Stop-RunningTray
  if ($env:PUBLIC) {
    Update-UrlShortcut (Join-Path (Join-Path $env:PUBLIC "Desktop") "DeepFlow Dashboard.url")
  }
  if ($env:ProgramData) {
    Update-UrlShortcut (Join-Path (Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs\DeepFlow Dashboard") "DeepFlow Dashboard.url")
  }
  Write-Step "安装完成：http://127.0.0.1:$Port/   （服务名 $ServiceId）"
  Write-Step "数据目录：$DataDir"
  Write-Step "日志目录：$logsDir"
} else {
  Write-Host "服务启动或健康检查未通过。正在移除这个未就绪的服务注册，避免留下无法启动的服务 ..." -ForegroundColor Yellow
  $null = Invoke-Wrapper "stop"
  Start-Sleep -Seconds 1
  $null = Invoke-Wrapper "uninstall"
  Write-Host "请查看日志：$logsDir" -ForegroundColor Yellow
  Write-Host "常见原因：端口 $Port 被其他程序占用、监听地址不可用、日志中有 Python 启动错误。修正后重新运行安装程序。" -ForegroundColor Yellow
  exit 4
}
