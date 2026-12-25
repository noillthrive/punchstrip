"""loudness_compare: part loudness inside its own mix, ours against the original (synthetic signals only).

The two parts of a side are a 1 kHz sine and a 1 kHz cosine: they are orthogonal over whole blocks and get the same
K-weighting gain, so a part's level inside the mix is exactly 10*log10(b^2 / (a^2 + b^2)) and every expected number
below is closed-form. Measure = 2 s (120 BPM, 4/4), 5 blocks of 400 ms.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

import synth
from mabiear import io, server
from mabiear.io import EarError

SR = synth.SR
BPM = 120.0
MSEC = 4 * 60.0 / BPM
F = 1000.0
ADVICE = "listen and decide"


def lvl(b: float, a: float) -> float:
    """Level of a part of amplitude b inside a mix of that part and an orthogonal part of amplitude a."""
    return 10 * math.log10(b * b / (a * a + b * b))


def track(amps: list[float], phase: float, sr: int = SR, offset: float = 0.0, ratio: float = 1.0,
          tail: float = 0.5) -> np.ndarray:
    """A 1 kHz tone whose amplitude is constant inside each measure; measure k lies at offset + k*MSEC*ratio."""
    n = int(round((offset + len(amps) * MSEC * ratio + tail) * sr))
    t = np.arange(n) / sr
    env = np.zeros(n)
    for k, a in enumerate(amps):
        s0, s1 = int(round((offset + k * MSEC * ratio) * sr)), int(round((offset + (k + 1) * MSEC * ratio) * sr))
        env[s0:s1] = a
    return env * np.sin(2 * np.pi * F * t + phase)


def wav(path: Path, y: np.ndarray, sr: int = SR) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), y.astype(np.float32), sr, subtype="FLOAT")
    return path


def align_json(path: Path, n: int, offset: float = 0.0, ratio: float = 1.0) -> Path:
    ms = [{"measure": k + 1, "render_start_sec": round(k * MSEC, 6), "render_end_sec": round((k + 1) * MSEC, 6),
           "orig_start_sec": round(offset + k * MSEC * ratio, 3), "orig_end_sec": round(offset + (k + 1) * MSEC * ratio, 3)}
          for k in range(n)]
    return synth.write_json(path, {"schema": "mabiear.align/1", "offset_sec": offset, "tempo_ratio": ratio,
                                   "measures": ms})


def make(tmp: Path, ours: dict[str, np.ndarray], orig: dict[str, np.ndarray], n: int, orig_sr: int = SR,
         offset: float = 0.0, ratio: float = 1.0) -> dict:
    d = tmp / "in"
    f = {"ours": {k: wav(d / f"ours_{k}.wav", y) for k, y in ours.items()},
         "orig": {k: wav(d / f"orig_{k}.wav", y, orig_sr) for k, y in orig.items()}}
    files = [{"path": str(p), "tracks": [i + 1], "parts": "all"} for i, p in enumerate(f["ours"].values())]
    f["meta"] = synth.write_json(d / "render.json", synth.meta_for(BPM, n, files=files, split="track"))
    f["align"] = align_json(tmp / "ear" / "a_align.json", n, offset, ratio)
    f["out"] = tmp / "out"
    return f


def pairs_of(f: dict, names: list[str]) -> list[dict]:
    return [{"name": k, "ours": [str(f["ours"][k])], "original": [str(f["orig"][k])]} for k in names]


def run(f: dict, pairs: list[dict], **kw) -> tuple[dict, dict]:
    kw.setdefault("out_dir", str(f["out"]))
    kw.setdefault("overwrite", True)
    res = server.tool_loudness_compare(pairs, str(f["meta"]), str(f["align"]), **kw)
    return res, json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))


def row(sec: dict, pair: str) -> dict:
    return next(p for p in sec["pairs"] if p["pair"] == pair)


def section(doc: dict, name: str) -> dict:
    return next(s for s in doc["sections"] if s["name"] == name)


# ---------------------------------------------------------------- the number itself

@pytest.mark.parametrize("gain_db", [0.0, 6.0, 12.0, -9.0])
def test_known_gain_change_gives_the_known_difference(tmp_path, gain_db):
    """Ours: A and B equal. Original: B is gain_db quieter than A, and the whole original side is 12 dB quieter
    than ours (absolute volume must cancel)."""
    n = 4
    b = 10 ** (-gain_db / 20)
    f = make(tmp_path, {"A": track([0.2] * n, 0.0), "B": track([0.2] * n, math.pi / 2)},
             {"A": track([0.05] * n, 0.0), "B": track([0.05 * b] * n, math.pi / 2)}, n)
    res, doc = run(f, pairs_of(f, ["A", "B"]))
    whole = doc["whole_song"]
    want_b = lvl(1, 1) - lvl(b, 1)
    want_a = lvl(1, 1) - lvl(1, b)
    assert row(whole, "B")["diff_lu"] == pytest.approx(want_b, abs=0.03)
    assert row(whole, "A")["diff_lu"] == pytest.approx(want_a, abs=0.03)
    assert row(whole, "B")["ours_lu"] == pytest.approx(lvl(1, 1), abs=0.03)
    assert row(whole, "B")["original_lu"] == pytest.approx(lvl(b, 1), abs=0.03)
    expect = "ours_louder" if want_b > 6 else ("ours_quieter" if want_b < -6 else "ok")
    assert row(whole, "B")["status"] == expect
    assert doc["schema"] == "mabiear.loudness/1" and doc["tool"] == "loudness_compare"
    assert doc["mix"]["ours"]["kind"] == doc["mix"]["original"]["kind"] == "sum_of_files"


def test_several_files_per_side_are_summed_as_signals_and_the_mix_counts_each_file_once(tmp_path):
    """Ours 'AA' is two in-phase copies of A (twice the amplitude: +6 dB, not +3 dB as summed powers would give);
    the original has one file with 2A. 'all' repeats files that other pairs already use: the mix still counts each
    file once."""
    n = 3
    a, c = track([0.1] * n, 0.0), track([0.2] * n, math.pi / 2)
    f = make(tmp_path, {"A1": a, "A2": a.copy(), "C": c}, {"AA": 2 * a, "C": c}, n)
    o, x = f["ours"], f["orig"]
    pairs = [{"name": "AA", "ours": [str(o["A1"]), str(o["A2"])], "original": [str(x["AA"])]},
             {"name": "C", "ours": [str(o["C"])], "original": [str(x["C"])]},
             {"name": "all", "ours": [str(o["A1"]), str(o["A2"]), str(o["C"])], "original": [str(x["AA"]), str(x["C"])]}]
    res, doc = run(f, pairs)
    w = doc["whole_song"]
    assert row(w, "AA")["ours_lu"] == pytest.approx(lvl(0.2, 0.2), abs=0.03)
    for p in ("AA", "C", "all"):
        assert row(w, p)["diff_lu"] == pytest.approx(0.0, abs=0.03), p
    assert row(w, "all")["ours_lu"] == pytest.approx(0.0, abs=0.03)
    assert len(doc["mix"]["ours"]["files"]) == 3 and len(doc["mix"]["original"]["files"]) == 2


def test_different_sample_rates_and_channel_counts(tmp_path):
    """Ours mono 22050 Hz; original stereo 44100 Hz for A and mono 32000 Hz for B on the same side (resampled to the
    side's highest rate and played on both channels)."""
    n = 3
    d = tmp_path / "in"
    oa = wav(d / "ours_A.wav", track([0.2] * n, 0.0))
    ob = wav(d / "ours_B.wav", track([0.1] * n, math.pi / 2))
    xa = track([0.3] * n, 0.0, sr=44100)
    ra = wav(d / "orig_A.wav", np.stack([xa, xa], axis=1), 44100)
    rb = wav(d / "orig_B.wav", track([0.15] * n, math.pi / 2, sr=32000), 32000)
    files = [{"path": str(oa), "tracks": [1], "parts": "all"}, {"path": str(ob), "tracks": [2], "parts": "all"}]
    meta = synth.write_json(d / "render.json", synth.meta_for(BPM, n, files=files, split="track"))
    al = align_json(tmp_path / "ear" / "a_align.json", n)
    pairs = [{"name": "A", "ours": [1], "original": [str(ra)]}, {"name": "B", "ours": [2], "original": [str(rb)]}]
    res = server.tool_loudness_compare(pairs, str(meta), str(al), out_dir=str(tmp_path / "out"))
    doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
    for p in ("A", "B"):
        assert row(doc["whole_song"], p)["diff_lu"] == pytest.approx(0.0, abs=0.05), p
    assert doc["mix"]["original"]["sample_rate"] == 44100 and doc["mix"]["original"]["channels"] == 2
    assert doc["mix"]["original"]["input_sample_rates"] == [32000, 44100]
    assert doc["mix"]["ours"]["sample_rate"] == SR and doc["mix"]["ours"]["channels"] == 1
    assert doc["inputs"]["pairs"][0]["ours"] == [str(oa)]  # track number resolved through the render meta


def test_offset_and_ratio_of_the_align_file_are_applied(tmp_path):
    """The original plays 1.5 s late and 10 % slower; B is loud in measures 1-2 and quiet in 3-4 on both sides. With
    the align file the two sides agree; reading the original on the render's clock would not."""
    n = 4
    amps_b = [0.2, 0.2, 0.02, 0.02]
    ours = {"A": track([0.2] * n, 0.0), "B": track(amps_b, math.pi / 2)}
    orig = {"A": track([0.2] * n, 0.0, offset=1.5, ratio=1.1), "B": track(amps_b, math.pi / 2, offset=1.5, ratio=1.1)}
    f = make(tmp_path, ours, orig, n, offset=1.5, ratio=1.1)
    secs = [{"name": "loud", "from_measure": 1, "to_measure": 2}, {"name": "quiet", "from_measure": 3, "to_measure": 4}]
    res, doc = run(f, pairs_of(f, ["A", "B"]), sections=secs)
    assert row(section(doc, "quiet"), "B")["ours_lu"] == pytest.approx(lvl(0.02, 0.2), abs=0.05)
    for s in ("loud", "quiet"):
        assert row(section(doc, s), "B")["diff_lu"] == pytest.approx(0.0, abs=0.1), s
    assert section(doc, "quiet")["original_sec"] == [[pytest.approx(1.5 + 2 * MSEC * 1.1, abs=1e-3),
                                                      pytest.approx(1.5 + 4 * MSEC * 1.1, abs=1e-3)]]
    # control: the same audio with an identity align file is measured in the wrong place
    align_json(f["align"], n)
    res2, doc2 = run(f, pairs_of(f, ["A", "B"]), sections=secs)
    assert abs(row(section(doc2, "quiet"), "B")["diff_lu"]) > 3


# ---------------------------------------------------------------- silence, flags, windows

def test_one_sided_silence_is_reported_without_a_number(tmp_path):
    """Measures 1-2 normal; 3-4 our B is silent; 5-6 the original B is 40 dB under A (stem bleed); 7-8 both silent."""
    n = 8
    bleed = 0.2 * 10 ** (-40 / 20)
    f = make(tmp_path, {"A": track([0.2] * n, 0.0), "B": track([0.2, 0.2, 0, 0, 0.2, 0.2, 0, 0], math.pi / 2)},
             {"A": track([0.2] * n, 0.0), "B": track([0.2, 0.2, 0.2, 0.2, bleed, bleed, 0, 0], math.pi / 2)}, n)
    secs = [{"name": "both", "from_measure": 1, "to_measure": 2}, {"name": "ours gone", "from_measure": 3, "to_measure": 4},
            {"name": "bleed", "from_measure": 5, "to_measure": 6}, {"name": "none", "from_measure": 7, "to_measure": 8}]
    res, doc = run(f, pairs_of(f, ["A", "B"]), sections=secs)
    st = {s: row(section(doc, s), "B") for s in ("both", "ours gone", "bleed", "none")}
    assert st["both"]["status"] == "ok" and st["both"]["diff_lu"] == pytest.approx(0, abs=0.05)
    assert st["ours gone"]["status"] == "ours_silent" and st["ours gone"]["diff_lu"] is None
    assert st["ours gone"]["ours_lu"] < -30  # only the K-filter's ring-out after measure 2 is left
    assert st["bleed"]["status"] == "original_silent" and st["bleed"]["diff_lu"] is None
    # the level is still written (the step down from measure 4 rings into the first block: 0.5 LU slack)
    assert st["bleed"]["original_lu"] == pytest.approx(-40, abs=0.5)
    assert st["none"]["status"] == "both_silent" and st["none"]["flag"] is None
    for s in ("ours gone", "bleed"):
        assert st[s]["flag"] == {"kind": st[s]["status"], "advice": ADVICE}
    kinds = {(x["name"], x["status"]) for x in doc["flagged"]}
    assert kinds == {("ours gone", "ours_silent"), ("bleed", "original_silent")}
    assert "편곡 쪽이 거의 안 들림" in res["summary_text"] and "원곡 쪽이 거의 안 들림" in res["summary_text"]
    # the silence rule is a parameter: at -50 LU the bleed is an ordinary (huge) difference
    res2, doc2 = run(f, pairs_of(f, ["A", "B"]), sections=secs, silent_below_lu=-50.0)
    b2 = row(section(doc2, "bleed"), "B")
    assert b2["status"] == "ours_louder" and b2["diff_lu"] == pytest.approx(lvl(1, 1) + 40, abs=0.5)


def shape(n: int, spans: list[tuple[float, float, float]], phase: float = math.pi / 2) -> np.ndarray:
    """The 1 kHz tone of `track` with an amplitude for each (from second, to second, LU under a mix with one part of 0.2)."""
    t = np.arange(int(round((n * MSEC + 0.5) * SR))) / SR
    env = np.zeros(t.size)
    for a, b, lu in spans:
        x = 10 ** (lu / 10)
        env[(t >= a) & (t < b)] = 0.2 * math.sqrt(x / (1 - x))
    return env * np.sin(2 * np.pi * F * t + phase)


STOPPED = {  # measures 5-8 (8 to 16 s) of a part that plays in 1-4 on both sides: (ours, original), LU under the mix
    "the tail of its last note": ([(8, 8.4, -18)], [(8, 16, -34)]),
    "a tail on both sides": ([(8, 8.4, -18)], [(8, 8.8, -26)]),
    "bleed just over the line": ([], [(8, 16, -27)]),
    "bleed on both sides of the line": ([(8, 16, -31)], [(8, 16, -28)]),
    "a sliver of the next note": ([], [(15.975, 16, -3)]),
}
PLAYING = {  # the same place, and the difference is real
    "missing in ours": ([], [(8, 16, -14)], "ours_silent"),
    "soft, and missing in ours": ([], [(8, 16, -22)], "ours_silent"),
    "one short note": ([(12, 12.8, -8)], [], "original_silent"),
    "soft on both sides": ([(8, 16, -27)], [(8, 16, -15)], "ours_quieter"),
}


@pytest.mark.parametrize("swap", [False, True])
@pytest.mark.parametrize("case", [*STOPPED, *PLAYING])
def test_a_part_that_stopped_is_silent_on_both_sides(tmp_path, case, swap):
    """What a stopped part leaves behind is no difference to listen to; a part that plays on one side still is."""
    n, plays = 12, [(0, 8, -3), (16, 24, -3)]
    ours, orig, *status = (STOPPED | PLAYING)[case]
    if swap:
        ours, orig = orig, ours
        status = [{"ours_silent": "original_silent", "original_silent": "ours_silent", "ours_quieter": "ours_louder"}[s] for s in status]
    f = make(tmp_path, {"A": track([0.2] * n, 0.0), "B": shape(n, plays + ours)},
             {"A": track([0.2] * n, 0.0), "B": shape(n, plays + orig)}, n)
    res, doc = run(f, pairs_of(f, ["A", "B"]), window_measures=4)
    got = row(doc["windows"][1], "B")
    s = res["summary"]
    assert [row(w, "B")["status"] for w in (doc["windows"][0], doc["windows"][2])] == ["ok", "ok"]
    if status:
        assert got["status"] == status[0] and [x["name"] for x in doc["flagged"]] == ["5–8"], got
        assert s["flagged_count"] == 1 and s["both_silent"] == [] and s["both_silent_count"] == 0
        assert "양쪽 모두" not in res["summary_text"]
    else:
        assert (got["status"], got["diff_lu"], got["flag"]) == ("both_silent", None, None), got
        assert doc["flagged"] == [] and s["flagged_count"] == 0 and s["both_silent_count"] == 1
        assert [(x["pair"], x["name"], x["kind"]) for x in doc["both_silent"]] == [("B", "5–8", "window_run")]
        assert "양쪽 모두 거의 안 들려 차이 목록에서 뺀 곳(1곳): B 5–8마디" in res["summary_text"]
        assert "기준(±6 LU)을 넘는 곳은 없습니다" in res["summary_text"]


def test_after_the_last_note_of_the_song_nothing_is_a_difference(tmp_path):
    """The mix itself has stopped: more than 40 LU under the song, one part's rest can be most of what is left. A quiet verse
    is music."""
    n = 12
    more, less = 0.2 * 10 ** (-42 / 20), 0.2 * 10 ** (-51 / 20)
    f = make(tmp_path, {"A": track([0.2] * 8 + [more] * 4, 0.0), "B": track([0.2] * 8 + [less] * 4, math.pi / 2)},
             {"A": track([0.2] * 8 + [less] * 4, 0.0), "B": track([0.2] * 8 + [more] * 4, math.pi / 2)}, n)
    res, doc = run(f, pairs_of(f, ["A", "B"]), window_measures=4)
    assert [row(doc["windows"][2], p)["status"] for p in "AB"] == ["both_silent"] * 2 and res["summary"]["flagged_count"] == 0
    b = row(doc["windows"][2], "B")
    assert b["original_lu"] - b["ours_lu"] > 6  # what misled
    soft = 0.2 * 10 ** (-15 / 20)  # 15 LU under the song and 10 dB apart: still a difference
    f = make(tmp_path / "2", {"A": track([0.2] * 8 + [soft] * 4, 0.0), "B": track([0.2] * 8 + [soft * 10 ** -0.5] * 4, math.pi / 2)},
             {"A": track([0.2] * 8 + [soft] * 4, 0.0), "B": track([0.2] * 8 + [soft * 10 ** 0.5] * 4, math.pi / 2)}, n)
    res, doc = run(f, pairs_of(f, ["A", "B"]), window_measures=4)
    assert row(doc["windows"][2], "B")["status"] == "ours_quieter" and res["summary"]["both_silent_count"] == 0


def test_runs_and_sections_that_are_silent_on_both_sides(tmp_path):
    n = 12
    f = make(tmp_path, {"A": track([0.2] * n, 0.0), "B": shape(n, [(0, 8, -3), (8, 8.4, -18)])},
             {"A": track([0.2] * n, 0.0), "B": shape(n, [(0, 8, -3), (8, 24, -33)])}, n)
    _, doc = run(f, pairs_of(f, ["A", "B"]), window_measures=4)
    x, = doc["both_silent"]
    assert (x["name"], x["from_measure"], x["to_measure"], x["ranges"]) == ("5–12", 5, 12, [[5, 12]])
    assert x["ours_heard_lu"] == pytest.approx(-18 - 10 * math.log10(20), abs=0.3)  # one block of the window's twenty
    assert x["original_heard_lu"] == pytest.approx(-33, abs=0.3)
    res, doc = run(f, pairs_of(f, ["A", "B"]), sections=[{"name": "bridge", "from_measure": 5, "to_measure": 8},
                                                         {"name": "verse", "from_measure": 1, "to_measure": 4}])
    assert [(x["pair"], x["name"], x["kind"]) for x in doc["both_silent"]] == [("B", "bridge", "section")]
    assert "B bridge(5–8마디)" in res["summary_text"]


@pytest.mark.parametrize("line, near", [(-30, -24), (-50, -44), (-28, -24), (-24, -24), (-20, -20), (-10, -10), (-80, -74)])
def test_the_room_beside_a_silent_side_follows_the_argument(line, near):
    """6 LU over the line, and never so high that a part one can hear counts as silent."""
    from mabiear.loudness import judge, near_silent

    assert near_silent(line) == near
    none, at = {"part_lufs": None, "mix_lufs": -20.0, "level_lu": None}, lambda v: {"part_lufs": -20.0 + v, "mix_lufs": -20.0, "level_lu": v}
    assert judge(none, at(near), 6, line)[0] == judge(at(near), none, 6, line)[0] == "both_silent"
    assert judge(none, at(near + 0.1), 6, line)[0] == "ours_silent" and judge(at(near + 0.1), none, 6, line)[0] == "original_silent"


def test_windows_merge_neighbours_flagged_the_same_way(tmp_path):
    """Window 2 measures. Our B is 10 dB louder than the original's in measures 3-6 and 10 dB quieter in 7-8."""
    n = 8
    q = 10 ** (-10 / 20)
    ours_b = [0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2 * q, 0.2 * q]
    orig_b = [0.2, 0.2, 0.2 * q, 0.2 * q, 0.2 * q, 0.2 * q, 0.2, 0.2]
    f = make(tmp_path, {"A": track([0.2] * n, 0.0), "B": track(ours_b, math.pi / 2)},
             {"A": track([0.2] * n, 0.0), "B": track(orig_b, math.pi / 2)}, n)
    res, doc = run(f, pairs_of(f, ["A", "B"]), window_measures=2)
    assert [w["name"] for w in doc["windows"]] == ["1–2", "3–4", "5–6", "7–8"]
    runs = [x for x in doc["flagged"] if x["pair"] == "B"]
    assert [(x["from_measure"], x["to_measure"], x["status"]) for x in runs] == [(3, 6, "ours_louder"),
                                                                                  (7, 8, "ours_quieter")]
    assert [w["name"] for w in runs[0]["windows"]] == ["3–4", "5–6"]
    assert runs[0]["diff_lu"] == pytest.approx(lvl(1, 1) - lvl(q, 1), abs=0.05)
    assert all(x["flag"]["advice"] == ADVICE and x["kind"] == "window_run" for x in runs)
    assert "B 3–6마디: +" in res["summary_text"] and "들어 보고 판단" in res["summary_text"]
    # the default is 8-measure windows when no sections are given; with sections there are no windows
    _, d8 = run(f, pairs_of(f, ["A", "B"]))
    assert [w["name"] for w in d8["windows"]] == ["1–8"]
    _, ds = run(f, pairs_of(f, ["A", "B"]), sections=[{"name": "x", "ranges": [[1, 2], [7, 8]]}])
    assert ds["windows"] == [] and section(ds, "x")["measures"] == 4 and len(section(ds, "x")["ours_sec"]) == 2


def test_threshold_parameter(tmp_path):
    n = 3
    b = 10 ** (-7 / 20)  # B 7 dB quieter in the original: difference about +4.9 LU
    f = make(tmp_path, {"A": track([0.2] * n, 0.0), "B": track([0.2] * n, math.pi / 2)},
             {"A": track([0.2] * n, 0.0), "B": track([0.2 * b] * n, math.pi / 2)}, n)
    want = lvl(1, 1) - lvl(b, 1)
    _, d6 = run(f, pairs_of(f, ["A", "B"]), sections=[{"name": "s", "from_measure": 1, "to_measure": 3}])
    assert row(section(d6, "s"), "B")["status"] == "ok" and d6["flagged"] == []
    assert row(section(d6, "s"), "B")["diff_lu"] == pytest.approx(want, abs=0.03)
    res, d4 = run(f, pairs_of(f, ["A", "B"]), sections=[{"name": "s", "from_measure": 1, "to_measure": 3}],
                  threshold_lu=4.0)
    assert row(section(d4, "s"), "B")["status"] == "ours_louder"
    assert [x["pair"] for x in d4["flagged"]] == ["B"] and d4["method"]["threshold_lu"] == 4.0
    assert "±4 LU" in res["summary_text"]
    with pytest.raises(EarError) as e:
        run(f, pairs_of(f, ["A", "B"]), threshold_lu=0.0)
    assert e.value.code == "BAD_ARGUMENT"


def test_mix_file_and_text(tmp_path):
    n = 3
    a, b = track([0.2] * n, 0.0), track([0.2] * n, math.pi / 2)
    f = make(tmp_path, {"A": a, "B": b}, {"A": a, "B": b}, n)
    mix = wav(tmp_path / "mix" / "full.wav", a + b)
    res, doc = run(f, [{"name": "B", "ours": [2], "original": [str(f["orig"]["B"])]}], ours_mix=str(mix),
                   original_mix=str(mix))
    assert doc["mix"]["ours"] == {**doc["mix"]["ours"], "kind": "mix_file", "files": [str(mix)]}
    assert row(doc["whole_song"], "B")["ours_lu"] == pytest.approx(lvl(1, 1), abs=0.03)
    t = res["summary_text"]
    assert "믹스 파일" in t and "곡 전체 B" in t and "모델이 나눈 것" in t
    assert res["summary"]["whole_song"][0]["pair"] == "B" and res["summary"]["mix"]["ours"] == "mix_file"


# ---------------------------------------------------------------- path rules and arguments

def _snapshot(root: Path) -> dict[str, int]:
    out = {}
    for dp, _, fn in os.walk(root):
        for x in fn:
            p = os.path.join(dp, x)
            out[p] = os.stat(p).st_mtime_ns
    return out


def test_refused_calls_change_nothing(tmp_path):
    n = 2
    f = make(tmp_path, {"A": track([0.2] * n, 0.0), "B": track([0.2] * n, math.pi / 2)},
             {"A": track([0.2] * n, 0.0), "B": track([0.2] * n, math.pi / 2)}, n)
    pairs = pairs_of(f, ["A", "B"])
    before = _snapshot(tmp_path)
    bad = [
        (dict(out_dir=str(f["meta"].parent / "sub")), "PROTECTED_PATH"),  # inside the folder of the inputs
        (dict(out_dir="relative\\out"), "BAD_ARGUMENT"),
        (dict(pairs=[{"name": "A", "ours": [str(f["ours"]["A"])]}]), "BAD_ARGUMENT"),
        (dict(pairs=[{"name": "A", "ours": [9], "original": [str(f["orig"]["A"])]}]), "BAD_ARGUMENT"),
        (dict(pairs=[{"name": "A", "ours": [str(f["ours"]["A"])], "original": [str(tmp_path / "nope.wav")]}]),
         "FILE_NOT_FOUND"),
        (dict(pairs=pairs + [dict(pairs[0])]), "BAD_ARGUMENT"),  # the same name twice
        (dict(sections=[{"name": "x", "from_measure": 3, "to_measure": 1}]), "BAD_ARGUMENT"),
        (dict(silent_below_lu=0.0), "BAD_ARGUMENT"),
        (dict(window_measures=-1), "BAD_ARGUMENT"),
    ]
    for kw, code in bad:
        args = dict(pairs=pairs, render_meta=str(f["meta"]), align_json=str(f["align"]), out_dir=str(f["out"]))
        args.update(kw)
        with pytest.raises(EarError) as e:
            server.tool_loudness_compare(**args)
        assert e.value.code == code, (kw, e.value.code)
        assert _snapshot(tmp_path) == before, kw
        assert not f["out"].exists()
    # an existing result is not overwritten without overwrite: true
    res = server.tool_loudness_compare(pairs, str(f["meta"]), str(f["align"]), out_dir=str(f["out"]))
    first = Path(res["out_path"]).read_bytes()
    mtime = os.stat(res["out_path"]).st_mtime_ns
    with pytest.raises(EarError) as e:
        server.tool_loudness_compare(pairs, str(f["meta"]), str(f["align"]), out_dir=str(f["out"]))
    assert e.value.code == "EXISTS"
    assert Path(res["out_path"]).read_bytes() == first and os.stat(res["out_path"]).st_mtime_ns == mtime


def test_protected_folder_is_refused_before_any_work(tmp_path, monkeypatch):
    n = 2
    f = make(tmp_path, {"A": track([0.2] * n, 0.0)}, {"A": track([0.2] * n, 0.0)}, n)
    prot = tmp_path / "protected"
    prot.mkdir()
    monkeypatch.setattr(io.CONFIG, "extra_protect", [prot])
    called = []
    import mabiear.loudness as L
    monkeypatch.setattr(L, "run_loudness", lambda *a, **k: called.append(1))
    with pytest.raises(EarError) as e:
        server.tool_loudness_compare(pairs_of(f, ["A"]), str(f["meta"]), str(f["align"]), out_dir=str(prot / "x"))
    assert e.value.code == "PROTECTED_PATH" and not called and list(prot.iterdir()) == []


def test_silence_rule_units():
    """No block over the gate -> silent; at or below silent_below_lu under the mix -> silent; otherwise a number."""
    from mabiear.loudness import judge, lufs

    assert lufs(np.full(5, 10 ** ((-80 + 0.691) / 10))) == (None, 5, 0)
    v, nb, ng = lufs(np.array([10 ** ((-20 + 0.691) / 10), 10 ** ((-90 + 0.691) / 10)]))
    assert v == pytest.approx(-20) and (nb, ng) == (2, 1)
    assert lufs(np.zeros(0)) == (None, 0, 0)
    ok = {"part_lufs": -20.0, "mix_lufs": -14.0, "level_lu": -6.0}
    none = {"part_lufs": None, "mix_lufs": -14.0, "level_lu": None}
    low = {"part_lufs": -44.0, "mix_lufs": -14.0, "level_lu": -30.0}
    nomix = {"part_lufs": None, "mix_lufs": None, "level_lu": None}
    assert judge(none, ok, 6, -30) == ("ours_silent", None)
    assert judge(ok, low, 6, -30) == ("original_silent", None)  # "at or below" the rule
    assert judge(ok, low, 6, -30.5)[0] == "ours_louder"
    assert judge(none, low, 6, -30) == ("both_silent", None)
    assert judge(nomix, ok, 6, -30) == ("no_data", None)
    assert judge(ok, ok, 6, -30) == ("ok", 0.0)


# ---------------------------------------------------------------- cut runs, merged windows, empty files, short mixes

def tone(segs: list[tuple[float, float, float]], total: float, phase: float, sr: int = SR) -> np.ndarray:
    """A 1 kHz tone of amplitude amp in each (t0, t1, amp) time segment, silent elsewhere, total seconds long."""
    n = int(round(total * sr))
    t = np.arange(n) / sr
    env = np.zeros(n)
    for t0, t1, a in segs:
        env[int(round(t0 * sr)):int(round(t1 * sr))] = a
    return env * np.sin(2 * np.pi * F * t + phase)


def align_times(path: Path, orig: list[tuple[float, float]]) -> Path:
    """An align file whose measure k+1 lies at orig[k] on the original (segmented: jumps between measures allowed)."""
    ms = [{"measure": k + 1, "render_start_sec": round(k * MSEC, 6), "render_end_sec": round((k + 1) * MSEC, 6),
           "orig_start_sec": round(a, 3), "orig_end_sec": round(b, 3)} for k, (a, b) in enumerate(orig)]
    return synth.write_json(path, {"schema": "mabiear.align/1", "mapping_used": "segments", "measures": ms})


def check_flagged(res: dict, doc: dict, threshold: float = 6.0) -> None:
    """The invariant of the flagged list and the text: every item has a status, a number (none for one-sided
    silence) and a direction that agree; no flagged window or section is dropped; every text line agrees."""
    for x in doc["flagged"]:
        st, d = x["status"], x["diff_lu"]
        assert st in ("ours_louder", "ours_quieter", "ours_silent", "original_silent"), x
        assert x["flag"] == {"kind": st, "advice": ADVICE}, x
        if st == "ours_louder":
            assert d is not None and d > threshold, x
        elif st == "ours_quieter":
            assert d is not None and d < -threshold, x
        else:
            assert d is None, x
        if d is not None:
            assert d == pytest.approx(x["ours_lu"] - x["original_lu"], abs=0.02), x
        if x["kind"] == "window_run":
            assert x["status_of_merged_span"] == st, x
    covered = {(x["pair"], w["name"]) for x in doc["flagged"] if x["kind"] == "window_run" for w in x["windows"]}
    for w in doc["windows"]:
        for p in w["pairs"]:
            if p["flag"]:
                assert (p["pair"], w["name"]) in covered, (p["pair"], w["name"])
    secs = {(x["pair"], x["name"]) for x in doc["flagged"] if x["kind"] == "section"}
    for s in doc["sections"]:
        for p in s["pairs"]:
            assert bool(p["flag"]) == ((p["pair"], s["name"]) in secs), (p["pair"], s["name"])
    shown = [x for x in doc["flagged"] if not x.get("same_as_whole_song")]
    import re
    lines = [ln for ln in res["summary_text"].splitlines() if ln.startswith("· ") and not ln.startswith("· 곡 전체")]
    assert len(lines) == min(len(shown), 100), (lines, shown)
    for ln, x in zip(lines, shown):
        m = re.search(r": ([+-]\d+\.\d) LU, (편곡이 더 큼|편곡이 더 작음) — 들어 보고 판단$", ln)
        if x["status"] in ("ours_louder", "ours_quieter"):
            assert m, ln
            assert (float(m.group(1)) > 0) == (m.group(2) == "편곡이 더 큼") == (x["status"] == "ours_louder"), ln
            assert float(m.group(1)) == pytest.approx(x["diff_lu"], abs=0.051), ln
        else:
            assert m is None and "거의 안 들림" in ln and " LU," not in ln, ln
        assert x["pair"] in ln and "들어 보고 판단" in ln and "fix" not in ln.lower()


def test_segmented_align_cuts_runs_on_each_side(tmp_path):
    """Our 8 measures are contiguous; on the original, measures 1-4 and 5-8 are 16 s apart (a skipped part
    whose A is loud and B silent), or swapped (5-8 come first). Every aligned measure has the same audio on both
    sides, so the true difference is 0 everywhere; the skipped audio must never be measured."""
    n = 8
    ours = {"A": track([0.2] * n, 0.0), "B": track([0.2] * n, math.pi / 2)}
    for case, times, segs_a, segs_b in [
        ("forward", [(k * MSEC, (k + 1) * MSEC) for k in range(4)] + [(24 + k * MSEC, 24 + (k + 1) * MSEC) for k in range(4)],
         [(0, 8, 0.2), (8, 24, 1.0), (24, 32, 0.2)], [(0, 8, 0.2), (24, 32, 0.2)]),
        ("backward", [(16 + k * MSEC, 16 + (k + 1) * MSEC) for k in range(4)] + [(k * MSEC, (k + 1) * MSEC) for k in range(4)],
         [(0, 8, 0.2), (8, 16, 1.0), (16, 24, 0.2)], [(0, 8, 0.2), (16, 24, 0.2)]),
    ]:
        d = tmp_path / case
        orig = {"A": tone(segs_a, 32.5, 0.0), "B": tone(segs_b, 32.5, math.pi / 2)}
        f = make(d, ours, orig, n)
        align_times(f["align"], times)
        res, doc = run(f, pairs_of(f, ["A", "B"]), window_measures=8,
                       sections=[{"name": "across", "from_measure": 3, "to_measure": 6}])
        w = doc["whole_song"]
        want = [[0.0, 8.0], [24.0, 32.0]] if case == "forward" else [[16.0, 24.0], [0.0, 8.0]]
        assert w["original_sec"] == want, case
        assert w["ours_sec"] == [[0.0, 16.0]], case
        for p in ("A", "B"):
            assert row(w, p)["status"] == "ok" and row(w, p)["diff_lu"] == pytest.approx(0.0, abs=0.1), (case, p)
            assert row(section(doc, "across"), p)["diff_lu"] == pytest.approx(0.0, abs=0.1), (case, p)
            assert row(doc["windows"][0], p)["status"] == "ok", (case, p)
        assert len(section(doc, "across")["original_sec"]) == 2 and len(section(doc, "across")["ours_sec"]) == 1
        assert doc["flagged"] == [], case


# three windows of 2 measures (10 blocks each) built so that the merged span disagrees with its windows
MERGE_CASES = {
    # both windows ours_quieter about -22 LU; B sounds in one block of window 1 only, and window 1's mix is loud:
    # as one span our B falls to about -31 LU under its mix (ours_silent) -> the run vanished from flagged
    "quieter_becomes_silent": (
        {"A": [(0, 4, 1.0), (4, 8, 0.173), (8, 12, 0.2)], "B": [(0, 0.4, 0.056), (4, 8, 0.0097), (8, 12, 0.2)]},
        {"A": [(0, 12, 0.2)], "B": [(0, 12, 0.2)]}),
    # both windows ours_louder (+8, +15); our mix is loud in window 1, the original's in window 2: as one span the
    # difference is about -2 LU, which was printed as "-2 LU, 편곡이 더 큼"
    "louder_becomes_ok": (
        {"A": [(0, 4, 1.0), (4, 8, 0.03), (8, 12, 0.2)], "B": [(0, 4, 0.1), (4, 8, 0.03), (8, 12, 0.2)]},
        {"A": [(0, 4, 0.03), (4, 8, 1.0), (8, 12, 0.2)], "B": [(0, 4, 0.0012), (4, 8, 0.126), (8, 12, 0.2)]}),
    # both windows ours_silent (no block in window 1; -31 LU in window 2); as one span our B is about -28 LU
    # (audible), and the old run kept "ours_silent" with a number
    "silent_becomes_audible": (
        {"A": [(0, 4, 0.01), (4, 8, 1.0), (8, 12, 0.2)], "B": [(4, 8, 0.028), (8, 12, 0.2)]},
        {"A": [(0, 12, 0.2)], "B": [(0, 12, 0.2)]}),
}


@pytest.mark.parametrize("case", sorted(MERGE_CASES))
def test_merged_windows_never_contradict_or_vanish(tmp_path, case):
    """A merged run is kept only when its own re-measured status is the status of its windows; otherwise
    each window is listed on its own, with its own number."""
    n = 6
    ours_s, orig_s = MERGE_CASES[case]
    ours = {k: tone(v, 12.5, 0.0 if k == "A" else math.pi / 2) for k, v in ours_s.items()}
    orig = {k: tone(v, 12.5, 0.0 if k == "A" else math.pi / 2) for k, v in orig_s.items()}
    f = make(tmp_path, ours, orig, n)
    res, doc = run(f, pairs_of(f, ["A", "B"]), window_measures=2, top_n=100)
    wins = {w["name"]: row(w, "B") for w in doc["windows"]}
    st1, st2 = wins["1–2"]["status"], wins["3–4"]["status"]
    assert st1 == st2 and st1 in ("ours_louder", "ours_quieter", "ours_silent"), (st1, st2)  # the case is built right
    merged = server.tool_loudness_compare(pairs_of(f, ["A", "B"]), str(f["meta"]), str(f["align"]),
                                          out_dir=str(tmp_path / "o2"), overwrite=True,
                                          sections=[{"name": "m", "from_measure": 1, "to_measure": 4}])
    mdoc = json.loads(Path(merged["out_path"]).read_text(encoding="utf-8"))
    assert row(section(mdoc, "m"), "B")["status"] != st1  # ... and the merged span really disagrees
    b = sorted((x["from_measure"], x["to_measure"], x["status"]) for x in doc["flagged"] if x["pair"] == "B")
    assert b == [(1, 2, st1), (3, 4, st1)]
    check_flagged(res, doc)


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 4, 5, 9, 26])  # 9 and 26: runs whose own status differs from their windows'
def test_flagged_invariant_over_varied_windows(tmp_path, seed):
    """The same invariant over random synthetic songs: 12 measures, windows of 2 and 3, amplitudes per measure
    drawn from silence to full scale on both sides, mix levels moving independently on each side."""
    rng = np.random.default_rng(seed)
    n = 12
    levels = np.array([0.0, 0.001, 0.01, 0.03, 0.1, 0.3, 1.0])

    def amps():
        return [float(x) for x in rng.choice(levels, n)]

    ours = {"A": track([max(a, 0.01) for a in amps()], 0.0), "B": track(amps(), math.pi / 2)}
    orig = {"A": track([max(a, 0.01) for a in amps()], 0.0), "B": track(amps(), math.pi / 2)}
    f = make(tmp_path, ours, orig, n)
    for size in (2, 3):
        res, doc = run(f, pairs_of(f, ["A", "B"]), window_measures=size, top_n=100,
                       sections=[{"name": "s1", "from_measure": 1, "to_measure": 5},
                                 {"name": "s2", "ranges": [[2, 3], [8, 11]]}])
        check_flagged(res, doc)


