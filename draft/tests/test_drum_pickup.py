"""Drum hits before the first barline the recording holds (the pickup: the draft's bar 1 begins before the recording).
They used to be left out by mabi-ear without a count, and once kept they must not be measured against the backbeat of
the bars after them, nor change what those bars learn."""
import importlib
import sys

import numpy as np
import pytest
import soundfile as sf

from punchstrip_draft import drums as DR
from punchstrip_draft import ear_worker
from punchstrip_draft import pipeline as PL
from punchstrip_draft.grid import build_grid
from test_draft_detectors import sibling_mabiear  # noqa: F401  (fixture)

Q = 0.5
SR = 44100


def _pickup_grid(n=68, t0=0.05, beats_before=3):
    """120 BPM, 4/4, `beats_before` beats before the first downbeat."""
    beats = [t0 + Q * i for i in range(n)]
    return beats, build_grid(beats, beats[beats_before::4], beats, beats[-1] + Q, auto_rephase=False)


def _kick_stem(path, times, dur):
    y = np.zeros(int(dur * SR))
    t = np.arange(int(.12 * SR)) / SR
    k = np.sin(2 * np.pi * (55 * t + 60 * (1 - np.exp(-t * 40)) / 40)) * np.exp(-t * 28) * .8
    for b in times:
        i = int(b * SR)
        y[i:i + len(k)] += k[:len(y) - i]
    sf.write(str(path), np.stack([y, y], 1), SR)
    return path


@pytest.mark.parametrize("beats_before", [1, 2, 3])
def test_a_drum_pickup_reaches_bar_one(sibling_mabiear, tmp_path, beats_before):  # noqa: F811
    """The real worker task on a stem with a kick on every beat: the first downbeat goes to mabi-ear as the start of
    its own grid, and the kicks before it (which bar 1 of the draft holds) came back neither as hits nor as a count."""
    beats, g = _pickup_grid(40, beats_before=beats_before)
    m = PL._main_segment(g)
    assert g.bars[0].start < -Q / 2 and abs(m["first_downbeat"] - beats[beats_before]) < 0.02
    r = ear_worker.drums({"drums": str(_kick_stem(tmp_path / "k.wav", beats, beats[-1] + Q)), "bpm": m["bpm_quarter"],
                          "first": m["first_downbeat"], "ts": m["ts"]})
    notes = DR.build(g, DR.filter_hits(g, r["hits"])[0])
    assert [n.pos for n in notes if n.pitch == 36 and n.bar == 1] == [
        f"1:{b}:0" for b in range(5 - beats_before, 5)]
    assert sum(n.pitch == 36 for n in notes) == len(beats)
    assert r["dropped"]["before_start"] == 0


def test_the_worker_refuses_a_mabi_ear_that_drops_the_pickup(monkeypatch, tmp_path):
    """An older mabi-ear leaves the pickup out without a count: the drums stage then fails with its reason (the report
    says so) instead of returning hits with a silent gap."""
    pkg = tmp_path / "pkg" / "mabiear"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "server.py").write_text("def tool_stem_drum_hits(path, bpm, first, ts):\n"
                                   "    return {'result': {'hits': []}}\n", encoding="utf-8")
    for k in [k for k in sys.modules if k == "mabiear" or k.startswith("mabiear.")]:
        monkeypatch.delitem(sys.modules, k)
    monkeypatch.syspath_prepend(str(pkg.parent))
    importlib.invalidate_caches()
    with pytest.raises(ear_worker.MabiEarTooOld, match="keep_before_start"):
        ear_worker.drums({"drums": "d.wav", "bpm": 120, "first": 0.5, "ts": "4/4"})


def _groove(g, bars):
    """Kick on 1 and 3, snare on 2 and 4 of the grid bars `bars` (indices)."""
    out = []
    for i in bars:
        s = g.bars[i].start
        out += [[s, "kick", .9], [s + Q, "snare", .9], [s + 2 * Q, "kick", .9], [s + 3 * Q, "snare", .9]]
    return out


def _fill(g):
    """A snare on every 16th of the pickup, the first barline excluded."""
    end = g.bars[1].start
    return [[end - Q / 4 * k, "snare", .9] for k in range(12, 0, -1)]


def test_a_pickup_fill_is_not_measured_against_the_backbeat_after_it():
    _, g = _pickup_grid()
    assert DR.first_full_bar(g) == 1
    groove, fill = _groove(g, range(1, 17)), _fill(g)
    out, info = DR.filter_hits(g, fill + groove)
    assert out == fill + groove and info["dropped"] == {} and info["backbeat_blocks"] == 2
    # the same fill inside the song is still filtered: the rule for full bars has not changed
    inside = [[h[0] + 4 * 4 * Q, h[1], .7] for h in fill]
    out, info = DR.filter_hits(g, sorted(groove + inside))
    assert info["dropped"]["snare_off_learned_backbeat"] > 0
    # a kick's click in the pickup is still a click
    click = [[fill[0][0], "kick", .9], [fill[0][0] + .005, "snare", .3]]
    out, info = DR.filter_hits(g, click + groove)
    assert info["dropped"] == {"snare_on_kick_low_conf": 1} and out == click[:1] + groove


def test_the_pickup_changes_nothing_after_it():
    """A busy pickup in the first block used as evidence would undo that block's backbeat (its off-beat snares would
    come back): the hits kept from the first full bar on are the same with and without the pickup."""
    _, g = _pickup_grid()
    first = g.bars[1].start
    stray = [[g.bars[i].start + Q * (.25 + .5 * (i % 7)), "snare", .7] for i in range(1, 8)]
    sticks = [[g.bars[i].start + 1.25 * Q * (i % 3), "side_stick", .6] for i in range(1, 17)]
    song = sorted(_groove(g, range(1, 17)) + stray + sticks)
    pickup = sorted(_fill(g) + [[h[0], "side_stick", .6] for h in _fill(g)])
    for kw in ({}, {"snare": "all"}, {"side_stick": "all"}):
        alone, a = DR.filter_hits(g, song, **kw)
        both, b = DR.filter_hits(g, pickup + song, **kw)
        assert [h for h in both if h[0] > first - .01] == alone, kw
        assert a["backbeat_blocks"] == b["backbeat_blocks"] == 2
    assert not any(h in alone for h in stray) or kw.get("snare") == "all"


def test_the_pattern_track_leaves_the_pickup_as_it_was_heard():
    """drums_norm replaces a bar close to a common pattern by the whole pattern: on a pickup that wrote hits before the
    recording begins."""
    _, g = _pickup_grid()
    pickup = [h for h in _groove(g, [0]) if h[0] >= 0]
    notes = DR.build(g, pickup + _groove(g, range(1, 17)))
    norm, info = DR.normalise_patterns(g, notes)
    assert info["patterns"] >= 1
    key = lambda ns: sorted((n.tick, n.pitch) for n in ns if n.bar == 1)            # noqa: E731
    assert len(pickup) == 3 and key(norm) == key(notes) and all(n.sec >= 0 for n in norm)


@pytest.mark.parametrize("start,want", [(-1.5, 1), (-0.05, 0), (0.0, 0), (-0.07, 1)])
def test_first_full_bar(start, want):
    """A barline within half a cell of the recording's first sample counts as heard."""
    from punchstrip_draft import grid as G
    bars = [G.Bar(i + 1, start + 2.0 * i, start + 2.0 * (i + 1), 16, 120, "4/4", 0) for i in range(4)]
    assert DR.first_full_bar(G.Grid(bars, G.auto_meter(.5, False, 4), 120, 120, [])) == want
