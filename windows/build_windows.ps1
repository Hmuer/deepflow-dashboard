#requires -Version 5.1
<#
Native Windows builder for the three Windows deliverables.

Usage (Windows PowerShell 5.1 or PowerShell 7):
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File windows\build_windows.ps1 `
    -MakeNSIS "C:\path\to\NSIS\Bin\makensis.exe"

The existing Linux/WSL build_windows.sh remains supported. Both builders use the
same windows\*.nsi inputs and windows\package_windows_zip.py, and both verify or
restore the pinned Python embeddable / WinSW cache before staging.
#>
[CmdletBinding()]
param(
  [string]$MakeNSIS = $env:MAKENSIS
)

$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent $Here
$Dist = Join-Path $Root "dist"
$Cache = Join-Path $Here ".cache"
$Version = ([IO.File]::ReadAllText((Join-Path $Root "VERSION"))).Trim()

if ($Version -notmatch '^\d+\.\d+(\.\d+)?$') {
  throw "VERSION must be in x.y or x.y.z form; got: $Version"
}
$Version4 = "$Version.0.0"

$PyVer = "3.12.8"
$PyZip = "python-$PyVer-embed-amd64.zip"
$PyUrl = "https://www.python.org/ftp/python/$PyVer/$PyZip"
$PySha = "8d3f33be9eb810f23c102f08475af2854e50484b8e4e06275e937be61ce3d2fb"

$WinSwZipName = "WinSW-x64.exe"
$WinSwUrl = "https://github.com/winsw/winsw/releases/download/v2.15.0/WinSW-x64.exe"
$WinSwSha = "224bc2a25e9a7897cd465fa77e1e042d8fe317e48ab45c6f8ae1f15452f8f99a"

function Resolve-MakeNSIS([string]$Requested) {
  $candidates = @()
  if ($Requested) { $candidates += $Requested }
  if ($env:MAKENSIS) { $candidates += $env:MAKENSIS }
  $cmd = Get-Command makensis.exe -ErrorAction SilentlyContinue
  if ($cmd) { $candidates += $cmd.Source }
  if (${env:ProgramFiles(x86)}) { $candidates += (Join-Path ${env:ProgramFiles(x86)} "NSIS\makensis.exe") }
  if ($env:ProgramFiles) { $candidates += (Join-Path $env:ProgramFiles "NSIS\makensis.exe") }
  if ($env:LOCALAPPDATA) { $candidates += (Join-Path $env:LOCALAPPDATA "Programs\NSIS\makensis.exe") }
  foreach ($candidate in $candidates) {
    if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
      return (Resolve-Path -LiteralPath $candidate).Path
    }
  }
  throw "makensis.exe not found. Install NSIS 3.x or pass -MakeNSIS <path to makensis.exe>."
}

function Test-Sha256([string]$Path, [string]$Expected) {
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
  $actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
  return $actual -eq $Expected.ToLowerInvariant()
}

function Ensure-CacheAsset([string]$Name, [string]$Url, [string]$Sha) {
  $Path = Join-Path $Cache $Name
  if (Test-Sha256 $Path $Sha) { return }
  if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) {
    throw "Cached asset $Name is missing or failed SHA256 verification, and curl.exe is unavailable to download: $Url"
  }
  $part = "$Path.part"
  Write-Host "Downloading $Url"
  try {
    & curl.exe -fsSL --retry 3 --connect-timeout 20 -o $part $Url
    if ($LASTEXITCODE -ne 0) { throw "curl exit code $LASTEXITCODE while downloading $Url" }
    if (-not (Test-Sha256 $part $Sha)) { throw "SHA256 verification failed for $Name" }
    Move-Item -LiteralPath $part -Destination $Path -Force
  } finally {
    if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue }
  }
}

function Invoke-MakeNSIS([string]$Script, [string]$OutFile) {
  # APP_SRC is a directory prefix that already includes the separator: Windows
  # NSIS needs backslashes for File /r globbing, while build_windows.sh passes
  # a trailing slash. Keeping the separator in the define serves both hosts.
  $nsisOut = $OutFile.Replace('\', '/')
  $nsisApp = $App.TrimEnd('\') + '\'
  $nsisIcon = $IconFile.Replace('\', '/')
  & $mk -V2 "-DVERSION=$Version" "-DVERSION4=$Version4" "-DOUTFILE=$nsisOut" `
    "-DAPP_SRC=$nsisApp" "-DICON_FILE=$nsisIcon" $Script
  if ($LASTEXITCODE -ne 0) { throw "makensis failed with exit code $LASTEXITCODE for $Script" }
  if (-not (Test-Path -LiteralPath $OutFile -PathType Leaf)) { throw "makensis did not produce $OutFile" }
}

