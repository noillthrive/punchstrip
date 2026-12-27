"""A recording cut in the middle of a bar: its first downbeat lies before second 0, so first_downbeat_sec is negative. Every tool
that takes the argument places the bars after it as in the uncut recording, and time before second 0 is no part of the recording."""
from __future__ import annotations

import numpy as np
import pytest

import synth
from mabiear import server
from mabiear.io import EarError

BPM, FIRST, BAR = 120.0, 0.5, 2.0
CUT = 1.3                                      # seconds of bar 1 that the recording lost: 2.6 beats of 4

MELODY = [(0, 1, 67), (1, 1, 69), (2, 1, 71), (3, 1, 72), (4, 2, 74), (6, 0.5, 72), (6.5, 0.5, 71), (7, 1, 69), (8, 1, 67), (9, 1, 64),
          (10, 2, 72), (12, 1, 62), (13, 1, 64), (14, 2, 67)]
BASS = [(0, 1.5, 28), (2, 1.5, 35), (4, 1.5, 36), (6, 0.75, 31), (7, 0.75, 30), (8, 3, 39), (12, 1.5, 33), (14, 1.5, 28)]
CHORDS = [["C4", "E4", "G4"], ["A3", "C4", "E4"], ["F3", "A3", "C4"], ["B3", "D4", "G4"]]


def cut(y, sr, sec=CUT):
    return y[int(round((FIRST + sec) * sr)):]


def pair(tmp_path, y, sr, sec=CUT):
    """(uncut file, cut file)"""
    (tmp_path / "in").mkdir(exist_ok=True)
    return (str(synth.write_wav(tmp_path / "in" / "whole.wav", y, sr)), str(synth.write_wav(tmp_path / "in" / "cut.wav", cut(y, sr, sec), sr)))


def drums(p, first, **kw):
    return server.tool_stem_drum_hits(p, BPM, first, **kw)


def bass(p, first, **kw):
    return server.tool_stem_bass_notes(p, BPM, first, **kw)


def melody(p, first, **kw):
    return server.tool_stem_melody_notes(p, BPM, first, method="salience", **kw)


def ridge(p, first, **kw):
    return server.tool_stem_melody_notes(p, BPM, first, method="ridge", **kw)


def chords(p, first, **kw):
    return server.tool_stem_chords([p], BPM, first, **kw)


def structure(p, first, **kw):
    return server.tool_structure_repeats([p], BPM, first, **kw)


STEM_TOOLS = [drums, bass, melody, ridge, chords, structure]


def later(rows, *keys):
    return [tuple(x[k] for k in keys) for x in rows if x["measure"] >= 2]


@pytest.mark.parametrize("offset", [1, 5])
def test_drum_hits_after_the_cut_bar_keep_their_places(tmp_path, offset):
    # the same file counted from its first whole bar: which hits are found depends on the levels of the file, their places do not
    _, b = pair(tmp_path, synth.drum_stem(BPM, FIRST)[0], synth.DRUM_SR)
    one, two = drums(b, BAR - CUT, measure_offset=2)["result"], drums(b, -CUT, measure_offset=offset)["result"]
    shift = (offset - 1) * 384
    assert {(h["tick"] - shift, h["class"]) for h in two["hits"] if h["measure"] >= offset + 1} == {
        (h["tick"], h["class"]) for h in one["hits"] if h["measure"] >= 2}
    assert all(h["tick"] - shift >= CUT / 0.5 * 96 - 24 for h in two["hits"]) and two["dropped"]["before_start"] == 0
    assert abs(two["grid"]["phase_sec"]) < 0.02 and two["grid"]["first_downbeat_sec"] == -CUT


def test_bass_notes_after_the_cut_bar_keep_their_places(tmp_path):
    a, b = pair(tmp_path, synth.bass_stem(BASS, BPM, FIRST, gate=0.9), 22050)
    one, two = bass(a, FIRST)["result"], bass(b, -CUT)["result"]
    assert later(two["notes"], "pos", "pitch") == later(one["notes"], "pos", "pitch") == [
        ("2:1:0", 36), ("2:3:0", 31), ("2:4:0", 30), ("3:1:0", 39), ("4:1:0", 33), ("4:3:0", 28)]
    assert all(n["sec"] >= 0 and n["tick"] >= CUT / 0.5 * 96 - 24 for n in two["notes"])


