"""0.8.0 filters on synthetic hits and notes: the snare prior (kick clicks and off-slot snares in a learned backbeat),
the confident side stick, and the lead snap of pitches sung between two semitones. Each test closes a class:
false hits are dropped, real grooves of any shape (2 and 4, half time, 3/4, no backbeat at all) keep every hit, and
the "all" / "off" switches give the earlier behaviour back."""
import json
import re

import mido
import numpy as np
import pytest
import soundfile as sf

from conftest import steady_beats
from punchstrip_draft import cli
from punchstrip_draft import drums as DR
from punchstrip_draft import lead as L
from punchstrip_draft import pipeline as PL
from punchstrip_draft.grid import build_grid

BPM = 120.0
Q = 60 / BPM


def _grid(bpb=4, n_bars=16):
    beats, downbeats = steady_beats(bpm=BPM, n=n_bars * bpb + 8, bpb=bpb)
    return build_grid(beats, downbeats, [], (n_bars * bpb + 8) * Q + 1, auto_rephase=False)


def _beat(g, bar, beat, frac=0.0):
    return g.bars[bar].start + (beat + frac) * Q


def _count(hits, cls):
    return sum(1 for h in hits if h[1] == cls)


def _backbeat_song(g, n_bars=16):
    """kick on 1 and 3, snare on 2 and 4 (true), and the stem's two kinds of false snares."""
    true, false = [], []
    for b in range(n_bars):
        true += [[_beat(g, b, 0), "kick", 0.9], [_beat(g, b, 2), "kick", 0.9],
                 [_beat(g, b, 1), "snare", 0.9], [_beat(g, b, 3), "snare", 0.85]]
        false += [[_beat(g, b, 0) + 0.01, "snare", 0.35]]                 # the kick's click, low confidence
        if b % 2:                                                          # guitar bleed off the backbeat,
            false += [[_beat(g, b, (b * 3 % 8) / 2 + 0.25), "snare", 0.65]]   # never twice in the same place
    return true, false


def test_snare_prior_drops_kick_clicks_and_off_backbeat_snares():
    g = _grid()
    true, false = _backbeat_song(g)
    out, info = DR.filter_hits(g, true + false)
    assert sorted(map(tuple, out)) == sorted(map(tuple, true))
    assert info["dropped"] == {"snare_on_kick_low_conf": 16, "snare_off_learned_backbeat": 8}
    assert info["backbeat_blocks"] == 2           # bars 0-15; the grid's spare bars at the end have no hits
    # an extra snare in the same place every other bar is part of the groove: learned, kept
    extra = [[_beat(g, b, 2, 0.5), "snare", 0.65] for b in range(1, 16, 2)]
    out, info = DR.filter_hits(g, true + extra)
    assert _count(out, "snare") == _count(true, "snare") + len(extra) and not info["dropped"]


@pytest.mark.parametrize("shape", ["half_time", "waltz", "no_backbeat", "sparse"])
def test_songs_without_a_two_and_four_backbeat_keep_every_snare(shape):
    g = _grid(bpb=3 if shape == "waltz" else 4)
    hits = []
    for b in range(16):
        hits.append([_beat(g, b, 0), "kick", 0.9])
        if shape == "half_time":                 # one snare on 3: the learned slot is 3, not 2 and 4
            hits.append([_beat(g, b, 2), "snare", 0.9])
        elif shape == "waltz":                   # 3/4: snares on 2 and 3
            hits += [[_beat(g, b, 1), "snare", 0.8], [_beat(g, b, 2), "snare", 0.8]]
        elif shape == "no_backbeat":             # a new place in every bar: nothing to learn, nothing dropped
            hits.append([_beat(g, b, (b * 5 % 16) / 4), "snare", 0.8])
        elif shape == "sparse" and b % 4 == 3:   # a snare in one bar of four: too little evidence for a prior
            hits += [[_beat(g, b, 1, 0.5), "snare", 0.8], [_beat(g, b, 3), "snare", 0.8]]
    out, info = DR.filter_hits(g, hits)
    assert _count(out, "snare") == _count(hits, "snare") and not info["dropped"]


