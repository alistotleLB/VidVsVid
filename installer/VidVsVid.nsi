; VidVsVid installer (NSIS 3, Modern UI 2). Built by build_portable.ps1, which passes:
;   /DVERSION=2.4.0  /DSRCDIR=<dist\VidVsVid>  /DOUTFILE=<...Setup.exe>  /DART=<folder with the two .bmp>  /DICON=<.ico>
;
; Installs for the current user only (no administrator prompt), into %LOCALAPPDATA%\Programs\VidVsVid, so the app
; can update itself: it downloads this installer and runs it with  /S /UPDATE  - silent, waits for the app to
; close, replaces it, opens it again. The file VidVsVid.installed next to the exe tells the app it was installed
; (settings then live in %LOCALAPPDATA%\VidVsVid and updates install themselves).

Unicode true
ManifestDPIAware true
!include MUI2.nsh
!include LogicLib.nsh
!include FileFunc.nsh

!define APP "VidVsVid"
!define EXE "VidVsVid.exe"
!define UNINST "Uninstall VidVsVid.exe"
!define MARKER "VidVsVid.installed"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\VidVsVid"
!define APPKEY "Software\VidVsVid"
!define REPO "https://github.com/alistotleLB/VidVsVid"

Name "${APP}"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\${APP}"
InstallDirRegKey HKCU "${APPKEY}" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "${APP} ${VERSION}"
ShowInstDetails nevershow
ShowUninstDetails nevershow

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APP}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "${APP} installer"
VIAddVersionKey "CompanyName" "Ali Chehade Farhat"
VIAddVersionKey "LegalCopyright" "Ali Chehade Farhat"

Var Update     ; 1 when started by the app with /UPDATE

; ---------------------------------------------------------------- look: the About window's near-black and the logo
!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_BGCOLOR "090B0F"
!define MUI_TEXTCOLOR "EEF1F6"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${ART}\installer-side.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "${ART}\installer-side.bmp"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_RIGHT
!define MUI_HEADERIMAGE_BITMAP "${ART}\installer-header.bmp"
!define MUI_HEADERIMAGE_UNBITMAP "${ART}\installer-header.bmp"
!define MUI_ABORTWARNING
!define MUI_ABORTWARNING_TEXT "Stop installing VidVsVid? Nothing has been changed yet."

; ---------------------------------------------------------------- pages
!define MUI_WELCOMEPAGE_TITLE "Welcome to VidVsVid"
!define MUI_WELCOMEPAGE_TEXT "VidVsVid shows up to three versions of a video side by side and tells you which one looks better.$\r$\n$\r$\nThis puts VidVsVid ${VERSION} on your computer. It takes about a minute and needs no administrator rights.$\r$\n$\r$\nIf VidVsVid is open, close it first."
!insertmacro MUI_PAGE_WELCOME
!define MUI_DIRECTORYPAGE_TEXT_TOP "VidVsVid goes in this folder. Most people keep it as it is."
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "VidVsVid is ready"
!define MUI_FINISHPAGE_TEXT "You'll find VidVsVid in the Start menu.$\r$\n$\r$\nIt checks for new versions when it starts and offers to update itself when one is out."
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "Open VidVsVid"
!define MUI_FINISHPAGE_SHOWREADME ""
!define MUI_FINISHPAGE_SHOWREADME_TEXT "Put a shortcut on the desktop"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION DesktopShortcut
!insertmacro MUI_PAGE_FINISH

!define MUI_UNCONFIRMPAGE_TEXT_TOP "VidVsVid will be removed from this folder. Your settings stay, in case you install it again."
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

