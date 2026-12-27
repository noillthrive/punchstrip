"""A recording whose automatic grid is refused: the manifest entries that say what the beat is (grid.meter, grid.tempo_bpm, a
tempo_fold of the whole song) take the place of the automatic reading, and every value a refusal names gives a grid."""
import json
import re

import numpy as np
import pytest

from punchstrip_draft import cli, models
from punchstrip_draft import grid as G
from punchstrip_draft import manifest as MF
from punchstrip_draft import pipeline as PL
from punchstrip_draft import report as RP
from refusal_edits import offers, with_grid
from test_cli_errors import _cli
from test_pipeline import DUR, _write_mix, mocked  # noqa: F401  (fixture)


def _song(beat, bar, sec=40.0, parts=1, first=0.4):
    """(beats, downbeats, drum onsets, duration): `bar` beats a bar, `parts` drum hits a beat, on frames of 20 ms."""
    b = first + beat * np.arange(int((sec - first) / beat))
    frames = [round(float(t) / 0.02) * 0.02 for t in b]
    return frames, frames[::bar], [float(t + k * beat / parts) for t in b for k in range(parts)], sec


def _with_a_slow_stretch(song, a=60, n=20, step=3):
    """Only every third beat is detected for a while: at twice the beat level these are the only ones in reach."""
    beats, down, hits, sec = song
    seen = [t for i, t in enumerate(beats) if not a <= i < a + n * step or (i - a) % step == 0]
    return seen, [t for t in down if t in seen], hits, sec


FAST = 60 / 230                                   # a beat in three parts: read as a dotted quarter, 345 quarters a minute
SONGS = {
    "too fast": lambda: _song(FAST, 2, parts=3),
    "too fast, three a bar": lambda: _song(FAST, 3, parts=3),
    "too fast, a stretch of every third beat": lambda: _with_a_slow_stretch(_song(FAST, 2, sec=70, parts=3)),
    "too slow": lambda: _song(60 / 31, 4, sec=130),
    "beats too far apart": lambda: _song(2.6, 4, sec=130),
    "beats too close": lambda: _song(0.12, 4, sec=30),
    "beats at the very limit": lambda: _song(2.0, 4, sec=130),
    "beats at 515 a minute": lambda: _song(60 / 515, 4, sec=30),     # their half is above 255 as well
    "bars too long": lambda: _song(0.5, 40, sec=90),
}


def _build(song, grid):
    """What the pipeline does with the grid part."""
    m = MF.validate({"grid": json.loads(json.dumps(grid))}) if grid else {}
    base = MF.automatic_grid(m, *song)
    return MF.corrected_grid(m, base, *song) if grid else base


def _manifests(text, grid):
    """The grid parts a refusal of `grid` offers: with the values it lists, or the grid part it gives."""
    out = []
    for m, _ in offers(text, {"grid": grid}):
        out += [m["grid"]] if m["grid"] not in out else []
    return out


def _named(text):
    return _manifests(text, {})