def test_filter_suggestions_use_raw_class_totals_and_respect_explicit_modes():
    g = _grid()
    hits = [[_beat(g, b, 0), cls, 0.35] for b in range(8) for cls in ("kick", "snare", "side_stick")]
    assert not DR.filter_hits(g, hits[:-3])[1]["suggestions_ko"]
    lines = DR.filter_hits(g, hits)[1]["suggestions_ko"]
    assert len(lines) == 2
    assert "스네어 8타 중 8타" in lines[0] and "--drums-snare all" in lines[0]
    assert "사이드 스틱 8타 중 8타" in lines[1] and "--drums-side-stick all" in lines[1]
    for mode in ("all", "none"):
        assert not DR.filter_hits(g, hits, snare="all", side_stick=mode)[1]["suggestions_ko"]


def test_a_strong_snare_on_a_kick_is_kept():
    g = _grid()
    true, _ = _backbeat_song(g)
    flam = [[_beat(g, 4, 0) + 0.01, "snare", 0.9]]           # a confident snare with the kick on the downbeat ...
    out, _ = DR.filter_hits(g, true + flam, nb=64)
    # ... passes step 1 (only low-confidence hits on a kick are clicks); step 2 then decides by the learned slots
    assert _count(out, "snare") == _count(true, "snare")
    out_all, info = DR.filter_hits(g, true + flam, snare="all")
    assert _count(out_all, "snare") == _count(true, "snare") + 1 and not info["dropped"]


def test_recurring_offbeat_stick_requires_four_bars_and_clear_attack(tmp_path):
    g = _grid()
    sr = 44100
    y = np.zeros(20 * sr)
    hits = []

    def hit(b, beat, cls, *, gain=1, bass=0, hiss=0.7, mid=0.5):
        t = _beat(g, b + 1, beat)
        hits.append([t, cls, 0.7])
        start = round(t * sr)
        x = np.arange(round(sr * 0.025)) / sr

        def tone(hz):
            return np.sin(2 * np.pi * hz * x)

        y[start:start + len(x)] += 0.1 * gain * (tone(2500) + mid * tone(800) + bass * tone(80) + hiss * tone(7500))
        return t

    for b in range(8):
        hit(b, 1, "snare")
    sticks = [hit(b, 0.5, "side_stick") for b in range(4)]
    hit(4, 0.5, "side_stick", gain=0.25)
    hit(5, 0.5, "side_stick", bass=1)
    hit(6, 0.5, "side_stick", hiss=2)
    hit(7, 0.5, "side_stick", mid=0)
    hit(8, 0.5, "side_stick", hiss=0.1)
    hit(8, 1.5, "side_stick", mid=2)  # strong enough, but a different band balance
    hits.append([_beat(g, 8, 1), "side_stick", 0.7])  # same sound, but already a snare
    path = tmp_path / "drums.wav"
    sf.write(path, y, sr)
    for snare in ("prior", "all"):
        out, _ = DR.filter_hits(g, hits, snare=snare, drum_stem=path)
        assert [t for t, cls, _ in out if cls == "side_stick"] == sticks
    assert _count(DR.filter_hits(g, hits[1:], drum_stem=path)[0], "side_stick") == 0
    # Without the fourth bar, even several copies in another bar cannot qualify.
    few = [h for h in hits if h[0] != sticks[-1]]
    few += [[sticks[0], "side_stick", 0.7]] * 5
    assert _count(DR.filter_hits(g, few, drum_stem=path)[0], "side_stick") == 0

    # Preserve the attack shape below the silence floor without PCM quantization.
    sf.write(path, y * 1e-4, sr, subtype="FLOAT")
    assert _count(DR.filter_hits(g, hits, drum_stem=path)[0], "side_stick") == 0


@pytest.mark.parametrize("corrupt", [False, True])
def test_unavailable_stem_keeps_groove_only(tmp_path, corrupt):
    g = _grid()
    hits = [[_beat(g, b, 1), "snare", 0.7] for b in range(1, 9)]
    hits += [[_beat(g, b, 0.5), "side_stick", 0.7] for b in range(1, 5)]
    hits.append([_beat(g, 1, 1.1), "side_stick", 0.7])
    expected, _ = DR.filter_hits(g, hits)
    assert _count(expected, "side_stick") == 1
    path = tmp_path / "drums.wav"
    if corrupt:
        path.write_bytes(b"invalid audio")
    with pytest.warns(RuntimeWarning, match="소리 검사"):
        out, _ = DR.filter_hits(g, hits, drum_stem=path)
    assert out == expected


