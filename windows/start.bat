@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if not defined PORT set "PORT=8787"
if not defined HOST set "HOST=127.0.0.1"
if not defined DF_DATA_DIR set "DF_DATA_DIR=%~dp0data"
if not defined DF_OPEN_BROWSER set "DF_OPEN_BROWSER=1"
"%~dp0python\python.exe" "%~dp0windows\portable_launcher.py"
if errorlevel 1 pause
endlocal
