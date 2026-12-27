"""The octave of a bass note from its partials (the stage's higher and low_body rows): what the draft does with them, and
a line of octave leaps that the tracker read on one pitch, through the stage's own tests."""
import numpy as np
import pytest
import soundfile as sf

from conftest import steady_beats
from punchstrip_draft import bass as B
from punchstrip_draft import detectors as DET
from punchstrip_draft import report as REP
from punchstrip_draft.grid import build_grid
from test_draft_detectors import sibling_mabiear  # noqa: F401  (fixture)

SR = 22050
Q = .5                          # 120 bpm


def _grid(n_bars=4):
    beats, downbeats = steady_beats(bpm=120.0, n=n_bars * 4 + 8, bpb=4)
    return build_grid(beats, downbeats, [], (n_bars * 4 + 8) * Q + 1, auto_rephase=False)


def test_the_report_counts_the_notes_moved_up():
    g = _grid()
    for rows, want in (([{"higher": True}, {}], "내린 음 0, 올린 음 1"), ([{}, {}], "내린 음 0")):
        _, x = _run(g, [(0, .4, 28), (.5, .9, 40)], rows)
        assert DET.report_lines(None, {"bass-octave": x})[0] == ["bass-octave: 한 옥타브 " + want]


def _run(g, spec, rows, voiced=.9, on=("bass-octave",), attacks=(), reasons=()):
    """spec: [(t0, t1, pitch)] from the start of bar 1; rows: per note its test row."""
    t = g.bars[0].start
    raw = {"notes": [{"t0": t + a, "t1": t + b, "pitch": p, "octave_reasons": []} for a, b, p in spec]}
    notes = [B.place(g, t + a, t + b, p, vel=90, tags=["LOW_NOTE"] if p <= B.LOW_NOTE else []) for a, b, p in spec]
    det = {"attacks": [{"t": x, "pitch": 28 if i in attacks else None} for i, (x, _) in enumerate(B.cells_of(g))],
           "octave": [{"lower": False, "lean": False, "third": False, "both": False, **r} for r in rows],
           "octave_reasons_interp": [list(reasons)] * len(rows)}
    out, info = B.apply_detectors(g, notes, raw, det, [voiced] * len(g.bars), on)
    return sorted(out, key=lambda n: n.tick), info["bass-octave"]


@pytest.mark.parametrize("voiced", [.9, .2])
def test_a_note_the_stage_reads_higher_moves_up_in_any_bar(voiced):
    g = _grid()
    out, x = _run(g, [(0, .4, 28), (.5, .9, 40), (1, 1.4, 40)], [{"higher": True}, {"higher": True}, {}], voiced)
    assert [n.pitch for n in out] == [40, 52, 40]
    assert ["OCTAVE_RAISED" in n.tags for n in out] == ["OCTAVE_AMBIGUOUS" in n.tags for n in out] == [True, True, False]
    assert "LOW_NOTE" not in out[0].tags
    assert (x["raised"], x["would_raise"], x["lowered"]) == (2, 2, 0)
    out, x = _run(g, [(0, .4, 28)], [{"higher": True}], voiced, on=())
    assert out[0].pitch == 28 and "OCTAVE_RAISED" not in out[0].tags and (x["raised"], x["would_raise"]) == (0, 1)


def test_a_low_note_read_from_its_body_moves_down_in_a_poorly_voiced_bar_only():
    g = _grid()
    spec, rows = [(0, .4, 40), (.5, .9, 40), (1, 1.4, 52)], [{"low_body": True}, {"lean": True}, {"low_body": True}]
    out, x = _run(g, spec, rows, voiced=.2)
    assert [n.pitch for n in out] == [28, 28, 52] and x["lowered"] == 2         # its leaning neighbour follows it
    out, x = _run(g, spec, rows, voiced=.9)
    assert [n.pitch for n in out] == [40, 40, 52] and x["lowered"] == 0


