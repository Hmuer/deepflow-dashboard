!include "MUI2.nsh"
!include "nsDialogs.nsh"
!include "LogicLib.nsh"

!define APP_NAME "DeepFlow Dashboard"
!define APP_ID "DeepFlowDashboard"

!ifndef VERSION
  !define VERSION "0.0"
!endif
!ifndef VERSION4
  !define VERSION4 "0.0.0.0"
!endif
!ifndef OUTFILE
  !define OUTFILE "DeepFlowDashboard-Setup.exe"
!endif
!ifndef APP_SRC
  !error "APP_SRC 未定义"
!endif
!ifndef ICON_FILE
  !define ICON_FILE "deepflow.ico"
!endif

!define MUI_ICON "${ICON_FILE}"
!define MUI_UNICON "${ICON_FILE}"

Name "${APP_NAME} ${VERSION}"
OutFile "${OUTFILE}"
InstallDir "$PROGRAMFILES64\DeepFlow Dashboard"
InstallDirRegKey HKLM "Software\${APP_ID}" "InstallDir"
RequestExecutionLevel admin
Unicode true
SetCompressor /SOLID lzma

VIProductVersion "${VERSION4}"
VIAddVersionKey "ProductName" "${APP_NAME}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "${APP_NAME} Setup"
VIAddVersionKey "LegalCopyright" "DeepFlow"

Var PortEdit
Var ExposeCheck
Var Port
Var ListenHost
Var DataDir
Var RemoveDataArg

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
Page custom PortPage PortPageLeave
!insertmacro MUI_PAGE_INSTFILES

!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "打开 DeepFlow Dashboard 页面"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchBrowser
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"

Function .onInit
  SetRegView 64
  StrCpy $Port "18573"
  StrCpy $ListenHost "127.0.0.1"
  ReadEnvStr $0 "PROGRAMDATA"
  ${If} $0 == ""
    StrCpy $0 "C:\ProgramData"
  ${EndIf}
  StrCpy $DataDir "$0\DeepFlow Dashboard"
  IfFileExists "$DataDir\service.ini" 0 noServiceIni
    ReadINIStr $1 "$DataDir\service.ini" "service" "port"
    ${If} $1 != ""
      StrCpy $Port $1
    ${EndIf}
    ReadINIStr $1 "$DataDir\service.ini" "service" "host"
    ${If} $1 != ""
      StrCpy $ListenHost $1
    ${EndIf}
  noServiceIni:
FunctionEnd

Function PortPage
  !insertmacro MUI_HEADER_TEXT "服务设置" "设置监听端口与访问范围"
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}

  ${NSD_CreateLabel} 0 0 100% 12u "监听端口（默认 18573）："
  Pop $1
  ${NSD_CreateNumber} 0 14u 80u 12u ""
  Pop $PortEdit
  ${NSD_SetText} $PortEdit $Port

  ${NSD_CreateLabel} 0 34u 100% 20u "默认仅监听 127.0.0.1，通过本机浏览器或 nginx 反向代理访问。"
  Pop $1

  ${NSD_CreateCheckbox} 0 58u 100% 12u "允许内网访问（监听 0.0.0.0 并添加到站防火墙规则）"
  Pop $ExposeCheck
  ${If} $ListenHost == "0.0.0.0"
    ${NSD_Check} $ExposeCheck
  ${EndIf}

  nsDialogs::Show
FunctionEnd

Function PortPageLeave
  ${NSD_GetText} $PortEdit $0
  StrCpy $Port $0
  ${If} $Port < 1
  ${OrIf} $Port > 65535
    MessageBox MB_OK|MB_ICONEXCLAMATION "端口必须在 1-65535 之间。"
    Abort
  ${EndIf}
  ${NSD_GetState} $ExposeCheck $0
  ${If} $0 == 1
    StrCpy $ListenHost "0.0.0.0"
  ${Else}
    StrCpy $ListenHost "127.0.0.1"
  ${EndIf}
FunctionEnd

Function LaunchBrowser
  ExecShell "open" "http://127.0.0.1:$Port/"
FunctionEnd

