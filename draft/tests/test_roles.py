"""Role post-processing on synthetic material: bass repeated-note split (eighth-note bass vs held bass, from real
synthetic audio), lead collisions and harmony flags, the two-pitch test on a two-voice passage, drums labels."""
import numpy as np

from conftest import SR, hz, saw, steady_beats, tone_seq
from punchstrip_draft import bass as B
from punchstrip_draft import drums as DR
from punchstrip_draft import features as FE
from punchstrip_draft import lead as L
from punchstrip_draft.grid import build_grid


def _grid(bpm=120.0, n=200):
    beats, downbeats = steady_beats(bpm=bpm, n=n)
    return build_grid(beats, downbeats, [], n * 60 / bpm + 1)


def _raw_pairs(starts, dur, pitch=40):
    """mabi-ear-like raw notes: touching same-pitch fragments."""
    return [{"t0": s, "t1": s + dur, "pitch": pitch, "onset": True, "confidence": 0.8} for s in starts]


def test_eighth_note_bass_keeps_repeats_held_bass_merges():
    q = 60 / 120.0
    # 20 s of plucked eighth notes on one pitch (re-struck), then 20 s of one held note broken into fragments
    eighths = [(i * q / 2, q / 2 - 0.005, 40) for i in range(80)]
    held = [(20.0 + k * 4.0, 3.98, 40) for k in range(5)]
    y1 =tone_seq(eighths, total=41.0, decay=0.12)
    y2 = tone_seq(held, total=41.0, decay=3.0)
    env, hop = FE.bass_envelope((y1 + y2).astype(np.float32), SR)
    raw = _raw_pairs([s for s, _, _ in eighths], q / 2) + \
        [{"t0": 20.0 + k * 0.5, "t1": 20.0 + (k + 1) * 0.5, "pitch": 40, "onset": True, "confidence": 0.8}
         for k in range(40)]   # pYIN broke the held notes into 0.5 s fragments (but there are real attacks every 4 s)
    notes, merged, kept = B.split_repeats(raw, env, hop, "split", gap=0.06)
    early = [n for n in notes if n["t0"] < 19.9]
    held = [n for n in notes if n["t0"] >= 19.9]
    assert len(early) >= 75                       # the eighth notes stay
    m, _, _ = B.split_repeats(raw, env, hop, "merge", gap=0.06)
    n, _, _ = B.split_repeats(raw, env, hop, "none", gap=0.06)
    # beyond one style window from the boundary the held passage merges, as mabi-ear merges it
    assert not [x for x in held if x["t0"] >= 20.0 + B.STYLE_WIN + 0.5] and held[-1]["t1"] >= 39.9
    assert len(m) < len(notes) < len(n)
    # manifest bass.repeats: 'none' in the held passage keeps pYIN's fragments there, 'merge' in the eighths merges
    o, _, _ = B.split_repeats(raw, env, hop, "split", gap=0.06, overrides=[(19.9, 41.0, "none"), (0.0, 10.0, "merge")])
    assert len([x for x in o if x["t0"] >= 19.9]) == 40
    assert len([x for x in o if x["t0"] < 10.0]) == 1 and len([x for x in o if 10.0 <= x["t0"] < 19.9]) >= 35


def test_bass_build_flags_low_notes_and_snaps():
    g = _grid()
    raw = {"notes": [{"t0": 2.51, "t1": 2.74, "pitch": 33, "onset": True, "confidence": 0.9,
                      "octave_ambiguous": True}, {"t0": 3.0, "t1": 3.5, "pitch": 45, "onset": True}]}
    notes, info = B.build(g, raw, None, 0.05)
    assert info["notes"] == 2
    assert "LOW_NOTE" in notes[0].tags and "OCTAVE_AMBIGUOUS" in notes[0].tags
    assert notes[0].tick % 120 == 0 and notes[0].end > notes[0].tick


def test_lead_collision_moves_to_next_cell():
    g = _grid()
    q16 = 60 / 120.0 / 4
    t = g.bars[3].start
    rows = [[t, t + 0.3, 60.0], [t + 0.2 * q16, t + 0.5, 62.0]]      # both snap to the same 16th
    notes = L.build(g, rows)
    assert [n.pitch for n in notes] == [60, 62]
    assert notes[1].tick - notes[0].tick == 120