def test_empty_and_very_short_audio_files_count_as_silence(tmp_path):
    """Our B is a 0-frame file and our C a 100-frame file of zeros: both are our part being silent, not a
    crash. A 0-frame file on the original side is the original's part being silent."""
    n = 3
    a = track([0.2] * n, 0.0)
    f = make(tmp_path, {"A": a, "B": np.zeros(0), "C": np.zeros(100)},
             {"A": a, "B": track([0.2] * n, math.pi / 2), "C": track([0.2] * n, math.pi / 2)}, n)
    assert sf.info(str(f["ours"]["B"])).frames == 0
    res, doc = run(f, pairs_of(f, ["A", "B", "C"]))
    w = doc["whole_song"]
    assert row(w, "B")["status"] == "ours_silent" and row(w, "B")["diff_lu"] is None
    assert row(w, "C")["status"] == "ours_silent"
    assert row(w, "A")["status"] in ("ok", "ours_louder")
    check_flagged(res, doc)
    empty = wav(tmp_path / "in" / "orig_empty.wav", np.zeros(0))
    res2, doc2 = run(f, [{"name": "A", "ours": [str(f["ours"]["A"])], "original": [str(f["orig"]["A"])]},
                         {"name": "E", "ours": [str(f["ours"]["C"])], "original": [str(empty)]}])
    assert row(doc2["whole_song"], "E")["status"] == "both_silent"
    # every file of one side empty: no mix to measure against -> no_data, still no crash
    g = make(tmp_path / "g", {"A": np.zeros(0)}, {"A": a}, n)
    res3, doc3 = run(g, pairs_of(g, ["A"]))
    assert row(doc3["whole_song"], "A")["status"] == "no_data"
    assert "구간이 너무 짧거나 믹스가 무음" in res3["summary_text"]


