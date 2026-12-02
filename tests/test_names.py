"""Shortened file names keep the part that tells the versions apart (devibify audit 2026-12-02, item 1).
Before: three versions of one film all read "Harbour ...x264.mkv"."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vidvsvid import util  # noqa: E402

A = "Harbour Lights (2019) 1080p BluRay x264.mkv"
B = "Harbour Lights (2019) 1080p WEB-DL x264.mkv"
C = "Harbour Lights (2019) 720p HDTV x264.mkv"


def test_the_core_is_the_words_only_this_name_has():
    # "1080p" is in two of the three names, so it does not tell A from B: the core is the word only A has
    assert util.name_parts([A, B, C]) == [
        ("Harbour Lights (2019) 1080p ", "BluRay", " x264.mkv"),
        ("Harbour Lights (2019) 1080p ", "WEB-DL", " x264.mkv"),
        ("Harbour Lights (2019) ", "720p HDTV", " x264.mkv")]
    assert util.name_parts([A, B, None]) == [
        ("Harbour Lights (2019) 1080p ", "BluRay", " x264.mkv"),
        ("Harbour Lights (2019) 1080p ", "WEB-DL", " x264.mkv"),
        ("", "", "")]
    # whole words only: 1080p / 1440p share "1", XRay / BluRay share "Ray"
    assert [p[1] for p in util.name_parts(["Film 1080p XRay.mkv", "Film 1440p BluRay.mkv"])] == \
        ["1080p XRay", "1440p BluRay"]
    # only the file type differs
    assert util.name_parts(["Film.mkv", "Film.mp4"]) == [("Film.", "mkv", ""), ("Film.", "mp4", "")]


def test_a_name_with_no_word_of_its_own_is_split_where_the_names_differ():
    # every word of the first name is in one of the others
    names = ["Film 1080p x264.mkv", "Film 720p x264.mkv", "Film 1080p x265.mkv"]
    assert util.name_parts(names)[0] == ("Film ", "1080p x264", ".mkv")
    assert util.name_parts(names)[1] == ("Film ", "720p", " x264.mkv")


def test_names_with_nothing_to_tell_apart_stay_whole():
    assert util.name_parts([A]) == [("", A, "")]
    assert util.name_parts([A, None, None]) == [("", A, ""), ("", "", ""), ("", "", "")]
    assert util.name_parts([A, A]) == [("", A, ""), ("", A, "")]                 # the same name twice
    assert util.name_parts(["holiday.mp4", "wedding.mov"]) == [("", "holiday.mp4", ""), ("", "wedding.mov", "")]
    # one name is the other plus extra words: nothing would be left as the shorter name's core
    assert util.name_parts(["Film (2019).mkv", "Film (2019) extended.mkv"])[0] == ("", "Film (2019).mkv", "")


def test_every_name_can_be_put_back_together():
    for names in ([A, B, C], [A, B], ["a b.mkv", "a c.mkv"], ["Film.mkv", "Film (1).mkv"], ["x", "y"]):
        assert ["".join(p) for p in util.name_parts(names)] == names


def test_a_short_name_keeps_the_part_that_differs():
    parts = util.name_parts([A, B, C])
    for width in (60, 43, 30, 24, 18, 14, 11):
        shown = [util.fit_name(p, width, len) for p in parts]
        assert all(len(s) <= width for s in shown), (width, shown)
        assert len(set(shown)) == 3, (width, shown)                       # still three different labels
        for s, word in zip(shown, ("BluRay", "WEB-DL", "HDTV")):
            assert word in s, (width, s)
    assert util.fit_name(parts[0], 43, len) == A                               # room for all of it: unchanged
    assert util.fit_name(parts[0], 36, len) == "Harbour Lights (2019) 1080p BluRay…"
    assert util.fit_name(parts[0], 24, len) == "Harbour Lights… BluRay…"
    assert util.fit_name(parts[0], 14, len) == "Harbo… BluRay…"
    assert util.fit_name(parts[0], 8, len) == "…BluRay…"
    assert util.fit_name(parts[0], 5, len) == "…Blu…"                          # even the core is too long
    assert util.fit_name(parts[0], 1, len) == "…"


def test_a_name_with_nothing_shared_is_cut_in_the_middle():
    only = util.name_parts(["A very long holiday film name.mp4"])[0]
    s = util.fit_name(only, 15, len)
    assert len(s) <= 15 and s.startswith("A very") and s.endswith(".mp4") and "…" in s
    assert util.fit_name(("", "", ""), 10, len) == ""
