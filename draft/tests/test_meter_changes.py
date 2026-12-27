"""Manifest meter changes and the tempo of the recording: an entry of grid.meter_changes is written once, on the bars it
names, wherever the tempo changes, and the barlines after it stay on the recording's beats. Click-exact beat lists."""
import numpy as np
import pytest

from punchstrip_draft import cli
from punchstrip_draft import manifest as MF
from punchstrip_draft.grid import build_grid


def song(bars, t=0.3):
    """bars: one list of beat lengths (seconds) per bar -> beats, downbeats, end."""
    beats, down = [], []
    for bar in bars:
        down.append(t)
        for p in bar:
            beats.append(t)
            t += p
    return beats, down, t


def tempo_change(inside, p1=0.5, p2=0.4, before=16, after=16, bpb=4):
    """Steady bars; the tempo changes after `inside` beats of a bar (0 = on the barline)."""
    return song([[p1] * bpb] * before + [[p1] * inside + [p2] * (bpb - inside)] + [[p2] * bpb] * after)


def grids(s, changes, **grid):
    beats, down, end = s
    base = build_grid(beats, down, beats, end)
    m = MF.validate({"grid": {"meter_changes": changes, **grid}})
    return base, MF.corrected_grid(m, base, beats, down, beats, end)


def written(g):
    """Bars that carry a manifest meter, by the grid's own events (one event per bar)."""
    return [e["bar"] for e in g.events if e["type"] == "manifest_meter"]


@pytest.mark.parametrize("inside", [0, 1, 2, 3])
@pytest.mark.parametrize("p2", [0.4, 0.6])
def test_a_change_is_written_once_on_the_bar_it_names(inside, p2):
    s = tempo_change(inside, p2=p2)
    base = build_grid(s[0], s[1], s[0], s[2])
    auto = {b.n: b.ts for b in base.bars}
    for bar in range(17, 21):
        _, g = grids(s, [{"bar": bar, "ts": "2/4"}])
        assert written(g) == [bar], (inside, p2, bar)
        assert g.bars[bar - 1].ts == "2/4"
        assert g.bars[bar - 1].start == pytest.approx(base.bars[bar - 1].start, abs=1e-6)
        assert [b.ts for b in g.bars[:bar - 1]] == [auto[n] for n in range(1, bar)]       # nothing before it moves
        assert len([b for b in g.bars if b.ts == "2/4"]) == 1 + sum(auto[n] == "2/4" for n in range(1, bar))


@pytest.mark.parametrize("inside,p2,odd_ts", [(1, 0.4, "3/4"), (1, 0.6, "5/4"), (2, 0.75, "5/4"), (3, 0.3, "3/4")])
def test_the_documented_correction_of_the_suspected_bar(inside, p2, odd_ts):
    """The song is 4/4 throughout; the bar that joins the two tempos comes out odd and the report asks about it. Naming
    that bar 4/4 leaves no odd bar, and every barline after it is on the recording's downbeats."""
    s = tempo_change(inside, p2=p2)
    base = build_grid(s[0], s[1], s[0], s[2])
    odd = [b for b in base.bars if b.ts != "4/4"]
    assert [b.ts for b in odd] == [odd_ts]
    _, g = grids(s, [{"bar": odd[0].n, "ts": "4/4"}])
    assert all(b.ts == "4/4" for b in g.bars) and written(g) == [odd[0].n]
    assert not any(e["type"] == "odd_bar" for e in g.events)
    for b in g.bars[odd[0].n:]:
        assert b.start >= s[1][-1] or min(abs(b.start - d) for d in s[1]) < 0.02
    # an entry that confirms the bar as the report shows it changes no barline
    _, same = grids(s, [{"bar": odd[0].n, "ts": odd_ts}])
    assert [(b.n, b.ts) for b in same.bars] == [(b.n, b.ts) for b in base.bars]
    assert np.allclose([b.start for b in same.bars], [b.start for b in base.bars], atol=1e-6)


