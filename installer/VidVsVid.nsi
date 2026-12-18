; VidVsVid installer (NSIS 3, Modern UI 2). Built by build_portable.ps1, which passes:
;   /DVERSION=2.4.0  /DSRCDIR=<dist\VidVsVid>  /DOUTFILE=<...Setup.exe>  /DART=<folder with the two .bmp>  /DICON=<.ico>
;
; Installs for the current user only (no administrator prompt), into %LOCALAPPDATA%\Programs\VidVsVid, so the app
; can update itself: it downloads this installer and runs it with  /S /UPDATE  - silent, waits for the app to
; close, replaces it, opens it again. The file VidVsVid.installed next to the exe tells the app it was installed
; (settings then live in %LOCALAPPDATA%\VidVsVid and updates install themselves).
;
; VidVsVid.files, also next to the exe, lists every file and folder this installer brought (file-list.ps1 makes it
; while compiling). Updating and removing touch only what that list names: the folder can hold other things. Versions
; 2.4.0 and 2.4.1 came without a list: files-2.4.txt is theirs, read from the released packages.
; An update unpacks everything into VidVsVid-new first, then swaps the files; if anything fails, or the computer goes
; off halfway, the old ones go back. Someone's own file with the name of a new one ends up in "Kept files".
;
; Extra switches for tests only:  /DPREVIEW  pages without installing;  /DFILESONLY  the file work alone, no registry,
; no shortcuts, nothing started (tests\test_review_engine.py);  /DNEEDKB=<n>  pretend it needs that much space;
; /DLEGACY=<file>  another list than files-2.4.txt.

Unicode true
ManifestDPIAware true
!include MUI2.nsh
!include LogicLib.nsh
!include FileFunc.nsh
!include TextFunc.nsh

!define APP "VidVsVid"
!define EXE "VidVsVid.exe"
!define UNINST "Uninstall VidVsVid.exe"
!define MARKER "VidVsVid.installed"
!define FILES "VidVsVid.files"
!define NEW "$NewDir"                    ; <install folder>\VidVsVid-new: the new version while it is unpacked
!define OLD "$OldDir"                    ; <install folder>\VidVsVid-old: the old one while the files are swapped
!define OURS "VidVsVid.temp"             ; in both: this installer made the folder, so it may delete it
!define DONE "VidVsVid.swapped"          ; in OLD: every new file is in its place, there is no way back any more
!define KEPT "Kept files"
!ifndef LEGACY
!define LEGACY "${__FILEDIR__}\files-2.4.txt"
!endif
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\VidVsVid"
!define APPKEY "Software\VidVsVid"
!define REPO "https://github.com/alistotleLB/VidVsVid"

Name "${APP}"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Programs\${APP}"
!ifndef FILESONLY
InstallDirRegKey HKCU "${APPKEY}" "InstallDir"
!endif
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
Var Fresh      ; 1 when VidVsVid was not in the chosen folder before
Var Failed     ; 1 once a file could not be put in its place
Var Stuck      ; 1 once a file could not be put back or deleted
Var NewDir
Var OldDir

!ifndef PREVIEW
!tempfile LIST
!system 'powershell -NoProfile -ExecutionPolicy Bypass -File "${__FILEDIR__}\file-list.ps1" -Source "${SRCDIR}" -Out "${LIST}"' = 0
!endif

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
; Wait until VidVsVid.exe in the install folder is closed (a running exe can't be opened for writing; nothing is
; written). Started by the app's "Restart to update", the app is closing: wait quietly up to a minute. Started by
; hand: ask straight away.
!macro WAIT_FOR_APP un
Function ${un}WaitForApp
  StrCpy $R1 0
  ${Do}
    ${IfNot} ${FileExists} "$INSTDIR\${EXE}"
      ${Break}
    ${EndIf}
    ClearErrors
    FileOpen $R3 "$INSTDIR\${EXE}" a
    ${IfNot} ${Errors}
      FileClose $R3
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

; The next line of the list open in $R4 -> ${out}, without its line end; "" after the last one.
!macro NEXT_LINE out
  ClearErrors
  FileRead $R4 ${out}
  ${If} ${Errors}
    StrCpy ${out} ""
  ${Else}
    ${TrimNewLines} ${out} ${out}
  ${EndIf}
!macroend
!define NextLine "!insertmacro NEXT_LINE"

; Make an empty file.
!macro TOUCH file
  FileOpen $R4 "${file}" w
  FileClose $R4
!macroend
!define Touch "!insertmacro TOUCH"

