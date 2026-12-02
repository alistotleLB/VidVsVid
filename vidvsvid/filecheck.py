"""Why a video could not be opened, in plain words - mostly for downloads that are not finished yet.

mpv only says "loading failed" / "unrecognized file format". Most of the time the real reason is visible in the
file itself: it is empty, its beginning has not been downloaded yet (download managers fill files in pieces), or
it is an MP4 / MOV whose index ("moov") - usually written at the very end - has not arrived yet."""
import os
import struct

# names download managers give files that are still coming in (the real extension comes before them)
DOWNLOAD_SUFFIXES = (".fdmdownload", ".crdownload", ".part", ".partial", ".download", ".opdownload", ".!ut",
                     ".!qb", ".tmp")
MP4_EXTS = (".mp4", ".m4v", ".mov", ".qt", ".3gp", ".3g2", ".mj2")
MP4_TOP_BOXES = {b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide", b"uuid", b"pdin", b"moof", b"mfra",
                 b"meta", b"sidx", b"styp", b"prft", b"emsg", b"junk", b"pnot"}
_PROBE = 64 * 1024


def _real_ext(path):
    """Extension of the video itself: 'x.mp4.fdmdownload' -> ('.mp4', True)."""
    name = os.path.basename(path).lower()
    downloading = False
    for suf in DOWNLOAD_SUFFIXES:
        if name.endswith(suf):
            name = name[: -len(suf)]
            downloading = True
            break
    return os.path.splitext(name)[1], downloading


def _mp4_index_state(f, size):
    """Walk the top-level boxes of an MP4 / MOV. Returns 'ok' (index present), 'missing' (no index and the data
    stops early or the index never comes) or None (does not look like an MP4 at all)."""
    pos, seen_any = 0, False
    for _ in range(10000):
        if pos + 8 > size:
            break
        f.seek(pos)
        head = f.read(16)
        if len(head) < 8:
            break
        box_size, box_type = struct.unpack(">I4s", head[:8])
        if box_type not in MP4_TOP_BOXES:
            # an unusual box with a sane name and a size that fits in the file is skipped (some cameras and
            # editors write their own); anything else after valid boxes is garbage: cut off / not written yet
            if not (seen_any and all(32 <= c < 127 for c in box_type) and 8 <= box_size <= size - pos):
                return "missing" if seen_any else None
            pos += box_size
            continue
        seen_any = True
        if box_type in (b"moov",):
            return "ok"
        if box_size == 1:                               # 64-bit size follows
            if len(head) < 16:
                break
            box_size = struct.unpack(">Q", head[8:16])[0]
        elif box_size == 0:                             # box runs to the end of the file
            return "missing"
        if box_size < 8:
            return "missing"
        pos += box_size
    return "missing" if seen_any else None


def explain_open_failure(path):
    """A plain explanation when the file itself shows why it cannot be opened, else None."""
    if not path or not os.path.isfile(path):
        return "The file is no longer there – it was moved, renamed or deleted."
    ext, downloading = _real_ext(path)
    still = " It looks like it is still downloading." if downloading else ""
    try:
        size = os.path.getsize(path)
        if size == 0:
            return ("The file is empty (0 bytes). If it is still downloading, try again later; otherwise the file "
                    "is damaged.")
        with open(path, "rb") as f:
            start = f.read(_PROBE)
            if not start.strip(b"\0"):
                return ("The beginning of this file has not been downloaded yet (download managers fill a file in "
                        "pieces, and a video can only be opened once its start is there)." + still +
                        " Try again when more of it has arrived, or when the download has finished.")
            if ext in MP4_EXTS or start[4:8] == b"ftyp":
                if _mp4_index_state(f, size) == "missing":
                    return ("This MP4 / MOV is unfinished: its index (the 'moov' part, which MP4 files usually keep "
                            "at the very end) is not in the file yet, and without it no player can open it." + still +
                            " It will open once the download is complete. (MKV downloads can usually be opened "
                            "while they are still downloading; MP4 downloads cannot.)")
    except OSError as e:
        return f"The file could not be read: {e.strerror or e}."
    return None
