"""Run the real VidVsVid window behind all other windows (never focused) and save screenshots of it.

    .venv\\Scripts\\python.exe tools\\look.py --out <folder> [--size 1480x920] [--shots main,settings,...] [videos...]

It always runs in quiet test mode (VC_TEST_QUIET=1) with its own settings folder (<out>\\data), so it never
touches your settings, your open VidVsVid window or the Explorer menu. Besides the PNG files it writes
<out>\\result.json: which videos loaded, whether every window was quiet, and the shots taken.
Shots: main, settings (every page, plain and with advanced options), shortcuts, empty (closes the videos: put
it last), plus anything registered in SHOTS below."""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def parse():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--size", default="1480x920")
    ap.add_argument("--shots", default="main")
    ap.add_argument("--hold", type=float, default=0.0, help="keep the window up this many seconds before closing")
    ap.add_argument("--first-start", choices=("none", "fresh", "updated"), default="none",
                    help="fresh = no settings yet (the tour should appear); updated = last run was 2.2.0 "
                         "(What's new should appear); none = an ordinary start")
    ap.add_argument("--updated-from", default="2.2.0", help="with --first-start updated: the version that ran last")
    ap.add_argument("--feed", help="JSON file standing in for GitHub's 'latest release' answer (update check); a "
                                   "CHANGELOG.md next to it stands in for the new version's own")
    ap.add_argument("--stand-in-repo", help="pretend this GitHub repository (owner/name) is set, to see the "
                                            "GitHub links; nothing is contacted")
    ap.add_argument("--stand-in-name", help="show this name in About instead of the real one (for screenshots "
                                            "that go to an outside reviewer)")
    ap.add_argument("files", nargs="*")
    return ap.parse_args()


def main():
    args = parse()
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    os.environ["VC_TEST_QUIET"] = "1"
    data = os.path.join(out, "data")
    os.environ["VC_DATA_DIR"] = data
    os.makedirs(data, exist_ok=True)
    ini = os.path.join(data, "VidVsVid.ini")
    if os.path.isfile(ini):
        os.remove(ini)
    if args.first_start != "fresh":
        from vidvsvid import util
        last = args.updated_from if args.first_start == "updated" else util.APP_VERSION
        with open(ini, "w", encoding="utf-8") as f:
            f.write(f"[General]\nlast_run_version={last}\n")
    if args.feed:
        os.environ["VC_UPDATE_FEED"] = os.path.abspath(args.feed)
    else:
        os.environ.pop("VC_UPDATE_FEED", None)

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from vidvsvid import app as vc_app
    from vidvsvid import quiet
    if args.stand_in_name:
        from vidvsvid import about
        about.CREATOR = args.stand_in_name
    if args.stand_in_repo:                       # preview the windows as they look once a repository is set
        from vidvsvid import updates
        updates.GITHUB_REPO = args.stand_in_repo

    w, h = (int(v) for v in args.size.lower().split("x"))
    files = [os.path.abspath(f) for f in args.files]
    result = {"files": files, "loaded": [], "quiet": True, "shots": [], "errors": []}

    def save(widget, name):
        path = os.path.join(out, name + ".png")
        if widget.grab().save(path, "PNG"):
            result["shots"].append(name + ".png")
        else:
            result["errors"].append("could not save " + name)

    def check_quiet():
        for tl in QApplication.topLevelWidgets():
            if tl.isVisible() and not quiet.is_quiet(tl):
                result["quiet"] = False
                result["errors"].append("not quiet: " + (tl.windowTitle() or type(tl).__name__))

    def script(win):
        """Steps of the run. Each `yield n` waits n milliseconds with the event loop running."""
        if w < win.minimumWidth() or h < win.minimumHeight():
            # stand in for a small screen: the app sets its smallest size from the screen it starts on
            from vidvsvid.window import window_sizes
            (mw, mh), _start = window_sizes(w + 16, h + 40)
            win.setMinimumSize(mw, mh)
        win.resize(w, h)
        waited = 0
        while waited < 20000 and not all(win.slots[i].has_media for i in range(len(files))):
            yield 200
            waited += 200
        result["loaded"] = [bool(win.slots[i].has_media) for i in range(3)]
        result["in_front_of"] = quiet.in_front_of(win)   # other programs' windows it covers: must be none
        result["opacity"] = win.windowOpacity()
        yield 1500                                   # first frames, metadata, layout settle
        check_quiet()
        wanted = [s.strip() for s in args.shots.split(",") if s.strip()]
        for shot in wanted:
            fn = SHOTS.get(shot)
            if fn is None:
                result["errors"].append("unknown shot: " + shot)
                continue
            yield from fn(win, save)
            check_quiet()
        if args.hold:
            yield int(args.hold * 1000)

    def on_ready(app, win):
        steps = script(win)

        def advance():
            try:
                delay = next(steps)
            except StopIteration:
                finish(app, win)
                return
            except Exception as e:  # noqa: BLE001
                result["errors"].append(repr(e))
                finish(app, win)
                return
            QTimer.singleShot(delay, advance)
        QTimer.singleShot(0, advance)

    def finish(app, win):
        result["errors"] += getattr(win, "_look_errors", [])
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2)
        win.close()
        QTimer.singleShot(300, app.quit)

    return vc_app.main([sys.argv[0]] + files, on_ready=on_ready)