def test_a_real_short_bar_where_the_tempo_changes():
    """A 2/4 bar with which the new tempo begins: too short to be found (it becomes one 6/4 bar), and right once named."""
    s = song([[0.5] * 4] * 16 + [[0.4] * 2] + [[0.4] * 4] * 16)
    base = build_grid(s[0], s[1], s[0], s[2])
    odd = [b for b in base.bars if b.ts != "4/4"]
    assert [b.ts for b in odd] == ["6/4"]
    _, g = grids(s, [{"bar": odd[0].n, "ts": "2/4"}])
    assert [(b.n, b.ts) for b in g.bars if b.ts != "4/4"] == [(odd[0].n, "2/4")]
    assert all(min(abs(b.start - d) for d in s[1]) < 0.02 for b in g.bars if 0 < b.start < s[1][-1])


def test_a_run_of_bars_across_a_tempo_change_follows_the_recording():
    """Eight 3/4 bars that begin before the tempo change: each once, and the ones after the change in the new tempo."""
    s = song([[0.5] * 4] * 14 + [[0.5] * 3] * 3 + [[0.4] * 3] * 5 + [[0.4] * 4] * 12)
    base = build_grid(s[0], s[1], s[0], s[2])
    first = next(b.n for b in base.bars if abs(b.start - s[1][14]) < 0.02)
    _, g = grids(s, [{"bar": first, "ts": "3/4", "bars": 8}])
    assert written(g) == list(range(first, first + 8))
    assert [b.ts for b in g.bars[first - 1:first + 8]] == ["3/4"] * 8 + ["4/4"]
    for k in range(14, len(s[1]) - 1):
        assert min(abs(b.start - s[1][k]) for b in g.bars) < 0.02, k


def test_overlapping_entries_each_keep_the_bars_they_name():
    s = tempo_change(0)
    _, g = grids(s, [{"bar": 5, "ts": "3/4", "bars": 4}, {"bar": 7, "ts": "2/4"}])
    assert [b.ts for b in g.bars[3:10]] == ["4/4", "3/4", "3/4", "2/4", "3/4", "4/4", "4/4"]
    assert written(g) == [5, 6, 7, 8]


def test_random_songs_every_named_bar_and_no_other():
    """Three tempos, changes near both joints, runs and neighbours, with and without automatic re-phasing."""
    for seed in range(12):
        r = np.random.default_rng(seed)
        bars = []
        for p in (0.5, *(60 / r.choice([90, 100, 140, 150, 160], 2, replace=False))):
            k = int(r.integers(0, 4))
            bars += [[p] * 4] * int(r.integers(14, 20))
            bars[-1] = bars[-1][:k] + [None] * (4 - k)          # the next tempo takes over inside this bar
        for i, bar in enumerate(bars):                           # fill the joint bars with the tempo that follows
            nxt = next((x[0] for x in bars[i + 1:] if x[0]), 0.5)
            bars[i] = [nxt if p is None else p for p in bar]
        s = song(bars, float(r.uniform(0, 1.5)))
        base = build_grid(s[0], s[1], s[0], s[2])
        joints = [base.bar_at(x["start"]) + 1 for x in base.segments[1:] if x["start"] < s[2] - 8]
        want, changes = {}, []
        for bar in sorted({int(j + r.integers(-2, 3)) for j in joints for _ in range(2)}):
            ts, n = str(r.choice(["2/4", "3/4", "5/4", "3/8"])), int(r.choice([1, 1, 2, 5]))
            changes.append({"bar": bar, "ts": ts, "bars": n})
            want.update({bar + i: ts for i in range(n)})
        _, g = grids(s, changes[::-1], **({"auto_rephase": True} if seed % 4 == 0 else {}))
        assert written(g) == sorted(n for n in want if n <= len(g.bars)), (seed, changes)
        assert {n: g.bars[n - 1].ts for n in want if n <= len(g.bars)} == {n: t for n, t in want.items()
                                                                          if n <= len(g.bars)}, (seed, changes)


