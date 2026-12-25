"""One test per detector rule that a mutation run could remove without any test noticing: each builds the smallest input on
both sides of the rule and asserts the verdict (never the constant). Drums: hand-made level tracks (5 ms frames). Bass:
a hand-made waveform and band levels for attack_cells, short synthetic stems for the tool's own gates."""
from __future__ import annotations

import numpy as np
import pytest

import synth
from mabiear import detect, stems

H, S, M = 0, 1, 2
HIT = 1100                                    # the frame of the hat the crash tests look at


def _sec(k):
    return k * detect.D_HOP / detect.DRUM_SR


def _track(clear=True):
    """A silent level track, with three clear crashes (-2 dB for 600 ms) that set the song's reference, and their hits."""
    f = {"x": np.full((2000, 3), -40.0)}
    ks = (200, 500, 800) if clear else ()
    for k in ks:
        f["x"][k:k + 120, S] = -2.0
    return f, [(_sec(k), "crash", False) for k in ks]


def _levels(f, *spans):
    """spans: (from frame, to frame, dB) after the hat, in the stereo high band."""
    for a, b, db in spans:
        f["x"][HIT + a:HIT + b, S] = db


def _hat(f, hits, *others):
    """The hat's verdict: ("here", dB), (second of the hit the crash moved to, dB) or (None, None)."""
    v = detect.drum_verdicts(f, sorted([*hits, (_sec(HIT), "closed_hat", False), *others]))
    i = len(hits)
    return ("here" if v["crash"][i] else v["crash_at"][i]), v["crash_db"][i]


# ---------------------------------------------------------------- crash

def test_short_wash_is_a_quiet_crash_also_in_a_song_without_clear_crashes():
    """How long a moved crash's wash lasts is read against the song's clear crashes. A song without any, or whose only
    crash barely shows in the stereo band, still has a reference: there too a wash that holds is a full crash, one that
    dies within 300 ms a quiet one, and one that is nearly gone by then no crash."""
    def moved(default, tail):
        f, hits = _track(clear=False)
        if default == "centred":
            f["x"][200:320, S] = -35.0
            hits = [(_sec(200), "crash", False)]
        _levels(f, (0, 26, -9.5), (26, 76, -3.0), (76, 146, tail))          # the wash begins 130 ms later, on a snare
        at, db = _hat(f, hits, (_sec(HIT + 26), "snare", False))
        assert at is None or at == pytest.approx(_sec(HIT + 26))
        return None if at is None else detect.crash_velocity(15, db)
    for default in ("none", "centred"):
        assert moved(default, -3.0) == 15, default                          # holds 600 ms
        assert moved(default, -10.0) in (12, 13), default
        assert moved(default, -18.0) == 8, default                          # half of full strength
        assert moved(default, -20.5) is None, default


def test_wash_that_returns_after_a_dip_belongs_to_the_hit_that_already_had_it():
    """The band rises sharply 190 ms after the hat, but only out of a short dip: when the level after the rise is about
    the hat's own level before it, the wash was the hat's all along and the crash stays there. When it is clearly
    louder than the hat was, the wash begins at the later hit."""
    snare = (_sec(HIT + 38), "snare", False)
    for own, stays in ((-3.0, True), (-5.5, True), (-8.5, False), (-9.5, False)):
        f, hits = _track()
        _levels(f, (0, 30, own), (30, 38, -14.0), (38, 158, -3.0))
        at, _ = _hat(f, hits, snare)
        assert at == ("here" if stays else pytest.approx(snare[0])), own


def test_only_a_wash_that_begins_60_to_350_ms_after_the_hit_is_another_hits():
    """A wash that fills up within some 50 ms is the slow bloom of the hit's own crash, and one that begins 400 ms later
    is not what kept this hit's floor high: in both cases the hit is judged by its own level."""
    for gap, moves in ((9, False), (11, False), (14, True), (40, True), (68, True), (73, False), (80, False)):
        f, hits = _track()
        _levels(f, (0, gap, -9.5), (gap, gap + 120, -3.0))
        later = _sec(HIT + gap)
        at, _ = _hat(f, hits, (later, "snare", False))
        assert at == (pytest.approx(later) if moves else "here"), f"{gap * 5} ms"