@pytest.mark.parametrize("tool", [melody, ridge])
def test_melody_notes_after_the_cut_bar_keep_their_places(tmp_path, tool):
    a, b = pair(tmp_path, synth.vocal_stem(MELODY, BPM, FIRST), 22050)
    one, two = tool(a, FIRST)["result"], tool(b, -CUT)["result"]
    assert later(two["notes"], "pos", "pitch") == later(one["notes"], "pos", "pitch") and len(later(two["notes"], "pos")) >= 9
    assert all(n["sec"] >= 0 and n["tick"] >= CUT / 0.5 * 96 - 24 for n in two["notes"])


def test_the_share_of_sung_time_counts_recorded_time_only(tmp_path):
    held = [(0, 4, 67), (4, 4, 69), (8, 4, 71)]
    y = synth.vocal_stem(held, BPM, FIRST, tail=0.0, gate=0.97)
    _, b = pair(tmp_path, y, 22050, 1.9)
    two = melody(b, -1.9)["result"]
    assert two["coverage"]["note_time_pct"] >= 85, two["coverage"]       # with the 1.9 s that are not there: under 75


def chord_song(bars):
    return synth.song([CHORDS[i % 4] for i in range(bars)], BPM, lead=FIRST)


def test_chords_after_the_cut_bar_are_the_same_and_no_beat_before_the_recording_is_read(tmp_path):
    a, b = pair(tmp_path, chord_song(8), synth.SR)
    one, res = chords(a, FIRST, key="C")["result"], chords(b, -CUT, key="C")
    two = res["result"]
    assert later(two["measures"], "measure", "chord") == later(one["measures"], "measure", "chord")
    assert [x["pos"] for x in two["beats"][:2]] == ["1:4:0", "2:1:0"] and two["beats"][0]["chord"] == "C"    # beat 3 has 0.2 s of its 0.5 s
    assert two["measures"][0]["chord"] == "C" and two["measures"][0]["beats"] == [None, None, None, "C"]
    assert two["counts"]["silent_beats"] == 0 and two["grid"]["beats"] == 29
    assert two["grid"]["outside_recording"] == {"beats": {"measure": 1, "count": 3}} and "outside_recording" not in one["grid"]
    assert "1마디의 처음 3박은 녹음 밖이라 세지 않았다" in res["summary_text"]


@pytest.mark.parametrize("sec", [BAR, 1.8])
def test_a_first_bar_without_half_a_beat_recorded_is_no_bar_without_a_chord(tmp_path, sec):
    _, b = pair(tmp_path, chord_song(8), synth.SR, sec)
    two = chords(b, -sec, key="C")["result"]
    assert [(m["measure"], m["chord"]) for m in two["measures"][:3]] == [(2, "Am"), (3, "F"), (4, "G")]
    assert (two["counts"]["measures"], two["counts"]["no_chord_measures"], two["counts"]["silent_beats"]) == (7, 0, 0)
    assert two["grid"]["outside_recording"] == {"measures": [[1, 1]]} and two["placements"][0]["pos"] == "2:1:0"


def test_repeats_leave_the_cut_bar_out(tmp_path):
    a, b = pair(tmp_path, chord_song(12), synth.SR)
    one, res = structure(a, FIRST, thresholds={"chroma": 0.9, "mfcc": 0.5}, min_run_measures=2)["result"], structure(b, -CUT, thresholds={"chroma": 0.9, "mfcc": 0.5}, min_run_measures=2)
    two = res["result"]
    assert (one["grid"]["measures"], two["grid"]["measures"]) == (12, 11) and two["grid"]["outside_recording"] == {"cut_measure": 1}
    assert "1마디는 앞부분이 녹음 밖이라 세지 않았다" in res["summary_text"]
    assert [(x["measure"], x["active"]) for x in two["per_measure"]] == [(m, True) for m in range(2, 13)]
    assert two["coverage"]["measures"] == two["coverage"]["active"] == 11
    used = {q for x in two["runs"] for side in (x["target"], x["source"]) for q in range(side[0], side[1] + 1)}
    assert 1 not in used and {2, 6, 10} <= used and all(1 not in (h["measure"], h["source"]) for h in two["measure_hints"])
    # bar 6 repeats bar 2 as before; bar 5, a copy of the cut bar, has no earlier source
    src = {x["measure"]: x["source"] for x in two["per_measure"]}
    assert src[6] == 2 and src[5] is None and "outside_recording" not in one["grid"]


