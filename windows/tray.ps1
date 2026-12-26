#requires -Version 3.0
<#
DeepFlow Dashboard 系统托盘助手（用户登录后运行，普通用户权限）。
右键托盘图标：启动 / 停止 / 重启服务、打开页面、打开日志。
服务启停默认使用 Windows 服务的“交互用户可启停”权限（安装时授予），
权限不足时自动回退为 UAC 提权操作。
#>
param(
  [string]$InstallDir = "",
  [string]$DataDir = ""
)

$ErrorActionPreference = "Stop"
$script:ServiceName = "DeepFlowDashboard"
$script:PortFallback = 18573

try {
  Add-Type -AssemblyName System.Windows.Forms
  Add-Type -AssemblyName System.Drawing
  Add-Type -AssemblyName System.ServiceProcess
} catch {
  exit 1
}

if (-not $InstallDir) { $InstallDir = Split-Path -Parent $PSScriptRoot }
if (-not $DataDir) {
  if ($env:DF_DATA_DIR) { $DataDir = $env:DF_DATA_DIR }
  elseif ($env:PROGRAMDATA) { $DataDir = Join-Path $env:PROGRAMDATA "DeepFlow Dashboard" }
  else { $DataDir = Join-Path $InstallDir "data" }
}
$script:IniPath = Join-Path $DataDir "service.ini"
$script:LogsDir = Join-Path $DataDir "logs"
$iconPath = Join-Path $PSScriptRoot "deepflow.ico"

# 每个登录会话只运行一个托盘助手
$script:mutex = $null
$createdNew = $false
try {
  $script:mutex = New-Object System.Threading.Mutex($true, "Local\DeepFlowDashboardTray", [ref]$createdNew)
} catch {
  exit 1
}
if (-not $createdNew) {
  if ($script:mutex) { try { $script:mutex.Dispose() } catch {} }
  exit 0
}

function Get-DashboardPort {
  try {
    $line = Get-Content -LiteralPath $script:IniPath -ErrorAction Stop |
      Where-Object { $_ -match '^\s*port\s*=\s*(\d+)\s*$' } | Select-Object -First 1
    if ($line -and $line -match 'port\s*=\s*(\d+)') { return [int]$Matches[1] }
  } catch {}
  if ($env:PORT -and $env:PORT -match '^\d+$') { return [int]$env:PORT }
  return $script:PortFallback
}

function Get-DashboardStatus {
  try {
    $svc = New-Object System.ServiceProcess.ServiceController($script:ServiceName)
    $svc.Refresh()
    return [string]$svc.Status
  } catch {
    return "NotFound"
  }
}

function Show-Balloon([string]$Text, [string]$Title = "DeepFlow Dashboard", [string]$Icon = "Info") {
  try {
    $script:tray.ShowBalloonTip(3000, $Title, $Text, [System.Windows.Forms.ToolTipIcon]$Icon)
  } catch {}
}

function Open-Dashboard {
  if ((Get-DashboardStatus) -ne "Running") {
    Show-Balloon "服务未运行，请先从托盘菜单启动服务。" "DeepFlow Dashboard" "Warning"
    return
  }
  try { Start-Process ("http://127.0.0.1:" + (Get-DashboardPort) + "/") }
  catch { Show-Balloon ("打开页面失败：" + $_.Exception.Message) "DeepFlow Dashboard" "Error" }
}

function Open-Folder([string]$Path) {
  if (Test-Path -LiteralPath $Path) {
    try { Start-Process "explorer.exe" -ArgumentList ('"' + $Path + '"') } catch {}
  } else {
    Show-Balloon "目录不存在：$Path" "DeepFlow Dashboard" "Warning"
  }
}

function Invoke-ElevatedServiceCommand([string]$Command) {
  try {
    $ps = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($Command))
    $p = Start-Process -FilePath $ps -Verb RunAs -Wait -PassThru -ErrorAction Stop -ArgumentList @(
      "-NoProfile", "-WindowStyle", "Hidden", "-EncodedCommand", $encoded
    )
    return $p.ExitCode
  } catch {
    return -1
  }
}

function Invoke-ServiceAction([string]$Action) {
  $handled = $false
  try {
    $svc = New-Object System.ServiceProcess.ServiceController($script:ServiceName)
    $svc.Refresh()
    if ($Action -eq "start") {
      if ($svc.Status -ne "Running") {
        $svc.Start()
        $svc.WaitForStatus([System.ServiceProcess.ServiceControllerStatus]::Running, [TimeSpan]::FromSeconds(30))
      }
    } elseif ($Action -eq "stop") {
      if ($svc.Status -ne "Stopped") {
        $svc.Stop()
        $svc.WaitForStatus([System.ServiceProcess.ServiceControllerStatus]::Stopped, [TimeSpan]::FromSeconds(30))
      }
    } elseif ($Action -eq "restart") {
      if ($svc.Status -ne "Stopped") {
        $svc.Stop()
        $svc.WaitForStatus([System.ServiceProcess.ServiceControllerStatus]::Stopped, [TimeSpan]::FromSeconds(30))
      }
      $svc.Refresh()
      $svc.Start()
      $svc.WaitForStatus([System.ServiceProcess.ServiceControllerStatus]::Running, [TimeSpan]::FromSeconds(30))
    }
    $handled = $true
  } catch {
    $handled = $false
  }

  if (-not $handled) {
    $commands = @{
      start = "Start-Service -Name '$($script:ServiceName)' -ErrorAction Stop"
      stop = "Stop-Service -Name '$($script:ServiceName)' -Force -ErrorAction Stop"
      restart = "Stop-Service -Name '$($script:ServiceName)' -Force -ErrorAction SilentlyContinue; Start-Sleep -Seconds 1; Start-Service -Name '$($script:ServiceName)' -ErrorAction Stop"
    }
    $rc = Invoke-ElevatedServiceCommand $commands[$Action]
    if ($rc -ne 0) {
      Show-Balloon "服务操作失败（退出码 $rc）。请确认当前账号可以管理服务。" "DeepFlow Dashboard" "Error"
    }
  }

  Update-TrayState
  if ($handled) {
    $labels = @{ start = "启动"; stop = "停止"; restart = "重启" }
    Show-Balloon ("服务已" + $labels[$Action])
  }
}

