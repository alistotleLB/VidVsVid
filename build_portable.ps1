# VidVsVid - build a portable folder with VidVsVid.exe (no Python needed on the target PC)
# Run Setup.bat once first, then double-click Build-Portable.bat.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-Location $PSScriptRoot

function Say($m) { Write-Host "`n== $m" -ForegroundColor Cyan }

$vpy = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $vpy)) {
    Write-Host 'Please run Setup.bat first (it creates the Python environment).' -ForegroundColor Red
    exit 1
}
if (-not (Test-Path 'lib\libmpv-2.dll')) {
    Write-Host 'lib\libmpv-2.dll is missing - run Setup.bat first.' -ForegroundColor Red
    exit 1
}

Say 'Installing PyInstaller into the private environment'
# exact versions the released builds are made with - change on purpose only, then re-test
& $vpy -m pip install pyinstaller==6.22.3 pyinstaller-hooks-contrib==2026.10 | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host 'pip failed' -ForegroundColor Red; exit 1 }

Say 'Drawing the app icon'
New-Item -ItemType Directory -Force -Path 'build' | Out-Null
& $vpy tools\make_icon.py build\VidVsVid.ico
$iconArgs = @()
if (Test-Path 'build\VidVsVid.ico') { $iconArgs = @('--icon', (Resolve-Path 'build\VidVsVid.ico').Path) }

