"""Background jobs that run ffmpeg / ffprobe: whole-clip quality, packet sizes, black-bar detection,
alignment fingerprints and HDR frame grabs. Every job runs on a worker thread and reports through Qt signals."""
import json
import logging
import math
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
from array import array

import numpy as np
from PySide6.QtCore import QObject, Signal

from .metadata import parse_pix_fmt
from .util import find_ffprobe, no_window_flags

log = logging.getLogger(__name__)

_FILTER_CACHE = {}


class Cancelled(Exception):
    pass


class AnalysisError(RuntimeError):
    """A failure with a plain message for the user; the raw ffmpeg output is kept in .details."""
    def __init__(self, message, details=""):
        super().__init__(message)
        self.details = details


GPU_ERROR_WORDS = ("cuda", "hwaccel", "nvdec", "cuvid", "failed setup")
TIMEOUT_TEXT = "FFmpeg took too long and was stopped."


class Job(QObject):
    """Run fn(job) on a thread. fn may call job.report(fraction, text) and job.check() (raises if cancelled).
    `finished` always fires last, also after a cancel: connect it to deleteLater so a job with a parent is freed
    on the window's thread once its work is over."""
    progress = Signal(float, str)
    done = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, fn, name="job", parent=None):
        super().__init__(parent)
        self.fn = fn
        self.name = name
        self.cancelled = False
        self.procs = []
        self.running = False
        self.error_details = ""       # raw text behind the last failure (for a "Details" button)
        self._lock = threading.Lock()
        self._thread = None

    def start(self):
        self.running = True
        self._thread = threading.Thread(target=self._run, daemon=True, name=self.name)
        self._thread.start()
        return self

    def wait(self, timeout):
        """Wait up to `timeout` seconds for the work to end; True when it has."""
        if self._thread is not None:
            self._thread.join(timeout)
        return not self.running

    def _run(self):
        try:
            res = self.fn(self)
            if not self.cancelled:
                self._emit(self.done, res)
        except Cancelled:
            pass
        except Exception as e:  # noqa: BLE001
            log.exception("%s failed", self.name)
            self.error_details = getattr(e, "details", "") or ""
            if not self.cancelled:
                self._emit(self.failed, str(e))
        finally:
            self.running = False
            self.fn = None            # let go of what the work held (frames to save, file lists) as soon as it ends
            self._emit(self.finished)

    def _emit(self, signal, *args):
        """A job still finishing while the app closes may outlive its Qt side: then there is no one to tell."""
        try:
            signal.emit(*args)
        except RuntimeError:
            log.debug("%s: nothing left to tell (closing)", self.name)

    def report(self, frac, text=""):
        if not self.cancelled:
            self.progress.emit(float(frac), text)

    def check(self):
        if self.cancelled:
            raise Cancelled()

    def cancel(self):
        with self._lock:              # same lock as popen: a process being started now is either in the list
            self.cancelled = True     # (and killed here) or sees the flag right after it registers (popen)
            for p in self.procs:
                try:
                    if p.poll() is None:
                        p.kill()
                except Exception:  # noqa: BLE001
                    log.debug("kill failed", exc_info=True)

    def popen(self, args, low_priority=False, **kw):
        """low_priority: run below normal priority so playback and the UI stay smooth (long background work)."""
        self.check()
        kw.setdefault("stdin", subprocess.DEVNULL)    # a keypress in a console can never reach ffmpeg
        p = subprocess.Popen(args, creationflags=no_window_flags(low_priority), **kw)
        with self._lock:
            self.procs.append(p)
            late = self.cancelled     # cancelled while this process was starting: cancel() could not see it yet
        if late:
            try:
                p.kill()
                p.communicate(timeout=5)
            except Exception:  # noqa: BLE001
                log.debug("kill after late cancel failed", exc_info=True)
            raise Cancelled()
        return p

    def run(self, args, timeout=None, low_priority=False, **kw):
        """Run to completion; returns (returncode, stdout bytes, stderr bytes)."""
        p = self.popen(args, low_priority=low_priority, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
        try:
            try:
                out, err = p.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                p.kill()
                out, err = p.communicate()
                self.check()
                log.warning("timed out after %s s: %s\n%s", timeout, " ".join(map(str, args)),
                            err.decode("utf-8", "replace").strip()[-600:])
                return (p.returncode or -1), out, TIMEOUT_TEXT.encode()
            self.check()
            return p.returncode, out, err
        finally:
            # finished: nothing left to cancel. On Windows a Popen keeps everything it read, so a job that left
            # its finished runs in the list held every frame it had decoded (4K: 33 MB a sample point per video)
            # until the whole job ended.
            with self._lock:
                if p in self.procs:
                    self.procs.remove(p)


# ------------------------------------------------------------------ capabilities
def ffmpeg_filters(ffmpeg):
    if not ffmpeg:
        return set()
    if ffmpeg in _FILTER_CACHE:
        return _FILTER_CACHE[ffmpeg]
    names = set()
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, timeout=20,
                             creationflags=no_window_flags())
        for line in out.stdout.decode("utf-8", "replace").splitlines():
            parts = line.split()
            if len(parts) >= 3 and re.match(r"^[TSC.|]{2,3}$", parts[0]):
                names.add(parts[1])
    except Exception as e:  # noqa: BLE001
        log.warning("could not list ffmpeg filters: %s", e)
        return names                  # not cached: the next call tries again
    if out.returncode == 0 and names:
        _FILTER_CACHE[ffmpeg] = names
    else:
        log.warning("could not list ffmpeg filters (exit code %s)", out.returncode)
    return names


