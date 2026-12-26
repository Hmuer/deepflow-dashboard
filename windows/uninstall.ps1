#requires -Version 3.0
<#
DeepFlow Dashboard —— 停止并卸载 Windows 服务。
用法（管理员 PowerShell / 右键以管理员身份运行）：
  powershell -NoProfile -ExecutionPolicy Bypass -File windows\uninstall.ps1
默认保留配置与数据；加 -RemoveData 才会删除数据目录。
#>
[CmdletBinding()]
param(
  [string]$InstallDir = "",
  [string]$DataDir = "",
  [switch]$RemoveData
)

$ErrorActionPreference = "Continue"
$ServiceId = "DeepFlowDashboard"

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

# 日志写到数据目录内：保留数据时留下排障记录；成功删除数据时日志随目录一起清除。
$uninstallLog = Join-Path $DataDir "logs\uninstall.log"
try { New-Item -ItemType Directory -Force -Path (Split-Path -Parent $uninstallLog) | Out-Null } catch {}

function Write-Step([string]$Message) {
  Write-Host "[DeepFlow] $Message"
  try {
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Add-Content -LiteralPath $uninstallLog -Value $line -Encoding UTF8 -ErrorAction Stop
  } catch {}
}

Write-Step ("卸载开始：RemoveData={0}，InstallDir={1}，DataDir={2}" -f [bool]$RemoveData, $InstallDir, $DataDir)

$svcExe = Join-Path $InstallDir "windows\DeepFlowDashboardService.exe"

if (Get-Service -Name $ServiceId -ErrorAction SilentlyContinue) {
  Write-Step "停止并移除服务 $ServiceId ..."
  if (Test-Path -LiteralPath $svcExe) {
    try { Start-Process -FilePath $svcExe -ArgumentList "stop" -Wait -PassThru -ErrorAction Stop | Out-Null } catch {}
    Start-Sleep -Seconds 2
    try { Start-Process -FilePath $svcExe -ArgumentList "uninstall" -Wait -PassThru -ErrorAction Stop | Out-Null } catch {}
  }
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

& netsh advfirewall firewall delete rule name="DeepFlow Dashboard" | Out-Null

# 结束正在运行的托盘助手（只有本程序的 tray.ps1 进程会被匹配）
try {
  Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like '*windows\tray.ps1*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
} catch {}

if ($RemoveData) {
  if (Test-Path -LiteralPath $DataDir) {
    Write-Step "删除数据目录：$DataDir"
    # 先等待本安装目录下的 WinSW / Python 进程完全退出并释放日志文件句柄。
    $prefix = $InstallDir.TrimEnd('\') + '\'
    for ($wait = 0; $wait -lt 30; $wait++) {
      $stillRunning = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ExecutablePath -and ([string]$_.ExecutablePath).StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)
      })
      if ($stillRunning.Count -eq 0) { break }
      Start-Sleep -Milliseconds 500
    }
    $lastDeleteError = ""
    for ($i = 0; $i -lt 20; $i++) {
      try {
        Remove-Item -LiteralPath $DataDir -Recurse -Force -ErrorAction Stop
        $lastDeleteError = ""
      } catch {
        $lastDeleteError = $_.Exception.Message
      }
      if (-not (Test-Path -LiteralPath $DataDir)) { break }
      Start-Sleep -Milliseconds 500
    }
    if (Test-Path -LiteralPath $DataDir) {
      Write-Host "数据目录未能完全删除，可能有程序仍占用其中的文件：$DataDir" -ForegroundColor Red
      Write-Step ("删除数据目录失败：{0}" -f $lastDeleteError)
      exit 1
    }
    Write-Step "数据目录已删除。"
  }
} else {
  Write-Step "已保留配置与数据：$DataDir"
}

Write-Step "服务卸载完成。"
