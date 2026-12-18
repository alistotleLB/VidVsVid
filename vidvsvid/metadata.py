"""Video metadata: ffprobe (preferred, richest) with a libmpv-property fallback."""
import json
import logging
import os
import re
import subprocess
from dataclasses import dataclass, field

from .util import fmt_bitrate, fmt_duration, fmt_fps, fmt_size, no_window_flags

log = logging.getLogger(__name__)

# rows that legitimately differ between files and should not be flagged as "differences"
NEUTRAL_LABELS = {"File name", "Folder", "File size", "Created", "Encoder / writing app", "Title"}


@dataclass
class VideoInfo:
    path: str
    sections: list = field(default_factory=list)   # [(title, [(label, value), ...])]
    summary: str = ""
    fps: float = 0.0
    duration: float = 0.0
    width: int = 0
    height: int = 0
    source: str = "mpv"                              # "ffprobe" or "mpv"
    transfer: str = ""                               # "pq" / "hlg" for HDR signals, else ""
    matrix: str = "bt709"                            # for ffmpeg's in_color_matrix
    deep: bool = False                               # > 8 bit
    codec_id: str = ""                               # ffmpeg / mpv codec name, e.g. "h264", "hevc", "av1"
    hdr: bool = False                                # an HDR picture of any kind (also Dolby Vision profile 5,
                                                     # whose transfer stays "": see build_from_ffprobe)
    full_range: bool = False                         # levels stored 0-255 ("pc"), not the usual 16-235


# ------------------------------------------------------------------ helpers
def _frac(s):
    try:
        if s is None:
            return None
        if isinstance(s, (int, float)):
            return float(s)
        if "/" in str(s):
            a, b = str(s).split("/", 1)
            b = float(b)
            return float(a) / b if b else None
        return float(s)
    except (ValueError, TypeError):
        return None