Section "Install" SecInstall
  SetShellVarContext all
  SetRegView 64

  IfFileExists "$INSTDIR\windows\DeepFlowDashboardService.exe" 0 noOldService
    nsExec::ExecToLog '"$INSTDIR\windows\DeepFlowDashboardService.exe" stop'
    Pop $0
    Sleep 2000
  noOldService:

  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\static"
  RMDir /r "$INSTDIR\windows"

  SetOutPath "$INSTDIR"
  File /r "${APP_SRC}/*.*"

  WriteUninstaller "$INSTDIR\Uninstall.exe"

  WriteRegStr HKLM "Software\${APP_ID}" "InstallDir" "$INSTDIR"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" "Publisher" "DeepFlow"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" "NoModify" "1"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}" "NoRepair" "1"

  CreateDirectory "$SMPROGRAMS\DeepFlow Dashboard"
  CreateShortCut "$SMPROGRAMS\DeepFlow Dashboard\卸载 DeepFlow Dashboard.lnk" "$INSTDIR\Uninstall.exe" "" "$INSTDIR\windows\deepflow.ico" 0
  WriteINIStr "$SMPROGRAMS\DeepFlow Dashboard\DeepFlow Dashboard.url" "InternetShortcut" "URL" "http://127.0.0.1:$Port/"
  WriteINIStr "$SMPROGRAMS\DeepFlow Dashboard\DeepFlow Dashboard.url" "InternetShortcut" "IconFile" "$INSTDIR\windows\deepflow.ico"
  WriteINIStr "$SMPROGRAMS\DeepFlow Dashboard\DeepFlow Dashboard.url" "InternetShortcut" "IconIndex" "0"
  WriteINIStr "$DESKTOP\DeepFlow Dashboard.url" "InternetShortcut" "URL" "http://127.0.0.1:$Port/"
  WriteINIStr "$DESKTOP\DeepFlow Dashboard.url" "InternetShortcut" "IconFile" "$INSTDIR\windows\deepflow.ico"
  WriteINIStr "$DESKTOP\DeepFlow Dashboard.url" "InternetShortcut" "IconIndex" "0"

  StrCpy $2 '-STA -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "$INSTDIR\windows\tray.ps1"'
  CreateShortCut "$SMSTARTUP\DeepFlow Dashboard 托盘.lnk" "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" "$2" "$INSTDIR\windows\deepflow.ico" 0 SW_SHOWMINIMIZED
  CreateShortCut "$SMPROGRAMS\DeepFlow Dashboard\启动托盘图标.lnk" "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" "$2" "$INSTDIR\windows\deepflow.ico" 0 SW_SHOWMINIMIZED

  StrCpy $1 ""
  ${If} $ListenHost == "0.0.0.0"
    StrCpy $1 "-Firewall"
  ${EndIf}
  nsExec::ExecToLog 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$INSTDIR\windows\install.ps1" -InstallDir "$INSTDIR" -DataDir "$DataDir" -Port $Port -ListenHost "$ListenHost" $1'
  Pop $0
  ${If} $0 != 0
    MessageBox MB_OK|MB_ICONEXCLAMATION "文件已安装，但服务安装/健康检查返回错误码 $0。$\r$\n数据目录：$DataDir$\r$\n日志目录：$DataDir\logs$\r$\n请查看日志后在管理员 PowerShell 中重新运行 $INSTDIR\windows\install.ps1。"
  ${Else}
    ; 用 explorer 启动托盘助手，避免从提权的安装器直接拉起管理员进程
    Exec '"$WINDIR\explorer.exe" "$SMSTARTUP\DeepFlow Dashboard 托盘.lnk"'
  ${EndIf}
SectionEnd

Section "Uninstall"
  SetShellVarContext all
  SetRegView 64

  StrCpy $RemoveDataArg ""
  IfSilent keepData
  MessageBox MB_YESNO|MB_ICONQUESTION "是否同时删除配置和数据（$DataDir）？$\r$\n选择“否”将保留数据，重新安装后可继续使用。" IDNO keepData
  StrCpy $RemoveDataArg "-RemoveData"
  keepData:

  IfFileExists "$INSTDIR\windows\uninstall.ps1" 0 noUninstallScript
    nsExec::ExecToLog 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$INSTDIR\windows\uninstall.ps1" -InstallDir "$INSTDIR" -DataDir "$DataDir" $RemoveDataArg'
    Pop $0
  noUninstallScript:

  IfFileExists "$INSTDIR\windows\DeepFlowDashboardService.exe" 0 noWrapper
    nsExec::ExecToLog '"$INSTDIR\windows\DeepFlowDashboardService.exe" stop'
    Pop $1
    nsExec::ExecToLog '"$INSTDIR\windows\DeepFlowDashboardService.exe" uninstall'
    Pop $1
  noWrapper:

  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="DeepFlow Dashboard"'
  Pop $1

  Delete "$SMPROGRAMS\DeepFlow Dashboard\DeepFlow Dashboard.url"
  Delete "$SMPROGRAMS\DeepFlow Dashboard\卸载 DeepFlow Dashboard.lnk"
  Delete "$SMPROGRAMS\DeepFlow Dashboard\启动托盘图标.lnk"
  RMDir "$SMPROGRAMS\DeepFlow Dashboard"
  Delete "$DESKTOP\DeepFlow Dashboard.url"
  Delete "$SMSTARTUP\DeepFlow Dashboard 托盘.lnk"

  DeleteRegKey HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_ID}"
  DeleteRegKey HKLM "Software\${APP_ID}"

  RMDir /r "$INSTDIR"
SectionEnd
