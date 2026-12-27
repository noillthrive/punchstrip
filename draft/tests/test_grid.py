"""Grid rules: comb-fitted period, tempo-octave folding, metrical level, barline re-phasing, excursions, manifest
meter changes."""
import numpy as np
import pytest

from conftest import beats_with_short_bar, frame_quantise, steady_beats
from punchstrip_draft.grid import TPQ, build_grid, ts_of_cells


def test_comb_fit_beats_frame_quantisation():
    # the median IBI of 20 ms-quantised beats is off by a frame step; the comb fit recovers the tempo
    beats, downbeats = steady_beats(bpm=97.0, n=300)
    naive = 60 / float(np.median(np.diff(beats)))
    assert abs(naive / 97.0 - 1) > 0.002
    g = build_grid(beats, downbeats, [], 200.0)
    assert abs(g.quarter_bpm / 97.0 - 1) < 0.0005
    assert g.tempo_bpm == 97
    assert g.meter.ts == "4/4"


def test_bars_follow_downbeats_and_ticks_are_bar_aligned():
    beats, downbeats = steady_beats(bpm=120.0, n=120, t0=0.5)
    g = build_grid(beats, downbeats, [], 62.0)
    starts = [b.start for b in g.bars]
    # some barline sits on the first downbeat, bar 1 starts at or before 0
    assert min(abs(s - downbeats[0]) for s in starts) < 0.012
    assert g.bars[0].start <= 0
    for a, b in zip(g.bars[:-1], g.bars[1:]):
        assert b.tick == a.tick + a.ticks
        assert a.ticks == 4 * TPQ
    i, c = g.snap(downbeats[3] + 0.25)          # an eighth after a downbeat = cell 2 of 16
    assert c == 2 and g.tick_of(downbeats[3] + 0.25) % (TPQ // 4) == 0


def test_tempo_octave_folding():
    # Beat This jumps to half time for 40 beats in the middle: the segment is refolded, tempo stays
    p = 60 / 150.0
    beats = [0.4 + i * p for i in range(80)]
    t = beats[-1]
    beats += [t + (i + 1) * 2 * p for i in range(40)]
    t = beats[-1]
    beats += [t + (i + 1) * p for i in range(80)]
    downbeats = []
    # downbeats every 4 normal beats (every 2 half-time beats)
    acc = 0.4
    while acc < beats[-1]:
        downbeats.append(acc)
        acc += 4 * p
    g = build_grid(beats, downbeats, [], beats[-1] + 1)
    folds = [e for e in g.events if e["type"] == "tempo_fold"]
    assert folds and abs(folds[0]["factor"] - 2.0) < 1e-6        # detected period = 2 x the main beat
    assert abs(g.quarter_bpm - 150.0) < 0.2
    assert all(abs((b.end - b.start) - 4 * p) < 0.02 for b in g.bars[1:-1])


def test_metrical_level_compound_and_fast():
    # beats every 0.309 s (eighths of a 6/8 song at quarter 97), drum onsets on the 16ths -> 6/8 with 16th cells
    p = 60 / 97.0 / 2
    beats = [0.3 + i * p for i in range(300)]
    downbeats = beats[::6]
    onsets = sorted(set([b + j * p / 2 for b in beats for j in range(2)]))
    g = build_grid(beats, downbeats, onsets, 100.0)
    assert g.meter.ts == "6/8" and g.meter.cell_ticks == TPQ // 4
    assert g.bars[3].ts == "6/8"                 # not 3/4
    assert abs(g.quarter_bpm - 97.0) < 0.2
    assert ts_of_cells(12, TPQ // 4, 8) == "6/8" and ts_of_cells(8, TPQ // 4, 4) == "2/4"


def test_triple_subdivision_dotted_quarter_beats():
    p = 60 / 60.0                                 # beats = dotted quarters at 60 -> quarter 90
    beats = [0.5 + i * p for i in range(120)]
    downbeats = beats[::2]
    onsets = sorted(b + j * p / 3 for b in beats for j in range(3))
    g = build_grid(beats, downbeats, onsets, 125.0)
    assert g.meter.ts == "6/8" and g.meter.k == 6
    assert abs(g.quarter_bpm - 90.0) < 0.2


def test_rephase_on_a_two_four_bar():
    beats, downbeats, end = beats_with_short_bar(short=2)
    g = build_grid(beats, downbeats, [], end + 2)
    ev = [e for e in g.events if e["type"] == "rephase"]
    assert len(ev) == 1 and ev[0]["ts"] == "2/4"
    assert g.bars[ev[0]["bar"] - 1].ts == "2/4"          # the event names the short bar itself (was one bar early)
    # every barline after the short bar sits on a detected downbeat
    late = [b for b in g.bars if b.start > downbeats[26] - 0.01 and b.end < end]
    assert late and all(min(abs(b.start - d) for d in downbeats) < 0.03 for b in late)


def test_no_rephase_without_an_odd_bar_and_excursion_dropped():
    # downbeats slip by one beat for 6 bars and come back, beats stay regular: no meter change
    p = 60 / 172.0
    beats = [0.3 + i * p for i in range(400)]
    downbeats = []
    for k in range(100):
        t = 0.3 + 4 * k * p
        if 40 <= k < 46:
            t += p
        downbeats.append(t)
    g = build_grid(beats, downbeats, [], beats[-1] + 1)
    assert not [e for e in g.events if e["type"] == "rephase"]
    assert all(b.ts == "4/4" for b in g.bars)


def test_manifest_meter_change_and_bar1_shift():
    beats, downbeats = steady_beats(bpm=120.0, n=200)
    base = build_grid(beats, downbeats, [], 102.0)
    t = base.bars[20].start
    g = build_grid(beats, downbeats, [], 102.0, meter_changes=[(t, "2/4", 1)], auto_rephase=False)
    b = [x for x in g.bars if abs(x.start - t) < 0.01][0]
    assert b.ts == "2/4" and b.ticks == 2 * TPQ
    assert any(e["type"] == "manifest_meter" for e in g.events)
    g2 = build_grid(beats, downbeats, [], 102.0, downbeat_shift_beats=1)
    assert abs((g2.bars[5].start - base.bars[5].start) - 0.5) < 0.01


def test_manifest_tempo_never_desyncs_the_midi_tempo():
    """grid.tempo_bpm picks the beat level only: the MIDI tempo is the grid's own (measured) tempo, so a slightly
    different number in the manifest changes nothing in the bars and is reported, not written."""
    beats, downbeats = steady_beats(bpm=136.4, n=200)
    a = build_grid(beats, downbeats, [], 90.0)
    b = build_grid(beats, downbeats, [], 90.0, tempo_bpm=140)
    assert a.tempo_bpm == 136 and b.tempo_bpm == 136
    assert [round(x.start, 4) for x in a.bars] == [round(x.start, 4) for x in b.bars]
    assert any(e["type"] == "manifest_tempo" and e["given_bpm"] == 140 for e in b.events)
    b.check_tempo()


def test_event_bar_number_is_the_bar_itself_whatever_the_rounding():
    """Event bar numbers come from the bar object, not from a rounded start time (was one bar early whenever the
    3-decimal rounding of the bar start fell below the real start)."""
    p, t0 = 60 / 140.0, 0.3
    beats, db, t = [], [], t0
    for k in range(49):
        n = 2 if k == 24 else 4
        db.append(t)
        beats += [t + i * p for i in range(n)]
        t += n * p
    for off in (0.00037, 0.00148, 0.00222, 0.0074):
        g = build_grid([x + off for x in beats], [x + off for x in db], [], t + 2)
        ev = [e for e in g.events if e["type"] == "rephase"]
        assert len(ev) == 1 and g.bars[ev[0]["bar"] - 1].ts == "2/4"


def _three_parts(p_main, p_mid, n1=64, n2=64, n3=64, t0=0.4, bpb=4, gap=0.0):
    """n1 beats at p_main, n2 at p_mid, n3 at p_main; a downbeat every bpb beats of each part; `gap` seconds of
    phase jump after each part."""
    beats, downbeats, t = [], [], t0
    marks = []
    for n, p in ((n1, p_main), (n2, p_mid), (n3, p_main)):
        marks.append(t)
        for i in range(n):
            if i % bpb == 0:
                downbeats.append(t)
            beats.append(t)
            t += p
        t += gap
    marks.append(t)
    return beats, downbeats, marks


def _bar_len_in(g, t0, t1):
    return float(np.median([b.end - b.start for b in g.bars if t0 + 0.5 <= b.start and b.end <= t1 - 0.5]))


def test_fold_override_wins_in_both_directions():
    """A real double-time passage (240 vs 120 BPM): the automatic rule folds it back to 120; the manifest's 'do not
    fold' (factor 1) keeps it. Factors 0.5 and 2 on a steady range are honoured instead of being folded back."""
    beats, downbeats, (a, b, c, end) = _three_parts(0.5, 0.25)
    auto = build_grid(beats, downbeats, [], end + 1)
    assert abs(_bar_len_in(auto, b, c) - 2.0) < 0.05                       # folded: bars of 120 BPM
    keep = build_grid(beats, downbeats, [], end + 1, fold_overrides=[(b, c, 1.0)])
    assert abs(_bar_len_in(keep, b, c) - 1.0) < 0.05                       # override: the real 240 BPM bars
    assert abs(_bar_len_in(keep, a, b) - 2.0) < 0.05 and abs(_bar_len_in(keep, c, end) - 2.0) < 0.05
    assert not [e for e in keep.events if e["type"] == "tempo_fold"]
    steady, sd = steady_beats(bpm=120.0, n=200, t0=0.4)
    base = build_grid(steady, sd, [], 102.0)
    t0, t1 = base.bar_span(10, 20)
    half = build_grid(steady, sd, [], 102.0, fold_overrides=[(t0, t1, 0.5)])
    double = build_grid(steady, sd, [], 102.0, fold_overrides=[(t0, t1, 2.0)])
    assert abs(_bar_len_in(half, t0, t1) - 4.0) < 0.1                       # x0.5: beats every 1 s
    assert abs(_bar_len_in(double, t0, t1) - 1.0) < 0.05                    # x2: beats every 0.25 s
    assert abs(_bar_len_in(half, 0, t0) - 2.0) < 0.05 and abs(_bar_len_in(double, t1, 100) - 2.0) < 0.05


def test_segment_boundary_bars_are_whole_beats():
    """A faster passage (180 vs 172 BPM) must not produce 17/16 bars: every bar holds whole beats, so every bar is
    exactly its meter's length in ticks under the one MIDI tempo; the stretch is reported as a grid event."""
    beats, downbeats, (a, b, c, end) = _three_parts(60 / 172, 60 / 180, n1=130, n2=50, n3=130, gap=0.1)
    g = build_grid(beats, downbeats, [], end + 1)
    assert all(x.cells % g.meter.k == 0 for x in g.bars)
    assert all(x.ts.endswith("/4") for x in g.bars), sorted({x.ts for x in g.bars})
    for x in g.bars:
        assert x.ticks == int(x.ts.split("/")[0]) * TPQ * 4 // int(x.ts.split("/")[1])
    assert any(e["type"] in ("segment_boundary", "odd_bar", "tempo_segment") for e in g.events)


def test_manifest_tempo_picks_the_beat_level_and_meter_can_be_set():
    """grid.tempo_bpm is the song's tempo: a grid detected at double speed is rebuilt at the given tempo; grid.meter
    sets the meter (a 6/8 ballad detected as fast 4/4 becomes 97 6/8)."""
    p8 = 60 / 97.0 / 2                                         # eighths of a 6/8 song at quarter 97
    beats = [0.3 + i * p8 for i in range(130)]                 # about 40 s, every eighth taken as a beat
    downbeats = beats[::4]                                     # tracked as 4/4
    auto = build_grid(beats, downbeats, [], 41.0)
    assert auto.quarter_bpm > 150 or auto.meter.ts != "6/8"
    fixed = build_grid(beats, downbeats, [], 41.0, forced_ts="6/8", tempo_bpm=97)
    assert fixed.meter.ts == "6/8" and abs(fixed.quarter_bpm - 97) < 1 and fixed.tempo_bpm == 97
    steady, sd = steady_beats(bpm=120.0, n=200)
    slow = build_grid(steady, sd, [], 102.0, tempo_bpm=60)
    assert abs(slow.quarter_bpm - 60) < 0.5 and slow.tempo_bpm == 60
    assert abs((slow.bars[3].end - slow.bars[3].start) - 2.0) < 0.05 and slow.meter.ts == "2/4"   # same barlines
    assert any(e["type"] == "manifest_tempo_level" for e in slow.events)


def test_minimum_evidence_rule():
    from punchstrip_draft import report as RP
    p8 = 60 / 97.0 / 2
    beats = [0.3 + i * p8 for i in range(130)]
    g = build_grid(beats, beats[::4], [], 41.0)
    ev = RP.grid_evidence(41.0, g, {})
    assert ev["uncertain"] and any("짧은" in r for r in ev["reasons"])
    light, codes = RP.grid_light(g, 1, 4, ev)
    assert light in ("yellow", "red") and "GRID_LOW_EVIDENCE" in codes
    assert RP.headline([], g, True, [], 0, ev)[0] == "draft"
    assert any(q["kind"] == "grid_evidence" for q in RP.questions([], ev, grid=g))
    assert ev["light"] == "yellow"
    told = RP.grid_evidence(41.0, g, {"tempo_bpm": 97, "meter": "6/8"})
    assert not told["uncertain"] and told["light"] == "green"
    steady, sd = steady_beats(bpm=120.0, n=400)
    long = build_grid(steady, sd, [], 202.0)
    fine = RP.grid_evidence(202.0, long, {})
    assert not fine["uncertain"] and fine["light"] == "green" == RP.grid_light(long, 1, 4, fine)[0]
    five = build_grid([0.2 + i * 0.235 for i in range(21)], [0.2 + i * 0.235 * 9 for i in range(3)], [], 5.0)
    e5 = RP.grid_evidence(5.0, five, {})
    assert e5["uncertain"] and e5["light"] == "red"


def test_headline_rests_on_the_grid_and_hard_failures_only():
    from punchstrip_draft import report as RP
    steady, sd = steady_beats(bpm=120.0, n=400)
    g = build_grid(steady, sd, [], 202.0)
    sec = [{"bars": [1, 4], "lights": {"grid": "green"}, "codes": ["LEAD_OCTAVE_JUMP", "DRUMS_BLEED"]}]
    ev = RP.grid_evidence(202.0, g, {})
    assert RP.headline(sec, g, True, set(), 0, ev)[0] == "playable"          # lead/drums hints do not decide it
    assert RP.headline(sec, g, False, set(), 0, ev)[0] == "draft"            # no lead: a hard failure
    assert RP.headline(sec, g, True, set(), 0, ev, instrumental=True)[0] == "draft"
    allbars = set(range(1, len(g.bars) + 1))
    assert RP.headline(sec, g, True, allbars - {7}, 0, ev)[0] == "playable"  # one bar not reviewed
    assert RP.headline(sec, g, True, allbars, 0, ev)[0] == "checked"
    red = [dict(sec[0], lights={"grid": "red"})]
    assert RP.headline(red, g, True, allbars, 0, ev)[0] == "draft"


def test_grid_section_without_beats_is_never_green():
    from punchstrip_draft import report as RP
    beats, downbeats = steady_beats(bpm=120.0, n=100, t0=20.0)        # nothing detected in the first 20 s
    g = build_grid(beats, downbeats, [], 72.0)
    first = RP.grid_light(g, 1, 4)
    assert first[0] != "green" and "GRID_NO_EVIDENCE" in first[1]
    assert RP.grid_light(g, 13, 16)[0] == "green"


# ------------------------------------------------------------------------------------------------ tempo levels and folds

def _dotted_quarter_beats(n_bars=40, p=60 / 64.66, t0=0.4):
    """A 6/8 song at quarter 97 whose beats Beat This reports at the dotted quarter (two per bar), no drum onsets:
    the automatic grid reads it as 2/4 at quarter 64.7."""
    beats = [t0 + i * p for i in range(2 * n_bars)]
    return frame_quantise(beats), frame_quantise(beats[::2]), t0 + 2 * n_bars * p + 1


def test_tempo_alone_that_fits_no_beat_level_is_refused_and_meter_settles_it():
    from punchstrip_draft.grid import GridManifestProblem
    beats, db, dur = _dotted_quarter_beats()
    auto = build_grid(beats, db, [], dur)
    assert auto.meter.ts == "2/4" and auto.tempo_bpm == 65
    with pytest.raises(GridManifestProblem, match="grid.meter"):
        build_grid(beats, db, [], dur, tempo_bpm=97)                  # 97 / 64.7 = 1.5: no beat level
    g = build_grid(beats, db, [], dur, tempo_bpm=97, forced_ts="6/8")
    assert g.meter.ts == "6/8" and g.tempo_bpm == 97
    chk = g.check_tempo()                                              # bars in the MIDI last what they last in audio
    assert abs(chk["midi_bar_sec"] - chk["grid_bar_sec"]) < 0.01
    with pytest.raises(GridManifestProblem):                           # meter given, tempo still off every level
        build_grid(beats, db, [], dur, tempo_bpm=120, forced_ts="6/8")


def test_midi_is_never_written_with_a_tempo_that_disagrees_with_the_bars(tmp_path):
    from punchstrip_draft import midi_out
    from punchstrip_draft.grid import GridInvariantError
    beats, db, dur = _dotted_quarter_beats()
    g = build_grid(beats, db, [], dur)
    g.tempo_bpm = 97                                                   # what the old code wrote for tempo_bpm alone
    with pytest.raises(GridInvariantError):
        midi_out.write(tmp_path / "roles.mid", g, {"lead": []})
    assert not (tmp_path / "roles.mid").exists()


def test_tempo_outside_what_the_midi_can_hold_is_refused():
    from punchstrip_draft.grid import GridError
    beats, downbeats = steady_beats(bpm=31.0, n=100)               # quarter 31 < 32 (was silently written as 32)
    with pytest.raises(GridError, match="grid.tempo_bpm"):
        build_grid(beats, downbeats, [], 200.0)
    g = build_grid(beats, downbeats, [], 200.0, tempo_bpm=62)      # the reviewer's double level fits
    assert g.tempo_bpm == 62
    g.check_tempo()


def _double_time_song():
    """32 bars at 120, 16 bars where Beat This tracks 240, 16 bars at 120 with one 2/4 bar (bar 55) that the automatic
    grid re-phases at."""
    beats, db, t = [], [], 0.5
    for k in range(64):
        p = 0.25 if 32 <= k < 48 else 0.5
        n = 2 if k == 54 else 4
        db.append(t)
        beats += [t + i * p for i in range(n)]
        t += n * p
    return frame_quantise(beats), frame_quantise(db), t + 1


@pytest.mark.parametrize("factor", [1.0, 0.5])
def test_fold_override_changes_nothing_outside_its_bars(factor):
    beats, db, dur = _double_time_song()
    base = build_grid(beats, db, [], dur)
    assert any(e["type"] == "rephase" for e in base.events)
    i0 = next(i for i, x in enumerate(base.bars) if x.start >= 64.2)
    i1 = next(i for i, x in enumerate(base.bars) if x.end >= 80.2)
    S, E = base.bars[i0].start, base.bars[i1].end
    g = build_grid(beats, db, [], dur, fold_overrides=[(S, E, factor)])

    def outside(gr):
        return [(round(x.start, 6), round(x.end, 6), x.cells, x.ts) for x in gr.bars
                if x.end <= S + 1e-6 or x.start >= E - 1e-6]
    assert outside(g) == outside(base)                                  # every barline outside is the automatic one
    reph = [e for e in g.events if e["type"] == "rephase"]
    assert len(reph) == 1 and g.bars[reph[0]["bar"] - 1].ts == "2/4"    # the automatic re-phase is still there
    inside = [x for x in g.bars if S - 1e-6 <= x.start < E - 1e-6]
    assert len(inside) == (16 if factor == 1.0 else 8)                  # factor 1: the detected 240 beat, unfolded
    # factor 0.5 is what the automatic grid does there already: no barline comes or goes, so the entry changes nothing
    assert any(e["type"] == "manifest_tempo_fold" for e in g.events) == (factor == 1.0) and g.idle == ([] if factor == 1.0 else [0])
    assert factor == 1.0 or g.as_dict() == base.as_dict()
    g.check_tempo()


def test_listen_first_follows_the_grid_not_the_hints():
    """The fast benchmark song's sections (lights, grid codes, downbeat share as the run reports them): the two
    sections with the worst barlines (89-96 and 97-104, a sustained tempo segment and a refold) must be excerpts,
    before clean sections that carry only downbeat alarms or unverified hints."""
    from punchstrip_draft import report as RP

    def sec(a, light, codes, share, hints=()):
        return {"bars": [a, a + 7], "lights": {"grid": light}, "codes": list(codes) + list(hints),
                "grid_evidence": {"downbeat_share": share}}
    many = ("BASS_REPEATS_SPLIT", "BASS_ONE_PITCH_RUN", "SNARE_DENSE", "HAT_DENSE", "CHORDS_LOW_CONF")
    S = [sec(1, "yellow", ["GRID_BEAT_RESIDUAL"], 0.57, many),
         sec(41, "yellow", ["GRID_DOWNBEAT_EXCURSION", "GRID_DOWNBEAT_MISMATCH"], 0.5, many),
         sec(49, "yellow", ["GRID_DOWNBEAT_EXCURSION", "GRID_DOWNBEAT_MISMATCH"], 0.5, many),
         sec(65, "yellow", ["GRID_ODD_DETECTED_BAR"], 1.0, many),
         sec(81, "yellow", ["GRID_ODD_DETECTED_BAR", "GRID_TEMPO_SEGMENT"], 1.0),
         sec(89, "yellow", ["GRID_TEMPO_SEGMENT"], 0.88),
         sec(97, "yellow", ["GRID_FOLDED", "GRID_TEMPO_SEGMENT"], 0.8),
         sec(105, "red", ["GRID_FOLDED", "GRID_ODD_BAR"], 1.0),
         sec(121, "green", [], 1.0, many),
         sec(129, "yellow", ["GRID_BEAT_RESIDUAL", "GRID_DOWNBEAT_MISMATCH"], 0.88, many)]
    got = [s["bars"][0] for s in RP.pick_excerpts(S, 4)]
    assert got[0] == 105 and {89, 97} <= set(got) and 121 not in got
    assert [s["bars"][0] for s in RP.pick_excerpts(S, 12)][-1] == 121     # hints only after every grid sign


def test_tempo_that_still_does_not_fit_after_relevelling_is_refused():
    """A 6/8 excerpt read as 4/4 at quarter 194: x0.5 matches 97, but the thinned beats are then read as 2/4 at 64.7.
    The given tempo still does not fit the grid, so it is refused (the meter must be given), not silently replaced."""
    from punchstrip_draft.grid import GridManifestProblem, _build
    beats, db, dur = _dotted_quarter_beats()
    with pytest.raises(GridManifestProblem, match="grid.meter"):
        _build(beats, db, [], dur, tempo_bpm=97, _level_from=193.9)