def test_a_downbeat_a_moment_before_the_recording_loses_nothing(tmp_path):
    _, b = pair(tmp_path, chord_song(8), synth.SR, 0.05)
    assert "outside_recording" not in structure(b, -0.05)["result"]["grid"]
    assert "outside_recording" not in chords(b, -0.05)["result"]["grid"]


def test_repeats_asked_for_past_the_end_are_named_and_not_counted(tmp_path):
    a, _ = pair(tmp_path, chord_song(8), synth.SR)
    res = structure(a, -2 * BAR + FIRST, n_measures=14)
    grid = res["result"]["grid"]
    assert grid["measures"] == 8 and grid["outside_recording"] == {"measures": [[1, 1], [11, 14]], "cut_measure": 2}
    assert "1, 11–14마디는 녹음 밖이고 2마디는 앞부분이 녹음 밖이라 세지 않았다" in res["summary_text"]


@pytest.mark.parametrize("sec", [-1.846, -1.847])
def test_a_bar_length_rounded_to_milliseconds_is_one_bar(tmp_path, sec):
    p = str(synth.write_wav(tmp_path / "x.wav", synth.bass_stem(BASS, 130.0, 0.0)))
    two = server.tool_stem_bass_notes(p, 130.0, sec)["result"]                          # one bar = 1.84615... s
    assert two["grid"]["outside_recording"] == {"measures": [[1, 1]]} and two["notes"][0]["measure"] == 2


def test_a_bar_that_begins_where_the_stem_ends_is_no_bar(tmp_path):
    p = str(synth.write_wav(tmp_path / "x.wav", synth.vocal_stem(MELODY, BPM, 0.0, tail=0.0)[:4 * 44100]))
    assert [x["measure"] for x in melody(p, 0.0)["result"]["per_measure"]] == [1, 2, 3, 4]


def test_channels_that_cancel_are_reported_for_recorded_time(tmp_path):
    y = cut(synth.bass_stem(BASS, BPM, FIRST, gate=0.9), 22050)
    p = synth.write_wav(tmp_path / "anti.wav", np.stack([y, -y], axis=1), 22050)
    res = bass(str(p), -CUT)
    assert "좌우 상쇄" in res["summary_text"] and "2" in res["summary_text"].split("좌우 상쇄")[1]


def _score(tmp_path):
    notes = [{"tick": int(s * 96), "len": int(ln * 96) - 6, "pitch": p, "sounding": p, "vel": 12} for s, ln, p in MELODY]
    (tmp_path / "in").mkdir(exist_ok=True)
    return str(synth.write_json(tmp_path / "in" / "notes.json", {"notes": notes}))


def test_lead_check_places_the_notes_and_names_those_before_the_recording(tmp_path):
    a, b = pair(tmp_path, synth.vocal_stem(MELODY, BPM, FIRST), 22050)
    nj = _score(tmp_path)
    kw = dict(source="stem", bpm=BPM, detail=True)
    one = server.tool_lead_check(a, nj, first_downbeat_sec=FIRST, out_dir=str(tmp_path / "o1"), **kw)["summary"]
    two = server.tool_lead_check(b, nj, first_downbeat_sec=-CUT, out_dir=str(tmp_path / "o2"), **kw)["summary"]
    # the first three notes begin 1.3, 0.8 and 0.3 s before the recording; only the third sounds on into it
    assert one["counts"]["agree"] == 14 and two["counts"] == {"agree": 11, "wrong": 0, "uncertain": 1, "notes": 12}
    assert [(u["index"], u["pos"]) for u in two["uncertain"]] == [(3, "1:3:0")]
    assert "녹음 밖에 놓인 음 2개(1마디)는 세지 않았다" in two["warnings"][0] and one["warnings"] == []