# ------------------------------------------------------------------ shots
def shot_main(win, save):
    save(win, "main")
    yield 0


def shot_empty(win, save):
    """The window with nothing open (closes any videos first, so use it last when other shots need them)."""
    win.close_all()
    yield 600
    save(win, "empty")


def shot_settings(win, save):
    """Every page of Settings, then every page again with "Show advanced options" ticked (…-advanced)."""
    d = win.settings_dlg
    win.open_settings(0)
    adv = getattr(d, "advanced_chk", None)
    for suffix, on in (("", False), ("-advanced", True)):
        if on and adv is None:
            result_error(win, "settings: no 'Show advanced options' box")
            break
        if adv is not None:
            adv.setChecked(on)
        for row in range(d.nav.count()):
            d.nav.setCurrentRow(row)
            yield 250
            save(d, "settings-" + d.nav.item(row).text().lower().replace(" & ", "-").replace(" ", "-") + suffix)
    if adv is not None:
        adv.setChecked(False)
    d.hide()
    yield 0


def shot_shortcuts(win, save):
    """The keyboard shortcuts window, opened the way the ☰ menu opens it."""
    from PySide6.QtWidgets import QApplication

    from vidvsvid import about
    own = {n for k in type(win).__mro__ if k.__module__.startswith("vidvsvid") for n in vars(k)}  # not Qt's
    names = [n for n in own if "shortcut" in n.lower() and not n.startswith("_build")
             and callable(getattr(win, n, None))]
    names.sort(key=lambda n: (n.startswith("_"), not n.startswith(("show", "open")), n))
    if not names:
        result_error(win, "shortcuts: the main window has no method that opens the shortcuts window")
        return
    getattr(win, names[0])()
    yield 400
    dlgs = [w for w in QApplication.topLevelWidgets() if isinstance(w, about.ShortcutsDialog) and w.isVisible()]
    if not dlgs:
        result_error(win, f"shortcuts: {names[0]}() opened no shortcuts window")
        return
    save(dlgs[-1], "shortcuts")
    dlgs[-1].close()
    yield 0


def result_error(win, text):
    """Shots report problems through the window's `_look_errors` list, which main() copies into result.json."""
    if not hasattr(win, "_look_errors"):
        win._look_errors = []
    win._look_errors.append(text)


def shot_about(win, save):
    win.updater.check()                              # only does something when --feed is given
    yield 700
    win.show_about()
    yield 300
    d = win._about_dlg
    save(d, "about")
    # nothing in the window may be cut off: every label and button gets at least the room its text needs
    from PySide6.QtWidgets import QLabel, QPushButton
    for w in d.findChildren(QPushButton) + d.findChildren(QLabel):
        if not w.isVisible() or (isinstance(w, QLabel) and (w.wordWrap() or "<" in w.text())):
            continue
        need = w.fontMetrics().horizontalAdvance(w.text())
        if w.width() < need:
            raise AssertionError(f"About: '{w.text()[:30]}' is cut off ({w.width()} < {need} px)")
        if w.x() < 0 or w.x() + w.width() > w.parentWidget().width():
            raise AssertionError(f"About: '{w.text()[:30]}' runs off the window")
    if win.updater.state.get("status") in ("available", "ready"):
        save(win, "main-update-ready")
        d._show_available()
        yield 300
        new = [w for w in d.findChildren(type(d).__mro__[1]) if w.isVisible()]
        if new:
            save(new[-1], "whats-new-available")
            new[-1].close()
    d.close()
    yield 0