def test_late_wash_goes_to_a_crash_found_there_before_a_nearer_hit():
    """A snare right where the wash begins and a crash the default found 25 ms after it: the wash is that crash's, and no
    second one is written on the snare. A crash 45 ms away is not the one that begins here."""
    f, hits = _track()
    _levels(f, (0, 26, -9.5), (26, 146, -3.0))
    snare = (_sec(HIT + 26), "snare", False)
    for away, target in ((5, "crash"), (-5, "crash"), (9, "snare")):
        crash = (_sec(HIT + 26 + away), "crash", False)
        at, _ = _hat(f, hits, snare, crash)
        assert at == pytest.approx(crash[0] if target == "crash" else snare[0]), away


# ---------------------------------------------------------------- hats: each condition as it stands today

RING, TAIL = (-20, 0), (0, 25)                # 100 ms before the hit; 125 ms from it on


@pytest.mark.parametrize("off_eighth,spans,snare,want", [
    # off an eighth: a weak attack while the band is still ringing
    (True, [(S, RING, -15), (S, TAIL, -15)], False, "drop"),
    (True, [(S, RING, -15), (S, TAIL, -8), (M, TAIL, 0)], True, "drop"),
    (True, [(S, RING, -15), (S, TAIL, -1), (M, TAIL, 0)], True, None),                  # a strong attack
    (True, [(S, RING, -21), (S, TAIL, -21)], False, None),                              # the ring has died away
    # a strong tail in both bands after a quiet lead-in
    (False, [(S, TAIL, -12), (H, TAIL, -12)], False, "open_hat"),
    (True, [(S, TAIL, -12), (H, TAIL, -12)], False, "open_hat"),
    (False, [(S, TAIL, -20), (H, TAIL, -12)], False, None),                             # little of it in the stereo band
    (False, [(S, TAIL, -12), (H, TAIL, -21)], False, None),                             # little of it in the mono band
    (False, [(S, RING, -15), (S, TAIL, -12), (H, TAIL, -12)], False, None),             # it was ringing before
    # on an eighth: a tail as loud as the attack that dies down later, whatever body lies under it
    (False, [(S, TAIL, -5), (M, TAIL, 0)], False, "open_hat"),
    (True, [(S, TAIL, -5), (M, TAIL, 0)], False, None),
    (False, [(S, TAIL, -6), (S, (0, 5), -1), (M, TAIL, 0)], False, None),               # the attack stands out
    (False, [(S, (0, 120), -5), (M, TAIL, 0)], False, None),                            # it does not die down
])
def test_hat_rules_condition_by_condition(off_eighth, spans, snare, want):
    """What each condition of the hat rules decides today, on a closed hat (levels in dB in the stereo, mono and body
    bands). A record of the present behaviour: whether these are the right limits is a question for listening."""
    f, _ = _track(clear=False)
    for band, (a, b), db in spans:
        f["x"][HIT + a:HIT + b, band] = db
    hits = [(_sec(HIT), "closed_hat", off_eighth)] + ([(_sec(HIT + 2), "snare", False)] if snare else [])
    assert detect.drum_verdicts(f, hits)["hats"][0] == want


# ---------------------------------------------------------------- bass: a missing repeated attack

T, CELL = 0.5, 0.125