def test_with_a_tempo_fold_range():
    """A change inside the range is written there and leaves the bars after the range alone; one outside is written once;
    one that cannot be written because the edge of the range cuts it is refused, never moved to another bar."""
    s = tempo_change(0, p2=0.5)
    fold = [{"bars": [9, 14], "factor": 2}]
    base = build_grid(s[0], s[1], s[0], s[2])
    beats, down, end = s
    plain = MF.corrected_grid(MF.validate({"grid": {"tempo_fold": fold, "auto_rephase": False}}), base, beats, down,
                              beats, end)
    t_after = base.bars[14].start
    _, g = grids(s, [{"bar": 11, "ts": "2/4"}], tempo_fold=fold)
    assert written(g) == [11] and g.bars[10].ts == "2/4"
    assert [b.start for b in g.bars if b.start >= t_after - 0.01] == pytest.approx(
        [b.start for b in plain.bars if b.start >= t_after - 0.01])
    _, g = grids(s, [{"bar": 3, "ts": "2/4"}], tempo_fold=fold)
    assert written(g) == [3] and g.bars[2].ts == "2/4"
    last_in = max(b.n for b in plain.bars if b.start < t_after - 0.01)
    with pytest.raises(MF.ManifestError, match="tempo_fold"):
        grids(s, [{"bar": last_in, "ts": "5/4", "bars": 4}], tempo_fold=fold)


def test_a_change_that_leaves_no_usable_grid_is_a_manifest_problem():
    """Bar 1 begins before the recording; shortened so that it also ends before it, there is no bar 1 left."""
    s = tempo_change(0, before=20)
    base = build_grid(s[0], s[1], s[0], s[2])
    assert base.bars[0].start < -0.6
    with pytest.raises(MF.ManifestError, match="meter_changes"):
        grids(s, [{"bar": 1, "ts": "1/4"}])


def beats_of(ts):
    num, den = (int(x) for x in ts.split("/"))
    return num * 4 / den


def one_bar(ts, p1, p2=None, inside=0):
    """The beat lengths of a recorded bar: `inside` beats at p1, the rest at p2, a part of a beat at its end."""
    n, out = beats_of(ts), []
    while n > 1e-9:
        out.append((p1 if len(out) < inside else p2 or p1) * min(1, n))
        n -= 1
    return out


def bar_beside_the_change(s, first_bar_of_new, entries):
    """The grid with the entries (offsets from the bar that starts at downbeat no. first_bar_of_new) and that bar."""
    beats, down, end = s
    base = build_grid(beats, down, beats, end)
    bar = min(base.bars, key=lambda b: abs(b.start - down[first_bar_of_new])).n
    _, g = grids(s, [{"bar": bar + i, "ts": ts} for i, ts in enumerate(entries)])
    assert written(g) == list(range(bar, bar + len(entries)))
    return g, g.bars[bar - 1]


def assert_on_the_recording(g, s, first, tol=0.02):
    starts = np.array([b.start for b in g.bars])
    for d in s[1][first:-1]:
        assert np.min(np.abs(starts - d)) < tol, d


FRACTIONS = ["7/8", "9/8", "15/16", "17/16"]


@pytest.mark.parametrize("ts", ["2/4", "3/4", "5/4", "6/8", "12/8"] + FRACTIONS)
@pytest.mark.parametrize("p2", [0.4, 0.65])
def test_a_bar_at_a_tempo_change_lasts_what_it_lasts_in_the_recording(ts, p2):
    """The bar is in the recording: the first one in the new tempo, the last one in the old tempo, or the tempo changes
    inside it. It ends where the recording's bar ends, and every downbeat after it has a barline."""
    old, new = [[0.5] * 4] * 16, [[p2] * 4] * 14
    before = [0, 1, 2, 99] + ([int(beats_of(ts))] if ts in ("7/8", "9/8") else [])       # beats of the bar in the old tempo
    for recorded in ([one_bar(ts, 0.5, p2, k)] for k in before):
        s = song(old + recorded + new)
        g, b = bar_beside_the_change(s, 16, [ts])
        assert b.end - b.start == pytest.approx(sum(recorded[0]), abs=0.01), recorded
        assert_on_the_recording(g, s, 17)


