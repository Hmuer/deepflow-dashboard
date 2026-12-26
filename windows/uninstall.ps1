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

function Write-Step([string]$Message) {
  Write-Host "[DeepFlow] $Message"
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
    Remove-Item -LiteralPath $DataDir -Recurse -Force -ErrorAction SilentlyContinue
  }
} else {
  Write-Step "已保留配置与数据：$DataDir"
}

Write-Step "服务卸载完成。"
