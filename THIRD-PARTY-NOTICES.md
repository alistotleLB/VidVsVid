# Other people's software inside VidVsVid

VidVsVid's own code is under the MIT licence (see `LICENSE`). The app you download also contains the
programs and libraries below. Each one keeps its own licence. The full licence texts are in the `licenses`
folder next to this file.

| What | Files in the app | What it does here | Licence | Where to get it and its source code |
|---|---|---|---|---|
| **FFmpeg** 9.0.2, "full" build by gyan.dev | `bin\ffmpeg.exe`, `bin\ffprobe.exe` | Reads file details and runs the whole-clip measurements (VMAF, PSNR, SSIM) | GNU General Public License, version 3 (`licenses\GPL-3.0.txt`) | Program: https://www.gyan.dev/ffmpeg/builds/ · Source code: https://ffmpeg.org/download.html |
| **mpv** (libmpv), build by shinchiro | `lib\libmpv-2.dll` | Plays and decodes the videos | GNU General Public License, version 2 or later (`licenses\GPL-2.0.txt`, `licenses\GPL-3.0.txt`) | Program: https://github.com/shinchiro/mpv-winbuild-cmake/releases · Source code: https://github.com/mpv-player/mpv |
| **Qt 6** and **PySide6** (Qt for Python) | `_internal\PySide6`, `_internal\shiboken6` | Windows, buttons and drawing | GNU Lesser General Public License, version 3 (`licenses\LGPL-3.0.txt`, with `licenses\GPL-3.0.txt`) | https://pypi.org/project/PySide6-Essentials/ · Source code: https://code.qt.io/cgit/pyside/pyside-setup.git/ and https://code.qt.io/cgit/qt/ |
| **python-mpv** | inside `_internal` | Lets the app talk to mpv | GNU Lesser General Public License, version 2.1 or later (`licenses\LGPL-2.1.txt`) | https://github.com/jaseg/python-mpv |
| **NumPy** | `_internal\numpy` | Number crunching for the measurements | BSD 3-Clause and others (`licenses\NumPy-LICENSE.txt`) | https://numpy.org |
| **PyOpenGL** | `_internal\OpenGL` | Draws the videos with the graphics card | BSD-style | https://pyopengl.sourceforge.net |
| **Python** 3.12 | `_internal\python312.dll` and others | Runs the app | Python Software Foundation License (`licenses\Python-LICENSE.txt`) | https://www.python.org |

## What this means for you

* You may use, copy and share the VidVsVid download freely.
* FFmpeg and mpv are free software under the GNU General Public License. You have the right to get their
  source code, change it and share it under the same licence. The links above lead to the source code of the
  versions used here. If a link ever stops working, open an issue on VidVsVid's GitHub page and the source
  will be provided.
* You may replace `bin\ffmpeg.exe`, `bin\ffprobe.exe`, `lib\libmpv-2.dll` and the Qt libraries in `_internal`
  with your own builds. VidVsVid's own source code, which you need to rebuild the app, is on its GitHub page.
* None of this software comes with a warranty.

VidVsVid is not affiliated with or endorsed by the FFmpeg, mpv, Qt or Python projects.