def has_vmaf(ffmpeg):
    return "libvmaf" in ffmpeg_filters(ffmpeg)


# ------------------------------------------------------------------ GPU decoding for the analysis jobs
GPU_DECODE = True             # set from Settings → Analysis
_HWACCELS = {}
_HW_BROKEN = set()            # ffmpeg binaries whose CUDA decoding failed this session


def ffmpeg_hwaccels(ffmpeg):
    if ffmpeg in _HWACCELS:
        return _HWACCELS[ffmpeg]
    names = set()
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-hwaccels"], capture_output=True, timeout=20,
                             creationflags=no_window_flags())
        for line in out.stdout.decode("utf-8", "replace").splitlines()[1:]:
            if line.strip():
                names.add(line.strip())
    except Exception as e:  # noqa: BLE001
        log.warning("could not list ffmpeg hwaccels: %s", e)
    _HWACCELS[ffmpeg] = names
    return names


# Measured on an RTX 5080 laptop: starting NVDEC costs ~0.1–1 s per ffmpeg run, so for H.264 (and lighter codecs)
# the CPU is faster; for HEVC (10-bit, 4:2:2) and AV1 – heavy on the CPU – the GPU wins.
GPU_CODECS = ("hevc", "h265", "av1")


def gpu_worth_it(codec_id):
    c = (codec_id or "").lower()
    return any(c.startswith(k) for k in GPU_CODECS)


def hw_input_args(ffmpeg):
    """Input options that decode on the NVIDIA GPU (NVDEC). Frames come back to memory for the CPU filters;
    codecs the GPU cannot decode fall back to the CPU inside ffmpeg."""
    if not GPU_DECODE or ffmpeg in _HW_BROKEN or "cuda" not in ffmpeg_hwaccels(ffmpeg):
        return []
    return ["-hwaccel", "cuda"]


def _with_hw(args, ffmpeg, gpu=(True,)):
    """Insert the GPU-decoding options before each -i whose input should decode on the GPU (gpu: one flag per
    input, in order)."""
    hw = hw_input_args(ffmpeg)
    if not hw or not any(gpu):
        return args, False
    out, k = [], 0
    for a in args:
        if a == "-i":
            if k < len(gpu) and gpu[k]:
                out += hw
            k += 1
        out.append(a)
    return out, True


def run_decode(job, args, ffmpeg, timeout=None, low_priority=False, gpu=False):
    """job.run for an ffmpeg decode: on the GPU when gpu (heavy codec) and possible, again on the CPU if that
    fails."""
    hw_args, used = _with_hw(args, ffmpeg, (gpu,))
    rc, out, err = job.run(hw_args, timeout=timeout, low_priority=low_priority)
    if used and (rc != 0 or not out):
        msg = err.decode("utf-8", "replace")
        if any(k in msg.lower() for k in GPU_ERROR_WORDS):
            log.warning("GPU decoding failed – using the CPU from now on: %s", msg.strip()[-200:])
            _HW_BROKEN.add(ffmpeg)
        rc, out, err = job.run(args, timeout=timeout, low_priority=low_priority)
    return rc, out, err


# ------------------------------------------------------------------ which video track
# Everything that reads a file takes stream=: FFmpeg's index of the video track mpv is playing (Slot.video_index).
# None = the file's main video track, never its cover art ("V" is FFmpeg's word for video that isn't a picture).
def stream_map(stream):
    """Output options that make ffmpeg decode the chosen track (none: ffmpeg picks, cover art last)."""
    return [] if stream is None else ["-map", f"0:{int(stream)}"]


def stream_select(stream):
    """The track for ffprobe's -select_streams, or (after "0:") for a filter graph's input."""
    return "V:0" if stream is None else str(int(stream))


# ------------------------------------------------------------------ output read while the program runs
STALL_SECONDS = 120.0         # a comparison that gets no further for this long is stopped


class Stalled(RuntimeError):
    pass


def _drain(pipe, limit=20000):
    """Read a pipe to its end on a thread (a full pipe would block the program), keeping only the last part.
    Returns a function that gives the text once the pipe has closed."""
    kept = [b""]

    def read():
        for block in iter(lambda: pipe.read1(65536), b""):
            kept[0] = (kept[0] + block)[-limit:]
    t = threading.Thread(target=read, daemon=True)
    t.start()

    def text():
        t.join(5)
        return kept[0].decode("utf-8", "replace")
    return text


