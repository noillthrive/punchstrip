"""Octave leaps that the pitch tracker read as one pitch: the boundary stays although the level is even, and a held note
that pYIN broke up is still one note."""
import json

import numpy as np
import pytest
import soundfile as sf

from conftest import SR, hz
from punchstrip_draft import bass as B
from punchstrip_draft import features as FE
from punchstrip_draft import models
from punchstrip_draft import pipeline as PL
from punchstrip_draft.grid import build_grid
from test_draft_detectors import sibling_mabiear  # noqa: F401  (fixture)
from test_pipeline import _paths, _write_mix, mocked  # noqa: F401  (fixture)

E8 = 0.25                       # an eighth note at 120 bpm
LOW, HIGH = 33, 45              # A1 and the A above it


def _line(pitches, step=E8, sr=SR, fade=0.01, damp=0.0):
    """One sound without a gap or a new attack: the pitch of each step, cross-faded, each pitch at the same level.
    damp: how fast the partials die away over the whole line (the higher ones faster), as in a held string."""
    n = round(len(pitches) * step * sr)
    t = np.arange(n) / sr
    y = np.zeros(n)
    for p in set(pitches):
        gate = (np.array(pitches)[np.minimum((t / step).astype(int), len(pitches) - 1)] == p).astype(float)
        k = round(fade * sr)
        gate = np.convolve(np.pad(gate, k, mode="edge"), np.ones(k) / k, mode="same")[k:-k]
        tone = sum(np.sin(2 * np.pi * h * hz(p) * t) / h * np.exp(-damp * h * t) for h in range(1, 13))
        y += gate * tone / np.sqrt(np.mean(tone[:sr] ** 2))
    return 0.1 * y


def _read_as(pitch, n, step=E8, t0=0.0):
    """What mabi-ear gives for n touching steps that it hears on one pitch."""
    return [{"t0": t0 + i * step, "t1": t0 + (i + 1) * step, "pitch": pitch, "onset": True, "confidence": 0.8} for i in range(n)]


def _split(y, raw, **kw):
    env, hop = FE.bass_envelope(y.astype(np.float32), SR)
    raw = [{**n, "tone_change": c} for n, c in zip(raw, FE.tone_changes(y, raw))]
    return B.split_repeats(raw, env, hop, "split", gap=0.06, **kw)


def test_octave_leaps_at_an_even_level_are_notes_of_their_own():
    y, raw = _line([LOW, HIGH] * 40), _read_as(LOW, 80)
    env, hop = FE.bass_envelope(y.astype(np.float32), SR)
    # the level alone does not show them: without the tone they are one note of 20 seconds
    assert max(B._rise(env, hop, n["t0"]) for n in raw[1:]) < B.STYLE_RISE
    assert len(B.split_repeats(raw, env, hop, "split", gap=0.06)[0]) == 1
    notes, merged, kept = _split(y, raw)
    assert [n["t0"] for n in notes] == [n["t0"] for n in raw] and (merged, kept) == (0, 79)


@pytest.mark.parametrize("damp", [0.0, 0.05])
def test_a_held_note_in_pieces_stays_one_note(damp):
    """Also while its upper partials die away before the lower ones."""
    notes, merged, kept = _split(_line([LOW] * 80, damp=damp), _read_as(LOW, 80))
    assert len(notes) == 1 and notes[0]["t1"] == 20.0 and (merged, kept) == (79, 0)


HELD = [(kind, p, width) for kind in ("opens", "brightens") for p in (29, 33, 38, 43) for width in (0.022, 0.008, 0.003)]


def _held(kind, p, width, sr=SR):
    """One note of a second, the same wave throughout and the same level: in its middle a filter opens over it or its upper
    partials grow, within `width` seconds."""
    t = np.arange(sr) / sr
    z = 0.5 + 0.5 * np.tanh((t - 0.5) / width)
    k = np.arange(1, 9)[:, None]
    h = 1 / k / np.sqrt(1 + (k / (1.3 + 7 * z)) ** 8) if kind == "opens" else 1 / k * (1 + (k - 1) ** 1.8 * z * 0.2)
    return 0.2 * (h / np.sqrt(np.sum(h ** 2, axis=0)) * np.sin(2 * np.pi * hz(p) * k * t)).sum(axis=0)


