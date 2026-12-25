"""One test per rule of the alignment and listening tools that a mutation run could remove without any test noticing. Each
builds the smallest input on both sides of the rule and asserts what the tool says, never the constant behind it."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

import synth
from mabiear import align, chords, chroma, melody, scorenotes, server, structure, vocal

SR = 22050
CH8 = [["C4", "E4", "G4"], ["A3", "C4", "E4"], ["F3", "A3", "C4"], ["G4", "B3", "D4"],
       ["E4", "G4", "B3"], ["D4", "F3", "A3"], ["C4", "E4", "A4"], ["G2", "B3", "D4"]]


def _hz(p):
    return 440.0 * 2 ** ((p - 69) / 12)


# ---------------------------------------------------------------- excerpt_ab

@pytest.mark.parametrize("ratio", [0.9, 1.0, 1.1])
def test_excerpt_is_as_long_as_the_slower_of_the_two(tmp_path, ratio):
    """Render and recording play the same bars at another speed: both files are cut to the longer of the two, so neither
    loses the end of its last bar (and they stay equally long for switching between them)."""
    rend = synth.write_wav(tmp_path / "r.wav", synth.song(CH8, 120, tail=1.0))
    orig = synth.write_wav(tmp_path / "o.wav", synth.song(CH8, 120 / ratio, tail=1.0))
    bars = [{"measure": i + 1, "render_start_sec": 2.0 * i, "render_end_sec": 2.0 * i + 2, "orig_start_sec": 2.0 * i * ratio,
             "orig_end_sec": (2.0 * i + 2) * ratio, "beats_render": [2.0 * i + k / 2 for k in range(4)],
             "beats_orig": [(2.0 * i + k / 2) * ratio for k in range(4)]} for i in range(8)]
    al = synth.write_json(tmp_path / "al.json", {
        "schema": "mabiear.align/1", "offset_sec": 0.0, "tempo_ratio": ratio, "mapping_used": "linear", "measures": bars,
        "beat_sec": 0.5 * ratio, "confidence": {"level": "높음", "text": "", "warnings": []}, "segments": None})
    server.tool_excerpt_ab(str(rend), str(orig), [[3, 6]], align_json=str(al), lead_in_sec=0.5, tail_sec=0.25, phone=False,
                           out_dir=str(tmp_path / "out"))
    got = sorted(sf.info(str(p)).duration for p in (tmp_path / "out").glob("*.wav"))
    assert len(got) == 2 and got == pytest.approx([0.75 + 8.0 * max(1.0, ratio)] * 2, abs=0.01)


# ---------------------------------------------------------------- align: line or path

def _decision(bars, dev, beat=0.5):
    """What `auto` picks for a render of 4/4 bars whose path leaves the straight line by dev(beat number) beats."""
    meta = synth.meta_for(60 / beat, bars)
    n = 4 * bars
    d = align.path_deviation_decision(meta, lambda t: t + beat * np.array([dev(int(round(x / beat)), n) for x in t]), 0.0,
                                      1.0, np.array([0.0, n * beat]), 0.5, 1.0)
    return d["mapping_used"]


def test_auto_does_not_judge_the_path_by_its_first_and_last_second():
    """The path bunches up within the first and last second of the audio whatever the music does. A short render whose
    path leaves the line only there keeps the line; the same deviation further in is a real one."""
    assert _decision(4, lambda k, n: 1.5 * (k <= 3 or k >= n - 3), beat=0.25) == "linear"
    assert _decision(4, lambda k, n: 1.5 * (4 <= k <= 11), beat=0.25) == "path"


def _align_text():
    import asyncio

    from mabiear import server

    return next(t.description for t in asyncio.run(server.build_server().list_tools()) if t.name == "align")


def test_the_align_description_predicts_what_auto_picks():
    """A caller who knows how far the path leaves the line can tell the mapping from the text alone: the rule of the
    description, written out here with the numbers read from it, against the decision itself."""
    import re

    from scipy.ndimage import median_filter

    text = _align_text()
    bars = int(re.search(r"(\d+)마디 이상 이어지거나", text)[1])
    p90 = float(re.search(r"90번째 백분위\S* ([\d.]+)박", text)[1])
    assert "양 끝 1초" in text and "1마디 폭 이동 중앙값" in text and "auto_median_beats" in text and "auto_max_beats" in text

    def told(dev, n):
        d = np.array([dev(k, n) for k in range(n + 1)], dtype=float)[2:-2]          # half-second beats: a second at each end
        smooth = np.abs(median_filter(d, size=5, mode="mirror"))
        if np.median(np.abs(d)) > 0.5:
            return "path"
        if smooth.max() <= 1.0:
            return "linear"
        runs = "".join("x" if v > 1.0 else " " for v in smooth).split()
        return "path" if max(map(len, runs)) >= bars * 4 or np.percentile(smooth, 90) > p90 else "linear"

    seen = {}
    for rest in (0.0, 0.3, 0.39, 0.45, 0.6):
        for high in (0.9, 1.2, 2.0):
            for beats in (1, 4, 6, 7, 8, 9, 20):
                dev = lambda k, n: high if 100 <= k < 100 + beats else rest                                # noqa: E731
                want = _decision(60, dev)
                assert told(dev, 240) == want, (rest, high, beats)
                seen.setdefault((rest, want), 0)
    assert (0.45, "path") in seen and (0.39, "linear") in seen                      # the percentile decides between them


def test_the_align_description_says_what_fixed_arguments_do(monkeypatch):
    """With one of them a null range is the default range, no free DTW; start and ratio together are the line itself."""
    from types import SimpleNamespace

    class Seen(Exception):
        pass

    def stop(*args):
        raise Seen(args[-1])

    monkeypatch.setattr(align.io, "probe", lambda p: {"duration_sec": 120.0})
    monkeypatch.setattr(align, "for_file", lambda *a, **k: SimpleNamespace(n=12, times=np.arange(12)))
    monkeypatch.setattr(align, "fixed_line", stop)
    meta = synth.meta_for(120, 60)
    with pytest.raises(Seen) as e:
        align.run_align(None, meta, None, None, "auto", tempo_ratio_range=None, fixed=align.parse_fixed(meta, offset_sec=0))
    assert e.value.args[0] == align.DEFAULT_RATIO_RANGE
    text = _align_text()
    assert "고정 인자를 하나라도 주면 null도 기본 범위" in text and "시작과 비율을 모두 고정하면 auto는 언제나 직선" in text


def test_auto_follows_a_path_that_stays_off_the_line_for_two_bars():
    """In a long render a path that is off by a beat and a half for one bar is a slip of the path; off for more than two
    bars it is the recording that moved, however long the rest of the render is."""
    for beats, want in ((4, "linear"), (6, "linear"), (10, "path"), (14, "path")):
        assert _decision(60, lambda k, n: 1.5 * (100 <= k < 100 + beats)) == want, beats


@pytest.mark.parametrize("twice", [False, True])
def test_a_segment_that_fits_two_places_is_marked(tmp_path, twice):
    """The recording plays the segment's music once or twice: only a segment that fits elsewhere just as well is marked
    ambiguous."""
    d = tmp_path / "in"
    rend = synth.write_wav(d / "r.wav", synth.song(CH8, 120, tail=1.0))
    meta = synth.write_json(d / "r.json", synth.meta_for(120, 8, wav="r.wav"))
    other = [["C3", "D4"], ["E2", "B3"], ["A4", "F3"], ["D4", "G2"], ["B3", "F3"], ["C4", "D4"], ["E4", "F3"],
             ["A3", "B3"]]
    orig = synth.write_wav(d / "o.wav", synth.song(CH8 + (CH8 if twice else other), 120, lead=1.0, tail=1.0))
    res = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"),
                            segments=[{"render_from_sec": 0.0, "render_to_sec": 16.0}])
    seg, = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))["segments"]
    assert seg["ambiguous"] is twice


# ---------------------------------------------------------------- the time map outside its table, long files

def test_notes_before_and_after_the_aligned_bars_keep_the_tempo(tmp_path):
    """An align result may cover fewer bars than the score. Notes outside them are placed by carrying the tempo on, not on
    the edge of the table."""
    meta = synth.write_json(tmp_path / "r.json", synth.meta_for(120, 8))
    bars = [{"measure": i + 1, "render_start_sec": 2.0 * i, "render_end_sec": 2.0 * i + 2, "orig_start_sec": 5 + 2.2 * i,
             "orig_end_sec": 7.2 + 2.2 * i} for i in range(2, 6)]
    al = synth.write_json(tmp_path / "al.json", {"schema": "mabiear.align/1", "mapping_used": "linear", "offset_sec": 5.0,
                                                 "tempo_ratio": 1.1, "measures": bars})
    tmap = scorenotes.build_map(None, None, None, None, str(meta), str(al))
    for bar in (1, 2, 3, 6, 7, 8):
        assert float(tmap.sec(384 * (bar - 1) + 96)) == pytest.approx(5 + 2.2 * (bar - 1) + 0.55, abs=1e-3), bar
        assert tmap.span(384 * (bar - 1), 192) == pytest.approx((5 + 2.2 * (bar - 1), 6.1 + 2.2 * (bar - 1)), abs=1e-3)


def test_silent_and_unheard_notes_are_not_judged(tmp_path):
    """A note the score marks as silent, or writes at volume 0, is not looked for in the recording."""
    rows = [{"tick": 0, "len": 96, "pitch": 60, "vel": 12}, {"tick": 96, "len": 96, "pitch": 62, "vel": 12, "silent": True},
            {"tick": 192, "len": 96, "pitch": 64, "vel": 0},
            {"tick": 288, "len": 96, "pitch": 65, "vel": 1, "silent": False}]
    p = synth.write_json(tmp_path / "n.json", rows)
    notes, info = scorenotes.load_notes(p)
    assert [n["pitch"] for n in notes] == [60, 65] and info["skipped"]["silent"] == 2


def test_chroma_of_a_long_file_has_no_seams():
    """A long file is analysed in blocks. A chord that runs through a block's edge reads there as it does a few seconds
    earlier, and as in one piece."""
    import librosa

    t = np.arange(int(66 * SR)) / SR
    y = (0.2 * sum(np.sin(2 * np.pi * _hz(p) * t) for p in (36, 52, 55, 60))).astype(np.float32)
    c = chroma.compute(y, SR)
    whole = librosa.feature.chroma_cqt(y=y, sr=SR, hop_length=chroma.HOP)
    whole = whole / np.linalg.norm(whole, axis=0)
    inner = (c.times > 2) & (c.times < 64)
    assert np.min(np.sum(c.unit * whole[:, :c.n], axis=0)[inner]) > 0.999


# ---------------------------------------------------------------- vocal_agreement

def test_only_the_first_second_of_a_long_note_is_compared():
    """The lead holds a note for three seconds and the singer moves on after it began: what is sung later does not speak
    for or against the note's pitch. A voice that enters within the first second does."""
    tmap = scorenotes.build_map(120.0, 0.0, "4/4", 1, None, None)
    note = [{"tick": 0, "len": 576, "pitch": 72, "name": "C5"}]

    def heard(*sung):
        doc = vocal.run_vocal_agreement([{"on": a, "off": b, "pitch": p} for a, b, p in sung], note, tmap, [], None, None)
        t = doc["total"]
        return t["voice_heard"], t["agree"]
    assert heard((0.0, 0.9, 60.0)) == (1, 1)
    assert heard((0.8, 2.0, 62.0)) == (1, 0)
    assert heard((1.3, 2.5, 62.0)) == (0, 0)
    assert heard((1.3, 2.5, 60.0)) == (0, 0)