def test_harmony_flags_from_disagreement():
    g = _grid()
    b = g.bars[4]
    g0 = [[b.start + i * 0.25, b.start + i * 0.25 + 0.2, 60.0 + (i % 3)] for i in range(8)]
    g1 = [[x[0] + 0.12, x[1], x[2] + 4] for x in g0]                     # the other seed: other pitches
    ear = [[x[0], x[1], int(x[2]) + 3, 0.5] for x in g0]
    sig = L.bar_signals(g, g0, g1, ear, None)
    flags = L.harmony_flags(sig)
    assert flags[b.n - 1] and sum(flags) == 1
    sig2 = L.bar_signals(g, g0, g0, [[a, c, int(p), 0.5] for a, c, p in g0], None)
    assert not any(L.harmony_flags(sig2))


def test_two_pitch_test_on_a_two_voice_passage():
    C_one = _cqt(saw(hz(64), 1.0))
    C_two = _cqt(saw(hz(64), 1.0) + 0.8 * saw(hz(67), 1.0))           # a minor third above
    r1, _ = FE.two_pitch(C_one.mean(1), 64.0)
    r2, q = FE.two_pitch(C_two.mean(1), 64.0)
    assert r2 > 0.4 > r1 and q == 67


def _cqt(y):
    import librosa
    return np.abs(librosa.cqt(y.astype(np.float32), sr=SR, hop_length=256, fmin=librosa.midi_to_hz(FE.FMIN_MIDI),
                              n_bins=FE.BPO * 7, bins_per_octave=FE.BPO))


def test_drum_labels_bleed_and_density():
    g = _grid()
    hits = [[g.bars[2].start + i * 0.125, "snare", 0.4] for i in range(32)]   # a snare on every 16th of 2 bars
    feats = {"hop_s": 0.05, "drum_harm": [0.7] * 2000, "drum_db": [-10.0] * 2000}
    lab = DR.section_labels(g, hits, feats, (3, 4))
    assert "DRUMS_BLEED" in lab["codes"] and "SNARE_DENSE" in lab["codes"] and "snare" in lab["check"]
    notes = DR.build(g, hits)
    assert all(n.pitch == 38 for n in notes) and len(notes) == 32
    norm, info = DR.normalise_patterns(g, DR.build(g, [[b.start, "kick", 0.9] for b in g.bars[:10]]))
    assert info["patterns"] >= 1


def test_ghost_hits_stay_out_of_the_snare_lane_by_default():
    g = _grid()
    b = g.bars[3].start
    hits = [[b, "snare", 0.9], [b + 0.25, "ghost", 0.3], [b + 0.5, "side_stick", 0.8], [b + 0.75, "kick", 0.9]]
    notes = DR.build(g, hits)
    assert sorted(n.pitch for n in notes) == [36, 37, 38]          # one snare, the side stick on 37, no ghost
    with_ghosts = DR.build(g, hits, ghosts=True)
    assert sorted(n.pitch for n in with_ghosts) == [36, 37, 38, 38]


def test_long_runs_of_one_bass_pitch_are_asked_about():
    from punchstrip_draft import report as RP
    g = _grid()
    eighths = [{"t0": g.bars[4].start + i * 0.25, "t1": g.bars[4].start + i * 0.25 + 0.24, "pitch": 40,
                "onset": True, "confidence": 0.8} for i in range(24)]          # bars 5-7 on one pitch
    other = [{"t0": g.bars[9].start + i * 0.5, "t1": g.bars[9].start + i * 0.5 + 0.45, "pitch": 40 + (i % 3),
              "onset": True, "confidence": 0.8} for i in range(8)]
    notes, _ = B.build(g, {"notes": eighths + other}, None, 0.05, mode="none")
    assert B.one_pitch_runs(g, notes) == [(5, 7)]
    flags = B.bar_flags(g, notes, {"notes": []}, None)
    light, codes = RP.bass_light(flags, 5, 8)
    assert "BASS_ONE_PITCH_RUN" in codes and light == "yellow"
    sec = [{"bars": [5, 8], "lights": {"bass": light, "grid": "green", "lead": "rest", "drums": "rest",
                                       "chords": "rest"}, "codes": codes}]
    q = [x for x in RP.questions(sec, grid=g, exact=RP.exact_bars(g, [], flags)) if x["kind"] == "bass_repeat"]
    assert len(q) == 1 and "bass.repeats" in q[0]["agent"] and q[0]["bars"] == [[5, 7]]
