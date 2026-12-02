<p align="center"><img src="docs/brand/vidvsvid-logo.png" width="260" alt="VidVsVid – Video Quality Comparison"></p>

<p align="center"><b>Put two or three versions of a video side by side and see which one really looks better.</b></p>

<p align="center">
  <a href="https://github.com/alistotleLB/VidVsVid/releases/latest"><img src="https://img.shields.io/github/v/release/alistotleLB/VidVsVid?label=version" alt="Latest version"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6" alt="Windows 10 and 11">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-green" alt="MIT licence"></a>
  <img src="https://img.shields.io/badge/price-free-brightgreen" alt="Free">
</p>

## Download

<p align="center">
  <a href="https://github.com/alistotleLB/VidVsVid/releases/latest/download/VidVsVid-Windows.zip"><img src="https://img.shields.io/badge/%E2%AC%87%20%20Download%20VidVsVid%20for%20Windows%20%E2%80%93%20free-2EA44F?style=for-the-badge" height="52" alt="Download VidVsVid for Windows"></a>
</p>

1. **Click the green button above.** A file called `VidVsVid-Windows.zip` downloads (about 270 MB).
2. **Unzip it:** open your Downloads folder, right-click `VidVsVid-Windows.zip` and choose **Extract All…**, then **Extract**.
3. **Start it:** in the window that opens, open the **VidVsVid** folder and double-click **VidVsVid** (the file with the VidVsVid logo).
4. **If Windows says "Windows protected your PC":** click **More info**, then **Run anyway**. It only says this
   because the app is new and free, not because anything is wrong. You only need to do it once.

There is nothing to install. You can keep the folder anywhere (Desktop, Documents, a USB stick). To remove
VidVsVid, delete the folder.

<p align="center"><img src="docs/img/hero.png" alt="VidVsVid comparing a master copy and a streaming copy of a film. The master scores 98, the streaming copy 73."></p>

## Why VidVsVid?

You have the same film or clip in more than one version: a master and a web export, two downloads of a movie,
the result of two different settings. They look almost the same, and the file details don't tell you which one
is better. VidVsVid plays them **in perfect step, side by side**, lets you zoom right into the picture, and gives
each version a **quality score** with a plain-English verdict, such as *"A looks much better than B: it is sharper,
with less banding."* You don't need the original to compare against.

It is made for video editors, producers, film fans and anyone who wants to pick the best copy without guessing.

## What you can do

- **Compare up to three videos at once**, side by side, one above the other, with a sliding wipe, or flicking between them.
- **Zoom and move all of them together**: scroll to zoom, drag to move, and every version shows the same spot.
- **Play, pause and step frame by frame in sync**, or freeze one version on a frame while the others play on.
- **Get a score for each version** (0 to 100) with a short explanation: sharpness, compression blocks, banding,
  noise. No original needed.
- **See every difference in the file details** (size, bit rate, resolution, colour, audio), with the differences marked in red.
- **Spot problems quickly**: a magnifying loupe, the exact colour under the mouse, a difference view that lights up what changed, and a bit-rate graph over time.
- **Line up two exports** that start at different moments, and ignore black bars automatically.
- **Right-click videos in File Explorer** and choose **Compare** to open them straight away.
- **Plays almost any video**: MP4, MKV, MOV, HEVC, AV1, ProRes, 10-bit and HDR, and even downloads that haven't finished.

## Screenshots

| | |
|---|---|
| ![Three versions with their scores](docs/img/three-versions.png) | ![File details, differences marked in red](docs/img/info.png) |
| **Three versions at once.** Each gets a score; the best one is ticked. | **File details side by side.** Every difference is marked. |
| ![Bit-rate graph](docs/img/graph.png) | ![Lining up and black bars](docs/img/tune.png) |
| **Bit-rate graph.** See where a version saved data. | **Line up versions** that start at different moments, and handle black bars. |

## Quick start

1. Start VidVsVid. A short tour shows you around the first time.
2. Drop two or three videos onto the window (or click **Open video**).
3. Scroll to zoom in, drag to look around, press **Space** to play.
4. Click **Score videos** on the right to see which version looks better.

The full [user guide](docs/GUIDE.md) lists everything VidVsVid can do and every keyboard shortcut. It is also in
the app: ☰ menu → **User guide**.

## Questions

**Is it free?** Yes, completely, with no ads and no account.

**Does it send my videos anywhere?** No. Everything happens on your computer. The only time VidVsVid goes online is to
check whether a newer version is out.

**How do I update?** When a new version is out, VidVsVid tells you and offers to download it. Download it the same
way as above and replace your old folder. Your settings are kept in the `data` folder inside it, so copy that
across if you want to keep them.

**Does it work on Mac or Linux?** Not yet. It is for Windows 10 and 11.

**A video won't open.** VidVsVid tells you why: often the download hasn't finished yet. MKV files can usually be
compared while they are still downloading; MP4 files only once they are complete.

**Something went wrong.** Please [open an issue](https://github.com/alistotleLB/VidVsVid/issues) and say what you
did. The log file `data\vidvsvid.log` in the VidVsVid folder helps.

## For developers

How to run it from source, test and build it: [docs/DEVELOPING.md](docs/DEVELOPING.md). How it works inside:
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Credits and licence

Created by **Ali Chehade Farhat**. VidVsVid is free and open source under the [MIT licence](LICENSE).

It is built on [mpv](https://mpv.io) (video playback), [FFmpeg](https://ffmpeg.org) (measurements) and
[Qt](https://www.qt.io) (the window). The download includes mpv and FFmpeg under their own GPL licences: see
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

Sample footage in the screenshots: *Tears of Steel*, (CC) Blender Foundation, [mango.blender.org](https://mango.blender.org), CC BY 3.0.
