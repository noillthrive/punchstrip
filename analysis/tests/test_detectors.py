"""Optional stem detectors (detect.py; stem_drum_hits / stem_bass_notes ``detectors``): off by default, refused names,
the rules on hand-made level tracks, the stereo gate, and the bass signal tests on synthetic low notes."""
from __future__ import annotations

import numpy as np
import pytest

import synth
from mabiear import detect, server, stems
from mabiear.io import EarError

# ---------------------------------------------------------------- names


def test_parse_names():
    assert detect.parse(None) == ()
    assert detect.parse([]) == ()
    assert detect.parse("all") == detect.NAMES
    assert detect.parse(["crash", "hats", "hats"]) == ("hats", "crash")
    assert detect.parse("bass-octave, BASS") == ("bass", "bass-octave")
    with pytest.raises(detect.DetectorError) as e:
        detect.parse(["hat"])
    assert "hats" in str(e.value) and "bass-octave" in str(e.value)
    with pytest.raises(detect.DetectorError):
        detect.parse([1])


def test_server_refuses_unknown_and_other_stem_names():
    from mabiear.detect import BASS_DETECTORS, DRUM_DETECTORS
    assert server._detectors(None, DRUM_DETECTORS) == ()
    assert server._detectors(["all"], DRUM_DETECTORS) == ("hats", "crash")
    assert server._detectors("all", BASS_DETECTORS) == ("bass", "bass-octave")
    for bad, allowed in ((["bass"], DRUM_DETECTORS), (["hats"], BASS_DETECTORS), (["snare"], DRUM_DETECTORS),
                         ("crash,open", DRUM_DETECTORS)):
        with pytest.raises(EarError) as e:
            server._detectors(bad, allowed)
        assert e.value.code == "BAD_ARGUMENT"


# ---------------------------------------------------------------- drum rules on hand-made level tracks

K = 200
SEC = K * detect.D_HOP / detect.DRUM_SR
H, S, M = 0, 1, 2


def _x():
    return {"x": np.full((600, 3), -40.0)}


def _verdict(feat, cls="closed_hat", odd=False):
    v = detect.drum_verdicts(feat, [(SEC, cls, odd)])
    return v["hats"][0], v["crash"][0]


def test_rules_quiet_hit_unchanged():
    assert _verdict(_x()) == (None, None)


def test_rule_crash_long_rising_stereo_floor():
    f = _x()
    f["x"][K:K + 120, S] = -5.0
    assert _verdict(f)[1] == "crash"
    assert _verdict(f, "ride")[1] == "crash"
    assert _verdict(f, "snare") == (None, None)            # only high-band classes
    f["x"][K - 20:K, S] = -6.0                              # it was already ringing: not a new crash
    assert _verdict(f)[1] is None


def test_rule_drop_open_hat_tail_on_off_eighth():
    f = _x()
    f["x"][K - 20:K + 10, S] = -15.0                        # ringing before, no new attack
    assert _verdict(f, odd=True) == ("drop", None)
    assert _verdict(f, odd=False)[0] != "drop"              # only on an off-eighth 16th
    v = detect.drum_verdicts(f, [(SEC, "closed_hat", False)])  # both slots travel with the hit
    assert v["hats_off_eighth"] == ["drop"] and v["hats_on_eighth"] == [None] and v["hats"] == [None]


def test_rule_open_hat_tail():
    f = _x()
    f["x"][K:K + 25, S] = -10.0
    f["x"][K:K + 25, H] = -10.0
    assert _verdict(f) == ("open_hat", None)
    assert _verdict(f, "open_hat") == (None, None)          # the hat rules relabel closed hats only
    f["x"][K - 2:K + 3, M] = 0.0                            # a snare body under it: keep closed
    assert _verdict(f)[0] is None


# ---- hats: a second attack inside a ring; crash: a wash of its own, its strength, its tick

def _ring_then_tick(tick_peak=-2.0, valley=-14.0):
    """An open hat at K0 (peak -1 dB in the stereo band) whose ring (-12 dB) carries on to a closing tick at K,
    130 ms later, on an off-eighth 16th; the band dips to `valley` over the 40-10 ms before the tick."""
    f = _x()
    k0 = K - 26
    f["x"][k0:k0 + 5, S] = -1.0
    f["x"][k0 + 5:K, S] = -12.0
    f["x"][K - 8:K - 1, S] = valley
    f["x"][K:K + 3, S] = tick_peak
    f["x"][K + 3:K + 40, S] = -14.0
    return f, k0 * detect.D_HOP / detect.DRUM_SR


def _tick_verdict(f, sec0, extra=()):
    hits = sorted([(sec0, "closed_hat", False), (SEC, "closed_hat", True), *extra])
    v = detect.drum_verdicts(f, hits)
    i = hits.index((SEC, "closed_hat", True))
    return v["hats_off_eighth"][i]


def test_hats_keeps_a_distinct_closing_tick_inside_the_ring():
    """A real second attack inside an open hat's ring (the hat closing) is kept. Any other weak hit on an off-eighth
    16th while the stereo band rings (attack < 12 dB over the -75..-30 ms lead-in) is dropped as ring."""
    f, sec0 = _ring_then_tick()
    assert _tick_verdict(f, sec0) is None                      # dips, then rises 12 dB to within 1 dB: kept
    f, sec0 = _ring_then_tick(valley=-9.0)                     # rises only 7 dB out of the ring: ring, dropped
    assert _tick_verdict(f, sec0) == "drop"
    f, sec0 = _ring_then_tick(tick_peak=-6.0, valley=-17.0)    # rises 11 dB but stays 5 dB under the open hat
    assert _tick_verdict(f, sec0) == "drop"
    f, sec0 = _ring_then_tick()                                # a snare on it may make the rise: dropped as before
    assert _tick_verdict(f, sec0, [(SEC + 0.01, "snare", False)]) == "drop"
    assert _tick_verdict(f, sec0, [(SEC + 0.01, "side_stick", False)]) is None


def _crash_track(n_frames=2000):
    return {"x": np.full((n_frames, 3), -40.0)}


def _sec(k):
    return k * detect.D_HOP / detect.DRUM_SR


def _put_crash(f, k, level=-2.0):
    """A hit that carries its own wash: the stereo band at `level` from the hit on for 600 ms."""
    f["x"][k:k + 120, S] = level


def _put_quiet_crash(f, k, body, floor=-9.0):
    """A quiet crash that carries its own wash: its own 20-150 ms level is `body` (the first 90 ms), and it holds at
    `floor` (within OWN_WASH_DB of it) for the rest of 600 ms, so its 40-430 ms floor is `floor`."""
    f["x"][k:k + 18, S] = body
    f["x"][k + 18:k + 120, S] = floor


def _put_late_wash(f, k, body=-12.0, wash=-3.0):
    """A hat whose own level is `body` for 20-90 ms, with a separate wash at `wash` filling the rest of its 40-430 ms
    floor (the wash comes 150 ms later: a crash on the hat's tick would be early)."""
    f["x"][k:k + 19, S] = body
    f["x"][k + 19:k + 90, S] = wash


def test_crash_weak_or_late_wash_not_promoted_and_strength_follows_the_stem():
    """A hat whose 40-430 ms stereo floor is high only because of a later wash is not promoted, and a promoted crash is
    written at its own level, not at the hat's confidence velocity (full strength)."""
    f = _crash_track()
    for k in (200, 500, 800):
        _put_crash(f, k)                                        # the song's clear crashes (the default test's)
    hits = [(_sec(k), "crash", False) for k in (200, 500, 800)] + [(_sec(1100), "closed_hat", False)]
    for body in (-30.0, -15.0):                                 # no wash of its own: 28 / 13 dB under the clear ones
        _put_late_wash(f, 1100, body=body)
        v = detect.drum_verdicts(f, hits)
        assert v["crash"] == [None] * 4, body
    f = _crash_track()
    for k in (200, 500, 800):
        _put_crash(f, k)
    _put_crash(f, 1100, -6.5)                                   # a real but weaker crash: promoted, quieter
    v = detect.drum_verdicts(f, hits)
    assert v["crash"][3] == "crash" and v["crash_db"][3] == pytest.approx(-4.5)
    assert detect.crash_velocity(15, v["crash_db"][3]) == 12
    assert detect.crash_velocity(15, 2.0) == 15 and detect.crash_velocity(15, None) == 15


def test_crash_quiet_real_crash_is_promoted_quietly():
    """Quiet crashes heard in recordings lie 6.2-7.8 dB under the song's clear crashes. A candidate that carries its
    own wash is a crash down to 12 dB under them, written as a quiet crash; a hit with no wash of its own stays what it
    was."""
    f = _crash_track()
    for k in (200, 500, 800):
        _put_crash(f, k)                                        # clear crashes at -2 dB: the reference
    hits = [(_sec(k), "crash", False) for k in (200, 500, 800)] + [(_sec(1100), "closed_hat", False)]
    _put_crash(f, 1100, -9.7)                                   # its own wash, 7.7 dB under
    v = detect.drum_verdicts(f, hits)
    assert v["crash"][:3] == [None] * 3                         # the default crashes are never relabelled
    assert v["crash"][3] == "crash" and v["crash_db"][3] == pytest.approx(-7.7)
    assert detect.crash_velocity(15, v["crash_db"][3]) == 10
    # a quiet crash with its own wash at the cut-off: promoted at half of full strength, past it not promoted
    for body, promoted in ((-2.0 - detect.CRASH_WEAK_DB + 0.5, True), (-2.0 - detect.CRASH_WEAK_DB - 0.5, False)):
        f = _crash_track()
        for k in (200, 500, 800):
            _put_crash(f, k)
        _put_quiet_crash(f, 1100, body)
        v = detect.drum_verdicts(f, hits)
        assert (v["crash"][3] == "crash") is promoted, body
        if promoted:
            assert v["crash_db"][3] == pytest.approx(body + 2.0)
            assert detect.crash_velocity(15, v["crash_db"][3]) >= 8     # half of full strength at the cut-off


def _put_hat_then_wash(f, k, gap=26, body=-9.5, wash=-3.0, wash_len=120):
    """A hat whose own level is `body`, and a separate wash at `wash` that begins `gap` frames (5 ms each) later and
    lasts `wash_len` frames (a closed hat, and the wash of the hit after it)."""
    f["x"][k:k + gap, S] = body
    f["x"][k + gap:k + gap + wash_len, S] = wash