def test_side_stick_spread_is_not_written_but_a_cross_stick_groove_is():
    g = _grid()
    true, _ = _backbeat_song(g, n_bars=8)                     # bars 0-7: snare backbeat
    spread = [[_beat(g, b, (b * 7 % 16) / 4), "side_stick", 0.6] for b in range(8)]
    cross = [[_beat(g, b, k), "side_stick", 0.8] for b in range(8, 16) for k in (1, 3)]     # bars 8-15: cross-stick
    out, info = DR.filter_hits(g, true + spread + cross)
    kept = sorted(h[0] for h in out if h[1] == "side_stick")
    assert kept == sorted(h[0] for h in cross)
    assert info["dropped"] == {"side_stick_not_confident": len(spread)}
    # a cross-stick in place of the snare inside a backbeat block is a groove too
    swap = [h for h in true if not (h[1] == "snare" and abs(h[0] - _beat(g, 5, 1)) < 1e-6)]
    out, _ = DR.filter_hits(g, swap + [[_beat(g, 5, 1), "side_stick", 0.7]])
    assert _count(out, "side_stick") == 1
    # ... but not on top of a snare (one stroke labelled twice)
    out, _ = DR.filter_hits(g, true + [[_beat(g, 5, 1) + 0.005, "side_stick", 0.7]])
    assert _count(out, "side_stick") == 0
    # a side stick on every downbeat is not a cross-stick groove
    out, _ = DR.filter_hits(g, [[_beat(g, b, 0), "side_stick", 0.8] for b in range(16)])
    assert _count(out, "side_stick") == 0


def test_all_and_none_switches():
    g = _grid()
    true, false = _backbeat_song(g)
    hits = true + false + [[_beat(g, b, 1, 0.25), "side_stick", 0.6] for b in range(16)]
    out, info = DR.filter_hits(g, hits, snare="all", side_stick="all")
    assert out == hits and not info["dropped"]
    out, info = DR.filter_hits(g, hits, snare="all", side_stick="none")
    assert _count(out, "side_stick") == 0 and info["dropped"] == {"side_stick_not_written": 16}
    with pytest.raises(ValueError):
        DR.filter_hits(g, hits, snare="loud")
    with pytest.raises(ValueError):
        DR.filter_hits(g, hits, side_stick="maybe")


# ---- lead snap -----------------------------------------------------------------------------------------------------

def test_key_snap_moves_only_ambiguous_notes_to_the_key():
    rows = [[0.0, 0.4, 60.6],      # between C (in C major) and C#: rounds to C#, snaps to C
            [0.5, 0.9, 63.55],     # between D# and E: rounds to E already (counted ambiguous, not changed)
            [1.0, 1.4, 63.45],     # rounds to D#, snaps to E
            [1.5, 1.9, 61.1],      # a clearly sung C#: stays (a chromatic note is the singer's choice)
            [2.0, 2.4, 64.4]]      # between E and F, both in the key: "key" cannot decide
    out, info = L.snap_ambiguous(rows, {"used": "C major"}, [], "key")
    assert [round(r[2]) for r in out] == [60, 64, 64, 61, 64]
    assert out[3][2] == 61.1 and out[4][2] == 64.4
    assert info["ambiguous"] == 4 and info["by_key"] == 2 and info["by_chord"] == 0


def test_key_chord_snap_breaks_in_key_ties_with_the_chord():
    rows = [[0.0, 0.4, 64.4], [1.0, 1.4, 64.4]]
    chords = [[0.0, 0.5, "F", "maj", 0.8], [1.0, 1.5, "C", "maj", 0.8]]
    out, info = L.snap_ambiguous(rows, "C major", chords, "key+chord")
    assert [r[2] for r in out] == [65.0, 64.0] and info["by_chord"] == 1


def test_minor_keys_flats_and_no_key():
    out, _ = L.snap_ambiguous([[0, 1, 62.6]], "A minor", [], "key")        # D# is not in A minor: D
    assert out[0][2] == 62.0
    out, _ = L.snap_ambiguous([[0, 1, 65.6]], "Eb major", [], "key")       # F# is not in E flat major: F
    assert out[0][2] == 65.0
    rows = [[0, 1, 60.6]]
    for key in (None, "", {"used": None}, "H dorian"):
        out, info = L.snap_ambiguous(rows, key, [], "key")
        assert out == rows and info["skipped"]
    out, info = L.snap_ambiguous(rows, "C major", [], "off")
    assert out == rows and info["ambiguous"] == 0
    with pytest.raises(ValueError):
        L.snap_ambiguous(rows, "C major", [], "nearest")


