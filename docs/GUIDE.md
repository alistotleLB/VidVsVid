# VidVsVid user guide

Everything VidVsVid can do, and the keys that do it. New here? The short tour inside the app (☰ menu → Help → Take the tour) shows the basics in a minute.

## Opening videos
* Open videos with the A / B / C chips, by clicking an empty pane, by dropping files on the window, or from the
  **☰ menu**, which also has **recent videos** and **sessions**.
* You can drop files **anywhere on the window**. While you drag, the pane where the file will land gets a blue
  outline and says what will happen, for example "Drop to open as B" or "Drop to replace B".
* You can also right-click a video in Explorer and choose **Compare** (see below).
* Buttons that can't work yet (say, Score videos before any video is open) are gray. Rest the mouse on one to
  see why.
* Versions of one film usually have nearly the same file name. Where a name has to be shortened, the app keeps
  the part that tells the versions apart (for example "BluRay" or "WEB-DL"); rest the mouse on it for the full name.

### The ☰ menu
Besides opening files, recent lists and sessions, it has **Settings…**, **Close all videos** and **Exit**.
**Help** holds the tour, the **User guide** (this page), **Keyboard shortcuts…** (Ctrl+/), **What's new** and
**About VidVsVid**.

### Right-click "Compare" in Explorer
Settings (Ctrl+,) → General → tick **Add “Compare” to the right-click menu of video files**. Then:
* Right-click a video → **Compare**: it opens in VidVsVid, in the next free slot (A, then B, then C). If the
  window is already open, the file is added to it; there is only ever one VidVsVid window.
* Select two or three videos, right-click → **Compare**: a new comparison with exactly those files (A, B, C in
  name order).
* All three slots full: the new file replaces C.
* On **Windows 11** the entry is under **Show more options** (or Shift + right-click, or Shift+F10). That is where
  Windows 11 puts entries of classic desktop apps.
* It is added for the current user only (no admin rights). Untick the box to remove it. If you move the
  VidVsVid folder, the entry updates itself the next time you start the app.

### Unfinished downloads
If a video cannot be opened, the message says why when the file shows it: the file is empty, its beginning has
not been downloaded yet (download managers fill files in pieces), or it is an MP4 / MOV whose index ('moov'),
normally written at the very end, has not arrived yet. MKV downloads can usually be compared while they are still
downloading; MP4 downloads only once they are complete.

### Settings (Ctrl+, or the gear button)
Things you set once. Changes apply immediately.
* **General**: the right-click "Compare" entry; how many recent files the ☰ menu lists; Clear recent.
* **Playback & decoding**: decoding (**Graphics card – fastest**, **Graphics card – compatible** or **Off – use
  the processor (slowest)**, with which decoder each video really uses), quick preview while dragging the timeline,
  lighter playback when zoomed out, audio and volume at start.
* **View**: scaling filter at start, background behind the videos (dark, mid-gray, black), loupe magnification
  and size, flicker interval.
* **Analysis**: auto-align search range, turn on "Ignore black bars" automatically.
* **Tools**: custom ffmpeg / ffprobe locations and what was detected.

Tick **Show advanced options** at the bottom of Settings to see the expert choices: **chroma upsampling** and
**HDR → SDR tone map** (Playback & decoding) and **graphics-card decoding of HEVC / AV1 for analysis** (Analysis). Most people never need them.

The Tune tab keeps what you change per comparison: time / position offsets and Auto-align, black bars on/off and
what was found, the Difference view and Flip vertically.

## Using it
* **Mouse wheel** zooms all videos at once (around the cursor), **drag** pans all of them, **double-click** toggles 1:1.
* **Timeline** (and Space, ← →, `,` `.`, Shift/Ctrl + arrows, Home/End) scrubs and plays all videos together.
* Layouts: F1 side-by-side · F2 stacked · F3 wipe · F4 difference · F5 single. Keys **1 / 2 / 3** flip between
  videos at the same zoom (the classic A/B flicker test). **T** flickers automatically (how fast: Settings →
  View → Flicker interval).
