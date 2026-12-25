"""The detectors in the draft: names and defaults, low-confidence codes, what a verdict changes in the drums and the
bass, and the lines of the report."""
import dataclasses

import pytest

from conftest import steady_beats
from punchstrip_draft import drums as DR
from punchstrip_draft.grid import build_grid

BPM = 120.0
Q = 60 / BPM


def _grid(bpb=4, n_bars=8):
    beats, downbeats = steady_beats(bpm=BPM, n=n_bars * bpb + 8, bpb=bpb)
    return build_grid(beats, downbeats, [], (n_bars * bpb + 8) * Q + 1, auto_rephase=False)


@pytest.mark.parametrize("cls,key", [("kick", "kick"), ("snare", "snare"), ("closed_hat", "hat")])
def test_low_confidence_code_reaches_the_check_list(cls, key):
    g = _grid()
    hits = [[g.bars[b].start + k * Q, cls, 0.3] for b in range(4) for k in range(2)]
    lab = DR.section_labels(g, hits, None, (1, 4))
    assert f"{key.upper()}_LOW_CONF" in lab["codes"]
    assert lab["check"] == [key]                        # the code reaches the list
    lab = DR.section_labels(g, [[h[0], h[1], 0.9] for h in hits], None, (1, 4))
    assert lab["codes"] == [] and lab["check"] == []


# ---------------------------------------------------------------- --try

import json  # noqa: E402

import mido  # noqa: E402

from punchstrip_draft import bass as BASS  # noqa: E402
from punchstrip_draft import cli  # noqa: E402
from punchstrip_draft import detectors as DET  # noqa: E402
from punchstrip_draft import pipeline as PL  # noqa: E402
from punchstrip_draft.notes import place  # noqa: E402
from test_pipeline import BEATS, _paths, _write_mix, mocked  # noqa: E402,F401  (fixture)


def test_try_names_all_and_unknown():
    assert DET.parse("") == () and DET.parse(None) == ()
    assert DET.parse("bass-octave, hats") == ("hats", "bass-octave")      # canonical order
    assert DET.parse("all") == DET.NAMES == ("hats", "crash", "bass", "bass-octave", "lead-low", "lead-alternatives")
    with pytest.raises(DET.TryError) as e:
        DET.parse("hats,cymbal")
    assert "cymbal" in str(e.value) and all(n in str(e.value) for n in DET.NAMES)


@pytest.mark.parametrize("option", ["--try", "--no-try"])
@pytest.mark.parametrize("names", [("hat",), ("bogus", "hats")])
def test_cli_refuses_an_unknown_name_with_the_list(capsys, tmp_path, monkeypatch, option, names):
    monkeypatch.setattr(PL, "run", lambda *args: None)
    monkeypatch.setattr(cli, "resolve", lambda **k: None)
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"x")
    args = [arg for name in names for arg in (option, name)]
    with pytest.raises(SystemExit) as e:
        cli.run_cmd([str(wav), "--out", str(tmp_path / "o"), *args], False)
    assert e.value.code == 2
    err = capsys.readouterr().err
    assert f"{option}에 모르는 이름 '{names[0]}'" in err and ", ".join(DET.NAMES) in err


@pytest.mark.parametrize("args,expected", [
    ([], DET.NAMES),                                         # all on from the start
    (["--try", "all"], DET.NAMES),
    (["--no-try", "all"], ()),
    (["--try", "bass-octave"], DET.NAMES),                   # naming one that is already on: harmless
    (["--try", "hats", "--try", "hats,crash"], DET.NAMES),
    # the default before the others were on
    (["--no-try", "hats,crash,bass-octave,lead-low,lead-alternatives"], ("bass",)),
    (["--try", "all", "--no-try", "bass,crash"], ("hats", "bass-octave", "lead-low", "lead-alternatives")),
    (["--no-try", "all", "--try", "all"], ()),               # --no-try wins in either order
    (["--no-try", "hats", "--try", "hats"], ("crash", "bass", "bass-octave", "lead-low", "lead-alternatives")),
    (["--no-try", "bass", "--no-try", "crash"], ("hats", "bass-octave", "lead-low", "lead-alternatives")),
    (["--try", "all", "--no-try", "bass", "--no-try", "crash"], ("hats", "bass-octave", "lead-low", "lead-alternatives")),
] + [(["--no-try", name], tuple(n for n in DET.NAMES if n != name)) for name in DET.NAMES])
def test_cli_try_reaches_the_options(monkeypatch, tmp_path, args, expected):
    seen = []
    monkeypatch.setattr(PL, "run", lambda audio, out, paths, opts: seen.append(opts))
    monkeypatch.setattr(cli, "resolve", lambda **k: None)
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"x")
    assert cli.run_cmd([str(wav), "--out", str(tmp_path / "o"), *args], False) == 0
    assert seen[0].try_detectors == expected
    if not args:
        assert seen[0].try_detectors == PL.Options().try_detectors == DET.DEFAULT_ON == DET.NAMES


HITS = [[1.0, "closed_hat", 0.8], [1.1, "closed_hat", 0.8], [1.2, "closed_hat", 0.8], [1.3, "ride", 0.3],
        [1.4, "kick", 0.9]]
WOULD = [{"hats": "open_hat"}, {"hats": "drop"}, {"hats": "open_hat", "crash": "crash"}, {"crash": "crash"}, None]
ST = {"kind": "stereo", "width_db": -3.0}


def test_apply_drums_only_what_is_switched_on():
    out, info = DET.apply_drums(HITS, WOULD, (), ST)
    assert out == HITS and not info["hats"]["ran"] and not info["crash"]["ran"]
    out, info = DET.apply_drums(HITS, WOULD, ("hats",), ST)
    assert [h[1] for h in out] == ["open_hat", "open_hat", "ride", "kick"]
    assert info["hats"]["changed"] == {"closed_hat->open_hat": 2, "removed": 1}
    out, info = DET.apply_drums(HITS, WOULD, ("hats", "crash"), ST)    # a crash verdict wins over the hat rules
    assert [h[1] for h in out] == ["open_hat", "crash", "crash", "kick"]
    assert info["crash"]["changed"] == {"closed_hat->crash": 1, "ride->crash": 1}
    out, info = DET.apply_drums(HITS, [None] * 5, ("hats", "crash"), {"kind": "mono", "width_db": None})
    assert out == HITS and info["skipped"] == "mono" and not info["hats"]["ran"]
    ran, sug = DET.report_lines(info, None)
    assert any("모노" in x for x in ran) and sug == []


@pytest.mark.parametrize("kind,word", [("mono", "모노"), ("narrow", "좌우 폭이 아주 좁은")])
def test_mono_recording_is_a_plain_note_once(kind, word):
    """hats and crash are on by default, so every mono or narrow-stereo song reaches this line: one calm sentence
    naming both detectors, saying nothing changed, not worded as a failure (no "건너뛰었습니다", no brackets)."""
    _, info = DET.apply_drums(HITS, [None] * 5, DET.DEFAULT_ON, {"kind": kind, "width_db": -30.0})
    assert not info["hats"]["ran"] and not info["crash"]["ran"]
    ran, sug = DET.report_lines(info, None)
    line, = ran
    assert line == f"hats, crash: {DET.DRUM_SKIP_KO[kind]}" and word in line and "그대로 두었습니다" in line
    assert "건너뛰" not in line and "(" not in line and not line.endswith(".") and sug == []
    # a real problem of the drums stage still reads as one
    _, info = DET.apply_drums(HITS, [None] * 5, DET.DEFAULT_ON, {"kind": kind, "width_db": -30.0})
    info["problem"] = "drums 실패(MabiEarTooOld)"
    assert DET.report_lines(info, None)[0] == ["hats, crash: 검출을 건너뛰었습니다 (drums 실패(MabiEarTooOld))"]


def test_hat_slot_comes_from_the_draft_grid():
    """mabi-ear reads on / off the eighth on its single-tempo grid, which drifts where the recording's tempo moves
    and then drops hats that are on an eighth of the draft's grid. The draft picks the verdict for the hit's slot on its own
    grid."""
    g = _grid()
    b = g.bars[2]
    on8, off8 = b.start + Q, b.start + Q + Q / 4           # beat 2, and the 16th after it
    assert not DET.off_eighth(g, on8) and DET.off_eighth(g, off8)
    w = {"hats": "drop", "hats_off_eighth": "drop", "hats_on_eighth": None}      # mabi-ear: "off the eighth"
    hits = [[on8, "closed_hat", 0.8], [off8, "closed_hat", 0.8]]
    out, info = DET.apply_drums(hits, [w, dict(w)], ("hats",), ST, g)
    assert [h[0] for h in out] == [on8]                      # the on-beat hat stays
    assert info["hats"]["changed"] == {"removed": 1} and info["hats"]["would_change"] == 1
    out, _ = DET.apply_drums(hits, [w, dict(w)], ("hats",), ST)                 # no grid: mabi-ear's slot
    assert out == []
    w2 = {"hats_on_eighth": "open_hat", "hats_off_eighth": None}
    out, _ = DET.apply_drums(hits, [w2, dict(w2)], ("hats",), ST, g)
    assert [h[1] for h in out] == ["open_hat", "closed_hat"]


def test_suggestion_when_off_and_the_song_shows_the_sign():
    hits = [[i * 0.1, "closed_hat", 0.8] for i in range(100)]
    would = [{"hats": "open_hat"} if i % 10 == 0 else None for i in range(100)]
    _, info = DET.apply_drums(hits, would, (), ST)
    assert info["hats"]["sign"] and info["hats"]["would_change"] == 10
    ran, sug = DET.report_lines(info, None)
    assert ran == [] and sug == [DET.SIGN_KO["hats"]] and "hats 기능을 끈 --no-try" in sug[0]
    _, info = DET.apply_drums(hits, would[:50] + [None] * 50, (), ST)          # 5 of 100: under SIGN_MIN
    assert not info["hats"]["sign"]


@pytest.mark.parametrize("name", DET.DRUMS + DET.BASS)      # the lead ones say nothing when off
def test_suggestion_names_the_switch_that_really_turns_it_on(name):
    """Every detector is on by default, so a suggestion only shows after --no-try and must point at that option:
    `--try X` cannot switch X back on while --no-try X (or all) is in the command."""
    assert name in DET.DEFAULT_ON
    suggestion = DET.SIGN_KO[name]
    assert f"{name} 기능을 끈 --no-try 옵션을 빼고" in suggestion
    assert "--try" not in suggestion.replace("--no-try", "") and "켜" not in suggestion


@pytest.mark.parametrize("name", DET.DRUMS)
def test_drum_suggestion_only_for_a_switched_off_detector(name):
    """With the default selection no drum suggestion can show (the detector is on); after --no-try it shows when the
    song has the sign, and names --no-try."""
    hits = [[i * 0.1, "closed_hat", 0.8] for i in range(100)]
    would = [{"hats": "open_hat"} if i % 10 == 0 else None for i in range(100)]
    if name == "crash":
        would = [{"crash": "crash"} if i % 10 == 0 else None for i in range(100)]
    on = DET.select("", "")
    _, info = DET.apply_drums(hits, would, on, ST)
    assert info[name]["ran"] and not info[name]["sign"] and DET.report_lines(info, None)[1] == []
    _, info = DET.apply_drums(hits, would, DET.select("", name), ST)
    _, sug = DET.report_lines(info, None)
    assert sug == [DET.SIGN_KO[name]] and "--no-try" in sug[0]


