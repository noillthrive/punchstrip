"""lead_check with mode "accompaniment": per written note, whether the recording has that pitch at its attack. Evidence only: the
channels cannot hide a note from it, a louder neighbour never speaks against one, and nothing asks for a change of the score
(synthetic audio only)."""
from __future__ import annotations

import inspect
import json
import re
from pathlib import Path

import numpy as np
import pytest

import synth
from mabiear import server
from mabiear.io import EarError

SR, FIRST, BPM = 44100, 0.5, 120.0
SIXTEENTH = 0.125
C4, E4, F4, FS4, G4, A4 = 60, 64, 65, 66, 67, 69
FLOOR = -120.0


def hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def tone(m: float, amp: float = 0.1, phase: float = 0.0, a: float = FIRST, b: float = FIRST + 1.9, sec: float = 3.0, sr: int = SR):
    """A steady tone from second a to b."""
    t = np.arange(int(sec * sr)) / sr
    return amp * ((t >= a) & (t < b)) * np.sin(2 * np.pi * hz(m) * (t - a) + np.deg2rad(phase))


def stereo(left, right=None):
    return np.stack([left, left if right is None else right], axis=1)


def note(tick: int, pitch: int, ln: int = 96, **kw) -> dict:
    return {"tick": tick, "len": ln, "pitch": pitch, "sounding_pitch": pitch, "vel": 12, **kw}


def ask(d: Path, x, notes: list[dict], name: str = "n", sr: int = SR, **kw):
    """(reply, file, md) of the mode for this sound and these notes."""
    wav = synth.write_wav(d / "in" / f"{name}.wav", np.asarray(x), sr)
    nj = synth.write_json(d / "notes" / f"{name}.json", {"track": 2, "part": "harmony1", "notes": notes})
    if "render_meta" not in kw:
        kw = {"bpm": BPM, "first_downbeat_sec": FIRST, **kw}
    kw.setdefault("source", "stem")
    res = server.tool_lead_check(str(wav), str(nj), out_dir=str(d / "out"), name=name, overwrite=True, mode="accompaniment", **kw)
    return res, json.loads(Path(res["out_path"]).read_text(encoding="utf-8")), Path(res["summary"]["md_path"]).read_text(encoding="utf-8")


def one(d: Path, x, pitch: int, name: str = "n", **kw) -> dict:
    return ask(d, x, [note(0, pitch)], name, **kw)[1]["notes"][0]


# ---------------------------------------------------------------- the channels

PHASES = {"in phase": 0.0, "150 degrees": 150.0, "opposite": 180.0, "left only": None}


@pytest.fixture(scope="module")
def chord(tmp_path_factory):
    """The record of E4 in C4 + E4 + G4, with E4 differing between the channels."""
    d, out = tmp_path_factory.mktemp("chord"), {}
    bed = tone(C4) + tone(G4)
    for k, p in PHASES.items():
        out[k] = one(d, stereo(bed + tone(E4), bed + (0 if p is None else tone(E4, phase=p))), E4, k.replace(" ", "_"))
    return out


def test_a_chord_note_is_supported_whatever_its_phase_between_the_channels(chord):
    assert {k: x["disposition"] for k, x in chord.items()} == dict.fromkeys(PHASES, "supported")
    control = chord["in phase"]["level_dbfs"]["pooled"]
    # the tones of the chord are 1.3 bins apart in this window and lean on each other's level by some tenths of a dB
    want = {"in phase": 0.0, "150 degrees": 0.0, "opposite": 0.0, "left only": -3.01}
    assert {k: x["level_dbfs"]["pooled"] - control for k, x in chord.items()} == pytest.approx(want, abs=0.5)


def test_the_channel_average_shows_what_it_loses(chord):
    mean = {k: x["level_dbfs"]["mean"] for k, x in chord.items()}
    assert mean["150 degrees"] - mean["in phase"] == pytest.approx(-11.74, abs=1.0)
    assert mean["left only"] - mean["in phase"] == pytest.approx(-6.02, abs=0.5)
    assert mean["opposite"] < mean["in phase"] - 20
    loss = {k: x["mean_loss_db"] for k, x in chord.items()}
    assert loss["in phase"] == 0 and loss["left only"] == pytest.approx(3.01, abs=0.3)
    assert {k: x["cancellation"] for k, x in chord.items()} == {"in phase": False, "150 degrees": True, "opposite": True, "left only": False}


@pytest.mark.parametrize("phase,loss", [(0, 0.0), (90, 3.01), (150, 11.74), (180, None)])
def test_the_loss_of_a_tone_alone_is_the_one_of_its_phase(tmp_path, phase, loss):
    x = one(tmp_path, stereo(tone(A4), tone(A4, phase=phase)), A4)
    lev = x["level_dbfs"]
    assert lev["pooled"] == pytest.approx(-20.0, abs=0.1)
    assert lev["channels"] == pytest.approx([-20.0] * (2 if phase else 1), abs=0.1)          # equal channels are one
    if loss is None:
        assert lev["mean"] == FLOOR and x["mean_loss_db"] == pytest.approx(lev["pooled"] - FLOOR, abs=0.02)
    else:
        assert x["mean_loss_db"] == pytest.approx(loss, abs=0.1)
    assert x["cancellation"] is (loss is None or loss >= 6)


def test_each_channel_has_its_own_level(tmp_path):
    x = one(tmp_path, stereo(tone(A4), 0.1 * tone(A4)), A4)
    assert x["level_dbfs"]["channels"] == pytest.approx([-20.0, -40.0], abs=0.1)


def test_a_mono_file_and_two_equal_channels_are_the_same_recording(tmp_path):
    y = tone(C4) + tone(E4, 0.05) + tone(G4)
    notes = [note(0, C4), note(0, E4), note(96, FS4), note(9600, C4)]
    got = []
    for k, x in (("one-ch", y), ("two-ch", stereo(y))):
        res, doc, md = ask(tmp_path, x, notes, k)
        text = json.dumps([res, doc, md], ensure_ascii=False)
        text = re.sub(r'"(created_at|total|elapsed_sec)": [^,}]+', "", text)
        got.append(re.sub(r"[\d.]+초 걸림", "", text).replace(k, "x"))
    assert got[0] == got[1]


def test_equal_channels_are_claimed_only_for_measured_windows(tmp_path):
    y = tone(C4)
    _, doc, md = ask(tmp_path, stereo(y, -y), [note(0, C4)], "none", first_downbeat_sec=-0.05)      # cut by the start of the file
    assert doc["coverage"]["read"]["windows"] == 0 and doc["coverage"]["read"]["different_channels"] is None
    assert "좌우가 같은지 다른지 알 수 없다" in md and "좌우가 같다" not in md
    half = stereo(y, np.where(np.arange(len(y)) < 2 * SR, y, 0.0))                            # equal where the note is, not everywhere
    _, doc, md = ask(tmp_path, half, [note(0, C4)], "half")
    assert doc["coverage"]["read"]["different_channels"] == 1 and "잰 창에서는 채널이 하나이거나 좌우가 같다" in md