# ---- the whole run with the stages mocked -----------------------------------------------------------------------

from test_pipeline import BEATS, _paths, _write_mix, mocked  # noqa: E402,F401  (fixture)


def _drum_keys(out):
    m = mido.MidiFile(str(out / "roles.mid"))
    t = next(t for t in m.tracks if any(x.type == "track_name" and x.name == "drums" for x in t))
    return [x.note for x in t if x.type == "note_on" and x.velocity > 0]


def test_the_run_writes_filtered_drums_by_default_and_all_on_request(mocked, tmp_path, monkeypatch):
    inner = PL.run_ear

    def ear(paths, croot, d, job):
        r = inner(paths, croot, d, job)
        if job["task"] == "drums":            # false side sticks between the beats, as the stem labels them
            r = {"hits": r["hits"] + [[b + Q * 0.25, "side_stick", 0.6] for b in BEATS[::3]]}
        return r
    monkeypatch.setattr(PL, "run_ear", ear)
    mix = _write_mix(tmp_path / "song.wav")
    out = tmp_path / "out"
    PL.run(mix, out, _paths(tmp_path), PL.Options(quiet=True))
    J = json.loads((out / "draft_report.json").read_text(encoding="utf-8"))
    flt = J["roles"]["drums"]["filter"]
    assert flt["snare"] == "prior" and flt["side_stick"] == "confident" and flt["dropped"]["side_stick_not_confident"]
    assert 37 not in _drum_keys(out) and "snap" not in J["roles"]["lead"]
    out2 = tmp_path / "out2"
    PL.run(mix, out2, _paths(tmp_path), PL.Options(quiet=True, drums_snare="all", drums_side_stick="all",
                                                    lead_snap="key"))
    assert 37 in _drum_keys(out2)
    J2 = json.loads((out2 / "draft_report.json").read_text(encoding="utf-8"))
    assert J2["roles"]["lead"]["snap"]["mode"] == "key"


def test_cli_switches_reach_the_options(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(PL, "run", lambda audio, out, paths, opts: seen.append(opts))
    monkeypatch.setattr(cli, "resolve", lambda **k: None)
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"x")
    assert cli.run_cmd([str(wav), "--out", str(tmp_path / "o")], False) == 0
    assert cli.run_cmd([str(wav), "--out", str(tmp_path / "o"), "--drums-snare", "all", "--drums-side-stick", "none",
                        "--lead-snap", "key+chord"], False) == 0
    assert [(o.drums_snare, o.drums_side_stick, o.lead_snap) for o in seen] == [
        ("prior", "confident", "off"), ("all", "none", "key+chord")]
    with pytest.raises(SystemExit):
        cli.run_cmd([str(wav), "--out", str(tmp_path / "o"), "--lead-snap", "nearest"], False)


# ---- the filter: both switches, a roll, the song's tail --------------------------------------------------------------

def test_side_stick_filter_does_not_depend_on_the_snare_switch():
    """The backbeat is learned for both snare modes, and a side stick next to a snare is refused in either branch."""
    g = _grid()
    true, _ = _backbeat_song(g)
    dup = [[h[0] + 0.005, "side_stick", 0.7] for h in true if h[1] == "snare"]       # one stroke labelled twice
    for snare in ("prior", "all"):
        out, _ = DR.filter_hits(g, true + dup, snare=snare)
        assert _count(out, "side_stick") == 0, snare
        swap = [h for h in true if not (h[1] == "snare" and abs(h[0] - _beat(g, 5, 1)) < 1e-6)]
        out, _ = DR.filter_hits(g, swap + [[_beat(g, 5, 1), "side_stick", 0.7]], snare=snare)
        assert _count(out, "side_stick") == 1, snare                                  # a cross-stick in its place
    # the groove branch (a block without a snare backbeat) refuses a side stick on a snare too
    cross = [[_beat(g, b, k), "side_stick", 0.8] for b in range(8, 16) for k in (1, 3)]
    lone = [[_beat(g, 10, 1) + 0.005, "snare", 0.9]]
    for snare in ("prior", "all"):
        out, info = DR.filter_hits(g, true[:32] + cross + lone, snare=snare)         # backbeat in bars 0-7 only
        assert _count(out, "side_stick") == len(cross) - 1, snare
        assert info["backbeat_blocks"] == 1