def shot_whatsnew(win, save):
    """What's new as the menu opens it, and scrolled to its end when it is long."""
    win.show_whats_new()
    yield 300
    d = win._whats_new_dlg
    save(d, "whats-new")
    bar = d.scroll.verticalScrollBar()
    if bar.maximum() > 0:
        bar.setValue(bar.maximum())
        yield 200
        save(d, "whats-new-end")
    d.close()
    yield 0


def shot_message(win, save):
    from vidvsvid import about
    d = about.MessageDialog(win, "Analysis failed",
                            "The comparison could not be run on these files. Check that both play, then try again."
                            "\n\nMore detail is in the log file:\nC:\\VidVsVid\\data\\vidvsvid.log",
                            details="[Parsed_libvmaf_4 @ 000001d2c5a7e2c0] could not load model\n"
                                    "Error while filtering: Invalid argument", kind="warning")
    about.run(d)
    yield 300
    save(d, "message")
    d._toggle()
    yield 300
    save(d, "message-details")
    d.close()
    yield 0


def shot_tour(win, save):
    if win._tour is None:
        win.start_tour()
    yield 400
    t = win._tour
    n = len(t.steps) if t is not None else 0
    for i in range(n):
        save(win, f"tour-{i + 1}")
        t._go(i + 1)
        yield 250


def shot_geometry(win, save):
    """No picture: writes where the controls of the top bar and the transport bar sit (geometry.json), so a
    test can check that nothing overlaps or is squeezed at this window size."""
    from PySide6.QtCore import QRect

    def rect(w):
        r = QRect(w.mapTo(win, w.rect().topLeft()), w.size())
        return [r.x(), r.y(), r.width(), r.height()]
    top = [win.menu_btn, *win.chips, *win.layout_btns.values(), win.wipe_dir_btn, win.zoom_label, win.fit_btn,
           win.one_btn, win.shot_btn, win.panel_btn, win.settings_btn]
    bottom = [win.prev_btn, win.play_btn, win.next_btn, *win.hold_btns, win.timeline, win.time_label,
              win.speed_combo, win.loop_btn, win.graph_btn, win.audio_combo, win.vol]
    geo = {"window": [win.width(), win.height()],
           "top": [rect(w) for w in top if w.isVisible()],
           "bottom": [rect(w) for w in bottom if w.isVisible()],
           "timeline": rect(win.timeline),
           "layout_buttons": [rect(b) for b in win.layout_btns.values()],
           "side_panel": rect(win.side), "canvas": rect(win.canvas)}
    geo["info"] = info_geometry(win)
    out = os.path.dirname(os.environ["VC_DATA_DIR"])
    with open(os.path.join(out, "geometry.json"), "w", encoding="utf-8") as f:
        json.dump(geo, f)
    yield 0


def info_geometry(win):
    """The info panel under the videos: where it and the picture are, and where each video's pane and its column
    of values sit (x in the picture area's own coordinates, which the table shares)."""
    from PySide6.QtCore import QRect

    def rect(w):
        r = QRect(w.mapTo(win, w.rect().topLeft()), w.size())
        return [r.x(), r.y(), r.width(), r.height()]
    c, t = win.canvas, win.meta_table
    dpr = c.dpr() or 1.0
    panes = {cell.slots[0]: cell.rect for cell in c.compute_cells(*c.size_px()) if cell.kind == "video"}
    return {"window": [win.width(), win.height()], "layout": c.effective_layout(),
            "visible": win.info_panel.isVisible(), "open": win._info_open,
            "canvas": rect(win.canvas), "panel": rect(win.info_panel), "table": rect(t),
            "table_shown": t.isVisible(), "rows": t.rowCount(), "content_height": t.content_height(),
            "gutter": t.gutter, "columns": [list(col) for col in t.cols],
            "panes": [[panes[s][0] / dpr, (panes[s][0] + panes[s][2]) / dpr] for s in t.slots if s in panes]}


