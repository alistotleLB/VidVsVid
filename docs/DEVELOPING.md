# Developing VidVsVid

For people who want to run VidVsVid from its source code or build it themselves. If you only want to use
the app, download it from the Releases page instead; you need none of this.

## What it is made of

Python 3.12, PySide6 (Qt 6) for the window, libmpv (through python-mpv) to decode and play, OpenGL to draw the
comparison, and FFmpeg / ffprobe as separate programs for file details and the whole-clip measurements.
Windows 10 or 11, 64-bit. `docs/ARCHITECTURE.md` explains how the parts fit together.

## Set up (once)

1. Get the source: clone the repository or download it as a zip.
2. Double-click **Setup.bat**. It finds or installs Python 3.12, creates a private environment in `.venv`,
   installs the pinned packages from `requirements.txt`, downloads `libmpv-2.dll` into `lib\` and offers to
   install FFmpeg. libmpv is pinned too: one tested build (`$MpvUrl` in `setup.ps1`), used only when the DLL's
   SHA256 matches `$MpvDllSha256`. To move to a newer mpv, change both lines, run the full test suite and
   update `THIRD-PARTY-NOTICES.md`.
3. Start the app from source with **VidVsVid.bat** (you can drag video files onto it).

FFmpeg: put `ffmpeg.exe` and `ffprobe.exe` into `bin\` (the build copies them from there), or have them on the
PATH. Whole-clip VMAF needs a build that includes libvmaf, such as the "full" build from gyan.dev.

## Tests

```
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest tests -p no:cacheprovider
```

* One check while working: add `-k <part of the test name>`.
* The tests make their own small test videos with FFmpeg. To also run the real-footage checks, set
  `VC_REAL_CLIP_DIR` to a folder of sub-folders that each hold `good.mkv`, `bad.mkv` and `small.mkv`
  (1920x1080 / 960x540, 25 fps).
* Two tests are expected failures (`xfail`): heavy grain can still hide blocking from the quality score.

### Testing without interrupting anyone (quiet mode)

`tools\look.py` runs the real window from source and saves screenshots, but the window is see-through, cannot
take focus, ignores the mouse and has no taskbar button:

```
.venv\Scripts\python.exe tools\look.py --out <folder> --shots main,settings <video> <video>
```

Useful shots: `main`, `settings` (every page, then again with "Show advanced options" ticked: `…-advanced.png`),
`shortcuts` (the keyboard shortcuts window), `about`, `whatsnew`, `tour`, `info`, `analyze`, and `empty` (closes
the videos and saves the start screen, so list it last). Problems are listed under `errors` in `result.json`.
The design-audit checks run offscreen without a window: `tests\test_ui_*.py` (for example
`tests\test_ui_overlay.py` for the text drawn over the picture).

It sets `VC_TEST_QUIET=1` and `VC_DATA_DIR=<folder>\data` itself, so it never touches your own settings, an open
VidVsVid window or the Explorer menu. Both switches work only when running from source; the built app
ignores them. `tests\test_quiet_mode.py` proves it by watching the foreground window during a run.
`VC_UPDATE_FEED=<json file>` (source only) stands in for GitHub's "latest release" answer.

## Build the app

Double-click **Build-Portable.bat** (after Setup). In about a minute it makes:

* `dist\VidVsVid\` – the app folder: `VidVsVid.exe`, `_internal\`, `lib\libmpv-2.dll`, `bin\ffmpeg.exe`
  and `ffprobe.exe`, the user guide, the licence files and an empty `data\` folder for settings and the log.
* `dist\VidVsVid-<version>-portable.zip` – the same folder zipped, the file that goes on the Releases page.

The build stops with an error if a licence file is missing: FFmpeg and mpv are under the GNU General Public
License, so the download must always carry their licence texts (`licenses\`, `THIRD-PARTY-NOTICES.md`).

## Versions and releases

* The version lives in one place: `APP_VERSION` in `vidvsvid\util.py` (MAJOR.MINOR.PATCH). The build reads
  it for the exe's file properties and the zip name; the app shows it in the About window.
* `CHANGELOG.md` is the one source for the app's "What's new" window. Its newest entry must be the app's
  version (a test checks this). At most five named items per version.
* A release is a git tag `vX.Y.Z` plus a GitHub release with the portable zip attached **as
  `VidVsVid-Windows.zip`** (always this name: the README's download button links to
  `releases/latest/download/VidVsVid-Windows.zip`). The app's update check reads the newest GitHub release, so
  the release notes should repeat that version's changelog items. Release note drafts live in `docs/releases/<version>.md`.

## Where things are kept on a user's PC

* Settings and the log: the `data\` folder next to `VidVsVid.exe`. If that folder cannot be written
  (for example under Program Files), `%LOCALAPPDATA%\VidVsVid` is used instead.
* The right-click "Compare" entry: the current user's registry only
  (`HKCU\Software\Classes\SystemFileAssociations\<extension>\shell\VidVsVid`). No admin rights.
* From a command prompt: `.venv\Scripts\python.exe -m vidvsvid.winshell install` (or `uninstall`).
