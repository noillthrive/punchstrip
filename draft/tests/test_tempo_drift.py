"""A steady meter whose tempo moves a little keeps its meter: where the detected downbeats are evenly spaced, no bar of
another length is written and the barlines follow them. Bars that really are shorter or longer are still found. Every song
here is made up: beat and downbeat times from a tempo curve, on the tracker's 20 ms frames where the test says so."""

import numpy as np
import pytest

from punchstrip_draft import grid as G
from punchstrip_draft import manifest as MF
from punchstrip_draft import report as RP

CURVES = {"up": lambda x: x, "down": lambda x: -x, "up_then_down": lambda x: 1 - abs(2 * x - 1)}


def sound(g):
    """What holds for every grid: the tempo segments follow each other without a hole or an overlap, and so do the bars."""
    for a, b in zip(g.segments, g.segments[1:]):
        assert b["start"] == a["end"] and a["start"] < a["end"], (a, b)
    assert g.segments[-1]["start"] < g.segments[-1]["end"]
    assert g.segments[0]["start"] == 0 and g.bars[0].start <= 0 < g.bars[0].end and g.bars[-1].end >= g.segments[-1]["end"] - 1e-3
    for a, b in zip(g.bars, g.bars[1:]):
        assert b.start == pytest.approx(a.end, abs=1e-6) and b.tick == a.tick + a.ticks and a.start < a.end
    return g


BUILD = G.build_grid


def build_grid(*a, **k):
    return sound(BUILD(*a, **k))


@pytest.fixture(autouse=True)
def every_grid_is_sound(monkeypatch):
    monkeypatch.setattr(G, "build_grid", build_grid)            # the ones corrected_grid builds too


def drifting(curve, pct, beat, bpb, bars=56, short=None, pickup=0, spread=None, seed=7):
    """-> (beats, downbeats, end, beats in every bar). The tempo moves by `pct` % along the curve. short: {bar number:
    beats}. pickup: beats before the first downbeat. spread: seconds of tracking error, then 20 ms frames."""
    counts = [(short or {}).get(n, bpb) for n in range(1, bars + 1)]
    total, t, i, beats, first = sum(counts) + pickup, 0.35, 0, [], []
    for n, c in enumerate(([pickup] if pickup else []) + counts):
        if n or not pickup:
            first.append(len(beats))
        for _ in range(c):
            beats.append(t)
            t += beat / (1 + pct / 100 * CURVES[curve](i / total))
            i += 1
    beats = np.array(beats)
    if spread is not None:
        beats = np.round((beats + np.random.default_rng(seed).normal(0, spread, len(beats))) / 0.02) * 0.02
    return beats, beats[first], t, counts