def test_bass_suggestions_only_for_a_switched_off_detector(monkeypatch):
    voiced = [0.2, 0.9, None, None]
    # the case has one re-struck attack and one lowered note, under the sign's size: let any change count
    monkeypatch.setattr(BASS, "_sign", lambda changed, total: changed > 0)
    g, notes, raw, det = _bass_case()
    _, info = BASS.apply_detectors(g, list(notes), raw, det, voiced, DET.select("", ""))
    assert info["bass"]["ran"] and info["bass-octave"]["ran"] and DET.report_lines(None, info)[1] == []
    for name in DET.BASS:
        g, notes, raw, det = _bass_case()
        _, info = BASS.apply_detectors(g, list(notes), raw, det, voiced, DET.select("", name))
        assert DET.report_lines(None, info)[1] == [DET.SIGN_KO[name]], name


def _bass_case():
    g = _grid(n_bars=4)
    notes = [place(g, g.bars[0].start, g.bars[0].start + 4 * Q - 0.01, 41, vel=90, tags=[]),    # F2, held bar 1
             place(g, g.bars[1].start, g.bars[1].start + 4 * Q - 0.01, 41, vel=90, tags=[])]    # F2, held bar 2
    raw = {"notes": [{"t0": n.raw_sec, "t1": n.sec_end, "pitch": 41, "octave_reasons": []} for n in notes]}
    cells = BASS.cells_of(g)
    att = [{"t": t, "pitch": None} for t, _ in cells]
    for bar in (0, 1):
        att[g.bars[0].cells * bar + 8] = {"t": cells[g.bars[0].cells * bar + 8][0], "pitch": 29}   # beat 3
    det = {"attacks": att, "octave": [{"lower": True}, {"lower": True}], "octave_reasons_interp": [[], []]}
    return g, notes, raw, det


def test_bass_detectors_touch_only_poorly_voiced_bars():
    g, notes, raw, det = _bass_case()
    voiced = [0.2, 0.9, None, None]                                   # bar 1 lost by pYIN, bar 2 tracked
    same, info = BASS.apply_detectors(g, list(notes), raw, det, voiced, ())
    assert [(n.tick, n.pitch, n.end) for n in same] == [(n.tick, n.pitch, n.end) for n in notes]
    assert info["bass"]["would_add"] == 1 and info["bass-octave"]["would_lower"] == 1 and not info["bass"]["ran"]
    g, notes, raw, det = _bass_case()
    out, info = BASS.apply_detectors(g, notes, raw, det, voiced, ("bass", "bass-octave"))
    b1 = [n for n in out if n.bar == 1]
    assert [(n.pitch, "ATTACK_ADDED" in n.tags) for n in b1] == [(29, False), (29, True)]   # F2 -> F1, attack on 3
    assert b1[0].end == b1[1].tick                                    # the held note is cut at the new attack
    assert "OCTAVE_LOWERED" in b1[0].tags
    assert b1[0].tags.count("LOW_NOTE") == 1
    assert BASS.bar_flags(g, out, raw, None)[0]["low"] == 2
    assert [n.pitch for n in out if n.bar == 2] == [41]               # the tracked bar is left alone
    assert info["bass"]["added"] == 1 and info["bass-octave"]["lowered"] == 1


def test_promoted_crash_velocity_follows_the_stem():
    """A weak crash is written at its own strength, not at the closed hat's confidence velocity (full strength):
    mabi-ear gives crash_db (the hit's own cymbal level against the song's clear crashes), and the velocity follows."""
    g = _grid()
    t = [g.bars[1].start, g.bars[2].start, g.bars[3].start]
    hits = [[t[0], "closed_hat", 0.95], [t[1], "closed_hat", 0.95], [t[2], "closed_hat", 0.95]]
    would = [{"crash": "crash", "crash_db": 0.0}, {"crash": "crash", "crash_db": -5.0}, {"crash": "crash"}]
    out, info = DET.apply_drums(hits, would, ("crash",), ST, g)
    assert [h[1] for h in out] == ["crash"] * 3 and info["crash"]["changed"] == {"closed_hat->crash": 3}
    vel = {n.tick: n.vel for n in DR.build(g, out)}
    clear, weak, old = (vel[g.bars[i].tick] for i in (1, 2, 3))
    assert clear == DET.CRASH_FULL_VEL == 108 and weak == DET.crash_velocity(-5.0) == 81
    assert old == round(40 + 80 * 0.95)                       # an older mabi-ear without crash_db: as before
    assert DET.crash_velocity(3.0) == 108 and DET.crash_velocity(-60) == 30
    # a quiet real crash (7.7 dB under) and one at mabi-ear's cut-off (12 dB): quiet, not gone
    assert DET.crash_velocity(-7.7) == 69 and DET.crash_velocity(-12.0) == 54
    out, _ = DET.apply_drums(hits, would, (), ST, g)          # off: nothing changes, no velocity field
    assert out == hits
    # a weak promoted crash on the tick of a crash the default found never quietens it
    both = [[t[1], "crash", 0.7], [t[1] + 0.01, "closed_hat", 0.95]]
    out, _ = DET.apply_drums(both, [None, {"crash": "crash", "crash_db": -4.0}], ("crash",), ST, g)
    n, = DR.build(g, out)
    assert n.pitch == 49 and n.vel == round(40 + 80 * 0.7) == 96


def test_late_wash_crash_goes_where_the_wash_begins_and_the_hat_stays():
    """A closed hat whose wash begins at the next hit, 150 ms later, is no crash on its own tick. mabi-ear says where
    the crash belongs (crash_at, with the wash's crash_db): the hat stays and the crash goes there; on a crash already
    there the louder velocity is kept."""
    g = _grid()
    b = g.bars[1]
    cell = (b.end - b.start) / b.cells
    hat, at = b.start + 4 * cell, b.start + 6 * cell
    hits = [[hat, "closed_hat", 0.95], [at, "snare", 0.9]]
    would = [{"crash_at": round(at, 3), "crash_db": -1.3}, None]
    out, info = DET.apply_drums(hits, would, ("crash",), ST, g)
    assert sorted(h[1] for h in out) == ["closed_hat", "crash", "snare"] and out[0] == hits[0]
    assert info["crash"]["changed"] == {"late_wash->crash": 1} and info["crash"]["would_add"] == 1
    notes = DR.build(g, out)
    crash, = [n for n in notes if n.pitch == 49]
    snare, = [n for n in notes if n.pitch == 38]
    assert crash.tick == snare.tick and crash.vel == DET.crash_velocity(-1.3) == 100
    assert any(n.pitch == 42 for n in notes)                          # the hat is still there
    # a quieter crash the default found on that tick is raised to the wash's velocity, a louder one stays
    for conf, vel in ((0.5, 100), (0.95, 116)):
        out, _ = DET.apply_drums(hits + [[at, "crash", conf]], would + [None], ("crash",), ST, g)
        crashes = [n for n in DR.build(g, out) if n.pitch == 49]
        assert [n.vel for n in crashes] == [vel], conf
    # off: nothing changes; the report still counts it
    out, info = DET.apply_drums(hits, would, (), ST, g)
    assert out == hits and info["crash"]["would_add"] == 1 and info["crash"]["changed"] == {}


def test_every_change_key_reaches_the_report_in_korean():
    """Every key a drum detector can put under `changed` must have Korean wording in draft_report.md (never the raw
    `late_wash->crash`): each line keeps only the detector's name in English."""
    import re
    g = _grid()
    b = g.bars[1]
    cell = (b.end - b.start) / b.cells
    t = [b.start + i * cell for i in range(12)]
    hits = [[t[0], "closed_hat", 0.9], [t[1], "closed_hat", 0.9], [t[2], "ride", 0.9], [t[3], "open_hat", 0.9],
            [t[4], "closed_hat", 0.9], [t[6], "snare", 0.9], [t[7], "closed_hat", 0.9], [t[8], "crash", 0.9],
            [t[9], "closed_hat", 0.9]]
    would = [{"hats": "open_hat"}, {"hats": "drop"}, {"crash": "crash", "crash_db": -2.0},
             {"crash": "crash", "crash_db": -2.0}, {"crash_at": round(t[6], 3), "crash_db": -1.0}, None,
             {"crash_at": round(t[8], 3), "crash_db": -1.0}, None, {"crash": "crash", "crash_db": -3.0}]
    _, info = DET.apply_drums(hits, would, ("hats", "crash"), ST, g)
    ran, _ = DET.report_lines(info, None)
    assert len(ran) == 2
    for line in ran:
        name, _, rest = line.partition(": ")
        assert name in DET.DRUMS and not re.search(r"[A-Za-z_]", rest), line
    keys = set(info["hats"]["changed"]) | set(info["crash"]["changed"])
    assert keys == {"closed_hat->open_hat", "removed", "ride->crash", "open_hat->crash", "closed_hat->crash",
                    "late_wash->crash", "late_wash_on_crash"}, keys          # every kind of change was in the lines
    for a in DET.KO_CLASSES:                                    # any class pair the hat or crash rules can name
        for c in DET.KO_CLASSES:
            assert not re.search(r"[A-Za-z_]", DET._ko(f"{a}->{c}"))


def test_late_wash_onto_a_crash_adds_nothing_and_counts_nothing():
    """A late wash that lands on a crash already there (found by the default, or a promoted candidate) adds nothing:
    the louder velocity is kept, would_add and the suggestion count only new crashes, and two washes on one hit add one
    crash."""
    g = _grid(n_bars=12)
    hits, would = [], []
    for bar in (1, 3, 5, 7):                     # four default crashes, each with a hat just before it
        b = g.bars[bar]
        cell = (b.end - b.start) / b.cells
        hits += [[b.start - cell, "closed_hat", 0.9], [b.start, "crash", 0.95]]
        would += [{"crash_at": round(b.start, 3), "crash_db": -1.0}, None]
    b = g.bars[9]                                # a fifth hat whose wash begins on a hat promoted on its own tick
    cell = (b.end - b.start) / b.cells
    hits += [[b.start - 2 * cell, "closed_hat", 0.9], [b.start - cell, "closed_hat", 0.9]]
    would += [{"crash_at": round(b.start - cell, 3), "crash_db": -1.0}, {"crash": "crash", "crash_db": -1.0}]
    _, info = DET.apply_drums(hits, would, (), ST, g)
    assert info["crash"]["would_add"] == 1 and info["crash"]["sign"] is False     # only the promoted hat
    out, info = DET.apply_drums(hits, would, ("crash",), ST, g)
    assert info["crash"]["changed"] == {"late_wash_on_crash": 5, "closed_hat->crash": 1}
    assert sum(1 for h in out if h[1] == "crash") == 5                             # no second hit on any tick
    notes = DR.build(g, out)
    assert [n.vel for n in notes if n.pitch == 49] == [116] * 4 + [DET.crash_velocity(-1.0)]
    assert sum(1 for n in notes if n.pitch == 42) == 5                             # every hat before them stays
    # two washes that begin on one snare: one crash
    b = g.bars[11]
    cell = (b.end - b.start) / b.cells
    hits2 = [[b.start - 2 * cell, "closed_hat", 0.9], [b.start - cell, "ride", 0.9], [b.start, "snare", 0.9]]
    would2 = [{"crash_at": round(b.start, 3), "crash_db": -3.0}, {"crash_at": round(b.start, 3), "crash_db": -1.0},
              None]
    out, info = DET.apply_drums(hits2, would2, ("crash",), ST, g)
    assert [h[1] for h in out].count("crash") == 1 and info["crash"]["would_add"] == 1
    assert info["crash"]["changed"] == {"late_wash->crash": 1, "late_wash_on_crash": 1}
    crash, = [n for n in DR.build(g, out) if n.pitch == 49]
    assert crash.vel == DET.crash_velocity(-1.0)                                   # the louder of the two