# ---------------------------------------------------------------- stem_chords

def _tones(midis, sec, gains=None):
    t = np.arange(int(round(sec * SR))) / SR
    env = np.minimum(1, t / 0.01) * np.minimum(1, (sec - t) / 0.01)
    return 0.15 * env * sum(g * np.sin(2 * np.pi * _hz(p) * t) for p, g in zip(midis, gains or [1.0] * len(midis)))


def _chords(tmp_path, parts, **kw):
    p = synth.write_wav(tmp_path / "c.wav", np.concatenate(parts).astype(np.float32))
    return server.tool_stem_chords([str(p)], 120, 0.0, **kw)["result"]["measures"]


def test_the_key_decides_between_two_chords_that_fit_alike(tmp_path):
    """D with both thirds sounding, the major one a little stronger: in C major it is Dm (the major third is outside the
    key), in D major it is D."""
    y = [_tones((50, 57, 62, 65, 66, 69), 4.0, (1, 1, 1, .9, 1, 1))]
    got = {k: [m["chord"] for m in _chords(tmp_path, y, key=k, qualities=["maj", "min"])] for k in ("C major", "D major")}
    assert got == {"C major": ["Dm", "Dm"], "D major": ["D", "D"]}


def test_the_downbeat_names_a_bar_that_two_chords_share(tmp_path):
    """Two-beat bars of C then F#, and of F# then C, equally loud and long: each bar takes the name of its first beat."""
    c, f = _tones((48, 60, 64, 67), 0.5), _tones((54, 58, 61, 66), 0.5)
    ms = _chords(tmp_path, [c, f, f, c, c, f, f, c], time_signature="2/4", key="C# minor", qualities=["maj", "min"])
    assert [m["chord"] for m in ms] == ["C", "F#", "C", "F#"]
    ms = _chords(tmp_path, [c, f, f, f, c, c], time_signature="3/4", key="C# minor", qualities=["maj", "min"])
    assert [m["chord"] for m in ms] == ["F#", "C"]                          # against two beats it does not decide