* Wipe direction: vertical, horizontal or diagonal (**W**, or the button next to the layouts).
* After you type in a number box (an offset, say), press **Esc** or **Enter** to give the keys back to the
  picture, so Space plays again. The mouse wheel only changes a box or a list after you have clicked it; until
  then it scrolls the panel as usual.

### Hold a video on a frame
* **Hold A / Hold B / Hold C** next to the play button (or **Ctrl+1 / 2 / 3**, or right-click the picture) freezes that
  video on the frame it shows. The other videos keep playing, stepping and scrubbing; the held one says
  **Held** with its own timecode.
* Release it (same button / key) and it **plays on from the frame it was held on**: its time offset in Tune is
  set to match, so all videos stay in step from there. **Ctrl+0** releases every held video.
* Handy for lining up two exports by eye: go to a cut in A, hold A, step B to the same cut, release A.
* Scoring and Auto-align release held videos first (they work with the offsets).

### Speed
* **Next frame** decodes only the next frame – instant even in long-GOP files (web / camera H.264, HEVC), where a
  seek has to decode everything from the previous key frame.
* **Previous frame is instant over recent frames**: every frame shown while paused is kept on the graphics card
  (as many as a quarter of its memory allows – about 15 per 4K video, 60 at HD), so stepping back and forth is
  immediate. The first step back over long-GOP video lands a few frames earlier and steps forward again, keeping
  each one, so the next steps back are instant too (the picture stays on the current frame meanwhile). A frame is
  only kept once mpv has really shown it, and each kept frame is exactly what a seek shows.
* **Scrubbing** shows the nearest key frame while you drag and the exact frame as soon as the mouse rests
  (Settings → Playback & decoding → Quick preview while dragging the timeline).
* **Decoding → Graphics card – fastest** keeps decoded frames on the graphics card (no copy back to memory) – the biggest gain
  with 4K and with three videos. Settings shows which decoder each video really uses.
* **Lighter playback when zoomed out**: while playing, pictures shown below 100 % are rendered only as large as
  they appear; paused, zoomed in, with the loupe, the artifact amplifier or the difference view everything is full
  resolution (pixel values read "pause for exact values" meanwhile).
* **Analysis decodes HEVC / AV1 on the GPU** (NVIDIA NVDEC – Settings → Analysis, under Show advanced
  options): Score, Auto-align and the HDR read-out. H.264 stays on the CPU, which is faster for it (starting the GPU decoder costs
  more than it saves). If GPU decoding fails, the job simply runs again on the CPU.
* Files are read ahead (up to ~20 s) into memory, so playback from slow or network drives is smoother and
  stepping back into what you just played does not touch the disk. The bit-rate scan and the long analyses run at
  lower priority so playback stays smooth.

### Pixel-peeping
* Scaling filters nearest / bilinear / bicubic / Lanczos, pixel grid (G), pixel readout (P) with RGB, hex,
  10-bit values and ΔE2000 against the reference. For **HDR (PQ / HLG)** clips the readout also shows the real
  brightness in **nits**, measured from the original signal (pause first).
* **Loupe (Q)**: a magnifier in every pane that follows the cursor. **Alt + wheel** changes its magnification.
* **Channel view (C)**: R, G, B, luma, or one of the two chroma channels (Cb, Cr) as grayscale. Chroma shows
  4:2:0 vs 4:2:2 and color smearing very clearly.
* **Artifact amplifier (E)**: exaggerates compression damage so it is easy to spot. Strength slider next to it.
  * *Detail boost*: strong sharpening; ringing, mosquito noise and blocking jump out.
  * *High-pass*: only the fine detail on gray; noise, smearing and blocks become visible texture.
  * *Block edges*: colors the 8×8 block boundaries that are stronger than the picture around them
    (smooth gradients and noise cancel out, so this shows real blocking).
  * *Banding*: stretches gentle gradients so steps and posterization show up.
* Frame type and size of the frame on screen (I / P / B · KB) in the bottom label of every pane.