def test_crash_late_wash_goes_where_the_wash_begins():
    """A hat whose floor is filled by a wash that begins later is not the crash: on the hat's tick it would be early.
    When the wash begins clearly later at another hit, the hat stays and the crash goes on that hit, at the wash's own
    level; with no hit there the own-level rule stays."""
    f = _crash_track()
    for k in (200, 500, 800):
        _put_crash(f, k)                                        # clear crashes at -2 dB
    _put_hat_then_wash(f, 1100)
    at = _sec(1126)
    base = [(_sec(k), "crash", False) for k in (200, 500, 800)] + [(_sec(1100), "closed_hat", False)]
    v = detect.drum_verdicts(f, base + [(at, "snare", False)])
    assert v["crash"][3] is None and v["crash_at"][3] == pytest.approx(at)
    assert v["crash_db"][3] == pytest.approx(-1.0)              # the wash's own level, not the hat's (-7.5)
    assert v["crash"][4] is None and v["crash_at"][4] is None    # the snare itself is never relabelled
    # the wash begins on a crash the default found: crash_at names it (consumers keep the louder one)
    v = detect.drum_verdicts(f, base + [(at, "crash", False)])
    assert v["crash"][3] is None and v["crash_at"][3] == pytest.approx(at)
    # no hit where the wash begins: the own-level rule (a quiet crash on the hat)
    v = detect.drum_verdicts(f, base)
    assert v["crash"][3] == "crash" and v["crash_at"][3] is None and v["crash_db"][3] == pytest.approx(-7.5)
    # the hit nearest the rise within LATE_HIT_SEC; one further away does not take the crash
    v = detect.drum_verdicts(f, base + [(at + detect.LATE_HIT_SEC + 0.01, "snare", False)])
    assert v["crash_at"][3] is None and v["crash"][3] == "crash"
    # a wash that begins with the hit (its own wash) stays on the hit
    f2 = _crash_track()
    for k in (200, 500, 800):
        _put_crash(f2, k)
    _put_crash(f2, 1100, -6.0)
    v = detect.drum_verdicts(f2, base + [(at, "snare", False)])
    assert v["crash"][3] == "crash" and v["crash_at"][3] is None
    # a smaller rise (the wash only 4 dB over the hat): not a late wash, the own-level rule
    f3 = _crash_track()
    for k in (200, 500, 800):
        _put_crash(f3, k)
    _put_hat_then_wash(f3, 1100, wash=-5.5)
    v = detect.drum_verdicts(f3, base + [(at, "snare", False)])
    assert v["crash"][3] == "crash" and v["crash_at"][3] is None
    # order does not matter
    hits = base + [(at, "snare", False)]
    v = detect.drum_verdicts(f, hits[::-1])
    assert v["crash_at"][::-1][3] == pytest.approx(at)


def test_stem_drum_tool_adds_the_late_wash_crash_and_keeps_the_hat(monkeypatch):
    """The stem tool keeps the hat, adds a crash on the hit where the wash begins (the wash's velocity), and on a
    crash already there keeps the louder velocity."""
    f = _crash_track()
    for k in (200, 500, 800):
        _put_crash(f, k)
    _put_hat_then_wash(f, 1100)
    monkeypatch.setattr(detect, "drum_features", lambda path: {"stereo": "stereo", "width_db": -3.0, **f})
    keys = stems.key_by_id()

    def run(at_cls, at_vel):
        secs = [_sec(k) for k in (200, 500, 800, 1100, 1126)]
        cls = ["crash", "crash", "crash", "closed_hat", at_cls]
        hits = [{"sec": s_, "tick_f": 48.0 * i} for i, s_ in enumerate(secs)]
        out = [{"pos": f"1:{i + 1}:0", "tick": 48 * i, "measure": 1, "beat": i + 1, "tick_in_beat": 0,
                "section": None, "sec": s_, "grid": "16th", "grid_error_ticks": 0.0, "class": c, "confidence": 0.8,
                "confidence_label": "high", "rel_kick_db": -3.0, "rel_db_class": 0.0,
                "key": keys[stems.CLASS_KEY_ID[c]]["key"], "velocity": at_vel if i == 4 else 12}
               for i, (s_, c) in enumerate(zip(secs, cls))]
        return stems._drum_detectors("x.wav", hits, out, keys, 0.0, ("crash",))

    kept, info = run("snare", 13)
    assert [o["class"] for o in kept] == ["crash"] * 3 + ["closed_hat", "snare", "crash"]
    new = kept[-1]
    assert new["tick"] == kept[4]["tick"] and new["crash_from"] == kept[3]["pos"] and new["detector"] == "crash"
    assert new["velocity"] == detect.crash_velocity(15, -1.0) == 14
    assert info["crash"]["changed"] == {"late_wash->crash": 1} and info["crash"]["would_add"] == 1
    assert kept[3]["would"]["crash_at"] == pytest.approx(round(_sec(1126), 3))
    kept, info = run("crash", 9)                                # a quieter crash already there: raised, not doubled
    assert [o["class"] for o in kept] == ["crash"] * 3 + ["closed_hat", "crash"] and kept[4]["velocity"] == 14
    kept, info = run("crash", 15)                               # a louder one: kept as it is
    assert kept[4]["velocity"] == 15 and info["crash"]["changed"] == {"late_wash_on_crash": 1}
    kept, _ = stems._drum_detectors("x.wav", [{"sec": _sec(1100), "tick_f": 0.0}],
                                    [{"class": "closed_hat", "rel_kick_db": -3.0}], keys, 0.0, ())
    assert [o["class"] for o in kept] == ["closed_hat"]         # off: nothing changes


# ---- a late wash: the hit's own level before the rise, the strength of the moved crash, one crash per tick

def _clear_crashes(f):
    for k in (200, 500, 800):
        _put_crash(f, k)                                        # the song's clear crashes, at -2 dB for 600 ms
    return [(_sec(k), "crash", False) for k in (200, 500, 800)]


def test_crash_late_wash_found_60_to_85_ms_after_the_hit():
    """When the wash begins 60-85 ms after the hit, the hit's 20-150 ms median is mostly the later wash itself:
    measured by it, the hat would be promoted on its own tick at nearly full strength (the early crash the late-wash
    rule is for). The hit's own level is read before the rise."""
    for body in (-40.0, -15.0, -9.5):
        for gap in (13, 14, 16, 17, 18, 26):                    # 65-130 ms (12 frames is 59.9 ms: not late)
            f = _crash_track()
            base = _clear_crashes(f)
            _put_hat_then_wash(f, 1100, gap=gap, body=body)
            at = _sec(1100 + gap)
            v = detect.drum_verdicts(f, base + [(_sec(1100), "closed_hat", False), (at, "snare", False)])
            if body < -10.0 and gap > 18:
                assert v["crash"][3] is None and v["crash_at"][3] is None     # its floor is the silence: no candidate
                continue
            assert v["crash"][3] is None and v["crash_at"][3] == pytest.approx(at), (body, gap, v)
            assert v["crash_db"][3] == pytest.approx(-1.0)


def test_crash_own_wash_does_not_depend_on_the_default_crashes():
    """With no default crash (or only centred ones) the reference is -4 dB, and a -15 dB hat whose floor a later wash
    filled lies within 12 dB of it. That alone promotes nothing: a hit carries a wash of its own when its own 20-150 ms
    level is at most OWN_WASH_DB under its own 40-430 ms floor, whatever the song's crashes; only such a hit is
    promoted on its own tick."""
    for setup in ("none", "centred", "clear"):
        for body, own in ((-15.0, False), (-12.0, False), (-30.0, False), (-8.0, True)):
            f = _crash_track()
            hits = {"none": [], "centred": [(_sec(200), "crash", False)], "clear": _clear_crashes(f)}[setup]
            if setup == "centred":
                _put_crash(f, 200, -35.0)
            _put_late_wash(f, 1100, body=body)                  # the wash at -3 dB from 95 ms, no hit there
            v = detect.drum_verdicts(f, hits + [(_sec(1100), "closed_hat", False)])
            assert v["crash_at"][-1] is None
            if own:   # a hit within 5 dB of its floor (the rise is under LATE_RISE_DB): its own wash
                assert v["crash"][-1] == "crash", (setup, body)
            else:
                assert v["crash"][-1] is None, (setup, body, v)
    # a quiet crash that carries its own wash is promoted with or without default crashes
    for setup in ("none", "clear"):
        f = _crash_track()
        hits = _clear_crashes(f) if setup == "clear" else []
        _put_quiet_crash(f, 1100, -11.0)
        v = detect.drum_verdicts(f, hits + [(_sec(1100), "closed_hat", False)])
        assert v["crash"][-1] == "crash", setup


def test_late_wash_crash_strength_follows_how_long_the_wash_lasts():
    """A moved crash is as strong as the weaker of two levels: its wash's 20-150 ms level against the clear crashes,
    and its 40-430 ms floor against theirs. A full crash keeps its strength, a short one is quiet (by the first level
    alone a wash that dies within about 300 ms is nearly full and its bright attack covers the snare), and a wash that
    is gone before 300 ms is not a crash."""
    def moved(tail, wash_len=50):
        f = _crash_track()
        base = _clear_crashes(f)
        _put_hat_then_wash(f, 1100, wash_len=wash_len)        # the wash at -3 dB from 130 ms, on a snare
        f["x"][1126 + wash_len:1126 + 120, S] = tail
        v = detect.drum_verdicts(f, base + [(_sec(1100), "closed_hat", False), (_sec(1126), "snare", False)])
        return v["crash_at"][3], v["crash_db"][3]
    at, db = moved(-3.0, 120)                                   # holds 600 ms like the clear crashes: full
    assert at is not None and db == pytest.approx(-1.0) and detect.crash_velocity(15, db) == 14
    at, db = moved(-12.0)                                       # 250 ms, then a faint ring: quiet
    assert at is not None and db == pytest.approx(-12.0 + 2.0)
    assert detect.crash_velocity(15, db) == 8
    at, db = moved(-40.0)                                       # gone after 250 ms: no crash at all
    assert at is None and db is None