def test_a_file_with_more_channels_says_what_was_not_read(tmp_path):
    y = tone(A4)
    res, doc, md = ask(tmp_path, np.stack([y, -y, 0 * y, tone(C4)], axis=1), [note(0, A4), note(0, C4)])
    assert [x["disposition"] for x in doc["notes"]] == ["inconclusive", "supported"]         # sorted by pitch: C4, A4
    assert doc["coverage"]["read"]["channels_not_read"] == 2 and doc["notes"][1]["cancellation"]
    assert "앞의 두 채널만" in res["summary_text"] and "앞의 두 채널만" in md and res["summary"]["warnings"] == doc["warnings"] != []


# ---------------------------------------------------------------- several sounds at once

@pytest.mark.parametrize("louder_db", [6, 12])
def test_a_louder_neighbour_a_whole_tone_away_does_not_speak_against_the_note(tmp_path, louder_db):
    x = one(tmp_path, stereo(tone(G4, 0.05) + tone(A4, 0.05 * 10 ** (louder_db / 20))), G4)
    assert x["disposition"] == "supported" and x["reasons"] == []
    assert [p["name"] for p in x["other_peaks"]] == ["A4"]
    assert x["below_strongest_db"] == pytest.approx(louder_db, abs=1.0)


def test_a_much_louder_neighbour_leaves_the_level_and_the_local_peak_as_they_are(tmp_path):
    """20 dB under the strongest sound of the moment a pitch is no longer called supported; what stands at it is still said."""
    quiet = tone(G4, 10 ** (-36 / 20))
    got = {db: one(tmp_path, stereo(quiet + (0 if db is None else tone(A4, 10 ** ((db - 36) / 20)))), G4, f"n{db}") for db in (None, 18, 24)}
    assert {k: x["disposition"] for k, x in got.items()} == {None: "supported", 18: "supported", 24: "inconclusive"}
    assert got[24]["reasons"] == ["under_stronger"] and got[24]["above_neighbours_db"] > 20
    assert [x["local_peak"] for x in got.values()] == [True] * 3
    assert [x["level_dbfs"]["pooled"] for x in got.values()] == pytest.approx([-36.0] * 3, abs=0.2)
    res, doc, md = ask(tmp_path, stereo(quiet + tone(A4, 10 ** (-12 / 20))), [note(0, G4)])
    assert doc["counts"]["inconclusive_with_local_peak"] == 1
    for text in (res["summary_text"], md):
        assert "따로 솟은 소리는 있지만 같은 순간의 가장 센 소리보다 20 dB 넘게 작아 있음으로 적지 않은 음 1" in text
    assert "20 dB 넘게 작음, 따로 솟은 소리는 있음)" in md and any("local_peak" in t and "보류로 적는다" in t for t in doc["limits"])


def test_no_separate_sound_at_the_pitch_is_no_local_peak(tmp_path):
    _, doc, _ = ask(tmp_path, tone(F4), [note(0, FS4), note(384, F4), note(9600, F4)])
    assert [x["local_peak"] for x in doc["notes"]] == [False, False, None]                  # beside a sound, silence, outside the file


def test_the_ends_of_the_searched_range_can_be_peaks(tmp_path):
    y = tone(45) + tone(69) + tone(85)
    _, doc, _ = ask(tmp_path, y, [note(0, p) for p in (45, 69, 85)], bpm=60.0)
    assert [x["disposition"] for x in doc["notes"]] == ["supported"] * 3
    assert [{p["pitch"] for p in x["other_peaks"]} for x in doc["notes"]] == [{69, 85}, {45, 85}, {45, 69}]
    beyond = one(tmp_path, tone(69) + tone(86) + tone(44), 69, "beyond", bpm=60.0)          # the range itself is no wider
    assert beyond["other_peaks"] == []
    y = tone(69, sr=2250) + tone(85, sr=2250)                # the semitone above 85 is past what this file can hold
    assert one(tmp_path, y, 69, "low_rate", sr=2250, bpm=60.0)["other_peaks"] == []


def test_the_notes_of_several_parts_are_asked_about_one_by_one(tmp_path):
    y = tone(C4) + tone(E4) + tone(G4)
    data = [{"track": 1, "part": "melody", "notes": [note(0, G4)]}, {"track": 2, "parts": {"melody": [note(0, E4)], "harmony1": [note(0, C4)]}}]
    wav = synth.write_wav(tmp_path / "in" / "a.wav", y, SR)
    nj = synth.write_json(tmp_path / "n.json", data)
    res = server.tool_lead_check(str(wav), str(nj), bpm=BPM, first_downbeat_sec=FIRST, out_dir=str(tmp_path / "out"), mode="accompaniment")
    rows = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))["notes"]
    assert [(x["track"], x["part"], x["name"], x["disposition"]) for x in rows] == [
        (2, "harmony1", "C4", "supported"), (2, "melody", "E4", "supported"), (1, "melody", "G4", "supported")]
    assert [{p["name"] for p in x["other_peaks"]} for x in rows] == [{"E4", "G4"}, {"C4", "G4"}, {"C4", "E4"}]


def test_the_answer_about_a_note_does_not_depend_on_the_other_notes(tmp_path):
    y = stereo(tone(C4) + tone(G4) + tone(28, 0.9) + tone(100, 0.9))        # loud sounds outside the searched range
    alone = one(tmp_path, y, G4, "alone")
    many = ask(tmp_path, y, [note(0, p) for p in (28, C4, G4, 100)], "many")[1]["notes"]
    assert alone["disposition"] == "supported" and {**many[2], "index": 1} == alone
    assert many[3]["disposition"] == "supported"            # a note outside the range is searched as well


@pytest.mark.parametrize("sounding,written", [(F4, FS4), (A4, A4 + 1), (76, 77)])
def test_a_semitone_beside_a_sound_is_inconclusive(tmp_path, sounding, written):
    x = one(tmp_path, stereo(tone(sounding)), written)
    assert x["disposition"] == "inconclusive" and x["reasons"] and not x["cancellation"] and x["possible_sources"] == []
    assert [p["pitch"] for p in x["other_peaks"]] == [sounding]