def test_moved_crash_is_never_louder_than_the_hit_it_lands_on():
    """A moved crash at v100 partly covers a snare written at about v72. A crash added where a wash begins is never
    louder than the snare or kick there, so it covers it no more than a crash the default found with that hit's
    confidence would."""
    g = _grid()
    b = g.bars[1]
    cell = (b.end - b.start) / b.cells
    hat, at = b.start + 4 * cell, b.start + 6 * cell
    for conf, db in ((0.4, -1.3), (0.4, -10.0), (0.9, -1.3)):
        hits = [[hat, "closed_hat", 0.95], [at, "snare", conf]]
        out, _ = DET.apply_drums(hits, [{"crash_at": round(at, 3), "crash_db": db}, None], ("crash",), ST, g)
        notes = DR.build(g, out)
        crash, = [n for n in notes if n.pitch == 49]
        snare, = [n for n in notes if n.pitch == 38]
        assert crash.vel == min(DET.crash_velocity(db), snare.vel) and crash.vel <= snare.vel, (conf, db)
    assert DET.hit_velocity(0.4) == 72 and DET.hit_velocity(None) == 80 and DET.hit_velocity(2.0) == 120



def _crash_vels(g, out, ghosts=False):
    return [(n.tick, n.vel) for n in DR.build(g, out, ghosts=ghosts) if n.pitch == 49]


def test_late_washes_on_one_hit_obey_one_cap_in_any_order():
    """Every wash onto a quiet snare or kick obeys the same cap, in any order of the washes and of the hit list: the
    result does not depend on which wash comes first."""
    import itertools
    g = _grid()
    b = g.bars[1]
    cell = (b.end - b.start) / b.cells
    at = b.start + 6 * cell
    cap = DET.hit_velocity(0.4)
    for dbs in ((-1.0, -1.0), (-1.0, -10.0), (-10.0, -1.0)):
        rows = [([b.start + 3 * cell, "closed_hat", 0.9], {"crash_at": round(at, 3), "crash_db": dbs[0]}),
                ([b.start + 4 * cell, "ride", 0.9], {"crash_at": round(at, 3), "crash_db": dbs[1]}),
                ([at, "snare", 0.4], None)]
        want = min(cap, max(DET.crash_velocity(x) for x in dbs))
        for perm in itertools.permutations(rows):
            hits, would = [r[0] for r in perm], [r[1] for r in perm]
            out, info = DET.apply_drums(hits, would, ("crash",), ST, g)
            assert _crash_vels(g, out) == [(g.tick_of(at), want)], (dbs, perm)
            assert info["crash"]["changed"] == {"late_wash->crash": 1, "late_wash_on_crash": 1}
    assert cap == 72 and DET.crash_velocity(-1.0) == 102


def test_moved_crash_cap_protects_only_a_snare_or_kick_on_its_tick():
    """The cap is the quietest snare or kick on the crash's tick, not the hit the wash lands on (a quiet ghost, a side
    stick or a hat that hats dropped would crush a full crash); with no snare or kick there the crash keeps the wash's
    own velocity; ties at one second go to a crash, then a snare or kick, then the rest. A crash the default found
    there takes the louder of its velocity and the wash's (the default already put a crash with that snare)."""
    g = _grid()
    b = g.bars[1]
    cell = (b.end - b.start) / b.cells
    hat, at = b.start + 4 * cell, b.start + 6 * cell
    wash = {"crash_at": round(at, 3), "crash_db": -1.0}
    full = DET.crash_velocity(-1.0)
    for cls, conf, w, ghosts in (("closed_hat", 0.1, {"hats": "drop"}, False), ("ghost", 0.2, None, False),
                                 ("ghost", 0.2, None, True), ("side_stick", 0.3, None, False),
                                 ("ride", 0.1, None, False)):
        hits = [[hat, "closed_hat", 0.9], [at, cls, conf]]
        out, _ = DET.apply_drums(hits, [wash, w], ("hats", "crash"), ST, g)
        assert _crash_vels(g, out, ghosts) == [(g.tick_of(at), full)], (cls, ghosts)
    # a quiet hat and a snare (or kick) at one second, in either order: the snare's cap, never the hat's
    for cls in ("snare", "kick"):
        for conf in (0.9, 0.3):
            pair = [[at, "closed_hat", 0.1], [at, cls, conf]]
            got = set()
            for p in (pair, pair[::-1]):
                out, _ = DET.apply_drums([[hat, "closed_hat", 0.9]] + p, [wash, None, None], ("crash",), ST, g)
                got.add(tuple(_crash_vels(g, out)))
            assert got == {((g.tick_of(at), min(full, DET.hit_velocity(conf))),)}, (cls, conf, got)
    # a snare on the same tick as the hat the wash lands on (10 ms apart): its cap still holds
    hits = [[hat, "closed_hat", 0.9], [at, "closed_hat", 0.9], [at + 0.010, "snare", 0.3]]
    out, _ = DET.apply_drums(hits, [wash, None, None], ("crash",), ST, g)
    assert _crash_vels(g, out) == [(g.tick_of(at), DET.hit_velocity(0.3))]
    # a quiet snare and a loud kick on the tick: the quieter one's cap, in either order
    for pair in ([[at, "snare", 0.3], [at + 0.006, "kick", 0.95]], [[at, "kick", 0.95], [at + 0.006, "snare", 0.3]]):
        out, _ = DET.apply_drums([[hat, "closed_hat", 0.9]] + pair, [wash, None, None], ("crash",), ST, g)
        assert _crash_vels(g, out) == [(g.tick_of(at), DET.hit_velocity(0.3))], pair
    # a crash the default found on the tick of a quiet snare: raised to the wash's own velocity, not capped
    hits = [[hat, "closed_hat", 0.9], [at, "snare", 0.3], [at, "crash", 0.5]]
    out, _ = DET.apply_drums(hits, [wash, None, None], ("crash",), ST, g)
    assert _crash_vels(g, out) == [(g.tick_of(at), full)]


def _chain(g, hits, would, snare="prior", ghosts=False):
    """The draft's order (pipeline.run): cap hits, detectors, filter, notes. -> (notes, moved crash ticks)."""
    out, _ = DET.apply_drums(hits, would, ("hats", "crash"), ST, g, cap_hits=DR.written_hits(g, hits, snare, ghosts))
    moved = {g.tick_of(h[0]) for h in out if h[1] == "crash" and h not in hits}
    return DR.build(g, DR.filter_hits(g, out, snare=snare)[0], ghosts=ghosts), moved


def test_a_snare_or_kick_that_is_not_written_never_caps_a_moved_crash():
    """The cap comes from the notes that are written, not from the hits as heard: a kick's click heard as a snare of
    confidence .25, which the draft's own filter drops, would write a full crash at velocity 60. Every way a kick or
    snare is heard and not written: a click on a kick, a snare off the learned backbeat, the less sure of two on one
    tick and key."""
    g = _grid(n_bars=16)
    song = [h for b in g.bars[1:17] for h in ([b.start, "kick", 0.85], [b.start + Q, "snare", 0.85],
                                               [b.start + 2 * Q, "kick", 0.85], [b.start + 3 * Q, "snare", 0.85])]
    full = DET.crash_velocity(-0.5)

    def crash(at, extra, **kw):
        hits = song + [[at - 0.1, "closed_hat", 0.85]] + extra
        would = [None] * len(song) + [{"crash_at": round(at, 3), "crash_db": -0.5}] + [None] * len(extra)
        order = sorted(range(len(hits)), key=lambda i: hits[i][0])
        notes, _ = _chain(g, [hits[i] for i in order], [would[i] for i in order], **kw)
        c, = [n for n in notes if n.pitch == 49]
        there = [n.vel for n in notes if n.tick == c.tick and n.tags[0] in ("kick", "snare")]
        assert c.vel == min([full] + there), (extra, kw)
        return c.vel
    kick, off, snare = g.bars[5].start, g.bars[5].start + 1.5 * Q, g.bars[5].start + Q
    assert crash(kick, []) == full
    assert crash(kick, [[kick, "snare", 0.25]]) == full                             # the click: dropped, no cap
    assert crash(kick, [[kick, "snare", 0.25]], snare="all") == 60                  # written on request: it caps
    assert crash(off, [[off, "closed_hat", 0.9], [off, "snare", 0.7]]) == full      # off the backbeat: dropped
    assert crash(off, [[off, "closed_hat", 0.9], [off, "snare", 0.7]], snare="all") == DET.hit_velocity(0.7)
    assert crash(snare, [[snare + 0.012, "snare", 0.55]]) == full                   # two on one tick: the surer one
    assert crash(kick, [[kick + 0.012, "kick", 0.4]]) == full
    assert crash(off, [[off, "snare", 0.2], [off, "ghost", 0.6]], snare="all", ghosts=True) == full


def test_every_moved_crash_is_capped_by_the_notes_on_its_tick_and_nothing_else():
    """The rule over many random bars: the crash is as loud as its wash or as the quietest kick or snare NOTE there."""
    import random
    rnd = random.Random(7)
    g = _grid(n_bars=16)
    n_moved = n_lower = 0
    for k in range(60):
        hits = []
        for b in g.bars[1:17]:
            for c in range(16):
                for cls, p in (("kick", .3), ("snare", .35), ("snare", .1), ("closed_hat", .6), ("ghost", .1),
                               ("side_stick", .1)):
                    if rnd.random() < p:
                        hits.append([b.start + c * Q / 4 + rnd.uniform(-.02, .02), cls, round(rnd.uniform(.2, .95), 2)])
        hits.sort(key=lambda h: h[0])
        would, wash = [None] * len(hits), {}
        for i in rnd.sample(range(len(hits) - 12), 12):
            at = rnd.choice(hits[i + 1:i + 8])
            if hits[i][1] == "closed_hat" and at[0] - hits[i][0] > .06:
                would[i] = {"crash_at": round(at[0], 3), "crash_db": round(rnd.uniform(-11, 0), 1)}
                t = g.tick_of(at[0])
                wash[t] = max(wash.get(t, 0), DET.crash_velocity(would[i]["crash_db"]))
        snare, ghosts = rnd.choice(["prior", "all"]), rnd.random() < .5
        notes, moved = _chain(g, hits, would, snare, ghosts)
        for t in moved:
            c, = [n for n in notes if n.tick == t and n.pitch == 49]
            there = [n.vel for n in notes if n.tick == t and n.tags[0] in ("kick", "snare")]
            assert c.vel == min([wash[t]] + there), (k, t, snare, ghosts)
            n_moved += 1
            n_lower += c.vel < wash[t]
    assert n_moved > 200 and 50 < n_lower < n_moved


def test_the_run_caps_a_moved_crash_by_the_written_notes(mocked, tmp_path, monkeypatch):
    """The whole run: a click under a kick is not in roles.mid and leaves the crash on that kick alone."""
    inner = PL.run_ear
    at = BEATS[32]                                                          # a downbeat with a kick

    def ear(paths, croot, d, job):
        r = inner(paths, croot, d, job)
        if job["task"] == "drums":
            hits = sorted(r["hits"] + [[at, "snare", 0.25]], key=lambda h: h[0])
            i = max(k for k, h in enumerate(hits) if h[1] == "closed_hat" and h[0] < at)
            r = {"hits": hits, "would": [{"crash_at": at, "crash_db": 0.0} if k == i else None
                                         for k in range(len(hits))], "stereo": {"kind": "stereo", "width_db": -3.0}}
        return r
    monkeypatch.setattr(PL, "run_ear", ear)
    mix = _write_mix(tmp_path / "s.wav")
    for snare, want in (("prior", DET.CRASH_FULL_VEL), ("all", 60)):
        out = tmp_path / snare
        PL.run(mix, out, _paths(tmp_path), PL.Options(quiet=True, drums_snare=snare))
        tr = next(t for t in mido.MidiFile(str(out / "roles.mid")).tracks
                  if any(x.type == "track_name" and x.name == "drums" for x in t))
        assert [x.velocity for x in tr if x.type == "note_on" and x.velocity and x.note == 49] == [want]


