"""Bass notes under the voicing threshold: a loud, steady tone that pYIN does not call voiced is read after a second look
at the signal, and noise, slides and note ends are not."""
import numpy as np
import pytest
import soundfile as sf

from mabiear import detect, server, stems

SR, HOP = stems.BASS_SR, 256
REST = 43 * HOP                                # half a second in whole frames
STEP = 0.25                                    # an eighth note at 120 bpm
LINE = [36, 48, 41, 43] * 4


def tone(pitches, step=STEP, noise=0.0):
    """One sound without a gap: each pitch for one step, the phase runs on; noise: share of band-limited noise."""
    n = round(len(pitches) * step * SR)
    t = np.arange(n) / SR
    f = (440 * 2 ** ((np.array(pitches, float) - 69) / 12))[np.minimum((t / step).astype(int), len(pitches) - 1)]
    ph = 2 * np.pi * np.cumsum(f) / SR
    y = np.sin(ph) + np.sin(2 * ph) + 0.4 * np.sin(3 * ph)
    F = np.fft.rfft(np.random.default_rng(1).standard_normal(n))
    k = np.fft.rfftfreq(n, 1 / SR)
    z = np.fft.irfft(F * ((k > 30) & (k < 400)), n)
    return 0.1 * (y + noise * z * np.sqrt(np.mean(y ** 2) / np.mean(z ** 2)))