def test_what_is_missing_from_a_peak_is_named(tmp_path):
    loud = tone(C4, 0.3)
    assert one(tmp_path, loud, A4)["reasons"][0] == "quiet"
    assert one(tmp_path, loud + tone(A4, 0.02), A4)["reasons"] == ["under_stronger"]
    both = ask(tmp_path, tone(A4, 0.1) + tone(A4 + 1, 0.1), [note(0, A4), note(0, A4 + 1)])[1]     # two parts a semitone apart
    assert [x["reasons"] for x in both["notes"]] == [["no_separate_peak"]] * 2
    assert any("반음 간격으로 함께 울리는 두 음" in t for t in both["limits"])


# ---------------------------------------------------------------- overtones

@pytest.mark.parametrize("harmonic,below", [(2, 12), (3, 19), (4, 24)])
def test_a_harmonic_of_a_lower_sound_names_it_as_a_possible_source(tmp_path, harmonic, below):
    low = 57
    y = sum(tone(low, 0.1 / h, phase=0) if h == 1 else 0.1 / h * tone(low + 12 * np.log2(h), 1.0) for h in range(1, 5))
    res, doc, md = ask(tmp_path, stereo(y), [note(0, low + below), note(0, low)])
    root, x = doc["notes"]
    assert x["disposition"] == "supported" and not x["sources_not_checked"]
    assert [(s["name"], s["harmonic"]) for s in x["possible_sources"]][-1] == ("A3", harmonic)
    assert root["disposition"] == "supported" and root["possible_sources"] == []
    assert doc["counts"]["possible_overtone"] == 1 and f"A3의 {harmonic}번째" in md and "배음일 수도 있는 음 1" in res["summary_text"]


def test_a_source_too_low_for_the_window_is_named_as_not_checked(tmp_path):
    x = one(tmp_path, tone(45) + tone(57, 0.05), 57)        # A2 under A3: one semitone is 0.8 of a bin there
    assert x["disposition"] == "supported" and x["possible_sources"] == [] and x["sources_not_checked"] == ["A2"]


# ---------------------------------------------------------------- what could not be answered

def test_silence_and_notes_outside_the_file_are_in_the_coverage_record(tmp_path):
    y = tone(C4, a=FIRST, b=FIRST + 0.4, sec=2.55)           # sound in beat 1, silence after it, the end inside beat 5
    notes = [note(0, C4), note(192, C4), note(384, C4), note(4 * 384, E4), note(5 * 384, G4)]
    res, doc, md = ask(tmp_path, stereo(y), notes)
    assert [(x["disposition"], x["reasons"]) for x in doc["notes"]] == [
        ("supported", []), ("inconclusive", ["no_sound"]), ("not_measured", ["cut_by_edge"]),
        ("not_measured", ["outside_recording"]), ("not_measured", ["outside_recording"])]
    cov = doc["coverage"]
    assert cov["gaps"] == [
        {"reason": "outside_recording", "notes": 2, "measures": [[5, 6]], "interval_sec": [8.5, 10.625], "pitches": ["E4", "G4"]},
        {"reason": "cut_by_edge", "notes": 1, "measures": [[2, 2]], "interval_sec": [2.5, 2.625], "pitches": ["C4"]},
        {"reason": "no_sound", "notes": 1, "measures": [[1, 1]], "interval_sec": [1.5, 1.625], "pitches": ["C4"]}]
    assert cov["found"] == {**doc["counts"], "inconclusive_reasons": {"no_sound": 1}}
    # the two notes outside the recording are listed and named, and stand in no count
    assert doc["counts"] == {"notes": 3, "supported": 1, "inconclusive": 1, "not_measured": 1, "cancellation": 0, "possible_overtone": 0,
                             "inconclusive_with_local_peak": 0, "lengthened_window": 0, "supported_in_lengthened_window": 0}
    assert cov["read"]["windows"] == 2 and cov["read"]["interval_sec"] == [0.5, 1.625] and cov["read"]["seconds_in_windows"] == 0.25
    for text in (res["summary_text"], md):
        assert "녹음 밖에 놓인 음 2개(5–6마디)는 세지 않았다" in text and "조용함 1음(1마디)" in text
        assert text.count("녹음 밖") == 1 + 2 * (text is md)            # and the reason beside each note in the table of the file


def test_nothing_to_answer_with_is_a_result_and_no_error(tmp_path):
    res, doc, _ = ask(tmp_path, np.zeros((2 * SR, 2)), [note(0, C4), note(96, E4)])
    assert [g["reason"] for g in doc["coverage"]["gaps"]] == ["no_sound"] and doc["coverage"]["gaps"][0]["notes"] == 2
    assert doc["counts"]["supported"] == 0 and all(n["other_peaks"] == [] for n in doc["notes"])


def test_a_loud_sound_outside_the_searched_range_is_no_silence_of_the_recording(tmp_path):
    res, doc, _ = ask(tmp_path, tone(28, 0.5), [note(0, A4)])
    assert doc["notes"][0]["reasons"] == ["no_sound"] and "재는 음역이 조용함 1음(1마디)" in res["summary_text"]


def test_a_note_before_the_file_starts_is_outside_or_cut(tmp_path):
    _, doc, _ = ask(tmp_path, tone(C4, a=0, sec=2.0), [note(0, C4), note(192, C4), note(384, C4)], first_downbeat_sec=-1.05)
    assert [x["reasons"] for x in doc["notes"]] == [["outside_recording"], ["cut_by_edge"], []]


def test_a_pitch_no_window_can_tell_from_its_neighbour_is_not_measured(tmp_path):
    y = tone(45) + tone(69)
    res, doc, md = ask(tmp_path, y, [note(0, 45, 24), note(0, 69), note(0, 69, 6)])         # the notes end too early for a longer window
    assert [x["reasons"] for x in doc["notes"]] == [["window_too_short"], [], ["window_too_short"]]
    assert [x["window_sec"] for x in doc["notes"]] == [[0.5, 0.625], [0.5, 0.625], [0.5, 0.531]]
    slow = ask(tmp_path, y, [note(0, 45)], bpm=60.0)[1]["notes"][0]          # the same note with a sixteenth of 0.25 s
    assert slow["disposition"] == "supported" and slow["window_sec"] == [0.5, 0.75] and slow["window"] == "sixteenth"
    assert "가를 수 없는 높이 2음(1마디; A2–A4)" in res["summary_text"]


def test_a_pitch_above_the_sample_rate_is_not_measured(tmp_path):
    y = tone(C4, sr=2000, sec=2.0)
    _, doc, _ = ask(tmp_path, y, [note(0, C4), note(0, 84)], sr=2000)
    assert [x["reasons"] for x in doc["notes"]] == [[], ["above_sample_rate"]]