def test_late_wash_on_the_tick_of_a_crash_adds_nothing():
    """Default, promoted and added crashes are one per tick, not one per hit: with a promoted hat at the snare's
    second, or a default crash 15 ms after the snare on the same 16th, a late wash on that snare adds no second crash
    and is not counted in would_add, the suggestion or late_wash->crash."""
    g = _grid(n_bars=12)
    b = g.bars[1]
    cell = (b.end - b.start) / b.cells
    at = b.start + 6 * cell
    hits = [[b.start + 4 * cell, "closed_hat", 0.9], [at, "snare", 0.9], [at, "closed_hat", 0.9]]
    would = [{"crash_at": round(at, 3), "crash_db": -1.0}, None, {"crash": "crash", "crash_db": -2.0}]
    _, info = DET.apply_drums(hits, would, (), ST, g)
    assert info["crash"]["would_add"] == 1
    out, info = DET.apply_drums(hits, would, ("crash",), ST, g)
    assert info["crash"]["changed"] == {"closed_hat->crash": 1, "late_wash_on_crash": 1}
    assert sum(h[1] == "crash" for h in out) == 1
    assert _crash_vels(g, out) == [(g.tick_of(at), DET.crash_velocity(-1.0))]       # the louder of the two
    hits, would = [], []
    for bar in (1, 3, 5, 7, 9):                  # five default crashes, each 15 ms after a snare on the same 16th
        bb = g.bars[bar]
        c = (bb.end - bb.start) / bb.cells
        hits += [[bb.start - 2 * c, "closed_hat", 0.9], [bb.start - c, "ride", 0.9], [bb.start, "snare", 0.9],
                 [bb.start + 0.015, "crash", 0.95]]
        would += [{"crash_at": round(bb.start, 3), "crash_db": -1.0}, {"crash_at": round(bb.start, 3),
                                                                        "crash_db": -3.0}, None, None]
    _, info = DET.apply_drums(hits, would, (), ST, g)
    assert info["crash"]["would_add"] == 0 and info["crash"]["sign"] is False
    on, info = DET.apply_drums(hits, would, ("crash",), ST, g)
    off, _ = DET.apply_drums(hits, would, (), ST, g)
    assert info["crash"]["changed"] == {"late_wash_on_crash": 10}
    assert sum(h[1] == "crash" for h in on) == 5 and _crash_vels(g, on) == _crash_vels(g, off)


def test_late_wash_target_found_whatever_the_rounding():
    """crash_at matches a hit's second within 1 ms, so a caller that rounds the hits otherwise (here to 0.1 ms) does
    not send the wash to a crash elsewhere in the song; with no hit within 35 ms the wash goes nowhere."""
    g = _grid()
    b = g.bars[1]
    cell = (b.end - b.start) / b.cells
    snare = b.start + 6 * cell + 0.00044
    hits = [[b.start + 2 * cell + 0.00031, "crash", 0.9], [b.start + 4 * cell + 0.00042, "closed_hat", 0.9],
            [snare, "snare", 0.9]]
    would = [None, {"crash_at": round(snare, 3), "crash_db": -1.0}, None]
    assert DET._late_targets(hits, would) == [(1, 2)]
    out, info = DET.apply_drums(hits, would, ("crash",), ST, g)
    assert info["crash"]["changed"] == {"late_wash->crash": 1}
    assert [t for t, _ in _crash_vels(g, out)] == [g.tick_of(hits[0][0]), g.tick_of(snare)]
    would[1] = {"crash_at": round(snare + 0.05, 3), "crash_db": -1.0}             # no hit near: nothing
    assert DET._late_targets(hits, would) == []
    out, info = DET.apply_drums(hits, would, ("crash",), ST, g)
    assert out == hits and info["crash"]["changed"] == {} and info["crash"]["would_add"] == 0

def test_bass_octave_leaning_note_follows_its_lowered_neighbour():
    """Two notes can miss the margin of the octave test although their same-pitch neighbours are lowered (lean); left
    alone they stay an octave high. A leaning note next to a lowered same-pitch note follows it."""
    g = _grid(n_bars=4)
    b = g.bars[0]
    cell = (b.end - b.start) / b.cells
    spans = [(0, 2, 40), (2, 4, 40), (4, 6, 43), (6, 8, 43), (8, 10, 43), (12, 14, 45)]
    notes = [place(g, b.start + a * cell, b.start + e * cell - 0.001, p, vel=90, tags=[]) for a, e, p in spans]
    raw = {"notes": [{"t0": n.raw_sec, "t1": n.sec_end, "pitch": n.pitch, "octave_reasons": []} for n in notes]}
    det = {"attacks": [{"t": t, "pitch": None} for t, _ in BASS.cells_of(g)],
           "octave": [{"lower": True, "lean": False}, {"lower": False, "lean": True},
                      {"lower": True, "lean": False}, {"lower": False, "lean": True},
                      {"lower": False, "lean": False},                 # ac2 < ac1: points up, never follows
                      {"lower": False, "lean": True}],                 # leans, but no lowered A2 next to it
           "octave_reasons_interp": [[]] * 6}
    voiced = [0.2, None, None, None]
    out, info = BASS.apply_detectors(g, notes, raw, det, voiced, ("bass-octave",))
    assert [n.pitch for n in sorted(out, key=lambda n: n.tick)] == [28, 28, 31, 31, 43, 45]
    assert info["bass-octave"]["lowered"] == 4
    notes2 = [place(g, b.start + a * cell, b.start + e * cell - 0.001, p, vel=90, tags=[]) for a, e, p in spans]
    _, info = BASS.apply_detectors(g, notes2, raw, det, [0.9, None, None, None], ("bass-octave",))
    assert info["bass-octave"]["lowered"] == 0                # a well tracked bar is left alone


def test_bass_octave_reads_the_test_of_its_own_raw_note_on_a_shared_onset():
    """Two raw notes can start on one onset (the note and a short note of another pitch). A note is matched to its test
    row by onset and pitch, in either order of the rows; by onset alone it can read the other pitch's test and stay
    high although its own test says lower an octave."""
    g = _grid(n_bars=4)
    b = g.bars[0]
    cell = (b.end - b.start) / b.cells
    note = lambda: place(g, b.start + 4 * cell, b.start + 8 * cell - 0.001, 42, vel=90, tags=[])  # noqa: E731
    t0 = note().raw_sec
    own = {"t0": t0, "t1": t0 + 0.3, "pitch": 42, "octave_reasons": []}
    other = {"t0": t0, "t1": t0 + 0.05, "pitch": 40, "octave_reasons": ["pyin_octave_jumps"]}
    t_own, t_other = {"lower": True, "lean": False}, {"lower": False, "lean": False}
    for rows, tests, reasons in (([own, other], [t_own, t_other], [[], ["x"]]),
                                 ([other, own], [t_other, t_own], [["x"], []])):
        det = {"attacks": [{"t": t, "pitch": None} for t, _ in BASS.cells_of(g)], "octave": tests,
               "octave_reasons_interp": reasons}
        out, info = BASS.apply_detectors(g, [note()], {"notes": rows}, det, [0.2, None, None, None], ("bass-octave",))
        assert [n.pitch for n in out] == [30] and info["bass-octave"]["lowered"] == 1, rows
    # no row of the note's own pitch on its onset: no test, the note stays
    det = {"attacks": [], "octave": [t_own], "octave_reasons_interp": [[]]}
    out, info = BASS.apply_detectors(g, [note()], {"notes": [dict(own, pitch=40)]}, det, [0.2, None, None, None],
                                     ("bass-octave",))
    assert [n.pitch for n in out] == [42] and info["bass-octave"]["would_lower"] == 0
    # the interpolated octave reasons are read from the note's own row too
    det = {"attacks": [], "octave": [t_other, dict(t_own, lower=False)], "octave_reasons_interp": [["x"], []]}
    out, _ = BASS.apply_detectors(g, [note()], {"notes": [other, own]}, det, [0.2, None, None, None],
                                  ("bass-octave",))
    assert "OCTAVE_AMBIGUOUS" not in out[0].tags


def test_bass_octave_note_hidden_by_its_attack_follows_its_lowered_neighbour():
    """A note can fail both tests at its onset because the window is its attack's; the test 60 ms later leans (the
    stage's lean_late). Next to a lowered note of the same pitch it follows; alone, or next to a lowered note of
    another pitch, it stays. followed_late counts the notes lowered that way."""
    g = _grid(n_bars=4)
    b = g.bars[0]
    cell = (b.end - b.start) / b.cells
    spans = [(0, 2, 38), (3, 5, 38), (8, 10, 40), (11, 13, 41), (16, 18, 45)]
    notes = lambda: [place(g, b.start + a * cell, b.start + e * cell - 0.001, p, vel=90, tags=[])  # noqa: E731
                     for a, e, p in spans]
    raw = {"notes": [{"t0": n.raw_sec, "t1": n.sec_end, "pitch": n.pitch, "octave_reasons": []} for n in notes()]}
    late = {"lower": False, "lean": False, "lean_late": True}
    det = {"attacks": [{"t": t, "pitch": None} for t, _ in BASS.cells_of(g)],
           "octave": [{"lower": True, "lean": False}, late,               # follows its lowered D2
                      {"lower": True, "lean": False}, late,               # F2 next to a lowered E2: stays
                      late],                                              # alone: stays
           "octave_reasons_interp": [[]] * 5}
    voiced = [0.2, None, None, None]
    out, info = BASS.apply_detectors(g, notes(), raw, det, voiced, ("bass-octave",))
    assert [n.pitch for n in sorted(out, key=lambda n: n.tick)] == [26, 26, 28, 41, 45]
    assert info["bass-octave"]["lowered"] == 3 and info["bass-octave"]["followed_late"] == 1
    det["octave"][1] = {"lower": False, "lean": False, "lean_late": False}  # the later window does not lean
    out, info = BASS.apply_detectors(g, notes(), raw, det, voiced, ("bass-octave",))
    assert [n.pitch for n in sorted(out, key=lambda n: n.tick)] == [26, 38, 28, 41, 45]
    assert info["bass-octave"]["followed_late"] == 0
    _, info = BASS.apply_detectors(g, notes(), raw, det, voiced, ())
    assert info["bass-octave"]["lowered"] == 0 and info["bass-octave"]["would_lower"] == 2


def test_bass_octave_third_partial_is_listed_not_moved():
    """Where the stem holds B0 the draft can write F#2 (its third partial), but the same evidence fits a true note over
    a quiet bass note a twelfth under it. So a note the stage marks `third` stays as written, tagged and counted, and
    the report names its bar, beat and the pitch 19 semitones lower, in a poorly tracked bar only; it does not follow a
    lowered neighbour an octave, and with the detector off only the would-count shows it."""
    g = _grid(n_bars=4)
    b = g.bars[0]
    cell = (b.end - b.start) / b.cells
    spans = [(0, 2, 42), (2, 4, 42), (4, 6, 43)]
    notes = lambda: [place(g, b.start + a * cell, b.start + e * cell - 0.001, p, vel=90, tags=[])  # noqa: E731
                     for a, e, p in spans]
    raw = {"notes": [{"t0": n.raw_sec, "t1": n.sec_end, "pitch": n.pitch, "octave_reasons": []} for n in notes()]}
    det = {"attacks": [{"t": t, "pitch": None} for t, _ in BASS.cells_of(g)],
           "octave": [{"lower": True, "lean": False, "third": False},
                      {"lower": False, "lean": False, "lean_late": False, "third": True},   # next to a lowered F#2
                      {"lower": False, "lean": False, "third": True}],
           "octave_reasons_interp": [[]] * 3}
    out, info = BASS.apply_detectors(g, notes(), raw, det, [0.2, None, None, None], ("bass-octave",))
    out = sorted(out, key=lambda n: n.tick)
    assert [n.pitch for n in out] == [30, 42, 43]
    assert "OCTAVE_LOWERED" in out[0].tags and "THIRD_HARMONIC_SUSPECT" not in out[0].tags
    assert all("THIRD_HARMONIC_SUSPECT" in n.tags and "OCTAVE_LOWERED" not in n.tags for n in out[1:])
    assert all("OCTAVE_AMBIGUOUS" in n.tags for n in out)
    x = info["bass-octave"]
    assert (x["lowered"], x["listed_19"], x["would_list_19"]) == (1, 2, 2) and "lowered_19" not in x
    assert x["listed_19_at"] == [
        {"pos": out[1].pos, "bar": 1, "beat": 1.5, "sec": round(out[1].sec, 2), "pitch": "F#2", "if_lower": "B0"},
        {"pos": out[2].pos, "bar": 1, "beat": 2, "sec": round(out[2].sec, 2), "pitch": "G2", "if_lower": "C1"}]
    lines = DET.report_lines(None, info)[0]
    assert lines[-2] == "bass-octave: 한 옥타브 내린 음 1"
    assert "2개는 그대로 두었습니다" in lines[-1] and "1마디 1.5박(0:00) F#2→B0, 1마디 2박(0:00) G2→C1" in lines[-1]
    _, info = BASS.apply_detectors(g, notes(), raw, det, [0.9, None, None, None], ("bass-octave",))
    assert info["bass-octave"]["would_list_19"] == 0                    # a well tracked bar is left alone
    off, info = BASS.apply_detectors(g, notes(), raw, det, [0.2, None, None, None], ())
    assert [n.pitch for n in off] == [42, 42, 43] and info["bass-octave"]["would_list_19"] == 2
    assert info["bass-octave"]["listed_19"] == 0 and info["bass-octave"]["listed_19_at"] == []
    assert not any("THIRD_HARMONIC_SUSPECT" in n.tags for n in off)