@pytest.mark.parametrize("key,want", [("higher", 52), ("low_body", 28)])
def test_a_body_that_runs_past_the_note_is_not_used(key, want):
    """An attack the bass detector adds cuts the note: its body was read over the next sound."""
    g = _grid()
    row = {key: True, "body_end": g.bars[0].start + .4}
    out, _ = _run(g, [(0, .5, 40)], [row], voiced=.2, on=("bass", "bass-octave"))
    assert out[0].pitch == want
    out, _ = _run(g, [(0, .5, 40)], [row], voiced=.2, on=("bass", "bass-octave"), attacks=(2,))
    assert [n.pitch for n in out] == [40, 28] and "ATTACK_ADDED" in out[1].tags


def test_octave_leaps_read_on_the_low_pitch_come_back(sibling_mabiear, tmp_path):
    """Low and high in turn, the low string's first partial ringing on under the high note, all read on the low pitch: the
    high notes move up, the low ones stay, in well voiced and in poorly voiced bars."""
    detect, _ = sibling_mabiear
    g = _grid()
    t0, step, low = g.bars[0].start, .25, 33
    hz = lambda p: 440 * 2 ** ((p - 69) / 12)                                 # noqa: E731
    t = np.arange(int(step * SR)) / SR
    env = np.clip(np.minimum(t, step - t) / .005, 0, 1)
    tone = lambda p, h: sum(a * np.sin(2 * np.pi * (k + 1) * hz(p) * t) for k, a in enumerate(h))    # noqa: E731
    y = np.concatenate([.2 * env * (tone(low + 12, (1, .5, .3)) + .5 * tone(low, (1,)) if i % 2 else tone(low, (1, .7, .5, .35, .25)))
                        for i in range(8)])
    first = max(t0, 0.0)
    y = np.r_[np.zeros(int(first * SR)), y, np.zeros(SR)] + 1e-4 * np.random.default_rng(5).standard_normal(int(first * SR) + len(y) + SR)
    sf.write(tmp_path / "b.wav", y.astype(np.float32), SR, subtype="FLOAT")
    spec = [(first - t0 + i * step, first - t0 + (i + 1) * step - .005, low) for i in range(8)]
    rows = detect.octave_tests(detect.bass_signal(tmp_path / "b.wav"), [(t0 + a, p, t0 + b) for a, b, p in spec])
    for voiced in (.9, .2):
        out, x = _run(g, spec, rows, voiced)
        assert [n.pitch for n in out] == [low, low + 12] * 4 and x["raised"] == 4, rows


def _warned(g, notes):
    flags = B.bar_flags(g, notes, {"notes": []}, None)
    return [sum(d[k] for d in flags) for k in ("amb", "amb_moved")], "BASS_OCTAVE_AMBIGUOUS" in REP.bass_light(flags, 1, 1)[1]


@pytest.mark.parametrize("row,voiced", [({"higher": True}, .9), ({"lower": True}, .2)])
def test_a_moved_note_is_counted_and_raises_no_warning(row, voiced):
    """The count of doubtful notes names every note the tool moved; the warning is for what is still open: a note that the
    spectral check doubts by itself, or that is listed for review."""
    g = _grid()
    spec = [(i * .5, i * .5 + .4, 40) for i in range(4)]
    out, x = _run(g, spec, [row] * 4, voiced)
    assert x["raised"] + x["lowered"] == 4 and all("OCTAVE_AMBIGUOUS" in n.tags for n in out)
    assert _warned(g, out) == ([4, 4], False)
    out, _ = _run(g, spec, [row] * 4, voiced, reasons=["sub_octave_energy"])
    assert _warned(g, out) == ([4, 0], True)
    out, _ = _run(g, spec, [{"third": True}] * 2 + [row] * 2, .2 if "lower" in row else .4)
    assert _warned(g, out) == ([4, 2], True)