def test_broken_samples_are_named(tmp_path):
    import soundfile as sf

    y = stereo(tone(C4)).astype(np.float32)
    y[int(1.05 * SR), 1] = np.nan
    (tmp_path / "in").mkdir()
    sf.write(str(tmp_path / "in" / "x.wav"), y, SR, subtype="FLOAT")
    nj = synth.write_json(tmp_path / "n.json", {"notes": [note(0, C4), note(96, C4)]})
    res = server.tool_lead_check(str(tmp_path / "in" / "x.wav"), str(nj), bpm=BPM, first_downbeat_sec=FIRST, out_dir=str(tmp_path / "out"),
                                 mode="accompaniment")
    assert [x["reasons"] for x in res["summary"]["examples"]] == [[], ["bad_samples"]]


# ---------------------------------------------------------------- low notes: a longer window

E2 = 40                                                     # one semitone is 4.6 Hz: 0.216 s, a sixteenth is 0.125 s
NEED = 1 / (hz(E2) - hz(E2 - 1))


def test_a_low_note_is_measured_once_more_in_a_longer_window(tmp_path):
    res, doc, md = ask(tmp_path, stereo(tone(E2) + tone(C4)), [note(0, E2), note(0, E2 + 1), note(0, C4)])
    low, beside, high = doc["notes"]
    assert (low["disposition"], low["window"]) == ("supported", "lengthened")
    assert low["window_sec"] == pytest.approx([0.5, 0.5 + 1.5 * NEED], abs=1e-3)
    assert low["first_window"] == {"window_sec": [0.5, 0.625], "disposition": "not_measured", "reasons": ["window_too_short"]}
    assert (beside["disposition"], beside["window"]) == ("inconclusive", "lengthened")        # a semitone above the sound
    assert (high["window"], high["first_window"], high["window_sec"]) == ("sixteenth", None, [0.5, 0.625])
    assert doc["counts"]["lengthened_window"] == 2 and doc["counts"]["supported_in_lengthened_window"] == 1
    assert doc["coverage"]["read"]["lengthened_windows"] == 2 and doc["coverage"]["read"]["windows"] == 3 and doc["coverage"]["gaps"] == []
    for text in (res["summary_text"], md):
        assert "늘린 창으로 다시 잰 낮은 음 2(그 가운데 있음 1)" in text
    assert "0.500–0.824 (늘린 창)" in md and any("lengthened" in t for t in doc["limits"])


@pytest.mark.parametrize("length,after,end", [(96, None, 1.5 * NEED), (48, None, 0.25), (96, 48, 0.25), (36, None, None), (96, 36, None)])
def test_a_longer_window_ends_with_the_note_and_before_the_next_attack_of_its_part(tmp_path, length, after, end):
    notes = [note(0, E2, length), note(30, C4, part="melody")] + ([] if after is None else [note(after, E2 + 7)])
    x = ask(tmp_path, tone(E2), notes)[1]["notes"][0]
    if end is None:
        assert (x["window"], x["disposition"], x["reasons"], x["window_sec"]) == ("sixteenth", "not_measured", ["window_too_short"], [0.5, 0.625])
    else:
        assert (x["window"], x["disposition"]) == ("lengthened", "supported") and x["window_sec"][1] == pytest.approx(0.5 + end, abs=1e-3)


def test_what_sounds_with_the_next_attack_is_not_credited_to_the_note_before(tmp_path):
    y = tone(E2, a=FIRST + 0.25) + tone(C4)
    _, doc, _ = ask(tmp_path, y, [note(0, E2), note(48, E2)])
    assert [(x["window"], x["disposition"]) for x in doc["notes"]] == [("lengthened", "inconclusive"), ("lengthened", "supported")]


def test_the_next_attack_counts_when_it_is_not_asked_about(tmp_path):
    y = tone(E2, a=0, b=4, sec=4.0)
    notes = [note(348, E2), note(384, 47, vel=9)]            # the second in measure 2 and of another velocity
    whole = ask(tmp_path, y, notes)[1]["notes"][0]
    for kw in ({"to_measure": 1}, {"velocities": [12]}):
        _, doc, _ = ask(tmp_path, y, notes, **kw)
        assert len(doc["notes"]) == 1 and doc["notes"][0] == whole and whole["reasons"] == ["window_too_short"]


# ---------------------------------------------------------------- low notes a sixteenth could separate and did not

D3, E3, F3, G3, GS3, A3, E5, F5 = 50, 52, 53, 55, 56, 57, 76, 77
PIANO = [48, E3, G3, E3]                                    # C3 E3 G3 E3 in quarters
FIRST_ANSWER = {"window_sec": [0.5, 0.625], "disposition": "inconclusive", "reasons": ["no_separate_peak"]}


def longer(m: int) -> float:
    return 1.5 / (hz(m) - hz(m - 1))


def struck(m: float, beat: int, amp: float = 0.1, sec: float = 3.0):
    """A quarter note as a rendered piano gives it: 40 ms late, 20 ms until it is at full level, two overtones, a decay, a short ring
    after its end. A steady tone from the start of the window would stand apart in a sixteenth."""
    t = np.arange(int(sec * SR)) / SR - FIRST - 0.5 * beat - 0.04
    env = np.clip(t / 0.02, 0, 1) * np.exp(-1.5 * np.clip(t, 0, None)) * np.where(t < 0.5, 1.0, np.exp(-np.clip(t - 0.5, 0, 9) / 0.03))
    return amp * env * sum(g * np.sin(2 * np.pi * h * hz(m) * t) for h, g in ((1, 1.0), (2, 0.8), (3, 0.13)))


@pytest.fixture(scope="module")
def piano():
    return stereo(sum(struck(m, k) for k, m in enumerate(PIANO)))


def test_a_plain_piano_accompaniment_is_answered_for_every_note(tmp_path, piano):
    res, doc, md = ask(tmp_path, piano, [note(96 * k, p) for k, p in enumerate(PIANO)])
    assert [(x["name"], x["disposition"], x["window"]) for x in doc["notes"]] == [(n, "supported", "lengthened") for n in ("C3", "E3", "G3", "E3")]
    assert [x["first_window"]["reasons"] for x in doc["notes"]] == [["window_too_short"]] + [["no_separate_peak"]] * 3
    assert [x["window_sec"][1] - x["window_sec"][0] for x in doc["notes"]] == pytest.approx([longer(p) for p in PIANO], abs=2e-3)
    assert doc["counts"]["lengthened_window"] == doc["counts"]["supported_in_lengthened_window"] == 4
    read = doc["coverage"]["read"]
    assert (read["windows"], read["lengthened_windows"]) == (1 + 2 * 3, 4)                     # C3 has no window of a sixteenth
    for text in (res["summary_text"], md):
        assert "늘린 창으로 다시 잰 낮은 음 4(그 가운데 있음 4)" in text and "시작 순간이 아니라 늘린 창 안에서 울렸다는 뜻" in text