@pytest.fixture
def sibling_mabiear(monkeypatch):
    """The real mabi-ear of this tree (../analysis), imported for one test and taken out of sys.modules after it."""
    import sys
    from pathlib import Path
    sib = Path(__file__).resolve().parents[2] / "analysis"
    if not (sib / "mabiear" / "detect.py").exists():
        pytest.skip("not inside a punchstrip tree")
    pytest.importorskip("librosa")
    before = {k: v for k, v in sys.modules.items() if k == "mabiear" or k.startswith("mabiear.")}
    for k in before:
        del sys.modules[k]
    monkeypatch.syspath_prepend(str(sib))
    from mabiear import detect, stems
    yield detect, stems
    for k in [k for k in sys.modules if k == "mabiear" or k.startswith("mabiear.")]:
        del sys.modules[k]
    sys.modules.update(before)


def test_bass_octave_never_moves_a_true_upper_voice_over_a_quiet_b0(sibling_mabiear, tmp_path):
    """Rule 3 lists and does not move: no test found separates a true high note over a quiet bass note a twelfth below
    from a note read on that bass note's third partial. The counter-example: a real upper voice at F#2 with weak
    harmonics (1, .03, .015) over a quiet B0 (gain .2, strong 3rd partial, 14 cents flat), 720 ms, on a 40-240 Hz noise
    pedestal (the bar poorly voiced, 0.32). Through the draft's own chain (pYIN, build, stage spans, the stage's tests,
    apply_detectors) every note pYIN writes there is listed or left alone, never moved."""
    import copy

    import numpy as np
    import soundfile as sf
    from scipy import signal as sg

    detect, stems = sibling_mabiear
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
    path = tmp_path / "upper.wav"
    sf.write(path, y.astype(np.float32), sr, subtype="FLOAT")
    raw = stems.bass_notes_sec(path)
    bs = detect.bass_signal(path)
    from punchstrip_draft import grid as G
    g = G.Grid([G.Bar(1, 0.0, 2.0, 16, 120, "4/4", 0)], G.auto_meter(.5, False, 4), 120, 120, [])
    assert raw["notes"] and {r["pitch"] for r in raw["notes"]} == {42}
    for sub in [raw["notes"]] + [[r] for r in raw["notes"]]:   # as pYIN wrote it, and each raw note on its own
        raw1 = {**raw, "notes": sub}
        notes, _ = BASS.build(g, raw1)
        spans = BASS.stage_spans(sub)
        det = {"octave": detect.octave_tests(bs, [(a, p, e) for a, e, p in spans]),
               "attacks": detect.attack_cells(bs, BASS.cells_of(g))}
        out, info = BASS.apply_detectors(g, copy.deepcopy(notes), raw1, det, [0.32], ("bass", "bass-octave"))
        mine = [n for n in out if "ATTACK_ADDED" not in n.tags]
        assert [n.pitch for n in mine] == [42] * len(notes), (sub, [(n.pitch, n.tags) for n in out])
        assert "OCTAVE_LOWERED" not in {x for n in mine for x in n.tags}
        assert info["bass-octave"]["lowered"] == 0 and not [n for n in out if n.pitch < 35]

def test_bass_octave_uses_no_test_whose_window_runs_past_the_note():
    """A stage row's result is used only when its window (win_end for lower / lean / third, late_end for lean_late)
    ends before the note's next onset. Else a note that monophonic trims at the next raw note (an onset walked back),
    or that an added attack cuts, follows a lowered neighbour on a later window taken inside the next note, and a short
    note is read on the next one. The stage itself gets each raw note cut at the next raw onset."""
    g = _grid(n_bars=4)
    b = g.bars[0]
    cell = (b.end - b.start) / b.cells                              # 0.125 s
    t = b.start
    # a lowered D2 (written 38), then a raw D2 of 0.5 s whose next raw note (D1) begins 0.125 s later
    raws = [{"t0": t, "t1": t + 0.24, "pitch": 38, "octave_reasons": []},
            {"t0": t + 2 * cell, "t1": t + 2 * cell + 0.5, "pitch": 38, "octave_reasons": []},
            {"t0": t + 3 * cell, "t1": t + 3 * cell + 0.4, "pitch": 26, "octave_reasons": []}]
    late = {"lower": False, "lean": False, "lean_late": True, "late_end": t + 2 * cell + 0.188}
    rows = [{"lower": True, "lean": False, "win_end": t + 0.128}, late, {"lower": False, "lean": False}]
    det = {"attacks": [{"t": x, "pitch": None} for x, _ in BASS.cells_of(g)], "octave": rows,
           "octave_reasons_interp": [[]] * 3}
    voiced = [0.2, None, None, None]
    notes, _ = BASS.build(g, {"notes": [dict(r) for r in raws]}, mode="none")
    out, info = BASS.apply_detectors(g, notes, {"notes": raws}, det, voiced, ("bass-octave",))
    assert [n.pitch for n in sorted(out, key=lambda n: n.tick)] == [26, 38, 26]     # the trimmed D2 stays
    assert info["bass-octave"]["would_follow_late"] == 0
    assert BASS.stage_spans(raws)[1] == [raws[1]["t0"], raws[2]["t0"], 38]          # cut at the next raw onset
    # the same note with the later window inside it follows (the class still works)
    raws2 = [dict(r) for r in raws]
    raws2[2] = dict(raws[2], t0=t + 4 * cell)
    notes, _ = BASS.build(g, {"notes": [dict(r) for r in raws2]}, mode="none")
    out, info = BASS.apply_detectors(g, notes, {"notes": raws2}, det, voiced, ("bass-octave",))
    assert [n.pitch for n in sorted(out, key=lambda n: n.tick)] == [26, 26, 26]
    assert info["bass-octave"]["followed_late"] == 1
    # an attack the bass detector adds 125 ms into a note cuts it: its own onset test (to 128 ms) is not used
    att = [{"t": x, "pitch": None} for x, _ in BASS.cells_of(g)]
    att[2] = {"t": BASS.cells_of(g)[2][0], "pitch": 26}
    one = [{"t0": t + cell, "t1": t + 0.4, "pitch": 38, "octave_reasons": []}]
    g8 = _grid(n_bars=4)
    det1 = {"attacks": att, "octave": [{"lower": True, "lean": False, "win_end": t + cell + 0.128}],
            "octave_reasons_interp": [[]]}
    notes, _ = BASS.build(g8, {"notes": [dict(r) for r in one]}, mode="none")
    for on, want in ((("bass", "bass-octave"), 38), (("bass-octave",), 26)):
        out, _ = BASS.apply_detectors(g8, [dataclasses.replace(n) for n in notes], {"notes": one}, det1, voiced, on)
        first = min(out, key=lambda n: n.tick)
        assert first.pitch == want, on
    # a row from a stage that did not say where its window ended: the 128 ms onset window is assumed
    short = [{"t0": t, "t1": t + 0.09, "pitch": 42, "octave_reasons": []},
             {"t0": t + 0.09, "t1": t + 0.5, "pitch": 30, "octave_reasons": []}]
    det2 = {"attacks": [], "octave": [{"lower": False, "lean": False, "third": True}, {}],
            "octave_reasons_interp": [[], []]}
    notes, _ = BASS.build(g, {"notes": [dict(r) for r in short]}, mode="none")
    out, info = BASS.apply_detectors(g, notes, {"notes": short}, det2, voiced, ("bass-octave",))
    assert 42 in [n.pitch for n in out] and info["bass-octave"]["would_list_19"] == 0



def test_bass_octave_same_pitch_split_inside_the_raw_note_does_not_cut_its_window():
    """Where pYIN finds one sound twice (a raw row of the same pitch beginning 23 ms into the first, while the first
    still tracks that pitch), the second onset does not end the first note's test window: cut there, the note gets no
    test and stays an octave high between lowered notes. A raw onset of another pitch, or past the raw note's end, does
    end it, and so does an attack the bass detector adds."""
    g = _grid(n_bars=4)
    b = g.bars[0]
    cell = (b.end - b.start) / b.cells                              # 0.125 s
    t = b.start + cell
    raws = [{"t0": t, "t1": t + 0.105, "pitch": 40, "octave_reasons": []},
            {"t0": t + 0.023, "t1": t + 0.19, "pitch": 40, "octave_reasons": []},
            {"t0": t + 0.40, "t1": t + 0.55, "pitch": 40, "octave_reasons": []}]
    assert BASS.stage_spans(raws)[0] == [t, t + 0.105, 40]          # the window runs to the row's end
    other = [dict(raws[0]), dict(raws[1], pitch=28), dict(raws[2])]
    assert BASS.stage_spans(other)[0] == [t, t + 0.023, 40]         # another pitch inside: cut there
    later = [dict(raws[0]), dict(raws[1], t0=t + 0.11), dict(raws[2])]
    assert BASS.stage_spans(later)[0] == [t, t + 0.105, 40]         # past the end: the row's end

    def notes_of(rs):                                               # one draft note per raw row, as build splits
        return [dataclasses.replace(place(g, t + i * cell, t + (i + 1) * cell, r["pitch"]), raw_sec=r["t0"])
                for i, r in enumerate(rs)]
    rows = [{"lower": True, "lean": False, "win_end": t + 0.105}, {"lower": True, "lean": False, "win_end": t + 0.15},
            {"lower": False, "lean": False, "win_end": t + 0.528}]
    det = {"attacks": [{"t": x, "pitch": None} for x, _ in BASS.cells_of(g)], "octave": rows,
           "octave_reasons_interp": [[]] * 3}
    voiced = [0.2, None, None, None]
    out, info = BASS.apply_detectors(g, notes_of(raws), {"notes": raws}, det, voiced, ("bass-octave",))
    assert [n.pitch for n in sorted(out, key=lambda n: n.tick)] == [28, 28, 40]
    rows2 = [dict(rows[0]), dict(rows[1]), dict(rows[2])]
    out, _ = BASS.apply_detectors(g, notes_of(other), {"notes": other}, dict(det, octave=rows2), voiced,
                                  ("bass-octave",))
    assert sorted(out, key=lambda n: n.tick)[0].pitch == 40         # another pitch inside its window: not used
    att = [{"t": x, "pitch": None} for x, _ in BASS.cells_of(g)]
    att[2] = {"t": BASS.cells_of(g)[2][0], "pitch": 28}            # an attack added 0.125 s in ... past win_end
    out, _ = BASS.apply_detectors(g, notes_of(raws), {"notes": raws}, dict(det, attacks=att), voiced,
                                  ("bass", "bass-octave"))
    assert sorted(out, key=lambda n: n.tick)[0].pitch == 28


