Unicode true
!include "MUI2.nsh"
!define APPNAME "SouzaPaper"
!define VERSION "5.7.5"
Name "${APPNAME}"
OutFile "..\dist\SouzaPaper Setup ${VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\${APPNAME}"
RequestExecutionLevel user
SetCompressor /SOLID lzma
!define MUI_ICON "icon.ico"
!define MUI_UNICON "icon.ico"
!define MUI_FINISHPAGE_RUN "$INSTDIR\SouzaPaper.exe"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "PortugueseBR"
Section "Install"
  nsExec::Exec 'taskkill /F /IM SouzaPaper.exe'
  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\_internal"
  File /r "dist\SouzaPaper\*.*"
  Delete "$DESKTOP\SouzaPaper.lnk"
  CreateShortcut "$DESKTOP\SouzaPaper.lnk" "$INSTDIR\SouzaPaper.exe" "" "$INSTDIR\SouzaPaper.exe" 0
  CreateDirectory "$SMPROGRAMS\SouzaPaper"
  CreateShortcut "$SMPROGRAMS\SouzaPaper\SouzaPaper.lnk" "$INSTDIR\SouzaPaper.exe" "" "$INSTDIR\SouzaPaper.exe" 0
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
  WriteUninstaller "$INSTDIR\Desinstalar.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SouzaPaper" "DisplayName" "SouzaPaper"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SouzaPaper" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SouzaPaper" "DisplayIcon" "$INSTDIR\SouzaPaper.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SouzaPaper" "UninstallString" "$INSTDIR\Desinstalar.exe"
SectionEnd
Section "Uninstall"
  nsExec::Exec 'taskkill /F /IM SouzaPaper.exe'
  Delete "$DESKTOP\SouzaPaper.lnk"
  RMDir /r "$SMPROGRAMS\SouzaPaper"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\SouzaPaper"
SectionEnd
Function .onInstSuccess
  IfSilent 0 +2
  Exec '"$INSTDIR\SouzaPaper.exe"'
FunctionEnd