def test_a_file_that_ends_on_a_beat_keeps_that_beat():
    """A file cut at the end of its n-th beat holds a whole number of samples, so it can be a fraction of a sample short
    of n beats: it still has n. One that ends 10 ms early has n - 1."""
    for bpm in (150, 140, 110, 95, 77, 63):
        beat = 60 / bpm
        for n in (4, 20, 63, 64, 401):
            assert chords.whole_units(int(n * beat * SR) / SR, beat) == n, (bpm, n)
            assert chords.whole_units(n * beat - 0.01, beat) == n - 1, (bpm, n)


# ---------------------------------------------------------------- structure_repeats

def test_a_bar_of_residue_is_no_copy_of_the_bar_it_leaks_from(tmp_path):
    """What a separation leaves of the first four bars, far under the song's level, has the same harmony but is an empty
    passage: no copy is suggested. The same bars played quietly are a copy."""
    form = CH8[:4]
    other = [["D4", "F3", "A3"], ["E4", "G4", "B3"], ["B3", "D4", "E4"], ["C4", "D4", "G4"]]
    for db, copied in ((-15, True), (-28, True), (-42, False), (-55, False)):
        y = np.concatenate([synth.song(form + other, 120), 10 ** (db / 20) * synth.song(form, 120), synth.silence(0.5)])
        p = synth.write_wav(tmp_path / f"s{-db}.wav", y)
        R = server.tool_structure_repeats([str(p)], 120, 0.0, thresholds={"chroma": 0.9, "mfcc": 0.6})["result"]
        assert any(e["target"][0] >= 9 for e in R["copy_map"]) is copied, (db, R["copy_map"])


