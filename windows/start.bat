@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "DF_OPEN_BROWSER=1"
if not defined PORT set "PORT=8787"
if not defined HOST set "HOST=127.0.0.1"
if not defined DF_DATA_DIR set "DF_DATA_DIR=%~dp0data"
if not exist "%DF_DATA_DIR%" mkdir "%DF_DATA_DIR%"
if not exist "%DF_DATA_DIR%\settings.json" echo {"exclude_services": ["kube*", "*dns*"]}>"%DF_DATA_DIR%\settings.json"
if not exist "%DF_DATA_DIR%\environments.json" echo {"envs": [], "active": null}>"%DF_DATA_DIR%\environments.json"
echo.
echo DeepFlow Dashboard: http://127.0.0.1:%PORT%/
echo Close this window to stop the server.
echo First run: open the page, log in as admin / Yunshan@3302, then add a DeepFlow environment in System Settings.
echo.
"%~dp0python\python.exe" "%~dp0server.py"
if errorlevel 1 pause
endlocal
