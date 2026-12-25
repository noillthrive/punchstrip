"""What silence, a nearly silent bass and a held note must give:
- a nearly silent bass does not steer the chord, and silence gives no chords (stem_chords);
- the last whole bar is not lost to a float floor (stem_chords);
- a held bass note counts in every bar it sounds in (stem_bass_notes measure_roots);
- a measure silent on one side does not hide behind a high chroma score (compare_renders, chroma_compare)."""
from __future__ import annotations

import numpy as np
import pytest
import soundfile as sf

from mabiear import chords, chroma, report, server, stems

SR = 22050
QUALS = list(chords.QUALITIES)


def tone(y, t0, t1, p, amp=1.0, sr=SR):
    z = y[int(sr * t0):int(sr * t1)]
    dt = np.arange(len(z)) / sr
    w = 2 * np.pi * 440 * 2 ** ((p - 69) / 12) * dt
    z[:] += amp * (.48 * np.sin(w) + .14 * np.sin(2 * w) + .06 * np.sin(3 * w)) * np.clip(
        80 * np.minimum(dt, t1 - t0 - dt), 0, 1)


# C C C Dm Dm Dm (2 s bars at 120 BPM) over the bass C2 E2 G2 D2 F2 A2: with a full bass the bass prior names
# inversions (that is the design); with a bass that is only a residue the chords must be those of no bass at all.
SPEC = [([60, 64, 67], 36), ([60, 64, 67], 40), ([60, 64, 67], 43), ([62, 65, 69], 38), ([62, 65, 69], 41),
        ([62, 65, 69], 45)]


@pytest.fixture(scope="module")
def keys_bass(tmp_path_factory):
    d = tmp_path_factory.mktemp("qb")
    y, b = np.zeros(12 * SR), np.zeros(12 * SR)
    for i, (ps, low) in enumerate(SPEC):
        tone(b, 2 * i, 2 * i + 1.97, low)
        for p in ps:
            tone(y, 2 * i, 2 * i + 1.97, p, 1 / 3)
    sf.write(d / "keys.wav", y, SR)
    return d, b


def _chords(keys, bass_path, bpm=120):
    doc = chords.analyse_chords([keys], [], bass_path, bpm, 0, 4, 4, 1, None, QUALS, (48, 76), 3, True)
    return doc, [(m["chord"], m["bass"]) for m in doc["measures"]]


def _write(d, name, y):
    f = d / f"{name}.wav"
    sf.write(f, y, SR, subtype="FLOAT")
    return f


def test_attenuated_bass_equals_no_bass(keys_bass):
    d, b = keys_bass
    _, none = _chords(d / "keys.wav", _write(d, "zero", b * 0))
    doc, att = _chords(d / "keys.wav", _write(d, "att80", b * 1e-4))      # 80 dB down: -86 dBFS
    assert [c for c, _ in none] == ["C", "C", "C", "Dm", "Dm", "Dm"]
    assert att == none                                 # steered by the residue it reads C Em Gsus4 Dm F Asus4
    assert all(bn is None for _, bn in att)
    assert doc["counts"]["bass_gated_beats"] == 24


def test_bass_residue_in_part_of_the_song(keys_bass):
    d, b = keys_bass
    b2 = b.copy()
    b2[6 * SR:] *= 10 ** (-45 / 20)            # loud bass in bars 1-3, a residue 45 dB down in bars 4-6 (-48 dBFS)
    _, res = _chords(d / "keys.wav", _write(d, "rel45", b2))
    _, full = _chords(d / "keys.wav", _write(d, "full", b))
    assert res[:3] == full[:3]                 # a real bass still steers
    assert res[3:] == [("Dm", None)] * 3       # steered by the residue: Dm F Asus4 with bass names D F A


def test_silence_gives_no_chords(keys_bass, tmp_path):
    d, b = keys_bass
    z = _write(tmp_path, "silence", np.zeros(12 * SR))
    for bass in (None, _write(tmp_path, "bass", b)):
        doc = chords.analyse_chords([z], [], bass, 120, 0, 4, 4, 1, None, QUALS, (48, 72), 3, True)
        assert [m["chord"] for m in doc["measures"]] == ["N"] * 6   # not six chords and 18 placed notes
        assert doc["placements"] == []


def test_exact_length_keeps_its_last_bar(tmp_path):
    y = np.zeros(8 * SR)
    tone(y, 0, 8, 60)
    f = _write(tmp_path, "eight", y)
    doc = chords.analyse_chords([f], [], None, 150, 0, 4, 4, 1, None, QUALS, (48, 72), 3, True)
    assert doc["grid"]["beats"] == 20 and doc["grid"]["measures"] == 5       # a float floor gives 19 beats, 4 measures
    assert chords.whole_units(8.0, 0.4) == 20 and chords.whole_units(7.99, 0.4) == 19


def test_grid_measure_of_on_a_barline():
    g = stems.Grid(120, 0.0, 4, 4, 1)
    assert g.measure_of(383.99999999999994) == 2 and g.measure_of(383.9) == 1


