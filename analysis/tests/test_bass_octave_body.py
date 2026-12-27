"""The octave of a bass note from its partials over the note's body (detect.octave_tests: higher, low_body, and the lower
octave refuted), and what the stem tool does with it."""
import itertools

import numpy as np
import pytest

import synth
from mabiear import detect, stems

SR = 22050
FILES = itertools.count()
UP = range(28, 48)                   # written pitches that may move up
DOWN = range(35, 48)                 # written pitches that may move down
HIGH_OVER_REST = (.6, 1.0, 0, .5, 0, .3)      # at p: the note an octave higher over the rest of a low one's first partial
LOST_FIRST = (.02, 1.0, .1, .05)              # at p - 12: a low note whose first partial is nearly gone
NO_THIRD = (1.0, .6, 0, .4, .3, .2)           # a string plucked at a third of its length


def rows(tmp_path, parts, notes):
    """parts: [(start, signal)], notes: [(t0, pitch, t1)] over a faint noise, as a stem has. Each signal has a file name
    of its own: mabi-ear keeps read audio by name, size and time stamp, and two files written within one tick of the
    clock under one name are one file to it."""
    y = np.zeros(int((max(s + len(x) / SR for s, x in parts) + .5) * SR))
    for s, x in parts:
        a = int(round(s * SR))
        y[a:a + len(x)] += x
    y = y + 1e-4 * np.random.default_rng(3).standard_normal(len(y))
    path = synth.write_wav(tmp_path / f"{next(FILES)}.wav", y.astype(np.float32), SR)
    return detect.octave_tests(detect.bass_signal(path), notes), path


def one(tmp_path, x, p, dur=.4):
    return rows(tmp_path, [(.5, x)], [(.5, p, .5 + dur)])[0][0]


def test_a_note_with_even_partials_only_sounds_an_octave_higher(tmp_path):
    for p in UP:
        r = one(tmp_path, synth.bass_tone(p, .4, h=HIGH_OVER_REST), p)
        assert r["higher"] and not (r["lower"] or r["lean"] or r["lean_late"] or r["low_body"]), (p, r)
        for h in ((1.0, .5, .25), (1.0, .7, .5, .35, .25, .15), (.1, 1.0, .3, .5)):           # its own third is there
            assert not one(tmp_path, synth.bass_tone(p, .4, h=h), p)["higher"], (p, h)


def test_a_missing_third_partial_alone_does_not_raise_a_note(tmp_path, monkeypatch):
    """The fifth partial is there: the note sounds where it is written, also when its first is weak in the stem."""
    for h in (NO_THIRD, (.5,) + NO_THIRD[1:]):
        got = [one(tmp_path, synth.bass_tone(p, .4, h=h), p) for p in UP]
        assert not [r for r in got if r["higher"]]
        assert all(r["third_db"] < -detect.REFUTED_DB for r in got)
    monkeypatch.setattr(detect, "FIFTH_DB", 99.0)
    assert one(tmp_path, synth.bass_tone(40, .4, h=h), 40)["higher"]


@pytest.mark.parametrize("h", [(1.0, .62, 0, .36, 0, .18, .11), (1.0, .62, 0, .36, 0, .18), (1.0, .9, 0, .36, 0, .18, .11),
                               (1.0, .75, 0, .4), (1.0, .5, 0, .3, 0, .2, 0, .1), (1.0, .1, 0, .05, 0, .03)])
def test_a_note_whose_first_partial_is_the_strongest_is_not_raised(tmp_path, h):
    """Neither the third nor the fifth partial is there: that alone is no evidence of the upper octave."""
    got = [one(tmp_path, synth.bass_tone(p, .4, h=h), p) for p in UP]
    assert all(r["third_db"] < -detect.REFUTED_DB and r["first_db"] > 0 for r in got)
    assert not [p for p, r in zip(UP, got) if r["higher"] or r["low_body"]]


def test_a_first_partial_a_little_over_the_second_needs_the_sixth_too(tmp_path, monkeypatch):
    """An octave-high note over another sound's wave at the pitch written: up to twice the second partial's power that wave
    may have, when the high note's own third partial (the sixth) stands clear; with more the note stays."""
    up = lambda first, sixth: [one(tmp_path, synth.bass_tone(p, .4, h=(first, 1.0, 0, .5, 0, sixth, .1)), p)["higher"]        # noqa: E731
                               for p in UP]
    assert all(up(1.25, .4)) and not any(up(1.25, .15)) and not any(up(1.6, .4)) and all(up(.9, .15))


def test_an_octave_high_wave_without_partials_of_its_own_stays_as_written(tmp_path):
    """A pure sine an octave up shows nothing that a low note's second partial does not: it is missed, not moved."""
    for p in UP:
        r = one(tmp_path, synth.bass_tone(p, .4, h=(0, 1.0)), p)
        assert not (r["higher"] or r["lower"] or r["low_body"]), (p, r)


def test_a_high_note_over_the_rest_of_a_low_one_is_not_lowered(tmp_path, monkeypatch):
    """A low first partial that rings on under a high note makes the wave repeat at twice the period: the period test alone
    lowers the high note. The low note's third partial is not there, so it is not the low note that sounds."""
    def case(p):
        x = synth.bass_tone(p, .4) + .3 * synth.bass_tone(p - 12, .4, h=(1.0,))
        return one(tmp_path, x, p)
    got = [case(p) for p in DOWN]
    assert not [r for r in got if r["lower"] or r["lean"] or r["lean_late"] or r["both"] or r["low_body"]], got
    assert all("win_end" in r and r["low_refuted"] for r in got)                 # the period was read all the same
    monkeypatch.setattr(detect, "REFUTED_DB", 999.0)
    assert all(r["lower"] for r in map(case, DOWN))