def test_bass_octave_counts_nothing_lowered_when_off():
    """With bass-octave off, followed_late (notes lowered by following on the later window) is 0 like lowered;
    would_follow_late says how many would follow."""
    g = _grid(n_bars=4)
    b = g.bars[0]
    cell = (b.end - b.start) / b.cells
    spans = [(0, 2, 38), (3, 5, 38)]
    notes = lambda: [place(g, b.start + a * cell, b.start + e * cell - 0.001, p, vel=90, tags=[])  # noqa: E731
                     for a, e, p in spans]
    raw = {"notes": [{"t0": n.raw_sec, "t1": n.sec_end, "pitch": n.pitch, "octave_reasons": []} for n in notes()]}
    det = {"attacks": [], "octave": [{"lower": True}, {"lower": False, "lean": False, "lean_late": True}],
           "octave_reasons_interp": [[], []]}
    for on in ((), ("bass",)):
        _, info = BASS.apply_detectors(g, notes(), raw, det, [0.2, None, None, None], on)
        x = info["bass-octave"]
        assert (x["ran"], x["lowered"], x["followed_late"]) == (False, 0, 0), (on, x)
        assert (x["would_lower"], x["would_follow_late"]) == (2, 1)
    _, info = BASS.apply_detectors(g, notes(), raw, det, [0.2, None, None, None], ("bass-octave",))
    assert info["bass-octave"]["followed_late"] == info["bass-octave"]["would_follow_late"] == 1


def test_bass_octave_reads_the_row_of_the_note_build_kept():
    """Of two raw rows with the same onset and pitch, build keeps the longer note (monophonic keep="longer"). The
    lookup takes the row of the note build kept, in either order of the rows: the kept 0.35 s note must not read the
    test of the discarded 0.08 s row (or its interpolated reasons)."""
    g = _grid(n_bars=4)
    b = g.bars[0]
    cell = (b.end - b.start) / b.cells
    t = b.start + 4 * cell
    first = {"t0": b.start, "t1": b.start + 0.3, "pitch": 38, "octave_reasons": []}
    short = {"t0": t, "t1": t + 0.08, "pitch": 38, "octave_reasons": []}
    long_ = {"t0": t, "t1": t + 0.35, "pitch": 38, "octave_reasons": []}
    rows = {id(short): {"lower": False, "lean": False, "lean_late": False},
            id(long_): {"lower": False, "lean": False, "lean_late": True, "late_end": t + 0.188}}
    for order in ((first, short, long_), (first, long_, short)):
        raws = list(order)
        det = {"attacks": [], "octave": [{"lower": True, "win_end": b.start + 0.128}] + [rows[id(r)] for r in raws[1:]],
               "octave_reasons_interp": [[]] * 3}
        notes, _ = BASS.build(g, {"notes": [dict(r) for r in raws]}, mode="none")
        assert len(notes) == 2 and notes[1].sec_end - notes[1].sec > 0.3          # build kept the long one
        out, _ = BASS.apply_detectors(g, notes, {"notes": raws}, det, [0.2, None, None, None], ("bass-octave",))
        assert [n.pitch for n in sorted(out, key=lambda n: n.tick)] == [26, 26], [r["t1"] for r in raws]


def _drum_keys(out):
    m = mido.MidiFile(str(out / "roles.mid"))
    t = next(t for t in m.tracks if any(x.type == "track_name" and x.name == "drums" for x in t))
    return [x.note for x in t if x.type == "note_on" and x.velocity > 0]


def _tracks(out):
    m = mido.MidiFile(str(out / "roles.mid"))
    return {next(x.name for x in t if x.type == "track_name"): [(x.type, x.note, x.velocity, x.time) for x in t
                                                                 if x.type in ("note_on", "note_off")]
            for t in m.tracks if any(x.type == "track_name" for x in t)}


def test_bass_with_no_tracked_notes(mocked, tmp_path, monkeypatch):
    inner = PL.run_ear

    def ear(paths, croot, d, job):
        r = inner(paths, croot, d, job)
        if job["task"] == "bass_raw":
            r["notes"] = []
            r["frames"]["voiced"] = [0] * len(r["frames"]["voiced"])
        if job["task"] == "bass_detect":
            assert job["notes"] == []
            for a in r["attacks"]:
                if 2 <= a["t"] < 4:
                    a["pitch"] = 29
        return r

    monkeypatch.setattr(PL, "run_ear", ear)
    mix, paths = _write_mix(tmp_path / "song.wav"), _paths(tmp_path)
    off = PL.run(mix, tmp_path / "off", paths, PL.Options(quiet=True, try_detectors=()))
    assert DET.SIGN_KO["bass"] in off["try"]["suggestions_ko"]
    assert off["try"]["lines_ko"] == [] and off["roles"]["bass"]["notes"] == 0
    out = tmp_path / "on"
    PL.run(mix, out, paths, PL.Options(quiet=True))
    report = json.loads((out / "draft_report.json").read_text(encoding="utf-8"))
    info = report["roles"]["bass"]
    n = sum(k == "note_on" and v > 0 for k, _, v, _ in _tracks(out)["bass"])
    assert n == info["detectors"]["bass"]["added"] > 0
    assert n == info["notes"] == info["low_notes"]
    assert report["try"]["default_on"] == report["try"]["on"] == list(DET.NAMES)
    assert info["detectors"]["bass"]["ran"]
    line, = [x for x in report["try"]["lines_ko"] if x.startswith("bass: ")]
    assert line == f"bass: 더한 음 {n}개"
    md = (out / "draft_report.md").read_text(encoding="utf-8")
    assert f"- bass: {n}음" in md and line in md and "--try" not in md
    assert md.count("- 켠 검출기 (처음부터 켜짐, 끄려면 --no-try 이름): ") == 1


def test_silent_bass_explains_skip(mocked, tmp_path, monkeypatch):
    inner, features = PL.run_ear, PL.FE.stem_feats

    def ear(paths, croot, d, job):
        r = inner(paths, croot, d, job)
        if job["task"] == "bass_raw":
            r["notes"] = []
        return r

    def silent(stems, mix):
        return features({**stems, "bass": stems["other"]}, mix)  # silent fixture stem

    monkeypatch.setattr(PL, "run_ear", ear)
    monkeypatch.setattr(PL.FE, "stem_feats", silent)
    r = PL.run(_write_mix(tmp_path / "song.wav"), tmp_path / "out", _paths(tmp_path),
               PL.Options(quiet=True))
    assert "bass_detect" not in mocked["ear"]
    assert any("무음" in x for x in r["try"]["lines_ko"])


@pytest.mark.parametrize("failed", ["bass_raw", "bass_detect"])
def test_detector_worker_failures_reach_report(mocked, tmp_path, monkeypatch, failed):
    inner = PL.run_ear

    def ear(paths, croot, d, job):
        if job["task"] in (failed, "drums"):
            raise PL.WorkerError(f"{job['task']} 실패(MabiEarTooOld)")
        return inner(paths, croot, d, job)

    monkeypatch.setattr(PL, "run_ear", ear)
    out = tmp_path / "out"
    r = PL.run(_write_mix(tmp_path / "song.wav"), out, _paths(tmp_path),
               PL.Options(quiet=True, try_detectors=DET.NAMES))
    lines = r["try"]["lines_ko"]
    assert any("bass-octave" in x and failed in x for x in lines)
    assert any("hats" in x and "drums 실패" in x for x in lines)
    md = (out / "draft_report.md").read_text(encoding="utf-8")
    assert all(x in md for x in lines) and "바뀐 것 없음" not in md and "좁은" not in md


def test_missing_stereo_is_distinct_from_narrow():
    for kind, reason in [(None, "스테레오 정보"), ("narrow", "좌우 폭이 아주 좁은")]:
        hits, info = DET.apply_drums(HITS, WOULD, ("crash",), {"kind": kind})
        assert hits == HITS
        lines, _ = DET.report_lines(info, None)
        assert reason in lines[0]
        assert ("좁은" in lines[0]) == (kind == "narrow")
    _, info = DET.apply_drums(HITS, [], ("hats",), ST)
    assert "타격별 검출 결과" in DET.report_lines(info, None)[0][0]


@pytest.mark.parametrize("kind", ["mono", "narrow"])
def test_default_run_on_a_mono_drum_stem_says_so_once(mocked, tmp_path, monkeypatch, kind):
    """The default run (all detectors on) on a recording whose drum stem has no usable stereo (a one-channel recording
    measured -39.9 dB: narrow): the drum MIDI is the one of an all-off run, and the report says once, calmly, that
    hats and crash left the drums as they were."""
    inner = PL.run_ear

    def ear(paths, croot, d, job):
        r = inner(paths, croot, d, job)
        if job["task"] == "drums":
            r = {**r, "would": [None] * len(r["hits"]),
                 "stereo": {"kind": kind, "width_db": None if kind == "mono" else -39.9}}
        return r

    monkeypatch.setattr(PL, "run_ear", ear)
    mix = _write_mix(tmp_path / "song.wav")
    r = PL.run(mix, tmp_path / "on", _paths(tmp_path), PL.Options(quiet=True))
    PL.run(mix, tmp_path / "off", _paths(tmp_path), PL.Options(quiet=True, try_detectors=()))
    assert r["try"]["on"] == list(DET.NAMES)
    assert _tracks(tmp_path / "on")["drums"] == _tracks(tmp_path / "off")["drums"]
    note = f"hats, crash: {DET.DRUM_SKIP_KO[kind]}"
    assert note in r["try"]["lines_ko"] and r["try"]["suggestions_ko"] == []
    md = (tmp_path / "on" / "draft_report.md").read_text(encoding="utf-8")
    assert md.count("모노") == 1 and md.count(note) == 1 and "건너뛰" not in md


def test_bass_totals_follow_manifest_edits(mocked, tmp_path):
    out = tmp_path / "out"
    manifest = {"bass": {"octave": [{"bars": [2, 3], "shift": -12}], "drop": [{"pos": "2:1:0"}]}}
    r = PL.run(_write_mix(tmp_path / "song.wav"), out, _paths(tmp_path), PL.Options(quiet=True, manifest=manifest))
    pitches = [p for k, p, v, _ in _tracks(out)["bass"] if k == "note_on" and v > 0]
    assert r["roles"]["bass"]["notes"] == len(pitches)
    assert r["roles"]["bass"]["low_notes"] == sum(p <= BASS.LOW_NOTE for p in pitches) > 0