def test_a_transposed_copy_must_fit_clearly_better_than_the_untransposed_one():
    """Bars whose chords look alike when moved (diminished chords, bare fifths) are no transposed copy. A real
    transposition fits clearly better than the bars as they stand."""
    n, on = 8, np.ones(8, dtype=bool)

    def kinds(plain, moved):
        S = np.full((12, n, n), 0.2)
        S[0], S[3] = plain, moved
        return {(x["kind"], x["transpose"]) for x in structure.find_runs(S, np.zeros((n, n)), on, 0.85, 0.6, 4)}
    assert kinds(0.60, 0.95) == {("transposed", 3)}
    assert kinds(0.84, 0.92) == {("transposed", 3)}
    assert kinds(0.84, 0.87) == set()
    assert kinds(0.93, 0.94) == {("harmony", 0)}


# ---------------------------------------------------------------- stem_melody_notes

def _raw(pitch, up=0.0, down=0.0, conf=0.9, frames=20):
    return {"pitch": pitch, "sal": (down, 1.0, up), "confidence": conf, "octave_reasons": [], "octave_ambiguous": False,
            "source": "salience", "f0": 0, "f1": frames}


def test_a_note_far_from_the_line_moves_only_to_an_octave_that_sounds():
    """A line around C5: a note an octave off moves to the line when that octave is about as strong in the sound; when it
    is not there, or the note lies within the line's reach, the note stays."""
    line = [_raw(p) for p in (72, 74, 71, 72, 76)]
    for note, want in ((_raw(60, up=0.8), 72), (_raw(60, up=0.3), 60), (_raw(60, down=0.9), 60), (_raw(65, up=0.9), 65),
                       (_raw(84, down=0.8), 72), (_raw(84, down=0.3), 84), (_raw(79, down=0.9), 79)):
        before, raw = note["pitch"], [*(dict(x) for x in line), note]
        moved = melody.register_pass(raw)
        assert raw[-1]["pitch"] == want and moved == (want != before), (before, note)
        assert [x["pitch"] for x in raw[:-1]] == [72, 74, 71, 72, 76]
        assert raw[-1]["octave_ambiguous"] is (want != before)