def look(y, guess, voiced=(), second=True):
    """_bass_notes_raw on a tracker made by hand: guess(t) = its pitch at t, voiced = the spans [(t0, t1)] it calls voiced.
    The sound stands between two rests and over a faint noise, as a stem does: without them the attack test, which
    measures a file by its own strongest attack, finds attacks in rounding errors. Times count from the sound's start."""
    y = np.r_[np.zeros(REST), y, np.zeros(REST)] + 1e-4 * np.random.default_rng(2).standard_normal(len(y) + 2 * REST)
    t = np.arange(1 + len(y) // HOP) * HOP / SR
    at = t - REST / SR
    f = 440 * 2 ** ((np.array([guess(x) for x in at]) - 69) / 12)
    vp = np.where([any(a <= x < b for a, b in voiced) for x in at], 0.8, 0.1)
    f0 = np.where(vp > 0.5, f, np.nan)
    notes = stems._bass_notes_raw(y, SR, f0, vp, t, HOP, 30.0, 508.0, guess=f if second else None)
    return [{**x, "t0": x["t0"] - REST / SR, "t1": x["t1"] - REST / SR} for x in notes]


def steps(pitches, step=STEP):
    return lambda t: pitches[min(max(0, int(t / step)), len(pitches) - 1)]


def test_steady_notes_the_tracker_calls_unvoiced_are_found():
    y = tone(LINE)
    assert look(y, steps(LINE), second=False) == []
    notes = look(y, steps(LINE))
    assert [x["pitch"] for x in notes] == LINE and all(x["weak"] for x in notes)
    assert max(abs(x["t0"] - i * STEP) for i, x in enumerate(notes)) < 0.03


def test_the_octave_is_the_one_of_the_signal():
    """The guess is an octave up: the pitch class agrees, and the period in the signal gives the octave."""
    notes = look(tone(LINE), lambda t: steps(LINE)(t) + 12)
    assert [x["pitch"] for x in notes] == LINE


@pytest.mark.parametrize("y,guess", [
    (tone(LINE), lambda t: steps(LINE)(t) + 5),                                   # the signal repeats at another pitch
    (tone(LINE, noise=30.0), steps(LINE)),                                        # it does not repeat
    (tone(LINE), lambda t: 30 + 7 * (round(t * SR / HOP) * 5 % 7)),               # the guess holds no pitch
    (tone(LINE), lambda t: 36 + (t % 1.0) * 24),                                  # a slide
])
def test_no_note_without_a_period_at_a_steady_guess(y, guess):
    assert look(y, guess) == []


def test_a_quiet_passage_is_not_read():
    y = tone(LINE)
    y[len(y) // 2:] *= 10 ** (-(stems.WEAK_LEVEL_DB + 3) / 20)
    assert [x["pitch"] for x in look(y, steps(LINE))] == LINE[:8]


@pytest.mark.parametrize("sec,found", [(0.04, 0), (0.15, 1)])
def test_a_short_piece_is_no_note(sec, found):
    assert len(look(tone([36], sec), lambda t: 36)) == found


@pytest.mark.parametrize("early", [0.09, 0.12, 0.17])
def test_a_tracked_note_begins_where_its_sound_begins(early):
    """The tracker is on another pitch first, then on the right one, and calls that voiced only a while later. The
    unvoiced part belongs to the note, however short it is, also when that part alone is no note."""
    y = tone([36] * 3)
    voiced = [(STEP + early, 0.7)]
    first, = look(y, steps([43, 36, 36]), voiced, second=False)
    assert first["t0"] > STEP + 0.06                                                  # the tracker alone begins it late
    notes = [x for x in look(y, steps([43, 36, 36]), voiced) if x["pitch"] == 36]
    assert notes[0]["t0"] == pytest.approx(STEP, abs=0.02) and notes[-1]["t1"] == first["t1"]
    assert all(b["t0"] - a["t1"] < 0.03 for a, b in zip(notes, notes[1:]))            # one sound without a hole


def test_the_unvoiced_end_of_a_tracked_note_is_no_new_note():
    y = tone([36] * 4)
    assert len(look(y, lambda t: 36, voiced=[(0.0, 0.5)])) == 1


def test_the_same_pitch_struck_again_is_a_new_note():
    y = tone([36] * 4)
    k = round(0.6 * SR)
    y[k - round(0.03 * SR):k] *= 0.05
    notes = look(y, lambda t: 36, voiced=[(0.0, 0.5)])
    assert [bool(x.get("weak")) for x in notes] == [False, True] and notes[1]["t0"] == pytest.approx(0.6, abs=0.06)


def test_what_the_tracker_reads_keeps_its_pitch_and_end():
    voiced = [(i * STEP + 0.06, (i + 1) * STEP - 0.05) for i in range(0, 16, 3)]
    a, b = look(tone(LINE), steps(LINE), voiced, second=False), look(tone(LINE), steps(LINE), voiced)
    assert len(a) == 6 and [(x["pitch"], x["t1"]) for x in b if not x.get("weak")] == [(x["pitch"], x["t1"]) for x in a]
    for i, p in enumerate(LINE):
        assert any(x["pitch"] == p and abs(x["t0"] - i * STEP) < 0.06 for x in b), i


@pytest.fixture(scope="module")
def noisy(tmp_path_factory):
    """A line under so much noise that pYIN itself calls none of it voiced."""
    p = tmp_path_factory.mktemp("weak") / "bass.wav"
    sf.write(str(p), np.r_[np.zeros(SR // 2), tone(LINE, noise=0.5)].astype(np.float32), SR, subtype="FLOAT")
    return p


def test_the_public_notes_of_a_stem_without_voiced_frames(noisy):
    res = stems.bass_notes_sec(noisy)
    assert sum(res["frames"]["voiced"]) == 0                 # the frames say what the tracker said
    at = {round((x["t0"] - 0.5) / STEP): x["pitch"] for x in res["notes"] if abs((x["t0"] - 0.5) / STEP % 1 - 0.5) > 0.3}
    right = [i for i, p in enumerate(LINE) if i in at and (at[i] - p) % 12 == 0]
    assert len(right) >= 12 and {x["conf_label"] for x in res["notes"]} == {"low"}


def test_the_tool_marks_them_low_and_min_confidence_leaves_them_out(noisy, tmp_path):
    kw = dict(bpm=120.0, first_downbeat_sec=0.5)
    get = lambda name, **more: server.tool_stem_bass_notes(str(noisy), out_json=str(tmp_path / name), **kw, **more)   # noqa: E731
    import json
    get("a.json")
    get("b.json", min_confidence=0.5)
    a, b = (json.loads((tmp_path / n).read_text(encoding="utf-8")) for n in ("a.json", "b.json"))
    assert a["counts"]["notes"] >= 12 and {n["confidence_label"] for n in a["notes"]} == {"low"}
    assert all(n["second_look"] for n in a["notes"]) and stems.SECOND_LOOK_NOTE in a["limits"]
    assert b["notes"] == [] and b["counts"]["dropped_low_confidence"] == 0 and b["limits"] == stems.BASS_NOTES


def _write(tmp_path, name, y):
    p = tmp_path / f"{name}.wav"
    sf.write(str(p), y.astype(np.float32), SR, subtype="FLOAT")
    return p


@pytest.mark.parametrize("p", [33, 38, 43])
@pytest.mark.parametrize("noise", [0.36, 0.5])
def test_what_the_second_look_adds_is_marked_and_comes_off_again(tmp_path, monkeypatch, p, noise):
    """One tone whose first third stands in noise: pYIN tracks it from where the noise ends. The part before is a note of
    its own, marked, and the tracked note keeps its start, its length and its confidence; from min_confidence 0.5 on the
    tool answers as if there were no second look. The seconds for the draft start the note where the sound does."""
    t = np.arange(SR) / SR
    ph = 2 * np.pi * 440 * 2 ** ((p - 69) / 12) * t
    x = np.sin(ph) + 0.42 * np.sin(2 * ph) + 0.23 * np.sin(3 * ph)
    y = 0.14 * (x + noise * np.random.default_rng(900 + p).standard_normal(SR) * (t < 0.33))
    f = _write(tmp_path, f"join{p}{noise}", np.r_[np.zeros(SR // 2), y, np.zeros(SR // 2)])
    get = lambda c, on=(): stems.analyse_bass(f, 120, 0, 4, 4, 16, 1, 12, 23, 71, c, on)        # noqa: E731
    with monkeypatch.context() as m:
        m.setattr(stems, "_weak_bass_notes", lambda *a: a[-1])           # the tracker's notes as they came
        tracked = {on: get(0.0, on) for on in ((), ("bass", "bass-octave"))}
        alone = get(0.5)
    whole, strict = get(0.0), get(0.5)
    assert strict == alone and strict["placements"] == tracked[()]["placements"] and strict["notes"] and not any("second_look" in n for n in strict["notes"])
    marked = [n for n in whole["notes"] if n.get("second_look")]
    assert marked and {n["confidence_label"] for n in marked} == {"low"} and max(n["confidence"] for n in marked) < 0.5
    assert [n for n in whole["notes"] if n not in marked] == tracked[()]["notes"]
    line = sorted((n["tick"], n["tick"] + n["len"]) for n in whole["notes"])
    assert all(a[1] <= b[0] for a, b in zip(line, line[1:]))
    assert [n["pitch"] for n in get(0.5, ("bass", "bass-octave"))["notes"]] == [
        n["pitch"] for n in tracked["bass", "bass-octave"]["notes"] if n["confidence"] >= 0.5]


def test_the_tools_line_is_the_trackers_own(tmp_path, monkeypatch):
    """A moved start and found notes that run into a tracked one or begin inside it change nothing about the tracked notes.
    A note that gets another tick keeps its second, and grid_error_ticks is the distance between the two."""
    f = _write(tmp_path, "line", np.r_[np.zeros(SR), tone([36, 43], 0.5), np.zeros(SR // 2)])
    get = lambda: stems.analyse_bass(f, 120, 0, 4, 4, 16, 1, 12, 23, 71, 0.0, ())["notes"]        # noqa: E731

    def found(*a):
        first, *rest = a[-1]
        return [{**first, "t0": first["t0"] - 0.6, "t1": first["t0"] + 0.1, "pitch": 40, "weak": True},
                {**first, "t0": first["t0"] - 0.3, "tracked_t0": first["t0"]}, *rest,
                {**rest[-1], "t0": rest[-1]["t1"] - 0.2, "t1": rest[-1]["t1"] + 0.4, "pitch": 45, "weak": True}]
    monkeypatch.setattr(stems, "_weak_bass_notes", lambda *a: a[-1])
    tracked = get()
    monkeypatch.setattr(stems, "_weak_bass_notes", found)
    added, *kept, moved = get()
    assert [n["pitch"] for n in tracked] == [36, 43] and kept == tracked
    assert added["second_look"] and added["pitch"] == 40 and added["tick"] + added["len"] == tracked[0]["tick"]
    g = stems.Grid(120, 0, 4, 4, 1)
    assert moved["second_look"] and moved["tick"] >= tracked[-1]["tick"] + tracked[-1]["len"] > g.sec2tick(moved["sec"])
    assert moved["grid_error_ticks"] < -12                          # it sounds before the place it is written at
    for n in (added, *kept, moved):
        assert abs(n["grid_error_ticks"] - (g.sec2tick(n["sec"]) - n["tick"])) < 0.2, n


def test_a_start_the_second_look_moves_is_marked():
    """The tracker's own start stays in the note, for a reader that wants the tracked notes alone."""
    y, guess, voiced = tone([36] * 3), steps([43, 36, 36]), [(STEP + 0.09, 0.7)]
    a, = look(y, guess, voiced, second=False)
    b, = [x for x in look(y, guess, voiced) if x["pitch"] == 36]
    assert b["t0"] < a["t0"] - 0.06 and not b.get("weak") and "tracked_t0" not in a
    assert {**b, "t0": b["tracked_t0"] - REST / SR, "tracked_t0": None} == {**a, "tracked_t0": None}


@pytest.mark.parametrize("line,found,want", [
    ([(96, 48)], [(0, 48)], [(0, 48)]),                         # room enough
    ([(96, 48)], [(72, 48)], [(72, 24)]),                       # ends where the tracked note begins
    ([(96, 60)], [(144, 96)], [(168, 72)]),                     # starts on the first grid step after it
    ([(96, 48)], [(96, 48)], []), ([(96, 96)], [(120, 48)], []), ([], [(24, 24)], [(24, 24)]),
    ([(0, 24), (48, 24)], [(12, 96)], [(24, 24)])])
def test_a_found_note_takes_only_the_room_the_tracked_ones_leave(line, found, want):
    rows = lambda v: [{"tick": a, "len": b} for a, b in v]       # noqa: E731
    assert [(x["tick"], x["len"]) for x in stems._in_the_gaps(rows(found), rows(line), 24)] == want


THUMPS = {"kick": (0.16, 2.7, 0.012), "tom": (0.23, 0.10, 0.035), "drop": (0.3, 1.2, 0.04)}


def _struck(kind, p, noise, seed):
    """A sound of 0.46 s under noise with the same envelope: a drum (a wave that falls to p while it dies away; the tom with
    two overtones of a skin), a bass note at p with a second and a third partial, or the noise alone."""
    n = round(0.46 * SR)
    t = np.arange(n) / SR
    die, fall, tau = THUMPS.get(kind, (0.3 if kind == "noise" else 0.6, 0.0, 0.1))
    ph = 2 * np.pi * 440 * 2 ** ((p - 69) / 12) * (t + fall * tau * (1 - np.exp(-t / tau)))
    z = {"tom": np.sin(ph) + 0.22 * np.sin(1.59 * ph) + 0.13 * np.sin(2.14 * ph), "noise": 0.0 * ph,
         "note": np.sin(ph) + 0.42 * np.sin(2 * ph) + 0.23 * np.sin(3 * ph)}.get(kind, np.sin(ph))
    env = np.minimum(1, t / 0.002) * np.minimum(1, (0.46 - t) / 0.012) * np.exp(-t / die)
    y = 0.14 * env * (z + noise * np.random.default_rng(seed).standard_normal(n))
    return np.pad(y.astype(np.float32), (SR // 5, SR // 4))


@pytest.mark.parametrize("kind", [*THUMPS, "noise", "note"])
def test_a_drum_that_repeats_is_no_bass_note(kind, monkeypatch):
    """pYIN calls none of these sounds voiced. A drum's wave repeats at a pitch as well, but no overtone of that pitch stands
    in it; a bass note has one, under the same noise."""
    def found(p, noise):
        raw = stems._bass_track(_struck(kind, p, noise, 900 + p), SR, 23, 71)["raw"]
        assert all(x.get("weak") for x in raw)
        return [x["pitch"] for x in raw]
    got = {(p, noise): found(p, noise) for p in (33, 38, 43) for noise in (0.36, 0.5)}
    assert all(v == ([p] if kind == "note" else []) for (p, _), v in got.items()), got
    if kind == "drop":
        monkeypatch.setattr(stems, "WEAK_PARTIAL_DB", -100.0)
        assert all(found(p, 0.36) for p in (33, 38, 43))         # its period alone would make it one


def test_an_overtone_is_a_peak_at_its_place():
    t = np.arange(round(0.4 * detect.B_SR)) / detect.B_SR
    hz = 440 * 2 ** ((38 - 69) / 12)
    wave = lambda *h: sum(a * np.sin(2 * np.pi * k * hz * t) for k, a in h) + 1e-3 * np.random.default_rng(4).standard_normal(len(t))   # noqa: E731
    stand = lambda *h, end=0.4: detect.partial_stand(wave(*h), 0.0, end, 38)        # noqa: E731
    assert min(stand((1, 1), (2, 0.1)), stand((1, 1), (3, 0.1))) > 20 > stems.WEAK_PARTIAL_DB > stand((1, 1))
    assert stand((1, 1), (2.14, 0.13)) < stems.WEAK_PARTIAL_DB and stand((1, 1), (1.59, 0.22)) < stems.WEAK_PARTIAL_DB
    assert stand((1, 1), (2, 1), end=0.02) == -99.0              # too short to part anything


def test_the_summary_names_both_directions():
    info = {"bass-octave": {"ran": True, "lowered": 2, "raised": 3}}
    assert "옥타브 내린 음 2, 올린 음 3" in server.detector_text(info)
    off = server.detector_text({"bass-octave": {"ran": False, "sign": True}})
    assert "어긋나게" in off and "높게" not in off


def test_low_rate_is_the_signal_the_period_test_reads(noisy):
    y, _ = sf.read(str(noisy), dtype="float32")
    assert np.allclose(detect.low_rate(y), detect.bass_signal(noisy)["y"], atol=1e-6)