def test_vocal_agreement_matches_a_transcription_of_the_cut_recording(tmp_path):
    q = 60.0 / BPM
    rows = [(s * q - CUT, ln * q * 0.9, p) for s, ln, p in MELODY if s * q >= CUT]
    nj = _score(tmp_path)
    csv = tmp_path / "in" / "t.csv"
    csv.write_text("onset,offset,pitch\n" + "".join(f"{a:.3f},{a + d:.3f},{p}\n" for a, d, p in rows), encoding="utf-8")
    res = server.tool_vocal_agreement(str(csv), nj, bpm=BPM, first_downbeat_sec=-CUT, out_dir=str(tmp_path / "o"))
    t = res["summary"]["total"]
    assert (t["score_notes"], t["voice_heard"], t["agree"], t["sung_notes"], t["covered"]) == (12, 11, 11, 11, 11)
    assert "녹음 밖에 놓인 음 2개(1마디)는 세지 않았다" in res["summary_text"]


def test_align_takes_a_first_bar_before_the_recording(tmp_path):
    w = synth.write_wav(tmp_path / "in" / "r.wav", chord_song(8)[int(FIRST * synth.SR):])
    m = synth.write_json(tmp_path / "in" / "r.json", synth.meta_for(BPM, 8))
    o = synth.write_wav(tmp_path / "in" / "o.wav", cut(chord_song(8), synth.SR))
    res = server.tool_align(str(w), str(m), str(o), first_downbeat_sec=-CUT, tempo_ratio=1.0, out_dir=str(tmp_path / "o"))
    ms = res["summary"]["measures"]
    assert [round(x["orig_start_sec"], 3) for x in ms[:3]] == [-1.3, 0.7, 2.7]


# ---------------------------------------------------------------- the eight tools with the first downbeat more than a bar before the recording

SONG_BARS = 8                                  # of the recording; the score has the bars before it as well


