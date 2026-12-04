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
BrandingText " "            ; the version is on the Welcome page; a grey line of small print here only adds noise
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
; Every page is dark, frame and buttons included (DarkFrame / DarkPage below): Windows draws the button bar,
; the inner pages, buttons, ticks and the progress bar light unless told otherwise.
!define GROUND "090B0F"     ; about.GROUND
!define FIELD "151920"      ; theme.PANEL: the folder box
!define TXT "EEF1F6"        ; about.BRIGHT
!define SOFT "8A94A5"       ; about.SOFT
!define YELLOW_BGR 0x3DC5FD ; theme.BRAND_YELLOW (#FDC53D) as Windows wants it, blue-green-red: the progress bar
!define TRACK_BGR 0x392D26  ; theme.BORDER (#262D39): the progress bar's empty part
!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_BGCOLOR "${GROUND}"
!define MUI_TEXTCOLOR "${TXT}"
!define MUI_CUSTOMFUNCTION_GUIINIT DarkFrame
!define MUI_CUSTOMFUNCTION_UNGUIINIT un.DarkFrame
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
!define MUI_PAGE_CUSTOMFUNCTION_SHOW HideLines
!insertmacro MUI_PAGE_WELCOME
!define MUI_PAGE_HEADER_TEXT "Where to put VidVsVid"
!define MUI_PAGE_HEADER_SUBTEXT "Most people keep the folder as it is."
!define MUI_DIRECTORYPAGE_TEXT_TOP " "
!define MUI_DIRECTORYPAGE_TEXT_DESTINATION " "
!define MUI_PAGE_CUSTOMFUNCTION_SHOW DarkPage
!insertmacro MUI_PAGE_DIRECTORY
!define MUI_PAGE_HEADER_TEXT "Installing VidVsVid"
!define MUI_PAGE_HEADER_SUBTEXT "This takes about a minute."
!define MUI_PAGE_CUSTOMFUNCTION_SHOW DarkPage
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "VidVsVid is ready"
!define MUI_FINISHPAGE_TEXT "You'll find VidVsVid in the Start menu.$\r$\n$\r$\nIt checks for new versions when it starts and offers to update itself when one is out."
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "Open VidVsVid"
!define MUI_FINISHPAGE_SHOWREADME ""
!define MUI_FINISHPAGE_SHOWREADME_TEXT "Put a shortcut on the desktop"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION DesktopShortcut
!define MUI_PAGE_CUSTOMFUNCTION_SHOW FinishShow
!insertmacro MUI_PAGE_FINISH

!define MUI_PAGE_HEADER_TEXT "Remove VidVsVid"
!define MUI_PAGE_HEADER_SUBTEXT "Your settings stay, in case you install it again."
!define MUI_UNCONFIRMPAGE_TEXT_TOP "VidVsVid will be removed from this folder."
!define MUI_UNCONFIRMPAGE_TEXT_LOCATION " "
!define MUI_PAGE_CUSTOMFUNCTION_SHOW un.DarkPage
!insertmacro MUI_UNPAGE_CONFIRM
!define MUI_PAGE_HEADER_TEXT "Removing VidVsVid"
!define MUI_PAGE_HEADER_SUBTEXT "This takes a few seconds."
!define MUI_PAGE_CUSTOMFUNCTION_SHOW un.DarkPage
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

; ---------------------------------------------------------------- the dark look
!macro DARK_UI un
Function ${un}DarkFrame                          ; once, for the window around the pages
  SetCtlColors $HWNDPARENT ${TXT} ${GROUND}
  System::Call '*(i 1)p.r1'                      ; a dark title bar (DWMWA_USE_IMMERSIVE_DARK_MODE)
  System::Call 'dwmapi::DwmSetWindowAttribute(p $HWNDPARENT, i 20, p r1, i 4)'
  System::Free $1
  ${ForEach} $1 1 3 + 1                          ; Next/Install/Finish, Cancel, Back
    GetDlgItem $0 $HWNDPARENT $1
    System::Call 'uxtheme::SetWindowTheme(p r0, w "DarkMode_Explorer", p 0)'
  ${Next}
FunctionEnd

Function ${un}HideLines                          ; every page: Modern UI shows these again on each page
  ${ForEach} $1 1035 1036 + 1                    ; the etched lines above the buttons and under the header
    GetDlgItem $0 $HWNDPARENT $1
    ShowWindow $0 ${SW_HIDE}
  ${Next}
  ${ForEach} $1 1044 1045 + 1                    ; the Welcome / Finish pages' own line
    GetDlgItem $0 $HWNDPARENT $1
    ShowWindow $0 ${SW_HIDE}
  ${Next}
  GetDlgItem $0 $HWNDPARENT 1028                 ; the (empty) branding text and its shadow
  ShowWindow $0 ${SW_HIDE}
  GetDlgItem $0 $HWNDPARENT 1256
  ShowWindow $0 ${SW_HIDE}
FunctionEnd

Function ${un}DarkPage                           ; the inner pages (folder, installing, remove)
  Call ${un}HideLines
  FindWindow $1 "#32770" "" $HWNDPARENT
  SetCtlColors $1 ${TXT} ${GROUND}
  FindWindow $2 "" "" $1
  ${DoWhile} $2 <> 0
    SetCtlColors $2 ${TXT} ${GROUND}
    FindWindow $2 "" "" $1 $2
  ${Loop}
  ${ForEach} $3 1023 1024 + 1                    ; Space required / available: small print
    GetDlgItem $0 $1 $3
    SetCtlColors $0 ${SOFT} ${GROUND}
  ${Next}
  GetDlgItem $0 $1 1020                          ; the "Destination folder" frame: Windows draws its words black
  ${If} $0 <> 0
    ShowWindow $0 ${SW_HIDE}
    GetDlgItem $0 $1 1006                        ; and the folder box moves up into the empty top of the page
    Call ${un}TopOf                              ; (where the intro text was: the header says it now)
    Pop $6
    ShowWindow $0 ${SW_HIDE}
    GetDlgItem $0 $1 1019
    Call ${un}TopOf
    Pop $7
    IntOp $7 $7 - $6
    IntOp $7 $7 - 12                             ; how far up
    GetDlgItem $0 $1 1019                        ; folder box, Browse, space required / available
    Call ${un}MoveUp
    GetDlgItem $0 $1 1001
    Call ${un}MoveUp
    GetDlgItem $0 $1 1023
    Call ${un}MoveUp
    GetDlgItem $0 $1 1024
    Call ${un}MoveUp
  ${EndIf}
  GetDlgItem $0 $1 1019                          ; the folder box
  SetCtlColors $0 ${TXT} ${FIELD}
  System::Call 'uxtheme::SetWindowTheme(p r0, w "DarkMode_CFD", p 0)'
  GetDlgItem $0 $1 1001                          ; Browse
  System::Call 'uxtheme::SetWindowTheme(p r0, w "DarkMode_Explorer", p 0)'
  GetDlgItem $0 $1 1004                          ; the progress bar: the one yellow on a dark track
  ${If} $0 <> 0
    System::Call 'uxtheme::SetWindowTheme(p r0, w "", w "")'
    SendMessage $0 0x0409 0 ${YELLOW_BGR}        ; PBM_SETBARCOLOR
    SendMessage $0 0x2001 0 ${TRACK_BGR}         ; PBM_SETBKCOLOR
  ${EndIf}
FunctionEnd

Function ${un}TopOf                              ; control $0 -> its top edge inside page $1, on the stack
  System::Call '*(i,i,i,i)p.r5'
  System::Call 'user32::GetWindowRect(p r0, p r5)'
  System::Call 'user32::MapWindowPoints(p 0, p r1, p r5, i 2)'
  System::Call '*$5(i,i.r4)'
  System::Free $5
  Push $4
FunctionEnd

Function ${un}MoveUp                             ; control $0 on page $1 up by $7 pixels
  System::Call '*(i,i,i,i)p.r5'
  System::Call 'user32::GetWindowRect(p r0, p r5)'
  System::Call 'user32::MapWindowPoints(p 0, p r1, p r5, i 2)'
  System::Call '*$5(i.r8,i.r9)'
  System::Free $5
  IntOp $9 $9 - $7
  System::Call 'user32::SetWindowPos(p r0, p 0, i r8, i r9, i 0, i 0, i 0x15)'   ; NOSIZE|NOZORDER|NOACTIVATE
FunctionEnd
!macroend
!insertmacro DARK_UI ""
!insertmacro DARK_UI "un."

; The Finish page's ticks: Windows draws a ticked box's words in black whatever the page colour, so the box keeps
; its words (for screen readers) but is cut down to the box, and a light label beside it says them and ticks it.
Var RunLabel
Var DeskLabel
!macro TICK_LABEL box var
  System::Call '*(i,i,i,i)p.r5'
  System::Call 'user32::GetWindowRect(p ${box}, p r5)'
  System::Call 'user32::MapWindowPoints(p 0, p $mui.FinishPage, p r5, i 2)'
  System::Call '*$5(i.r6,i.r7,i.r8,i.r9)'
  System::Free $5
  IntOp $9 $9 - $7                               ; height
  IntOp $4 $9 - 2                                ; the box alone, none of its words
  System::Call 'user32::SetWindowPos(p ${box}, p 0, i 0, i 0, i r4, i r9, i 0x16)'
  System::Call 'user32::GetWindowText(p ${box}, w .r3, i 256)'
  IntOp $4 $4 + 8
  IntOp $6 $6 + $4                               ; label's left
  IntOp $8 $8 - $6                               ; label's width
  ${NSD_CreateLabel} $6 $7 $8 $9 "$3"
  Pop ${var}
  SetCtlColors ${var} ${TXT} ${GROUND}
  System::Call 'uxtheme::SetWindowTheme(p ${box}, w "DarkMode_Explorer", p 0)'
!macroend

Function FinishShow
  Call HideLines
  !insertmacro TICK_LABEL $mui.FinishPage.Run $RunLabel
  ${NSD_OnClick} $RunLabel ToggleRun
  !insertmacro TICK_LABEL $mui.FinishPage.ShowReadme $DeskLabel
  ${NSD_OnClick} $DeskLabel ToggleDesk
FunctionEnd

!macro TOGGLE box
  ${NSD_GetState} ${box} $0
  ${If} $0 == ${BST_CHECKED}
    ${NSD_Uncheck} ${box}
  ${Else}
    ${NSD_Check} ${box}
  ${EndIf}
!macroend
Function ToggleRun
  !insertmacro TOGGLE $mui.FinishPage.Run
FunctionEnd
Function ToggleDesk
  !insertmacro TOGGLE $mui.FinishPage.ShowReadme
FunctionEnd

Function DesktopShortcut
  CreateShortcut "$DESKTOP\${APP}.lnk" "$INSTDIR\${EXE}"
FunctionEnd

; ---------------------------------------------------------------- install
Section "VidVsVid"
!ifdef PREVIEW                ; tools\installer_look.py: show the pages, change nothing on this computer
  Sleep 500                   ; in steps, so the progress bar moves
  Sleep 500
  Sleep 500
  Sleep 500
  Sleep 500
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