def test_run_all_off_identical_and_suggests(mocked, tmp_path, monkeypatch):
    inner = PL.run_ear

    def ear(paths, croot, d, job):
        r = inner(paths, croot, d, job)
        if job["task"] == "drums":            # mabi-ear's verdict: every closed hat is really an open hat
            r = {**r, "would": [{"hats": "open_hat"} if h[1] == "closed_hat" else None for h in r["hits"]],
                 "stereo": {"kind": "stereo", "width_db": -4.0}}
        return r
    mix = _write_mix(tmp_path / "song.wav")
    off = PL.Options(quiet=True, try_detectors=())
    PL.run(mix, tmp_path / "plain", _paths(tmp_path / "p"), off)  # mabi-ear without verdicts
    monkeypatch.setattr(PL, "run_ear", ear)
    PL.run(mix, tmp_path / "off", _paths(tmp_path), off)
    PL.run(mix, tmp_path / "on", _paths(tmp_path), PL.Options(quiet=True, try_detectors=("hats",)))
    assert _tracks(tmp_path / "off") == _tracks(tmp_path / "plain")               # off: the same MIDI
    assert 46 not in _drum_keys(tmp_path / "off") and 46 in _drum_keys(tmp_path / "on")
    J = json.loads((tmp_path / "off" / "draft_report.json").read_text(encoding="utf-8"))
    assert J["try"]["on"] == [] and J["try"]["suggestions_ko"] == [DET.SIGN_KO["hats"]]
    md = (tmp_path / "off" / "draft_report.md").read_text(encoding="utf-8")
    summary, body = md.split("\n## ", 1)
    assert "- 제안: " + DET.SIGN_KO["hats"] in summary
    assert "- 제안: " not in body and "- 켠 검출기:" not in summary
    J = json.loads((tmp_path / "on" / "draft_report.json").read_text(encoding="utf-8"))
    assert J["roles"]["drums"]["detectors"]["hats"]["ran"] and J["try"]["on"] == ["hats"]
    assert "켠 검출기 (처음부터 켜짐, 끄려면 --no-try 이름): hats:" in (tmp_path / "on" / "draft_report.md").read_text(
        encoding="utf-8")
    on_t, off_t = _tracks(tmp_path / "on"), _tracks(tmp_path / "off")
    assert {k: v for k, v in on_t.items() if k != "drums"} == {k: v for k, v in off_t.items() if k != "drums"}

def _beside(g, spans, tests, on=("bass-octave",), voiced=0.2, attacks=(), bar=1):
    """spans: [(first cell, end cell, pitch)] in `bar` -> (notes by tick, bass-octave info, report lines)."""
    b = g.bars[bar - 1]
    cell = (b.end - b.start) / b.cells
    notes = [place(g, b.start + a * cell, b.start + e * cell - 0.001, p, vel=90, tags=[]) for a, e, p in spans]
    raw = {"notes": [{"t0": n.raw_sec, "t1": n.sec_end, "pitch": n.pitch, "octave_reasons": []} for n in notes]}
    det = {"attacks": [{"t": t, "pitch": 26 if i in attacks else None} for i, (t, _) in enumerate(BASS.cells_of(g))],
           "octave": [dict({"lower": False, "lean": False, "third": False, "both": False}, **t) for t in tests],
           "octave_reasons_interp": [[]] * len(tests)}
    out, info = BASS.apply_detectors(g, notes, raw, det, voiced if isinstance(voiced, list) else [voiced] * 4, on)
    return sorted(out, key=lambda n: n.tick), info["bass-octave"], DET.report_lines(None, info)[0]


def test_bass_note_left_high_beside_a_lowered_one_is_listed_not_moved():
    """A note the detector left an octave above the lowered note of the same pitch right before it can sound better an
    octave lower, but a true high note gives the same evidence. Such a note stays as written, tagged and counted, and
    the report names its bar, beat and the pitch an octave lower."""
    g = _grid(n_bars=4)
    low, both = {"lower": True}, {"both": True}
    spans = [(0, 2, 42), (2, 4, 42), (6, 8, 40), (9, 11, 40)]
    out, x, lines = _beside(g, spans, [low, both, low, both])
    assert [n.pitch for n in out] == [30, 42, 28, 40]
    assert ["OCTAVE_HIGH_SUSPECT" in n.tags for n in out] == [False, True, False, True]
    assert all(n.tags.count("OCTAVE_AMBIGUOUS") == 1 for n in out)
    assert (x["lowered"], x["listed_12"], x["would_list_12"], x["listed_19"]) == (2, 2, 2, 0)
    assert x["listed_12_at"] == [
        {"pos": out[1].pos, "bar": 1, "beat": 1.5, "sec": round(out[1].sec, 2), "pitch": "F#2", "if_lower": "F#1"},
        {"pos": out[3].pos, "bar": 1, "beat": 3.25, "sec": round(out[3].sec, 2), "pitch": "E2", "if_lower": "E1"}]
    assert lines[-2] == "bass-octave: 한 옥타브 내린 음 2"
    assert "2개는 그대로 두었습니다" in lines[-1] and lines[-1].endswith("1마디 1.5박(0:00) F#2→F#1, 1마디 3.25박(0:00) E2→E1")
    # switched off: nothing written, only the count
    out, x, lines = _beside(g, spans, [low, both, low, both], on=())
    assert [n.pitch for n in out] == [42, 42, 40, 40] and not any(n.tags for n in out) and lines == []
    assert (x["listed_12"], x["would_list_12"], x["listed_12_at"]) == (0, 2, [])


def test_bass_note_beside_a_lowered_one_only_under_every_condition():
    """Each condition of the list alone: remove it and the note is not listed. A listed note does not start a chain."""
    g = _grid(n_bars=4)
    low, both = {"lower": True}, {"both": True}
    names = lambda spans, tests, **kw: [a["pitch"] for a in _beside(g, spans, tests, **kw)[1]["listed_12_at"]]  # noqa: E731
    pair = [(0, 2, 42), (2, 4, 42)]
    assert names(pair, [low, both]) == ["F#2"]
    assert names(pair, [low, {}]) == []                                         # twice the period does not repeat
    assert names(pair, [both, both]) == []                                      # nothing was lowered
    assert names([(0, 2, 40), (2, 4, 42)], [low, both]) == []                   # another pitch
    assert names([(0, 2, 42), (3, 5, 42)], [low, both]) == ["F#2"]              # a rest of one cell
    assert names([(0, 2, 42), (4, 6, 42)], [low, both]) == []                   # a rest of two
    assert names(pair, [low, both], voiced=0.5) == []                           # a well tracked bar
    over = [(14, 16, 42), (16, 18, 42)]                                         # the note starts the next bar
    assert names(over, [low, both]) == ["F#2"] and names(over, [low, both], voiced=[0.2, 0.9, None, None]) == []
    assert names([(0, 2, 48), (2, 4, 48)], [low, both]) == []                   # above the range
    assert names([(0, 2, 42), (2, 4, 42), (4, 6, 42)], [low, both, both]) == ["F#2"]      # no chain
    assert names(pair, [low, {"third": True}]) == []                            # the other list has it
    after = g.bars[0].start + 4 * (g.bars[0].end - g.bars[0].start) / g.bars[0].cells      # where the next note starts
    for end, want in ((after, ["F#2"]), (after + 0.01, [])):                    # a test that ran on read the next note
        assert names([*pair, (4, 6, 45)], [low, {"both": True, "win_end": end}, {}]) == want
    assert names([(0, 2, 42), (3, 5, 42)], [low, both], on=("bass", "bass-octave"), attacks=(2,)) == []  # an added attack between


def test_bass_beside_a_lowered_note_is_one_rule_in_both_packages(sibling_mabiear):
    import random
    detect, _ = sibling_mabiear
    rnd = random.Random(4)
    seen = set()
    for _ in range(300):
        t, line = 0, []
        for _ in range(8):
            t += rnd.choice((0, 0, 24, 30, 48))
            line.append((t, t + 24, rnd.choice((40, 42, None))))
            t += 24
        args = (line, [rnd.random() < .5 for _ in line], [rnd.random() < .7 for _ in line], [rnd.choice((24, 30))] * 8)
        got = BASS.beside_lowered(*args)
        assert got == detect.beside_lowered(*args)
        seen |= set(got)
    assert seen == {True, False}


def test_true_high_bass_note_beside_a_lowered_one_is_not_moved(sibling_mabiear, tmp_path):
    """The counter-example that keeps this a list: a true high note that dies away, right after a note sounding an octave
    under its written pitch, through the stage's own tests. It is named in the report and stays as written."""
    import numpy as np
    import soundfile as sf
    detect, _ = sibling_mabiear
    g = _grid(n_bars=4)
    b, sr = g.bars[1], 22050                                             # bar 1 starts before the audio does
    cell = (b.end - b.start) / b.cells
    hz = lambda p: 440 * 2 ** ((p - 69) / 12)                            # noqa: E731
    y = np.zeros(int(6 * sr))
    for start, sound in ((0, lambda t: sum(a * np.sin(2 * np.pi * (k + 1) * hz(30) * t) for k, a in enumerate((1, .5, .25)))),
                         (2, lambda t: np.exp(-10 * t) * np.sin(2 * np.pi * hz(42) * t))):
        t = np.arange(int(2 * cell * sr)) / sr
        a = int((b.start + start * cell) * sr)
        y[a:a + len(t)] = .4 * sound(t) * np.clip(np.minimum(t, t[-1] - t) / .005, 0, 1)
    sf.write(tmp_path / "s.wav", y.astype(np.float32), sr, subtype="FLOAT")
    rows = detect.octave_tests(detect.bass_signal(tmp_path / "s.wav"),
                               [(b.start + k * cell, 42, b.start + (k + 2) * cell) for k in (0, 2)])
    out, x, lines = _beside(g, [(0, 2, 42), (2, 4, 42)], rows, bar=2)
    assert [n.pitch for n in out] == [30, 42] and x["listed_12"] == 1 and lines[-1].endswith(": 2마디 1.5박(0:00) F#2→F#1")


# ---------------------------------------------------------------- bars the hats rules emptied (named, never filled)

DROP = {"hats": "drop", "hats_off_eighth": "drop", "hats_on_eighth": None}       # weak on the ring: goes off the eighths only
# the wording covers a bar where one hat became a crash: "removed, and then none is left", not "all were removed"
RING_LINE = ("hats: 심벌의 여운으로 읽은 하이햇을 빼고 나니 하이햇이 남지 않은 마디가 {n}곳 있습니다. 원곡의 그 마디를 들어 보고, "
             "하이햇이 이어지면 들리는 대로 직접 넣어 주세요: ")


def _meters(*sixteenths):
    """A grid of bars of that many 16ths, 0.125 s each, from 1 s on."""
    from punchstrip_draft import grid as G
    bars, t, tick = [], 1.0, 0
    for i, n in enumerate(sixteenths):
        bars.append(G.Bar(i + 1, t, t + n * 0.125, n, 120, G.ts_of_cells(n, 120), tick))
        t, tick = bars[-1].end, tick + bars[-1].ticks
    return G.Grid(bars, G.auto_meter(.5, False, 4), 120, 120, [])


def _bar_hits(g, bar, cells, cls="closed_hat", verdict=DROP, late=0.01):
    """[(hit, verdict)] of `cls` on the 16ths `cells` of the bar numbered `bar`, a little late as detected hits are."""
    return [([g.cell_time(bar - 1, c) + late, cls, 0.9], verdict) for c in cells]


def _emptied(g, rows, on=("hats", "crash"), stereo=ST):
    """(hits left, the list in the report's info without the times, the report lines about it). The time of a bar is
    where it starts, checked here for every caller."""
    hits, would = [h for h, _ in rows], [w for _, w in rows]
    out, info = DET.apply_drums(hits, would, on, stereo, g)
    bars = info["hats"]["emptied_bars"]
    starts = {b.n: round(b.start, 2) for b in g.bars} if g else {}
    assert [b["sec"] for b in bars] == [starts[b["bar"]] for b in bars]
    return (out, [{k: v for k, v in b.items() if k != "sec"} for b in bars],
            [x for x in DET.report_lines(info, None)[0] if "들어 보고" in x])


def test_a_bar_that_loses_all_its_hats_is_named_not_filled():
    """Closed hats on every off-eighth 16th of a bar, each on a kick, are all read as a cymbal's ring, although hats
    can run on in such a bar. The removals stay, and the report names the bar, so a person listens there. It does not
    say which hats or where: the right ones need not be the removed ones."""
    g = _meters(8, 8, 8)
    rows = (_bar_hits(g, 1, range(8), verdict=None) + _bar_hits(g, 2, (1, 3, 5, 7))
            + _bar_hits(g, 2, (1, 3, 5, 7), "kick", None) + _bar_hits(g, 2, (2, 6), "snare", None)
            + _bar_hits(g, 3, (0, 2, 4, 6), verdict=None))
    out, bars, lines = _emptied(g, rows)
    assert bars == [{"bar": 2, "removed": 4}]
    assert lines == [RING_LINE.format(n=1) + "2마디(0:02)"]
    assert out == [h for h, w in rows if w is None]                          # nothing is put back
    for word in ("박", "닫힌", "오픈", "4개"):
        assert word not in lines[0]