def eight(tmp_path, name, first):
    """The reply of one tool for the same recording, whose bar 1 begins at ``first``."""
    before = 0 if first == 0 else int(-first // BAR)
    d = tmp_path / "in"
    d.mkdir(exist_ok=True)
    line = [(s + 16 * k, n, p) for k in range(2) for s, n, p in MELODY]
    wav = lambda y, sr: str(synth.write_wav(d / "x.wav", y, sr))  # noqa: E731
    out = str(tmp_path / f"o{before}")
    if name in ("lead_check", "accompaniment", "vocal_agreement"):
        notes = [(i, 1, 60) for i in range(4 * before)] + [(s + 4 * before, n, p) for s, n, p in line]
        nj = str(synth.write_json(d / "n.json", {"notes": [
            {"tick": int(s * 96), "len": int(n * 96) - 6, "pitch": p, "sounding": p, "vel": 12} for s, n, p in notes]}))
        if name == "vocal_agreement":
            (d / "t.csv").write_text("onset,offset,pitch\n" + "".join(f"{s / 2:.3f},{(s + n * 0.9) / 2:.3f},{p}\n" for s, n, p in line), "utf-8")
            return server.tool_vocal_agreement(str(d / "t.csv"), nj, bpm=BPM, first_downbeat_sec=first, out_dir=out)
        return server.tool_lead_check(wav(synth.vocal_stem(line, BPM, 0.0), 22050), nj, source="stem", bpm=BPM, first_downbeat_sec=first,
                                      out_dir=out, **({"mode": "accompaniment"} if name == "accompaniment" else {"pyin": False}))
    if name == "align":
        n = before + 6                         # the recording is longer than the render that lies in it
        r_ = synth.write_wav(d / "r.wav", synth.song([CHORDS[(i - before) % 4] for i in range(n)], BPM))
        meta = synth.write_json(d / "r.json", synth.meta_for(BPM, n, wav=str(r_)))
        song = wav(synth.song([CHORDS[i % 4] for i in range(before + SONG_BARS + 4)], BPM), synth.SR)
        return server.tool_align(str(r_), str(meta), song, first_downbeat_sec=first, tempo_ratio=1.0, mapping="path", out_dir=out)
    if name == "drums":
        return drums(wav(cut(synth.drum_stem(BPM, FIRST)[0], synth.DRUM_SR, 0), synth.DRUM_SR), first)
    if name == "bass":
        return bass(wav(synth.bass_stem([(s + 16 * k, n, p) for k in range(2) for s, n, p in BASS], BPM, 0.0, gate=0.9), 22050), first)
    if name in ("melody", "ridge"):
        return {"melody": melody, "ridge": ridge}[name](wav(synth.vocal_stem(line, BPM, 0.0), 22050), first)
    return {"chords": chords, "structure": structure}[name](wav(synth.song([CHORDS[i % 4] for i in range(SONG_BARS)], BPM), synth.SR), first)


def tally(name, res):
    """Everything the reply counts, without the numbers of the bars."""
    x = res.get("result") or res["summary"]
    if name == "align":
        import json
        from pathlib import Path

        x = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
        dec = x["mapping_decision"]
        return (dec["boundaries"], round(x["warp_score"], 2), x["beat_repairs"]["count"], x["confidence"]["level"],
                round(x["confidence"]["mean_path_cost"], 2), len(x["segment_candidates"] or []))
    if name == "vocal_agreement":
        return {k: v for k, v in x["total"].items() if k != "outside_recording"}
    return (x.get("counts"), x.get("coverage") if name != "accompaniment" else None, len(x.get("measures") or x.get("per_measure") or x.get("measure_roots") or []),
            x["grid"].get("measures") if "grid" in x else None, [s["notes"] for s in x.get("sections") or [] if "notes" in s])


EIGHT = ["align", "lead_check", "accompaniment", "vocal_agreement", "drums", "bass", "melody", "ridge", "chords", "structure"]


@pytest.mark.parametrize("name", EIGHT)
def test_bars_before_the_recording_change_no_count_and_are_named_once(tmp_path, name):
    here, far, near = (eight(tmp_path, name, x) for x in (0.0, -30.0, -2.01 * BAR))
    assert tally(name, far) == tally(name, here)
    for res, bars in ((far, "1–15마디"), (near, "1–2마디")):
        said = [x for x in res["summary_text"].splitlines() if "세지 않았다" in x and "녹음 밖" in x]
        assert len(said) == 1 and bars in said[0], res["summary_text"]
    assert "녹음 밖" not in here["summary_text"]


@pytest.mark.parametrize("tool", STEM_TOOLS)
def test_a_time_far_before_the_recording_takes_no_longer(tmp_path, tool):
    """Ten hours: the bars before the recording are skipped, not walked through; the places are those of the bar numbers."""
    p = str(synth.write_wav(tmp_path / "x.wav", synth.vocal_stem([(s + 16 * k, n, x) for k in range(2) for s, n, x in MELODY], BPM, 0.0), 22050))
    here, far = tool(p, 0.0)["result"], tool(p, -36000)["result"]
    assert far["grid"]["outside_recording"] == {"measures": [[1, 18000]]}
    for key in ("hits", "notes", "beats", "measures", "per_measure", "measure_roots"):
        if here.get(key) and isinstance(here[key][0], dict):
            assert [x["measure"] - 18000 for x in far[key]] == [x["measure"] for x in here[key]]
            assert [x["pos"].split(":")[1:] for x in far[key] if "pos" in x] == [x["pos"].split(":")[1:] for x in here[key] if "pos" in x]


def callers(tmp_path):
    """Every tool that takes the argument, as calls with the time alone."""
    given = tmp_path / "in"                    # not the parent of the output folder: that would be refused before the time is looked at
    p = str(synth.write_wav(given / "x.wav", synth.song(CHORDS, BPM)))
    meta, nj = str(synth.write_json(given / "m.json", synth.meta_for(BPM, 4))), _score(tmp_path)
    csv = given / "t.csv"
    csv.write_text("onset,offset,pitch\n0.0,0.5,60\n", encoding="utf-8")
    out = str(tmp_path / "out")
    return [lambda x, t=t: t(p, x) for t in STEM_TOOLS] + [
        lambda x: server.tool_align(p, meta, p, first_downbeat_sec=x, out_dir=out, overwrite=True),
        lambda x: server.tool_lead_check(p, nj, bpm=BPM, first_downbeat_sec=x, out_dir=out, overwrite=True),
        lambda x: server.tool_lead_check(p, nj, bpm=BPM, first_downbeat_sec=x, out_dir=out, overwrite=True, mode="accompaniment"),
        lambda x: server.tool_vocal_agreement(str(csv), nj, bpm=BPM, first_downbeat_sec=x, out_dir=out, overwrite=True)]


@pytest.mark.parametrize("first", [float("nan"), float("-inf"), "-2", True, -1e300, 1e300, -36000.1, 36000.1, 10 ** 400, -10 ** 400])
def test_what_is_no_time_is_refused(tmp_path, first):
    """No finite number, or one beyond ten hours, the limit of align's offset_sec: most likely samples or milliseconds."""
    for call in callers(tmp_path):
        with pytest.raises(EarError) as e:
            call(first)
        assert e.value.code == "BAD_ARGUMENT" and "first_downbeat_sec" in e.value.message


@pytest.mark.parametrize("first", [-36000, 36000.0])
def test_the_largest_times_end_in_an_answer_or_a_refusal(tmp_path, first):
    for call in callers(tmp_path):
        try:
            assert call(first)["summary_text"]
        except EarError as e:
            assert e.code in ("BAD_ARGUMENT", "ALIGN_FAILED") and "범위(" not in e.message


FIVE = -5 * BAR                                 # bars 1 to 5 lie before the recording, bar 6 begins with it


@pytest.mark.parametrize("n", [2, 4, 5, 6])
def test_repeats_need_two_bars_that_are_in_the_recording(tmp_path, n):
    p = str(synth.write_wav(tmp_path / "x.wav", synth.song([CHORDS[i % 4] for i in range(8)], BPM)))
    with pytest.raises(EarError) as e:
        structure(p, FIVE, n_measures=n)
    assert e.value.code == "BAD_ARGUMENT" and "앞 5마디는 녹음 밖이라 견줄" in e.value.message and "n_measures를 7 이상" in e.value.message
    with pytest.raises(EarError) as e:                      # one bar lost its first half: it is compared with none either
        structure(p, -0.5 * BAR, n_measures=2)
    assert e.value.code == "BAD_ARGUMENT" and "앞 1마디는 녹음 밖이라(앞이 잘린 마디 포함)" in e.value.message
    assert structure(p, FIVE, n_measures=7)["result"]["grid"]["measures"] == 2


def test_repeats_take_no_source_from_before_the_recording(tmp_path):
    p = str(synth.write_wav(tmp_path / "x.wav", synth.song([CHORDS[i % 4] for i in range(8)], BPM)))
    for given in ([1, 4], [5, 5]):
        with pytest.raises(EarError) as e:
            structure(p, FIVE, source_measures=given)
        assert e.value.code == "BAD_ARGUMENT" and "source_measures" in e.value.message and "첫 마디는 6마디" in e.value.message
    here, moved = structure(p, 0.0, source_measures=[1, 4])["result"], structure(p, FIVE, source_measures=[2, 9])["result"]
    assert here["coverage"] == moved["coverage"] and here["coverage"]["copy_target_measures"] == 4
    assert structure(p, 0.0, source_measures=[30, 40])["result"]["copy_map"] == []      # past the end: no copy, as ever


@pytest.mark.parametrize("bars", [(1, 3), (4, 7), (30, 40)])
def test_a_range_outside_the_recording_ends_in_an_answer_or_a_refusal(tmp_path, bars):
    """Every tool of the eight that takes a range or sections of bars."""
    rng, part = dict(zip(("from_measure", "to_measure"), bars)), [{"name": "a", "from_measure": bars[0], "to_measure": bars[1]}]
    p = str(synth.write_wav(tmp_path / "in" / "x.wav", synth.vocal_stem(MELODY, BPM, 0.0), 22050))
    d = str(synth.write_wav(tmp_path / "in" / "d.wav", synth.drum_stem(BPM, 0.0)[0], synth.DRUM_SR))
    csv = tmp_path / "in" / "t.csv"
    csv.write_text("onset,offset,pitch\n0.0,0.5,67\n", encoding="utf-8")
    nj = str(synth.write_json(tmp_path / "in" / "n.json", {"notes": [{"tick": 96 * i, "len": 90, "pitch": 60 + i % 5, "vel": 12} for i in range(36)]}))
    kw = {"bpm": BPM, "first_downbeat_sec": FIVE, "out_dir": str(tmp_path / "out"), "overwrite": True}
    calls = [lambda: drums(d, FIVE, sections=part), lambda: melody(p, FIVE, sections=part), lambda: ridge(p, FIVE, sections=part)]
    for more in (rng, {"sections": part}):
        calls += [lambda more=more: server.tool_lead_check(p, nj, source="stem", pyin=False, **kw, **more),
                  lambda more=more: server.tool_vocal_agreement(str(csv), nj, **kw, **more)]
    calls.append(lambda: server.tool_lead_check(p, nj, source="stem", mode="accompaniment", **kw, **rng))
    for call in calls:
        try:
            assert call()["summary_text"]
        except EarError as e:
            assert e.code == "BAD_ARGUMENT"


@pytest.mark.parametrize("given,said", [({"first_downbeat_sec": -2500.0}, "녹음이 시작하기 전"), ({"first_downbeat_sec": FIVE, "to_measure": 5}, "녹음이 시작하기 전"),
                                        ({"first_downbeat_sec": 2500.0}, "노래 구간과 겹치지 않습니다"), ({"first_downbeat_sec": 2500.0, "from_measure": 3}, "노래 구간과 겹치지 않습니다")])
def test_vocal_agreement_refuses_a_score_outside_the_recording(tmp_path, given, said):
    """As lead_check does: a map that places no note in the recording is no agreement of 0 %."""
    wav = str(synth.write_wav(tmp_path / "in" / "v.wav", synth.vocal_stem(MELODY, BPM, 0.0), 22050))
    csv = tmp_path / "in" / "t.csv"
    csv.write_text("onset,offset,pitch\n" + "".join(f"{s / 2:.3f},{(s + n * 0.9) / 2:.3f},{p}\n" for s, n, p in MELODY), encoding="utf-8")
    nj = str(synth.write_json(tmp_path / "in" / "n.json", {"notes": [{"tick": 96 * i, "len": 90, "pitch": 60 + i % 5, "vel": 12} for i in range(36)]}))
    kw = {"bpm": BPM, "out_dir": str(tmp_path / "o"), **given}
    for says, call in ((said, lambda: server.tool_vocal_agreement(str(csv), nj, **kw)), ("오디오 밖", lambda: server.tool_lead_check(wav, nj, source="stem", **kw))):
        with pytest.raises(EarError) as e:
            call()
        assert e.value.code == "BAD_ARGUMENT" and says in e.value.message and "시간 지도를 확인" in e.value.message
    assert not list(tmp_path.glob("o/*"))


def test_vocal_agreement_answers_for_an_ending_without_a_voice(tmp_path):
    """The singing ends in bar 4, the score plays on: bars 7 and 8 have no voice, which is an answer and no wrong time map."""
    (tmp_path / "in").mkdir()
    csv = tmp_path / "in" / "t.csv"
    csv.write_text("onset,offset,pitch\n" + "".join(f"{s / 2:.3f},{(s + n * 0.9) / 2:.3f},{p}\n" for s, n, p in MELODY), encoding="utf-8")
    nj = str(synth.write_json(tmp_path / "in" / "n.json", {"notes": [{"tick": 96 * i, "len": 90, "pitch": 60 + i % 5, "vel": 12} for i in range(32)]}))
    res = server.tool_vocal_agreement(str(csv), nj, bpm=BPM, first_downbeat_sec=0.0, from_measure=7, out_dir=str(tmp_path / "o"))
    t = res["summary"]["total"]
    assert (t["score_notes"], t["voice_heard"], t["recording_to_score_pct"]) == (8, 0, 0.0)
    md = open(res["summary"]["md_path"], encoding="utf-8").read()
    for text in (res["summary_text"], md):                  # and it says why both shares are empty
        assert text.count("같은 때에 들린 노래가 하나도 없어 견준 음이 없다") == 1 and "from_measure·to_measure" in text and "first_downbeat_sec" in text


def test_vocal_agreement_names_the_sung_notes_outside_the_range(tmp_path):
    """The share from the recording to the score goes over the whole transcription, also when a range of bars was asked for."""
    (tmp_path / "in").mkdir()
    csv = tmp_path / "in" / "t.csv"
    csv.write_text("onset,offset,pitch\n" + "".join(f"{s / 2:.3f},{(s + n * 0.9) / 2:.3f},{p}\n" for s, n, p in MELODY), encoding="utf-8")
    kw = {"bpm": BPM, "first_downbeat_sec": 0.0, "out_dir": str(tmp_path / "o"), "overwrite": True}
    part, whole = (server.tool_vocal_agreement(str(csv), _score(tmp_path), **kw, **more) for more in ({"from_measure": 2, "to_measure": 3, "name": "part"}, {}))
    beyond = sum(not 4 <= s < 12 for s, _, _ in MELODY)
    t = part["summary"]["total"]
    assert (t["sung_notes"], t["covered"], t["sung_outside_range"]) == (len(MELODY), len(MELODY) - beyond, beyond)
    line = f"고른 마디 밖에서 부른 음 {beyond}개도 악보에 없는 음으로 센 값이다"
    assert line in part["summary_text"] and line in open(part["summary"]["md_path"], encoding="utf-8").read()
    assert "고른 마디 밖" not in whole["summary_text"] and "sung_outside_range" not in whole["summary"]["total"] and "견준 음이 없다" not in part["summary_text"]


@pytest.mark.parametrize("bars", [(1, 2, 10, 12), (10, 12), (1, 2)])
def test_a_score_with_no_note_inside_the_recording_is_refused(tmp_path, bars):
    """Bars 6 to 9 are recorded. The score rests there: its notes lie on either side, or on one."""
    wav = str(synth.write_wav(tmp_path / "in" / "v.wav", synth.vocal_stem(MELODY, BPM, 0.0)[: 8 * 22050], 22050))
    csv = tmp_path / "in" / "t.csv"
    csv.write_text("onset,offset,pitch\n" + "".join(f"{s / 2:.3f},{(s + n * 0.9) / 2:.3f},{p}\n" for s, n, p in MELODY), encoding="utf-8")
    nj = str(synth.write_json(tmp_path / "in" / "n.json", {"notes": [{"tick": 384 * (b - 1) + 96 * i, "len": 90, "pitch": 60 + i, "vel": 12} for b in bars for i in range(4)]}))
    kw = {"bpm": BPM, "first_downbeat_sec": FIVE, "out_dir": str(tmp_path / "o")}
    a, b = 2.0 * (bars[0] - 1) - 10, 2.0 * bars[-1] - 10
    for mode in ("voice", "accompaniment"):
        with pytest.raises(EarError) as e:
            server.tool_lead_check(wav, nj, source="stem", mode=mode, **kw)
        m = e.value.message
        assert e.value.code == "BAD_ARGUMENT" and f"{a:.2f}~" in m and "녹음 길이 8.00초" in m and "녹음 안에 놓인 음이 없습니다" in m
        assert b - 0.5 <= e.value.details["last_note_end_sec"] <= b
    with pytest.raises(EarError) as e:
        server.tool_vocal_agreement(str(csv), nj, **kw)
    assert e.value.code == "BAD_ARGUMENT" and not list(tmp_path.glob("o/*"))
