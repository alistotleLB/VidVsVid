<p align="center"><img src="docs/brand/vidvsvid-logo.png" width="260" alt="VidVsVid – Video Quality Comparison"></p>

<p align="center"><b>Play two or three versions of a video side by side, zoom into the same spot, and see which one looks better.</b></p>

<p align="center">
  <a href="https://github.com/alistotleLB/VidVsVid/releases/latest"><img src="https://img.shields.io/github/v/release/alistotleLB/VidVsVid?label=version" alt="Latest version"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011%20(64--bit)-0078D6" alt="Windows 10 and 11, 64-bit">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-green" alt="MIT licence"></a>
</p>

<p align="center">
  <a href="https://github.com/alistotleLB/VidVsVid/releases/latest/download/VidVsVid-Setup.exe"><img src="https://img.shields.io/badge/%E2%AC%87%20%20Download%20VidVsVid%20for%20Windows%20%E2%80%93%20free-2EA44F?style=for-the-badge" height="52" alt="Download VidVsVid for Windows"></a>
</p>

<p align="center"><img src="docs/img/score-verdict.png" alt="VidVsVid with a master copy (A) and a streaming copy (B) of the same film side by side. A scores 99, B scores 80, and the verdict reads: A looks clearly better than B: it is sharper, with fewer compression artifacts. A is grainier."></p>
<p align="center"><sub>A master copy and a streaming copy of the same scene. The score panel on the right says which looks better, and why.</sub></p>

## Download and start

1. Click the green **Download** button above. `VidVsVid-Setup.exe` downloads (about 190 MB).
2. Open your **Downloads** folder and double-click **VidVsVid-Setup**.
3. If Windows shows **Windows protected your PC**, check that you downloaded the file from this page, then click
   **More info** → **Run anyway**. Windows shows this for apps that aren't signed by a big publisher.
4. Click **Next**, then **Install**, then **Finish**. VidVsVid opens, and from then on it's in your Start menu.

**It worked if** the VidVsVid window opens with a short tour. You don't need administrator rights. To remove
VidVsVid, go to **Settings → Apps → Installed apps**, find VidVsVid and choose **Uninstall**.