def test_stem_tool_late_wash_counts_strength_and_placements(monkeypatch):
    """A late wash that lands on a crash already there adds nothing, so it does not count in would_add (and cannot make
    the suggestion). A moved crash and a promoted quiet hat are placed whatever the confidence and level of the quiet
    hat were, so placements holds every crash listed in crashes. A moved crash is also never louder than the crash the
    default would write at the level of the hit it lands on."""
    keys = stems.key_by_id()
    crash_key = keys[stems.CLASS_KEY_ID["crash"]]

    def run(f, cls, extra=None, on=("crash",)):
        monkeypatch.setattr(detect, "drum_features", lambda path: {"stereo": "stereo", "width_db": -3.0, **f})
        secs = [s_ for s_, _ in cls]
        hits = [{"sec": s_, "tick_f": 48.0 * i} for i, s_ in enumerate(secs)]
        out = [{"pos": f"1:{i + 1}:0", "tick": 48 * i, "measure": 1, "beat": i + 1, "tick_in_beat": 0,
                "section": None, "sec": s_, "grid": "16th", "grid_error_ticks": 0.0, "class": c, "confidence": 0.8,
                "confidence_label": "high", "rel_kick_db": -3.0, "rel_db_class": 0.0, "level_db": -3.0,
                "key": keys[stems.CLASS_KEY_ID[c]]["key"], "velocity": 12, **((extra or {}).get(i) or {})}
               for i, (s_, c) in enumerate(cls)]
        return stems._drum_detectors("x.wav", hits, out, keys, 0.0, on)

    # four default crashes, each with a hat 130 ms before whose wash begins on it: nothing would be added
    f = _crash_track(3000)
    cls = []
    for k in (300, 700, 1100, 1500):
        _put_hat_then_wash(f, k - 26, wash=-2.0)
        cls += [(_sec(k - 26), "closed_hat"), (_sec(k), "crash")]
    kept, info = run(f, cls, on=())
    assert info["crash"]["would_add"] == 0 and info["crash"]["sign"] is False
    kept, info = run(f, cls)
    assert sum(o["class"] == "crash" for o in kept) == 4 and info["crash"]["changed"] == {"late_wash_on_crash": 4}
    # a quiet, low-confidence hat whose wash begins on a snare: the crash takes the snare's fields, is placed,
    # and is no louder than the default's crash at the snare's level
    f = _crash_track()
    base = _clear_crashes(f)
    _put_hat_then_wash(f, 1100)
    cls = [(s_, "crash") for s_, _, _ in base] + [(_sec(1100), "closed_hat"), (_sec(1126), "snare")]
    quiet = {3: {"confidence": 0.3, "confidence_label": "low", "rel_db_class": -16.0, "level_db": -30.0,
                 "rel_kick_db": -30.0}}
    for snare_rel in (-3.0, -25.0):
        kept, info = run(f, cls, {**quiet, 4: {"rel_kick_db": snare_rel, "confidence": 0.9}})
        new, = [o for o in kept if o.get("crash_from")]
        assert new["confidence"] == 0.9 and new["rel_db_class"] == 0.0 and new["rel_kick_db"] == snare_rel
        cap = stems.velocity_for(crash_key, snare_rel)[0]
        assert new["velocity"] == min(detect.crash_velocity(15, -1.0), cap), (snare_rel, new)
        assert stems._placeable(new) and info["crash"]["would_add"] == 1
    assert cap < 14                                             # the quiet snare's cap did bite
    # a promoted quiet hat stays in placements too (its strength is in its velocity); other quiet hits stay out
    h = {"key": crash_key["key"], "rel_db_class": -16.0, "confidence_label": "low", "detector": "crash"}
    assert stems._placeable(h) and not stems._placeable({**h, "detector": None})
    assert not stems._placeable({**h, "detector": "hats"})



def _stem_run(monkeypatch, f, spec, on=("crash",), extra=None, **kw):
    """stems._drum_detectors on the level track f with real verdicts. spec: [(frame, class, rel_kick_db, tick)];
    extra: {index in spec: fields of that hit}."""
    keys = stems.key_by_id()
    monkeypatch.setattr(detect, "drum_features", lambda path: {"stereo": "stereo", "width_db": -3.0, **f})
    hits = [{"sec": _sec(k), "tick_f": float(t)} for k, _, _, t in spec]
    out = [{"pos": f"p{i}", "tick": t, "measure": 1, "beat": 1, "tick_in_beat": 0, "section": None, "sec": _sec(k),
            "grid": "16th", "grid_error_ticks": 0.0, "class": c, "confidence": 0.8, "confidence_label": "high",
            "rel_kick_db": rk, "rel_db_class": 0.0, "level_db": rk, "key": keys[stems.CLASS_KEY_ID[c]]["key"],
            "velocity": 12, **((extra or {}).get(i) or {})} for i, (k, c, rk, t) in enumerate(spec)]
    return stems._drum_detectors("x.wav", hits, out, keys, 0.0, on, **kw)


def _stem_crashes(kept):
    return sorted((o["tick"], o["velocity"]) for o in kept if o["class"] == "crash")


def test_stem_tool_late_washes_obey_one_cap_only_for_a_snare_or_kick(monkeypatch):
    """Every wash onto a snare or kick obeys the quietest of their caps on that tick, in any order of the washes and of
    the hit list; elsewhere (on a quiet ghost or a side stick) the crash keeps the wash's velocity. A crash the default
    found there takes the louder of its velocity and the wash's."""
    crash_key = stems.key_by_id()[stems.CLASS_KEY_ID["crash"]]
    f = _crash_track()
    base = [(k, "crash", -3.0, 48 * j) for j, k in enumerate((200, 500, 800))]
    for k in (200, 500, 800):
        _put_crash(f, k)
    _put_hat_then_wash(f, 1100 - 17, gap=17, wash=-1.0)        # a hat and a ride whose washes both rise at 1100
    _put_hat_then_wash(f, 1100 - 14, gap=14, wash=-1.0)
    washes = [(1100 - 17, "closed_hat", -3.0, 480), (1100 - 14, "ride", -3.0, 480)]
    full = detect.crash_velocity(15, -1.0)
    cap = stems.velocity_for(crash_key, -25.0)[0]
    assert cap < full
    for order in (1, -1):
        kept, info = _stem_run(monkeypatch, f, base + (washes + [(1100, "snare", -25.0, 528)])[::order])
        assert _stem_crashes(kept)[-1] == (528, cap) and info["crash"]["changed"] == {"late_wash->crash": 1,
                                                                                         "late_wash_on_crash": 1}
    def wash_vel(kept):
        db = [o["would"]["crash_db"] for o in kept if (o.get("would") or {}).get("crash_at")]
        return detect.crash_velocity(15, db[0])

    for cls, rk in (("ghost", -45.0), ("ghost", -35.0), ("side_stick", -35.0)):
        kept, _ = _stem_run(monkeypatch, f, base + washes[:1] + [(1100, cls, rk, 528)])
        assert _stem_crashes(kept)[-1] == (528, wash_vel(kept)) and wash_vel(kept) >= full, (cls, rk)
    for snare_rk in (-3.0, -25.0):
        kept, _ = _stem_run(monkeypatch, f, base + washes[:1] + [(1100, "snare", snare_rk, 528)])
        want = (528, min(wash_vel(kept), stems.velocity_for(crash_key, snare_rk)[0]))
        pair = [(1100, "ghost", -35.0, 528), (1100, "snare", snare_rk, 528)]
        for p in (pair, pair[::-1]):
            kept, _ = _stem_run(monkeypatch, f, base + washes[:1] + p)
            assert _stem_crashes(kept)[-1] == want, (snare_rk, p)
    # a quiet snare and a loud kick on the tick: the quieter one's cap, in either order
    pair = [(1100, "snare", -25.0, 528), (1101, "kick", -3.0, 528)]
    for p in (pair, pair[::-1]):
        kept, _ = _stem_run(monkeypatch, f, base + washes[:1] + p)
        assert _stem_crashes(kept)[-1] == (528, cap), p
    # a crash the default found on the tick of a quiet snare (here a quiet one, v1): raised to the wash's velocity
    kept, _ = _stem_run(monkeypatch, f, base + washes[:1] + [(1100, "snare", -25.0, 528), (1100, "crash", -45.0, 528)])
    assert [v for t, v in _stem_crashes(kept) if t == 528] == [wash_vel(kept)]


def test_stem_tool_a_hit_left_out_of_the_placements_caps_no_moved_crash(monkeypatch):
    """The cap came from every snare or kick heard on the tick, also from one the tool itself then leaves out: a quiet
    low-confidence snare (not in placements) or one under min_confidence (not in the result) made the crash quiet."""
    crash_key = stems.key_by_id()[stems.CLASS_KEY_ID["crash"]]
    f = _crash_track()
    base = [(k, "crash", -3.0, 48 * j) for j, k in enumerate((200, 500, 800))]
    for k in (200, 500, 800):
        _put_crash(f, k)
    _put_hat_then_wash(f, 1100 - 17, gap=17, wash=-1.0)
    spec = base + [(1100 - 17, "closed_hat", -3.0, 480), (1100, "kick", -3.0, 528), (1100, "snare", -25.0, 528)]
    cap = stems.velocity_for(crash_key, -25.0)[0]
    low = {"confidence": 0.3, "confidence_label": "low"}
    vel = lambda **kw: _stem_crashes(_stem_run(monkeypatch, f, spec, **kw)[0])[-1]            # noqa: E731
    free = _stem_crashes(_stem_run(monkeypatch, f, spec[:-1])[0])[-1]
    assert free[0] == 528 and free[1] > cap
    assert vel() == (528, cap)                                                    # a placed snare caps
    assert vel(extra={5: {**low, "rel_db_class": -12.0}}) == free                 # quiet and low: not placed
    assert vel(extra={5: {"rel_db_class": -20.0}}) == free
    assert vel(extra={5: low}) == (528, cap)                                      # low but not quiet: placed
    assert vel(extra={5: low}, min_conf=0.5) == free                              # left out by min_confidence