def other_bars(g):
    """[(start, beats)] of the bars that do not have the song's length."""
    return [(b.start, b.cells // g.meter.k) for b in g.bars if b.cells != g.meter.bpb * g.meter.k]


def off(g, downbeats):
    """The farthest a downbeat lies from a barline, in seconds."""
    return max(min(abs(b.start - d) for b in g.bars) for d in downbeats)


def follows(g, downbeats, tol=0.07):
    assert off(g, downbeats) < tol
    g.check_tempo()


@pytest.mark.parametrize("spread", [None, 0.008])
@pytest.mark.parametrize("beat,bpb,ts", [(0.5, 4, "4/4"), (0.6, 2, "6/8")])
@pytest.mark.parametrize("pct", [2, 3, 4])
@pytest.mark.parametrize("curve", CURVES)
def test_a_drift_leaves_the_meter_alone(curve, pct, beat, bpb, ts, spread):
    beats, down, end, _ = drifting(curve, pct, beat, bpb, spread=spread)
    thirds = [b + k * beat / 3 for b in beats for k in range(3)] if ts == "6/8" else beats
    g = build_grid(beats, down, thirds, end)
    assert g.meter.ts == ts and other_bars(g) == []
    follows(g, down, 0.07 if spread is None else 0.1)
    assert not [e for e in g.events if e["type"] in ("odd_bar", "rephase", "downbeat_mismatch")]
    tempos = [s["bpm_quarter"] for s in g.segments]
    assert 2 <= len(tempos) <= 8 and 0.3 * pct < 100 * (max(tempos) / min(tempos) - 1) < pct + 0.5


@pytest.mark.parametrize("curve", CURVES)
@pytest.mark.parametrize("bpb,beats_in,beat", [(4, 2, 0.5), (4, 3, 0.45), (3, 2, 0.5)])
def test_a_real_short_bar_inside_a_drift_is_found_where_it_is(curve, bpb, beats_in, beat):
    beats, down, end, _ = drifting(curve, 3, beat, bpb, short={27: beats_in}, spread=0.008)
    g = build_grid(beats, down, beats, end)
    assert [n for _, n in other_bars(g)] == [beats_in]
    assert other_bars(g)[0][0] == pytest.approx(down[26], abs=0.1)
    assert [e["type"] in ("odd_bar", "rephase") for e in g.events if "cells" in e] == [True]        # and it is asked about
    follows(g, down, 0.1)


@pytest.mark.parametrize("beats_in,ts", [(3, "9/8"), (4, "12/8")])
@pytest.mark.parametrize("curve", CURVES)
def test_a_real_long_bar_inside_a_drift_in_six_eight(curve, beats_in, ts):
    beats, down, end, _ = drifting(curve, 3, 0.6, 2, short={27: beats_in}, spread=0.008)
    g = build_grid(beats, down, [b + k * 0.2 for b in beats for k in range(3)], end)
    assert g.meter.ts == "6/8" and off(g, down) < 0.1
    # two bars' worth of beats without a downbeat between them are two bars
    assert [b.ts for b in g.bars if b.ts != "6/8"] == ([ts] if beats_in % 2 else [])


def test_a_bar_with_one_beat_more_inside_a_drift():
    beats, down, end, _ = drifting("up", 3, 0.5, 4, short={27: 5}, spread=0.008)
    g = build_grid(beats, down, beats, end)
    assert [n for _, n in other_bars(g)] == [5]
    follows(g, down)


def test_a_pickup_before_a_drift():
    beats, down, end, _ = drifting("up_then_down", 3, 0.5, 4, pickup=2, spread=0.008)
    g = build_grid(beats, down, beats, end)
    assert other_bars(g) == []
    follows(g, down)
    assert g.bars[0].start <= 0 and g.bars[1].start == pytest.approx(down[0], abs=0.07)


def test_a_downbeat_that_is_missing_or_one_too_many_does_not_break_the_run():
    beats, down, end, _ = drifting("up", 4, 0.5, 4, spread=0.008)
    heard = np.sort(np.append(np.delete(down, 20), beats[4 * 35 + 2]))
    g = build_grid(beats, heard, beats, end)
    assert other_bars(g) == []
    follows(g, down)


def test_downbeats_that_slip_and_come_back_inside_a_drift_leave_the_barlines():
    beats, down, end, _ = drifting("up", 3, 0.5, 4, bars=72)
    heard = np.array([beats[4 * k + 1] if 30 <= k < 41 else d for k, d in enumerate(down)])
    g = build_grid(beats, heard, beats, end)
    assert other_bars(g) == []
    follows(g, down)
    assert any(e["type"] == "downbeat_mismatch" for e in g.events)              # and the report says where


def steady(bars, beat=0.5, bpb=4, short=None):
    return drifting("up", 0, beat, bpb, bars, short)


@pytest.mark.parametrize("short", [None, {30: 2}])
@pytest.mark.parametrize("spread,seed", [(None, 0), (0.008, 1), (0.008, 2), (0.012, 3)])
def test_a_grid_the_downbeats_agree_with_is_not_touched(spread, seed, short, monkeypatch):
    """The rule speaks only where the grid leaves evenly spaced downbeats."""
    beats, down, end, _ = drifting("up", 0, 0.5, 4, 56, short, spread=spread, seed=seed)
    g = build_grid(beats, down, beats, end)
    monkeypatch.setattr(G, "_follow", lambda segs, *a: segs)
    assert g.as_dict() == build_grid(beats, down, beats, end).as_dict()
    assert not any(s.get("follows_downbeats") for s in g.segments)


def test_what_counts_as_evenly_spaced():
    def runs(down, beat=0.5, bpb=4):
        segs = [{"start": -1e9, "end": 1e9, "beat_sec": beat, "folded_from": None}]
        return [(r.n[-1], round(r.start, 2), round(r.end, 2)) for r in G.even_runs(down, segs, bpb)]
    at = lambda *steps: list(np.cumsum([1.0, *steps]))                          # noqa: E731
    assert runs(at(*[2.0] * 8)) == [(8, 1.0, 17.0)]
    assert runs(at(*[2.0] * 7)) == []                                           # too short to say anything
    assert runs(at(*[2.0, 2.07] * 6))[0][0] == 12                               # the tracker's spread
    assert runs(at(*[2.0] * 10, 1.0, *[2.0] * 10)) == [(10, 1.0, 21.0), (10, 22.0, 42.0)]           # a 2/4 bar
    assert runs(at(*[2.0] * 10, 1.875, *[2.0] * 10)) == [(10, 1.0, 21.0), (10, 22.88, 42.88)]       # a 15/16 bar
    assert runs(at(*[2.0] * 10, *[1.6] * 10)) == [(10, 1.0, 21.0)]              # a tempo that jumps ends the run
    assert runs(at(*[2.0 * 0.995 ** k for k in range(40)]))[0][0] == 40         # one that moves does not
    assert runs(at(*[2.0] * 10, 4.0, *[2.0] * 10)) == [(22, 1.0, 45.0)]         # one downbeat missing
    assert runs(at(*[1.0] * 20)) == []                                          # half bars are not bars


@pytest.mark.parametrize("mark", [{"folded_from": 2.0}, {"override": True}])
@pytest.mark.parametrize("more", [[], [1.0, 1.0]])
def test_a_run_ends_where_the_beat_level_changes(mark, more):
    """Also when one downbeat too many stands right before that place."""
    segs = [{"start": -1e9, "end": 21.5, "beat_sec": 0.5, "folded_from": None},
            {"start": 21.5, "end": 1e9, "beat_sec": 0.5, "folded_from": None, **mark}]
    down = np.cumsum([1.0, *[2.0] * 10, *(more or [2.0]), *[2.0] * 10])         # 21.0, (22.0), 23.0, ...
    assert [(r.start, r.end) for r in G.even_runs(down, segs, 4)] == [(1.0, 21.0), (23.0, 43.0)]
    segs[0]["end"] = segs[1]["start"] = 22.5
    assert [(r.start, r.end) for r in G.even_runs(down, segs, 4)] == [(1.0, 21.0), (23.0, 43.0)]


def corrected(beats, down, end, **grid):
    base = build_grid(beats, down, beats, end)
    m = MF.validate({"grid": grid})
    return base, MF.corrected_grid(m, base, beats, down, beats, end)


def uneven_song():
    """4/4 throughout; the tempo drifts and between bars 21 and 31 the tracker's downbeats are too uneven for the rule."""
    beats, down, end, _ = drifting("up_then_down", 4, 0.5, 4, bars=48)
    heard = down.copy()
    heard[20:32] += np.array([.11, -.1, .1, -.1, .12, -.1, .1, -.12, .1, -.1, .1, -.1])
    return beats, down, heard, end


def test_the_manifest_holds_the_meter_over_a_range_of_bars(monkeypatch):
    beats, down, end, _ = drifting("up", 4, 0.5, 4, bars=48)
    monkeypatch.setattr(G, "_contradicts", lambda *a: False)                    # as if the downbeats were too uneven
    base = build_grid(beats, down, beats, end)
    assert other_bars(base) or off(base, down) > 0.15                           # the constant tempos leave the song
    _, g = corrected(beats, down, end, meter_holds=[{"bars": [1, len(base.bars)]}])
    assert other_bars(g) == []
    follows(g, down)


def test_a_held_range_removes_the_false_bar_and_leaves_the_bars_outside_alone(monkeypatch):
    p, q = 0.6, 0.576                                    # 4 % faster from bar 21 to bar 32, the change inside a bar
    beats, down, t = [], [], 0.35
    for n in range(48):
        for k in range(4):
            beats.append(t)
            if k == 0:
                down.append(t)
            t += q if 82 <= 4 * n + k < 126 else p
    monkeypatch.setattr(G, "_contradicts", lambda *a: False)
    base = build_grid(beats, down, beats, t + 0.45 * p)
    first = {round(b.start, 4) for b in base.bars[:12]} | {round(b.start, 4) for b in base.bars[40:]}
    _, g = corrected(np.array(beats), np.array(down), t + 0.45 * p, meter_holds=[{"bars": [16, 38]}])
    assert other_bars(g) == [] and len(g.bars) == len(base.bars)
    assert first <= {round(b.start, 4) for b in g.bars}
    follows(g, down)


def test_uneven_downbeats_need_the_manifest_and_get_it():
    beats, down, heard, end = uneven_song()
    base, g = corrected(beats, heard, end, meter_holds=[{"bars": [18, 36]}])
    assert other_bars(g) == [] and off(g, down) < 0.13


def test_a_held_range_that_contradicts_the_recording_is_warned_about():
    """A real 2/4 bar in the range: the meter is held as asked, and the report names the bars whose downbeats disagree."""
    beats, down, end, _ = steady(56, short={32: 2})
    base = build_grid(beats, down, beats, end)
    odd = [b.n for b in base.bars if b.ts == "2/4"]
    assert len(odd) == 1 and not any(e["type"] == "downbeat_mismatch" for e in base.events)
    _, g = corrected(beats, down, end, meter_holds=[{"bars": [20, 45]}])
    assert all(b.ts == "4/4" for b in g.bars[19:44])
    e = [e for e in g.events if e["type"] == "downbeat_mismatch"]
    assert e and e[0]["bar"] in range(31, 36) and e[0]["bar_end"] >= 44


def test_a_named_bar_and_a_shifted_bar_1_inside_a_drift():
    beats, down, end, _ = drifting("up", 4, 0.5, 4)
    base, g = corrected(beats, down, end, meter_changes=[{"bar": 24, "ts": "4/4"}])
    assert other_bars(g) == [] and [e["bar"] for e in g.events if e["type"] == "manifest_meter"] == [24]
    assert [b.start for b in g.bars] == pytest.approx([b.start for b in base.bars])
    _, g = corrected(beats, down, end, meter_changes=[{"bar": 24, "ts": "2/4"}])
    assert [b.n for b in g.bars if b.ts != "4/4"] == [24]
    assert off(g, beats[96::4]) > 0.4 and max(min(abs(b.start - x) for x in beats) for b in g.bars[24:-2]) < 0.05
    _, g = corrected(beats, down, end, bar1_shift_beats=1)
    assert other_bars(g) == []
    follows(g, beats[1::4])


def outside_stays(base, g, ranges):
    """Every barline of the automatic grid that is more than a bar away from the ranges is one of `g`."""
    full = max(b.end - b.start for b in base.bars)
    spans = [base.bar_span(*r) for r in ranges]
    far = [b.start for b in base.bars if all(b.start < a - full or b.start > z + full for a, z in spans)]
    starts = np.array([b.start for b in g.bars])
    assert far and max(float(np.min(np.abs(starts - t))) for t in far) < 1e-3
    return far


def drift_with_a_short_bar():
    beats, down, end, _ = drifting("up", 3, 0.5, 4, bars=72, short={36: 2}, spread=0.008)
    return beats, down, end, (30, 44)


def steady_with_a_long_bar():
    beats, down, end, _ = steady(72, short={36: 5})
    return beats, down, end, (30, 44)


def a_short_bar_before_the_range():
    beats, down, end, _ = steady(72, short={27: 2})
    return beats, down, end, (31, 44)


def a_short_bar_behind_the_range():
    beats, down, end, _ = steady(72, short={47: 2})
    return beats, down, end, (30, 44)


def a_run_that_begins_long_after_the_jump():
    """Uneven downbeats lie between the new tempo and its first even run; the ranges lie among them."""
    beats, down, end, _ = drifting("up", 3, 0.5, 4, bars=30)
    t, more = end, []
    for i in range(4 * 45):
        more.append(t)
        t += 0.7 * (1 - 0.0003 * i)
    more = np.array(more)
    late = more[::4].copy()
    late[2:18] += 0.13 * (-1.0) ** np.arange(16)
    return np.concatenate([beats, more]), np.concatenate([down, late]), t, (36, 41)


def a_tempo_that_jumps(p, q):
    def song():
        beats = np.cumsum([0.35] + [p] * 119 + [q] * 120)
        return beats, beats[::4], float(beats[-1] + q), (26, 36)
    return song


@pytest.mark.parametrize("song", [drift_with_a_short_bar, steady_with_a_long_bar, a_short_bar_before_the_range,
                                  a_short_bar_behind_the_range, a_run_that_begins_long_after_the_jump,
                                  a_tempo_that_jumps(0.6, 0.42), a_tempo_that_jumps(0.42, 0.6)])
def test_the_bars_outside_a_held_range_stay(song):
    """Whatever the recording has inside the range or near it."""
    beats, down, end, r = song()
    base, g = corrected(beats, down, end, meter_holds=[{"bars": list(r)}])
    far = outside_stays(base, g, [r])
    assert far[0] < base.bars[r[0] - 1].start and far[-1] > base.bars[r[1] - 1].end             # on both sides
    t0, t1 = base.bar_span(*r)
    assert all(b.ts == "4/4" for b in g.bars if b.start > t0 - 0.1 and b.end < t1 - 1.5)        # and the range is held


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("ranges", [[[10, 20], [21, 30]], [[10, 20], [22, 35]], [[5, 9], [12, 20], [21, 26], [40, 60]],
                                    [[1, 12], [13, 72]]])
def test_ranges_side_by_side_and_apart(ranges, seed, monkeypatch):
    """Downbeats with the tracker's spread: `sound` looks at the edges of every range."""
    monkeypatch.setattr(G, "_contradicts", lambda *a: False)
    beats, down, end, _ = drifting("up", 0, 0.5, 4, bars=72, spread=0.012, seed=seed)
    base, g = corrected(beats, down, end, meter_holds=[{"bars": r} for r in ranges])
    assert other_bars(g) == other_bars(base) == [] and len(g.bars) == len(base.bars)
    follows(g, down, 0.1)


def test_ranges_between_even_runs():
    """Even runs reach into both ranges and lie between them; downbeats too uneven for the rule lie inside the ranges."""
    beats, down, end, _ = drifting("up", 4, 0.5, 4, bars=72)
    heard = down.copy()
    for i in (13, 14, 15, 16, 30, 31, 32, 33):
        heard[i] += 0.11 * (-1) ** i
    _, g = corrected(beats, heard, end, meter_holds=[{"bars": [10, 20]}, {"bars": [26, 37]}])
    assert other_bars(g) == []
    follows(g, down, 0.12)


@pytest.mark.parametrize("p,q", [(0.6, 0.4), (0.4, 0.6), (0.5, 0.45)])
@pytest.mark.parametrize("rest", np.arange(0, 4, 0.25))
def test_a_run_stands_on_its_own_barlines(p, q, rest):
    """Behind a segment of another tempo, wherever its first barline lies against the bars before it."""
    beats = np.concatenate([np.arange(0.0, 20 * p, p), 20 * p + rest * p + q * np.arange(41)])
    first = 20 * p + rest * p
    segs = [dict(start=-1e9, end=first, beat_sec=p, first_downbeat=0.0, folded_from=None),
            dict(start=first, end=1e9, beat_sec=q, first_downbeat=first, folded_from=None, _run=True, _join=True)]
    bars, _ = G._draw(segs, beats, first + 4 * q * np.arange(10), G.forced_meter(p, "4/4"), first + 40 * q)
    starts = np.array([b.start for b in bars])
    assert all(np.min(np.abs(starts - first - 4 * q * k)) < 1e-6 for k in range(1, 10))
    assert all(a.end == pytest.approx(b.start) for a, b in zip(bars, bars[1:]))
    assert sum(b.cells != bars[0].cells for b in bars) <= 1             # at most one bar takes up the rest


@pytest.mark.parametrize("at", range(12, 20))
def test_a_short_bar_right_before_a_run_leaves_the_run_on_its_barlines(at):
    p, k = 0.5, 4
    counts = [2 if n == at else k for n in range(20)]
    down = np.cumsum([0.0] + counts) * p
    first = float(down[-1])
    down = np.concatenate([down, first + k * p * np.arange(1, 12)])
    segs = [dict(start=-1e9, end=first, beat_sec=p, first_downbeat=0.0, folded_from=None),
            dict(start=first, end=1e9, beat_sec=p, first_downbeat=first, folded_from=None, _run=True, _join=True)]
    beats = np.arange(0.0, down[-1], p)
    bars, _ = G._draw(segs, beats, down, G.forced_meter(p, "4/4"), float(down[-1]))
    starts = np.array([b.start for b in bars])
    assert all(np.min(np.abs(starts - t)) < 1e-6 for t in down[20:-1])
    assert sum(b.cells != bars[0].cells for b in bars) == 1


@pytest.mark.parametrize("more", [{"tempo_bpm": 120}, {"tempo_bpm": 60}, {"meter": "4/4"},
                                  {"bar1_shift_beats": 2}, {"auto_rephase": False},
                                  {"tempo_fold": [{"bars": [44, 48], "factor": 1}]}])
def test_a_held_range_with_the_other_entries(more):
    beats, down, heard, end = uneven_song()
    _, g = corrected(beats, heard, end, meter_holds=[{"bars": [18, 36]}], **more)
    line = beats[2::4] if "bar1_shift_beats" in more else down
    assert other_bars(g) == [] and off(g, line) < 0.13
    g.check_tempo()


@pytest.mark.parametrize("bar", [10, 25, 42])
def test_a_named_bar_before_in_and_behind_a_held_range(bar):
    """meter_changes wins over the range, on the bar it names."""
    beats, down, heard, end = uneven_song()
    _, g = corrected(beats, heard, end, meter_holds=[{"bars": [18, 36]}], meter_changes=[{"bar": bar, "ts": "2/4"}])
    assert g.bars[bar - 1].ts == "2/4" and [b.n for b in g.bars[:bar] if b.ts != "4/4"] == [bar]
    assert max(min(abs(b.start - x) for x in beats) for b in g.bars[1:-1]) < 0.13


@pytest.mark.parametrize("bpb,beats_in,beat", [(4, 2, 0.36), (4, 2, 0.5), (4, 1, 0.5), (5, 2, 0.45), (2, 1, 0.6)])
def test_one_bar_is_no_range(bpb, beats_in, beat):
    """2/4 and 1/4 in 4/4, 2/4 in 5/4, 3/8 in 6/8: one bar says nothing about where the meter goes on."""
    beats, down, end, _ = steady(56, beat, bpb, {32: beats_in})
    thirds = [b + k * beat / 3 for b in beats for k in range(3)] if bpb == 2 else beats
    base = build_grid(beats, down, thirds, end)
    odd = [b.n for b in base.bars if b.cells != base.meter.bpb * base.meter.k]
    for n in (odd[0], 20):
        with pytest.raises(MF.ManifestError) as e:
            MF.corrected_grid(MF.validate({"grid": {"meter_holds": [{"bars": [n, n]}]}}), base, beats, down, thirds, end)
        assert f"grid.meter_holds[0]: 마디 하나({n})" in str(e.value) and "넓힌 범위" in str(e.value)
    for a in range(odd[0] - 3, odd[0] + 1):                                     # the shortest ranges that are one
        for z in (a + 1, a + 2):
            MF.corrected_grid(MF.validate({"grid": {"meter_holds": [{"bars": [a, z]}]}}), base, beats, down, thirds, end)


@pytest.mark.parametrize("bpb", [2, 3, 4, 5, 7])
def test_a_held_run_has_two_barlines_or_more(bpb):
    """Whatever the times of the range are: a tempo needs two."""
    segs = [{"start": -1e9, "end": 1e9, "beat_sec": 0.5, "folded_from": None}]
    down = np.arange(0.0, 40.0, bpb * 0.5)
    for t0 in np.arange(9.0, 12.0, 0.25):
        for length in np.arange(0.25, 9.0, 0.25):
            for heard in (down, down[down < t0], down[:0]):
                r = G._held_run(heard, segs, bpb, t0, t0 + length)
                assert len(r.n) == len(r.t) >= 2 and min(np.diff(r.n)) > 0 and min(np.diff(r.t)) > 0
                assert all(b > a and n > m for (m, a), (n, b) in zip(G._knots(r), G._knots(r)[1:]))


RANGES = {"grid.tempo_fold": {"factor": 1}, "grid.meter_holds": {}, "lead.octave": {"shift": 12},
          "lead.voice": {"use": "upper"}, "bass.octave": {"shift": 12}, "bass.repeats": {"mode": "merge"}, "reviewed": {}}


@pytest.mark.parametrize("bars", [(-2, 1), (1, 2), (0, 840), (4, 10), (900, 10 ** 30)])
@pytest.mark.parametrize("entry", RANGES)
def test_a_range_past_the_last_bar_is_a_manifest_problem(entry, bars):
    """It ends past the last bar, starts past it, or lies wholly past it (counted from the last bar)."""
    beats, down, end, _ = steady(56)
    base = build_grid(beats, down, beats, end)
    a, z = (len(base.bars) + x for x in bars)
    x = [dict(RANGES[entry], bars=[a, z])]
    key, _, kind = entry.partition(".")
    m = MF.validate({key: {kind: x} if kind else x})
    with pytest.raises(MF.ManifestError) as e:
        MF.corrected_grid(m, base, beats, down, beats, end)
    assert str(e.value).startswith(f"{entry}[0]: 마디 {a}-") and f"{len(base.bars)}마디)를 넘습니다" in str(e.value)
    assert len(str(e.value)) < 100


def test_a_named_bar_past_the_last_one_is_a_manifest_problem_and_a_long_count_is_not():
    """`bars` of meter_changes is a count: 'from here on' may be more than the song has left."""
    beats, down, end, _ = steady(56)
    with pytest.raises(MF.ManifestError) as e:
        corrected(beats, down, end, meter_changes=[{"bar": 60, "ts": "2/4"}])
    assert "60마디" in str(e.value)
    _, g = corrected(beats, down, end, meter_changes=[{"bar": 50, "ts": "2/4", "bars": 64}])
    assert {b.ts for b in g.bars[49:]} == {"2/4"}


@pytest.mark.parametrize("grid,says", [
    ({"meter_holds": [{"bars": [5, 3]}]}, "meter_holds[0]"),
    ({"meter_holds": {"bars": [3, 5]}}, "meter_holds"),
    ({"meter_holds": [{"bar": 3}]}, "meter_holds[0]"),
    ({"meter_holds": [{"bars": [3, 9]}, {"bars": [9, 12]}]}, "겹칩니다"),
    ({"meter_holds": [{"bars": [3, 9]}], "tempo_fold": [{"bars": [8, 12], "factor": 2}]}, "grid.tempo_fold[0]의 범위(8-12)와 겹칩니다"),
    ({"meter_holds": [{"bars": [50, 900]}]}, "meter_holds[0]"),
])
def test_a_range_that_cannot_be_held_is_a_manifest_problem(grid, says):
    beats, down, end, _ = steady(56)
    with pytest.raises(MF.ManifestError) as e:
        corrected(beats, down, end, **grid)
    assert says in str(e.value)


def from_the_start(first, pickup=0, seed=None, bars=40):
    """A steady song whose first beat lies `first` seconds into the recording. seed None: the downbeats after the first
    one are heard 40 ms early up to the twelfth; else every downbeat is off by chance, never before the recording."""
    beats, down, end, _ = drifting("up", 0, 0.5, 4, bars, pickup=pickup)
    beats, down, end = beats - beats[0] + first, down - beats[0] + first, end - beats[0] + first
    if seed is None:
        down[1:12] -= 0.04
    else:
        down = np.maximum(down + np.random.default_rng(seed).normal(0, 0.012, len(down)), 0.0)
    return beats, down, end


@pytest.mark.parametrize("bars", [[1, 2], [1, 9], [1, 40], [2, 3], [2, 12], [2, 40], [3, 9]])
@pytest.mark.parametrize("seed", [None, 1])
@pytest.mark.parametrize("first,pickup", [(0.0, 0), (0.0005, 0), (0.004, 0), (0.02, 0), (0.04, 0), (0.0, 1), (0.02, 1), (0.02, 3)])
def test_a_range_at_the_start_keeps_bar_1_and_the_bar_numbers(first, pickup, seed, bars):
    """The first barline may lie a few ms inside the recording. The range's own barline there is not put before 0, where
    bar 1 would have no end, nor does the range begin one bar earlier or later than the bar it names."""
    beats, down, end = from_the_start(first, pickup, seed)
    base, g = corrected(beats, down, end, meter_holds=[{"bars": bars}])
    assert g.bars[0].end >= (1e-3 if bars[0] < 3 else 1e-15)           # from bar 3 on, bar 1 is the automatic one
    assert [b.start for b in g.bars[:14]] == pytest.approx([b.start for b in base.bars[:14]], abs=0.12)
    assert other_bars(g) == other_bars(base) == []


@pytest.mark.parametrize("shift", [-3, -2, -1, 1, 2, 3])
@pytest.mark.parametrize("bars", [[1, 9], [2, 12]])
@pytest.mark.parametrize("first,pickup", [(0.0, 0), (0.02, 0), (0.02, 1), (0.02, 2), (0.02, 3)])
def test_a_range_at_the_start_of_a_song_whose_bar_1_is_moved(first, pickup, bars, shift):
    beats, down, end = from_the_start(first, pickup)
    _, g = corrected(beats, down, end, meter_holds=[{"bars": bars}], bar1_shift_beats=shift)
    assert g.bars[0].end >= 1e-3
    assert off(g, down + 0.5 * shift + 2 * (down + 0.5 * shift < 0)) < 0.12


@pytest.mark.parametrize("rest", [1e-5, 1e-4, 4e-4, 6e-4, 2e-3, 0.02])
@pytest.mark.parametrize("back", [0, 1])
def test_a_range_that_ends_where_the_recording_ends(rest, back):
    """Of the segment behind the range less than a rounding step may be left."""
    beats, down, _ = from_the_start(0.3)
    end = float(down[-1]) + rest
    keep = beats < end
    base = build_grid(beats[keep], down, beats[keep], end)
    n = len(base.bars)
    _, g = corrected(beats[keep], down, end, meter_holds=[{"bars": [n - 9, n - back]}])
    assert g.segments[-1]["end"] == round(end, 3) and abs(len(g.bars) - n) <= 1


NEAR_0 = [-1e-3, -1e-6, 0.0, 1e-12, 1e-6, 2e-4, 5e-4, 1e-3, 1.5e-3, 0.02]     # where the first barline of a run lies


@pytest.mark.parametrize("at", NEAR_0)
def test_bar_1_of_an_automatic_run_holds_the_start_of_the_recording(at):
    """Bar 1 starts at 0 or before and ends after 0, however little of it lies inside the recording."""
    beats, down, end, _ = drifting("up", 4, 0.5, 4)
    to = at - G.even_runs(down, G.robust_segments(beats, down, 4)[0], 4)[0].start
    g = build_grid(beats + to, down + to, beats + to, end + to)
    fd = at + G._knots(G.even_runs(down, G.robust_segments(beats, down, 4)[0], 4)[0])[0][1] - down[0]
    beats, down, end = (x + to + at - fd for x in (beats, down, end))           # its fitted barline, not its downbeat
    g = build_grid(beats, down, beats, end)
    assert g.segments[0]["follows_downbeats"] and g.segments[0]["first_downbeat"] == pytest.approx(at, abs=1e-4)
    assert g.bars[0].start <= 0 < g.bars[0].end
    assert min(abs(b.start - at) for b in g.bars) < 1e-6 and len(g.bars) == 56 + (at > 1e-9)


@pytest.mark.parametrize("shift", [-5, -3, -1, 1, 2, 3, 4, 6])
@pytest.mark.parametrize("bars", [[1, 9], [2, 12]])
@pytest.mark.parametrize("at", [-0.03, 2e-4, 5e-4, 0.03])
def test_a_held_range_keeps_the_bar_numbers_of_a_grid_whose_bar_1_is_moved(at, bars, shift):
    """The barlines are compared with 0 where bar1_shift_beats puts them. at: a barline of the grid after the move."""
    beats, down, end, _ = drifting("up", 0, 0.5, 4, 40)
    to = at - down[0] - 0.5 * (shift % 4 or 4)
    keep = beats + to + 2 > -1e-9
    beats, down, end = beats[keep] + to + 2, (down + to + 2)[down + to + 2 > -1e-9], end + to + 2
    heard = down + 0.04 * np.where(np.arange(len(down)) % 2, -1, 1)
    base = build_grid(beats, down, beats, end)
    try:
        plain = build_grid(beats, down, beats, end, forced_ts="4/4", downbeat_shift_beats=shift)
    except G.BarOneError:                                       # moved by more than bar 1 is long: no grid to compare with
        plain = None
    g = build_grid(beats, np.maximum(heard, 0), beats, end, forced_ts="4/4", downbeat_shift_beats=shift,
                   meter_holds=[base.bar_span(*bars)])
    assert g.bars[0].start <= 0 < g.bars[0].end
    if plain:
        assert [b.start for b in g.bars[:14]] == pytest.approx([b.start for b in plain.bars[:14]], abs=0.12)


@pytest.mark.parametrize("first,t0,t1", [(0.0, 0.03, 2.0), (-0.01, 0.04, 1.99), (0.02, -2.03, -0.01), (0.02, -2.0, 0.0)])
def test_a_range_of_one_bar_at_the_start_keeps_the_bar_numbers(first, t0, t1):
    meter, beats = G.forced_meter(0.5, "4/4"), first + 0.5 * np.arange(1, 80)
    segs = [dict(start=-1e9, end=1e9, beat_sec=0.5, first_downbeat=first, folded_from=None)]
    bars, events = G._draw(segs, beats, beats[3::4], meter, 39.0)
    run = G.Run([0, 1], [t0, t1], [(0, t0), (1, t1)])
    held = G._with_ranges(segs, [run], bars, events, beats[3::4], 4, 39.0)
    got, _ = G._draw(held, beats, beats[3::4], meter, 39.0)
    assert got[0].start <= 0 < got[0].end and all(min(s["end"], 39.0) - max(s["start"], 0) > 1e-3 for s in held)
    assert [b.start for b in got] == pytest.approx([b.start for b in bars], abs=0.06)


@pytest.mark.parametrize("shift", [-1, 0, 1, 2, 3])
@pytest.mark.parametrize("t1", [-0.24, -0.01, 0.0, 4e-5, 9e-4, 0.01])
def test_a_range_that_ends_at_the_start_of_the_recording_leaves_no_segment_without_length(t1, shift, monkeypatch):
    """With bar 1 moved to the right its bar still reaches into the recording, but the tempo segment does not."""
    beats = 0.01 + 0.5 * np.arange(80)
    monkeypatch.setattr(G, "_held_run", lambda *a: G.Run([0, 1], [-2.49, t1]))
    g = build_grid(beats, beats[::5], beats, 39.9, forced_ts="5/4", downbeat_shift_beats=shift, meter_holds=[(-2.49, 0.01)])
    assert g.segments[-1]["end"] == 39.9 and {b.seg for b in g.bars} <= set(range(len(g.segments)))


@pytest.mark.parametrize("tail", [0.2, 0.5, 1.3])
@pytest.mark.parametrize("back", [None, 7, 3])
def test_a_folded_range_up_to_the_last_bar_leaves_no_segment_behind_the_recording(tail, back):
    """back None: the whole song is the range, and its grid is taken as it is."""
    beats, down, _, _ = steady(24)
    end = float(beats[-1]) + tail
    n = len(build_grid(beats, down, beats, end).bars)
    m = MF.validate({"grid": {"tempo_fold": [{"bars": [n - back if back else 1, n], "factor": 1}]}})
    base = build_grid(beats, down, beats, end)
    g = sound(MF.corrected_grid(m, base, beats, down, beats, end))
    assert g.segments[-1]["end"] == pytest.approx(end, abs=1e-3) and g.evidence["main_segment"] < len(g.segments)
    assert [b.start for b in g.bars] == [b.start for b in base.bars] and max(b.seg for b in g.bars) < len(g.segments)


@pytest.mark.parametrize("start,end", [(-1e9, 0.0), (-1e9, -0.3), (-1e9, 4e-5), (12.0, 12.0), (12.0, 11.9), (12.00001, 12.00004),
                                       (40.35, 1e9), (41.0, 1e9)])
def test_a_segment_without_length_is_refused(start, end):
    beats, down, stop, _ = steady(20)
    g = build_grid(beats, down, beats, stop)
    assert stop == pytest.approx(40.35)
    with pytest.raises(G.GridError) as e:
        G.sanity(g.bars, [*g.segments, dict(g.segments[0], start=start, end=end)], g.meter, stop)
    assert "템포 구간" in str(e.value)


@pytest.mark.parametrize("what", ["starts after 0", "ends early", "gap"])
def test_a_grid_that_leaves_a_part_of_the_recording_out_is_refused(what):
    beats, down, end, _ = steady(20)
    g = build_grid(beats, down, beats, end)
    G.sanity(g.bars, g.segments, g.meter, end)
    if what == "starts after 0":
        g.bars = g.bars[1:]
    elif what == "ends early":
        g.bars = g.bars[:-1]
    else:
        g.bars[7].start += 0.005
    with pytest.raises(G.GridError):
        G.sanity(g.bars, g.segments, g.meter, end)


def test_two_downbeats_off_in_opposite_directions_do_not_cost_a_bar():
    """The first interval of a range is then 90 ms short: it must not be taken for the length of every bar."""
    beats, down, end, _ = steady(40)
    for k, (x, y) in enumerate(((0.045, -0.045), (0.05, -0.05), (-0.05, 0.05), (0.07, -0.06))):
        heard = down.copy()
        heard[4] += x
        heard[5] += y
        base = build_grid(beats, down, beats, end)
        a = int(np.argmin([abs(b.start - down[4]) for b in base.bars])) + 1
        _, g = corrected(beats, heard, end, meter_holds=[{"bars": [a, a + 30]}])
        assert len(g.bars) == len(base.bars), k
        follows(g, down)
        assert not any(e["type"] == "manifest_hold" for e in g.events)


def test_the_named_barline_stays_when_the_downbeats_slip_by_a_beat():
    """More than half of the range's downbeats lie a beat late: the barline the manifest names is still the right one."""
    beats, down, end, _ = steady(40)
    base = build_grid(beats, down, beats, end)
    heard = down.copy()
    heard[8:22] += 0.5
    _, g = corrected(beats, heard, end, meter_holds=[{"bars": [7, 26]}])
    assert [b.start for b in g.bars] == pytest.approx([b.start for b in base.bars], abs=0.02)
    e = [e for e in g.events if e["type"] == "manifest_hold"]
    assert len(e) == 1 and e[0]["downbeats_off"] == 14


@pytest.mark.parametrize("sd,seeds", [(0.03, range(60, 72)), (0.045, range(8)), (0.045, range(8, 16)), (0.045, range(28, 36))])
def test_a_held_range_has_the_right_number_of_bars_or_is_named(sd, seeds):
    """Downbeats far off by chance can still cost the range a bar. Then the report says which range to listen to."""
    beats = 0.3 + 0.5 * np.arange(160)
    base = build_grid(beats, beats[::4], beats, 80.3)
    named = 0
    for seed in seeds:
        heard = beats[::4] + np.random.default_rng([seed // 60, seed % 60]).normal(0, sd, 40)
        _, g = corrected(beats, np.sort(heard), 80.3, meter_holds=[{"bars": [5, 36]}])
        wrong = max(min(abs(b.start - x) for b in g.bars) for x in beats[12:140:4]) > 0.25
        e = [e for e in g.events if e["type"] == "manifest_hold"]
        assert e or not wrong, seed
        for x in e:
            assert x["bar"] == 5 and x["bar_end"] in (35, 36, 37) and x["downbeats_off"] >= 3
            said = RP.event_ko(x)
            assert f"meter_holds 범위(5-{x['bar_end']}마디)" in said and said.count(".") == 2
        named += bool(e and wrong)
    assert named <= 1


def test_a_range_that_only_changes_the_number_of_bars_is_not_named(monkeypatch):
    """That is what a range is for: without a run of downbeats beside its barlines there is nothing to say."""
    monkeypatch.setattr(G, "_contradicts", lambda *a: False)
    beats, down, end, _ = drifting("up", 4, 0.5, 4, bars=60)
    base, g = corrected(beats, down, end, meter_holds=[{"bars": [1, 60]}])
    assert len(g.bars) == len(base.bars) - 1
    follows(g, down)
    assert not any(e["type"] == "manifest_hold" for e in g.events)