; ---------------------------------------------------------------- helpers
; Wait until VidVsVid.exe in the install folder is closed (a running exe can't be deleted). Started by the app's
; "Restart to update", the app is closing: wait quietly up to a minute. Started by hand: ask straight away.
!macro WAIT_FOR_APP un
Function ${un}WaitForApp
  StrCpy $R1 0
  ${Do}
    ${IfNot} ${FileExists} "$INSTDIR\${EXE}"
      ${Break}
    ${EndIf}
    ClearErrors
    Delete "$INSTDIR\${EXE}"
    ${IfNot} ${Errors}
      ${Break}
    ${EndIf}
    ${If} ${Silent}
      ${If} $R1 >= 120
        SetErrorLevel 2
        Quit
      ${EndIf}
    ${Else}
      MessageBox MB_RETRYCANCEL|MB_ICONINFORMATION "VidVsVid is open. Close it, then click Retry." IDRETRY +3
      SetErrorLevel 2
      Quit
    ${EndIf}
    Sleep 500
    IntOp $R1 $R1 + 1
  ${Loop}
  Sleep 500                ; FFmpeg helpers the app started may take a moment longer to let go of their files
FunctionEnd
!macroend
!insertmacro WAIT_FOR_APP ""
!insertmacro WAIT_FOR_APP "un."

; The program's own files only. Never RMDir /r $INSTDIR: the folder can be one the user chose with other things in it.
!macro REMOVE_APP_FILES
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\lib"
  RMDir /r "$INSTDIR\bin"
  RMDir /r "$INSTDIR\licenses"
  Delete "$INSTDIR\${EXE}"
  Delete "$INSTDIR\User guide.md"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\THIRD-PARTY-NOTICES.md"
  RMDir "$INSTDIR\data"
!macroend

Function .onInit
  StrCpy $Update 0
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/UPDATE" $R2
  ${IfNot} ${Errors}
    StrCpy $Update 1
  ${EndIf}
FunctionEnd

Function DesktopShortcut
  CreateShortcut "$DESKTOP\${APP}.lnk" "$INSTDIR\${EXE}"
FunctionEnd

; ---------------------------------------------------------------- install
Section "VidVsVid"
!ifdef PREVIEW                ; tools\installer_look.py: show the pages, change nothing on this computer
  Sleep 2500
!else
  SetOutPath "$INSTDIR"
  Call WaitForApp
  ${If} ${FileExists} "$INSTDIR\${MARKER}"        ; an earlier version is here: take its files away first,
    !insertmacro REMOVE_APP_FILES                 ; a newer one can have fewer
  ${EndIf}
  File /r "${SRCDIR}\*"
  FileOpen $0 "$INSTDIR\${MARKER}" w
  FileWrite $0 "Installed by VidVsVid-Setup.exe ${VERSION}. The app updates itself while this file is here.$\r$\n"
  FileClose $0
  WriteUninstaller "$INSTDIR\${UNINST}"

  CreateShortcut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${APPKEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${UNKEY}" "Publisher" "Ali Chehade Farhat"
  WriteRegStr HKCU "${UNKEY}" "URLInfoAbout" "${REPO}"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\${UNINST}"'
  WriteRegStr HKCU "${UNKEY}" "QuietUninstallString" '"$INSTDIR\${UNINST}" /S'
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNKEY}" "EstimatedSize" "$0"
!endif
SectionEnd

Function .onInstSuccess
  ${If} $Update == 1                 ; updated from inside the app: open it again, as "Restart to update" promised
    Exec '"$INSTDIR\${EXE}"'
  ${EndIf}
FunctionEnd

; ---------------------------------------------------------------- uninstall
Section "Uninstall"
  ExecWait '"$INSTDIR\${EXE}" --unregister-shell'   ; the Explorer "Compare" entry, if it points at this copy
  Call un.WaitForApp
  !insertmacro REMOVE_APP_FILES
  Delete "$INSTDIR\${MARKER}"
  Delete "$INSTDIR\${UNINST}"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "$DESKTOP\${APP}.lnk"
  DeleteRegKey HKCU "${UNKEY}"
  DeleteRegKey HKCU "${APPKEY}"
SectionEnd