def test_stem_tool_late_wash_on_the_tick_of_a_crash_adds_nothing(monkeypatch):
    """A late wash that lands on a hit sharing its tick with a promoted or default crash adds nothing, so would_add
    (and the suggestion) does not count it: would_add counts new crash ticks."""
    f = _crash_track(3000)
    spec = []
    for j, k in enumerate((200, 500, 800)):
        _put_crash(f, k)
        spec.append((k, "crash", -3.0, 48 * j))
    # a hat whose wash rises on a hat promoted at the snare's second
    _put_hat_then_wash(f, 1100 - 26, wash=-9.5)
    _put_crash(f, 1100)
    spec += [(1100 - 26, "closed_hat", -3.0, 480), (1100, "snare", -3.0, 528), (1100, "closed_hat", -3.0, 528)]
    _, info = _stem_run(monkeypatch, f, spec, on=())
    assert info["crash"]["would_add"] == 1
    kept, info = _stem_run(monkeypatch, f, spec)
    assert info["crash"]["changed"] == {"closed_hat->crash": 1, "late_wash_on_crash": 1}
    assert [t for t, _ in _stem_crashes(kept)].count(528) == 1
    # four default crashes 15 ms after a snare on the same 16th, each with a wash rising 25 ms before the snare
    f = _crash_track(3000)
    spec = []
    for j, k in enumerate((400, 800, 1200, 1600)):
        _put_hat_then_wash(f, k - 31, wash=-2.0)
        _put_crash(f, k + 3)
        spec += [(k - 31, "closed_hat", -3.0, 192 * j), (k, "snare", -3.0, 192 * j + 48),
                 (k + 3, "crash", -3.0, 192 * j + 48)]
    kept, info = _stem_run(monkeypatch, f, spec, on=())
    assert sum(1 for o in kept if (o.get("would") or {}).get("crash_at")) == 4
    assert info["crash"]["would_add"] == 0 and info["crash"]["sign"] is False
    kept, info = _stem_run(monkeypatch, f, spec)
    assert info["crash"]["changed"] == {"late_wash_on_crash": 4} and len(_stem_crashes(kept)) == 4


def test_stem_tool_late_wash_target_whatever_the_rounding():
    """The stem tool's target lookup allows 1 ms between crash_at and the hit's second, and finds nothing past
    LATE_HIT_SEC (never a crash elsewhere in the song)."""
    hits = [{"sec": 0.5003}, {"sec": 1.0004}, {"sec": 1.2504}]
    out = [{"class": "crash"}, {"class": "closed_hat"}, {"class": "snare"}]
    assert stems._crash_at_index(hits, out, 1.250) == 2
    assert stems._crash_at_index(hits, out, 1.250 + detect.LATE_HIT_SEC + 0.01) is None

def test_crash_reference_ignores_the_candidates_and_has_a_floor():
    """The reference (the song's clear crashes) comes from the default crashes only. Over the candidates too, a weak
    late-wash hit in a song with no clear crash would be its own reference and be promoted at full strength, and weak
    candidates that outnumber the clear crashes would sink the reference until all are promoted."""
    # no crash in the song at all, one late-wash hat: not promoted (as its own reference it would be a crash at
    # crash_db 0, full strength)
    f = _crash_track()
    _put_late_wash(f, 1100, body=-30.0, wash=-2.0)
    v = detect.drum_verdicts(f, [(_sec(1100), "closed_hat", False)])
    assert v["crash"] == [None]
    # no default crash, one candidate that carries its own wash: measured against CRASH_REF_MIN_DB, not against itself
    f = _crash_track()
    _put_crash(f, 1100, -7.0)
    v = detect.drum_verdicts(f, [(_sec(1100), "closed_hat", False)])
    assert v["crash"] == ["crash"] and v["crash_db"][0] == pytest.approx(-7.0 - detect.CRASH_REF_MIN_DB)
    _put_late_wash(f, 1100, body=detect.CRASH_REF_MIN_DB - detect.CRASH_WEAK_DB - 0.5)   # under the lowest level
    assert detect.drum_verdicts(f, [(_sec(1100), "closed_hat", False)])["crash"] == [None]
    # one clear crash, weak candidates (own wash at -15 dB, or late washes with no wash of their own): none promoted,
    # however many there are,
    # and a clear candidate keeps the same strength whatever else is in the song
    for weak in (1, 3, 6):
        f = _crash_track(3000)
        _put_crash(f, 200)
        _put_crash(f, 400, -2.0)                                # a clear candidate
        ks = [600 + 200 * i for i in range(weak)]
        for j, k in enumerate(ks):
            (_put_crash(f, k, -15.0) if j % 2 == 0 else _put_late_wash(f, k, body=-20.0))
        hits = [(_sec(200), "crash", False), (_sec(400), "closed_hat", False)] + \
               [(_sec(k), "closed_hat", False) for k in ks]
        v = detect.drum_verdicts(f, hits)
        assert v["crash"][2:] == [None] * weak, weak
        assert v["crash"][1] == "crash" and v["crash_db"][1] == pytest.approx(0.0), weak
    # a default crash with no stereo body (a centred crash) cannot pull the reference under CRASH_REF_MIN_DB
    f = _crash_track()
    _put_crash(f, 200, -35.0)
    _put_crash(f, 600, -9.0)
    v = detect.drum_verdicts(f, [(_sec(200), "crash", False), (_sec(600), "closed_hat", False)])
    assert v["crash"] == [None, "crash"] and v["crash_db"][1] == pytest.approx(-9.0 - detect.CRASH_REF_MIN_DB)


def test_drum_verdicts_do_not_depend_on_the_order_of_the_hits():
    """Neighbours are found in hits of any order: a snare 10 ms from a tick inside a ring, given out of order, still
    makes the tick drop."""
    f, sec0 = _ring_then_tick()
    _put_crash(f, 450, -2.0)
    _put_crash(f, 300, -4.0)
    hits = [(sec0, "closed_hat", False), (SEC, "closed_hat", True), (_sec(450), "crash", False),
            (SEC + 0.01, "snare", False), (_sec(300), "closed_hat", False)]
    ref = detect.drum_verdicts(f, hits)
    assert ref["hats_off_eighth"][1] == "drop"
    rng = np.random.default_rng(1)
    for _ in range(6):
        p = list(rng.permutation(len(hits)))
        v = detect.drum_verdicts(f, [hits[i] for i in p])
        for k in ref:
            assert [v[k][p.index(i)] for i in range(len(hits))] == ref[k], k
    shuffled = [hits[i] for i in (2, 4, 0, 3, 1)]               # the snare after a far hit
    v = detect.drum_verdicts(f, shuffled)
    assert v["hats_off_eighth"][4] == "drop"


def test_bass_octave_leaning_note_follows_a_lowered_same_pitch_neighbour():
    """Notes of a lowered phrase that miss the 0.03 margin (ac2 0.990 vs 0.964, 0.956 vs 0.940) follow the same pitch
    right next to them, which is lowered."""
    n = [(0.0, 0.2, 40), (0.2, 0.33, 40), (0.33, 0.5, 41), (0.5, 0.7, 43), (0.7, 0.85, 43), (2.0, 2.2, 43)]
    lower = [True, False, True, True, False, False]
    lean = [False, True, False, False, True, True]
    ok = [True] * 6
    assert detect.follow_lowered(n, lower, lean, ok) == [True, True, True, True, True, False]   # 2.0 s: too far
    assert detect.follow_lowered(n, lower, [False] * 6, ok) == lower                            # nothing leans
    assert detect.follow_lowered(n, lower, lean, [True, False, True, True, True, True])[1] is False  # bar not poor
    chain = [(0.0, 0.1, 40), (0.1, 0.2, 40), (0.2, 0.3, 40)]                                     # along the run
    assert detect.follow_lowered(chain, [True, False, False], [False, True, True], [True] * 3) == [True] * 3


def _bass_wav_h(tmp_path, notes, name, h):
    y = synth.bass_stem(notes, bpm=120.0, first=0.5, h=h)
    return synth.write_wav(tmp_path / name, y, 22050)


OCTAVE_RANGE = list(range(detect.OCTAVE_PITCHES[0], detect.OCTAVE_PITCHES[1] + 1))


def test_octave_tests_lean_never_on_a_true_high_note(tmp_path):
    """The two periods are compared between integer lags: on integer lags only, a period near a half-integer lag reads
    lower than twice it, and 5 of the 13 pitches 35-47 lean on a true high note (B1, C2, E2, F2, G#2)."""
    notes = [(i * 2, 2, p) for i, p in enumerate(OCTAVE_RANGE)]
    ts = [(0.5 + i * 1.0, p, 0.5 + i * 1.0 + 0.9) for i, p in enumerate(OCTAVE_RANGE)]   # t1: the later window too
    for h in ((1.0, .5, .25), (1.0, .7, .5, .35, .25, .15)):               # plain and brighter tones
        bs = detect.bass_signal(_bass_wav_h(tmp_path, notes, "true.wav", h))
        rows = detect.octave_tests(bs, ts)
        assert not [r["pitch"] for r in rows if r["lean"] or r["lower"] or r["lean_late"]], rows
    for off in (-1, 1):            # written a semitone off: the best lag sits on the window's edge, on a slope
        notes = [(i * 2, 2, p + off) for i, p in enumerate(OCTAVE_RANGE)]
        bs = detect.bass_signal(_bass_wav_h(tmp_path, notes, "off.wav", (1.0, .5, .25)))
        rows = detect.octave_tests(bs, ts)
        assert not [r["pitch"] for r in rows if r["lean"] or r["lower"] or r["lean_late"]], (off, rows)
    # a true note a semitone (or a little more) under the written pitch with a sine a fourth over the written pitch:
    # both best lags sit on the window's edge with the correlation still rising outside it. Refined all the same (half
    # a lag outside the searched lags) they would lean, mostly where twice the period reads lower (ac2 < ac1)
    for p, s1, a2 in ((44, -1.0, .5), (35, -1.1, .5), (40, -1.0, .4)):
        y = synth.bass_tone(p + s1, 1.0, h=(1.0, .5, .25)) + synth.bass_tone(p + 5, 1.0, h=(a2,))
        y = np.concatenate([np.zeros(5512), y, np.zeros(11025)]).astype(np.float32)
        bs = detect.bass_signal(synth.write_wav(tmp_path / f"edge{p}.wav", y, 22050))
        rows = detect.octave_tests(bs, [(0.25 + t, p, 1.25) for t in (.1, .2, .4)])
        assert not [r for r in rows if r["lean"] or r["lower"] or r["lean_late"]], (p, rows)