@pytest.mark.parametrize("off", [1, -1])
def test_a_score_a_semitone_off_the_piano_is_not_supported(tmp_path, piano, off):
    """Beside C3 the sixteenth cannot separate the pitch; the others are below the sounding neighbour there and are not asked again."""
    _, doc, _ = ask(tmp_path, piano, [note(96 * k, p + off) for k, p in enumerate(PIANO)])
    assert [(x["disposition"], x["reasons"]) for x in doc["notes"]] == [("inconclusive", ["no_separate_peak"])] * 4
    assert [x["window"] for x in doc["notes"]] == ["lengthened"] + ["sixteenth"] * 3


def leaning(m: int, beside: int = 1):
    """The pitch and a semitone neighbour 4 dB under it: louder than both neighbours, not 6 dB above them."""
    return tone(m) + tone(m + beside, 0.063)


@pytest.mark.parametrize("pitch,length,after", [(E5, 96, None), (A3, 96, None), (E3, 24, None), (E3, 96, 24)])
def test_a_window_that_would_not_grow_leaves_the_first_answer(tmp_path, pitch, length, after):
    """From A3 up at 120 BPM the length for a low note is under a sixteenth; a short note or the next attack leaves no room."""
    notes = [note(0, pitch, length)] + ([] if after is None else [note(after, C4)])
    x = ask(tmp_path, leaning(pitch), notes)[1]["notes"][0]
    assert {k: x[k] for k in FIRST_ANSWER} == FIRST_ANSWER and (x["window"], x["first_window"]) == ("sixteenth", None)
    assert 0 < x["above_neighbours_db"] < 6                 # the length alone keeps it from a second window


@pytest.mark.parametrize("length,end", [(96, longer(E3)), (30, 0.15625)])
def test_a_window_that_grows_ends_where_the_note_does(tmp_path, length, end):
    x = ask(tmp_path, leaning(E3), [note(0, E3, length)])[1]["notes"][0]
    assert x["window"] == "lengthened" and x["first_window"] == FIRST_ANSWER and x["window_sec"][1] == pytest.approx(0.5 + end, abs=1e-3)


@pytest.mark.parametrize("sound,want", [
    (tone(E3), []),                                                                            # answered at once
    (tone(E3, 0.01) + tone(C4, 0.3), ["under_stronger"]),
    (tone(F3, 0.01) + tone(C4, 0.3), ["under_stronger", "no_separate_peak"]),
    (tone(28, 0.9) + tone(F3, 0.004), ["quiet", "no_separate_peak"]),
    (tone(C4, a=FIRST + 1), ["no_sound"])])
def test_only_the_missing_peak_is_asked_about_again(tmp_path, sound, want):
    x = one(tmp_path, sound, E3)
    assert (x["reasons"], x["window"], x["first_window"], x["window_sec"]) == (want, "sixteenth", None, [0.5, 0.625])


@pytest.mark.parametrize("beside", [1, -1])
@pytest.mark.parametrize("pitch", range(D3, GS3 + 1))
def test_a_note_below_a_neighbour_in_the_sixteenth_keeps_its_first_answer(tmp_path, pitch, beside):
    """A semitone neighbour sounds in the first 125 ms, then another part starts the asked pitch: nothing at the note's start speaks
    for the pitch, so no longer window is asked."""
    y = tone(pitch + beside, 0.05, b=FIRST + SIXTEENTH) + tone(pitch, 0.3, a=FIRST + SIXTEENTH)
    x = ask(tmp_path, y, [note(0, pitch), note(24, pitch, part="melody")])[1]["notes"][0]
    assert {k: x[k] for k in FIRST_ANSWER} == FIRST_ANSWER and (x["window"], x["first_window"]) == ("sixteenth", None)
    assert x["above_neighbours_db"] < 0


@pytest.mark.parametrize("under_db,window", [(0.5, "lengthened"), (-0.5, "sixteenth")])
def test_any_margin_over_both_neighbours_is_enough_for_a_second_window(tmp_path, under_db, window):
    """The neighbour half a dB under the pitch or half a dB over it: no limit in dB between the two."""
    x = one(tmp_path, tone(E3) + tone(F3, 0.1 * 10 ** (-under_db / 20), phase=90), E3)
    assert x["window"] == window and x["reasons"] == ["no_separate_peak"]


def test_a_sound_that_begins_inside_the_longer_window_counts_and_the_words_say_so(tmp_path):
    y = tone(F3, 0.02, b=FIRST + SIXTEENTH) + tone(E3, 0.3, a=FIRST + 0.05)
    res, doc, md = ask(tmp_path, y, [note(0, E3)])
    x = doc["notes"][0]
    assert (x["disposition"], x["window"], x["first_window"]) == ("supported", "lengthened", FIRST_ANSWER)
    limit = next(t for t in doc["limits"] if t.startswith("늘린 창에서 얻은 답은"))
    assert "window_sec에 적힌 시간 전체에 대한 것" in limit and "음의 시작보다 늦게 다른 파트에서 난 소리일 수도 있다" in limit and limit in md


def test_a_longer_window_that_cannot_be_read_leaves_the_first_answer(tmp_path):
    import soundfile as sf

    y = leaning(E3).astype(np.float32)
    y[int((FIRST + 0.15) * SR)] = np.nan
    (tmp_path / "in").mkdir()
    sf.write(str(tmp_path / "in" / "x.wav"), y, SR, subtype="FLOAT")
    nj = synth.write_json(tmp_path / "n.json", {"notes": [note(0, E3)]})
    res = server.tool_lead_check(str(tmp_path / "in" / "x.wav"), str(nj), bpm=BPM, first_downbeat_sec=FIRST, out_dir=str(tmp_path / "out"),
                                 mode="accompaniment")
    x = res["summary"]["examples"][0]
    assert {k: x[k] for k in FIRST_ANSWER} == FIRST_ANSWER and (x["window"], x["first_window"]) == ("sixteenth", None)


def second_look_off(monkeypatch):
    from mabiear import support

    monkeypatch.setattr(support, "look_again", lambda *a, **k: None)