def parse_pix_fmt(pf):
    """Return (bit_depth, chroma_text, is_rgb) from an ffmpeg/mpv pixel-format name."""
    p = (pf or "").lower()
    if not p:
        return None, None, False
    p = re.sub(r"(le|be)$", "", p)
    specials = {
        "nv12": (8, "4:2:0"), "nv21": (8, "4:2:0"), "p010": (10, "4:2:0"), "p016": (16, "4:2:0"),
        "p210": (10, "4:2:2"), "p216": (16, "4:2:2"), "p410": (10, "4:4:4"), "p416": (16, "4:4:4"),
        "nv16": (8, "4:2:2"), "nv24": (8, "4:4:4"), "yuyv422": (8, "4:2:2"), "uyvy422": (8, "4:2:2"),
        "yvyu422": (8, "4:2:2"), "y210": (10, "4:2:2"), "y212": (12, "4:2:2"), "xv30": (10, "4:4:4"),
        "v210": (10, "4:2:2"),
    }
    if p in specials:
        d, c = specials[p]
        return d, c, False
    m = re.match(r"yuva?j?(\d{3})p(\d+)?$", p)
    if m:
        chroma = {"420": "4:2:0", "422": "4:2:2", "444": "4:4:4", "440": "4:4:0",
                  "411": "4:1:1", "410": "4:1:0"}.get(m.group(1), m.group(1))
        return int(m.group(2) or 8), chroma, False
    m = re.match(r"gbrap?(\d+)?$|gbrp(\d+)?$", p)
    if m:
        d = int([g for g in m.groups() if g][0]) if any(m.groups()) else 8
        return d, "4:4:4 (RGB)", True
    if re.match(r"(rgb|bgr)a?(\d+)?$", p) or p in ("argb", "abgr", "0rgb", "rgb0", "bgr0", "0bgr"):
        # the number is bits per pixel (rgb24, rgb48, rgba64, rgb32 = 8-bit with a spare byte) or bits per
        # channel written out (rgb565, rgb555)
        m2 = re.search(r"(\d+)$", p)
        n = int(m2.group(1)) if m2 else 0
        if n >= 100:
            d = max(int(c) for c in str(n))
        elif n in (8, 4):                      # rgb8 = 3:3:2, rgb4 = 1:2:1 bits
            d = 3 if n == 8 else 2
        elif n >= 24:
            d = n // (4 if "a" in p or n == 32 else 3)
        else:
            d = 8 if not n else max(1, n // 3)
        return d, "4:4:4 (RGB)", True
    m = re.match(r"gray(\d+)?", p)
    if m:
        return int(m.group(1) or 8), "Mono", False
    return None, None, False


RANGE_NAMES = {"tv": "Limited (16–235)", "limited": "Limited (16–235)", "mpeg": "Limited (16–235)",
               "pc": "Full (0–255)", "full": "Full (0–255)", "jpeg": "Full (0–255)"}
FULL_RANGE = ("pc", "full", "jpeg")
MATRIX_NAMES = {"bt709": "BT.709", "bt.709": "BT.709", "bt470bg": "BT.601 (625)", "smpte170m": "BT.601 (525)",
                "bt.601": "BT.601", "bt2020nc": "BT.2020 (non-const.)", "bt2020c": "BT.2020 (const.)",
                "bt.2020-ncl": "BT.2020 (non-const.)", "bt.2020-cl": "BT.2020 (const.)", "rgb": "RGB / identity",
                "gbr": "RGB / identity", "smpte240m": "SMPTE 240M", "fcc": "FCC", "ycgco": "YCgCo",
                "dolbyvision": "Dolby Vision", "bt2100": "BT.2100 ICtCp"}
PRIM_NAMES = {"bt709": "BT.709", "bt.709": "BT.709", "bt470bg": "BT.601 (625)", "smpte170m": "BT.601 (525)",
              "bt.601-625": "BT.601 (625)", "bt.601-525": "BT.601 (525)", "bt2020": "BT.2020",
              "bt.2020": "BT.2020", "smpte432": "DCI-P3 D65", "display-p3": "Display P3", "p3-d65": "Display P3",
              "smpte431": "DCI-P3", "dci-p3": "DCI-P3", "film": "Generic film", "bt470m": "BT.470 M",
              "aces": "ACES", "s-gamut": "S-Gamut", "s-gamut3": "S-Gamut3", "s-gamut3-cine": "S-Gamut3.Cine"}
TRC_NAMES = {"bt709": "BT.709", "bt.1886": "BT.709 / BT.1886", "smpte170m": "BT.601", "iec61966-2-1": "sRGB",
             "srgb": "sRGB", "smpte2084": "PQ (SMPTE ST 2084)", "pq": "PQ (SMPTE ST 2084)",
             "arib-std-b67": "HLG (ARIB STD-B67)", "hlg": "HLG (ARIB STD-B67)", "bt2020-10": "BT.2020 10-bit",
             "bt2020-12": "BT.2020 12-bit", "linear": "Linear", "gamma22": "Gamma 2.2", "gamma28": "Gamma 2.8",
             "smpte428": "SMPTE 428 (DCI)", "log100": "Log 100:1", "log316": "Log 316:1", "slog3": "S-Log3",
             "s-log3": "S-Log3", "slog2": "S-Log2", "s-log2": "S-Log2", "v-log": "V-Log"}


def ffmpeg_matrix(name):
    """FFmpeg's in_color_matrix name for a matrix as ffprobe ("bt470bg", "bt2020nc") or mpv ("bt.601",
    "bt.2020-ncl") writes it; BT.709 when unknown."""
    m = (name or "").lower()
    if "2020" in m:
        return "bt2020"
    if "601" in m or m in ("bt470bg", "smpte170m"):
        return "bt601"
    return "bt709"


def _name(table, v):
    if v in (None, "", "unknown", "unspecified", "reserved"):
        return "Unspecified"
    return table.get(str(v).lower(), str(v))


CODEC_NAMES = {"h264": "H.264 / AVC", "hevc": "H.265 / HEVC", "av1": "AV1", "vp9": "VP9", "vp8": "VP8",
               "prores": "Apple ProRes", "dnxhd": "Avid DNxHD / DNxHR", "mpeg4": "MPEG-4 Part 2",
               "mpeg2video": "MPEG-2", "mjpeg": "Motion JPEG", "cfhd": "GoPro CineForm", "vc1": "VC-1",
               "wmv3": "WMV 9", "rawvideo": "Uncompressed", "ffv1": "FFV1", "hap": "HAP", "png": "PNG",
               "aac": "AAC", "ac3": "AC-3 (Dolby Digital)", "eac3": "E-AC-3 (Dolby Digital+)",
               "dts": "DTS", "truehd": "Dolby TrueHD", "mp3": "MP3", "opus": "Opus", "vorbis": "Vorbis",
               "flac": "FLAC", "alac": "Apple Lossless", "mp2": "MP2", "pcm_s16le": "PCM 16-bit",
               "pcm_s24le": "PCM 24-bit", "pcm_s32le": "PCM 32-bit", "pcm_f32le": "PCM 32-bit float",
               "pcm_s16be": "PCM 16-bit (BE)", "pcm_s24be": "PCM 24-bit (BE)", "pcm_u8": "PCM 8-bit"}
CONTAINER_NAMES = {"mov": "MP4 / QuickTime", "matroska": "Matroska / WebM", "avi": "AVI", "mpegts": "MPEG-TS",
                   "mxf": "MXF", "flv": "FLV", "mpeg": "MPEG-PS", "gif": "GIF", "asf": "ASF / WMV",
                   "ogg": "Ogg", "wav": "WAV", "mp3": "MP3", "image2": "Image sequence"}


def _codec(name):
    return CODEC_NAMES.get((name or "").lower(), (name or "—").upper())


def _sample_depth(st):
    for k in ("bits_per_raw_sample", "bits_per_sample"):
        try:
            v = int(st.get(k) or 0)
            if v:
                return v
        except (ValueError, TypeError):
            pass
    fmt = (st.get("sample_fmt") or "").lower()
    if fmt.startswith("flt") or fmt.startswith("dbl"):
        return 32 if fmt.startswith("flt") else 64
    m = re.match(r"[us](\d+)", fmt)
    return int(m.group(1)) if m else None


# ------------------------------------------------------------------ ffprobe
def _video_stream(probe, stream=None):
    """The video track with FFmpeg's index `stream`, else the first one; cover art never counts. None: no video."""
    vids = [s for s in (probe or {}).get("streams", [])
            if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
    return next((s for s in vids if stream is not None and s.get("index") == stream), vids[0] if vids else None)


def _scan_type(vs, f0):
    """FFmpeg's field orders name the field stored first, then the one SHOWN first (AV_FIELD_TB: top coded first,
    bottom displayed first). When the file does not say, its first decoded frame does."""
    order = vs.get("field_order")
    first = {"tt": "top", "bb": "bottom", "tb": "bottom", "bt": "top"}.get(order)
    if order == "progressive" or (vs.get("codec_name") or "").lower() in ("av1", "vp8", "vp9"):   # never interlaced
        return "Progressive"
    if first is None and order not in (None, "", "unknown"):
        return order
    if first is None and f0.get("interlaced_frame") is not None:
        if not int(f0["interlaced_frame"]):
            return "Progressive"
        first = "top" if int(f0.get("top_field_first") or 0) else "bottom"
    return f"Interlaced ({first} first)" if first else "Unspecified"


def run_ffprobe(ffprobe, path, stream=None):
    """Return (probe_json, first_frame_json) – either may be None. The frame is the chosen video track's."""
    flags = no_window_flags()

    def run(args, timeout):
        try:
            out = subprocess.run([ffprobe, "-v", "error", "-print_format", "json"] + args + [path],
                                 capture_output=True, timeout=timeout, creationflags=flags)
            if out.returncode != 0:
                log.warning("ffprobe failed: %s", out.stderr.decode("utf-8", "replace")[:300])
                return None
            return json.loads(out.stdout.decode("utf-8", "replace") or "{}")
        except Exception as e:  # noqa: BLE001
            log.warning("ffprobe error: %s", e)
            return None

    probe = run(["-show_format", "-show_streams"], 30)
    vs = _video_stream(probe, stream) or {}
    frame = run(["-select_streams", str(vs.get("index", "V:0")), "-read_intervals", "%+#1", "-show_frames"], 40)
    return probe, frame


def _mastering_text(md):
    try:
        rx, ry = _frac(md.get("red_x")), _frac(md.get("red_y"))
        gx, gy = _frac(md.get("green_x")), _frac(md.get("green_y"))
        mx, mn = _frac(md.get("max_luminance")), _frac(md.get("min_luminance"))
        gamut = "custom primaries"
        if rx is not None and gx is not None:
            if rx > 0.69:
                gamut = "BT.2020"
            elif rx > 0.66:
                gamut = "P3-D65"
            elif rx > 0.62:
                gamut = "BT.709"
        parts = [gamut]
        if mx is not None and mn is not None:
            parts.append(f"{mn:g}–{mx:g} nits")
        return " · ".join(parts)
    except Exception:  # noqa: BLE001
        return "present"


def _hdr_from_ffprobe(vs, side):
    """Return (format label, details dict)."""
    trc = (vs.get("color_transfer") or "").lower()
    types = [s.get("side_data_type", "") for s in side]
    dovi = next((s for s in side if "DOVI" in s.get("side_data_type", "")), None)
    hdr10p = any("HDR10+" in t or "2094-40" in t for t in types)
    md = next((s for s in side if s.get("side_data_type", "").startswith("Mastering display")), None)
    cll = next((s for s in side if s.get("side_data_type", "").startswith("Content light")), None)
    details = {}
    if md:
        details["Mastering display"] = _mastering_text(md)
    if cll:
        details["MaxCLL / MaxFALL"] = f"{cll.get('max_content', '?')} / {cll.get('max_average', '?')} nits"
    if dovi:
        prof = dovi.get("dv_profile")
        compat = dovi.get("dv_bl_signal_compatibility_id")
        cname = {0: "none", 1: "HDR10", 2: "SDR", 4: "HLG", 6: "HDR10 (legacy)"}.get(compat, str(compat))
        label = f"Dolby Vision (profile {prof}, base layer: {cname})"
        details["Dolby Vision"] = f"profile {prof}.{dovi.get('dv_level', '?')} · RPU {'yes' if dovi.get('rpu_present_flag') else 'no'}"
        return label, details
    if trc == "smpte2084":
        return ("HDR10+" if hdr10p else "HDR10 (PQ)"), details
    if trc == "arib-std-b67":
        return "HLG", details
    return "SDR", details


def build_from_ffprobe(path, probe, frame, mpvd, stream=None):
    fmt = (probe or {}).get("format", {})
    streams = (probe or {}).get("streams", [])
    vs = _video_stream(probe, stream)
    if vs is None:
        return None
    auds = [s for s in streams if s.get("codec_type") == "audio"]
    f0 = ((frame or {}).get("frames") or [{}])[0]
    side = list(vs.get("side_data_list", [])) + list(f0.get("side_data_list", []))

    dur = _frac(vs.get("duration")) or _frac(fmt.get("duration")) or (mpvd or {}).get("duration") or 0.0
    size = _frac(fmt.get("size")) or (os.path.getsize(path) if os.path.exists(path) else None)
    overall_br = _frac(fmt.get("bit_rate")) or (size * 8 / dur if size and dur else None)
    w, h = int(vs.get("width", 0)), int(vs.get("height", 0))
    fps = _frac(vs.get("avg_frame_rate")) or _frac(vs.get("r_frame_rate")) or 0.0
    rfps = _frac(vs.get("r_frame_rate"))

    pix = vs.get("pix_fmt") or f0.get("pix_fmt")
    depth_pf, chroma, is_rgb = parse_pix_fmt(pix)
    try:
        depth = int(vs.get("bits_per_raw_sample") or 0) or depth_pf
    except ValueError:
        depth = depth_pf

    vbr = _frac(vs.get("bit_rate")) or _frac((vs.get("tags") or {}).get("BPS"))
    vbr_est = False
    if not vbr and overall_br:
        a_total = sum(_frac(a.get("bit_rate")) or 0 for a in auds)
        vbr, vbr_est = max(overall_br - a_total, 0), True
    bpp = vbr / (w * h * fps) if vbr and w and h and fps else None

    rng = vs.get("color_range") or f0.get("color_range")
    if not rng and pix and "yuvj" in pix:
        rng = "pc"
    matrix = vs.get("color_space") or f0.get("color_space")
    prim = vs.get("color_primaries") or f0.get("color_primaries")
    trc = vs.get("color_transfer") or f0.get("color_transfer")
    hdr_label, hdr_details = _hdr_from_ffprobe({**vs, "color_transfer": trc}, side)

    sar = vs.get("sample_aspect_ratio")
    dar = vs.get("display_aspect_ratio")
    prof = vs.get("profile")
    level = vs.get("level")
    codec = _codec(vs.get("codec_name"))
    codec_line = codec + (f" · {prof}" if prof and prof != "unknown" else "")
    if level not in (None, -99, 0):
        try:
            lv = int(level)
            cname = vs.get("codec_name")
            if cname == "h264":
                codec_line += f" · L{lv / 10:.1f}"
            elif cname == "hevc":
                codec_line += f" · L{lv / 30:.1f}"
            elif cname == "av1" and 0 <= lv < 24:          # seq_level_idx: 2 + idx // 4 . idx % 4
                codec_line += f" · L{2 + (lv >> 2)}.{lv & 3}"
        except (ValueError, TypeError):
            pass
    scan = _scan_type(vs, f0)
    rot = None
    for s in vs.get("side_data_list", []):
        if "rotation" in s:
            rot = s["rotation"]

    tags = fmt.get("tags") or {}
    ltags = {k.lower(): v for k, v in tags.items()}
    vtags = {k.lower(): v for k, v in (vs.get("tags") or {}).items()}
    cont_names = [CONTAINER_NAMES.get(n.strip(), None) for n in (fmt.get("format_name") or "").split(",")]
    container = next((c for c in cont_names if c), fmt.get("format_long_name") or fmt.get("format_name") or "—")

    general = [
        ("File name", os.path.basename(path)),
        ("Folder", os.path.dirname(path)),
        ("Container", container),
        ("File size", fmt_size(size)),
        ("Duration", fmt_duration(dur)),
        ("Overall bit rate", fmt_bitrate(overall_br)),
        ("Created", ltags.get("creation_time", "—")),
        ("Encoder / writing app", ltags.get("encoder") or vtags.get("encoder") or ltags.get("com.apple.quicktime.software") or "—"),
    ]
    video = [
        ("Codec", codec_line),
        ("Resolution", f"{w} × {h}" + (f"  (display {dar})" if dar and dar not in ("0:1", "N/A") else "")),
        ("Pixel aspect (SAR)", sar if sar and sar not in ("0:1", "N/A") else "1:1"),
        ("Frame rate", fmt_fps(fps) + " fps" + ("  (variable)" if rfps and fps and abs(rfps - fps) > 0.05 else "")),
        ("Scan type", scan),
        ("Rotation", f"{rot}°" if rot else "None"),
        ("Pixel format", pix or "—"),
        ("Colorbit depth", f"{depth}-bit" if depth else "—"),
        ("Chroma subsampling", chroma or "—"),
        ("Video bit rate", (fmt_bitrate(vbr) + ("  (estimated)" if vbr_est else "")) if vbr else "—"),
        ("Bits per pixel", f"{bpp:.3f} bpp" if bpp else "—"),
        ("Frame count", str(vs.get("nb_frames")) if vs.get("nb_frames") else "—"),
        ("Timecode", vtags.get("timecode") or ltags.get("timecode") or "—"),
    ]
    color = [
        ("Dynamic range", hdr_label),
        ("Colorrange", _name(RANGE_NAMES, rng) if rng else "Unspecified"),
        ("Matrix coefficients", _name(MATRIX_NAMES, matrix)),
        ("Colorprimaries", _name(PRIM_NAMES, prim)),
        ("Transfer characteristics", _name(TRC_NAMES, trc)),
    ] + [(k, v) for k, v in hdr_details.items()]
    audio = [("Audio tracks", str(len(auds)) if auds else "None")]
    if auds:
        a = auds[0]
        abits = _sample_depth(a)
        abr = _frac(a.get("bit_rate"))
        lang = (a.get("tags") or {}).get("language")
        audio += [
            ("Audio codec", _codec(a.get("codec_name")) + (f" · {a['profile']}" if a.get("profile") and a.get("profile") != "unknown" else "")),
            ("Channels", f"{a.get('channels', '?')} ch" + (f" ({a['channel_layout']})" if a.get("channel_layout") else "")),
            ("Sample rate", f"{int(a['sample_rate']) / 1000:g} kHz" if a.get("sample_rate") else "—"),
            ("Audio bit depth", f"{abits}-bit" if abits else "—"),
            ("Audio bit rate", fmt_bitrate(abr) if abr else "—"),
            ("Language", lang or "—"),
        ]
        if len(auds) > 1:
            audio.append(("Other audio tracks", ", ".join(
                f"{_codec(x.get('codec_name'))} {x.get('channels', '?')}ch" for x in auds[1:])))

    bits = f"{depth}-bit " if depth else ""
    summ = " · ".join(x for x in [f"{w}×{h}", f"{fmt_fps(fps)} fps", codec.split(" / ")[0],
                                   (bits + (chroma or "")).strip(), fmt_bitrate(vbr) if vbr else "",
                                   hdr_label if hdr_label != "SDR" else ""] if x)
    tl = (trc or "").lower()
    transfer = "pq" if tl == "smpte2084" else "hlg" if tl == "arib-std-b67" else ""
    if hdr_label.startswith("Dolby Vision") and "base layer: none" in hdr_label:
        transfer = ""                     # profile 5 (IPTPQc2) – the plain YUV maths does not apply
    mat = ffmpeg_matrix(matrix)
    return VideoInfo(path=path, sections=[("General", general), ("Video", video), ("Color/ HDR", color), ("Audio", audio)],
                     summary=summ, fps=fps, duration=dur or 0.0, width=w, height=h, source="ffprobe",
                     transfer=transfer, matrix=mat, deep=bool(depth and depth > 8),
                     codec_id=str(vs.get("codec_name") or "").lower(),
                     hdr=bool(transfer) or (hdr_label.startswith("Dolby Vision") and "base layer: none" in hdr_label),
                     full_range=str(rng or "").lower() in FULL_RANGE)


# ------------------------------------------------------------------ mpv fallback
def build_from_mpv(path, d, stream=None):
    d = d or {}
    vp = d.get("video_params") or {}
    tracks = d.get("track_list") or []
    vids = [t for t in tracks if t.get("type") == "video" and not t.get("albumart")]
    vt = (next((t for t in vids if stream is not None and t.get("ff-index") == stream), None)
          or next((t for t in vids if t.get("selected")), vids[0] if vids else {}))
    at = [t for t in tracks if t.get("type") == "audio"]
    size = d.get("file_size") or (os.path.getsize(path) if os.path.exists(path) else None)
    dur = d.get("duration") or 0.0
    overall_br = size * 8 / dur if size and dur else None
    w, h = vp.get("w") or vt.get("demux-w") or 0, vp.get("h") or vt.get("demux-h") or 0
    fps = vt.get("demux-fps") or d.get("container_fps") or 0.0
    pix = vp.get("pixelformat")
    depth, chroma, _ = parse_pix_fmt(pix)
    vbr = vt.get("demux-bitrate") or d.get("video_bitrate")
    gamma, prim, mat, lev = vp.get("gamma"), vp.get("primaries"), vp.get("colormatrix"), vp.get("colorlevels")
    if gamma == "pq":
        hdr = "HDR10 (PQ)"
    elif gamma == "hlg":
        hdr = "HLG"
    else:
        hdr = "SDR"
    codec = _codec(vt.get("codec") or d.get("video_format"))
    prof = vt.get("codec-profile")
    general = [
        ("File name", os.path.basename(path)), ("Folder", os.path.dirname(path)),
        ("Container", CONTAINER_NAMES.get((d.get("file_format") or "").split(",")[0], d.get("file_format") or "—")),
        ("File size", fmt_size(size)), ("Duration", fmt_duration(dur)), ("Overall bit rate", fmt_bitrate(overall_br)),
    ]
    video = [
        ("Codec", codec + (f" · {prof}" if prof else "")),
        ("Resolution", f"{w} × {h}"), ("Frame rate", fmt_fps(fps) + " fps"),
        ("Pixel format", pix or "—"), ("Colorbit depth", f"{depth}-bit" if depth else "—"),
        ("Chroma subsampling", chroma or "—"),
        ("Video bit rate", fmt_bitrate(vbr) if vbr else "—"),
    ]
    color = [
        ("Dynamic range", hdr),
        ("Colorrange", _name(RANGE_NAMES, lev) if lev else "Unspecified"),
        ("Matrix coefficients", _name(MATRIX_NAMES, mat)), ("Colorprimaries", _name(PRIM_NAMES, prim)),
        ("Transfer characteristics", _name(TRC_NAMES, gamma)),
    ]
    if vp.get("max-cll"):
        color.append(("MaxCLL / MaxFALL", f"{vp.get('max-cll')} / {vp.get('max-fall', '?')} nits"))
    audio = [("Audio tracks", str(len(at)) if at else "None")]
    if at:
        a = at[0]
        ap = d.get("audio_params") or {}
        audio += [("Audio codec", _codec(a.get("codec"))),
                  ("Channels", f"{a.get('demux-channel-count') or ap.get('channel-count', '?')} ch"),
                  ("Sample rate", f"{sr / 1000:g} kHz" if (sr := a.get("demux-samplerate") or ap.get("samplerate"))
                   else "—"),
                  ("Audio bit rate", fmt_bitrate(a.get("demux-bitrate")) if a.get("demux-bitrate") else "—")]
    summ = " · ".join(x for x in [f"{w}×{h}", f"{fmt_fps(fps)} fps", codec.split(" / ")[0],
                                   (f"{depth}-bit " if depth else "") + (chroma or ""), hdr if hdr != "SDR" else ""] if x)
    return VideoInfo(path=path, sections=[("General", general), ("Video", video), ("Color/ HDR", color), ("Audio", audio)],
                     summary=summ, fps=float(fps or 0), duration=float(dur or 0), width=int(w or 0), height=int(h or 0),
                     source="mpv", transfer=gamma if gamma in ("pq", "hlg") else "",
                     matrix=ffmpeg_matrix(mat),
                     deep=bool(depth and depth > 8), full_range=str(lev or "").lower() in FULL_RANGE,
                     codec_id=str(vt.get("codec") or d.get("video_format") or "").lower())


def gather(path, ffprobe, mpvd, stream=None):
    """Blocking – call from a worker thread. stream: the video track to describe (FFmpeg's index; None = the
    main one)."""
    if ffprobe:
        probe, frame = run_ffprobe(ffprobe, path, stream)
        if probe:
            info = build_from_ffprobe(path, probe, frame, mpvd, stream)
            if info:
                return info
    return build_from_mpv(path, mpvd, stream)