### Black bars
**B** (or Tune → Black bars) ignores letterbox / pillarbox bars. Bars are measured in the background from
**frames spread across the whole video** (16, the same moments in every video), so a film that opens on black, a
night sky or a studio logo that fills the frame does not mislead it: only what is black in nearly every bright
frame counts as a bar. Each row and column is judged by its typical brightness, so subtitles or a logo inside a
bar don't count as picture, and uneven bars (picture higher than center) work. When versions of one video differ
by a line or two about where a bar ends, they all get the same picture area. The Tune tab shows what was found
for each video.

If the result is not what you want (a film that changes shape between scenes, say), pause on a bright shot and
press **Detect on this frame** (Shift+B, or right-click the picture): that frame alone decides, until you detect
again or open another file. A dark part of the picture that stays at the edge through the whole video can still
be taken for a bar; if no frame shows it bright, switch "Ignore black bars" off for that comparison. With bars
ignored, the picture areas are lined up and scaled to each other, and every measurement (pixel readout, frame
metrics, auto-align) skips the bars. The quality score always leaves bars out
(the tooltip of its Picture size row shows the size it measured).

### Quality score – which version looks better (no original needed)
Analyze tab → **Score videos (Ctrl+K)**. Every open version is looked at in the same places of the same frames, and
each one is compared with each other one. You get a 0–100 score plus a verdict in plain words, such as *"B looks
clearly better than A: it is sharper, with fewer compression artifacts and less banding."* The best version's card is
outlined in its video's color and carries a tick badge on its corner (a tie shows no tick). The explanation above the
button steps aside while a result is showing; rest the mouse on **Score videos** to read it again.

**What can't win a score.** A poor copy doesn't win because someone sharpened it, raised its contrast, added grain,
repeated its frames, enlarged it or burned subtitles into it: only detail the other version really lacks counts. When
one version only has stronger edges, the verdict says so and names no winner for it.

**No winner.** Instead of guessing, the score says so when the versions show different pictures, are framed
differently, or when one is HDR and another is not. The measurements are still shown. Changing an offset, the black
bars or a video clears the score, because it no longer fits what you see.

Under the verdict, each row shows one measurement for every video. Rest the mouse on a row to read what it means
and whether higher or lower is better. A bar's color tells you which video it belongs to (the same color as the
video's letter); its length shows how much. The rows:
* **Sharpness & detail** – how much fine detail the picture really holds, as % of the most detailed version. A 1080p
  copy and a 4K one are measured on the same scale. Sharpening adds nothing.
* **Compression artifacts** – the small squares of a video squeezed too hard (block edges on the 8×8 / 16×16
  grid), and fine texture that is wiped out in one patch and kept in the next, as H.264, HEVC, VP9 and AV1 do.
* **Banding** – stripes and flat patches where the picture should be smooth (skies, walls, skin), whether from too few
  shades or from compression. Found by comparing the versions with each other, so it needs at least two.
* **Ringing** – halos / mosquito noise next to hard edges. Shown, but not scored: a clean sharpener makes them too.
* A dash (—) in these rows means it can't be measured, for example because heavy grain hides it. It then counts neither
  for nor against a version.
* **Grain / noise** and **bits per pixel** are shown for information but not scored (grain can be wanted).
* **Picture size** – by its everyday name (SD, HD, Full HD, 2K, 4K …), so a few pixels more or less between two
  versions do not look like a difference. The row's tooltip gives each video's exact size.

Made for unfinished or damaged downloads: only the time ranges that every version really contains are sampled
(the end of an unfinished file and holes in the data are found from the file itself), points where a version cannot
be decoded cleanly are skipped, and parts of the picture that show something else in one version (subtitles, a logo)
are left out. A note appears under the result only when something was skipped or looks wrong (an unfinished file,
damaged spots). The score measures at 24 places spread over the video. Scores are relative: they compare
versions of the same video, not different videos. The score uses your time offsets and always leaves detected
black bars out, whether or not "Ignore black bars" is on.

What it can't tell: in a shot where nothing moves, dirt or noise that stands perfectly still looks much like detail.
Small differences are called "too close to call"; a moderate one reads "is probably better", a big one "looks clearly
better".

### Measuring
* The **Graph** strip above the timeline (Ctrl+G) shows the **bit rate** over time for every video (with key
  frames marked); click the graph to jump there.