def test_refined_peak_only_on_a_local_maximum():
    """The parabola refines the best integer lag only where it is a strict local maximum; on a rising edge (either
    side), a tie or a flat curve the integer value stands (a vertex half a lag further on is a value from outside the
    searched lags)."""
    k = 100.0                                                    # searched lags 97..103
    rising = lambda j: 0.9 - 0.001 * (j - 108) ** 2             # concave, still rising past 103
    assert detect.refined_peak(rising, k) == (rising(103), rising(103))
    falling = lambda j: 0.9 - 0.001 * (j - 92) ** 2             # still rising below 97
    assert detect.refined_peak(falling, k) == (falling(97), falling(97))
    tie_out = lambda j: 0.8 if j in (103, 104) else 0.5          # equal just outside the window
    assert detect.refined_peak(tie_out, k) == (0.8, 0.8)
    tie_in = lambda j: 0.8 if j in (99, 100) else 0.5            # a plateau inside
    assert detect.refined_peak(tie_in, k) == (0.8, 0.8)
    flat = lambda j: 0.6
    assert detect.refined_peak(flat, k) == (0.6, 0.6)
    peak = lambda j: 0.9 - 0.001 * (j - 101.3) ** 2             # a real peak inside: refined to its vertex
    c, top = detect.refined_peak(peak, k)
    assert c == peak(101) and top == pytest.approx(0.9)
    edge = lambda j: 0.9 - 0.001 * (j - 103.4) ** 2             # a real peak at the edge (103 beats 102 and 104)
    c, top = detect.refined_peak(edge, k)
    assert c == edge(103) and top == pytest.approx(0.9) and top > c


def test_octave_tests_lean_on_a_weak_fundamental_low_note(tmp_path):
    """A low note whose fundamental is weak (most of its energy one octave up) misses the 0.03 margin but leans."""
    notes = [(i * 2, 2, p - 12) for i, p in enumerate(OCTAVE_RANGE)]
    ts = [(0.5 + i * 1.0, p) for i, p in enumerate(OCTAVE_RANGE)]
    bs = detect.bass_signal(_bass_wav_h(tmp_path, notes, "weak.wav", (.1, 1.0, 0, .5)))
    rows = detect.octave_tests(bs, ts)
    assert all(r["lean"] and not r["lower"] for r in rows), rows
    low = detect.octave_tests(detect.bass_signal(_bass_wav(tmp_path, [(0, 2, 29)], "low.wav")), [(0.5, 41)])
    assert low[0]["lower"] and not low[0]["lean"]                           # a clear low note: lower, not lean
    assert detect.octave_tests(bs, [(0.5, 52)])[0]["lean"] is False          # outside 35-47


def test_follow_lowered_keeps_a_real_octave_leap(tmp_path):
    """Low, true high, low, all written at the high pitch: the two low notes are lowered and the middle note keeps its
    octave (if it leaned, it would follow its lowered neighbour, and a run of true high notes after one lowered note
    would be lowered whole)."""
    for p in (40, 41, 44):                                                   # half-integer lags at 4410 Hz
        seq = [p - 12, p, p - 12, p, p, p]
        notes = [(i, 1, q) for i, q in enumerate(seq)]                       # quarter notes, 0 s gaps
        bs = detect.bass_signal(_bass_wav_h(tmp_path, notes, f"leap{p}.wav", (1.0, .5, .25)))
        starts = [0.5 + i * 0.5 for i in range(len(seq))]
        rows = detect.octave_tests(bs, [(t, p, t + 0.475) for t in starts])        # the later window fits
        span = [(t, t + 0.5, p) for t in starts]
        low = detect.follow_lowered(span, [r["lower"] for r in rows], [r["lean"] or r["lean_late"] for r in rows],
                                    [True] * len(seq))
        assert low == [True, False, True, False, False, False], (p, rows)


# Two forms of a note that sounds an octave under its written pitch with a weak fundamental: the partials of its body, and
# the level of the attack that hides it. `clear` has a quiet third partial, which only the low note can have. `ambiguous`
# has none: the same sound is the written note, with two partials of its own, over a faint tone an octave under it. The
# tool does not call the lower octave refuted there (the written note's own third partial is missing as well), so the
# period decides alone, in both forms alike.
LOW_FORMS = {"clear": ((.1, 1.0, .15, .3), 3.0), "ambiguous": ((.1, 1.0, 0, .5), 2.0)}


def _attack_note(p, dur, low=True, form="clear", tau=0.02, sr=22050):
    """A note written at p whose attack repeats at the written period: a burst at p (20 ms decay, a slight pitch fall)
    over the body, which sounds an octave lower (low; LOW_FORMS) or at p (a true high note)."""
    t = np.arange(int(dur * sr)) / sr
    h, burst = LOW_FORMS[form]
    body = synth.bass_tone(p - 12, dur, sr, h=h) if low else synth.bass_tone(p, dur, sr)
    f = 440 * 2 ** ((p - 69) / 12)
    ph = 2 * np.pi * np.cumsum(f * (1 + .03 * np.exp(-t / .03))) / sr
    return body + burst * 0.4 * np.sin(ph) * np.exp(-t / tau) * np.minimum(1, t / .002)


def _attack_stem(tmp_path, name, parts, sr=22050):
    """parts: [(start_sec, signal)] -> a bass stem WAV (1 s of silence after the last part)."""
    y = np.zeros(int((max(s + len(x) / sr for s, x in parts) + 1.0) * sr))
    for s, x in parts:
        a = int(round(s * sr))
        y[a:a + len(x)] += x
    return synth.write_wav(tmp_path / name, y.astype(np.float32), sr)


@pytest.mark.parametrize("form", LOW_FORMS)
def test_octave_tests_lean_late_when_the_attack_hides_a_low_note(tmp_path, form):
    """A 300 ms note sounding an octave under its written pitch can fail both tests (ac1 0.818, ac2 0.679: the window
    at the onset is the attack's) while the same pitch 0.45 s later is lowered. 60 ms into the note the test leans
    (refined 0.973 / 0.985). At every pitch of the range: the attack hides a low note at the onset and the later window
    leans; on a true high note with the same attack it never leans; a note too short for the whole later window (or
    with no end given) is not tested late."""
    for low in (True, False):
        parts = [(0.5 + i * 0.6, _attack_note(p, 0.3, low, form)) for i, p in enumerate(OCTAVE_RANGE)]
        bs = detect.bass_signal(_attack_stem(tmp_path, f"attack{low}.wav", parts))
        rows = detect.octave_tests(bs, [(0.5 + i * 0.6, p, 0.8 + i * 0.6) for i, p in enumerate(OCTAVE_RANGE)])
        assert not [r for r in rows if r["lower"] or r["lean"]], rows               # the attack hides it at the onset
        assert [r["lean_late"] for r in rows] == [low] * len(rows), (low, rows)
        if low:
            short = detect.octave_tests(bs, [(0.5 + i * 0.6, p, 0.5 + i * 0.6 + 0.187)
                                             for i, p in enumerate(OCTAVE_RANGE)])
            assert not [r for r in short if r["lean_late"]], short                  # the later window does not fit
            no_end = detect.octave_tests(bs, [(0.5 + i * 0.6, p) for i, p in enumerate(OCTAVE_RANGE)])
            assert not [r for r in no_end if r["lean_late"]]


@pytest.mark.parametrize("form", LOW_FORMS)
def test_attack_hidden_low_note_follows_a_lowered_neighbour_only(tmp_path, form):
    """The attack-hidden low note follows a lowered note of the same written pitch next to it (gap 0.2 s); with no
    lowered neighbour, or beside a lowered note of another pitch, it stays; a true high note with the same attack
    beside a lowered neighbour stays."""
    for p in (38, 42, 45):
        plain = synth.bass_tone(p - 12, 0.3)                                      # a clear low note: lower
        for low, neighbour, want in ((True, p, [True, True]), (False, p, [True, False]),
                                     (True, p + 1, [True, False])):
            q = neighbour
            first = synth.bass_tone(q - 12, 0.3)
            parts = [(0.5, first), (1.0, _attack_note(p, 0.3, low, form))]
            bs = detect.bass_signal(_attack_stem(tmp_path, f"pair{p}{low}{q}.wav", parts))
            rows = detect.octave_tests(bs, [(0.5, q, 0.8), (1.0, p, 1.3)])
            span = [(0.5, 0.8, q), (1.0, 1.3, p)]
            got = detect.follow_lowered(span, [r["lower"] for r in rows], [r["lean"] or r["lean_late"] for r in rows],
                                        [True, True])
            assert got == want, (p, low, q, rows)
        bs = detect.bass_signal(_attack_stem(tmp_path, f"alone{p}.wav", [(1.0, _attack_note(p, 0.3, form=form))]))
        rows = detect.octave_tests(bs, [(1.0, p, 1.3)])
        assert rows[0]["lean_late"] and detect.follow_lowered([(1.0, 1.3, p)], [rows[0]["lower"]],
                                                              [True], [True]) == [False]   # alone: stays
        assert detect.octave_tests(detect.bass_signal(_attack_stem(tmp_path, "plain.wav", [(0.5, plain)])),
                                   [(0.5, p, 0.8)])[0]["lower"]


def _tone_at(tmp_path, name, x, sr=22050):
    y = np.zeros(int(1.5 * sr))
    y[int(.5 * sr):int(.5 * sr) + len(x)] += x
    return detect.bass_signal(synth.write_wav(tmp_path / name, y.astype(np.float32), sr))


def _sub(f, dur=0.4, amp=0.4, sr=22050):
    t = np.arange(int(dur * sr)) / sr
    return amp * np.sin(2 * np.pi * f * t) * np.minimum(1, t / .01) * np.exp(-1.5 * t)