def test_the_lower_octave_is_not_refuted_by_a_sound_of_two_partials(tmp_path):
    """The low note's third partial is missing, and so is the written note's own: the period decides. With that one there
    the lower octave is refuted."""
    for p in DOWN:
        r = one(tmp_path, synth.bass_tone(p - 12, .4, h=(.1, 1.0, 0, .5)), p)
        assert r["third_low_db"] < -detect.REFUTED_DB and not r["low_refuted"] and (r["lower"] or r["lean"]), (p, r)
        r = one(tmp_path, synth.bass_tone(p - 12, .4, h=(.1, 1.0, 0, .5, 0, .3)), p)
        assert r["low_refuted"] and not (r["lower"] or r["lean"] or r["lean_late"] or r["both"]), (p, r)


def test_a_low_note_whose_first_partial_is_lost_is_read_from_its_body(tmp_path):
    for p in DOWN:
        r = one(tmp_path, synth.bass_tone(p - 12, .4, h=LOST_FIRST), p)
        assert r["low_body"] and not (r["higher"] or r["lower"]), (p, r)       # the period alone does not say it
        for h in ((1.0, .05), (1.0, .1, .05), (1.0, .5, .25)):                                    # true high notes
            r = one(tmp_path, synth.bass_tone(p, .4, h=h), p)
            assert not (r["low_body"] or r["higher"]), (p, h, r)


def test_a_high_note_with_a_fifth_over_it_has_no_low_body(tmp_path):
    """The fifth stands where the third partial of a low note would; the high note's own second partial is there."""
    for p in DOWN:
        assert not one(tmp_path, synth.bass_tone(p, .4) + .3 * synth.bass_tone(p + 7, .4), p)["low_body"], p


def test_noise_between_the_partials_is_no_low_note(tmp_path, monkeypatch):
    """Noise fills the place of the low note's third partial and the places beside it alike."""
    def case(p):
        z = np.random.default_rng(p).standard_normal(int(.4 * SR))
        F, k = np.fft.rfft(z), np.fft.rfftfreq(len(z), 1 / SR)
        z = np.fft.irfft(F * ((k > 30) & (k < 300)), len(z))
        return one(tmp_path, synth.bass_tone(p, .4, h=(1.0, .05)) + .05 * z / z.std(), p)
    monkeypatch.setattr(detect, "STANDS_DB", -99.0)
    loose = sum(case(p)["low_body"] for p in DOWN)
    monkeypatch.undo()
    assert sum(case(p)["low_body"] for p in DOWN) <= 1 and loose >= 6


def test_the_body_ends_with_the_note(tmp_path):
    """A short true note right before the note an octave higher is read on its own sound, a note without an end or too
    short to part its partials is not read, and nothing above the range is."""
    for p in (36, 40, 45):
        parts = [(.5, synth.bass_tone(p, .15)), (.65, synth.bass_tone(p + 12, .4))]
        got, _ = rows(tmp_path, parts, [(.5, p, .65), (.65, p, 1.05), (.5, p), (.5, p, .56)])
        assert [r["higher"] for r in got] == [False, True, False, False], (p, got)
        assert got[0]["body_end"] == pytest.approx(.65) and "body_end" not in got[2] and "body_end" not in got[3]
    assert not one(tmp_path, synth.bass_tone(48, .4, h=HIGH_OVER_REST), 48)["higher"]
    long = one(tmp_path, synth.bass_tone(36, 1.0, h=HIGH_OVER_REST), 36, dur=1.0)
    assert long["higher"] and long["body_end"] == pytest.approx(.5 + detect.BODY_SEC)


@pytest.mark.parametrize("voiced", [.9, .1])
def test_stem_tool_moves_a_note_up_in_any_bar_and_down_in_a_poorly_voiced_one(tmp_path, monkeypatch, voiced):
    parts = [(.5, synth.bass_tone(36, .4, h=HIGH_OVER_REST)), (1.0, synth.bass_tone(40 - 12, .4, h=LOST_FIRST)),
             (1.5, synth.bass_tone(38, .4))]
    _, path = rows(tmp_path, parts, [])
    y = stems._load(path, stems.BASS_SR)
    g = stems.Grid(120.0, .5, 4, 4, 1)
    monkeypatch.setattr(stems, "_measure_voiced", lambda y, sr, tr, g: {1: voiced})

    def run(on, top=71):
        notes = []
        for sec, p in ((.5, 36), (1.0, 40), (1.5, 38)):
            tick = int(round(g.sec2tick(sec)))
            pos, m, b, tib = g.pos(tick)
            notes.append({"pos": pos, "tick": tick, "measure": m, "beat": b, "tick_in_beat": tib, "len": 76, "pitch": p,
                          "name": "", "octave_ambiguous": False, "octave_reasons": [], "sec": sec})
        got, info = stems._bass_detectors(path, y, stems.BASS_SR, g, {}, notes, on, 23, top)
        x = info["bass-octave"]
        return got, [n["pitch"] for n in got], [x[k] for k in ("raised", "would_raise", "lowered", "would_lower")]
    low = int(voiced < .5)
    got, pitches, counts = run(("bass-octave",))
    assert pitches == [48, 28 if low else 40, 38] and counts == [1, 1, low, low]
    assert got[0]["name"] == "C3" and got[0]["octave_reasons"] == ["octave_raised"] and got[0]["octave_ambiguous"]
    assert got[0]["detector"] == "bass-octave" and "detector" not in got[2]
    assert run(())[1:] == ([36, 40, 38], [0, 1, 0, low])                       # off: counted, not moved
    assert run(("bass-octave",), top=47)[1][0] == 36                           # never over the range asked for