def test_text_under_a_flagged_whole_song_and_multi_range_sections(tmp_path):
    """(a) The whole-song row is flagged and nothing else: the text must not say that nothing exceeds the
    threshold. (b) A section of several ranges is printed with its ranges, and the compact reply carries them."""
    n = 4
    f = make(tmp_path, {"A": track([0.2] * n, 0.0), "B": track([0.2] * n, math.pi / 2)},
             {"A": track([0.2] * n, 0.0), "B": track([0.05] * n, math.pi / 2)}, n)
    res, doc = run(f, pairs_of(f, ["A", "B"]))
    assert row(doc["whole_song"], "B")["status"] == "ours_louder"
    t = res["summary_text"]
    assert "기준(±6 LU)을 넘는 곳은 없습니다." not in t.replace("곡 전체 외에 따로 기준", "")
    assert "곡 전체 외에 따로 기준(±6 LU)을 넘는 곳은 없습니다." in t
    n = 8
    q = 0.2 * 10 ** (-12 / 20)
    g = make(tmp_path / "g", {"A": track([0.2] * n, 0.0), "B": track([0.2] * n, math.pi / 2)},
             {"A": track([0.2] * n, 0.0), "B": track([q, q, 0.2, 0.2, 0.2, 0.2, q, q], math.pi / 2)}, n)
    res2, doc2 = run(g, pairs_of(g, ["A", "B"]), sections=[{"name": "chorus", "ranges": [[1, 2], [7, 8]]}])
    assert "chorus(1–2, 7–8마디)" in res2["summary_text"]
    assert "chorus(1–8마디)" not in res2["summary_text"]
    fl = [x for x in res2["summary"]["flagged"] if x["pair"] == "B"]
    assert fl and fl[0]["ranges"] == [[1, 2], [7, 8]]
    check_flagged(res2, doc2)
    # no flag at all: the plain sentence
    h = make(tmp_path / "h", {"A": track([0.2] * 3, 0.0)}, {"A": track([0.2] * 3, 0.0)}, 3)
    res3, _ = run(h, pairs_of(h, ["A"]))
    assert "\n기준(±6 LU)을 넘는 곳은 없습니다." in res3["summary_text"]