* The **Difference view** compares the other videos against the **Reference** you pick at the top of its section
  (Tune tab).
* Live luma waveform + histogram, crushed-black / clipped-white percentages (Analyze tab).

### Aligning two exports
* **Auto-align (Ctrl+Shift+A, Tune tab)**: finds the time offset by matching the motion of the clips (searches
  ±5 s by default) and then the pixel shift by phase correlation. A progress bar shows how far it is, and
  **Cancel** stops it. It also stops, and says so, when you change an offset, the reference or the black bars
  while it works.
* Or set the offsets by hand in Tune: time (frames) and shift X / Y (pixels, 0.1 px steps).

### In / Out, loop, sessions
* **I** / **O** set In and Out points, **X** clears them. With **Loop (L)** on, playback loops between them.
* **Sessions** (☰ menu, Ctrl+Alt+S to save, Ctrl+Shift+O to open) store the files, offsets, black-bar
  setting, In / Out, layout, zoom and view options in a small `.vcsession` file. A video that cannot be found when you open a session
  stays in the file when you save it again, until you open another video in its place.

### Info (under the videos)
As soon as a video is open, the **Info** panel under the pictures lists what each file is: container, codec,
resolution, frame rate, bit rate, color, HDR and audio details. Each video's values sit under its own picture
(side by side layout), and rows that differ between the files are tinted red. Tick **Only show differences** to
see just those rows; the app remembers this. Click the panel's heading (or press **F8**) to fold the table away
and give the pictures the room; click again to bring it back. In a short window (under 700 px tall) the table
starts folded until you open it once; after that the app remembers your choice. Drag the edge between the pictures and the panel to
make it taller or shorter; the height is remembered too. Hover a shortened value, such as a long folder path, to
read it in full. While the panel is open, the small details line on each picture ("1920×1080 · 24 fps · H.264 …")
is hidden, because the panel already shows it; the letter and file name stay.

### Export
Camera button: save or copy the comparison picture, save a full-size frame of each video as a **16-bit PNG**,
or export the Info table as a CSV file.

## Keyboard
| Key | Action | Key | Action |
|---|---|---|---|
| Space | play / pause | ← → , . | previous / next frame |
| Shift / Ctrl + ← → | jump 1 s / 10 s | Home / End | go to In (start) / Out (end) |
| I / O / X | set In / set Out / clear | L | loop |
| F1–F5 | layouts | 1 2 3 · Tab | flip to video · next video |
| W | wipe direction | T | auto flicker |
| F / Z | fit / 100 % | + − | zoom |
| G / H / P | grid / labels / pixel readout | Q | loupe (Alt + wheel = magnification) |
| C / Shift+C | channel view | E / Shift+E | artifact amplifier mode |
| B | ignore black bars | Ctrl+G | graph strip |
| Esc | exit fullscreen / stop flicker / leave a number box | | |
| Ctrl+K | quality score (no original needed) | | |
| Ctrl+Shift+A | auto-align | [ ] | difference gain |
| Ctrl+O | open video | Ctrl+Shift+O / Ctrl+Alt+S | open / save session |
| Ctrl+S / Ctrl+Shift+S | save view / native frames | F9 | side panel (was I) |
| F11 | fullscreen | Ctrl+, | settings |
| F8 | info under the videos | Ctrl+/ | list of keyboard shortcuts |
| Ctrl+1 / 2 / 3 | hold / release video A / B / C | Ctrl+0 | release all held videos |

## Notes
* Pixel values and the per-frame metrics are measured on the decoded frame converted to RGB (HDR is tone-mapped
  to SDR for display), not on raw YUV. To rule out the hardware decoder, set Settings → Playback & decoding → Decoding to *Off – use the processor (slowest)*.
  The score and the HDR nits readout use the original YUV data through FFmpeg.
* Without FFmpeg you still get the basics (metadata from mpv, black bars detected on the frame on screen,
  position-only auto-align), but no score, bit-rate graph or nits readout.
* Differently sized videos are aligned by normalized position, so a 1080p and a 4K version of the same shot line up.