!macro FILE_LIST un
; Where $NewDir and $OldDir are: a folder of that name this installer made, or a name nobody uses yet.
Function ${un}TempFolders
  StrCpy $R5 "$INSTDIR\VidVsVid-new"
  Call ${un}OursOrFree
  StrCpy $NewDir $R5
  StrCpy $R5 "$INSTDIR\VidVsVid-old"
  Call ${un}OursOrFree
  StrCpy $OldDir $R5
FunctionEnd

Function ${un}OursOrFree                          ; $R5 -> itself, or with -2, -3... when that folder is someone else's
  StrCpy $R2 $R5
  StrCpy $R3 1
  ${Do}
    ${IfNot} ${FileExists} "$R5"
    ${OrIf} ${FileExists} "$R5\${OURS}"
      ${Break}
    ${EndIf}
    IntOp $R3 $R3 + 1
    StrCpy $R5 "$R2-$R3"
  ${Loop}
FunctionEnd

; Delete the files (not the folders) named in list $R6 from folder $R7. Sets $Stuck when one stays.
Function ${un}DeleteListed
  ClearErrors
  FileOpen $R4 "$R6" r
  ${Do}
    ${NextLine} $R0
    ${If} $R0 == ""
      ${Break}
    ${EndIf}
    StrCpy $R1 $R0 1 -1
    ${If} $R1 != "\"
      Delete "$R7\$R0"
      ${If} ${FileExists} "$R7\$R0"
        StrCpy $Stuck 1
      ${EndIf}
    ${EndIf}
  ${Loop}
  FileClose $R4
FunctionEnd