@pytest.mark.parametrize("ts,rest", [("7/8", "9/8"), ("9/8", "7/8"), ("15/16", "17/16"), ("17/16", "15/16")])
@pytest.mark.parametrize("p2", [0.4, 0.65])
def test_two_bars_with_fractions_that_make_up_whole_beats(ts, rest, p2):
    """The beats after the pair are in step with the ones before it, so the barline between the two lies off them."""
    s = song([[0.5] * 4] * 16 + [one_bar(ts, p2), one_bar(rest, p2)] + [[p2] * 4] * 14)
    g, b = bar_beside_the_change(s, 16, [ts, rest])
    after = g.bars[b.n]
    assert b.end - b.start == pytest.approx(beats_of(ts) * p2, abs=0.01)
    assert after.end - after.start == pytest.approx(beats_of(rest) * p2, abs=0.01)
    assert_on_the_recording(g, s, 17)


@pytest.mark.parametrize("ts", ["2/4", "3/4", "5/4"] + FRACTIONS)
@pytest.mark.parametrize("p2", [0.4, 0.65])
def test_an_asked_length_is_kept_when_the_recording_has_4_4(ts, p2):
    """No such bar in the recording: the request still has its length, on the first bar of the new tempo and on a bar that
    ends in either tempo when the tempo changes after its first beat or on the barline after it."""
    n = beats_of(ts)
    for inside in (0, 1, 4):
        s = tempo_change(inside, p2=p2)
        _, b = bar_beside_the_change(s, 16, [ts])
        old = min(n, inside)
        assert b.end - b.start == pytest.approx(old * 0.5 + (n - old) * p2, abs=0.01), inside


def test_a_bar_with_a_fraction_at_the_edges_of_a_tempo_fold_range():
    """The first and the last bar of the range: written with the asked length, or refused when the range has no room for
    it; never with the length of a 4/4 bar. A bar of whole beats is as long as it was."""
    for p, factor in ((0.5, 2), (1.0, 2)):                 # factor 1 changes no bar here: there would be no range
        s = tempo_change(0, p, p)
        base = build_grid(s[0], s[1], s[0], s[2])
        fold, beat = [{"bars": [9, 14], "factor": factor}], p / factor
        last = 8 + 6 * factor
        for bar in (9, last):
            for ts in ["2/4", "3/4"] + FRACTIONS:
                room = bar != last or beats_of(ts) < 4 and (4 - beats_of(ts)) * beat > 0.1      # a bar is never under 0.1 s
                if not room:
                    with pytest.raises(MF.ManifestError, match="meter_changes"):
                        grids(s, [{"bar": bar, "ts": ts}], tempo_fold=fold)
                    continue
                _, g = grids(s, [{"bar": bar, "ts": ts}], tempo_fold=fold)
                b = g.bars[bar - 1]
                assert b.end - b.start == pytest.approx(beats_of(ts) * beat, abs=0.01), (p, factor, bar, ts)
                assert min(abs(x.start - base.bars[14].start) for x in g.bars) < 0.01              # the edge stays
                if bar == last and ts in ("7/8", "15/16"):                    # what is left of the range, no whole beat
                    assert g.bars[bar].cells == 16 - b.cells