def test_the_tail_of_one_longer_window_changes_no_other_note(tmp_path):
    """240 BPM, two tracks, one tick: D4 is asked again up to 91 ms, A4 beside it was answered in its 62.5 ms. The channels part after
    75 ms: only the longer window reads that."""
    D4 = 62
    y = tone(D4) + tone(D4 + 1, 0.063) + tone(A4)
    data = [{"track": 1, "part": "melody", "notes": [note(0, D4)]}, {"track": 2, "part": "melody", "notes": [note(0, A4, 24)]}]
    wav = synth.write_wav(tmp_path / "in" / "a.wav", stereo(y + tone(57, 0.05, a=FIRST + 0.075), y), SR)
    res = server.tool_lead_check(str(wav), str(synth.write_json(tmp_path / "n.json", data)), bpm=240.0, first_downbeat_sec=FIRST,
                                 out_dir=str(tmp_path / "out"), mode="accompaniment")
    doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
    d4, a4 = doc["notes"]
    assert (d4["window"], d4["first_window"]["reasons"]) == ("lengthened", ["no_separate_peak"]) and len(d4["level_dbfs"]["channels"]) == 2
    assert (a4["window"], a4["disposition"]) == ("sixteenth", "supported") and a4["level_dbfs"]["channels"] == [a4["level_dbfs"]["pooled"]]
    assert doc["coverage"]["read"]["different_channels"] == 2                                # the record of all that was read


@pytest.mark.parametrize("parted,first,read", [(None, 1, 1), (0.126, 1, 2), (0.0, 2, 2)])
def test_a_note_that_is_not_asked_again_is_the_same_in_every_field_without_a_second_look(tmp_path, monkeypatch, parted, first, read):
    """The channels are equal, part after the sixteenths, or differ from the start. first and read = the channels of the first windows
    and of all windows."""
    beat = lambda k: {"a": FIRST + 0.5 * k, "b": FIRST + 0.5 * k + 0.45}                                 # noqa: E731
    left = tone(E3, **beat(0)) + tone(F3, 0.063, **beat(0)) + tone(A4, 0.2, **beat(0)) + tone(E2 + 12, 0.1, **beat(1)) + tone(C4, 0.05, **beat(1))
    left = left + tone(G3, 0.1, **beat(2)) + tone(GS3, 0.063, **beat(2)) + tone(E3, 0.1, **beat(3)) + tone(F3, 0.063, **beat(3)) + tone(C4, 0.01, **beat(3))
    right = left.copy()
    for k in () if parted is None else (0, 2, 3):
        right = right - 0.5 * tone(E5, 0.05, a=FIRST + 0.5 * k + parted, b=FIRST + 0.5 * k + 0.45)
    x = stereo(left, right).astype(np.float32)
    x[int((FIRST + 1.5 + 0.15) * SR)] = np.nan                # beat 4: a second window that cannot be read
    import soundfile as sf

    (tmp_path / "in").mkdir()
    sf.write(str(tmp_path / "in" / "x.wav"), x, SR, subtype="FLOAT")
    parts = {f"p{p}": [note(96 * k, p) for k in range(4)] + [note(9600, p)] for p in (E3, F3, G3, C4, A4, E5)}
    parts |= {f"p{p}": [note(96, p)] for p in (28, E2, 48)}   # their first answer has a longer window: in beat 2, where the channels are equal
    nj = synth.write_json(tmp_path / "n.json", {"track": 1, "parts": parts})

    def rows(name):
        res = server.tool_lead_check(str(tmp_path / "in" / "x.wav"), str(nj), bpm=BPM, first_downbeat_sec=FIRST, out_dir=str(tmp_path / "out"),
                                     mode="accompaniment", name=name)
        doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
        return doc["notes"], doc["coverage"]["read"]["different_channels"]

    got, seen = rows("on")
    second_look_off(monkeypatch)
    plain, seen_at_first = rows("off")
    again = [k for k, x in enumerate(got) if x["first_window"] and x["first_window"]["reasons"] == ["no_separate_peak"]]
    assert [(got[k]["name"], got[k]["pos"]) for k in again] == [("E3", "1:1:0"), ("G3", "1:3:0")] and (seen_at_first, seen) == (first, read)
    assert {x["disposition"] for x in plain} == {"supported", "inconclusive", "not_measured"} and {x["window"] for x in plain} == {"sixteenth", "lengthened"}
    for k, (x, y) in enumerate(zip(got, plain)):
        assert (json.dumps(x) == json.dumps(y)) is (k not in again)                             # the order of the keys as well
        assert x["level_dbfs"] is None or len(x["level_dbfs"]["channels"]) == (read if k in again else first)


def test_the_limits_name_the_pitches_that_the_rules_give():
    from mabiear import support

    text = next(t for t in support.LIMITS if "늘린 창으로 한 번 더" in t)
    for bpm in (120, 180):
        sec = 60 / bpm / 4
        apart = [p for p in range(24, 97) if support.separable(p, sec)]
        again = [p for p in apart if support.LENGTHEN * support.shortest(p) > sec]
        assert f"{bpm} BPM에서는 {support.note_name(apart[0])} 아래" in text
        assert f"{bpm} BPM에서는 {support.note_name(again[0])}–{support.note_name(again[-1])}" in text
    assert "양쪽 이웃 반음보다 크지만" in text and "이웃 반음보다 크지 않은 음" in text and "louder than both" in support.METHOD


# ---------------------------------------------------------------- the level a sound needs follows the file

@pytest.fixture(scope="module")
def gains(tmp_path_factory):
    d = tmp_path_factory.mktemp("gains")
    y = tone(C4, 0.2) + tone(E4, 0.04) + tone(G4, 0.2, a=FIRST + 0.5) + 0.012 * tone(76, 1.0, a=FIRST + 1.0)
    notes = [note(96 * k, p) for k in range(3) for p in (E2, C4, E4, F4, G4, 76)]
    return [ask(d, g * stereo(y, 0.7 * y), notes, f"g{k}") for k, g in enumerate((1.0, 0.1, 0.01))]


def test_the_same_recording_at_another_level_gives_the_same_answers(gains):
    full, tenth, hundredth = ([(x["disposition"], x["reasons"], x["local_peak"]) for x in doc["notes"]] for _, doc, _ in gains)
    assert full == tenth == hundredth and {x[0] for x in full} == {"supported", "inconclusive"}
    t = [doc["thresholds"]["min_level_dbfs"] for _, doc, _ in gains]
    assert t[0] - t[1] == pytest.approx(20, abs=0.1) and t[0] == pytest.approx(gains[0][1]["coverage"]["read"]["peak_dbfs"] - 50, abs=0.01)


def test_a_nearly_silent_file_supports_nothing_and_says_so(tmp_path):
    y = np.random.default_rng(1).normal(0, 10 ** (-90 / 20), (6 * SR, 2))
    res, doc, md = ask(tmp_path, y, [note(48 * k, p) for k in range(20) for p in range(38, 90)])
    assert doc["counts"]["supported"] == doc["counts"]["inconclusive_with_local_peak"] == 0 and doc["thresholds"]["min_level_dbfs"] is None
    assert all(x["other_peaks"] == [] for x in doc["notes"])
    assert "거의 무음이다" in res["summary_text"] and "거의 무음이다" in md