def test_octave_tests_third_partial_reading(tmp_path):
    """A stem that holds B0 can be read as F#2, its third partial, 19 semitones up (ac3 0.997 against 0.925 / 0.918). A
    note sounding an octave and a fifth under its written pitch, with a weak fundamental as in a bass stem, reads
    `third` at every written pitch whose twelfth below is MIDI 23 or more, and never leans (an octave down would still
    be wrong). A true high note never reads `third`: alone, brighter, with a strong third partial of its own, or with a
    tone a twelfth under it. The last one repeats at three times its period too; only the low note's own 2nd and 4th
    partials, which it lacks, tell them apart."""
    hz = lambda p: 440 * 2 ** ((p - 69) / 12)                           # noqa: E731
    for p in range(42, 48):
        bs = _tone_at(tmp_path, f"low{p}.wav", synth.bass_tone(p - 19, .4, h=(.05, .4, 1, .5, .3)))
        r, = detect.octave_tests(bs, [(0.5, p, 0.9)])
        assert r["third"] and not (r["lower"] or r["lean"] or r["lean_late"]), (p, r)
        assert r["low_partials_db"] >= detect.THIRD_PARTIAL_DB
        for name, x in (("plain", synth.bass_tone(p, .4)),
                        ("bright", synth.bass_tone(p, .4, h=(1.0, .7, .5, .35, .25, .15))),
                        ("own3rd", synth.bass_tone(p, .4, h=(.5, .3, 1.0)))):
            r, = detect.octave_tests(_tone_at(tmp_path, f"{name}{p}.wav", x), [(0.5, p, 0.9)])
            assert not r["third"], (name, p, r)
        fooled = 0
        for a in (.3, .5, 1.0):                                         # a tone a twelfth under a true high note
            r, = detect.octave_tests(_tone_at(tmp_path, f"sub{p}.wav", synth.bass_tone(p, .4) + a * _sub(hz(p) / 3)),
                                     [(0.5, p, 0.9)])
            assert not r["third"] and not r["lower"], (a, p, r)
            fooled += "low_partials_db" in r                            # the period test alone said three times
            assert r.get("low_partials_db", -99) < detect.THIRD_PARTIAL_DB
        assert fooled >= 2, p
    r, = detect.octave_tests(_tone_at(tmp_path, "low41.wav", synth.bass_tone(22, .4, h=(.05, .4, 1, .5, .3))),
                             [(0.5, 41, 0.9)])
    assert not r["third"]                                               # 19 under F2 is below MIDI 23


def test_octave_tests_third_not_on_a_fifth_below_or_double_stops(tmp_path):
    """Three times the written period is not enough for `third`: a note a fifth under the written one repeats there too
    (at 1.5 and so at 3 times), and so do a fifth or fourth double stop, bleed, and a true note over a quiet harmonic
    tone a twelfth below. The test at 1.5 times the period (half the low note's period) and the low note's 5th partial
    rule them out; a true third-partial reading passes both. (A true note over a quiet bass note that has a 5th partial
    can still pass: the reason rule 3 only lists its notes.)"""
    weak = (.05, .4, 1, .5, .3)
    old_fooled = 0
    for p in range(42, 48):
        cases = [(f"fifth below {n}", synth.bass_tone(p - 7, .4, h=h))
                 for n, h in (("plain", (1.0, .5, .25)), ("bright", (1.0, .7, .5, .35, .25, .15)), ("weak", weak))]
        for a in (.2, .3, .5):
            cases += [(f"p + {a} (p-7)", synth.bass_tone(p, .4) + a * synth.bass_tone(p - 7, .4)),
                      (f"p + {a} (p+5)", synth.bass_tone(p, .4) + a * synth.bass_tone(p + 5, .4))]
        for a in (.15, .2, .3):
            cases.append((f"p + {a} harmonic (p-19)", synth.bass_tone(p, .4) + a * synth.bass_tone(p - 19, .4)))
        for name, x in cases:
            r, = detect.octave_tests(_tone_at(tmp_path, f"x{p}.wav", x), [(0.5, p, 0.9)])
            assert not r["third"], (name, p, r)
            old_fooled += bool("ac15" in r and r["low_partials_db"] >= detect.THIRD_PARTIAL_DB)
        r, = detect.octave_tests(_tone_at(tmp_path, f"t{p}.wav", synth.bass_tone(p - 19, .4, h=weak)), [(0.5, p, 0.9)])
        assert r["third"] and r["ac15"] < r["ac3"] - detect.THIRD_MARGIN, (p, r)
        assert r["fifth_partial_db"] >= detect.THIRD_FIFTH_DB
    assert old_fooled >= 6 * 10                                         # the period test and the old guard said yes


@pytest.mark.parametrize("form", LOW_FORMS)
def test_stem_bass_tool_follows_late_and_lists_the_third(tmp_path, monkeypatch, form):
    """The stem tool's own path (stems._bass_detectors): a note lowered by its own test, a same-pitch neighbour whose
    attack hides the octave (lean_late) following it, and a note read on the third partial of B0 listed for review and
    left as written (octave_reasons, listed_19 / would_list_19, listed_19_at)."""
    parts = [(0.5, synth.bass_tone(26, 0.3)), (1.0, _attack_note(38, 0.3, form=form)),
             (1.5, synth.bass_tone(23, 0.3, h=(.05, .4, 1, .5, .3)))]
    path = _attack_stem(tmp_path, f"stem_{form}.wav", parts)
    y = stems._load(path, stems.BASS_SR)
    g = stems.Grid(120.0, 0.5, 4, 4, 1)
    monkeypatch.setattr(stems, "_measure_voiced", lambda y, sr, tr, g: {1: 0.1})      # bar 1 poorly voiced

    def notes():
        out = []
        for i, (sec, p) in enumerate(((0.5, 38), (1.0, 38), (1.5, 42))):
            tick = int(round(g.sec2tick(sec)))
            pos, m, b, tib = g.pos(tick)
            out.append({"pos": pos, "tick": tick, "measure": m, "beat": b, "tick_in_beat": tib, "len": 48, "pitch": p,
                        "name": ("D2", "D2", "F#2")[i], "octave_ambiguous": False, "octave_reasons": [], "sec": sec})
        return out
    got, info = stems._bass_detectors(path, y, stems.BASS_SR, g, {}, notes(), ("bass-octave",), 23, 71)
    assert [n["pitch"] for n in got] == [26, 26, 42], got
    assert [n["octave_reasons"] for n in got] == [["octave_lowered"]] * 2 + [["third_harmonic_suspect"]]
    assert got[2]["octave_ambiguous"] and "detector" not in got[2]
    x = info["bass-octave"]
    assert (x["lowered"], x["would_lower"], x["listed_19"], x["would_list_19"]) == (2, 2, 1, 1)
    assert x["listed_19_at"] == [{"pos": got[2]["pos"], "pitch": 42, "name": "F#2", "if_lower": "B0"}]
    off, info = stems._bass_detectors(path, y, stems.BASS_SR, g, {}, notes(), (), 23, 71)
    x = info["bass-octave"]
    assert [n["pitch"] for n in off] == [38, 38, 42] and not any(n["octave_reasons"] for n in off)
    assert (x["lowered"], x["would_lower"], x["listed_19"], x["would_list_19"]) == (0, 2, 0, 1)



def test_stem_bass_tool_window_ends_at_an_attack_bass_adds(tmp_path, monkeypatch):
    """With bass and bass-octave both on, a note is cut at an attack `bass` adds, and its octave test windows end there
    too, as in the draft tool. Running on to the note's written end, the later window of a true D2 lies inside the
    added D1 and the D2 follows its lowered neighbour."""
    t = np.arange(int(0.12 * 22050)) / 22050
    high = synth.bass_tone(38, 0.12) * np.exp(-t / 0.03)            # a true D2, gone within about 95 ms
    path = _attack_stem(tmp_path, "stem.wav", [(0.5, synth.bass_tone(26, 0.3)), (1.0, high),
                                               (1.125, synth.bass_tone(26, 0.4))])
    y = stems._load(path, stems.BASS_SR)
    g = stems.Grid(120.0, 0.5, 4, 4, 1)
    monkeypatch.setattr(stems, "_measure_voiced", lambda y, sr, tr, g: {1: 0.1})      # bar 1 poorly voiced

    def notes():
        out = []
        for sec, ln in ((0.5, 48), (1.0, 96)):
            tick = int(round(g.sec2tick(sec)))
            pos, m, b, tib = g.pos(tick)
            out.append({"pos": pos, "tick": tick, "measure": m, "beat": b, "tick_in_beat": tib, "len": ln,
                        "pitch": 38, "name": "D2", "octave_ambiguous": False, "octave_reasons": [], "sec": sec})
        return out
    got, _ = stems._bass_detectors(path, y, stems.BASS_SR, g, {}, notes(), ("bass", "bass-octave"), 23, 71)
    assert [(n["pos"], n["len"], n["pitch"], n.get("detector")) for n in got] == [
        ("1:1:0", 48, 26, "bass-octave"), ("1:2:0", 24, 38, None), ("1:2:24", 24, 26, "bass")], got


def _upper_voice_over_quiet_b0(tmp_path):
    """Why rule 3 moves no note: a real upper voice at F#2 with weak harmonics (1, .03, .015) over a quiet B0 (gain .2,
    strong 3rd partial, 14 cents flat), 720 ms, on a 40-240 Hz noise pedestal that keeps the bar poorly voiced. pYIN
    writes F#2; the third-partial test reads `third` on it."""
    from scipy import signal as sg

    sr = 22050
    hz = lambda p: 440 * 2 ** ((p - 69) / 12)                            # noqa: E731
    rng = np.random.default_rng(96)
    for _ in range(10):
        noise = rng.normal(size=2 * sr)
    y = sg.sosfilt(sg.butter(3, [40, 240], btype="bandpass", fs=sr, output="sos"), noise)
    y = y / np.std(y) * .09
    t = np.arange(int(.72 * sr)) / sr
    env = np.clip(np.minimum(t, .72 - t) / .01, 0, 1)

    def tone(f, a):
        return sum(v * np.sin(2 * np.pi * (i + 1) * f * t) for i, v in enumerate(a))
    y[sr // 2:sr // 2 + len(t)] = .32 * env * np.exp(-.55 * t) * (
        tone(hz(42), (1, .03, .015)) + .2 * tone(hz(23) * 2 ** (-14 / 1200), (.1, .6, 1, .6, .4, .2)))
    return synth.write_wav(tmp_path / "upper.wav", y.astype(np.float32), sr)