def test_a_mix_file_shorter_than_the_measured_span_is_refused(tmp_path):
    """A mix file that ends more than one 400 ms block before the measured span ends is refused
    (BAD_ARGUMENT, nothing written); one that ends within one block of it is used."""
    n = 4  # 8 s of measures; the part files run 0.5 s longer
    a, b = track([0.2] * n, 0.0), track([0.2, 0.2, 0.05, 0.05], math.pi / 2)
    f = make(tmp_path, {"A": a, "B": b}, {"A": a, "B": b}, n)
    full = a + b
    short = wav(tmp_path / "mix" / "short.wav", full[:int(2.0 * SR)])
    edge = wav(tmp_path / "mix" / "edge.wav", full[:int(7.7 * SR)])
    pairs = pairs_of(f, ["A", "B"])
    for arg in ("ours_mix", "original_mix"):
        with pytest.raises(EarError) as e:
            run(f, pairs, **{arg: str(short)})
        assert e.value.code == "BAD_ARGUMENT" and e.value.details.get("arg") == arg, arg
        assert not f["out"].exists()
    # the measured span can be narrowed to what the mix covers
    res, doc = run(f, pairs, ours_mix=str(short), to_measure=1)
    assert doc["whole_song"]["to_measure"] == 1
    res, doc = run(f, pairs, ours_mix=str(edge), original_mix=str(edge))
    assert row(doc["whole_song"], "B")["diff_lu"] == pytest.approx(0.0, abs=0.05)