def test_the_warning_of_a_nearly_silent_file_goes_with_its_answers(tmp_path, monkeypatch):
    """Just under and just over the limit, also where rounding hides on which side the peak is."""
    from mabiear import support

    for off, want in ((-0.004, "inconclusive"), (0.004, "supported")):
        monkeypatch.setattr(support, "file_peak_db", lambda path: support.NEAR_SILENT_DB + off)
        res, doc, _ = ask(tmp_path, tone(C4, 10 ** (support.NEAR_SILENT_DB / 20)), [note(0, C4)])
        assert doc["notes"][0]["disposition"] == want and ("거의 무음이다" in res["summary_text"]) is (want == "inconclusive")


# ---------------------------------------------------------------- the time map

def test_the_window_follows_a_map_from_an_align_result(tmp_path):
    """The recording plays the score 1.25 times slower: the windows are its sixteenths."""
    meta = synth.meta_for(120, 2, start=0.0)
    ms = [{"measure": m["measure"], "render_start_sec": m["start_sec"], "render_end_sec": m["end_sec"],
           "orig_start_sec": 0.3 + 1.25 * m["start_sec"], "orig_end_sec": 0.3 + 1.25 * m["end_sec"], "beats_render": m["beats"],
           "beats_orig": [0.3 + 1.25 * b for b in m["beats"]]} for m in meta["measures"]]
    al = {"schema": "mabiear.align/1", "offset_sec": 0.3, "tempo_ratio": 1.25, "mapping_used": "linear", "measures": ms, "beat_sec": 0.5,
          "confidence": {"level": "높음", "text": "", "warnings": []}, "repeat_ambiguous": False, "ratio_at_bound": False,
          "alternatives": [], "segments": None, "segment_candidates": [], "beat_repairs": {"count": 0, "share": 0.0, "beats": []}}
    y = tone(A4, a=0.3 + 1.25 * 2.5, b=0.3 + 1.25 * 3.0, sec=6.0)
    res, doc, _ = ask(tmp_path, y, [note(384, A4), note(480, A4), note(576, A4)],
                      render_meta=str(synth.write_json(tmp_path / "in" / "meta.json", meta)), align_json=str(synth.write_json(tmp_path / "al.json", al)))
    assert [x["disposition"] for x in doc["notes"]] == ["inconclusive", "supported", "inconclusive"]
    assert doc["notes"][1]["window_sec"] == pytest.approx([3.425, 3.425 + 1.25 * SIXTEENTH], abs=2e-3)
    assert doc["alignment"] == res["summary"]["alignment"]


def test_the_notes_are_chosen_as_in_the_voice_mode(tmp_path):
    y = tone(C4, a=0.0, b=9.0, sec=9.0)
    notes = [note(0, C4), note(384, C4, sounding_pitch=C4 - 12), {**note(768, C4), "vel": 0}, note(1152, C4), {**note(1536, C4), "vel": 7}]
    res, doc, _ = ask(tmp_path, y, notes, from_measure=2, to_measure=4, velocities=[12], pitch_mode="written", tick_shift=96)
    assert [(x["pos"], x["pitch"]) for x in doc["notes"]] == [("2:2:0", C4), ("4:2:0", C4)]
    assert doc["inputs"]["mode"] == "accompaniment" and doc["inputs"]["notes"]["skipped"]["silent"] == 1
    assert "소리 없는 음 1개" in res["summary_text"]


def test_a_chord_costs_one_window(tmp_path, monkeypatch):
    from mabiear import support

    seen = []
    levels = support.Projector.levels
    monkeypatch.setattr(support.Projector, "levels", lambda self, x: seen.append(len(x)) or levels(self, x))
    y = tone(C4, a=0, b=70, sec=70.0)                         # longer than one block of the reader
    notes = [note(384 * m, p) for m in range(34) for p in (C4, E4, G4, 72)]
    _, doc, _ = ask(tmp_path, y, notes)
    assert len(seen) == 34 == doc["coverage"]["read"]["windows"] and doc["counts"]["supported"] == 34


# ---------------------------------------------------------------- the words, the arguments, the voice mode

@pytest.fixture(scope="module")
def many(tmp_path_factory):
    """A long part in which every kind of answer occurs."""
    d = tmp_path_factory.mktemp("many")
    left = tone(48, a=0, b=40, sec=40.0) + tone(C4, a=0, b=40, sec=40.0) + tone(G4, a=0, b=40, sec=40.0)
    right = tone(48, a=0, b=40, sec=40.0) - tone(C4, a=0, b=40, sec=40.0) + tone(G4, a=0, b=40, sec=40.0)
    notes = [note(96 * i, p) for i in range(100) for p in (45, C4, E4, G4, A4)] + [note(96 * i, 40, 24) for i in range(20)]
    return ask(d, np.stack([left, right], axis=1), notes)


CORRECTION = re.compile(r"wrong|heard|instead|correct|should|replace|change|error|mistake|absent|틀[리린렸림]|고[치쳐친칠]|바[꾸꿔뀐]|대신|잘못|"
                        r"수정|정정|지우|빼|옮기|들린 음|스코어", re.I)


def test_no_record_and_no_sentence_asks_for_a_change(many):
    from mabiear import support

    res, doc, md = many
    words = [json.dumps(x, ensure_ascii=False) for x in (doc["notes"], doc["coverage"], doc["counts"], doc["limits"], res["summary"]["examples"])]
    words += [res["summary_text"], md, *support.REASON_KO.values(), *support.INCONCLUSIVE, *support.NOT_MEASURED, support.METHOD]
    assert [m.group() for w in words if (m := CORRECTION.search(w))] == []
    for text in (res["summary_text"], md):
        assert support.EVIDENCE_TEXT in text and support.CAUTION_TEXT in text
    assert support.OPEN_TEXT in md
    assert set(support.REASON_KO) == {*support.INCONCLUSIVE, *support.NOT_MEASURED}
    assert {x["disposition"] for x in doc["notes"]} == {"supported", "inconclusive", "not_measured"} == set(support.DISPOSITION_KO)


def test_a_plain_answer_says_how_far_it_goes(tmp_path):
    """The reply is what is read first: the caution stands there also when every note is supported."""
    res, doc, md = ask(tmp_path, tone(C4), [note(0, C4)])
    assert doc["counts"]["supported"] == 1
    said = next(x for x in res["summary_text"].splitlines() if x.startswith("읽는 법: "))
    for part in ("배음", "다른 파트에서 새어 든 소리", "연주되지 않았다는 근거가 아니다", "16분음표", "수십 ms 어긋나면 답이 달라진다", "align", "first_downbeat_sec"):
        assert part in said and part in md
    limit = next(t for t in doc["limits"] if t.startswith("답은 시간 지도가 놓은 음의 시작에 대한 것이다"))
    assert "수십 ms만 어긋나도 답이 달라지고" in limit and "align" in limit and "first_downbeat_sec" in limit and limit in md