def test_measure_roots_count_a_held_note_in_every_bar():
    # E2 held from bar 1 into bar 3 (ticks 0-670), then a short G2: bar 2 has a root, bar 3 is E
    notes = [{"tick": 0, "len": 670, "pitch": 40, "name": "E2", "strength_db": -3.0},
             {"tick": 672, "len": 84, "pitch": 43, "name": "G2", "strength_db": -3.0}]
    roots = {x["measure"]: x for x in stems.measure_roots(notes, 384)}
    assert sorted(roots) == [1, 2]
    assert roots[2]["root"] == "E" and roots[2]["held_in"] == 1
    notes = [{"tick": 0, "len": 1060, "pitch": 40, "name": "E2", "strength_db": -3.0},
             {"tick": 1072, "len": 84, "pitch": 43, "name": "G2", "strength_db": -3.0}]
    roots = {x["measure"]: x for x in stems.measure_roots(notes, 384)}
    assert [roots[m]["root"] for m in (1, 2, 3)] == ["E", "E", "E"]


def test_stem_bass_notes_held_note_roots(tmp_path):
    y = np.zeros(10 * SR)
    for a, b, p in [(.1, 5.54, 40), (5.56, 5.97, 43)]:
        tone(y, a, b, p)
    f = _write(tmp_path, "held", y)
    r = stems.analyse_bass(f, 120, 0, 4, 4, 16, 1, 12, 23, 71, 0)
    roots = {x["measure"]: x["root"] for x in r["measure_roots"]}
    assert roots.get(2) == "E" and roots.get(3) == "E"       # counted where it starts: no bar 2, bar 3 = G


def _meta(n, step=2.0):
    return {"measures": [dict(measure=i + 1, start_sec=i * step, end_sec=(i + 1) * step,
                              beats=[i * step + j * step / 4 for j in range(4)]) for i in range(n)]}


def test_one_sided_silence_is_reported(tmp_path):
    rng = np.random.default_rng(10)
    a = np.zeros(12 * SR)
    for i, p in enumerate([60, 62, 64, 65, 67, 69, 71, 72]):
        tone(a, i * .5, i * .5 + .45, p)
    for i, p in enumerate([67, 65, 64, 62, 60, 62, 64, 65, 67, 69, 71, 72, 74, 72, 71, 69]):
        tone(a, 4 + i * .5, 4 + i * .5 + .45, p)
    a[2 * SR:4 * SR] = rng.normal(0, .1, SR * 2) * np.exp(-9 * (np.arange(2 * SR) / SR % .25))   # percussion bar 2
    b = a.copy()
    b[2 * SR:4 * SR] = 0                                                                        # lost in B
    fa, fb = _write(tmp_path, "a", a), _write(tmp_path, "b", b)
    meta = _meta(6)
    res = chroma.run_compare_renders(fa, meta, fb, meta, meta["measures"], .5, .25, 6)
    row = {x["measure"]: x for x in res["measures"]}
    assert row[2]["score"] > 0.95                         # the chroma score alone hides it
    assert row[2]["one_sided_silence"] == "b"
    assert [x["one_sided_silence"] for m, x in row.items() if m != 2] == [None] * 5
    assert res["one_sided_silence"] == [{"measure": 2, "b_measure": 2, "silent": "b"}]
    lines = server.silence_lines(res["one_sided_silence"], {"a": "A", "b": "B"})
    assert lines == ["B만 무음인 마디 1개(크로마 점수와 따로 봄): 2"]
    # both silent is not one-sided
    assert chroma.one_sided(1.0, 0.95, "a", "b") is None and chroma.one_sided(0.0, 0.95, "a", "b") == "b"


def test_silence_includes_time_outside_recording(tmp_path):
    y = np.zeros(4 * SR)
    tone(y, 0, 4, 60)
    full = _write(tmp_path, "full", y)
    short = _write(tmp_path, "short", y[:int(2.05 * SR)])
    meta = _meta(2)
    ab = chroma.run_compare_renders(full, meta, short, meta, meta["measures"], .5, .25, 2)
    assert ab["one_sided_silence"] == [{"measure": 2, "b_measure": 2, "silent": "b"}]

    c = chroma.for_file(short)
    for start, end in [(-2, 0), (2.05, 4)]:
        assert chroma.silent_share(c, start, end) == 1
    assert chroma.silent_share(c, -1.95, .05) == pytest.approx(.975)
    assert chroma.silent_share(c, 2, 4) == pytest.approx(.975, abs=1 / SR)
    assert chroma.silent_share(c, .1, 2.1) < chroma.SILENT_SHARE
    # Exactly 10% audio remains. Subtracting the bar start from 2.2 can put it just over 10%.
    edge = chroma.for_file(_write(tmp_path, "edge", y[:int(2.2 * SR)]))
    assert chroma.one_sided(chroma.silent_share(edge, 2, 4), 0, "a", "b") == "a"
    assert chroma.one_sided(chroma.silent_share(edge, 1.99, 3.99), 0, "a", "b") is None
    # A silent lead-in aligned before the first sample is silent on both sides.
    lead = _write(tmp_path, "lead", np.r_[np.zeros(2 * SR), y[:2 * SR]])
    align = {"measures": [dict(measure=i + 1, orig_start_sec=t, orig_end_sec=t + 2)
                          for i, t in enumerate((-2, 0))]}
    result = chroma.run_chroma_compare(lead, meta, full, align, meta["measures"], .5, .25, 2)
    assert result["one_sided_silence"] == []


def test_report_lists_one_sided_silence():
    ab = {"mean_score": 0.9, "bottom": [], "measures": [], "one_sided_silence": [
        {"measure": 2, "b_measure": 2, "silent": "b"}]}
    md, summary = report.build("t", {"ab": ab}, {"ab": "x"})
    assert "B만 무음인 마디 1개" in md and summary["ab_one_sided_silence"] == 1