def _attack(pitch=28.0, rise_mid=9.0, rise_full=6.0, peak=-3.0, noise=0.0):
    """The verdict on one cell: a low tone at `pitch` with white noise under it, and band levels that rise into the cell
    by the given amounts (160-500 Hz and 40-1100 Hz) up to `peak` in the full band."""
    n = detect.B_SR
    t = np.arange(n) / detect.B_SR
    f0 = 440 * 2 ** ((pitch - 69) / 12)
    y = sum(a * np.sin(2 * np.pi * f0 * k * t) for k, a in ((1, .5), (2, 1.0), (3, .6), (4, .3)))
    y = y + noise * np.random.default_rng(4).standard_normal(n)
    E = np.full((n // detect.B_STEP, 4), -3.0)
    i = int(round(T * detect.B_SR / detect.B_STEP))
    E[:, 3] = peak
    E[:i, 1] -= rise_mid
    E[:i, 3] -= rise_full
    row, = detect.attack_cells({"y": y, "E": E}, [(T, CELL)])
    return row


def test_bass_attack_needs_a_rise_of_the_whole_band():
    """A rise in the overtones alone (a finger noise, bleed) is no new bass note: the whole band has to rise with it."""
    assert _attack()["pitch"] == 28
    assert _attack(rise_full=4.0)["pitch"] == 28
    assert _attack(rise_full=2.0)["pitch"] is None
    assert _attack(rise_full=0.0)["pitch"] is None


def test_bass_attack_needs_the_level_of_a_played_note():
    """The same rise far under the song's bass level is a residue of the separation, not a note."""
    assert _attack(peak=-10.5)["pitch"] == 28
    assert _attack(peak=-13.5)["pitch"] is None
    assert _attack(peak=-30.0)["pitch"] is None


def test_bass_attack_needs_a_periodic_waveform():
    """Under more and more noise the strongest period stays that of the low note; a note is added only while the
    waveform clearly repeats."""
    for noise, found in ((0.0, True), (0.35, True), (0.75, False), (1.0, False)):
        row = _attack(noise=noise)
        assert abs(row["f"] - 28) < 0.35, (noise, row)            # so it is not the tuning rule that decides
        assert (row["pitch"] == 28) is found, (noise, row)


def test_bass_attack_needs_a_pitch_near_a_note():
    """A period between two notes names neither of them."""
    for off, found in ((0.0, 28), (0.3, 28), (-0.3, 28), (0.46, None), (-0.46, None)):
        row = _attack(28 + off)
        assert abs(row["f"] - 28 - off) < 0.05, row
        assert row["pitch"] == found, (off, row)


# ---------------------------------------------------------------- bass: the stem tool's poorly voiced bars

def _bass_tool(tmp_path, monkeypatch, starts, tones, voiced, detectors, pitch):
    """stems._bass_detectors at 120 BPM, bar 1 from 0.5 s: tones [(sec, MIDI, length)] sound, `starts` are the notes the
    tracker wrote at `pitch` (each until the next start), voiced = the tracked share per bar."""
    y = np.zeros(int(5.5 * 22050))
    for sec, p, dur in tones:
        x = synth.bass_tone(p, dur)
        a = int(round(sec * 22050))
        y[a:a + x.size] += x
    path = synth.write_wav(tmp_path / "bass.wav", y.astype(np.float32), 22050)
    g = stems.Grid(120.0, 0.5, 4, 4, 1)
    monkeypatch.setattr(stems, "_measure_voiced", lambda *a: voiced)
    notes = []
    for sec, end in zip(starts, [*starts[1:], 4.5]):
        tick = int(round(g.sec2tick(sec)))
        pos, m, b, tib = g.pos(tick)
        notes.append({"pos": pos, "tick": tick, "measure": m, "beat": b, "tick_in_beat": tib, "pitch": pitch,
                      "name": "x", "len": int(round(g.sec2tick(end))) - tick, "octave_ambiguous": False,
                      "octave_reasons": [], "sec": sec})
    got, info = stems._bass_detectors(path, stems._load(path, stems.BASS_SR), stems.BASS_SR, g, {}, notes, detectors, 23, 71)
    return got, info


@pytest.mark.parametrize("voiced,bars", [({1: 0.42, 2: 0.58}, [1]), ({1: 0.58, 2: 0.42}, [2]), ({1: None, 2: 0.9}, []),
                                         ({1: 0.1, 2: 0.1}, [1, 2])])
def test_stem_bass_tool_adds_attacks_only_in_poorly_tracked_bars(tmp_path, monkeypatch, voiced, bars):
    """The same re-struck low note in two bars, each written as one long note: the missing attacks are added where the
    pitch tracker lost the bass, and a bar it followed well (or one too quiet to say) keeps its notes."""
    tones = [(0.5 + i * 0.25, 28, 0.25) for i in range(16)]
    got, info = _bass_tool(tmp_path, monkeypatch, [0.5, 2.5], tones, voiced, ("bass",), 28)
    added = [n for n in got if n.get("detector") == "bass"]
    assert sorted({n["measure"] for n in added}) == bars
    assert len(added) == info["bass"]["added"] >= 5 * len(bars)


@pytest.mark.parametrize("voiced,pitches", [({1: 0.42, 2: 0.58}, [26, 38]), ({1: 0.58, 2: 0.42}, [38, 26]),
                                            ({1: None, 2: 0.9}, [38, 38])])
def test_stem_bass_tool_lowers_an_octave_only_in_poorly_tracked_bars(tmp_path, monkeypatch, voiced, pitches):
    """The same note, written an octave above what sounds, in two bars: only the one in the poorly tracked bar moves."""
    tones = [(0.5, 26, 0.5), (2.5, 26, 0.5)]
    got, info = _bass_tool(tmp_path, monkeypatch, [0.5, 2.5], tones, voiced, ("bass-octave",), 38)
    assert [n["pitch"] for n in got] == pitches
    assert info["bass-octave"]["lowered"] == pitches.count(26)