# ---------------------------------------------------------------- nothing compared is not "nothing is wrong"

NOTHING_OVER = "을 넘는 곳은 없습니다"
SAME = track([0.2] * 12, 0.0)


def _counts(res: dict, doc: dict) -> tuple[int, int]:
    """The two numbers of the reply, which are those of the file and what the rows say."""
    rows = [p for sec in [doc["whole_song"], *doc["sections"], *doc["windows"]] for p in sec["pairs"]]
    got = (res["summary"]["places"], res["summary"]["compared_places"])
    assert got == (doc["places"], doc["compared_places"])
    assert got == (len(rows), sum(p["status"] not in ("both_silent", "no_data") for p in rows))
    return got


def test_when_every_pair_is_silent_the_text_does_not_say_that_all_is_well(tmp_path):
    """Only part B is given, silent on both sides of a mix that plays."""
    f = make(tmp_path, {"A": SAME, "B": SAME * 0.001}, {"A": SAME, "B": SAME * 0.001}, 12)
    res, doc = run(f, pairs_of(f, ["B"]), window_measures=4, ours_mix=str(f["ours"]["A"]), original_mix=str(f["orig"]["A"]))
    assert row(doc["whole_song"], "B")["status"] == "both_silent" and _counts(res, doc) == (4, 0)
    assert NOTHING_OVER not in res["summary_text"]
    assert "비교한 곳이 없습니다" in res["summary_text"] and "알 수 없습니다" in res["summary_text"]


