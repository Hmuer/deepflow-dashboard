; DeepFlow Dashboard 免安装单文件便携版（NSIS 自解压启动器）
; 首次运行把内置的 Python / 程序 / 静态资源解压到 %LOCALAPPDATA%\DeepFlowDashboard，
; 之后直接启动 start.bat（由 portable_launcher.py 做单实例/健康检查并打开浏览器）；
; 数据保存在同目录 data\。可用 DF_PORTABLE_HOME 指定其他解压目录（自动化测试/高级用法）。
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
Var RuntimePort

Function .onInit
  ReadEnvStr $0 "DF_PORTABLE_HOME"
  ${If} $0 != ""
    StrCpy $TargetDir $0
  ${Else}
    ReadEnvStr $TargetDir "LOCALAPPDATA"
    ${If} $TargetDir == ""
      StrCpy $TargetDir "$PROFILE"
    ${EndIf}
    StrCpy $TargetDir "$TargetDir\DeepFlowDashboard"
  ${EndIf}
  ReadEnvStr $Port "PORT"
  ${If} $Port == ""
    StrCpy $Port "8787"
  ${EndIf}
  ; 只把纯数字合法端口用于 PowerShell 探测；真正启动时 launcher 还会再次校验。
  IntOp $0 $Port + 0
  ${If} $0 < 1
  ${OrIf} $0 > 65535
    StrCpy $Port "8787"
  ${Else}
    StrCpy $Port "$0"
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
  ${AndIf} ${FileExists} "$TargetDir\python\python.exe"
  ${AndIf} ${FileExists} "$TargetDir\server.py"
  ${AndIf} ${FileExists} "$TargetDir\windows\portable_launcher.py"
  ${AndIf} ${FileExists} "$TargetDir\static\index.html"
    Goto after_extract
  ${EndIf}

  ; 旧版正在运行时 python.exe / python312.dll 被占用，直接覆盖会失败。新版本把
  ; 实际运行端口写入 portable.port，升级前优先读取；旧版没有该文件时回退到 PORT。
  StrCpy $RuntimePort "$Port"
  ${If} ${FileExists} "$TargetDir\portable.port"
    ClearErrors
    FileOpen $0 "$TargetDir\portable.port" r
    ${IfNot} ${Errors}
      FileRead $0 $RuntimePort
      FileClose $0
      IntOp $0 $RuntimePort + 0
      ${If} $0 >= 1
      ${AndIf} $0 <= 65535
        StrCpy $RuntimePort "$0"
      ${Else}
        StrCpy $RuntimePort "$Port"
      ${EndIf}
    ${EndIf}
  ${EndIf}
  ${If} ${FileExists} "$TargetDir\python\python.exe"
    nsExec::ExecToStack 'powershell.exe -NoProfile -NonInteractive -Command "if (Get-NetTCPConnection -LocalPort $RuntimePort -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"'
    Pop $0
    Pop $1
    ${If} $0 == "0"
      MessageBox MB_ICONEXCLAMATION|MB_OK "检测到旧版 DeepFlow Dashboard 正在运行（端口 $RuntimePort）。$\r$\n$\r$\n已为你打开现有页面。请关闭旧版的命令行窗口，再重新运行本程序完成升级；配置和数据不会受影响。"
      ExecShell "open" "http://127.0.0.1:$RuntimePort/"
      Goto done
    ${EndIf}
  ${EndIf}

  CreateDirectory "$TargetDir"
  SetOutPath "$TargetDir"
  File /r /x settings.json.example /x environments.json.example "${APP_SRC}*.*"
  FileOpen $0 "$TargetDir\portable.version" w
  FileWrite $0 "${VERSION}"
  FileClose $0
  Delete "$TargetDir\settings.json.example"
  Delete "$TargetDir\environments.json.example"
  Delete "$TargetDir\portable.port"
  Delete "$TargetDir\portable.runtime.json"

  after_extract:
  CreateDirectory "$TargetDir\data"
  SetOutPath "$TargetDir\data"
  IfFileExists "$TargetDir\data\settings.json" settings_ready
    File /oname=settings.json "${APP_SRC}settings.json.example"
  settings_ready:
  IfFileExists "$TargetDir\data\environments.json" env_ready
    File /oname=environments.json "${APP_SRC}environments.json.example"
  env_ready:
  SetOutPath "$TargetDir"
  ExecShell "open" "$TargetDir\start.bat"

  done:
SectionEnd
