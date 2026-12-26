; DeepFlow Dashboard 免安装单文件便携版（NSIS 自解压启动器）
; 首次运行把内置的 Python / 程序 / 静态资源解压到 %LOCALAPPDATA%\DeepFlowDashboard，
; 之后直接启动 start.bat（自动打开浏览器）；数据保存在同目录 data\。
; 0.308 起便携包不再带 *.example 模板，start.bat 直接生成 data\*.json（空环境），
; 避免用户误双击模板触发 Windows「打开方式」弹窗。
!include "LogicLib.nsh"

!ifndef VERSION
  !define VERSION "0.0"
!endif
!ifndef VERSION4
  !define VERSION4 "0.0.0.0"
!endif
!ifndef OUTFILE
  !define OUTFILE "DeepFlowDashboard-Portable.exe"
!endif
!ifndef APP_SRC
  !error "APP_SRC 未定义"
!endif
!ifndef ICON_FILE
  !define ICON_FILE "deepflow.ico"
!endif

Unicode true
Name "DeepFlow Dashboard 便携版 ${VERSION}"
Caption "DeepFlow Dashboard 便携版"
OutFile "${OUTFILE}"
RequestExecutionLevel user
Icon "${ICON_FILE}"
SilentInstall silent
AutoCloseWindow true
ShowInstDetails nevershow
SetCompressor /SOLID lzma

VIProductVersion "${VERSION4}"
VIAddVersionKey "ProductName" "DeepFlow Dashboard"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "DeepFlow Dashboard Portable"
VIAddVersionKey "LegalCopyright" "DeepFlow"

Var TargetDir
Var Marker
Var Port

Function .onInit
  ReadEnvStr $TargetDir "LOCALAPPDATA"
  ${If} $TargetDir == ""
    StrCpy $TargetDir "$PROFILE"
  ${EndIf}
  StrCpy $TargetDir "$TargetDir\DeepFlowDashboard"
  ReadEnvStr $Port "PORT"
  ${If} $Port == ""
    StrCpy $Port "8787"
  ${EndIf}
FunctionEnd

Section "Extract"
  ; 0.304 及以前的便携版会把 *.example 模板解压到应用目录，升级时顺手清掉
  Delete "$TargetDir\settings.json.example"
  Delete "$TargetDir\environments.json.example"

  StrCpy $Marker ""
  ${If} ${FileExists} "$TargetDir\portable.version"
    FileOpen $0 "$TargetDir\portable.version" r
    FileRead $0 $Marker
    FileClose $0
  ${EndIf}

  ${If} $Marker == "${VERSION}"
    Goto after_extract
  ${EndIf}

  ; 旧版正在运行时 python.exe / python312.dll 被占用，直接覆盖会写不进去；先提示关闭
  ${If} ${FileExists} "$TargetDir\python\python.exe"
    nsExec::ExecToStack 'powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"'
    Pop $0
    Pop $1
    ${If} $0 == "0"
      MessageBox MB_ICONEXCLAMATION|MB_OK "DeepFlow Dashboard 正在运行（端口 $Port）。请先关闭原来的命令行窗口，再重新运行本程序完成升级。"
      ExecShell "open" "$TargetDir\start.bat"
      Goto done
    ${EndIf}
  ${EndIf}

  CreateDirectory "$TargetDir"
  SetOutPath "$TargetDir"
  File /r /x settings.json.example /x environments.json.example "${APP_SRC}\*.*"
  FileOpen $0 "$TargetDir\portable.version" w
  FileWrite $0 "${VERSION}"
  FileClose $0
  Delete "$TargetDir\settings.json.example"
  Delete "$TargetDir\environments.json.example"

  after_extract:
  CreateDirectory "$TargetDir\data"
  SetOutPath "$TargetDir\data"
  IfFileExists "$TargetDir\data\settings.json" settings_ready
    File /oname=settings.json "${APP_SRC}\settings.json.example"
  settings_ready:
  IfFileExists "$TargetDir\data\environments.json" env_ready
    File /oname=environments.json "${APP_SRC}\environments.json.example"
  env_ready:
  SetOutPath "$TargetDir"
  ExecShell "open" "$TargetDir\start.bat"

  done:
SectionEnd