def test_stem_bass_tool_never_moves_a_true_upper_voice_over_a_quiet_b0(tmp_path, monkeypatch):
    """Rule 3 lists and does not move: no test found separates a true high note over a quiet bass note a twelfth
    below from a note read on that bass note's third partial. This case is the true high note; every note pYIN
    writes there is listed or left alone, never moved, whatever later rule reads it."""
    path = _upper_voice_over_quiet_b0(tmp_path)
    raws = stems.bass_notes_sec(path)["notes"]
    assert raws and {r["pitch"] for r in raws} == {42}
    g = stems.Grid(120.0, 0.0, 4, 4, 1)
    monkeypatch.setattr(stems, "_measure_voiced", lambda y, sr, tr, g: {1: 0.32})     # as pYIN: poorly voiced
    y = stems._load(path, stems.BASS_SR)
    for r in raws:                         # three of them read `third` and are listed today
        tick = int(round(g.sec2tick(r["t0"])))
        pos, m, b, tib = g.pos(tick)
        note = {"pos": pos, "tick": tick, "measure": m, "beat": b, "tick_in_beat": tib, "pitch": 42, "name": "F#2",
                "len": max(6, int(round(g.sec2tick(r["t1"]))) - tick), "octave_ambiguous": False,
                "octave_reasons": [], "sec": r["t0"]}
        got, info = stems._bass_detectors(path, y, stems.BASS_SR, g, {}, [note], ("bass", "bass-octave"), 23, 71)
        mine = [n for n in got if n.get("detector") != "bass"]
        assert [n["pitch"] for n in mine] == [42], (r, got)
        assert set(mine[0]["octave_reasons"]) <= {"third_harmonic_suspect"}, mine
        assert info["bass-octave"]["lowered"] == 0 and not [n for n in got if n["pitch"] < 35]

def test_octave_tests_window_never_runs_past_the_note(tmp_path):
    """The test window ends at the note's end (t1, the next onset). Taken 6-128 ms after the onset whatever the note's
    length, it reads the low note after a short true high one (`third` on a 40-60 ms note before a note a twelfth
    lower, `lower` before one an octave lower). A note too short for OCTAVE_MIN_SEC gets no test, and a note just long
    enough is read on its own sound."""
    hz = lambda p: 440 * 2 ** ((p - 69) / 12)                           # noqa: E731
    weak = (.05, .4, 1, .5, .3)
    fooled, rows = 0, []
    for p in range(42, 48):
        for dur in (.04, .06, .09):
            for low, h in ((p - 19, weak), (p - 12, (.1, 1.0, 0, .5))):
                x = np.concatenate([synth.bass_tone(p, dur), synth.bass_tone(low, .4, h=h)])
                bs = _tone_at(tmp_path, f"short{p}{low}{int(dur * 1000)}.wav", x)
                r, = detect.octave_tests(bs, [(0.5, p, 0.5 + dur)])
                rows.append((p, dur, low, r))
                old, = detect.octave_tests(bs, [(0.5, p)])               # no end given: the full window, as before
                fooled += bool(old["lower"] or old.get("third"))
    assert not [x for x in rows if x[3]["lower"] or x[3]["lean"] or x[3].get("third")]
    for p, dur, low, r in rows:
        assert r.get("win_end", 0.5) <= 0.5 + dur + 1e-4
        assert (dur * 1000 >= 6 + detect.OCTAVE_MIN_SEC * 1000) is ("win_end" in r), (p, dur, r)
    for p in range(42, 48):
        # a twelfth-low note of 90 ms right before another note is still read on its own sound
        x = np.concatenate([synth.bass_tone(p - 19, .09, h=weak), synth.bass_tone(p + 2, .4)])
        r, = detect.octave_tests(_tone_at(tmp_path, f"long{p}.wav", x), [(0.5, p, 0.59)])
        assert r["third"] and r["win_end"] == pytest.approx(0.59), (p, r)
    assert fooled >= 6                                                  # the full window was fooled



@pytest.mark.parametrize("low", [(.1, 1.0, .25, .5), (.1, 1.0, 0, .5)], ids=["clear", "ambiguous"])       # as LOW_FORMS
def test_octave_tests_read_the_shortest_pyin_note(tmp_path, low):
    """A window of 60 ms is enough, so pYIN's shortest note (6 frames, 69.7 ms) gets a test. An octave-low note that
    pYIN tracked for 69.7 ms reads that way (lower or lean) on that much of its sound, and a true high note of that
    length, right before an octave-low note, reads nothing (its window ends at its end)."""
    dur = 6 * 256 / 22050
    for p in range(35, 48):
        x = synth.bass_tone(p - 12, .4, h=low)
        r, = detect.octave_tests(_tone_at(tmp_path, f"low{p}.wav", x), [(0.5, p, 0.5 + dur)])
        assert (r["lower"] or r["lean"]) and r["win_end"] == pytest.approx(0.5 + dur, abs=1e-4), (p, r)
        x = np.concatenate([synth.bass_tone(p, dur), synth.bass_tone(p - 12, .4, h=(.1, 1.0, 0, .5))])
        r, = detect.octave_tests(_tone_at(tmp_path, f"high{p}.wav", x), [(0.5, p, 0.5 + dur)])
        assert "win_end" in r and not (r["lower"] or r["lean"] or r.get("third")), (p, r)
    assert 0.5 + detect.OCTAVE_WINDOW_SEC[0] + detect.OCTAVE_MIN_SEC <= 0.5 + dur


def test_combine_crash_wins_and_only_switched_on():
    verd = {"hats": ["open_hat"], "crash": ["crash"]}
    assert detect.combine(verd, "closed_hat", 0, ()) is None
    assert detect.combine(verd, "closed_hat", 0, ("hats",)) == "open_hat"
    assert detect.combine(verd, "closed_hat", 0, ("hats", "crash")) == "crash"


def test_edges_skipped_and_no_stereo_no_verdicts():
    f = _x()
    f["x"][:, S] = -5.0
    v = detect.drum_verdicts(f, [(5 * detect.D_HOP / detect.DRUM_SR, "closed_hat", False)])
    assert all(x == [None] for x in v.values())
    assert all(v == [None] for v in detect.drum_verdicts({"x": None}, [(SEC, "closed_hat", True)]).values())


def test_sign_threshold():
    assert not detect.sign(7, 10)
    assert detect.sign(8, 160)
    assert not detect.sign(8, 161)


# ---------------------------------------------------------------- stereo gate

def _hats(n_sec=3.0, seed=0):
    rng = np.random.default_rng(seed)
    y = np.zeros(int(n_sec * synth.DRUM_SR))
    for t in np.arange(0.3, n_sec - 0.3, 0.25):
        a = int(t * synth.DRUM_SR)
        h = synth.hat(rng)
        y[a:a + h.size] += h
    return y


def test_drum_features_mono_identical_narrow_stereo(tmp_path):
    import soundfile as sf
    y = _hats().astype(np.float32)
    sr = synth.DRUM_SR
    sf.write(tmp_path / "mono.wav", y, sr)
    sf.write(tmp_path / "same.wav", np.stack([y, y], 1), sr)
    sf.write(tmp_path / "narrow.wav", np.stack([y, y * 1.01], 1), sr)
    sf.write(tmp_path / "wide.wav", np.stack([y, _hats(seed=7).astype(np.float32)], 1), sr)
    assert detect.drum_features(tmp_path / "mono.wav")["stereo"] == "mono"
    assert detect.drum_features(tmp_path / "same.wav")["stereo"] == "mono"
    nr = detect.drum_features(tmp_path / "narrow.wav")
    assert nr["stereo"] == "narrow" and nr["width_db"] < detect.NARROW_DB and nr["x"] is None
    wd = detect.drum_features(tmp_path / "wide.wav")
    assert wd["stereo"] == "stereo" and wd["x"].shape[1] == 3


@pytest.fixture(scope="module")
def drum_wav(tmp_path_factory):
    d = tmp_path_factory.mktemp("drums_det")
    y, _ = synth.drum_stem()
    return synth.write_wav(d / "drums.wav", y, synth.DRUM_SR)


def test_stem_drum_hits_mono_stem_unchanged_and_says_so(drum_wav):
    off = server.tool_stem_drum_hits(str(drum_wav), 120, 0.5)["result"]
    on = server.tool_stem_drum_hits(str(drum_wav), 120, 0.5, detectors=["all"])
    R = on["result"]
    assert [(h["pos"], h["class"]) for h in R["hits"]] == [(h["pos"], h["class"]) for h in off["hits"]]
    assert R["counts"] == off["counts"]
    d = R["detectors"]
    assert d["on"] == ["hats", "crash"] and d["stereo"] == "mono"
    assert not d["hats"]["ran"] and not d["crash"]["ran"]
    assert "모노" in d["skipped"] and "모노" in on["summary_text"]
    assert off["detectors"]["on"] == [] and "skipped" not in off["detectors"]
    assert not any("detector" in h for h in off["hits"])
    with pytest.raises(EarError) as e:
        server.tool_stem_drum_hits(str(drum_wav), 120, 0.5, detectors=["bass"])
    assert e.value.code == "BAD_ARGUMENT"


# ---------------------------------------------------------------- bass signal tests

def _bass_wav(tmp_path, notes, name="b.wav"):
    y = synth.bass_stem(notes, bpm=120.0, first=0.5)
    return synth.write_wav(tmp_path / name, y, 22050)


def test_attack_cells_finds_restruck_low_note(tmp_path):
    p = _bass_wav(tmp_path, [(i * 0.5, 0.5, 28) for i in range(16)])       # E1 eighths
    bs = detect.bass_signal(p)
    starts = [0.5 + i * 0.25 for i in range(1, 15)]
    mids = [t + 0.125 for t in starts]
    a = detect.attack_cells(bs, [(t, 0.125) for t in starts])
    assert sum(r["pitch"] == 28 for r in a) >= 12, a
    b = detect.attack_cells(bs, [(t, 0.125) for t in mids])
    assert all(r["pitch"] is None for r in b), b


def test_attack_cells_ignores_high_notes(tmp_path):
    p = _bass_wav(tmp_path, [(i * 0.5, 0.5, 45) for i in range(16)])       # A2: above B1, not this detector's
    a = detect.attack_cells(detect.bass_signal(p), [(0.5 + i * 0.25, 0.125) for i in range(1, 15)])
    assert all(r["pitch"] is None for r in a)