def test_when_one_side_has_no_sound_at_all_nothing_was_compared(tmp_path):
    f = make(tmp_path, {"A": SAME}, {"A": SAME * 0}, 12)
    res, doc = run(f, pairs_of(f, ["A"]), window_measures=4)
    assert row(doc["whole_song"], "A")["status"] == "no_data" and _counts(res, doc) == (4, 0)
    assert NOTHING_OVER not in res["summary_text"] and "비교한 곳이 없습니다" in res["summary_text"]
    assert [(x["name"], x["kind"]) for x in res["summary"]["no_data"]] == [("1–12", "window_run")]


def test_windows_silent_on_both_sides_are_named_when_the_whole_song_is_not(tmp_path):
    """B plays at -25 LU in turns: on one side in measures 1-4 and 9-12, on the other in 5-8. Every window is silent on both
    sides, the run of them covers the whole song, and the row of the whole song says 'ok'."""
    ours, orig = shape(12, [(0, 8, -25), (16, 24, -25)]), shape(12, [(8, 16, -25)])
    f = make(tmp_path, {"A": SAME, "B": ours}, {"A": SAME, "B": orig}, 12)
    res, doc = run(f, pairs_of(f, ["A", "B"]), window_measures=4)
    assert row(doc["whole_song"], "B")["status"] == "ok"
    assert [(x["pair"], x["name"]) for x in doc["both_silent"]] == [("B", "1–12")]
    assert "B 1–12마디" in res["summary_text"]
    assert _counts(res, doc) == (8, 5) and "8곳 중 5곳을 비교했고, 그 가운데 기준(±6 LU)을 넘는 곳은 없습니다." in res["summary_text"]


