# How VidVsVid is built

Update this file in the same commit as the code it describes. `CLAUDE.md` has the short map and the rules;
`docs/DEVELOPING.md` has set-up, build and test commands.

## The idea in one paragraph

Each open video (A, B, C) has its own mpv player (`slot.py`). mpv does not draw to the screen: it renders every
frame into an OpenGL texture. One Qt OpenGL widget (`canvas.py`) draws those textures side by side, stacked,
as a wipe, as a difference or one at a time, with one shared zoom, pan and time. A see-through widget on top
(`overlay.py`) draws the labels and read-outs. Anything that must be exact for a whole clip (VMAF, PSNR, SSIM,
bit rate, HDR levels) is not measured from the screen: FFmpeg / ffprobe run as separate programs on the real
video data (`jobs.py`).

## Modules (`vidvsvid/`)

| File | What it owns |
|---|---|
| `app.py` | Start-up: one-window rule, logging, Qt application, quiet test mode, the "engine missing" message. `main(on_ready=)` lets tools drive the real window. |
| `window.py` | The main window: bars, the info panel under the picture, side panel (Analyze / Tune), playback, opening files, sessions, running jobs and showing their results, saving settings, the menu, first-start decisions. The largest file. |
| `canvas.py` | The OpenGL picture area: shader, layouts (`compute_cells`), drawing, pixel read-back, `capture()` for measurements and saved frames, the one-off orientation probe. If the graphics cannot be set up, `gl_error` holds the reason and the overlay explains it. |
| `slot.py` | One video: its mpv player, render target, decoding mode, recent-frame cache, time and offsets. |
| `overlay.py` | Text drawn over the picture: file chips, empty-slot prompts (with the logo and the "Compare versions of a video" title while nothing is open, `Overlay.empty_lines`; the logo is the first thing to step aside in a small pane), the drop label, pixel values, loupe label, the "graphics can't show the videos" message. `hide_details` (set by the window while the info panel is open) leaves out each picture's details line. |
| `widgets.py` | Custom controls: icons (drawn in code), file chips, timeline, metadata table, scopes, graph strip, result views, the app icon and mark (redrawn from the logo artwork in `docs/brand/`: `_mark_paths`; icons under 48 px are set on whole pixels without the badge, `_draw_small_icon`; `save_app_ico` writes every size into one .ico). Also the text-size scale for everything drawn by hand: `FS_CAPTION / FS_BODY / FS_HEAD / FS_TITLE / FS_NUMBER` = 12 / 13 / 15 / 17 / 30 px and one bold weight (`BOLD`); nothing under 12 px. `overlay.py` uses the same constants. |
| `wheel.py` | `guard(root)`: the mouse wheel changes a list, number box or slider only after it was clicked; otherwise the panel around it scrolls. Used by the side panel and Settings. |
| `settings_dialog.py` | The Settings window (things you set once); expert rows only show with "Show advanced options". `theme.py`: colors and the Qt style sheet (see below). |
| `jobs.py` | Background work on a thread (`Job`), each running FFmpeg or ffprobe: packets and bit rate, thumbnails, whole-clip comparison, frames for the score, black bars of a whole video (`clip_bars`), HDR read-out. Handles cancel, timeouts, GPU-decode fallback. `AnalysisError` carries a plain sentence plus raw details. |
| `analysis.py` | Frame maths with NumPy: per-frame metrics, black-bar detection, alignment in time and position. |
| `quality.py` | The no-reference score: meters (detail, blocking, banding, ringing, grain), the 0–100 score and the plain-words verdict. |
| `metadata.py` | Turns ffprobe (or mpv) output into the Info table. `filecheck.py`: why a file will not open (unfinished download, empty, missing). |
| `session.py` | `.vcsession` files. `load()` is the one place that checks, repairs and fills in, every field (an unusable value is removed, so the window uses its default); versions only add fields. A session waits for its videos to load (`MainWindow._pending_session`); opening or closing another video ends the wait. Its reference is restored before its offsets (they are counted in the reference's frames). |
| `about.py` | The app's own small windows: `MessageDialog` (every message), `AboutDialog`, `WhatsNewDialog`. `dialogs.py` is the one entry point the rest of the app calls. Their look ("End credits", from `docs/mockups/direction-c.png`) is defined once at the top of the file: colours, text sizes and `update_band` (the yellow band shown only when a newer version is ready). About opens with the logo as the artwork stacks it: the mark, the name (`logotype`: the artwork's own lettering, `assets/wordmark.png`, with a plain-text fallback) and the tagline (`util.APP_TAGLINE`). |
| `tour.py` | First-run tour, drawn on top of the main window. Steps come from `MainWindow.tour_steps()`. |
| `updates.py` | Version comparison, reading `CHANGELOG.md` for "What's new", the update check against GitHub's newest release, the installed copy's download and start of the new installer, and `startup_plan()` (tour on a fresh install, What's new after an update). No window code. |
| `quiet.py` | Quiet test mode: windows that cannot be seen or take focus. Source runs only. |
| `single.py` | One window only: later launches hand their files to the open one. `winshell.py`: the Explorer "Compare" entry (current user, no admin). |
| `util.py` | The version (`APP_VERSION`), where the app runs from, the data folder, logging, finding FFmpeg, number formatting. `PRO_TOOLS` (False for now, Ali 2026-12-02): "Measure this frame" with Shift-drag regions (`MainWindow.measure`, `MetricsView`) and "Analyze whole clip" (`analyze_clip`, `ClipQualityView`, the VMAF model setting) are kept for a later Pro version. Their widgets are still built, inside `frame_tools` and `clip_group`, which stay hidden; their keys (M, Ctrl+R), the Shift-drag region and the region saved in a session are switched off; the Reference choice moves into the Difference view. Set it to True to bring them all back. |

## Things that are easy to get wrong

* **Threads.** mpv calls back on its own threads and jobs run on worker threads. Only Qt signals cross into
  the window. A cancelled job emits nothing, so whoever cancels resets the buttons; late signals from a
  replaced job are ignored (`_start_job` → `live`).
* **Jobs know their videos** (`job.slots`). Replacing or closing a video stops only the jobs that use it.
* **Black bars are never judged from one frame by themselves.** A dark part of the picture at an edge looks
  like a bar on a single frame (`analysis.bar_sizes`: too big, never too small). `jobs.clip_bars` reads 16
  frames spread over the timeline (the same moments for every video; exact times for videos under 160 s,
  key frames for longer ones), and `analysis.combine_bars` takes, per side, the smallest bar after setting one
  frame in eight aside (a full-frame logo). Sizes are in coded pixels (`crop_coded`). `MainWindow._bars_coded`
  is the one place that turns them into the picture area: it first makes nearly equal bars of the open videos
  equal (`analysis.shared_bars`), then drops bars under 1 % of the frame. "Detect on this frame" runs the same
  job on the one frame on screen. The picture on screen is only measured without FFmpeg or for a rotated
  video. How dark counts as black is fixed in the code (`analysis.BAR_THRESHOLD`, video level 24), not a setting. Score
  and Auto-align wait for running measurements (`_wait_for_bars`; both can wait at once, each runs once the
  bars are in; `_after_bars` is the first one waiting).
* **Phone videos (turned pictures).** mpv reports the stored frame size before the turn the file asks for;
  FFmpeg hands out every frame already turned upright. `Slot.coded` is therefore kept upright (a stored
  1920×1080 frame shown upright is `(1080, 1920)`), so "coded pixels" everywhere (bars, the score, Auto-align,
  HDR read-out) mean the upright frame, and display pixels map onto them by scaling alone. No FFmpeg call may
  use `-noautorotate`.
* **Stretched pixels (HDV 1440×1080, DVD).** `Slot.coded` is the stored size, `Slot.dims` the shown size
  (mpv's `dwidth`/`dheight`). `window.shown_size` turns a stored picture size into its shown shape. The score
  reads frames at that shape (`plan[i]["shape"]`, passed to `jobs.sample_luma(shape=…)`, which stretches the
  frame like the player) and compares framing and detail on it; its size row and bits per pixel keep the stored
  size. Auto-align compares framing on the shown shape too.
* **Asking mpv while it decodes waits.** A property read (`Slot._get`) blocks until mpv answers, measured up
  to ~30 ms during a 4K seek. Anything read many times a second uses the values mpv pushes (`Slot._pushed`:
  `time-pos`, `seeking`, `eof-reached`, `video-frame-info`), as the frame-cache poll does every 20 ms; a
  direct read is kept for checks made once (`_cache_after_render`).
* **Live scopes** capture every video at its own shape fitted in 480×480 (`window.scope_size`; `capture` takes
  one size per video), so no empty border counts as crushed black, and they skip the capture while scrolled out
  of sight (`_scopes_in_view`).
* **GL context.** Anything touching textures runs between `makeCurrent()` and `doneCurrent()`. mpv render
  contexts are freed before their players shut down.
* **"Lighter playback"** renders zoomed-out playing video smaller than real size. `capture()` goes back to full
  size when a caller needs more pixels (saved frames, measurements) and restores it afterwards.
* **Window width.** Below 1380 px the timeline moves to its own row; below 1100 px chips shorten and the volume
  slider and clip length step aside (`_fit_narrow`); toolbar words turn into icons when squeezed
  (`_fit_toolbar_words`). The smallest window is set from the screen (`window_sizes`), never under 900×560.
  `tests/test_quiet_mode.py` checks the real window at three sizes.
* **File names in tight places.** Versions of one film are named alike, so a shortened name must keep the part
  that differs. `util.name_parts(names)` splits every open name into (start, core, end), the core being the
  words only that name has ("BluRay"); `util.fit_name(parts, width, measure)` gives the longest form that fits
  and still shows the core. Used by the top-bar chips (`SlotChip.set_name_parts`, fed by
  `MainWindow._update_slot_names`), the info headings and its "File name" row, the Reference
  list and the labels over the picture. Folder paths are still cut in the middle.
* **Colours.** `theme.BRAND_YELLOW` (the logo's yellow) is the only yellow: video B, notes on the picture,
  warnings, the update band. A video's colour follows it everywhere (chip, picture label, info column, score
  card, every bar of the score rows); the winning score card is outlined in its own video's colour and carries
  the logo's tick badge (`widgets.draw_tick_badge`), only when the verdict names a winner (ahead by at least
  `quality.SAME_WITHIN` = 2 points; closer, it says "about the same"). The accent blue is for the selected, the
  focused and the one filled main button (`QPushButton#primary`: Score videos, the tour's Next).
* **The score panel** (`widgets.ScoreView`, hand-drawn). A card is one line, centred: the video's letter in
  its disc, then the score (30 px, centred on the digits' own height). Nothing else is in a card; the winner's
  tick badge lies on the card's lower right corner, on the outline, as it sits on the logo's pane. The
  verdict (`quality.verdict`) is words, never numbers. Each row shows a name, a value and a bar: the bar's
  colour says which video, its length how much, and nothing else (no ticks, no red). What a row means is its
  tooltip (`ScoreView.ROWS`, `tip_at`): 20 plain words at most, saying whether higher or lower is better
  (`tests/test_score_panel.py` counts). Picture size is a name (`quality.size_name`: SD, HD, Full HD, 2K,
  4K …); the exact pixels are in that row's tooltip. Under the rows comes only what went wrong while measuring
  (an unfinished file, skipped points, an HDR version next to an SDR one: `window.hdr_mix_note`); how it was
  measured goes to the log.
* **How many sample points.** The score measures at `window.SCORE_POINTS` = 24 places; there is no setting
  (a Quick 12 / Normal 24 / Thorough 48 list was removed on 2026-12-02). Measured on six encodes of a
  3¼-minute 1080p film, nine comparisons, every evenly spread starting position, against 192 points: 12 points
  named another winner in 3 of 144 runs (a near-tie) and moved a score by up to 12; 24 points never named
  another winner (scores within 1 to 3 points, at most 8.5); 48 points the same winner, scores within 1 to 1.5
  (at most 3.7), for twice the time. Time grows with the points: about 0.6 s a point for two 1080p videos, 3 s
  a point for two 4K HEVC videos. Not measured on a feature-length film.
* **Finished FFmpeg runs leave the job.** `Job.run` takes its process out of `job.procs` when it ends. On
  Windows a `Popen` keeps everything it read, so a job that kept them held every decoded frame until it ended
  (13 GB while scoring 4K test clips).
* **Finished jobs are freed.** `MainWindow._start_job` makes the window the job's parent and deletes it on the
  window's thread when `Job.finished` fires (always last, also after a cancel); `Job` drops its work function
  then. The handlers connected to a job's signals hold it only weakly: a strong hold is a loop Python cannot
  see (the signal keeps the handler alive from C++), which kept every job and what its work held (a 4K frame
  save: ~66 MB a video) until the app closed. The app's own small windows are deleted after they close
  (`about.run`), and full-size capture targets after each `capture()` (`canvas.CAPTURE_KEEP_PX`).
* **HDR read-out.** The real HDR values of a frame are read by FFmpeg only while the pixel read-out is on and
  the mouse is over a picture (`_request_hdr`); a frame FFmpeg could not read is not asked for again
  (`hdr_failed`).
* **Text sizes.** 13 px is the base of the main window and Settings (`theme.py`); 12 px is only for captions
  that are not needed to do the work: the status bar's hint, group titles, and grey explanation lines marked
  with `_muted(..., caption=True)` (style rule `QLabel#muted[caption="true"]`). Grey lines that report a result
  (score, measure, clip, align status, the black-bar read-outs) are body text. Nothing is under 12 px;
  `tests/test_devibify_text.py` checks the built window's fonts. Below 1100 px the Loop button is its icon only.
* **The Analyze tab's explanation** (`score_intro`) shows only while there is no score result and none is
  running (`_update_score_intro`); the same words are the Score button's tooltip.
* **Closing the last video** returns the bar to what a fresh start shows (`_show_fresh_start`: zoom read-out,
  audio choice, Bars, the status hint); nothing is saved by it.
* **Info panel under the picture.** If the user has never chosen, it starts folded in a window under 700 px
  tall (`INFO_OPEN_FROM`). A cell's text stays centred under its picture while it fits there; a longer text may
  use the room up to halfway to the next column (`info_text_bounds`) before it is cut.
  It shares the picture area's left edge and width, so the table's x
  coordinates are the picture area's. `MainWindow._align_info` hands the table the left and right edge of every
  open video's pane (`canvas.compute_cells`, side by side only) and `widgets.info_columns` centres each column of
  values under its picture; a column leaves that centre only as far as the property names on the left force it
  to, and narrow panes or other layouts share the width evenly. All cells are drawn by `_InfoDelegate` (one line,
  shortened with the full text in the tooltip); `InfoHeader` draws the column heads. `_fit_info` shows the panel
  only while a video is open and keeps the table to its rows' height, at most about two fifths of the height it
  shares with the picture, which always keeps 200 px. The picture's resize event (an event filter) re-fits it.
  `tools\look.py --shots info` photographs every state and writes `info.json`, which `test_quiet_mode.py` checks.
  The 6 px strip above its heading (`info_edge`) drags the table's height (remembered as `info_height`, 0 =
  automatic; double-click goes back to automatic). `info_open` is only saved once the user folds or opens the
  panel; until then a window under 640 px tall starts with it folded. While the panel is open the overlay's
  details line on each picture is hidden (`overlay.hide_details`).
* **Side panel.** Hidden while no video is open, whatever the saved preference (`_update_side_visible`); the
  "panel" setting only changes when the user toggles it. When the panel is narrower than `NARROW_SIDE` (440 px,
  a window under 1040 px) `_fit_side_content` puts Cancel on its own row and shortens button texts, so neither
  tab ever scrolls sideways. `side_width()` itself is unchanged.
* **Settings saved since the UI audit** (all optional, a missing key gives the old behaviour): `info_only_diff`,
  `info_height`, `settings_advanced`, `settings_geometry`. The tone map is saved by its engine word (item data),
  so values written by older builds still select the right item.
* **Style sheet images.** Qt style sheets need image files for the drop-down arrow and the check-box tick.
  `app.py` calls `theme.write_assets()` at start (draws them, 1x and @2x, into a per-version temp folder) and
  passes the folder to `theme.build_qss()`. If writing fails, `write_assets` returns None and `build_qss` gives the
  plain sheet without the images (`theme.QSS`, also what tests import).
* **Which controls are enabled.** `MainWindow._update_actions` is the one place that turns buttons, menu items
  and shortcuts on or off for what is open now, each disabled one with a tooltip that says why. Call it after
  anything that changes this (a video opens, closes or finishes loading, a job starts or ends, results arrive);
  do not enable or disable those controls elsewhere.
* **Saving and exporting.** The picture is read on the window's thread (OpenGL lives there, `canvas.capture`),
  then `MainWindow._save_in_background` writes the files on a worker thread, with a busy cursor and the save /
  export items off until it ends.
* **Dropping files.** The whole window accepts drops. The canvas works out where a drop would land
  (`canvas._drop_plan`) and keeps it in `canvas.drop_target` (rect in device px, words such as "Drop to replace B"),
  emitting `dropTargetChanged`; the overlay draws the blue outline and label, and leaves out that pane's own
  "Open …" prompt meanwhile.
* **Where files go.** Built app: `data\` next to the exe (settings `.ini`, `vidvsvid.log`, last run's log as
  `vidvsvid.previous.log`), or `%LOCALAPPDATA%\VidVsVid` if that folder is read-only. From source:
  the registry and `%LOCALAPPDATA%`, unless `VC_DATA_DIR` is set.
* **The old name (VideoCompare, up to 2.3).** `util.make_settings` copies `VideoCompare.ini` (or the old
  registry settings) to the new name once, when the new one does not exist yet, and leaves the old one alone:
  an update keeps its settings and gets What's new, not the tour. Session files keep `"app": "VideoCompare"`
  when written (`session.APP_MARK`) because older builds refuse anything else; both names are accepted when
  read. `winshell` reads an entry under the old registry name as ours and deletes it whenever it writes the
  new one, so the menu never shows "Compare" twice. The single-window name is new, so an old and a new build
  run side by side without handing files to each other.
* **Explorer entry.** A start only re-points the "Compare" entry when the registered copy no longer exists
  (the folder was moved). A second copy never takes it over by merely starting.
* **First start.** `updates.startup_plan`: no settings at all → tour; settings but an older (or no)
  `last_run_version` → What's new, once; otherwise nothing.
* **Updates.** The app only reads GitHub's "latest release" for `updates.GITHUB_REPO`. With no repository set,
  checks are off. Two kinds of copy:
  * **Installed** (`util.is_installed()`: the installer put `VidVsVid.installed` next to the exe). Settings
    and the log live in `%LOCALAPPDATA%\VidVsVid`, never in the install folder. When a newer release has a
    `VidVsVid-Setup.exe` asset, `UpdateChecker` downloads it in the background to `%TEMP%\VidVsVid-update`
    (states `downloading` with `percent`, then `ready`), checking its size and GitHub's SHA-256 `digest`; a
    whole file already there is reused. About's band and the status-bar chip then offer "Restart to update":
    `UpdateChecker.install()` starts the installer detached with `/S /UPDATE` and fires `installStarted`, and
    the window closes. The installer waits for the exe to be free (up to a minute), replaces the program
    files, and opens the app again. A failed download falls back to the Download button (`download_failed`).
  * **Portable** (the zip): never replaces itself; About offers "See what's new" and "Download".
  `VC_UPDATE_INSTALL=1` (source only) makes a run from source behave as installed, for tests; a quiet run only
  logs the installer command instead of starting it.
* **Installer** (`installer\VidVsVid.nsi`, NSIS 3 Modern UI). Current user only (`RequestExecutionLevel user`,
  `%LOCALAPPDATA%\Programs\VidVsVid`), so updating never asks for an administrator. Pages: Welcome, folder,
  progress, Finish ("Open VidVsVid", desktop shortcut). Look: the About window's near-black (`MUI_BGCOLOR`)
  with pictures drawn from the mark by `tools\make_installer_art.py`. Start menu shortcut and an entry in
  Settings → Apps (HKCU). It removes only its own files (never the whole folder, which the user may have
  chosen); the uninstaller first runs `VidVsVid.exe --unregister-shell` to take away the Explorer entry if it
  points at this copy. Settings stay after uninstalling.

## Build

`build_portable.ps1` runs PyInstaller (windowed, one folder), bundles `CHANGELOG.md` inside the app, then
copies libmpv, FFmpeg, the user guide, `LICENSE`, `THIRD-PARTY-NOTICES.md` and `licenses\` next to the exe and
zips the folder. It stops if a licence file is missing. Then, if NSIS is installed, it draws the installer
pictures and makes `dist\VidVsVid-<version>-Setup.exe` from the same folder.