def test_named_bars_after_a_fraction_at_the_end_of_a_tempo_fold_range():
    """Two fractions that make up whole beats fill the range; a named 4/4 or 3/4 that a fraction before it pushes over the
    end is refused, not cut; an unnamed bar there takes up the difference."""
    s = tempo_change(0, 1.0, 1.0)
    fold = [{"bars": [9, 11], "factor": 2}]                # six bars at 0.5 s a beat
    for pair in (("7/8", "9/8"), ("9/8", "7/8"), ("15/16", "17/16")):
        _, g = grids(s, [{"bar": 13 + i, "ts": ts} for i, ts in enumerate(pair)], tempo_fold=fold)
        assert [(b.ts, b.end - b.start) for b in g.bars[12:14]] == [(ts, pytest.approx(beats_of(ts) * 0.5)) for ts in pair]
        assert written(g) == [13, 14]
    for changes in ([(9, "9/8", 1), (14, "4/4", 1)], [(11, "3/8", 1), (15, "3/4", 1)]):
        with pytest.raises(MF.ManifestError, match="tempo_fold"):
            grids(s, [{"bar": b, "ts": ts, "bars": n} for b, ts, n in changes], tempo_fold=fold)
    _, g = grids(s, [{"bar": 9, "ts": "9/8"}], tempo_fold=fold)
    assert [(b.ts, round(b.end - b.start, 3)) for b in g.bars[8:15]] == [("9/8", 2.25)] + [("4/4", 2.0)] * 4 + [("4/4", 1.75), ("4/4", 4.0)]


def test_a_length_that_the_grid_of_the_song_cannot_hold_is_refused():
    """A fast 12/8 song has a grid of eighths: 15/16 would be written as 8/8."""
    p = 0.42
    beats, down, end = song([[p] * 4] * 32)
    on = sorted(b + k * p / 3 for b in beats for k in range(3))
    base = build_grid(beats, down, on, end)
    assert (base.meter.ts, base.meter.k) == ("12/8", 3)

    def corrected(ts):
        return MF.corrected_grid(MF.validate({"grid": {"meter_changes": [{"bar": 9, "ts": ts}]}}), base, beats, down, on, end)
    with pytest.raises(MF.ManifestError, match="15/16"):
        corrected("15/16")
    b = corrected("7/8").bars[8]
    assert (b.ts, b.end - b.start) == ("7/8", pytest.approx(7 * p / 3))


def refusal(s, changes, **grid):
    with pytest.raises(MF.ManifestError) as e:
        grids(s, changes, **grid)
    return str(e.value)


def test_a_refusal_at_the_end_of_a_tempo_fold_range_says_what_to_change(capsys):
    """A bar of 15/16 leaves 1/16 up to the end of the range, too short for a bar. The text names the range's end, the bar,
    what is left, the least a bar can last and the ways out, and each way out it names works."""
    s, fold = tempo_change(0, p2=0.5, after=15), [{"bars": [9, 14], "factor": 2}]
    text = refusal(s, [{"bar": 20, "ts": "15/16"}], tempo_fold=fold)
    for part in ("grid.meter_changes: 마디 20부터 15/16 박자로", "마디 20 뒤로 tempo_fold 범위의 끝(26.30초)까지 0.06초", "0.1초보다",
                 "tempo_fold 범위를 뒤로 한 마디 늘려 주세요", "마디 19에서 끝나도록"):
        assert part in text
    for bar, end in ((20, 15), (19, 14)):
        _, g = grids(s, [{"bar": bar, "ts": "15/16"}], tempo_fold=[{"bars": [9, end], "factor": 2}])
        assert written(g) == [bar] and g.bars[bar - 1].end - g.bars[bar - 1].start == pytest.approx(0.9375)
    assert cli._guard(lambda: grids(s, [{"bar": 20, "ts": "15/16"}], tempo_fold=fold), False) == 3
    assert "마디 19에서 끝나도록" in capsys.readouterr().err
    # an entry that goes on after the range, and a range at the end of the song: a longer range is no way out
    text = refusal(s, [{"bar": 12, "ts": "11/16", "bars": 20}], tempo_fold=fold)
    assert "늘려" not in text and "마디 23에서 끝나도록" in text
    assert written(grids(s, [{"bar": 12, "ts": "11/16", "bars": 12}], tempo_fold=fold)[1]) == list(range(12, 24))
    n = len(build_grid(s[0], s[1], s[0], s[2]).bars)
    text = refusal(s, [{"bar": n + 4, "ts": "15/16"}], tempo_fold=[{"bars": [n - 3, n], "factor": 2}])
    assert "늘려" not in text and f"마디 {n + 3}에서 끝나도록" in text