; Remove the folders named in list $R6 from folder $R7, inner ones first, and only when nothing is left in them.
Function ${un}RemoveEmptyFolders
  Push ""
  ClearErrors
  FileOpen $R4 "$R6" r
  ${Do}
    ${NextLine} $R0                               ; (a list that isn't there reads as an empty one)
    ${If} $R0 == ""
      ${Break}
    ${EndIf}
    StrCpy $R1 $R0 1 -1
    ${If} $R1 == "\"
      Push $R0
    ${EndIf}
  ${Loop}
  FileClose $R4
  ${Do}
    Pop $R0
    ${If} $R0 == ""
      ${Break}
    ${EndIf}
    RMDir "$R7\$R0"
  ${Loop}
FunctionEnd
!macroend
!insertmacro FILE_LIST ""
!insertmacro FILE_LIST "un."

; Never install among someone else's files: a folder with things in it that isn't a VidVsVid folder gets a VidVsVid
; folder inside it.
Function OwnFolder
  ${Do}
    ${If} ${FileExists} "$INSTDIR\${MARKER}"
      ${Break}
    ${EndIf}
    FindFirst $R0 $R1 "$INSTDIR\*"
    ${Do}
      ${If} $R1 != "."
      ${AndIf} $R1 != ".."
        ${Break}
      ${EndIf}
      FindNext $R0 $R1
    ${Loop}
    FindClose $R0
    ${If} $R1 == ""
      ${Break}
    ${EndIf}
    StrCpy $INSTDIR "$INSTDIR\${APP}"
  ${Loop}
FunctionEnd

; Enough room for a whole second copy (it is unpacked next to the old one)? Says so and stops when there isn't.
Function NeedSpace
!ifdef NEEDKB
  StrCpy $R0 ${NEEDKB}
!else
  SectionGetSize 0 $R0                            ; the one section, in KB
  IntOp $R0 $R0 + 30720
!endif
  ${GetRoot} "$INSTDIR" $R1
  ClearErrors
  ${DriveSpace} "$R1\" "/D=F /S=K" $R2
  ${If} ${Errors}
    Return                                        ; (a network folder may not tell: unpacking first keeps it safe)
  ${EndIf}
  System::Int64Op $R2 < $R0                       ; free space in KB outgrows NSIS's own 32-bit numbers
  Pop $R3
  ${If} $R3 == 1
    IntOp $R0 $R0 / 1024
    StrCpy $R4 "There isn't enough free space on drive $R1. VidVsVid needs $R0 MB to install. Nothing was changed.$\r$\n$\r$\nFree some space, then try again."
    Call Stop
  ${EndIf}
FunctionEnd

; Give up with the message in $R4. Quiet for a silent install, unless the app started it and someone is waiting.
Function Stop
  DetailPrint "$R4"
  ${If} ${Silent}
  ${AndIf} $Update == 0
    Goto quiet
  ${EndIf}
  MessageBox MB_OK|MB_ICONEXCLAMATION "$R4"
  quiet:
  SetErrorLevel 2
  Abort
FunctionEnd

; Move one file out of the way: $R0, relative -> VidVsVid-old. Sets $Failed.
Function PutAside
  ${IfNot} ${FileExists} "$INSTDIR\$R0"
    Return
  ${EndIf}
  ${GetParent} "${OLD}\$R0" $R2
  CreateDirectory "$R2"
  ClearErrors
  Rename "$INSTDIR\$R0" "${OLD}\$R0"
  ${If} ${Errors}
    Sleep 1500                                    ; a virus scanner or a closing helper may still hold it
    ClearErrors
    Rename "$INSTDIR\$R0" "${OLD}\$R0"
    ${If} ${Errors}
      StrCpy $Failed 1
    ${EndIf}
  ${EndIf}
FunctionEnd

; Swap: every file of the old version aside, every file of the new one in its place. Renaming on one drive needs
; no space. $Failed is 1 when something didn't work; UndoSwap then puts everything back, FinishSwap tidies up else.
Function Swap
  StrCpy $Failed 0
  CreateDirectory "${OLD}"
  ${Touch} "${OLD}\${OURS}"
  ${If} ${FileExists} "$INSTDIR\${FILES}"
    CopyFiles /SILENT "$INSTDIR\${FILES}" "${OLD}\${FILES}"
    FileOpen $R4 "${OLD}\${FILES}" r
    ${Do}
      ${NextLine} $R0
      ${If} $R0 == ""
        ${Break}
      ${EndIf}
      StrCpy $R1 $R0 1 -1
      ${If} $R1 != "\"
        Call PutAside
      ${EndIf}
    ${LoopUntil} $Failed == 1
    FileClose $R4
    ${If} $Failed == 1
      Return
    ${EndIf}
  ${EndIf}
  FileOpen $R4 "${NEW}\${FILES}" r
  ${Do}
    ${NextLine} $R0
    ${If} $R0 == ""
      ${Break}
    ${EndIf}
    StrCpy $R1 $R0 1 -1
    ${If} $R1 == "\"
      CreateDirectory "$INSTDIR\$R0"
    ${Else}
      Call PutAside                               ; something of the same name the old list didn't know: the user's
      ClearErrors
      Rename "${NEW}\$R0" "$INSTDIR\$R0"
      ${If} ${Errors}
        StrCpy $Failed 1
      ${EndIf}
    ${EndIf}
  ${LoopUntil} $Failed == 1
  FileClose $R4
  ${If} $Failed == 0
    ${Touch} "${OLD}\${DONE}"
  ${EndIf}
FunctionEnd

; After a swap that worked: the new list, the old files gone. Can be run again when it was cut short.
Function FinishSwap
  StrCpy $Stuck 0
  ${If} ${FileExists} "${NEW}\${FILES}"
    CopyFiles /SILENT "${NEW}\${FILES}" "$INSTDIR\${FILES}"
  ${EndIf}
  StrCpy $R6 "${OLD}\${FILES}"
  StrCpy $R7 "$INSTDIR"
  Call RemoveEmptyFolders                         ; folders only the old version had
  StrCpy $R7 "${OLD}"
  Call DeleteListed
  ${If} $Stuck == 0                               ; (else the next install finishes it)
    Call RemoveEmptyFolders
    StrCpy $R6 "$INSTDIR\${FILES}"
    Call RemoveEmptyFolders
    Delete "${OLD}\${FILES}"
    Delete "${OLD}\${DONE}"
    Delete "${OLD}\${OURS}"
    RMDir "${OLD}"
    ${If} ${FileExists} "${OLD}"                  ; what is left was never ours: kept, under a name that says so
      StrCpy $R3 1
      StrCpy $R5 "$INSTDIR\${KEPT}"
      ${DoWhile} ${FileExists} "$R5"
        IntOp $R3 $R3 + 1
        StrCpy $R5 "$INSTDIR\${KEPT} $R3"
      ${Loop}
      Rename "${OLD}" "$R5"
    ${EndIf}
  ${EndIf}
  RMDir /r "${NEW}"
FunctionEnd

; Put the old version back exactly as it was. Can be run again: new files go back into VidVsVid-new, so one that is
; there was never moved in, or is out already. VidVsVid-old goes only when every file is back.
Function UndoSwap
  StrCpy $Stuck 0
  ClearErrors
  FileOpen $R4 "${NEW}\${FILES}" r
  ${Do}
    ${NextLine} $R0
    ${If} $R0 == ""
      ${Break}
    ${EndIf}
    StrCpy $R1 $R0 1 -1
    ${If} $R1 != "\"
    ${AndIfNot} ${FileExists} "${NEW}\$R0"
    ${AndIf} ${FileExists} "$INSTDIR\$R0"
      ClearErrors
      Rename "$INSTDIR\$R0" "${NEW}\$R0"
      ${If} ${Errors}
        StrCpy $Stuck 1
      ${EndIf}
    ${EndIf}
  ${Loop}
  FileClose $R4
  StrCpy $R6 "${NEW}\${FILES}"
  StrCpy $R7 "$INSTDIR"
  Call RemoveEmptyFolders
  Call BringBack                                  ; the user's files that only the new list names
  StrCpy $R6 "${OLD}\${FILES}"
  Call BringBack
  ${If} $Stuck == 1
    Return
  ${EndIf}
  StrCpy $R7 "${OLD}"
  Call RemoveEmptyFolders
  StrCpy $R6 "${NEW}\${FILES}"
  Call RemoveEmptyFolders
  Delete "${OLD}\${FILES}"
  Delete "${OLD}\${OURS}"
  RMDir "${OLD}"
FunctionEnd

Function BringBack                                ; everything in list $R6 that waits in VidVsVid-old
  ClearErrors
  FileOpen $R4 "$R6" r
  ${Do}
    ${NextLine} $R0
    ${If} $R0 == ""
      ${Break}
    ${EndIf}
    StrCpy $R1 $R0 1 -1
    ${If} $R1 == "\"
      ${If} ${FileExists} "${OLD}\$R0*.*"
        CreateDirectory "$INSTDIR\$R0"
      ${EndIf}
    ${ElseIf} ${FileExists} "${OLD}\$R0"
      ${GetParent} "$INSTDIR\$R0" $R2
      CreateDirectory "$R2"
      ${IfNot} ${FileExists} "${NEW}\${FILES}"    ; (the new list is lost: what is in the way can't be told, keep it)
      ${AndIf} ${FileExists} "$INSTDIR\$R0"
        Rename "$INSTDIR\$R0" "$INSTDIR\$R0.kept"
      ${EndIf}
      ClearErrors
      Rename "${OLD}\$R0" "$INSTDIR\$R0"
      ${If} ${Errors}
        StrCpy $Stuck 1
      ${EndIf}
    ${EndIf}
  ${Loop}
  FileClose $R4
FunctionEnd

; An earlier install that was cut short in the folder chosen now: finish it or undo it.
Function Recover
  Call TempFolders
  ${If} ${FileExists} "${OLD}\${DONE}"
    Call FinishSwap
  ${ElseIf} ${FileExists} "${OLD}"
    Call UndoSwap
    ${If} $Stuck == 1
      Call NotBack
    ${EndIf}
  ${EndIf}
  RMDir /r "${NEW}"
  Call TempFolders
FunctionEnd

Function NotBack
  StrCpy $R4 "Some VidVsVid files could not be put back after an update that failed. Restart the computer, then run this installer again to repair it."
  Call Stop
FunctionEnd

; Versions 2.4.0 and 2.4.1 kept no list: give them theirs, so they are updated the same way.
Function NeedFileList
  ${If} ${FileExists} "$INSTDIR\${FILES}"
  ${OrIfNot} ${FileExists} "$INSTDIR\${MARKER}"
  ${OrIfNot} ${FileExists} "$INSTDIR\${EXE}"
    Return
  ${EndIf}
  File "/oname=$INSTDIR\${FILES}" "${LEGACY}"
FunctionEnd

Function WriteMarker
  FileOpen $0 "$INSTDIR\${MARKER}" w
  FileWrite $0 "Installed by VidVsVid-Setup.exe ${VERSION}. The app updates itself while this file is here.$\r$\n"
  FileClose $0
FunctionEnd

Function .onInit
  StrCpy $Update 0
  StrCpy $Fresh 0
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
!ifdef PREVIEW               ; tools\installer_look.py: show the pages, change nothing on this computer
  Sleep 500                   ; in steps, so the progress bar moves
  Sleep 500
  Sleep 500
  Sleep 500
  Sleep 500
!else
  Call WaitForApp
  Call Recover
  Call OwnFolder
  Call WaitForApp                                 ; (these two again: it may be another folder now)
  Call Recover
  Call NeedSpace
  ${IfNot} ${FileExists} "$INSTDIR\${MARKER}"
    StrCpy $Fresh 1
  ${EndIf}
  SetOutPath "${NEW}"                             ; unpacked here first: a full disk stops this, not the old version
  ${Touch} "${NEW}\${OURS}"
  ClearErrors
  File "/oname=${FILES}" "${LIST}"
  File /r "${SRCDIR}\*"
  ${If} ${Errors}
    StrCpy $R4 "VidVsVid could not be unpacked. The disk may be full, or another program is in the way. Nothing was changed."
    Call Stop
  ${EndIf}
  SetOutPath "$INSTDIR"
  Call NeedFileList
  ${If} $Fresh == 1
    Call WriteMarker                              ; before the first file: cut short, the folder is still known as ours
  ${EndIf}
  Call Swap
  ${If} $Failed == 1
    Call UndoSwap
    ${If} $Stuck == 1
      Call NotBack
    ${EndIf}
    StrCpy $R4 "Some VidVsVid files are in use, so nothing was changed. Close VidVsVid and other programs that use its folder, then try again."
    Call Stop
  ${EndIf}
  Call FinishSwap
  Call WriteMarker
  WriteUninstaller "$INSTDIR\${UNINST}"

!ifndef FILESONLY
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
!endif
SectionEnd

Function OpenAgain                   ; updated from inside the app: open it again, as "Restart to update" promised
!ifndef FILESONLY
  ${If} $Update == 1
  ${AndIf} ${FileExists} "$INSTDIR\${EXE}"
    Exec '"$INSTDIR\${EXE}"'
  ${EndIf}
!endif
FunctionEnd

Function .onInstSuccess
  Call OpenAgain
FunctionEnd

Function .onInstFailed               ; also when the disk filled up while unpacking: the old version is untouched
!ifndef PREVIEW
  SetOutPath "$TEMP"                 ; (a folder that is the current one can't be removed)
  ${If} $OldDir != ""
  ${AndIfNot} ${FileExists} "${OLD}"  ; (while files wait there, the next install needs both to repair)
    RMDir /r "${NEW}"
  ${EndIf}
  ${If} $Fresh == 1
    Delete "$INSTDIR\${MARKER}"
    RMDir "$INSTDIR"
  ${EndIf}
  Call OpenAgain
!endif
FunctionEnd

; ---------------------------------------------------------------- uninstall
Section "Uninstall"
!ifndef FILESONLY
  ExecWait '"$INSTDIR\${EXE}" --unregister-shell'   ; the Explorer "Compare" entry, if it points at this copy
!endif
  Call un.WaitForApp
  Call un.TempFolders
  ${If} ${FileExists} "${OLD}"                    ; an update was cut short: both versions' files go
    ClearErrors
    FileOpen $R4 "${NEW}\${FILES}" r
    ${Do}
      ${NextLine} $R0
      ${If} $R0 == ""
        ${Break}
      ${EndIf}
      ${IfNot} ${FileExists} "${NEW}\$R0"         ; it was moved in (a folder's name: Delete leaves it alone)
        Delete "$INSTDIR\$R0"
      ${EndIf}
    ${Loop}
    FileClose $R4
    StrCpy $R7 "$INSTDIR"
    StrCpy $R6 "${NEW}\${FILES}"
    Call un.RemoveEmptyFolders
    StrCpy $R6 "${OLD}\${FILES}"
    Call un.RemoveEmptyFolders
    StrCpy $R7 "${OLD}"
    Call un.DeleteListed
    Call un.RemoveEmptyFolders
    Delete "${OLD}\${FILES}"
    Delete "${OLD}\${DONE}"
    Delete "${OLD}\${OURS}"
    RMDir "${OLD}"
  ${EndIf}
  RMDir /r "${NEW}"
!ifndef PREVIEW
  ${IfNot} ${FileExists} "$INSTDIR\${FILES}"
    File "/oname=$INSTDIR\${FILES}" "${LIST}"
  ${EndIf}
!endif
  StrCpy $R7 "$INSTDIR"
  StrCpy $R6 "$INSTDIR\${FILES}"
  Call un.DeleteListed
  Call un.RemoveEmptyFolders
  Delete "$INSTDIR\${FILES}"
  Delete "$INSTDIR\${MARKER}"
  Delete "$INSTDIR\${UNINST}"
  RMDir "$INSTDIR"
!ifndef FILESONLY
  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "$DESKTOP\${APP}.lnk"
  DeleteRegKey HKCU "${UNKEY}"
  DeleteRegKey HKCU "${APPKEY}"
!endif
SectionEnd

!ifdef LIST
!delfile "${LIST}"
!endif