# ---------------------------------------------------------------- stem_melody_notes, method "ridge"

def _lead(midi, sec, amp=0.25):
    t = np.arange(int(sec * SR)) / SR
    y = sum(g * np.sin(2 * np.pi * (k + 1) * _hz(midi) * t) for k, g in enumerate((1.0, .8, .6, .5, .4, .3, .25, .2)))
    return amp * y * np.minimum(1, t / 0.01) * np.minimum(1, np.maximum(0, (sec - t) / 0.03))


def _solo(tmp_path, parts, sec, **kw):
    """parts: [(start sec, signal)] -> the notes of the ridge method at 120 BPM, bar 1 from 0.5 s, and the counts."""
    y = 10 ** (-50 / 20) * np.random.default_rng(5).standard_normal(int(sec * SR))
    for s, x in parts:
        a = int(round(s * SR))
        y[a:a + x.size] += x
    p = synth.write_wav(tmp_path / "solo.wav", y.astype(np.float32))
    R = server.tool_stem_melody_notes(str(p), 120.0, 0.5, method="ridge", range_low=48, range_high=96, **kw)["result"]
    return [(n["tick"], n["length_ticks"], n["pitch"]) for n in R["notes"]], R["counts"]


@pytest.mark.parametrize("low", [50, 55, 58])
def test_a_held_note_goes_on_through_a_louder_low_tone(tmp_path, low):
    """The solo holds a note for two seconds while the accompaniment leaks a louder low tone over the middle of it: the
    line stays one held note, it is not struck again where the low tone starts. When the solo really stops there, the
    note ends and the low tone does not extend it."""
    before, after = [(0.5, _lead(76, 0.45)), (1.0, _lead(79, 0.45))], [(3.5, _lead(74, 0.45)), (4.0, _lead(76, 0.45))]
    leak = (2.25, 1.5 * _lead(low, 0.5))
    notes, counts = _solo(tmp_path, [*before, (1.5, _lead(76, 1.95)), *after, leak], 5.0)
    assert notes == [(0, 96, 76), (96, 96, 79), (192, 384, 76), (576, 96, 74), (672, 96, 76)] and counts["held_over"] == 1
    notes, counts = _solo(tmp_path, [*before, (1.5, _lead(76, 0.72)), *after, leak], 5.0)
    assert notes == [(0, 96, 76), (96, 96, 79), (192, 144, 76), (576, 96, 74), (672, 96, 76)] and counts["held_over"] == 0


def test_triplets_land_on_the_triplet_grid_only_when_asked(tmp_path):
    """A beat of eighth-note triplets between straight eighths: with ``triplets`` each onset goes to the nearer of the two
    grids, without it to the 16th grid."""
    beats = [0, 48, 96, 128, 160, 192, 240, 288]
    pitches = [72, 74, 76, 77, 79, 76, 74, 72]
    parts = [(0.5 + t / 192, _lead(p, 0.95 * (e - t) / 192)) for t, e, p in zip(beats, [*beats[1:], 384], pitches)]
    notes, _ = _solo(tmp_path, parts, 3.0, triplets=True)
    assert [(t, p) for t, _, p in notes] == list(zip(beats, pitches))
    notes, _ = _solo(tmp_path, parts, 3.0)
    assert [t for t, _, _ in notes] == [0, 48, 96, 120, 168, 192, 240, 288]