function Update-TrayState {
  $status = Get-DashboardStatus
  $port = Get-DashboardPort
  if ($status -eq "Running") {
    $script:statusItem.Text = "服务：运行中 · 端口 $port"
    $script:startItem.Enabled = $false
    $script:stopItem.Enabled = $true
    $script:restartItem.Enabled = $true
    $script:tray.Text = "DeepFlow Dashboard · 运行中 · 端口 $port"
  } elseif ($status -eq "Stopped") {
    $script:statusItem.Text = "服务：已停止"
    $script:startItem.Enabled = $true
    $script:stopItem.Enabled = $false
    $script:restartItem.Enabled = $false
    $script:tray.Text = "DeepFlow Dashboard · 已停止"
  } else {
    $script:statusItem.Text = "服务：$status"
    $script:startItem.Enabled = $false
    $script:stopItem.Enabled = $false
    $script:restartItem.Enabled = $false
    $script:tray.Text = "DeepFlow Dashboard · $status"
  }
}

[System.Windows.Forms.Application]::EnableVisualStyles()

$script:statusItem = New-Object System.Windows.Forms.ToolStripMenuItem
$script:statusItem.Enabled = $false

$openItem = New-Object System.Windows.Forms.ToolStripMenuItem
$openItem.Text = "打开 DeepFlow Dashboard"
$openItem.Font = New-Object System.Drawing.Font($openItem.Font, [System.Drawing.FontStyle]::Bold)
$openItem.Add_Click({ Open-Dashboard })

$script:startItem = New-Object System.Windows.Forms.ToolStripMenuItem
$script:startItem.Text = "启动服务"
$script:startItem.Add_Click({ Invoke-ServiceAction "start" })

$script:stopItem = New-Object System.Windows.Forms.ToolStripMenuItem
$script:stopItem.Text = "停止服务"
$script:stopItem.Add_Click({ Invoke-ServiceAction "stop" })

$script:restartItem = New-Object System.Windows.Forms.ToolStripMenuItem
$script:restartItem.Text = "重启服务"
$script:restartItem.Add_Click({ Invoke-ServiceAction "restart" })

$dataItem = New-Object System.Windows.Forms.ToolStripMenuItem
$dataItem.Text = "打开数据目录"
$dataItem.Add_Click({ Open-Folder $DataDir })

$logsItem = New-Object System.Windows.Forms.ToolStripMenuItem
$logsItem.Text = "打开日志目录"
$logsItem.Add_Click({ Open-Folder $script:LogsDir })

$exitItem = New-Object System.Windows.Forms.ToolStripMenuItem
$exitItem.Text = "退出托盘助手"
$exitItem.Add_Click({
  try { if ($script:timer) { $script:timer.Stop() } } catch {}
  try { if ($script:tray) { $script:tray.Visible = $false; $script:tray.Dispose() } } catch {}
  try { if ($script:mutex) { $script:mutex.ReleaseMutex(); $script:mutex.Dispose() } } catch {}
  [System.Windows.Forms.Application]::Exit()
})

$script:menu = New-Object System.Windows.Forms.ContextMenuStrip
[void]$script:menu.Items.Add($script:statusItem)
[void]$script:menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
[void]$script:menu.Items.Add($openItem)
[void]$script:menu.Items.Add($script:startItem)
[void]$script:menu.Items.Add($script:stopItem)
[void]$script:menu.Items.Add($script:restartItem)
[void]$script:menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
[void]$script:menu.Items.Add($dataItem)
[void]$script:menu.Items.Add($logsItem)
[void]$script:menu.Items.Add((New-Object System.Windows.Forms.ToolStripSeparator))
[void]$script:menu.Items.Add($exitItem)
$script:menu.Add_Opening({ Update-TrayState })

$script:tray = New-Object System.Windows.Forms.NotifyIcon
try {
  $script:tray.Icon = New-Object System.Drawing.Icon($iconPath)
} catch {
  $script:tray.Icon = [System.Drawing.SystemIcons]::Information
}
$script:tray.Text = "DeepFlow Dashboard"
$script:tray.Visible = $true
$script:tray.ContextMenuStrip = $script:menu
$script:tray.Add_MouseClick({
  param($sender, $eventArgs)
  if ($eventArgs.Button -eq [System.Windows.Forms.MouseButtons]::Left) { Open-Dashboard }
})

$script:timer = New-Object System.Windows.Forms.Timer
$script:timer.Interval = 5000
$script:timer.Add_Tick({ Update-TrayState })
$script:timer.Start()
Update-TrayState

try {
  [System.Windows.Forms.Application]::Run()
} finally {
  try { if ($script:timer) { $script:timer.Stop(); $script:timer.Dispose() } } catch {}
  try { if ($script:tray) { $script:tray.Dispose() } } catch {}
  try { if ($script:menu) { $script:menu.Dispose() } } catch {}
}