def test_half_a_beat_left_in_a_fast_tempo_fold_range_asks_for_whole_beats():
    """Half a beat of 0.175 s is too short for a bar wherever in the range the 7/8 stands: moving it is no way out."""
    s = tempo_change(0, p1=0.35, p2=0.35, after=15)
    fold = [{"bars": [27, 32], "factor": 2}]
    text = refusal(s, [{"bar": 38, "ts": "7/8"}], tempo_fold=fold)
    assert "마디 38 뒤로" in text and "박이 딱 떨어지는 박자" in text and "늘려" not in text and "끝나도록" not in text
    assert written(grids(s, [{"bar": 38, "ts": "3/4"}], tempo_fold=fold)[1]) == [38]


@pytest.mark.parametrize("change,what", [
    ({"bar": 9, "ts": "1/16"}, "0.1초보다 길고 16초를 넘지 않는 박자를 주세요"),
    ({"bar": 9, "ts": "32/2"}, "0.1초보다 길고 16초를 넘지 않는 박자를 주세요"),
    ({"bar": 1, "ts": "1/8"}, "더 긴 박자를 주세요"),
    ({"bar": 12, "ts": "1/8", "bars": 60}, "마디 수(bars)를 줄이거나")])
def test_a_refused_meter_names_the_entry_and_the_kind_of_value_to_give(change, what):
    text = refusal(tempo_change(0, p1=0.35, p2=0.35), [change])
    assert text.startswith(f"grid.meter_changes: 마디 {change['bar']}부터 {change['ts']} 박자로") and what in text


@pytest.mark.parametrize("ts,whole", [("11/16", 2), ("15/16", 3), ("19/16", 4)])
@pytest.mark.parametrize("p2", [0.65, 0.7, 0.75])
def test_only_the_part_of_a_beat_at_the_end_of_the_bar_is_in_the_new_tempo(ts, whole, p2):
    """3/4 of a beat at 0.7 s lasts 0.525 s, about as long as a beat at 0.5 s before it: the bar still ends on the recording's
    downbeat."""
    recorded = one_bar(ts, 0.5, p2, whole)
    s = song([[0.5] * 4] * 16 + [recorded] + [[p2] * 4] * 14)
    g, b = bar_beside_the_change(s, 16, [ts])
    assert b.end - b.start == pytest.approx(sum(recorded), abs=0.01)
    assert_on_the_recording(g, s, 17)


@pytest.mark.parametrize("p2", [0.65, 0.7])
def test_a_4_4_bar_read_a_little_too_long_is_not_taken_for_an_asked_15_16(p2):
    """The recording has 4/4 up to the change, and the beats around its last interval are read a few ms early and late, so that
    interval looks like 3/4 of a beat of the new tempo. The asked length stays."""
    beats, down, end = tempo_change(4, p2=p2)
    late = 0.75 * p2 - 0.5
    beats[67] -= late / 2
    beats[68] += late / 2
    down[17] = beats[68]
    _, b = bar_beside_the_change((beats, down, end), 16, ["15/16"])
    assert b.end - b.start == pytest.approx(3.75 * 0.5, abs=0.01)


def test_a_downbeat_away_from_the_asked_end_does_not_shorten_the_bar():
    """The recording has five beats, the last two in a faster tempo. The asked 5/8 ends off its beats and keeps its length."""
    s = song([[0.5] * 4] * 16 + [[0.5] * 3 + [0.33] * 2] + [[0.33] * 4] * 14)
    _, b = bar_beside_the_change(s, 16, ["5/8"])
    assert b.end - b.start == pytest.approx(2.5 * 0.5, abs=0.01)