def _mixed(step=(1, 1, 2), n=24):
    """Bars of six beats at 230 a minute. step: in bar after bar, every how many beats one is detected."""
    beats, down, hits, sec = _song(FAST, 6, sec=0.4 + 6 * n * FAST + 0.1, parts=3)
    return [t for i, t in enumerate(beats) if i % 6 % step[i // 6 % len(step)] == 0], down, hits, sec


# a number has no fixed reading, so no particle that depends on its last sound follows one
PARTICLE = re.compile(r"\d(?:만으로|이라|으로|로|을|를|은|는|이|가|과|와)(?![가-힣])")


def _on_the_beats(bars, beats):
    """Do the barlines from the first detected beat to the last lie on detected beats?"""
    inside = [t for t in bars if beats[0] - 0.05 <= t <= beats[-1] + 0.05]
    return len(inside) > 3 and max(min(abs(b - t) for b in beats) for t in inside) < 0.05


@pytest.fixture
def fast(mocked, monkeypatch, tmp_path):  # noqa: F811
    beats, down, hits, _ = _song(FAST, 3, sec=DUR - 1, parts=3)
    monkeypatch.setattr(models, "beats", lambda mix, cpu=False, checkpoint="final0": {
        "beats": beats, "downbeats": down, "_meta": {"device": "mock"}})
    monkeypatch.setattr(PL, "onset_times", lambda y, sr: np.array(hits))
    return _write_mix(tmp_path / "song.wav"), beats


def _with(tmp_path, mix, manifest, capsys):
    (tmp_path / "m.json").write_text(json.dumps(manifest), encoding="utf-8")
    capsys.readouterr()
    rc = _cli(tmp_path, mix, "--out", tmp_path / "o", "--manifest", tmp_path / "m.json")
    return rc, capsys.readouterr().err


def test_without_a_manifest_the_refusal_names_the_entries_that_help(fast, tmp_path, capsys):
    assert _cli(tmp_path, fast[0], "--out", tmp_path / "o") == 2
    err = capsys.readouterr().err
    assert "345" in err and "32–255" in err and "곡의 템포를 매니페스트 grid.tempo_bpm" in err
    assert {"tempo_bpm": 115} in _named(err) and {"meter": "3/4"} in _named(err)
    assert not (tmp_path / "o").exists()


@pytest.mark.parametrize("grid,tempo,meter", [
    ({"tempo_bpm": 230}, 230, "3/4"),
    ({"tempo_bpm": 115}, 115, "3/4"),
    ({"meter": "3/4"}, 115, "3/4"),
    ({"tempo_bpm": 230, "meter": "3/4"}, 230, "3/4"),
    ({"tempo_fold": [{"factor": 0.5}]}, 173, "6/8"),
])
def test_a_refused_tempo_is_corrected_by_the_manifest(grid, tempo, meter, fast, tmp_path, capsys):
    mix, beats = fast
    rc, err = _with(tmp_path, mix, {"grid": grid}, capsys)
    assert rc == 0, err
    R = json.loads(next((tmp_path / "o").glob("*.json")).read_text(encoding="utf-8"))
    assert abs(R["grid"]["tempo_bpm"] - tempo) <= 1 and R["grid"]["meter"] == meter
    assert _on_the_beats([b["start"] for b in R["grid"]["bars"]], beats)


@pytest.mark.parametrize("manifest", [
    {"lead": {"octave": [{"bars": [1, 4], "shift": 12}]}},
    {"grid": {"bar1_shift_beats": 1}},
    {"grid": {"tempo_fold": [{"bars": [3, 6], "factor": 0.5}]}},
])
def test_a_manifest_that_does_not_say_what_the_beat_is_leaves_the_refusal(manifest, fast, tmp_path, capsys):
    rc, err = _with(tmp_path, fast[0], manifest, capsys)
    assert rc == 2 and "345" in err and _named(err)


GIVEN = [{}, {"tempo_bpm": 200}, {"tempo_bpm": 70}, {"meter": "2/2"}, {"meter": "3/4"}, {"tempo_bpm": 47, "meter": "4/4"},
         {"tempo_fold": [{"factor": 2}]}]


@pytest.mark.parametrize("name", sorted(SONGS))
def test_every_value_a_refusal_names_gives_a_grid(name):
    song, refused = SONGS[name](), 0
    for grid in GIVEN:
        try:
            _build(song, grid)
            continue
        except (G.GridError, MF.ManifestError) as e:
            assert isinstance(e, MF.ManifestError if grid else G.GridError)      # exit 3 when the manifest is at fault
            text = str(e)
        refused += 1
        assert _named(text), text
        for whole in _manifests(text, grid):
            assert len(_build(song, whole).bars) > 3
    assert refused >= 2


@pytest.mark.parametrize("name,grid,tempo,meter", [
    ("too fast", {"tempo_bpm": 230}, 230, "2/4"),
    ("too fast", {"tempo_bpm": 115}, 115, "2/4"),                  # two detected bars are one of these
    ("too fast, three a bar", {"tempo_bpm": 115}, 115, "3/4"),
    ("too fast, three a bar", {"tempo_bpm": 173}, 172, "12/8"),
    ("too fast, a stretch of every third beat", {"tempo_bpm": 230, "meter": "3/4"}, 230, "3/4"),
    ("too fast, a stretch of every third beat", {"tempo_bpm": 230}, 230, "2/4"),
    ("too fast, a stretch of every third beat", {"meter": "3/4"}, 115, "3/4"),
    ("too slow", {"tempo_bpm": 62}, 62, "8/4"),
    ("too slow", {"meter": "2/2"}, 62, "2/2"),
    ("beats too far apart", {"tempo_bpm": 46, "meter": "4/4"}, 46, "4/4"),
    ("beats at the very limit", {"tempo_bpm": 60, "meter": "4/4"}, 60, "4/4"),
    ("beats at 515 a minute", {"tempo_bpm": 129, "meter": "4/4"}, 129, "4/4"),
    ("beats too close", {"tempo_bpm": 125, "meter": "4/4"}, 125, "4/4"),
    ("beats too close", {"meter": "3/4"}, 250, "3/4"),
    ("beats too close", {"tempo_fold": [{"factor": 0.5}]}, 125, "2/8"),
    ("bars too long", {"meter": "4/4"}, 120, "4/4"),
])
def test_what_the_manifest_says_counts_before_the_automatic_reading(name, grid, tempo, meter):
    song = SONGS[name]()
    with pytest.raises(G.GridError):
        G.build_grid(*song)
    g = _build(song, grid)
    assert (g.meter.ts, abs(g.tempo_bpm - tempo) <= 1) == (meter, True)
    every = _song(FAST, 1, sec=song[3])[0] if "third" in name else song[0]
    assert _on_the_beats([b.start for b in g.bars], every)
    g.check_tempo()


def test_a_meter_chosen_for_the_given_tempo_is_said_and_asked():
    song = SONGS["too fast"]()
    g = _build(song, {"tempo_bpm": 230})
    event = next(e for e in g.events if e["type"] == "manifest_tempo_meter")
    assert (event["found_bpm"], event["given_bpm"], event["ts"]) == (pytest.approx(345, abs=1), 230, "2/4")
    text = RP.event_ko(event)
    assert "345" in text and "230" in text and "2/4" in text and "grid.meter" in text
    assert "게임의 템포 범위(32–255 BPM)" in text and "MIDI" not in text                # whose limit it is
    assert "game's tempo range" in event["detail"] and "MIDI" not in event["detail"]
    told = RP.grid_evidence(200.0, g, {"tempo_bpm": 230})
    assert told["uncertain"] and any("2/4" in w for w in told["reasons"])
    both = _build(song, {"tempo_bpm": 230, "meter": "3/4"})
    assert not any(e["type"] == "manifest_tempo_meter" for e in both.events)


def test_ranges_and_edits_count_on_the_grid_of_the_entries_that_say_what_the_beat_is():
    song = SONGS["too fast, three a bar"]()
    plain = _build(song, {"meter": "3/4"})
    g = _build(song, {"meter": "3/4", "tempo_fold": [{"bars": [5, 8], "factor": 1}], "meter_holds": [{"bars": [11, 14]}],
                      "bar1_shift_beats": 1, "meter_changes": [{"bar": 20, "ts": "2/4"}]})
    assert g.bars[19].ts == "2/4" and g.tempo_bpm == plain.tempo_bpm
    n = len(plain.bars)
    with pytest.raises(MF.ManifestError, match=f"{n}마디"):
        _build(song, {"meter": "3/4", "tempo_fold": [{"bars": [5, n + 1], "factor": 1}]})


@pytest.mark.parametrize("grid", [None, {"tempo_bpm": 120, "meter": "4/4"}])
def test_too_few_beats_are_refused_whatever_the_manifest_says(grid, capsys):
    song = ([1.0, 1.5, 2.0], [1.0], [], 30.0)
    assert cli._guard(lambda: _build(song, grid), False) == 2
    err = capsys.readouterr().err
    assert "주어도 격자를 만들 수 없습니다" in err and not _named(err)


@pytest.mark.parametrize("bpm,bar,grid,meter", [
    (120, 4, {"tempo_bpm": 240, "meter": "4/4"}, "4/4"),
    (120, 3, {"tempo_bpm": 240, "meter": "3/4"}, "3/4"),
    (110, 4, {"tempo_bpm": 220, "meter": "4/4"}, "4/4"),
    (100, 3, {"tempo_bpm": 210, "meter": "3/4"}, "3/4"),
])
def test_twice_the_detected_tempo_can_be_given(bpm, bar, grid, meter):
    song = _song(60 / bpm, bar)
    g = _build(song, grid)
    assert abs(g.tempo_bpm - 2 * bpm) <= 1 and g.meter.ts == meter
    level = [e for e in g.events if e["type"] == "manifest_tempo_level"]
    assert [e["factor"] for e in level] == [2.0]
    halves = [(a + b) / 2 for a, b in zip(song[0], song[0][1:])]
    assert _on_the_beats([b.start for b in g.bars], sorted(song[0] + halves))


@pytest.mark.parametrize("bpm,bar,given,meter", [(120, 4, 180, "12/8"), (100, 2, 150, "6/8"), (90, 3, 135, "9/8")])
def test_the_meter_in_the_message_fits_the_given_tempo(bpm, bar, given, meter):
    song = _song(60 / bpm, bar)
    with pytest.raises(MF.ManifestError) as e:
        _build(song, {"tempo_bpm": given})
    assert _named(str(e.value)) == [{"tempo_bpm": given, "meter": meter}]
    g = _build(song, {"tempo_bpm": given, "meter": meter})
    assert g.tempo_bpm == given and [b.start for b in g.bars] == [b.start for b in G.build_grid(*song).bars]


def test_a_tempo_that_fits_nothing_is_refused_with_the_ones_that_do():
    song = _song(0.5, 4)
    for grid in ({"tempo_bpm": 100}, {"tempo_bpm": 100, "meter": "3/4"}):
        with pytest.raises(MF.ManifestError) as e:
            _build(song, grid)
        assert {"tempo_bpm": 120} in _named(str(e.value)) and "예:" not in str(e.value)
        for whole in _manifests(str(e.value), grid):
            _build(song, whole)


@pytest.mark.parametrize("given", [{"tempo_bpm": 100}, {"tempo_bpm": 140}])
def test_beats_of_two_rates_are_offered_the_tempo_of_each_and_none_between_them(given):
    song = _mixed()
    middle = 60 / float(np.median([(b - a) / 7 for a, b in zip(song[0], song[0][7:])]))
    assert 190 < middle < 210                                                     # neither 230 nor 115
    with pytest.raises(MF.ManifestError) as e:
        _build(song, given)
    text = str(e.value)
    tempos = [m["tempo_bpm"] for m in _manifests(text, given) if len(m) == 1 and "tempo_bpm" in m]
    assert {115, 230} <= set(tempos) and not any(abs(t / middle - 1) < 0.06 for t in tempos)
    for whole in _manifests(text, given):
        g = _build(song, whole)
        assert g.tempo_bpm == whole.get("tempo_bpm", g.tempo_bpm)                 # the recording's tempo, not one near it
    assert {"meter": "3/4"} in _manifests(text, given)
    assert not PARTICLE.search(text)


def _fold(*folds):
    return [{"bars": [a, b], "factor": f} for a, b, f in folds]


def _offered(song, m):
    """[(manifest, whether the text says more is to do)] a run with `m` is refused with; each is built as a run would."""
    with pytest.raises((G.GridError, MF.ManifestError)) as e:
        _run(song, m)
    text = str(e.value)
    assert not PARTICLE.search(text), text
    out = offers(text, m)
    for new, more in out:
        assert new != m
        had, folds = [(x.get("grid") or {}).get("tempo_fold") or [] for x in (m, new)]
        if any(f not in had for f in folds):                          # a range that is offered changes bars
            assert more or not {i for i, f in enumerate(folds) if f not in had} & set(_run(song, new).idle), new
        if more:                                                      # the refusal says what is still wrong then
            with pytest.raises(MF.ManifestError):
                _run(song, new)
        else:
            assert len(_run(song, new).bars) > 3
    return text, out


def _run(song, m):
    m = MF.validate(json.loads(json.dumps(m)))
    base = MF.automatic_grid(m, *song)
    g = MF.corrected_grid(m, base, *song) if MF.grid_part(m) else base
    MF.check_ranges(m, base, g)
    return g


@pytest.mark.parametrize("name", ["two rates", "too fast", "too fast, three a bar"])
@pytest.mark.parametrize("bars", [[1, 2], [2, 3]])
def test_a_tempo_offered_beside_a_fold_range_works_with_the_range_kept(name, bars):
    """Many a tempo that gives a grid by itself gives none with bars of twice the beats in it."""
    song = SONGS[name]() if name in SONGS else _mixed()
    m = {"grid": {"tempo_bpm": 100, "tempo_fold": _fold((*bars, 2))}}
    text, out = _offered(song, m)
    kept = [x for x, _ in out if x["grid"].get("tempo_fold")]
    assert out and all(x["grid"]["tempo_fold"] == m["grid"]["tempo_fold"] for x in kept)
    if not kept:                                                      # no tempo works beside it: that is said in words
        assert "grid.tempo_fold 항목을 빼고 grid.tempo_bpm을" in text


def test_where_no_tempo_works_beside_the_range_the_text_says_to_take_it_out():
    song, m = _mixed(), {"grid": {"tempo_bpm": 100, "tempo_fold": _fold((1, 2, 2))}}
    text, out = _offered(song, m)
    assert "grid.tempo_fold 항목을 빼고 grid.tempo_bpm을" in text and not any(x["grid"].get("tempo_fold") for x, _ in out)
    for tempo in (38, 58, 115, 172, 230):
        with pytest.raises(MF.ManifestError):
            _run(song, with_grid(m, tempo_bpm=tempo))


@pytest.mark.parametrize("grid,more", [
    ({"tempo_fold": _fold((1, 2, 2))}, {}),
    ({"tempo_bpm": 100, "tempo_fold": _fold((2, 3, 2)), "meter_changes": [{"bar": 9, "ts": "15/16"}]}, {}),
    ({"tempo_bpm": 230, "tempo_fold": _fold((1, 2, 2), (5, 6, 0.5)), "meter_holds": [{"bars": [9, 12]}]}, {}),
    ({"tempo_bpm": 100, "meter": "3/4", "bar1_shift_beats": 1, "tempo_fold": _fold((1, 1, 0.5))}, {}),
    ({"tempo_bpm": 140, "meter_holds": [{"bars": [30, 33]}]}, {}),
    ({"tempo_bpm": 140}, {"reviewed": [{"bars": [20, 22], "by": "x"}], "lead": {"octave": [{"bars": [23, 24], "shift": 12}]}}),
    ({}, {"lead": {"drop": [{"pos": "4:3:0", "pitch": 60}]}}),
    ({"meter": "1/16", "tempo_fold": _fold((3, 4, 2))}, {}),
])
@pytest.mark.parametrize("name", ["two rates", "sound"])
def test_every_edit_that_is_offered_was_tried_in_the_whole_manifest(name, grid, more):
    """The ranges, the changes and the edits of notes stay in it, and count on the grid that the changed manifest has."""
    song, m = {"two rates": _mixed, "sound": lambda: _song(0.5, 4)}[name](), {**({"grid": grid} if grid else {}), **more}
    try:
        _run(song, m)
    except (G.GridError, MF.ManifestError):
        _offered(song, m)


@pytest.mark.parametrize("changes,fold", [
    ([{"bar": 6, "ts": "9/8", "bars": 2}], (5, 6, 0.5)), ([{"bar": 11, "ts": "15/16"}], (9, 10, 2)),
    ([{"bar": 3, "ts": "7/8"}, {"bar": 9, "ts": "1/8"}], (4, 6, 2)), ([{"bar": 4, "ts": "7/8", "bars": 4}], (3, 5, 2))])
@pytest.mark.parametrize("rephase", [True, False])
def test_every_edit_offered_for_a_meter_change_works(changes, fold, rephase):
    song, m = _song(0.5, 4), {"grid": {"auto_rephase": rephase, "tempo_fold": _fold(fold), "meter_changes": changes}}
    try:
        _run(song, m)
    except MF.ManifestError:
        _offered(song, m)


@pytest.mark.parametrize("song,grid,fold", [
    (lambda: _song(0.6, 4, sec=45), {}, (1, 1, 0.5)),                  # with bar 2 it can be built, and joins no bars
    (lambda: _song(FAST, 6, sec=60, parts=1), {"tempo_bpm": 230, "meter": "6/4"}, (1, 3, 2)),
    (lambda: _song(FAST, 6, sec=60, parts=3), {"tempo_bpm": 230, "meter": "6/4"}, (1, 2, 2)),
])
def test_a_range_that_changes_no_bar_is_not_offered(song, grid, fold):
    """Taking the entry out is what works there, and the refusal says that."""
    text, out = _offered(song(), {"grid": {**grid, "tempo_fold": _fold(fold)}})
    assert out and ("항목을 빼 주세요" in text or '"bars"' in text)


# beats, the grid entries beside it, a range in which no barline comes or goes
IDLE = [(lambda: _song(0.5, 4), {}, (5, 8, 1)), (lambda: _song(0.6, 4, sec=45), {}, (1, 2, 0.5)),
        (lambda: _song(0.5, 4), {"meter": "4/4"}, (9, 9, 0.5)), (lambda: _song(0.5, 4), {}, (1, 20, 1)),
        (lambda: _song(0.5, 4), {"meter_changes": [{"bar": 6, "ts": "2/4"}, {"bar": 12, "ts": "3/4"}]}, (5, 8, 1)),
        (lambda: _song(0.5, 4), {"tempo_fold": _fold((12, 13, 2))}, (5, 8, 1)), (lambda: _song(0.5, 4), {}, (None, None, 1))]


@pytest.mark.parametrize("song,grid,fold", IDLE)
def test_a_fold_that_changes_no_bar_changes_nothing(song, grid, fold):
    """No barline comes or goes: the grid is the one of the manifest without the entry, its segments and events too."""
    song, own = song(), _fold(fold) if fold[0] else [{"factor": fold[2]}]
    more = grid.get("tempo_fold", [])
    plain = _run(song, {"grid": grid}) if grid else _build(song, None)
    g = _run(song, {"grid": {**grid, "tempo_fold": [*own, *more]}})
    assert g.idle == [0] and g.as_dict() == plain.as_dict()
    assert not any(s.get("override") for s in g.segments) or more
    said = MF.no_effect({"grid": {"tempo_fold": [*own, *more]}}, g)
    assert len(said) == 1 and "기존 마디를 유지했습니다" in said[0]["ko"] and not PARTICLE.search(said[0]["ko"])


def test_a_fold_that_changes_no_bar_leaves_the_midi_and_is_told_in_the_report(fast, tmp_path, capsys):
    got = []
    for more in ({}, {"tempo_fold": _fold((3, 3, 0.5))}):
        rc, err = _with(tmp_path, fast[0], {"grid": {"tempo_bpm": 230, "meter": "3/4", **more}}, capsys)
        assert rc == 0, err
        got.append((*_report(tmp_path), (tmp_path / "o" / "roles.mid").read_bytes()))
    (a, md_a, midi_a), (b, md_b, midi_b) = got
    assert midi_a == midi_b and a["grid"] == b["grid"] and a["sections"] == b["sections"]
    assert a["manifest"]["log"] == b["manifest"]["log"] and "no_effect" not in a["manifest"]
    assert [(e["entry"], e["bars"], e["factor"]) for e in b["manifest"]["no_effect"]] == [("grid.tempo_fold[0]", [3, 3], 0.5)]
    line = [x for x in md_b.splitlines() if x not in md_a.splitlines() and "tempo_fold" in x]
    assert len(line) == 1 and "효과가 없는 항목: grid.tempo_fold[0](마디 3-3, 배율 0.5)" in line[0]


@pytest.mark.parametrize("beat", [0.4137, 0.4861, 0.5, 0.5273, 0.6019])
def test_the_event_of_a_fold_names_the_bars_it_changed(beat):
    """The bar after the range starts exactly at its end, whatever that is after rounding."""
    beats = [0.4 + beat * i for i in range(160)]
    song = (beats, beats[::4], beats, beats[-1] + 1)
    base = _build(song, None)
    for a, b in ((3, 4), (5, 7), (9, 9), (14, 18), (21, 26)):
        g = _build(song, {"tempo_fold": _fold((a, b, 2))})
        e = next(e for e in g.events if e["type"] == "manifest_tempo_fold")
        old = {(x.start, x.end) for x in base.bars}
        new = [x.n for x in g.bars if (x.start, x.end) not in old]
        assert (e["bar"], e["bar_end"]) == (new[0], new[-1]) == (a, a + 2 * (b - a + 1) - 1)


@pytest.mark.parametrize("meter", ["4/16", "3/16"])
@pytest.mark.parametrize("more", [{}, {"tempo_fold": _fold((9, 10, 2))}])
def test_a_tempo_that_fits_is_kept_where_only_the_meter_is_wrong(meter, more):
    text, out = _offered(_song(0.5, 4), {"grid": {"tempo_bpm": 120, "meter": meter, **more}})
    assert "grid.tempo_bpm 120 BPM은 그대로 두고 grid.meter를" in text and "찾지 못했습니다" not in text
    assert out and all(x["grid"]["tempo_bpm"] == 120 for x, _ in out)


def test_a_trial_gives_no_advice_of_its_own(monkeypatch):
    seen = []
    for name in ("_ways", "_refusal", "_change_refusal"):
        def counted(*a, _real=getattr(MF, name), _name=name):
            seen.append(_name)
            return _real(*a)
        monkeypatch.setattr(MF, name, counted)
    with pytest.raises(MF.ManifestError):
        _run(_mixed(), {"grid": {"tempo_bpm": 100, "tempo_fold": _fold((1, 2, 2)), "meter_changes": [{"bar": 9, "ts": "15/16"}]}})
    assert seen == ["_ways"]


@pytest.mark.parametrize("bpm,written,least,shown", [
    (57.496, 57, 1, "57.496"), (57.04, 57, 1, "57.0"), (56.50004, 57, 2, "56.50004"), (119.9996, 120, 2, "120.00"),
    (114.4996, 114, 3, "114.4996"), (56.5, 56, 1, "56.5")])
def test_a_measured_tempo_is_shown_with_the_digits_that_give_the_written_one(bpm, written, least, shown):
    assert G.enough_digits(bpm, written, least) == shown


@pytest.mark.parametrize("bpm,given", [(57.496, 59), (57.496, 115), (92.47, 95), (114.503, 118)])
def test_the_measured_tempo_of_an_event_rounds_to_the_one_in_the_file(bpm, given):
    g = _build(_song(60 / bpm, 4, sec=130), {"tempo_bpm": given})
    events = [e for e in g.events if e["type"] in ("manifest_tempo", "manifest_tempo_level")]
    assert events
    for e in events:
        shown = re.search(r"녹음에서 잰 템포는 ([\d.]+) BPM이고, MIDI에는 (\d+) BPM으로", RP.event_ko(e))
        assert int(shown[2]) == g.tempo_bpm and abs(float(shown[1]) - g.tempo_bpm) < 0.5
    e = {"type": "manifest_tempo", "given_bpm": 59.0, "measured_bpm": 57.496}
    assert "57.496 BPM" in RP.event_ko(e) and "57 BPM" in RP.event_ko(e) and "57.5" not in RP.event_ko(e)


# the forms that depend on the last sound of the word before them
ENDINGS = re.compile(r"(?:만으로|이라서|이라고|이라는|이라|라서|라고|라는|라|이며|이고|이나|으로|로|을|를|은|는|이|가|과|와)(?![가-힣(])")
HEDGED = re.compile(r"(?:이\(가\)|을\(를\)|은\(는\)|와\(과\)|\(으\)로|\(이\))")


def test_no_message_puts_a_particle_straight_after_a_number_or_a_time_signature():
    """How a number is read aloud is not fixed, so a noun or a unit stands between ("7/8 박자로", "마디 3-4 범위가"). Names in
    quotes may have both forms; a value may not."""
    import ast
    from pathlib import Path
    bad, seen = [], 0
    for path in sorted(Path(MF.__file__).parent.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            for x, after in zip(node.values, node.values[1:]) if isinstance(node, ast.JoinedStr) else ():
                if not (isinstance(x, ast.FormattedValue) and isinstance(after, ast.Constant)):
                    continue
                seen += 1
                if ast.unparse(x.value) == "at":                 # an aside in brackets, after its noun
                    continue
                value = re.search(r"_n\(|\bts\b|'ts'|bar|bpm|tempo|factor|json\.dumps|len\(", ast.unparse(x.value))
                if ENDINGS.match(after.value) or value and HEDGED.match(after.value):
                    bad.append(f"{path.name}:{x.lineno} {ast.unparse(x.value)} + {after.value[:12]!r}")
    assert seen > 500 and not bad, bad


@pytest.mark.parametrize("meters", [True, False])
def test_a_refusal_says_when_no_tempo_gives_a_grid(meters, monkeypatch):
    """The meters that do are named then; with none of these either, the text names the entry without a value."""
    song, build = _mixed(), G.build_grid

    def without_tempo(*a, **kw):
        if kw.get("tempo_bpm") or not meters:
            raise G.GridError("x")
        return build(*a, **kw)
    monkeypatch.setattr(G, "build_grid", without_tempo)
    m = {"grid": {"tempo_bpm": 100}}
    text = MF._ways(m, MF._Trials(song, G.GridError("x")))
    assert "찾지 못했습니다" in text and "grid.meter" in text
    assert _manifests(text, {"tempo_bpm": 100}) == ([{"meter": x} for x in MF.METERS] if meters else [])


def test_very_close_beats_are_tried_at_the_rate_they_have():
    """At 458 a minute the beats lie 6 or 7 frames apart: the beat period comes out at 429, the spacing over eight beats at 457."""
    beats, down, *_ = _song(60 / 458, 4, sec=30)
    assert any(abs(t - 458 / 4) <= 1 for t in G.tempos_to_try(beats, down))


def _report(tmp_path):
    out = tmp_path / "o"
    return json.loads((out / "draft_report.json").read_text(encoding="utf-8")), (out / "draft_report.md").read_text(encoding="utf-8")


def test_the_grid_that_ranges_count_on_is_called_by_its_entries_where_there_is_no_automatic_one(fast, tmp_path, capsys):
    rc, err = _with(tmp_path, fast[0], {"grid": {"meter": "3/4", "tempo_fold": [{"bars": [2, 3], "factor": 2}]}}, capsys)
    assert rc == 0, err
    R, md = _report(tmp_path)
    n = R["manifest"]["base_grid"]["bars"]
    assert R["manifest"]["base_grid"]["entries"] == {"meter": "3/4"}
    assert "grid.meter 3/4 alone" in R["manifest"]["bar_numbers"] and "automatic" not in R["manifest"]["bar_numbers"]
    line = next(x for x in md.splitlines() if "자동 격자가 없습니다" in x)
    for text in (R["manifest"]["bar_numbers"], line):                 # names the manifest has, and each in its place
        assert set(re.findall(r"grid\.([a-z_0-9]+)", text)) <= {"meter", "meter_changes", "tempo_fold", "meter_holds", "bar1_shift_beats"}
        assert "bar1_shift_beats" in text and "meter_holds" in text and "tempo_fold" in text and not PARTICLE.search(text)
    assert "grid.bar1_shift_beats is a number of beats" in R["manifest"]["bar_numbers"] and "박 수" in line.split("bar1_shift_beats")[1]
    assert f"grid.meter 3/4 박자만으로 만든 격자({n}마디)" in md and "자동 격자 그대로" not in md
    assert not any("the automatic grid" in e.get("detail", "") for e in R["grid"]["events"])
    for key, more in (("meter_holds", {}), ("tempo_fold", {"factor": 2})):
        rc, err = _with(tmp_path, fast[0], {"grid": {"meter": "3/4", key: [{"bars": [n + 1, n + 2], **more}]}}, capsys)
        assert rc == 3 and f"grid.meter 3/4 박자만으로 만든 격자 {n}마디" in err and "자동 격자" not in err
    rc, err = _with(tmp_path, fast[0], {"grid": {"tempo_bpm": 230, "meter": "3/4", "meter_holds": [{"bars": [900, 901]}]}}, capsys)
    assert rc == 3 and "grid.meter 3/4 박자, grid.tempo_bpm 230 BPM만으로" in err


@pytest.mark.parametrize("grid", [None, {"meter": "3/4"}, {"tempo_bpm": 230}])
def test_the_event_of_a_fold_says_what_was_done_in_its_range_and_nothing_of_the_rest(grid):
    """With two folds, the bars outside one of them are not all as they were."""
    song = SONGS["too fast, three a bar"]() if grid else _song(0.5, 4)
    g = _build(song, {**(grid or {}), "tempo_fold": [{"bars": [5, 8], "factor": 0.5}, {"bars": [15, 18], "factor": 0.5}]})
    said = [e for e in g.events if e["type"] == "manifest_tempo_fold"]
    assert len(said) == 2 and len({e["bar"] for e in said}) == 2
    for e in said:
        assert "tempo_fold" in e["detail"] and "x0.5" in e["detail"] and "0.5" in RP.event_ko(e)
        for text in (e["detail"], RP.event_ko(e)):
            assert not re.search(r"outside|unchanged|automatic|자동 격자|밖|그대로", text), text


def test_with_an_automatic_grid_ranges_count_on_that_one():
    song = _song(0.5, 4)
    g = _build(song, {"tempo_fold": [{"bars": [5, 8], "factor": 0.5}]})
    assert len(g.bars) > 10
    n = len(_build(song, None).bars)
    with pytest.raises(MF.ManifestError, match=f"자동 격자 {n}마디"):
        _build(song, {"meter": "4/4", "meter_holds": [{"bars": [n, n + 1]}]})


@pytest.mark.parametrize("grid", [{"tempo_bpm": 230}, {"tempo_bpm": 173}, {"tempo_bpm": 226}, {"tempo_bpm": 118, "meter": "3/4"}])
def test_the_report_says_what_was_given_what_was_measured_and_what_the_file_has(grid, fast, tmp_path, capsys):
    rc, err = _with(tmp_path, fast[0], {"grid": grid, "reviewed": [{"bars": [1, 2], "by": "x"}]}, capsys)
    assert rc == 0, err
    R, md = _report(tmp_path)
    given, measured, written = grid["tempo_bpm"], R["grid"]["quarter_bpm"], R["grid"]["tempo_bpm"]
    line = next(x for x in md.splitlines() if x.startswith("- 매니페스트 적용: "))
    assert line.split(": ", 1)[1] == "; ".join([f"grid.{k} {v}{' BPM' * (k == 'tempo_bpm')}" for k, v in grid.items()] + ["reviewed bars 1-2"])
    shown = re.search(rf"적은 값 {given} BPM, 녹음에서 잰 값 ([\d.]+) BPM, MIDI에 쓴 값 {written} BPM", md)[1]
    assert abs(float(shown) - written) < 0.5 and abs(float(shown) - measured) <= 0.051
    assert round(R["manifest"]["tempo"]["measured_bpm"], 3) == measured
    said = [x for x in md.splitlines() if "`manifest_tempo" in x]
    assert said or abs(given - measured) < 1
    assert not any(PARTICLE.search(x) for x in [line, *said])


def test_every_grid_entry_is_named_in_the_line_of_applied_entries():
    grid = {"meter": "3/4", "tempo_bpm": 97.5, "tempo_fold": [{"bars": [3, 4], "factor": 0.5}, {"bars": [9, 9], "factor": 3}],
            "meter_holds": [{"bars": [11, 14]}], "bar1_shift_beats": -1, "auto_rephase": True,
            "meter_changes": [{"bar": 20, "ts": "2/4"}, {"bar": 30, "ts": "4/4", "bars": 2}]}
    assert MF.applied(MF.validate({"grid": grid})) == [
        "grid.meter 3/4", "grid.tempo_bpm 97.5 BPM", "grid.tempo_fold bars 3-4 x0.5", "grid.tempo_fold bars 9-9 x3",
        "grid.meter_holds bars 11-14", "grid.bar1_shift_beats -1 beats", "grid.auto_rephase true", "grid.meter_changes bar 20 2/4",
        "grid.meter_changes bar 30-31 4/4"]


@pytest.mark.parametrize("factor,tempo", [(0.5, 60), (1, 120), (2, 120)])
def test_a_fold_of_the_whole_song_leaves_no_segment_behind_it(factor, tempo):
    """A segment from 1e9 s on would be walked to bar by bar, for minutes."""
    song = _song(0.5, 4)
    segs, _ = G.robust_segments(song[0], song[1], 4, forced=[(-1e9, 1e9)])
    assert [(s["start"], s["end"]) for s in segs] == [(-1e9, 1e9)]
    g = _build(song, {"tempo_fold": [{"factor": factor}]})
    assert g.tempo_bpm == tempo and [b.start for b in g.bars] == pytest.approx([b.start for b in G.build_grid(*song).bars], abs=0.02)