$mk = Resolve-MakeNSIS $MakeNSIS
Write-Host "Using NSIS: $mk"
$nsisVersion = (& $mk /VERSION | Out-String).Trim()
Write-Host "NSIS version: $nsisVersion"
if ($nsisVersion -notmatch '^v?3\.') { throw "NSIS 3.x is required; got: $nsisVersion" }

Ensure-CacheAsset $PyZip $PyUrl $PySha
Ensure-CacheAsset $WinSwZipName $WinSwUrl $WinSwSha

$Work = Join-Path ([IO.Path]::GetTempPath()) ("deepflow-winbuild-" + [Guid]::NewGuid().ToString("N"))
$App = Join-Path $Work "deepflow-dashboard-$Version-windows"
$BuiltDir = Join-Path $Work "built"
$oldPythonDontWrite = $env:PYTHONDONTWRITEBYTECODE
$oldPythonUtf8 = $env:PYTHONUTF8
try {
  New-Item -ItemType Directory -Force -Path $App, (Join-Path $App "python"), (Join-Path $App "windows"), $BuiltDir | Out-Null
  $env:PYTHONDONTWRITEBYTECODE = "1"
  $env:PYTHONUTF8 = "1"

  foreach ($name in @("server.py", "report_render.py", "VERSION", "settings.json.example", "environments.json.example")) {
    Copy-Item -LiteralPath (Join-Path $Root $name) -Destination $App -Force
  }
  Copy-Item -LiteralPath (Join-Path $Root "static") -Destination (Join-Path $App "static") -Recurse -Force
  foreach ($doc in @("README.md", "DEPLOY.md", "export-monitoring.md", "AGENTS.md", "CHANGELOG.md")) {
    $docPath = Join-Path $Root $doc
    if (Test-Path -LiteralPath $docPath) { Copy-Item -LiteralPath $docPath -Destination $App -Force }
  }

  Add-Type -AssemblyName System.IO.Compression.FileSystem
  [IO.Compression.ZipFile]::ExtractToDirectory((Join-Path $Cache $PyZip), (Join-Path $App "python"))
  $pth = Get-ChildItem -LiteralPath (Join-Path $App "python") -Filter "python*._pth" | Select-Object -First 1
  if (-not $pth) { throw "python*._pth not found in the embeddable Python archive" }
  $pthLines = @([IO.File]::ReadAllLines($pth.FullName))
  if ($pthLines -notcontains "..") { $pthLines += ".." }
  $siteEnabled = $false
  for ($i = 0; $i -lt $pthLines.Count; $i++) {
    if ($pthLines[$i] -match '^\s*#\s*import site\s*$') { $pthLines[$i] = "import site"; $siteEnabled = $true }
    elseif ($pthLines[$i] -match '^\s*import site\s*$') { $siteEnabled = $true }
  }
  if (-not $siteEnabled) { $pthLines += "import site" }
  [IO.File]::WriteAllLines($pth.FullName, [string[]]$pthLines, (New-Object System.Text.UTF8Encoding($false)))

  foreach ($runtimeFile in @("install.ps1", "uninstall.ps1", "tray.ps1", "tray_launcher.pyw",
                              "service-control.ps1", "portable_launcher.py", "INSTALL_WINDOWS.md",
                              "deepflow.ico")) {
    Copy-Item -LiteralPath (Join-Path $Here $runtimeFile) -Destination (Join-Path $App "windows") -Force
  }
  foreach ($bat in @("start.bat", "install-service.bat", "uninstall-service.bat")) {
    Copy-Item -LiteralPath (Join-Path $Here $bat) -Destination $App -Force
  }
  Copy-Item -LiteralPath (Join-Path $Cache $WinSwZipName) -Destination (Join-Path $App "windows\DeepFlowDashboardService.exe") -Force
  $IconFile = Join-Path $Here "deepflow.ico"

  $ExeName = "DeepFlowDashboard-Setup-$Version.exe"
  $PortableName = "DeepFlowDashboard-Portable-$Version.exe"
  $ZipName = "deepflow-dashboard-$Version-windows.zip"
  $setupBuilt = Join-Path $BuiltDir $ExeName
  $portableBuilt = Join-Path $BuiltDir $PortableName
  $zipBuilt = Join-Path $BuiltDir $ZipName
  Invoke-MakeNSIS (Join-Path $Here "DeepFlowDashboard.nsi") $setupBuilt
  Invoke-MakeNSIS (Join-Path $Here "DeepFlowDashboardPortable.nsi") $portableBuilt

  # Keep installer templates embedded in Setup/Portable. The zip must not contain
  # them at its root: portable_launcher.py creates valid data\*.json instead.
  foreach ($name in @("settings.json.example", "environments.json.example")) {
    $template = Join-Path $App $name
    if (Test-Path -LiteralPath $template) { Remove-Item -LiteralPath $template -Force }
  }
  & (Join-Path $App "python\python.exe") (Join-Path $Here "package_windows_zip.py") $App $zipBuilt | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "package_windows_zip.py failed with exit code $LASTEXITCODE" }

  New-Item -ItemType Directory -Force -Path $Dist | Out-Null
  Copy-Item -LiteralPath $setupBuilt -Destination (Join-Path $Dist $ExeName) -Force
  Copy-Item -LiteralPath $setupBuilt -Destination (Join-Path $Dist "DeepFlowDashboard-Setup.exe") -Force
  Copy-Item -LiteralPath $portableBuilt -Destination (Join-Path $Dist $PortableName) -Force
  Copy-Item -LiteralPath $portableBuilt -Destination (Join-Path $Dist "DeepFlowDashboard-Portable.exe") -Force
  Copy-Item -LiteralPath $zipBuilt -Destination (Join-Path $Dist $ZipName) -Force
  Copy-Item -LiteralPath $zipBuilt -Destination (Join-Path $Dist "deepflow-dashboard-windows.zip") -Force

  $sumLines = @()
  foreach ($name in @($ExeName, $PortableName, $ZipName)) {
    $hash = (Get-FileHash -LiteralPath (Join-Path $Dist $name) -Algorithm SHA256).Hash.ToLowerInvariant()
    $sumLines += "$hash  $name"
  }
  $sumPath = Join-Path $Dist "SHA256SUMS-windows-$Version.txt"
  [IO.File]::WriteAllText($sumPath, (($sumLines -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))

  Write-Host ""
  Write-Host "Build complete (version $Version):"
  foreach ($path in @((Join-Path $Dist $ExeName), (Join-Path $Dist $PortableName), (Join-Path $Dist $ZipName), $sumPath)) {
    Write-Host "  $path"
  }
} finally {
  $env:PYTHONDONTWRITEBYTECODE = $oldPythonDontWrite
  $env:PYTHONUTF8 = $oldPythonUtf8
  if ($Work -and (Test-Path -LiteralPath $Work)) {
    Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
  }
}