def test_learned_slots_count_bars_not_hits():
    """A roll in one bar must not become the block's backbeat (it used to drop the snares of the other bars)."""
    g = _grid()
    roll = [[_beat(g, 0, 3) + k * 0.01, "snare", 0.9] for k in range(5)]                # five hits on one cell, one bar
    others = [[_beat(g, b, b - 0.5), "snare", 0.9] for b in (1, 2, 3)]                  # cells 2, 6, 10: one bar each
    assert DR.learned_slots(g, roll + others) == {}
    out, info = DR.filter_hits(g, roll + others)
    assert _count(out, "snare") == 8 and not info["dropped"]


def test_one_stray_hit_per_bar_in_a_short_tail_is_never_a_groove():
    """A 4-bar tail (its own block) with two lone side sticks on beats: each cell is in one bar only."""
    g = _grid()                                              # 20 grid bars: blocks 0-7, 8-15, 16-19
    assert len(g.bars) == 20
    hits = [[_beat(g, 17, 1), "side_stick", 0.7], [_beat(g, 18, 2), "side_stick", 0.7]]
    assert DR.learned_slots(g, hits) == {}
    out, _ = DR.filter_hits(g, hits)
    assert _count(out, "side_stick") == 0
    # the same two cells repeated in two bars each are a groove and stay
    rep = hits + [[_beat(g, 16, 1), "side_stick", 0.7], [_beat(g, 19, 2), "side_stick", 0.7]]
    out, _ = DR.filter_hits(g, rep)
    assert _count(out, "side_stick") == 4


def test_the_report_counts_what_is_written_to_the_midi(mocked, tmp_path, monkeypatch):
    """roles.drums.written counts the notes in the drums track per class: no ghost (not written by default), no class
    without a GM key, one per (tick, key)."""
    inner = PL.run_ear

    def ear(paths, croot, d, job):
        r = inner(paths, croot, d, job)
        if job["task"] == "drums":
            r = {"hits": r["hits"] + [[b + Q * 0.5, "ghost", 0.3] for b in BEATS[:8]]
                 + [[b, "side_stick", 0.7] for b in BEATS[1:17:2]]  # all double a written snare
                 + [[b + Q * 0.25, "unknown", 0.6] for b in BEATS[:8]]
                 + [[h[0] + 0.001, h[1], h[2]] for h in r["hits"] if h[1] == "kick"][:4]}   # same tick, same key
        return r
    monkeypatch.setattr(PL, "run_ear", ear)
    mix = _write_mix(tmp_path / "song.wav")
    out = tmp_path / "out"
    PL.run(mix, out, _paths(tmp_path), PL.Options(quiet=True))
    D = json.loads((out / "draft_report.json").read_text(encoding="utf-8"))["roles"]["drums"]
    assert "ghost" not in D["written"] and "unknown" not in D["written"]
    suggestion, = D["filter"]["suggestions_ko"]
    assert "--drums-side-stick all" in suggestion
    assert suggestion in (out / "draft_report.md").read_text(encoding="utf-8")
    assert sum(D["written"].values()) == D["notes_in_midi"] == len(_drum_keys(out))
    assert D["written"].get("kick", 0) == sum(1 for k in _drum_keys(out) if k == 36)


GM_NAME = {36: "kick", 38: "snare", 37: "side_stick", 42: "closed_hat", 46: "open_hat", 49: "crash", 51: "ride"}