# version from vidvsvid\util.py (APP_VERSION) -> exe file properties and the zip name
$ver = '0.0'
$m = Select-String -Path 'vidvsvid\util.py' -Pattern 'APP_VERSION\s*=\s*"([0-9.]+)"' | Select-Object -First 1
if ($m) { $ver = $m.Matches[0].Groups[1].Value }
$nums = @($ver.Split('.') | ForEach-Object { [int]$_ }) + @(0, 0, 0, 0)
$tuple = ($nums[0..3] -join ', ')
$verText = ($nums[0..3] -join '.')
$vf = @"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($tuple), prodvers=($tuple), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('FileDescription', 'VidVsVid - Video Quality Comparison'),
    StringStruct('FileVersion', '$verText'),
    StringStruct('ProductName', 'VidVsVid'),
    StringStruct('ProductVersion', '$ver'),
    StringStruct('OriginalFilename', 'VidVsVid.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
"@
New-Item -ItemType Directory -Force -Path 'build' | Out-Null
$vfPath = Join-Path $PSScriptRoot 'build\version_info.txt'
Set-Content -Path $vfPath -Value $vf -Encoding UTF8

Say "Building VidVsVid.exe $ver (this takes a few minutes)"
$dist = Join-Path $PSScriptRoot 'dist'
$out = Join-Path $dist 'VidVsVid'
# Never clean the old build while the app is open from it: the clean-up removes what is not locked (it took
# bin\ffmpeg.exe away from a running app on 2026-12-02) and then stops on the first locked file.
$open = @(Get-Process -Name 'VidVsVid' -ErrorAction SilentlyContinue |
          Where-Object { $_.Path -and $_.Path.StartsWith($out, [System.StringComparison]::OrdinalIgnoreCase) })
if ($open.Count -gt 0) {
    Write-Host "VidVsVid is open from $out. Close it, then build again. Nothing was changed." -ForegroundColor Red
    exit 1
}
if (Test-Path $out) { Remove-Item -Recurse -Force $out }
$pyiArgs = @('-m', 'PyInstaller', '--noconfirm', '--clean', '--windowed', '--name', 'VidVsVid',
             '--distpath', $dist, '--workpath', 'build\pyi', '--specpath', 'build',
             '--hidden-import', 'mpv', '--hidden-import', 'OpenGL.platform.win32',
             '--collect-submodules', 'OpenGL.arrays', '--collect-submodules', 'vidvsvid',
             '--exclude-module', 'tkinter', '--exclude-module', 'PySide6.QtQml', '--exclude-module', 'PySide6.QtQuick',
             # CHANGELOG.md travels inside the app: the "What's new" window is built from it
             '--add-data', ((Join-Path $PSScriptRoot 'CHANGELOG.md') + ';.'),
             # the logo's lettering for the About window (about.logotype)
             '--add-data', ((Join-Path $PSScriptRoot 'vidvsvid\assets') + ';vidvsvid\assets'),
             '--version-file', $vfPath) + $iconArgs + @('main.py')
& $vpy @pyiArgs
if ($LASTEXITCODE -ne 0 -or -not (Test-Path (Join-Path $out 'VidVsVid.exe'))) {
    Write-Host 'PyInstaller failed - see the messages above.' -ForegroundColor Red
    exit 1
}

Say 'Adding libmpv (video engine)'
New-Item -ItemType Directory -Force -Path (Join-Path $out 'lib') | Out-Null
Copy-Item 'lib\libmpv-2.dll' (Join-Path $out 'lib\libmpv-2.dll') -Force

Say 'Adding FFmpeg (ffmpeg.exe + ffprobe.exe for metadata, VMAF, black-bar detection)'
function Find-Tool($name) {
    $local = Join-Path $PSScriptRoot "bin\$name.exe"
    if (Test-Path $local) { return $local }
    $cmd = Get-Command "$name.exe" -ErrorAction SilentlyContinue
    if ($cmd) {
        $p = $cmd.Source
        # winget puts a shim/link in WinGet\Links - resolve it to the real exe when possible
        try { $t = (Get-Item $p).Target; if ($t) { $p = $t } } catch {}
        return $p
    }
    $pk = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages'
    if (Test-Path $pk) {
        $hit = Get-ChildItem $pk -Recurse -Filter "$name.exe" -ErrorAction SilentlyContinue |
               Where-Object { $_.FullName -match 'ffmpeg' } | Select-Object -First 1
        if ($hit) { return $hit.FullName }
    }
    return $null
}
New-Item -ItemType Directory -Force -Path (Join-Path $out 'bin') | Out-Null
$haveFF = $true
foreach ($t in 'ffmpeg', 'ffprobe') {
    $src = Find-Tool $t
    if ($src -and (Test-Path $src)) {
        Copy-Item $src (Join-Path $out "bin\$t.exe") -Force
        # shared FFmpeg builds keep their DLLs next to the exe
        Get-ChildItem (Split-Path $src) -Filter '*.dll' -ErrorAction SilentlyContinue |
            ForEach-Object { Copy-Item $_.FullName (Join-Path $out 'bin') -Force }
        Write-Host "  $t  <-  $src"
    } else {
        Write-Host "  $t not found - the portable app will still run, without the FFmpeg features." -ForegroundColor Yellow
        $haveFF = $false
    }
}

Say 'Adding the user guide and the licence files'
# FFmpeg and mpv are under the GPL: the download must carry their licence texts and say where the source is
Copy-Item 'docs\GUIDE.md' (Join-Path $out 'User guide.md') -Force
Copy-Item 'LICENSE' (Join-Path $out 'LICENSE.txt') -Force
Copy-Item 'THIRD-PARTY-NOTICES.md' (Join-Path $out 'THIRD-PARTY-NOTICES.md') -Force
Copy-Item 'licenses' (Join-Path $out 'licenses') -Recurse -Force
foreach ($need in '_internal\vidvsvid\assets\wordmark.png', 'User guide.md', 'LICENSE.txt', 'THIRD-PARTY-NOTICES.md', 'licenses\GPL-3.0.txt', 'licenses\GPL-2.0.txt', 'licenses\LGPL-3.0.txt') {
    if (-not (Test-Path (Join-Path $out $need))) { Write-Host "Missing in the build: $need" -ForegroundColor Red; exit 1 }
}
New-Item -ItemType Directory -Force -Path (Join-Path $out 'data') | Out-Null

Say 'Zipping'
$zip = Join-Path $dist "VidVsVid-$ver-portable.zip"
if (Test-Path $zip) { Remove-Item -Force $zip }
try { Compress-Archive -Path $out -DestinationPath $zip -CompressionLevel Optimal } catch { Write-Host 'Zip failed (folder is fine).' -ForegroundColor Yellow }

Say 'Making the installer (VidVsVid-Setup: installs for this user, updates itself)'
$setup = Join-Path $dist "VidVsVid-$ver-Setup.exe"
if (Test-Path $setup) { Remove-Item -Force $setup }
$nsis = @("${env:ProgramFiles(x86)}\NSIS\makensis.exe", "$env:ProgramFiles\NSIS\makensis.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $nsis) { $c = Get-Command 'makensis.exe' -ErrorAction SilentlyContinue; if ($c) { $nsis = $c.Source } }
if ($nsis) {
    if (@(Get-ChildItem (Join-Path $out 'data') -Force).Count -gt 0) {
        Write-Host 'The build''s data folder is not empty: someone''s settings would go into the installer.' -ForegroundColor Red
        exit 1
    }
    & $vpy tools\make_installer_art.py build
    if ($LASTEXITCODE -ne 0) { Write-Host 'Drawing the installer pictures failed.' -ForegroundColor Red; exit 1 }
    $icon = (Resolve-Path 'build\VidVsVid.ico').Path
    & $nsis /V2 "/DVERSION=$ver" "/DSRCDIR=$out" "/DOUTFILE=$setup" "/DART=$((Resolve-Path 'build').Path)" `
        "/DICON=$icon" (Join-Path $PSScriptRoot 'installer\VidVsVid.nsi')
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $setup)) { Write-Host 'NSIS failed - see above.' -ForegroundColor Red; exit 1 }
} else {
    Write-Host 'NSIS not found, so no installer was made. Install it once with:  winget install NSIS.NSIS' -ForegroundColor Yellow
}

$size = [math]::Round(((Get-ChildItem $out -Recurse | Measure-Object Length -Sum).Sum / 1MB), 0)
Write-Host "`nDone!  VidVsVid $ver portable app: $out  ($size MB)" -ForegroundColor Green
Write-Host "Copy that folder anywhere (USB stick, another PC) and run VidVsVid.exe."
Write-Host "Settings and the log are kept in its 'data' sub-folder."
if (Test-Path $zip) { Write-Host "Zip for sharing: $zip" }
if (Test-Path $setup) { Write-Host "Installer: $setup  (publish it as VidVsVid-Setup.exe: the app looks for that name)" }