def test_a_section_of_two_ends_is_named_although_it_spans_the_whole_song(tmp_path):
    b = shape(12, [(4, 20, -3)])
    f = make(tmp_path, {"A": SAME, "B": b}, {"A": SAME, "B": b}, 12)
    res, doc = run(f, pairs_of(f, ["A", "B"]), sections=[{"name": "ends", "ranges": [[1, 2], [11, 12]]}])
    assert row(doc["whole_song"], "B")["status"] == "ok" and [x["name"] for x in doc["both_silent"]] == ["ends"]
    assert "B ends(1–2, 11–12마디)" in res["summary_text"] and _counts(res, doc) == (4, 3)


def test_places_without_a_measurement_are_listed(tmp_path):
    """A section outside the measured range, and windows after the original's last sound: they had no line and no list."""
    end = tone([(0, 15.5, 0.2)], 24.5, 0.0)
    f = make(tmp_path, {"A": SAME}, {"A": end}, 12)
    res, doc = run(f, pairs_of(f, ["A"]), window_measures=2, sections=[{"name": "coda", "ranges": [[20, 24]]}])
    assert [(x["name"], x["from_measure"], x["to_measure"], x["kind"]) for x in doc["no_data"]] == \
        [("coda", None, None, "section"), ("9–12", 9, 12, "window_run")]
    s = res["summary"]
    assert s["no_data"] == doc["no_data"] and s["no_data_count"] == 2 and _counts(res, doc) == (8, 5)
    line = next(x for x in res["summary_text"].splitlines() if x.startswith("재지 못한 곳(2곳"))
    assert "coda(20–24마디), 9–12마디" in line and "None" not in res["summary_text"]
    assert "8곳 중 5곳을 비교했고, 그 가운데 기준" in res["summary_text"]
    res, doc = run(f, pairs_of(f, ["A"]), to_measure=8, window_measures=4)
    assert doc["no_data"] == [] and "재지 못한" not in res["summary_text"] and "\n기준(±6 LU)을 넘는" in res["summary_text"]


