#requires -Version 3.0
<#
由 DeepFlow Dashboard 服务（LocalSystem）在页面请求下以独立进程运行：
  -Action restart    重启服务（当前页面会短暂断开）
  -Action stop       停止服务（当前页面断开，之后用托盘或服务管理器启动）
  -Action apply-port 修改监听端口并重启，失败自动回滚旧端口
本脚本必须独立于 Python 服务进程运行，否则停止服务时自身会被一起结束。
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)]
  [ValidateSet("restart", "stop", "apply-port")]
  [string]$Action,
  [int]$Port = 0,
  [string]$InstallDir = "",
  [string]$DataDir = "",
  [string]$ListenHost = "",
  [int]$DelaySeconds = 2
)

$ErrorActionPreference = "Continue"
$ServiceId = "DeepFlowDashboard"
if (-not $InstallDir) { $InstallDir = Split-Path -Parent $PSScriptRoot }
if (-not $DataDir) {
  if ($env:DF_DATA_DIR) { $DataDir = $env:DF_DATA_DIR }
  elseif ($env:PROGRAMDATA) { $DataDir = Join-Path $env:PROGRAMDATA "DeepFlow Dashboard" }
  else { $DataDir = $InstallDir }
}

$logDir = Join-Path $DataDir "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$logFile = Join-Path $logDir "service-control.log"

function Write-ControlLog([string]$Message) {
  try {
    $line = "[{0}] [{1}] {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Action, $Message
    Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
  } catch {}
}

function Wait-ServiceState([string]$State, [int]$TimeoutSeconds = 30) {
  for ($i = 0; $i -lt $TimeoutSeconds; $i++) {
    Start-Sleep -Seconds 1
    $svc = Get-Service -Name $ServiceId -ErrorAction SilentlyContinue
    if ($svc -and [string]$svc.Status -eq $State) { return $true }
  }
  return $false
}

function Read-IniValue([string]$Key) {
  try {
    $line = Get-Content -LiteralPath (Join-Path $DataDir "service.ini") -ErrorAction Stop |
      Where-Object { $_ -match ('^\s*' + [regex]::Escape($Key) + '\s*=\s*(.+?)\s*$') } | Select-Object -First 1
    if ($line -and $line -match ('^\s*' + [regex]::Escape($Key) + '\s*=\s*(.+?)\s*$')) { return $Matches[1] }
  } catch {}
  return ""
}

function Invoke-InstallScript([int]$NewPort) {
  $installScript = Join-Path $InstallDir "windows\install.ps1"
  if (-not (Test-Path -LiteralPath $installScript)) { throw "install.ps1 不存在：$installScript" }
  $ps = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
  $argLine = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $installScript +
    '" -InstallDir "' + $InstallDir + '" -DataDir "' + $DataDir +
    '" -Port ' + [string]$NewPort + ' -ListenHost "' + $ListenHost + '"'
  $proc = Start-Process -FilePath $ps -ArgumentList $argLine -WindowStyle Hidden -Wait -PassThru
  return $proc.ExitCode
}

# 给 HTTP 响应留出时间，再执行停止/重启
Start-Sleep -Seconds $DelaySeconds
Write-ControlLog ("start (port=$Port host=$ListenHost)")

try {
  if ($Action -eq "stop") {
    Stop-Service -Name $ServiceId -Force -ErrorAction Stop
    if (Wait-ServiceState "Stopped" 30) {
      Write-ControlLog "service stopped"
    } else {
      Write-ControlLog "stop timeout"
      exit 1
    }
  } elseif ($Action -eq "restart") {
    $svc = Get-Service -Name $ServiceId -ErrorAction SilentlyContinue
    if (-not $svc) {
      Write-ControlLog "service not found"
      exit 1
    }
    Stop-Service -Name $ServiceId -Force -ErrorAction Stop
    $null = Wait-ServiceState "Stopped" 30
    Start-Sleep -Seconds 1
    Start-Service -Name $ServiceId -ErrorAction Stop
    if (Wait-ServiceState "Running" 30) {
      Write-ControlLog "service restarted"
    } else {
      Write-ControlLog "restart timeout"
      exit 1
    }
  } elseif ($Action -eq "apply-port") {
    $oldPort = 0
    $oldPortText = Read-IniValue "port"
    if ($oldPortText -match '^\d+$') { $oldPort = [int]$oldPortText }
    if (-not $ListenHost) {
      $ListenHost = Read-IniValue "host"
      if (-not $ListenHost) { $ListenHost = "127.0.0.1" }
    }
    if ($Port -lt 1 -or $Port -gt 65535) {
      Write-ControlLog "invalid port: $Port"
      exit 1
    }
    Write-ControlLog ("applying port $Port (old=$oldPort host=$ListenHost)")
    $rc = Invoke-InstallScript $Port
    Write-ControlLog "install.ps1 exit=$rc"
    if ($rc -ne 0) {
      if ($oldPort -gt 0 -and $oldPort -ne $Port) {
        Write-ControlLog "port change failed, rolling back to $oldPort"
        $rc2 = Invoke-InstallScript $oldPort
        Write-ControlLog "rollback exit=$rc2"
      }
      exit 1
    }
    Write-ControlLog "port changed to $Port"
  }
} catch {
  Write-ControlLog ("ERROR: " + $_.Exception.Message)
  exit 1
}
exit 0