**Prefer no installing?** Download
[`VidVsVid-Windows.zip`](https://github.com/alistotleLB/VidVsVid/releases/latest/download/VidVsVid-Windows.zip)
instead, right-click it, choose **Extract All…**, and double-click **VidVsVid** in the folder. Keep the folder
anywhere, even on a USB stick. This portable copy doesn't update itself.

## Your first comparison

1. Drag two or three versions of the same video onto the window. Each one gets a letter and a colour: **A** blue,
   **B** amber, **C** green.
2. Press **Space** to play. All the videos play in step.
3. Scroll the mouse wheel over a picture to zoom in. Every video zooms to the same spot.
4. Click **Score videos** on the right.

**It worked if** each video gets a score from 0 to 100 and one sentence says which looks better, as in the
picture above.

## What you can do with it

### Find the better download or export

Open a master and its web export, or two downloads of the same film, and click **Score videos**. VidVsVid checks the
same 24 moments in each one and rates detail, compression damage and colour bands. It also shows grain and halos
around edges, without taking points for them. You don't need the original. It even works on downloads that haven't finished, as long as the versions share enough footage.

<p align="center"><img src="docs/img/score-three-versions.png" alt="Three versions of a scene side by side, scored 99, 78 and 78, with the best one ticked." width="800"></p>

### Look at the same detail in every version

Scroll to zoom and drag to move: every video follows. Here, at 148 %, the streaming copy (B) has lost the skin and
hair detail that the master (A) keeps. Press **1**, **2** or **3** to flick between versions at the same spot, or
**Q** for a magnifying loupe.

<p align="center"><img src="docs/img/zoom-same-spot.png" alt="Two versions zoomed to 148 percent on the same face. The master on the left is sharp; the streaming copy on the right is smeared." width="800"></p>

### Compare the file details

The **Info** panel under the videos lists size, bit rate, resolution, colour and audio for each file, and marks every
difference in red. Tick **Only show differences** to hide the rows that match.

<p align="center"><img src="docs/img/file-details.png" alt="The Info panel under three videos with Only show differences ticked: bit rate, codec, resolution, pixel aspect and bits per pixel, all marked in red." width="800"></p>

### More you can do

- **See where a version saved data:** click **Graph** to show the bit rate of every video over time.
- **Freeze one version on a frame** (**Hold A / B / C**) while the others play on.
- **Line up versions that start at different moments** with **Auto-align** in the **Tune** tab, and ignore black
  bars with **Bars**.
- **Choose a layout:** side by side, stacked, a sliding wipe, a difference view that lights up what changed, or one at a time.
- **Open videos from File Explorer:** turn on **Add "Compare" to the right-click menu of video files** in
  Settings → General, then right-click videos and choose **Compare** (on Windows 11, under **Show more options**).
- **Save your comparison** as a session and open it again later.

The [user guide](docs/GUIDE.md) covers every control and keyboard shortcut. It is also in the app: ☰ menu → Help → **User guide**.

## Requirements

- Windows 10 or 11, 64-bit.
- A graphics card or chip with up-to-date drivers (OpenGL 3.3). Almost any PC from the last ten years has one.
- About 700 MB of free disk space.
- It plays almost any video: MP4, MKV, MOV, H.264, HEVC, AV1, ProRes, 10-bit and HDR.

## Updating

VidVsVid checks for a new version when it starts. If you installed it with `VidVsVid-Setup`, it downloads the
new version by itself, and a **Version … is ready** button appears at the bottom of the window. Click it, then
**Restart to update**. VidVsVid closes, updates and opens again in a few seconds. Your settings are kept.

Using the portable zip? Download the new zip and extract it to the place that holds your VidVsVid folder.
When Windows asks, choose **Replace the files in the destination**. Or switch to the installer once: your
settings don't move over, but from then on updates are one click.

## Troubleshooting

**A video won't open.** VidVsVid says why. Often the download hasn't finished: MKV files can usually be compared
while they are still downloading, MP4 files only once they are complete.

**The picture area says VidVsVid needs OpenGL 3.3.** Update your graphics driver. This also happens over Remote
Desktop and in some virtual machines.

**Playback stutters with three 4K videos.** In Settings → Playback & decoding, set **Decoding** to
**Graphics card – fastest**.

**Something else went wrong.** [Open an issue](https://github.com/alistotleLB/VidVsVid/issues) and say what you did.
Attach the log file if you can: `vidvsvid.log`, in `%LOCALAPPDATA%\VidVsVid` (paste that into the File Explorer
address bar) for the installed app, or in the `data` folder of the portable one.

## Privacy

Your videos never leave your computer. VidVsVid goes online only to check GitHub for a newer version, and when you
click a link such as **User guide** or **GitHub page**.

## Known limitations

- Windows only. There is no Mac or Linux version.
- In a shot where nothing moves, dirt or noise that stands still can look like detail to the score.
- Scores compare versions of the same video. They don't compare different videos with each other.
- The app is not code-signed, so Windows shows a warning the first time (see step 3 above).

## Build from source

See [docs/DEVELOPING.md](docs/DEVELOPING.md) for setup, tests and the build, and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how it works inside. Bug reports and pull requests are welcome.

## Licence and credits

Created by **Ali Chehade Farhat**. VidVsVid is free and open source under the [MIT licence](LICENSE).

It is built on [mpv](https://mpv.io) (playback), [FFmpeg](https://ffmpeg.org) (measurements) and
[Qt](https://www.qt.io) (the window). The download includes mpv and FFmpeg under their own GPL licences: see
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

Sample footage in the screenshots: *Tears of Steel*, (CC) Blender Foundation, [mango.blender.org](https://mango.blender.org), licensed CC BY 3.0.