@pytest.mark.parametrize("kind,p,width", HELD)
def test_a_held_note_whose_tone_changes_is_one_note(kind, p, width):
    """Read as two pieces of one pitch; alone, and in the middle of a passage of real leaps."""
    y = _held(kind, p, width)
    assert len(_split(y, _read_as(p, 2, step=0.5))[0]) == 1
    leaps = _line([p, p + 12] * 8)
    y = np.r_[leaps, y, leaps]
    raw = _read_as(p, 16) + _read_as(p, 2, step=0.5, t0=4.0) + _read_as(p, 16, t0=5.0)
    starts = [n["t0"] for n in _split(y, raw)[0]]
    assert 4.5 not in starts and [s for s in starts if s < 4 or s > 5] == [n["t0"] for n in raw if n["t0"] < 4 or n["t0"] > 5]


def test_a_held_note_whose_tone_changes_is_one_note_to_the_real_tracker(tmp_path, sibling_mabiear):  # noqa: F811
    """The pieces are the tracker's own; the last one is often the end of the sound."""
    stems = sibling_mabiear.stems if hasattr(sibling_mabiear, "stems") else __import__("mabiear.stems", fromlist=["stems"])
    g = build_grid(np.arange(0, 16, 0.5), np.arange(0, 16, 2), [], 16)
    pieces = 0
    for kind, p, width in HELD[1::3]:
        f = tmp_path / f"{kind}{p}.wav"
        y = np.pad(_held(kind, p, width).astype(np.float32), (SR // 2, SR // 2))
        sf.write(str(f), y, SR, subtype="FLOAT")
        raw = stems.bass_notes_sec(f)
        pieces += len(raw["notes"])
        for n, c in zip(raw["notes"], FE.tone_changes(y, raw["notes"])):
            n["tone_change"] = c
        env, hop = FE.bass_envelope(y, SR)
        assert len(B.build(g, raw, env, hop)[0]) == 1, (kind, p, raw["notes"])
    assert pieces >= 14                                                       # there was something to join


@pytest.mark.parametrize("p", [29, 33, 38, 43])
@pytest.mark.parametrize("line,read", [((0, 12), 0), ((12, 0), 0), ((0, 12), 12), ((12, 0), 12)])
def test_one_plain_leap_is_two_notes_without_a_passage(p, line, read):
    """Whichever of the two octaves the tracker reads."""
    y = _line([p + d for d in line], step=0.5, fade=0.0015)
    raw = _read_as(p + read, 2, step=0.5)
    env, hop = FE.bass_envelope(y.astype(np.float32), SR)
    assert len(B.split_repeats(raw, env, hop, "split", gap=0.06)[0]) == 1
    assert len(_split(y, raw)[0]) == 2


def _pairs(changes, step=E8):
    return [{**n, "tone_change": c} for n, c in zip(_read_as(LOW, len(changes) + 1, step), [None, *changes])]


def test_a_pair_is_no_evidence_for_itself():
    """A leap that is not plain on both sides needs other leaps near it: 40 % of the other measured pairs."""
    kept = lambda ch, **kw: B.split_repeats(_pairs(ch, **kw), np.zeros(4000), 0.0116, "split", gap=0.06)[2]       # noqa: E731
    half, held = [B.LEAP_FULL_DB - 6, B.LEAP_FULL_DB - 6 - B.LEAP_DB], [1.0, 0.0]
    assert kept([half]) == 0 and kept([half] * 2) == 2
    assert kept([half] + [held] * 9) == 0
    assert kept([half] * 4 + [held] * 6) == 0                  # 3 of the 9 others
    assert kept([half] * 5 + [held] * 6) == 5                  # 4 of 10
    assert kept([[a - 0.1, b] for a, b in [half] * 8]) == 0     # not far enough apart
    assert kept([half] * 8 + [held] * 60) == 0                  # a passage of its own would do; here it is one with the rest


@pytest.mark.parametrize("full,bare,notes", [(0, 0, 2), (-0.1, 0, 1), (0, 0.1, 1), (9, -9, 2)])
def test_a_plain_leap_has_all_odd_partials_on_one_side_and_none_on_the_other(full, bare, notes):
    raw = _pairs([[B.LEAP_FULL_DB + full, B.LEAP_BARE_DB + bare]])
    assert len(B.split_repeats(raw, np.zeros(4000), 0.0116, "split", gap=0.06)[0]) == notes


def test_partials_that_are_not_there_say_nothing():
    """A tone of one partial becomes one of three, or ends inside the window: no odd partial that left or came with the
    even ones beside it."""
    t = np.arange(SR) / SR
    wave = lambda *h: 0.1 * sum(a * np.sin(2 * np.pi * hz(LOW) * k * t) for k, a in enumerate(h, 1))       # noqa: E731
    grows = np.where(t < 0.5, wave(1), wave(1, 0.5, 0.33))
    ends = np.where(t < 0.55, wave(1, 0.5, 0.33, 0.25, 0.2, 0.17), 0.0)
    for y, end in ((grows, 1.0), (ends, 0.62)):
        raw = _read_as(LOW, 2, step=0.5)
        raw[1]["t1"] = end
        c = FE.tone_changes(y, raw)[1]
        assert c is None or c[0] - c[1] < B.LEAP_DB / 2, c


@pytest.mark.parametrize("p", [29, 33, 38, 43])
def test_the_end_of_a_sound_is_no_leap(p):
    """A tone whose odd partials are weak stops while its last piece still runs: the spectrum of the edge is not read."""
    t = np.arange(SR) / SR
    w = 0.1 * sum(a * np.sin(2 * np.pi * hz(p) * k * t) for k, a in {1: 0.1, 2: 1, 4: 0.5, 6: 0.33}.items())
    for periods in np.arange(1.1, 5, 0.3):
        end = 0.5 + FE.TONE_POST[0] + periods / hz(p)
        raw = _read_as(p, 2, step=0.5)
        raw[1]["t1"] = end + 1.5 / hz(p)
        c = FE.tone_changes(np.where(t < end, w, 0.0), raw)[1]
        assert c is None or c[0] - c[1] < B.LEAP_DB, (periods, c)


def test_leaps_and_a_held_note_in_one_song_are_told_apart():
    y = _line([LOW, HIGH] * 40 + [LOW] * 80)
    notes, _, _ = _split(y, _read_as(LOW, 160))
    assert len([n for n in notes if n["t0"] < 19.9]) == 80
    assert not [n for n in notes if n["t0"] > 20.0]


def test_one_plain_leap_among_held_notes_is_a_note_of_its_own():
    notes, _, _ = _split(_line([LOW] * 40 + [HIGH] + [LOW] * 40), _read_as(LOW, 81))
    assert [n["t0"] for n in notes] == [0.0, 10.0, 10.25]


def test_a_change_off_the_grid_is_no_attack():
    """The limit is one of distance: a boundary this far from the cell merges, at the limit it stays."""
    y, raw = _line([LOW, HIGH] * 40), _read_as(LOW, 80)
    off = [B.ON_GRID + 0.01 if i % 8 == 3 else B.ON_GRID for i in range(80)]
    notes, merged, _ = _split(y, [{**n, "off_grid": d} for n, d in zip(raw, off)])
    assert merged == 10 and [n["t0"] for n in notes] == [n["t0"] for i, n in enumerate(raw) if i % 8 != 3]


@pytest.mark.parametrize("late,notes", [(0.0, 80), (0.3, 80), (-0.3, 80), (0.45, 1)])
def test_the_distance_to_the_grid_is_counted_in_cells(late, notes):
    """The same leaps, all of them `late` cells away from the grid of the song."""
    g = build_grid([i * 0.5 for i in range(1, 60)], [i * 2.0 + 0.5 for i in range(15)], [], 30.0)
    t0 = g.cell_time(1, 0)
    late *= (g.bars[1].end - g.bars[1].start) / g.bars[1].cells
    raw = [{**n, "tone_change": [0.0, -30.0] if i else None} for i, n in enumerate(_read_as(LOW, 80, t0=t0 + late))]
    assert B.build(g, {"notes": raw}, np.zeros(4000), 0.01)[1]["merged_same_pitch"] == 80 - notes


def test_the_manifest_still_joins_a_passage_of_leaps():
    notes, _, _ = _split(_line([LOW, HIGH] * 40), _read_as(LOW, 80), overrides=[(0.0, 10.0, "merge")])
    assert len([n for n in notes if n["t0"] < 9.9]) == 1 and len([n for n in notes if n["t0"] >= 9.9]) == 40


def test_a_change_of_level_is_no_change_of_tone():
    y = _line([LOW] * 8)
    y[len(y) // 2:] *= 0.1
    assert max(c[0] - c[1] for c in FE.tone_changes(y, _read_as(LOW, 8)) if c is not None) < 1.0


def test_no_number_where_nothing_can_be_compared():
    y = _line([LOW] * 8)
    raw = _read_as(LOW, 4) + _read_as(LOW + 2, 1, t0=1.0)
    raw.append({"t0": 1.25, "t1": 1.28, "pitch": LOW + 2})                    # shorter than two periods after its attack
    ch = FE.tone_changes(y, raw)
    assert ch[0] is None and ch[4] is None and ch[5] is None and None not in ch[1:4]
    assert FE.tone_changes(y, []) == []
    assert FE.tone_changes(y, raw[3::-1])[::-1][1:] == ch[1:4]                 # any order of the notes, the same pairs


@pytest.fixture
def leaping(mocked, monkeypatch):  # noqa: F811
    """The mocked run with a bass stem that leaps an octave every eighth and a tracker that hears one low pitch."""
    separate, ear, n = models.separate, PL.run_ear, 240

    def stems(mix, d, *a, **kw):
        r = separate(mix, d, *a, **kw)
        y = np.pad(_line([LOW, HIGH] * (n // 2), sr=44100), (round(0.5 * 44100), 0))
        y = np.pad(y, (0, max(0, sf.info(str(d / "bass.wav")).frames - len(y))))
        sf.write(str(d / "bass.wav"), np.c_[y, y].astype(np.float32), 44100, subtype="FLOAT")
        return r

    def run_ear(paths, croot, d, job):
        r = ear(paths, croot, d, job)
        return dict(r, notes=_read_as(LOW, n, t0=0.5)) if job["task"] == "bass_raw" else r
    monkeypatch.setattr(models, "separate", stems)
    monkeypatch.setattr(PL, "run_ear", run_ear)
    return n


def _run(tmp_path, mix):
    return PL.run(mix, tmp_path / "out", _paths(tmp_path), PL.Options(quiet=True, n_excerpts=1))["roles"]["bass"]


def test_the_whole_run_keeps_the_leaps(leaping, tmp_path):
    r = _run(tmp_path, _write_mix(tmp_path / "song.wav"))
    assert r["raw_notes"] == leaping and r["merged_same_pitch"] == 0 and r["notes"] >= leaping - 2


def test_a_damaged_tone_result_is_computed_again(leaping, tmp_path):
    mix = _write_mix(tmp_path / "song.wav")
    good = _run(tmp_path, mix)
    f = next((tmp_path / "cache").glob("*/bass_tone-*")) / "result.json"
    f.write_text(json.dumps({"changes": [9.0]}), encoding="utf-8")
    assert _run(tmp_path, mix) == good
    assert len(json.loads(f.read_text(encoding="utf-8"))["changes"]) == leaping


@pytest.mark.parametrize("res,fits", [({"changes": [None, [9.0, -1]]}, True), ({"changes": [None]}, False),
                                      ({"changes": [None, 9.0]}, False), ({"changes": [None, [9.0]]}, False),
                                      ({"changes": [None, [9.0, None]]}, False), ({"changes": "ab"}, False),
                                      ({"changes": None}, False), ({"changes": [None, "9"]}, False), ({}, False), ([1, 2], False)])
def test_a_tone_result_has_two_numbers_or_none_per_note(tmp_path, res, fits):
    assert (PL._tone_ok(2)(tmp_path, res) is None) == fits