@pytest.mark.parametrize("extra,cls,verdict", [
    ((2,), "closed_hat", DROP),                     # on an eighth the same weak hit stays a closed hat
    ((2,), "closed_hat", {"hats": "open_hat", "hats_on_eighth": "open_hat"}),
    ((4,), "open_hat", None),
    ((3,), "closed_hat", None),                     # a second hit on a removed one's own 16th
])
def test_a_bar_with_one_hat_left_is_not_named(extra, cls, verdict):
    g = _meters(8, 8)
    rows = _bar_hits(g, 1, (1, 3, 5, 7)) + _bar_hits(g, 1, extra, cls, verdict, late=0.02)
    out, bars, lines = _emptied(g, rows)
    assert len(out) == 1 and out[0][1] in ("closed_hat", "open_hat") and bars == [] and lines == []


@pytest.mark.parametrize("sixteenths,cells,named", [
    (8, (3,), False), (8, (1, 7), False), (4, (1, 3), False), (16, (5, 7), False),       # under EMPTIED_MIN
    (8, (1, 3, 5), True), (8, (1, 5, 7), True), (6, (1, 3, 5), True), (10, (1, 3, 9), True),
    (16, (1, 3, 5), True), (16, (3, 9, 15), True), (16, range(1, 16, 2), True),
])
def test_three_hats_removed_name_a_bar_wherever_they_were(sixteenths, cells, named):
    """At least EMPTIED_MIN hats removed and none left, in a bar of any length: which of the off-eighth 16ths held them,
    and whether all did, does not matter. Fewer do not name a bar, even when they were all it had."""
    assert DET.EMPTIED_MIN == 3
    g = _meters(8, sixteenths, 8)
    _, bars, lines = _emptied(g, _bar_hits(g, 2, cells) + _bar_hits(g, 2, (0, 4), "kick", None))
    assert bars == ([{"bar": 2, "removed": len(cells)}] if named else [])
    assert lines == ([RING_LINE.format(n=1) + "2마디(0:02)"] if named else [])


def test_removed_hats_are_counted_bar_by_bar():
    """Removed hats of two bars do not add up, and a hat left in one bar does not speak for its neighbour."""
    g = _meters(8, 8, 8)
    assert _emptied(g, _bar_hits(g, 1, (5, 7)) + _bar_hits(g, 2, (1, 3)))[1] == []
    rows = _bar_hits(g, 1, (0,), verdict=None) + _bar_hits(g, 2, (1, 3, 5)) + _bar_hits(g, 3, (0, 1), verdict=None)
    assert _emptied(g, rows)[1] == [{"bar": 2, "removed": 3}]


def test_a_ride_left_is_not_a_hat_left():
    """A bar that lost its hats is named also when rides are left in it, one or on every beat: the hats rules never judge
    rides, one doubtful ride hit does not carry a bar, and the report only asks a person to listen."""
    g = _meters(8, 8)
    three = _bar_hits(g, 1, (1, 5, 7))
    for cells in ((4,), (0, 2, 4, 6)):
        out, bars, lines = _emptied(g, three + _bar_hits(g, 1, cells, "ride", None))
        assert [h[1] for h in out] == ["ride"] * len(cells)
        assert bars == [{"bar": 1, "removed": 3}] and lines == [RING_LINE.format(n=1) + "1마디(0:01)"]
    assert _emptied(g, three[1:] + _bar_hits(g, 1, (4,), "ride", None))[1] == []           # a ride is no removed hat either
    both = _bar_hits(g, 1, (0,), "ride", None) + _bar_hits(g, 1, (4,), verdict=None)
    assert _emptied(g, three + both)[1] == []                                              # a hat left beside the ride
    out, bars, _ = _emptied(g, three + _bar_hits(g, 1, (4,), "ride", {"crash": "crash", "crash_db": -2.0}))
    assert [h[1] for h in out] == ["crash"] and bars == [{"bar": 1, "removed": 3}]


def test_a_crash_is_not_a_hat_left():
    """A bar whose only remaining cymbal is a hat promoted to a crash IS named: one crash does not carry the ticking, so
    the bar still sounds emptied. A promoted hit is not a removed one either."""
    g = _meters(8, 8)
    crash = {"crash": "crash", "crash_db": -2.0}
    three = _bar_hits(g, 1, (1, 3, 5))
    out, bars, _ = _emptied(g, three + _bar_hits(g, 1, (6,), verdict=crash))
    assert [h[1] for h in out] == ["crash"] and bars == [{"bar": 1, "removed": 3}]
    out, bars, _ = _emptied(g, three[1:] + _bar_hits(g, 1, (1,), verdict=crash))
    assert [h[1] for h in out] == ["crash"] and bars == []                   # two removed, one promoted
    # with crash off the same hit stays a hat
    assert _emptied(g, three + _bar_hits(g, 1, (6,), verdict=crash), on=("hats",))[1] == []
    # a crash the default found, and one a later wash adds on a removed hat's tick, change nothing either
    assert _emptied(g, three + _bar_hits(g, 1, (0,), "crash", None))[1] == [{"bar": 1, "removed": 3}]
    wash = [([g.cell_time(0, 2) + 0.01, "snare", 0.9], {"crash_at": round(three[1][0][0], 3), "crash_db": -1.0})]
    out, bars, _ = _emptied(g, three + wash)
    assert [h[1] for h in out] == ["snare", "crash"] and bars == [{"bar": 1, "removed": 3}]


def test_emptied_bars_are_numbered_as_the_notes_are():
    """A hit a little before the barline is written on beat 1 of the next bar, so it counts there."""
    g = _meters(8, 8, 8)
    early = [([g.bars[2].start - 0.02, "closed_hat", 0.9], None)]
    rows = _bar_hits(g, 2, (1, 3, 5, 7))
    assert DR.build(g, [early[0][0]])[0].bar == 3
    assert _emptied(g, rows + early)[1] == [{"bar": 2, "removed": 4}]
    assert _emptied(g, _bar_hits(g, 3, (1, 3, 5, 7)) + early)[1] == []
    assert _emptied(g, _bar_hits(g, 2, (1, 3, 5, 7), late=-0.03))[1] == [{"bar": 2, "removed": 4}]
    gone = [(early[0][0], {"hats": "drop"})]                                 # a removed one too (verdict without slots)
    assert _emptied(g, _bar_hits(g, 3, (1, 3)) + gone)[1] == [{"bar": 3, "removed": 3}]
    assert _emptied(g, _bar_hits(g, 2, (1, 3)) + gone)[1] == []


def test_a_hit_past_the_end_of_the_last_bar_belongs_to_no_bar():
    """A hit that snaps to the end of the last bar is written after the grid: as a hat left it must not hide that the
    last bar was emptied, and as a removed hat it must not count there."""
    g = _meters(8, 8)
    end = g.bars[-1].end
    assert g.snap(end + 0.01) == (1, 8) and g.tick_of(end + 0.01) == g.bars[-1].tick + g.bars[-1].ticks
    three = _bar_hits(g, 2, (1, 3, 5))
    after = [([end + 0.01, "open_hat", 0.9], None)]
    assert _emptied(g, three + after)[1] == [{"bar": 2, "removed": 3}]
    assert _emptied(g, three + _bar_hits(g, 2, (7,), "open_hat", None))[1] == []      # inside the bar it is a hat left
    gone = [([end + 0.01, "closed_hat", 0.9], {"hats": "drop"})]
    assert _emptied(g, three[1:] + gone)[1] == []
    assert _emptied(g, three + gone)[1] == [{"bar": 2, "removed": 3}]


def test_no_emptied_bars_without_hats_grid_or_verdicts():
    g = _meters(8, 8)
    rows = _bar_hits(g, 1, (1, 3, 5, 7))
    hits, would = [h for h, _ in rows], [w for _, w in rows]
    assert _emptied(g, rows)[1]
    for on in ((), ("crash",)):
        out, info = DET.apply_drums(hits, would, on, ST, g)
        assert out == hits and info["hats"]["emptied_bars"] == []
        assert DET.report_lines(info, None)[1] == []                         # no suggestion of its own
        assert not any("마디" in x for x in DET.report_lines(info, None)[0])
    assert _emptied(None, rows)[1:] == ([], [])
    assert _emptied(g, rows, stereo={"kind": "mono"})[1:] == ([], [])
    assert _emptied(g, [(h, None) for h, _ in rows])[1:] == ([], [])
    _, info = DET.apply_drums(hits, would[:2], ("hats",), ST, g)             # verdicts that do not match the hits
    assert info["hats"]["emptied_bars"] == [] and info["skipped"] == "no_verdicts"


@pytest.mark.parametrize("n", [1, DET.LISTED_MAX, DET.LISTED_MAX + 1, DET.LISTED_MAX + 8])
def test_more_emptied_bars_than_the_line_names_are_counted(n):
    import re
    g = _meters(*[8] * (2 * n))
    want = list(range(2, 2 * n + 1, 2))
    _, bars, lines = _emptied(g, [r for b in reversed(want) for r in _bar_hits(g, b, (1, 3, 5, 7))])
    assert [b["bar"] for b in bars] == want                                  # all of them, in order
    line, = lines
    head, _, where = line.partition("주세요: ")
    assert head + "주세요: " == RING_LINE.format(n=n)
    named, _, more = where.partition(" 외 ")
    assert named.split(", ") == [f"{b}마디(0:{b:02d})" for b in want[:DET.LISTED_MAX]]     # one-second bars from 1 s on
    assert more == (f"{n - DET.LISTED_MAX}곳" if n > DET.LISTED_MAX else "")
    assert not re.search(r"[A-Za-z_]", line.partition(": ")[2])


def test_an_emptied_bar_reaches_the_report_files(mocked, tmp_path, monkeypatch):
    """The whole run: the bar is in draft_report.json and its line in draft_report.md; with hats off neither is."""
    from test_pipeline import Q as BEAT
    inner = PL.run_ear
    t0 = BEATS[8]

    def ear(paths, croot, d, job):
        r = inner(paths, croot, d, job)
        if job["task"] == "drums":
            hits = [h for h in r["hits"] if h[1] != "closed_hat" or not t0 <= h[0] < t0 + 4 * BEAT - 0.01]
            ring = [[t0 + k * BEAT / 4, "closed_hat", 0.7] for k in range(1, 16, 2)]
            r = {**r, "hits": hits + ring, "would": [None] * len(hits) + [dict(DROP) for _ in ring],
                 "stereo": {"kind": "stereo", "width_db": -4.0}}
        return r

    monkeypatch.setattr(PL, "run_ear", ear)
    mix = _write_mix(tmp_path / "song.wav")
    for name, on in (("on", DET.DEFAULT_ON), ("off", DET.select("", "hats"))):
        PL.run(mix, tmp_path / name, _paths(tmp_path), PL.Options(quiet=True, try_detectors=on))
        J = json.loads((tmp_path / name / "draft_report.json").read_text(encoding="utf-8"))
        md = (tmp_path / name / "draft_report.md").read_text(encoding="utf-8")
        got = J["roles"]["drums"]["detectors"]["hats"]["emptied_bars"]
        bar, = [b["n"] for b in J["grid"]["bars"] if abs(b["start"] - t0) < 0.05]
        start, = [round(b["start"], 2) for b in J["grid"]["bars"] if b["n"] == bar]
        line = RING_LINE.format(n=1) + f"{bar}마디(0:{int(start):02d})"
        assert got == ([{"bar": bar, "sec": start, "removed": 8}] if name == "on" else [])
        assert (line in md) == (line in J["try"]["lines_ko"]) == (name == "on")
