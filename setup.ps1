# VidVsVid one-time setup: Python venv + libmpv + (optional) ffprobe
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Set-Location $PSScriptRoot

function Say($m) { Write-Host "`n== $m" -ForegroundColor Cyan }

function Find-Python {
    foreach ($v in '3.13','3.12','3.11','3.10') {
        try { $o = & py "-$v" --version 2>$null; if ($LASTEXITCODE -eq 0) { return @('py', "-$v") } } catch {}
    }
    try { $o = & python --version 2>$null; if ($LASTEXITCODE -eq 0 -and $o -match 'Python 3\.(9|1[0-3])') { return @('python') } } catch {}
    return $null
}

Say 'Looking for Python 3.10 - 3.13'
$py = Find-Python
if (-not $py) {
    Write-Host 'Python not found. Installing Python 3.12 with winget ...'
    try { winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements } catch {}
    $py = Find-Python
    if (-not $py) {
        Write-Host 'Python was installed but is not visible yet. Close this window and run Setup.bat again.' -ForegroundColor Yellow
        Write-Host '(If it still fails, install Python 3.12 from python.org and tick "Add python.exe to PATH".)'
        exit 1
    }
}
Write-Host ("Using: " + ($py -join ' '))

Say 'Creating virtual environment (.venv)'
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    & $py[0] $py[1..($py.Length)] -m venv .venv
}
$vpy = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
& $vpy -m pip install --upgrade pip | Out-Null

Say 'Installing Python packages (PySide6, python-mpv, numpy, PyOpenGL) - this takes a few minutes'
& $vpy -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { Write-Host 'pip failed' -ForegroundColor Red; exit 1 }

Say 'Getting libmpv (the video engine)'
New-Item -ItemType Directory -Force -Path 'lib' | Out-Null
if (Test-Path 'lib\libmpv-2.dll') {
    Write-Host 'libmpv-2.dll already present.'
} else {
    $repos = 'shinchiro/mpv-winbuild-cmake', 'zhongfly/mpv-winbuild'
    $done = $false
    foreach ($repo in $repos) {
        if ($done) { break }
        try {
            Write-Host "Checking $repo ..."
            $rel = Invoke-RestMethod -UseBasicParsing -Headers @{ 'User-Agent' = 'VidVsVid-setup' } "https://api.github.com/repos/$repo/releases/latest"
            $asset = $rel.assets | Where-Object { $_.name -match '^mpv-dev-x86_64-\d{8}-git-[0-9a-f]+\.7z$' } | Select-Object -First 1
            if (-not $asset) { continue }
            $tmp = Join-Path $env:TEMP 'vc_mpv'
            Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
            New-Item -ItemType Directory -Force -Path $tmp | Out-Null
            $archive = Join-Path $tmp $asset.name
            Write-Host "Downloading $($asset.name) ..."
            Invoke-WebRequest -UseBasicParsing -Headers @{ 'User-Agent' = 'VidVsVid-setup' } $asset.browser_download_url -OutFile $archive
            $out = Join-Path $tmp 'x'
            New-Item -ItemType Directory -Force -Path $out | Out-Null
            & tar -xf $archive -C $out 2>$null
            if (-not (Get-ChildItem $out -Recurse -Filter 'libmpv-2.dll' -ErrorAction SilentlyContinue)) {
                Write-Host 'tar could not read the 7z archive, using py7zr ...'
                & $vpy -m pip install py7zr | Out-Null
                & $vpy -c "import py7zr,sys; py7zr.SevenZipFile(sys.argv[1]).extractall(sys.argv[2])" $archive $out
            }
            $dll = Get-ChildItem $out -Recurse -Filter 'libmpv-2.dll' | Select-Object -First 1
            if ($dll) { Copy-Item $dll.FullName 'lib\libmpv-2.dll' -Force; $done = $true }
        } catch { Write-Host ("  failed: " + $_.Exception.Message) -ForegroundColor Yellow }
    }
    if (-not $done) {
        Write-Host "`nCould not download libmpv automatically." -ForegroundColor Red
        Write-Host 'Manual fix: download "mpv-dev-x86_64-....7z" from https://github.com/shinchiro/mpv-winbuild-cmake/releases'
        Write-Host 'extract it, and copy libmpv-2.dll into the "lib" folder next to this script.'
        exit 1
    }
}

Say 'Checking for ffprobe (optional, gives richer metadata)'
$have = (Get-Command ffprobe -ErrorAction SilentlyContinue) -or (Test-Path 'bin\ffprobe.exe')
if ($have) {
    Write-Host 'ffprobe found.'
} else {
    $a = Read-Host 'ffprobe (part of FFmpeg) not found. Install it now with winget? [Y/n]'
    if ($a -eq '' -or $a -match '^[Yy]') {
        try { winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements } catch { Write-Host 'winget install failed - you can install FFmpeg later.' -ForegroundColor Yellow }
    }
}

Say 'Explorer right-click menu'
$a = Read-Host 'Add "Compare" to the right-click menu of video files? [Y/n]'
if ($a -eq '' -or $a -match '^[Yy]') {
    & $vpy -m vidvsvid.winshell install
    Write-Host '  On Windows 11 it is under "Show more options" (or Shift + right-click).'
}

Write-Host "`nAll done!  Start the app with  VidVsVid.bat  (you can also drag video files onto it)." -ForegroundColor Green
Write-Host "Optional: Build-Portable.bat makes a stand-alone VidVsVid.exe folder (no Python needed)."