def _lines(job, p, idle=None):
    """The lines p writes, one by one, with job.check() in between; only a little is held at a time. Raises
    Stalled when nothing at all arrives for `idle` seconds."""
    q, stop = queue.Queue(maxsize=16), threading.Event()

    def hand_over(block):
        while not stop.is_set():
            try:
                return q.put(block, timeout=0.2)
            except queue.Full:
                pass

    def read():
        for block in iter(lambda: p.stdout.read1(65536), b""):
            hand_over(block)
            if stop.is_set():
                return
        hand_over(b"")
    threading.Thread(target=read, daemon=True).start()
    rest, last = b"", time.monotonic()
    try:
        while True:
            job.check()
            try:
                block = q.get(timeout=0.25)
            except queue.Empty:
                if idle and time.monotonic() - last > idle:
                    raise Stalled(TIMEOUT_TEXT) from None
                continue
            last = time.monotonic()
            if not block:
                break
            *whole, rest = (rest + block).split(b"\n")
            for line in whole:
                yield line.decode("utf-8", "replace").strip()
        if rest.strip():
            yield rest.decode("utf-8", "replace").strip()
    finally:
        stop.set()


def _end(job, p):
    """Make sure p is gone and no longer listed in its job."""
    try:
        if p.poll() is None:
            p.kill()
            p.wait(timeout=5)
    except Exception:  # noqa: BLE001
        log.debug("could not stop a helper program", exc_info=True)
    with job._lock:
        if p in job.procs:
            job.procs.remove(p)