@pytest.mark.parametrize("ghosts", [False, True])
def test_the_drum_line_describes_the_midi_and_every_hit_is_accounted_for(mocked, tmp_path, monkeypatch, ghosts):
    """The md's drum line printed the hits as heard: it named side sticks that are not in roles.mid and not the open
    hats that are. Now its classes and numbers are those of the MIDI, with heard -> written where they differ; and the
    counts by reason (detectors, filter, not_written) add up from the hits heard to the notes written."""
    inner = PL.run_ear

    def ear(paths, croot, d, job):
        r = inner(paths, croot, d, job)
        if job["task"] != "drums":
            return r
        hits = (r["hits"] + [[b + Q * 0.25, "side_stick", 0.7] for b in BEATS]
                + [[b + Q * 0.5, "ghost", 0.3] for b in BEATS]
                + [[b + Q * 0.75, "unknown", 0.6] for b in BEATS[:8]] + [[b + 0.004, "kick", 0.5] for b in BEATS[::2]])
        hats = [i for i, h in enumerate(hits) if h[1] == "closed_hat"]
        would = [None] * len(hits)
        for i in hats[::2]:
            would[i] = {"hats": "open_hat", "hats_on_eighth": "open_hat", "hats_off_eighth": "open_hat"}
        for i in hats[1:20:2]:
            would[i] = {"hats": "drop", "hats_on_eighth": "drop", "hats_off_eighth": "drop"}
        for i in hats[21:40:4]:
            would[i] = {"crash_at": hits[i][0] + Q / 2, "crash_db": -1.0}
        return {"hits": hits, "would": would, "stereo": {"kind": "stereo", "width_db": -3.0},
                "dropped": {"snare_body_in_low_band": 5, "before_start": 0, "duplicate_on_grid": 2}}
    monkeypatch.setattr(PL, "run_ear", ear)
    out = tmp_path / "out"
    PL.run(_write_mix(tmp_path / "song.wav"), out, _paths(tmp_path), PL.Options(quiet=True, drums_ghosts=ghosts))
    midi = {}
    for k in _drum_keys(out):
        midi[GM_NAME[k]] = midi.get(GM_NAME[k], 0) + 1
    D = json.loads((out / "draft_report.json").read_text(encoding="utf-8"))["roles"]["drums"]
    line, = [x for x in (out / "draft_report.md").read_text(encoding="utf-8").splitlines() if x.startswith("- drums:")]
    n, said = re.match(r"- drums: (\d+)음 \(([^)]*)\)", line).groups()
    said = {k: int(v) for k, v in (x.split() for x in said.split(", "))}
    if ghosts:                                                            # ghosts share the snare's key
        said["snare"] += said.pop("ghost")
    assert int(n) == sum(midi.values()) and said == midi and "side_stick" not in said and "open_hat" in said
    diff = dict(x.split() for x in re.search(r"들은 수→쓴 수: ([^;(]*)", line).group(1).strip().split(", "))
    assert diff == {k: f"{D['counts'].get(k, 0)}→{D['written'].get(k, 0)}" for k in {*D["counts"], *D["written"]}
                    if D["counts"].get(k, 0) != D["written"].get(k, 0)}
    assert {"side_stick", "open_hat", "closed_hat", "crash", "unknown", "kick"} <= set(diff)
    assert ("--drums-ghosts" in line) is ("ghost" in diff) is (not ghosts)
    assert "분석에서 뺀 소리 7 " in line and D["ear_dropped"] == {"snare_body_in_low_band": 5, "duplicate_on_grid": 2}
    ch = {k: v for d in ("hats", "crash") for k, v in D["detectors"][d]["changed"].items()}
    assert ch["removed"] and ch["late_wash->crash"] and {"no_drum_key", "same_tick"} <= set(D["not_written"])
    assert (sum(D["counts"].values()) + ch["late_wash->crash"] - ch["removed"] - sum(D["filter"]["dropped"].values())
            - sum(D["not_written"].values())) == D["notes_in_midi"] == len(_drum_keys(out))


def test_the_drum_line_without_drums_and_without_changes():
    from punchstrip_draft.report import drum_line
    d = {"counts": {}, "written": {}, "check": [], "ghosts_written": False}
    assert drum_line(d) == "- drums: 0음"
    d = {"counts": {"kick": 4, "snare": 2}, "written": {"kick": 4, "snare": 2}, "check": ["snare"], "ear_dropped": {}}
    assert drum_line(d) == "- drums: 6음 (kick 4, snare 2); 확인 필요 클래스: snare"


def test_a_one_bar_tail_learns_from_its_own_bars_only():
    """The song's last block is one bar: it has no evidence of its own, so its snares stay (an ending that leaves the
    groove, a final hit on 1, is not dropped on the block before it) and its lone side stick is not a groove."""
    g = _grid(n_bars=13)                                      # 17 grid bars: blocks 0-7, 8-15, 16
    assert len(g.bars) == 17
    true, _ = _backbeat_song(g, n_bars=17)
    ending = [[_beat(g, 16, 0) + 0.002, "snare", 0.9], [_beat(g, 16, 2, 0.5), "side_stick", 0.8]]
    out, info = DR.filter_hits(g, true + ending)
    assert _count(out, "snare") == _count(true, "snare") + 1 and _count(out, "side_stick") == 0
    assert info["blocks"] == 3 and info["backbeat_blocks"] == 2
    assert DR.block_of(16, 17, 8) == 2 and DR.block_of(16, 17, 8, tail=True) == 1