@pytest.mark.parametrize("loud", [False, True])
def test_when_only_the_whole_song_was_measured_the_text_says_so(tmp_path, loud):
    f = make(tmp_path, {"A": SAME, "B": track([0.2] * 12, math.pi / 2)},
             {"A": SAME, "B": track([0.05 if loud else 0.2] * 12, math.pi / 2)}, 12)
    res, doc = run(f, pairs_of(f, ["A", "B"]), window_measures=0)
    assert row(doc["whole_song"], "B")["status"] == ("ours_louder" if loud else "ok") and _counts(res, doc) == (2, 2)
    assert "곡 전체만 쟀습니다" in res["summary_text"]
    assert "곡 전체 외에 따로" not in res["summary_text"]


def test_a_flagged_whole_song_with_nothing_else_compared(tmp_path):
    """The section lies after the original's last sound, so 'nowhere else is over the limit' would rest on nothing."""
    f = make(tmp_path, {"A": SAME, "B": track([0.2] * 12, math.pi / 2)},
             {"A": tone([(0, 15.5, 0.2)], 24.5, 0.0), "B": tone([(0, 15.5, 0.04)], 24.5, math.pi / 2)}, 12)
    res, doc = run(f, pairs_of(f, ["A", "B"]), sections=[{"name": "end", "ranges": [[9, 12]]}])
    assert row(doc["whole_song"], "B")["status"] == "ours_louder" and _counts(res, doc) == (4, 2)
    assert NOTHING_OVER not in res["summary_text"] and "곡 전체 외에는 비교한 곳이 없습니다" in res["summary_text"]


@pytest.mark.parametrize("size, gap", [(4, ["5–8"]), (2, ["5–8"]), (1, ["5–8"]), (3, []), (8, [])])
def test_measures_the_align_file_lacks_are_named_by_their_own_numbers(tmp_path, size, gap):
    """The align file has measures 1-4 and 9-12. A window with none of them still has bar numbers of its own; next to it B
    is louder in ours (1-4) and silent on both sides (9-12), and those lists name measures too."""
    f = make(tmp_path, {"A": SAME, "B": tone([(0, 15.5, 0.2)], 24.5, math.pi / 2)},
             {"A": SAME, "B": tone([(0, 15.5, 0.04)], 24.5, math.pi / 2)}, 12)
    al = json.loads(f["align"].read_text(encoding="utf-8"))
    al["measures"] = [m for m in al["measures"] if not 5 <= m["measure"] <= 8]
    synth.write_json(f["align"], al)
    res, doc = run(f, pairs_of(f, ["A", "B"]), window_measures=size, top_n=100)
    assert "None" not in res["summary_text"]
    assert [x["name"] for x in doc["no_data"]] == gap and [x["ranges"] for x in doc["no_data"]] == [[[5, 8]]] * len(gap)
    assert all((x["from_measure"], x["to_measure"]) == (None, None) for x in doc["no_data"])  # none of them was measured
    assert ("5–8마디" in res["summary_text"].split("재지 못한 곳")[-1]) == bool(gap)
    assert doc["flagged"] and doc["both_silent"]
    for x in doc["flagged"] + doc["both_silent"]:
        assert None not in (x["from_measure"], x["to_measure"], *x["ranges"][0]) and "None" not in x["name"], x


def test_a_gap_and_a_silent_mix_after_it_are_one_place(tmp_path):
    """Measures 5-8 are not in the align file and the original has stopped before measure 9."""
    f = make(tmp_path, {"A": SAME}, {"A": tone([(0, 7.5, 0.2)], 24.5, 0.0)}, 12)
    al = json.loads(f["align"].read_text(encoding="utf-8"))
    al["measures"] = [m for m in al["measures"] if not 5 <= m["measure"] <= 8]
    synth.write_json(f["align"], al)
    res, doc = run(f, pairs_of(f, ["A"]), window_measures=2)
    x, = doc["no_data"]
    assert (x["name"], x["ranges"], x["from_measure"], x["to_measure"]) == ("5–12", [[5, 12]], 9, 12)
    assert "무음): 5–12마디" in res["summary_text"]