# ------------------------------------------------------------------ packets (bit rate / key frames)
def packets(job, ffprobe, path, stream=None):
    """Per-packet presentation time, size (bytes) and key-frame flag of the video track. Read as ffprobe writes
    it: a long film has hundreds of thousands of packets."""
    job.report(0.0, "reading packet sizes")
    p = job.popen([ffprobe, "-v", "error", "-select_streams", stream_select(stream),
                   "-show_entries", "packet=pts_time,dts_time,size,flags:format=start_time",
                   "-of", "compact=p=0", path], low_priority=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    err = _drain(p.stderr)
    try:
        ts, sizes, keys, start = _packet_lines(_lines(job, p, idle=600))
        p.wait(timeout=30)
        job.check()
        if p.returncode != 0:
            raise RuntimeError(err()[:300])
    finally:
        _end(job, p)
    if not ts:
        return None
    t = np.array(ts, dtype=np.float64)
    order = np.argsort(t, kind="stable")
    # times on mpv's clock: it counts from the file's start time (which can be earlier than the first video
    # packet, e.g. when the audio starts first)
    base = start if start is not None and start <= t.min() + 1e-3 else t.min()
    t = t[order] - base
    return {"t": t, "size": np.array(sizes, dtype=np.int64)[order],
            "key": np.frombuffer(bytes(keys), dtype=np.uint8).astype(bool)[order]}


def _packet_lines(lines):
    ts, sizes, keys = array("d"), array("q"), bytearray()
    start = None
    for line in lines:
        d = dict(kv.split("=", 1) for kv in line.split("|") if "=" in kv)
        if "start_time" in d and "size" not in d:
            try:
                start = float(d["start_time"])
            except ValueError:
                pass
            continue
        t = d.get("pts_time")
        if t in (None, "N/A"):
            t = d.get("dts_time")
        try:
            at, size = float(t), int(d.get("size", 0))
        except (TypeError, ValueError):
            continue
        ts.append(at)
        sizes.append(size)
        keys.append("K" in d.get("flags", ""))
    return ts, sizes, keys, start


# ------------------------------------------------------------------ black bars
def _pgm(data):
    """A binary PGM picture (what ffmpeg writes to the pipe) as an (h, w) uint8 array, or None."""
    m = re.match(rb"P5\s+(\d+)\s+(\d+)\s+255\s", data)      # exactly one blank after the header: pixels follow,
    if not m:                                               # and a pixel can have the value of a blank
        return None
    w, h = int(m.group(1)), int(m.group(2))
    if w < 1 or h < 1 or len(data) - m.end() < w * h:
        return None
    return np.frombuffer(data, dtype=np.uint8, count=w * h, offset=m.end()).reshape(h, w)


def clip_bars(job, ffmpeg, path, rounds, thresh, exact=False, enough=8, stream=None):
    """Measure the black bars of a whole video. `rounds` is a list of lists of times (seconds into the file);
    one frame near each time is read and judged on its own, then the frames are combined
    (analysis.combine_bars). A further round is only read when the ones before gave fewer than `enough` bright
    frames. Normally the key frame before each time is read (quick, and any frame of that shot will do);
    exact=True reads the frame at the time itself – for short videos, whose few key frames would otherwise be
    read over and over. The same happens in a long video with very few key frames: when most reads of a round
    return a frame already seen, the round is read again at the exact times. A frame counts once however often
    it is read. Decodes on the CPU: one key frame per run is quicker there than starting the GPU decoder.
    Returns {"bars": (left, top, right, bottom) in coded pixels, or None when every frame was too dark to tell,
    "size": (w, h) of the frames read, "used": bright frames, "tried": frames read}."""
    from concurrent.futures import ThreadPoolExecutor

    from . import analysis

    def frame(t, at_time, timeout):
        args = [ffmpeg, "-hide_banner", "-nostats", "-v", "error", *([] if at_time else ["-noaccurate_seek"]),
                "-ss", f"{t:.3f}", "-i", path, *stream_map(stream), "-frames:v", "1", "-an", "-sn",
                "-vf", "format=gray", "-f", "image2pipe", "-c:v", "pgm", "-"]
        rc, out, _err = job.run(args, timeout=timeout, low_priority=True)
        y = _pgm(out) if rc == 0 else None
        if y is None:
            return None
        # judged here, on the worker thread: only its size, a fingerprint and four numbers are kept per frame
        return ((y.shape[1], y.shape[0]), hash(y[::8, ::8].tobytes()),
                analysis.bar_sizes(y.astype(np.float32), thresh))

    per_frame, seen, size, tried = [], set(), None, 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        for times in rounds:
            job.check()
            job.report(tried / max(1, sum(len(r) for r in rounds)), "measuring black bars")
            got = [g for g in pool.map(lambda t: frame(t, exact, 120), times) if g]
            if not exact and len(got) >= 4 and len({g[1] for g in got}) * 2 < len(got):
                exact = True                # slower per frame, so with less patience for each
                got = [g for g in pool.map(lambda t: frame(t, True, 30), times) if g]
            tried += len(times)
            for dims, mark, bars in got:
                if (size and dims != size) or mark in seen:
                    continue                # a changed size, or a frame that was read before
                size = dims
                seen.add(mark)
                per_frame.append(bars)
            if sum(s is not None for s in per_frame) >= enough:
                break
    if size is None:
        raise RuntimeError("no frame could be read")
    bars, used = analysis.combine_bars(per_frame)
    return {"bars": bars, "size": size, "used": used, "tried": tried}


# ------------------------------------------------------------------ reading from one moment on
LATE_SEEK = (".ts", ".m2ts", ".mts", ".m2t", ".mpg", ".mpeg", ".vob", ".mod", ".tod")
LATE_SEEK_BACK = 12.0     # seconds; longer than the distance between key frames in practice (x264's own limit: 10)


def _read_from(path, t):
    """(seconds to seek to, filters to put first, seconds read on top) to read a file from time t on. Files without
    an index (TV recordings, camcorders) only open at the key frame after the place asked for, up to seconds late:
    those are opened well before it, and what comes before t is dropped."""
    if not str(path or "").lower().endswith(LATE_SEEK) or t <= 0:
        return max(0.0, t), [], 0.0
    lead = min(LATE_SEEK_BACK, t)
    return t - lead, [f"trim=start={lead:.4f}", f"setpts=PTS-{lead:.4f}/TB"], lead


# ------------------------------------------------------------------ alignment fingerprints
def thumbnails(job, ffmpeg, path, start, dur, fps, crop=None, w=32, h=18, gpu=False, stream=None):
    """Tiny greyscale frames (N, h, w) float32 at a fixed rate – a fingerprint for finding time offsets."""
    start, vf, more = _read_from(path, start)
    if crop:
        vf.append("crop={2}:{3}:{0}:{1}:exact=1".format(*crop))
    vf += [f"fps={fps:.6f}", f"scale={w}:{h}:flags=area", "format=gray"]
    args = [ffmpeg, "-hide_banner", "-nostats", "-v", "error"]
    if start > 0:
        args += ["-ss", f"{start:.3f}"]
    args += ["-t", f"{dur + more:.3f}", "-i", path, *stream_map(stream), "-an", "-sn", "-vf", ",".join(vf),
             "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    rc, out, err = run_decode(job, args, ffmpeg, timeout=900, gpu=gpu)
    if rc != 0:
        raise RuntimeError(err.decode("utf-8", "replace")[:300])
    n = len(out) // (w * h)
    return np.frombuffer(out[:n * w * h], dtype=np.uint8).reshape(n, h, w).astype(np.float32)


def gray_frame(job, ffmpeg, path, t, fps, crop=None, size=None, gpu=False, stream=None):
    """Decode exactly the frame mpv shows at time t (the last frame starting at or before t) as float32 luma.
    crop is in coded pixels, size = (w, h) to scale the picture area to."""
    fps = fps or 25.0
    n = math.floor(t * fps + 1e-6)
    seek, vf, _more = _read_from(path, (n - 0.25) / fps)
    if crop:
        vf.append("crop={2}:{3}:{0}:{1}:exact=1".format(*crop))
    if size:
        vf.append(f"scale={int(size[0])}:{int(size[1])}:flags=bicubic")
    vf.append("format=gray16le")
    args = [ffmpeg, "-hide_banner", "-nostats", "-v", "error", "-ss", f"{seek:.4f}", "-i", path,
            *stream_map(stream), "-frames:v", "1", "-an", "-sn", "-vf", ",".join(vf), "-f", "rawvideo", "-"]
    rc, out, err = run_decode(job, args, ffmpeg, timeout=180, gpu=gpu)
    if rc != 0 or not out:
        raise RuntimeError(err.decode("utf-8", "replace")[:300] or "no frame decoded")
    w, h = size
    a = np.frombuffer(out[:w * h * 2], dtype=np.uint16)
    if a.size < w * h:
        raise RuntimeError("short frame")
    return a.reshape(h, w).astype(np.float32) / 257.0


# ------------------------------------------------------------------ HDR: real signal values of one frame
def pq_to_nits(e):
    m1, m2 = 2610 / 16384, 2523 / 4096 * 128
    c1, c2, c3 = 3424 / 4096, 2413 / 4096 * 32, 2392 / 4096 * 32
    ep = np.power(np.clip(e, 0, 1), 1 / m2)
    return 10000.0 * np.power(np.maximum(ep - c1, 0) / (c2 - c3 * ep), 1 / m1)


def hlg_to_nits(rgb, peak=1000.0):
    a, b, c = 0.17883277, 0.28466892, 0.55991073
    e = np.clip(rgb, 0, 1)
    lin = np.where(e <= 0.5, e * e / 3.0, (np.exp((e - c) / a) + b) / 12.0)
    ys = 0.2627 * lin[..., 0] + 0.6780 * lin[..., 1] + 0.0593 * lin[..., 2]
    gamma = 1.2
    return peak * np.power(np.maximum(ys, 1e-12), gamma - 1)[..., None] * lin


def grab_hdr_frame(job, ffmpeg, path, t, fps, transfer, matrix="bt2020", gpu=False, full_range=False, stream=None):
    """Decode the frame shown at time t: raw planar 16-bit RGB at the coded size (see decode_hdr_planes).
    full_range: the file stores levels 0-100 % instead of video levels (VideoInfo.full_range)."""
    seek, first, _more = _read_from(path, t - 0.25 / (fps or 25.0))
    vf = ",".join([*first, f"scale=in_range={'pc' if full_range else 'tv'}:out_range=pc:in_color_matrix={matrix}",
                   "format=gbrp16le"])
    rc, out, err = run_decode(job, [ffmpeg, "-hide_banner", "-nostats", "-v", "error", "-ss", f"{seek:.4f}",
                                    "-i", path, *stream_map(stream), "-frames:v", "1", "-an", "-sn", "-vf", vf,
                                    "-f", "rawvideo", "-"],
                              ffmpeg, timeout=120, gpu=gpu)
    if rc != 0 or not out:
        raise RuntimeError(err.decode("utf-8", "replace")[:300])
    return out          # planar G, B, R planes of uint16 at the coded size – see decode_hdr_planes


def decode_hdr_planes(raw, w, h, transfer):
    n = w * h
    if len(raw) < n * 6:
        return None
    a = np.frombuffer(raw[:n * 6], dtype=np.uint16).reshape(3, h, w).astype(np.float32) / 65535.0
    rgb = np.stack([a[2], a[0], a[1]], axis=-1)          # gbrp -> rgb
    nits = hlg_to_nits(rgb) if transfer == "hlg" else pq_to_nits(rgb)
    # keep only what the read-out shows – luminance and the brightest channel – at half precision:
    # ~33 MB per 4K frame instead of ~100 MB
    lum = 0.2627 * nits[..., 0] + 0.6780 * nits[..., 1] + 0.0593 * nits[..., 2]
    return np.stack([lum, nits.max(axis=-1)], axis=-1).astype(np.float16)


# ------------------------------------------------------------------ whole-clip quality (VMAF / PSNR / SSIM)
def _chain(crop=None, scale=None, timing=(), pix="yuv420p", shift_crop=None):
    f = list(timing)
    if crop:
        f.append("crop={2}:{3}:{0}:{1}:exact=1".format(*crop))
    if scale:
        f.append(f"scale={scale[0]}:{scale[1]}:flags=bicubic")
    if shift_crop:
        f.append("crop={2}:{3}:{0}:{1}:exact=1".format(*shift_crop))
    f.append(f"format={pix}")
    f.append("setsar=1")
    return ",".join(f)


VMAF_MODEL_ARGS = {
    # quoted, with "\:" – the filter-graph parser drops the quotes, the option parser turns "\:" into ":"
    # (checked with ffmpeg: '...\:...' -> "...:..."; an unquoted single "\:" would split the option)
    "standard": r"'version=vmaf_v0.6.1\:name=vmaf'",
    "4k": r"'version=vmaf_4k_v0.6.1\:name=vmaf'",
    "phone": r"'version=vmaf_v0.6.1\:name=vmaf\:enable_transform=true'",
}


def _on_grid(src, grid):
    """How one input is put on the comparison's constant rate: (seek seconds, filters).
    Frame n of the result is the one shown n / grid seconds after src's start - the last one that began by then,
    as a player does - so variable and different frame rates pair up at their real times.
    The frames come from the key frame before the seek on (-noaccurate_seek), with negative times: the rate filter
    needs the one that was already on screen at the start, however long ago it began, and drops the rest.
    The seek lands a quarter of a frame early and the times are then set half of that early, so times rounded by
    the container (Matroska: whole milliseconds) never push a frame into its neighbour's place."""
    quarter = 0.25 / max(grid, src.get("fps") or grid)
    start = max(0.0, src.get("start") or 0.0)
    late = str(src.get("path") or "").lower().endswith(LATE_SEEK)      # no index: a seek there lands on the key
    seek = max(0.0, start - quarter - (LATE_SEEK_BACK if late else 0.0))   # frame after it, so aim well before
    lead = start - seek
    timing = [f"setpts=PTS-{lead + quarter / 2:.6f}/TB", f"fps={grid:.6f}:start_time=0:round=up"]
    if src.get("dur"):                        # (the rate filter may repeat the last frame once at the end)
        timing.append(f"trim=end_frame={max(1, round(src['dur'] * grid))}")
    return seek, timing


def build_quality_command(ffmpeg, ref, test, use_vmaf, subsample=1, threads=None, model="standard"):
    """ref/test: dicts with path, start, crop (coded px), size (w, h after crop), fps, deep (bool), shift (dx, dy),
    stream (see stream_map) plus 'dur' (seconds or None). Both are compared at one constant rate, ref's fps: result
    frame n is the moment n / fps after the start, whatever the files' own frame times are.
    Returns (args, outputs) – outputs names the log files written into cwd."""
    pix = "yuv420p10le" if (ref.get("deep") or test.get("deep")) else "yuv420p"
    W, H = ref["size"]
    # test content is displaced by (dx, dy) ref pixels: test(x, y) == ref(x - dx, y - dy)
    dx, dy = test.get("shift", (0, 0))
    dx, dy = int(round(dx)), int(round(dy))
    ow, oh = W - abs(dx), H - abs(dy)
    ref_shift = (max(0, -dx), max(0, -dy), ow, oh) if (dx or dy) else None
    test_shift = (max(0, dx), max(0, dy), ow, oh) if (dx or dy) else None
    t_scale = (W, H) if tuple(test["size"]) != (W, H) else None
    grid = ref.get("fps") or test.get("fps") or 25.0
    t_seek, t_time = _on_grid(test, grid)
    r_seek, r_time = _on_grid(ref, grid)
    test_chain = _chain(test.get("crop"), t_scale, t_time, pix, test_shift)
    ref_chain = _chain(ref.get("crop"), None, r_time, pix, ref_shift)
    t_in, r_in = (f"[{k}:{stream_select(d.get('stream'))}]" for k, d in ((0, test), (1, ref)))
    threads = threads or max(1, (os.cpu_count() or 4))
    if use_vmaf:
        metric = (f"[dist][ref]libvmaf=log_fmt=json:log_path=vmaf.json:n_threads={threads}"
                  f":model={VMAF_MODEL_ARGS.get(model, VMAF_MODEL_ARGS['standard'])}"
                  f":n_subsample={max(1, int(subsample))}:feature='name=psnr|name=float_ssim':shortest=1")
        graph = f"{t_in}{test_chain}[dist];{r_in}{ref_chain}[ref];{metric}"
        outputs = ["vmaf.json"]
    else:
        graph = (f"{t_in}{test_chain},split[d1][d2];{r_in}{ref_chain},split[r1][r2];"
                 f"[d1][r1]psnr=stats_file=psnr.log:shortest=1[o1];[d2][r2]ssim=stats_file=ssim.log:shortest=1[o2]")
        outputs = ["psnr.log", "ssim.log"]
    args = [ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-v", "error", "-progress", "pipe:1"]
    for src, seek in ((test, t_seek), (ref, r_seek)):
        if seek > 0:
            args += ["-noaccurate_seek", "-ss", f"{seek:.6f}"]
        args += ["-i", os.path.abspath(src["path"])]
    args += ["-filter_complex", graph]
    if not use_vmaf:
        args += ["-map", "[o1]", "-map", "[o2]"]
    args += ["-an", "-sn", "-f", "null", "-"]
    return args, outputs


NO_OVERLAP_TEXT = "No frames could be compared – the two videos do not overlap at these offsets."


def parse_vmaf_json(text):
    try:
        d = json.loads(text)          # libvmaf writes a bare "nan" (not JSON) when no frames were compared
    except ValueError as e:
        log.warning("VMAF output could not be read: %s", e)
        raise AnalysisError(NO_OVERLAP_TEXT, text[-1200:]) from None
    frames = d.get("frames") or []
    n, vmaf, psnr, ssim = [], [], [], []
    for fr in frames:
        m = fr.get("metrics") or {}
        n.append(int(fr.get("frameNum", len(n))))
        vmaf.append(float(m.get("vmaf", "nan")))
        psnr.append(float(m.get("psnr_y", m.get("psnr", "nan"))))
        ssim.append(float(m.get("float_ssim", m.get("ssim", "nan"))))
    return {"n": np.asarray(n), "vmaf": np.asarray(vmaf), "psnr": np.asarray(psnr), "ssim": np.asarray(ssim)}


def parse_psnr_ssim(psnr_text, ssim_text):
    pn, pv = [], []
    for line in psnr_text.splitlines():
        d = dict(kv.split(":", 1) for kv in line.split() if ":" in kv)
        try:
            pn.append(int(d["n"]) - 1)
            v = d.get("psnr_y", d.get("psnr_avg", "nan"))
            pv.append(99.0 if v == "inf" else min(float(v), 98.99))     # 99 = identical, and nothing else is
        except (KeyError, ValueError):
            continue
    sv = {}
    for line in ssim_text.splitlines():
        m = re.match(r"n:(\d+)\s+Y:(-?[\d.]+)", line.strip())
        if m:
            sv[int(m.group(1)) - 1] = float(m.group(2))
    n = np.asarray(pn)
    return {"n": n, "vmaf": np.full(len(n), np.nan), "psnr": np.asarray(pv),
            "ssim": np.asarray([sv.get(int(k), np.nan) for k in n])}


def _is_deep(job, ffmpeg, src):
    """More than 8 bits per value? Taken from `deep` when that is True, otherwise read from the file: the window
    may not know yet (its file details arrive a moment after a video opens)."""
    if src.get("deep"):
        return True
    beside = os.path.join(os.path.dirname(ffmpeg), os.path.basename(ffmpeg).lower().replace("ffmpeg", "ffprobe"))
    probe = beside if os.path.isfile(beside) else find_ffprobe()
    if not probe:
        return False
    try:
        _rc, out, _err = job.run([probe, "-v", "error", "-select_streams", stream_select(src.get("stream")),
                                  "-show_entries", "stream=pix_fmt", "-of", "csv=p=0", src["path"]], timeout=30)
    except OSError:
        return False
    words = out.decode("utf-8", "replace").split()
    return bool(words) and (parse_pix_fmt(words[0].strip(","))[0] or 8) > 8


def clip_quality(job, ffmpeg, ref, test, use_vmaf, subsample=1, expected_frames=None, model="standard"):
    """Run the comparison; returns dict(n, vmaf, psnr, ssim) per analysed frame (n = frame index from the start,
    so the frame is the moment n / ref's fps after it)."""
    ref, test = (dict(d, deep=_is_deep(job, ffmpeg, d)) for d in (ref, test))
    args, outputs = build_quality_command(ffmpeg, ref, test, use_vmaf, subsample, model=model)
    hw_args, used = _with_hw(args, ffmpeg, (bool(test.get("gpu")), bool(ref.get("gpu"))))   # inputs: test, ref
    try:
        return _clip_quality_run(job, hw_args, outputs, use_vmaf, expected_frames)
    except Cancelled:
        raise
    except Exception as e:  # noqa: BLE001
        text = (getattr(e, "details", "") or str(e)).lower()
        if not used or not any(k in text for k in GPU_ERROR_WORDS):
            raise                     # not caused by the GPU: running it again on the CPU would not help
        log.warning("analysis with GPU decoding failed (%s) – again on the CPU", text[-200:])
        _HW_BROKEN.add(ffmpeg)
        return _clip_quality_run(job, args, outputs, use_vmaf, expected_frames)


def _clip_quality_run(job, args, outputs, use_vmaf, expected_frames):
    tmp = tempfile.mkdtemp(prefix="vc_quality_")
    log.info("quality: %s", " ".join(args))
    p = None
    try:
        p = job.popen(args, low_priority=True, cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        errors = _drain(p.stderr)
        t0 = moved = time.monotonic()
        last = None
        for line in _lines(job, p, idle=STALL_SECONDS):
            if line.startswith("frame="):
                try:
                    fr = int(line.split("=", 1)[1])
                except ValueError:
                    continue
                if fr != last:
                    last, moved = fr, time.monotonic()
                elif time.monotonic() - moved > STALL_SECONDS:      # it still talks, but gets no further
                    raise Stalled(TIMEOUT_TEXT)
                if not expected_frames:
                    continue
                frac = min(0.999, fr / expected_frames)
                el = time.monotonic() - t0
                eta = el / frac * (1 - frac) if frac > 0.02 else None
                job.report(frac, f"frame {fr} / {expected_frames}" + (f" · ~{eta:.0f} s left" if eta else ""))
        try:
            p.wait(timeout=STALL_SECONDS)
        except subprocess.TimeoutExpired:
            raise Stalled(TIMEOUT_TEXT) from None
        job.check()
        err = errors()
        if p.returncode != 0:
            details = err.strip()[-1200:] or f"ffmpeg exited with {p.returncode}"
            log.error("quality comparison failed (exit code %s):\n%s", p.returncode, details)
            raise AnalysisError("The comparison could not be run on these files. Check that both play, then "
                                "try again.", details)
        if use_vmaf:
            with open(os.path.join(tmp, outputs[0]), "r", encoding="utf-8") as f:
                return parse_vmaf_json(f.read())
        texts = []
        for o in outputs:
            with open(os.path.join(tmp, o), "r", encoding="utf-8", errors="replace") as f:
                texts.append(f.read())
        return parse_psnr_ssim(*texts)
    except Stalled:
        log.error("quality comparison stopped: no progress for %.0f s", STALL_SECONDS)
        raise AnalysisError("The comparison got stuck and was stopped. Check that both videos play, then try again.",
                            TIMEOUT_TEXT) from None
    finally:
        if p is not None and p.poll() is None:      # cancelled mid-run: ffmpeg still holds the log files open
            try:
                p.kill()
                p.wait(timeout=5)
            except Exception:  # noqa: BLE001
                log.debug("could not stop ffmpeg before cleaning up", exc_info=True)
        shutil.rmtree(tmp, ignore_errors=True)


def summarize(values):
    v = np.asarray(values, dtype=np.float64)
    v = v[np.isfinite(v)]
    if not len(v):
        return None
    k = max(1, int(math.ceil(len(v) * 0.01)))
    return {"mean": float(v.mean()), "min": float(v.min()), "low1": float(np.sort(v)[:k].mean()),
            "harm": float(len(v) / np.sum(1.0 / np.maximum(v + 1.0, 1e-6)) - 1.0)}


# ------------------------------------------------------------------ quality metering: robust frame sampling
_DECODER_TAGS = ("[h264", "[hevc", "[av1", "[libdav1d", "[vp9", "[vp8", "[mpeg2video", "[mpeg4", "[prores",
                 "[dnxhd", "[mjpeg", "[vc1", "[h263")
_DAMAGE_WORDS = ("error while decoding", "concealing", "corrupt", "invalid nal", "missing picture", "decode_slice",
                 "co located pocs", "cabac decode", "illegal", "damaged")


def _damage(msg):
    """Only decoder complaints mean the picture is damaged; container messages while seeking in an unfinished
    download are usually harmless."""
    for line in msg.splitlines():
        low = line.lower()
        if any(k in low for k in ("hwaccel", "cuda", "nvdec", "cuvid", "failed setup", "hw_frames", "hardware")):
            continue                       # GPU-decoding notices (e.g. the CPU fallback), not picture damage
        if line.lstrip().startswith(_DECODER_TAGS) or any(w in low for w in _DAMAGE_WORDS):
            return line.strip()[:120]
    return None


def sample_luma(job, ffmpeg, path, t, fps, crop, size, nframes=2, gpu=False, shape=None, later=0, stream=None):
    """Decode nframes consecutive frames starting at t as float32 luma (0..255) at native size (size = the
    stored picture after the crop). later: also the frame that many frames after the first, as the last one.
    shape = (w, h) the picture is shown at when its pixels are not square (HDV, DVD): the frames are then
    stretched to it the way the player does. stream: FFmpeg's index of the video track (None: its own choice).
    Returns (frames, problem) – problem is a short text when the data there looks damaged / missing."""
    fps = fps or 25.0
    seek, vf, _more = _read_from(path, t - 0.25 / fps)
    w, h = int(size[0]), int(size[1])
    if later >= nframes:
        vf.append(f"select='lt(n,{nframes})+eq(n,{later})'")
        nframes += 1
    if crop:
        vf.append("crop={2}:{3}:{0}:{1}:exact=1".format(*crop))
    if shape and (int(shape[0]), int(shape[1])) != (w, h):
        w, h = int(shape[0]), int(shape[1])
        vf.append(f"scale={w}:{h}:flags=bicubic")
    vf.append("format=gray16le")
    # passthrough: every stored frame once, none repeated or dropped to fit a frame rate
    args = [ffmpeg, "-hide_banner", "-nostats", "-v", "error", "-ss", f"{seek:.4f}", "-i", path,
            *(["-map", f"0:{stream}"] if stream is not None else []), "-fps_mode", "passthrough",
            "-frames:v", str(nframes), "-an", "-sn", "-vf", ",".join(vf), "-f", "rawvideo", "-"]
    rc, out, err = run_decode(job, args, ffmpeg, timeout=240, low_priority=True, gpu=gpu)
    msg = err.decode("utf-8", "replace").strip()
    one = w * h * 2
    n = len(out) // one
    if rc != 0 or n < 1:
        return [], (msg.splitlines()[-1][:120] if msg else "no frame could be decoded here")
    if len(out) % one:                             # another picture size than expected: the frames would be scrambled
        return [], "the picture has an unexpected size here"
    a = np.frombuffer(out[:n * one], dtype=np.uint16).reshape(n, h, w)
    frames = [f.astype(np.float32) / 257.0 for f in a]
    dmg = _damage(msg) if msg else None
    if dmg:
        return frames, dmg
    if n < nframes:
        return frames, "the data ends here"
    return frames, None


def usable_spans(pk, min_gap=0.4):
    """From packet times: [(start, end)] of the parts of a file that really contain video data
    (an unfinished download stops early or has holes)."""
    if pk is None or len(pk["t"]) < 2:
        return None
    t = pk["t"]
    dt = float(np.median(np.diff(t))) if len(t) > 2 else 0.04
    gap = max(min_gap, dt * 8)
    spans, s0 = [], float(t[0])
    d = np.diff(t)
    for i in np.nonzero(d > gap)[0]:
        spans.append((s0, float(t[i]) + dt))
        s0 = float(t[i + 1])
    spans.append((s0, float(t[-1]) + dt))
    return spans