def shot_info(win, save):
    """The info panel in each of its states: every row, differences only, with the side panel hidden, in the
    stacked layout, and folded away. Saves a picture of each and writes where things sit to info.json."""
    states = []

    def note(name):
        save(win, "info-" + name)
        states.append(dict(info_geometry(win), name=name))
    win.set_layout("side")
    win.panel_btn.setChecked(True)
    win.only_diff.setChecked(False)
    if not win._info_open:
        win.toggle_info()
    yield 400
    note("all")
    win.only_diff.setChecked(True)
    yield 400
    note("differences")
    win.panel_btn.setChecked(False)
    yield 400
    note("wide-differences")
    win.only_diff.setChecked(False)
    yield 400
    note("wide-all")
    win.set_layout("stack")
    yield 400
    note("stacked")
    win.set_layout("side")
    win.toggle_info()
    yield 400
    note("closed")
    win.toggle_info()
    win.panel_btn.setChecked(True)
    yield 200
    out = os.path.dirname(os.environ["VC_DATA_DIR"])
    with open(os.path.join(out, "info.json"), "w", encoding="utf-8") as f:
        json.dump(states, f)


def shot_analyze(win, save):
    """The main task from start to finish: Score videos (while it runs, then the verdict), then Measure this
    frame, with the side panel scrolled to what each step shows."""
    win.panel_btn.setChecked(True)
    win.tabs.setCurrentWidget(win.analyze_scroll)
    bar = win.analyze_scroll.verticalScrollBar()
    win.score_videos()
    yield 900
    save(win, "analyze-scoring")
    waited = 0                                       # the score first waits for the black-bar measurement
    while waited < 180000 and (win._after_bars is not None or "score" in win.active_jobs
                               or any(win._bars_busy(i) for i in win.loaded())):
        yield 300
        waited += 300
    yield 500
    save(win, "analyze-score")
    win.measure()
    yield 2500
    save(win.analyze_scroll.widget(), "analyze-panel")   # the whole tab, however far it scrolls
    bar.setValue(bar.maximum())
    yield 300
    save(win, "analyze-measure")
    bar.setValue(0)
    yield 0


def shot_tune(win, save):
    win.panel_btn.setChecked(True)
    win.tabs.setCurrentWidget(win.tune_scroll)
    yield 300
    save(win, "tune")
    win.tabs.setCurrentWidget(win.analyze_scroll)
    yield 0


def shot_graph(win, save):
    win.graph_btn.setChecked(True)
    yield 1500
    save(win, "graph")
    win.graph_btn.setChecked(False)
    yield 0


def shot_zoom(win, save):
    """Every video zoomed to the same spot (for the README): side panel hidden, 250 % around the upper left third."""
    win.panel_btn.setChecked(False)
    yield 300
    win.canvas.set_view(2.5, 0.3, 0.45)
    yield 1200
    save(win, "zoom")
    yield 0


def shot_bars(win, save):
    """Ignore black bars: switch it on, wait for the whole-video measurement, save the picture and write what
    was found for each video to bars.json."""
    win.bars_btn.setChecked(True)
    waited = 0
    while waited < 40000 and any(win._bars_busy(i) for i in win.loaded()):
        yield 200
        waited += 200
    yield 300
    save(win, "bars")
    found = [{"label": win.bars_labels[i].text(), "crop": win.slots[i].crop, "dims": win.slots[i].dims,
              "note": win._bars_note.get(i)} for i in win.loaded()]
    out = os.path.dirname(os.environ["VC_DATA_DIR"])
    with open(os.path.join(out, "bars.json"), "w", encoding="utf-8") as f:
        json.dump(found, f)
    yield 0


def shot_first(win, save):
    """Whatever the app shows by itself right after starting (use with --first-start)."""
    yield 1200
    save(win, "first-start")
    for name in ("_whats_new_dlg", "_about_dlg"):
        d = getattr(win, name, None)
        if d is not None and d.isVisible():
            save(d, "first-start-dialog")
            d.close()
    yield 0


SHOTS = {"main": shot_main, "settings": shot_settings, "about": shot_about, "whatsnew": shot_whatsnew,
         "message": shot_message, "tour": shot_tour, "first": shot_first, "geometry": shot_geometry,
         "bars": shot_bars, "info": shot_info, "analyze": shot_analyze, "tune": shot_tune, "graph": shot_graph,
         "shortcuts": shot_shortcuts, "empty": shot_empty, "zoom": shot_zoom}

if __name__ == "__main__":
    sys.exit(main())