def test_octave_tests_written_high_vs_true(tmp_path):
    low = _bass_wav(tmp_path, [(i * 2, 2, 29) for i in range(4)], "low.wav")      # F1 sounding
    true = _bass_wav(tmp_path, [(i * 2, 2, 41) for i in range(4)], "true.wav")    # F2 sounding
    ts = [0.5 + i * 1.0 for i in range(4)]
    o_low = detect.octave_tests(detect.bass_signal(low), [(t, 41) for t in ts])    # written F2
    o_true = detect.octave_tests(detect.bass_signal(true), [(t, 41) for t in ts])
    assert all(r["lower"] for r in o_low), o_low
    assert not any(r["lower"] for r in o_true), o_true
    out = detect.octave_tests(detect.bass_signal(low), [(ts[0], 52), (ts[0], 33)])   # outside 35-47
    assert not any(r["lower"] for r in out)


def test_band_power_interpolates_empty_low_band():
    import librosa
    fb = librosa.fft_frequencies(sr=22050, n_fft=8192)
    col = np.ones_like(fb)
    b0 = float(librosa.midi_to_hz(23))
    sel = (fb >= b0 * 2 ** (-0.6 / 12)) & (fb <= b0 * 2 ** (0.6 / 12))
    assert not sel.any()                                   # the band the default check reads as -120 dB
    v = detect.band_power_db(col, fb, b0)
    assert -10 < v < 10
    assert detect.band_power_db(col, fb, 110.0) == pytest.approx(10 * np.log10(
        col[(fb >= 110 * 2 ** (-0.6 / 12)) & (fb <= 110 * 2 ** (0.6 / 12))].sum() + 1e-12))


def test_stem_bass_notes_default_unchanged_and_detectors_listed(tmp_path):
    p = _bass_wav(tmp_path, [(i, 1, 40 + (i % 4)) for i in range(16)])
    off = server.tool_stem_bass_notes(str(p), 120, 0.5)["result"]
    on = server.tool_stem_bass_notes(str(p), 120, 0.5, detectors="all")["result"]
    assert off["detectors"]["on"] == []
    assert not off["detectors"]["bass"]["ran"] and not off["detectors"]["bass-octave"]["ran"]
    assert not any("detector" in n for n in off["notes"])
    # a cleanly voiced stem: the detectors are gated by poorly voiced bars and change nothing
    assert [(n["pos"], n["pitch"]) for n in on["notes"]] == [(n["pos"], n["pitch"]) for n in off["notes"]]
    assert on["detectors"]["on"] == ["bass", "bass-octave"]
    with pytest.raises(EarError):
        server.tool_stem_bass_notes(str(p), 120, 0.5, detectors=["crash"])


def test_bass_detect_public_entry_shapes(tmp_path):
    p = _bass_wav(tmp_path, [(i, 1, 41) for i in range(8)])
    cells = [[0.5 + i * 0.125, 0.125] for i in range(32)]
    notes = [[0.5 + i * 0.5, 0.9 + i * 0.5, 41] for i in range(8)]
    r = stems.bass_detect(p, cells, notes)
    assert len(r["attacks"]) == 32 and len(r["octave"]) == 8 and len(r["octave_reasons_interp"]) == 8
    assert not any(o["lower"] for o in r["octave"])

def _fading_sine(p, dur, decay=10.0, sr=22050):
    t = np.arange(int(dur * sr)) / sr
    return 0.4 * np.exp(-decay * t) * np.sin(2 * np.pi * 440 * 2 ** ((p - 69) / 12) * t)


def test_octave_tests_both_periods(tmp_path):
    """`both`: the written period repeats clearest and twice it still does. A true high note that dies away reads like
    this at every pitch of the range (which is why the mark may only list a note); a note sounding an octave lower is
    `lower`, a third-partial reading is `third`, and neither is `both`."""
    at = [0.5 + i * 0.6 for i in range(len(OCTAVE_RANGE))]
    lows = [i for i, p in enumerate(OCTAVE_RANGE) if p - detect.THIRD_SEMITONES >= 23]
    for name, sound, want in (("high", lambda p: _fading_sine(p, 0.3), "both"),
                              ("low", lambda p: synth.bass_tone(p - 12, 0.3), "lower"),
                              ("third", lambda p: synth.bass_tone(p - 19, 0.3, h=(.05, .25, 1, .25, .12)), "third"),
                              ("gone at once", lambda p: _fading_sine(p, 0.3, decay=80), None)):
        bs = detect.bass_signal(_attack_stem(tmp_path, f"{name}.wav", [(t, sound(p)) for t, p in zip(at, OCTAVE_RANGE)]))
        rows = detect.octave_tests(bs, [(t, p, t + 0.3) for t, p in zip(at, OCTAVE_RANGE)])
        for i in (lows if want == "third" else range(len(rows))):
            r = rows[i]
            assert [k for k in ("lower", "third", "both") if r[k]] == ([want] if want else []), (name, r)
            if want in ("both", "third"):                    # a third reading repeats at both periods as well
                assert r["ac1"] >= r["ac2"] > 0.7


def test_octave_tests_mark_only_the_notes_they_can_read(tmp_path):
    """The same fading tone reads `both` on one side of each guard and gets no test and no mark on the other: a note too
    short for the window, a pitch outside 35-47, a stem that is as good as silent there."""
    def both(p, dur=0.3, level=1.0):
        # one file per case: a file rewritten under one name within a tick of its time stamp comes from the cache
        name = f"one_{p}_{dur}_{level}.wav"
        r, = detect.octave_tests(_tone_at(tmp_path, name, level * _fading_sine(p, 0.4)), [(0.5, p, 0.5 + dur)])
        assert ("win_end" in r) is bool(r.get("both")), r
        return bool(r.get("both"))
    for p in (36, 42, 47):
        assert [both(p, dur) for dur in (0.050, 0.064, 0.068)] == [False, False, True], p
    assert [both(p) for p in (34, 35, 47, 48, 50)] == [False, True, True, False, False]
    assert [both(42, level=x) for x in (0.005, 0.01)] == [False, True]
    # several notes in one call: every row has its own answer
    parts = [(0.5, 42), (1.1, 50), (1.7, 42)]
    bs = detect.bass_signal(_attack_stem(tmp_path, "three.wav", [(t, _fading_sine(p, 0.3)) for t, p in parts]))
    rows = detect.octave_tests(bs, [(0.5, 42, 0.55), (1.1, 50, 1.4), (1.7, 42, 2.0)])
    assert [bool(r.get("both")) for r in rows] == [False, False, True]


def test_beside_lowered_reads_only_the_note_right_before():
    line = [(0, 24, 42), (24, 48, 42), (48, 72, 42), (96, 120, 42), (120, 144, 40), (168, 180, 40), (192, 216, None),
            (216, 240, 40)]
    low = [True, False, False, True, True, False, False, False]
    yes = [True] * 8
    #                      the lowered note itself no; next to it yes; two on no; ...; after a two-step rest of one cell yes
    assert detect.beside_lowered(line, low, yes, [24] * 8) == [False, True, False, False, False, True, False, False]
    assert detect.beside_lowered(line, low, yes, [23] * 8)[5] is False                      # the rest is too long
    assert detect.beside_lowered(line, low, [False] * 8, [24] * 8) == [False] * 8
    assert detect.beside_lowered([(0, 24, 42), (24, 48, 40)], [True, False], yes, [24] * 2) == [False, False]
    assert detect.beside_lowered([(0, 24, 42), (24, 48, 42)], [True, True], yes, [24] * 2) == [False, False]
    assert detect.beside_lowered([], [], [], []) == []


def _beside_case(tmp_path, monkeypatch, first=0.5):
    """120 BPM: a D2 sounding D1 at 0.5 s, a true D2 that dies away one 16th after its end; bar 1 starts at `first`."""
    path = _attack_stem(tmp_path, "stem.wav", [(0.5, synth.bass_tone(26, 0.25)), (0.875, _fading_sine(38, 0.25))])
    y = stems._load(path, stems.BASS_SR)
    g = stems.Grid(120.0, first, 4, 4, 1)
    monkeypatch.setattr(stems, "_measure_voiced", lambda y, sr, tr, g: {1: 0.1, 2: 0.9})

    def run(detectors):
        notes = []
        for sec in (0.5, 0.875):
            tick = int(round(g.sec2tick(sec)))
            pos, m, b, tib = g.pos(tick)
            notes.append({"pos": pos, "tick": tick, "measure": m, "beat": b, "tick_in_beat": tib, "len": 48, "pitch": 38,
                          "name": "D2", "octave_ambiguous": False, "octave_reasons": [], "sec": sec})
        got, info = stems._bass_detectors(path, y, stems.BASS_SR, g, {}, notes, detectors, 23, 71)
        return got, info["bass-octave"]
    return run


def test_stem_bass_tool_lists_a_high_note_beside_a_lowered_one(tmp_path, monkeypatch):
    """The stem tool lists the note left an octave above its lowered neighbour (listed_12_at, octave_high_suspect) and
    does not move it: here it is a true high note. Off, it only counts it; in a well tracked bar it does nothing, also
    when the lowered note stands in a poorly tracked bar before it."""
    run = _beside_case(tmp_path, monkeypatch)
    got, x = run(("bass-octave",))
    assert [(n["pitch"], n["octave_reasons"]) for n in got] == [(26, ["octave_lowered"]), (38, ["octave_high_suspect"])]
    assert got[1]["octave_ambiguous"] and "detector" not in got[1]
    assert (x["lowered"], x["listed_12"], x["would_list_12"], x["listed_19"]) == (1, 1, 1, 0)
    assert x["listed_12_at"] == [{"pos": got[1]["pos"], "pitch": 38, "name": "D2", "if_lower": "D1"}]
    got, x = run(())
    assert [(n["pitch"], n["octave_reasons"]) for n in got] == [(38, []), (38, [])]
    assert (x["listed_12"], x["would_list_12"], x["listed_12_at"]) == (0, 1, [])
    monkeypatch.setattr(stems, "_measure_voiced", lambda y, sr, tr, g: {1: 0.9})
    assert run(("bass-octave",))[1]["would_list_12"] == 0
    got, x = _beside_case(tmp_path, monkeypatch, first=-1.125)(("bass-octave",))          # bar 2 starts at 0.875 s
    assert [n["measure"] for n in got] == [1, 2] and (x["lowered"], x["would_list_12"]) == (1, 0)