def test_the_reply_stays_compact_and_the_file_has_every_note(many):
    res, doc, md = many
    assert doc["schema"] == res["summary"]["schema"] == "mabiear.note_support/1" and len(doc["notes"]) == 520
    assert len(res["summary"]["examples"]) == 6 and len(json.dumps(res, ensure_ascii=False)) < 7000
    assert {x["disposition"] for x in res["summary"]["examples"]} >= {"inconclusive", "supported"}
    assert any(x["cancellation"] for x in res["summary"]["examples"])
    assert len(md.splitlines()) < 90 and "45개만 적었다" in md


def test_a_few_questions_are_answered_in_the_reply(tmp_path):
    res, doc, _ = ask(tmp_path, stereo(tone(C4) + tone(G4)), [note(0, C4), note(0, E4), note(0, G4)])
    assert res["summary"]["examples"] == doc["notes"] and sorted(p.name for p in (tmp_path / "out").iterdir()) == ["n_support.json", "n_support.md"]


UNUSED = {"side_k": 0.3, "range_low": 40, "range_high": 90, "octave_shift": 0, "pyin": False, "repet": True, "transcription": "C:\\none.csv",
          "sections": [{"name": "a", "from_measure": 1, "to_measure": 2}], "transcription_key": "none", "transcription_min_note_sec": 0.2,
          "detail": True}


def test_every_argument_is_used_or_refused_in_this_mode():
    used = {"original_audio", "notes_json", "source", "bpm", "first_downbeat_sec", "time_signature", "measure_offset", "render_meta",
            "align_json", "pitch_mode", "velocities", "tick_shift", "from_measure", "to_measure", "out_dir", "name", "overwrite", "mode", "keep_marked"}
    assert used | set(UNUSED) == set(inspect.signature(server.tool_lead_check).parameters) and not used & set(UNUSED)


@pytest.mark.parametrize("arg", UNUSED)
def test_an_argument_of_the_voice_mode_is_refused(tmp_path, arg):
    with pytest.raises(EarError) as e:
        ask(tmp_path, tone(C4), [note(0, C4)], **{arg: UNUSED[arg]})
    assert e.value.code == "BAD_ARGUMENT" and e.value.details["not_used_in_this_mode"] == [arg] and not (tmp_path / "out").exists()


@pytest.mark.parametrize("kw", [{"mode": "chords"}, {"mode": None}, {"mode": "accompaniment", "source": "drums"}])
def test_an_unknown_mode_or_source_is_refused(tmp_path, kw):
    wav = synth.write_wav(tmp_path / "in" / "a.wav", tone(C4), SR)
    nj = synth.write_json(tmp_path / "n.json", {"notes": [note(0, C4)]})
    with pytest.raises(EarError) as e:
        server.tool_lead_check(str(wav), str(nj), bpm=BPM, first_downbeat_sec=FIRST, out_dir=str(tmp_path / "out"), **kw)
    assert e.value.code == "BAD_ARGUMENT" and not (tmp_path / "out").exists()


def test_the_files_are_guarded_like_those_of_the_voice_mode(tmp_path):
    ask(tmp_path, tone(C4), [note(0, C4)])
    wav, nj = str(tmp_path / "in" / "n.wav"), str(tmp_path / "notes" / "n.json")
    kw = {"bpm": BPM, "first_downbeat_sec": FIRST, "mode": "accompaniment", "name": "n"}
    for code, out in (("EXISTS", tmp_path / "out"), ("PROTECTED_PATH", tmp_path / "in")):
        with pytest.raises(EarError) as e:
            server.tool_lead_check(wav, nj, out_dir=str(out), **kw)
        assert e.value.code == code


def test_the_voice_mode_answers_as_before(tmp_path):
    """Without the argument nothing of the new mode shows: the keys of the reply and of the file are those of the voice mode, and
    naming the mode changes nothing."""
    y = synth.vocal_stem([(0, 1, 67), (1, 1, 69), (2, 1, 71), (3, 1, 72), (4, 2, 74)])
    wav = synth.write_wav(tmp_path / "in" / "v.wav", y)
    nj = synth.write_json(tmp_path / "n.json", {"notes": [note(96 * s, p) for s, p in ((0, 67), (1, 69), (2, 71), (3, 72), (4, 76))]})
    got = []
    for k, kw in (("a", {}), ("b", {"mode": "voice"})):
        out = tmp_path / k
        res = server.tool_lead_check(str(wav), str(nj), source="stem", pyin=False, bpm=120.0, first_downbeat_sec=0.5, out_dir=str(out),
                                     name="v", **kw)
        assert sorted(p.name for p in out.iterdir()) == ["v_leadcheck.json", "v_leadcheck.md"]
        doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
        assert doc["schema"] == "mabiear.lead_check/1" and [x["verdict"] for x in doc["notes"]] == ["agree"] * 4 + ["wrong"]
        assert set(res["summary"]) == {"counts", "timing", "transcription", "warnings", "sections", "wrong", "uncertain", "analysis",
                                       "alignment", "md_path", "elapsed_sec"}
        assert set(doc) == {"schema", "tool", "engine", "created_at", "caution", "inputs", "summary_text", "notes", "summary", "warnings",
                            "wrong", "uncertain", "doubtful", "analysis", "timing_sec", "limits", "alignment"}
        assert set(doc["inputs"]) == {"original_audio", "notes_json", "source", "time_map", "time_map_kind", "pitch_mode", "velocities",
                                      "tick_shift", "from_measure", "to_measure", "side_k", "range_low", "range_high", "octave_shift",
                                      "pyin", "repet", "sections", "notes", "transcription", "transcription_key"}
        for x in (doc, res["summary"]):
            x.pop("created_at", None), x.pop("timing_sec", None), x.pop("elapsed_sec", None), x.pop("md_path", None)
        doc.pop("summary_text")
        got.append((doc, res["summary"]))
    assert got[0] == got[1]


def test_the_tool_list_shows_the_mode():
    import asyncio

    tool = next(t for t in asyncio.run(server.build_server().list_tools()) if t.name == "lead_check")
    assert tool.input_schema["properties"]["mode"] == {"default": "voice", "type": "string"}
    assert "mode 'accompaniment'" in tool.description and "_support.json" in tool.description
    assert "supported/inconclusive/not_measured" in tool.description
