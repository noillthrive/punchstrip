"""lead_check, the time side: a note that agrees in pitch but is late, early, held too long, slid into or attacked again
where the voice holds one sound (synthetic audio only)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pytest

import synth
from mabiear import leadtiming as lt
from mabiear import server

SR = synth.SR
Q = 0.5                                                     # a quarter at 120 bpm; a 16th is 125 ms, half of it 62 ms
FIRST = 0.5
LINE = [67, 69, 71, 72, 74, 72, 71, 69, 67, 71, 74, 72, 69, 67]


def at(i: float) -> float:
    return FIRST + i * Q


def sing(knots, sr=SR, amp=0.3, partials=(1.0, 0.5, 0.33, 0.25, 0.2, 0.17, 0.14, 0.12), vibrato=0.0, level=None):
    """One unbroken voice through (second, midi) knots; level = [(second, gain), ...]."""
    t0, t1 = knots[0][0], knots[-1][0]
    t = t0 + np.arange(int((t1 - t0) * sr)) / sr
    m = np.interp(t, [a for a, _ in knots], [b for _, b in knots]) + vibrato * np.sin(2 * np.pi * 5.5 * (t - t0))
    ph = 2 * np.pi * np.cumsum(440.0 * 2 ** ((m - 69) / 12)) / sr
    y = sum(a * np.sin((k + 1) * ph) for k, a in enumerate(partials))
    env = np.minimum(1, (t - t0) / 0.02) * np.minimum(1, np.maximum(0, (t1 - t) / 0.02))
    if level:
        env = env * np.interp(t, [a for a, _ in level], [b for _, b in level])
    return t0, amp * y * env


def stem(path: Path, voices, sec: float = 9.0) -> Path:
    y = 1e-3 * np.random.default_rng(1).standard_normal(int(sec * SR))
    for t0, x in voices:
        a = int(round(t0 * SR))
        y[a:a + x.size] += x
    return synth.write_wav(path, y.astype(np.float32))


def held(i: int, p: float, on: float = 0.0, off: float = 0.48, **kw):
    return sing([(at(i) + on, p), (at(i) + off, p)], **kw)


def line(change: dict | None = None, delay: float = 0.0, **kw):
    """The clean part; change = {index: [voices]} replaces the voices of single notes."""
    out = []
    for i, p in enumerate(LINE):
        out += (change or {}).get(i) or [held(i, p, delay, 0.48 + delay, **kw)]
    return out


def score(path: Path, change: dict | None = None) -> Path:
    """The clean part as a score; change = {index: [(tick inside the beat, len, pitch), ...]}."""
    ns = []
    for i, p in enumerate(LINE):
        ns += [{"tick": i * 96 + k, "len": n, "pitch": q, "vel": 12, "sounding_pitch": q, "silent": False}
               for k, n, q in (change or {}).get(i, [(0, 96, p)])]
    return synth.write_json(path, {"track": 1, "part": "melody", "notes": ns})


def check(d: Path, voices, notes_change=None, **kw):
    wav, nj = stem(d / "in" / "v.wav", voices), score(d / "in" / "n.json", notes_change)
    (d / "out").mkdir(exist_ok=True)
    kw.setdefault("source", "stem")
    res = server.tool_lead_check(str(wav), str(nj), pyin=False, bpm=120.0, first_downbeat_sec=FIRST,
                                 out_dir=str(d / "out"), name="t", overwrite=True, **kw)
    return res, json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))


def flags(doc) -> dict:
    return {x["index"] - 1: x["timing"]["flags"] for x in doc["notes"] if x["timing"]["flags"]}


REPEAT = {5: [(0, 48, 72), (48, 48, 72)]}                   # the held note 5 written as two


def test_a_clean_part_has_no_flag(tmp_path):
    res, doc = check(tmp_path, line())
    assert flags(doc) == {} and doc["doubtful"] == []
    assert res["summary"]["counts"] == {"agree": 14, "wrong": 0, "uncertain": 0, "notes": 14}
    tm = res["summary"]["timing"]
    assert tm["measured"] and tm["agree_doubtful"] == 0 and tm["agree_not_measured"] == 0
    assert abs(tm["constant_offset_ms"]) <= 10


def test_vibrato_is_not_a_change_of_pitch(tmp_path):
    _, doc = check(tmp_path, line(vibrato=0.8))
    assert flags(doc) == {} and abs(doc["analysis"]["timing"]["tuning_cents"]) <= 10


def test_a_voice_between_two_keys_is_measured_at_its_own_tuning(tmp_path):
    voices = [sing([(at(i), p + 0.4), (at(i) + 0.48, p + 0.4)]) for i, p in enumerate(LINE)]
    _, doc = check(tmp_path, voices)
    assert flags(doc) == {} and doc["analysis"]["timing"]["tuning_cents"] == pytest.approx(40, abs=5)


def test_a_tone_150_ms_late_is_flagged_late_and_still_agrees(tmp_path):
    _, doc = check(tmp_path, line({5: [held(5, 72, 0.15)]}))
    assert flags(doc) == {5: ["late"]}
    x = doc["notes"][5]
    assert x["verdict"] == "agree" and x["timing"]["arrival_ms"] == pytest.approx(150, abs=20)
    assert [d["index"] for d in doc["doubtful"]] == [6]


def test_the_voice_still_on_the_note_before_is_late_not_a_slide(tmp_path):
    _, doc = check(tmp_path, line({4: [sing([(at(4), 74), (at(5) + 0.15, 74), (at(5) + 0.16, 72), (at(5) + 0.48, 72)])],
                                   5: [(0.0, np.zeros(1))]}))
    assert flags(doc) == {5: ["late"]}


@pytest.mark.parametrize("delay", [0.15, -0.1])
def test_a_whole_part_off_by_a_constant_has_no_flag(tmp_path, delay):
    res, doc = check(tmp_path, line(delay=delay))
    assert flags(doc) == {}
    assert res["summary"]["timing"]["constant_offset_ms"] == pytest.approx(1000 * delay, abs=15)
    # one late note inside the late part is still seen
    _, doc = check(tmp_path, line({5: [held(5, 72, delay + 0.15, 0.48 + delay)]}, delay=delay))
    assert flags(doc) == {5: ["late"]}


def test_a_voice_ahead_of_its_note_is_flagged_early(tmp_path):
    _, doc = check(tmp_path, line({4: [held(4, 74, 0.0, 0.33)], 5: [held(5, 72, -0.15)]}))
    assert flags(doc) == {4: ["overhang"], 5: ["early"]}
    assert doc["notes"][5]["timing"]["arrival_ms"] == pytest.approx(-150, abs=20)


def test_a_note_300_ms_past_the_tone_is_flagged_overhang(tmp_path):
    _, doc = check(tmp_path, line({6: [held(6, 71, 0.0, 0.2)]}))
    assert flags(doc) == {6: ["overhang"]}
    assert doc["notes"][6]["timing"]["overhang_ms"] == pytest.approx(300, abs=25)


def test_the_end_is_judged_by_where_the_voice_goes(tmp_path):
    """100 ms before the end: a move to another pitch is flagged (more than half a 16th), a fade to silence is not (less
    than a whole one)."""
    _, doc = check(tmp_path, line({6: [held(6, 71, 0.0, 0.4)]}))
    assert flags(doc) == {}
    _, doc = check(tmp_path, line({6: [sing([(at(6), 71), (at(6) + 0.39, 71), (at(6) + 0.40, 74), (at(6) + 0.5, 74)])]}))
    assert flags(doc) == {6: ["overhang"]}


@pytest.mark.parametrize("before", [74, 70])
def test_a_glide_from_two_semitones_below_is_flagged_start_pitch(tmp_path, before):
    """Also when the glide starts from the pitch of the note before it."""
    glide = [sing([(at(5), 70), (at(5) + 0.2, 72), (at(5) + 0.48, 72)])]
    _, doc = check(tmp_path, line({4: [held(4, before)], 5: glide}), {4: [(0, 96, before)]})
    assert flags(doc) == {5: ["start_pitch"]}
    x = doc["notes"][5]["timing"]
    assert x["start_other_ms"] > 62 and x["start_other_semitones"] < -0.6


def test_a_neighbour_note_written_as_one_is_named(tmp_path):
    _, doc = check(tmp_path, line({5: [sing([(at(5), 70), (at(5) + 0.13, 70), (at(5) + 0.14, 72), (at(5) + 0.48, 72)])]}))
    assert flags(doc) == {5: ["start_pitch"]}
    assert doc["notes"][5]["timing"]["start_other_note"] == "A#4"


def test_a_second_attack_inside_one_sound_is_flagged(tmp_path):
    _, doc = check(tmp_path, line(vibrato=0.3), REPEAT)
    assert flags(doc) == {6: ["extra_attack"]}


def test_a_repeated_note_the_voice_marks_is_not_flagged(tmp_path):
    mid = at(5.5)
    gap = [held(5, 72, 0.0, 0.22), held(5, 72, 0.26)]
    dip = [held(5, 72, level=[(mid - 0.04, 1), (mid, 0.3), (mid + 0.04, 1)])]
    bright, dark = (1, .2, .1, .4, .5, .4, .1, .05), (1, .7, .1, .03, .02, .02, .01, .01)
    vowel = [sing([(at(5), 72), (mid + 0.02, 72)], partials=bright), sing([(mid, 72), (at(5) + 0.48, 72)], partials=dark)]
    for case in (gap, dip, vowel):
        _, doc = check(tmp_path, line({5: case}), REPEAT)
        assert flags(doc) == {}, doc["notes"][6]["timing"]


def test_the_limit_follows_the_tempo(tmp_path):
    """100 ms late: more than half a 16th at 120 bpm, less at 60 bpm; never under 60 ms, however fast."""
    from mabiear.scorenotes import grid_map

    for bpm, late, expected in ((120, 0.1, True), (60, 0.1, False), (240, 0.05, False)):
        q = 60 / bpm
        ln = 2 if bpm == 240 else 1
        voices = [sing([(FIRST + i * ln * q + (late if i == 5 else 0), p), (FIRST + (i + 0.95) * ln * q, p)])
                  for i, p in enumerate(LINE)]
        wav = stem(tmp_path / f"{bpm}.wav", voices, 16.0)
        rows, _ = lt.measure(wav, [{"tick": i * ln * 96, "len": ln * 96, "pitch": p} for i, p in enumerate(LINE)],
                             grid_map(float(bpm), FIRST, 4, 4, 1), 0)
        assert [i for i, x in enumerate(rows) if x["flags"]] == ([5] if expected else []), bpm


def test_too_few_notes_take_no_constant_out(tmp_path):
    """One late note alone would hide in its own median."""
    res, doc = check(tmp_path, line({5: [held(5, 72, 0.15)]}), {i: [] for i in range(14) if i not in (4, 5, 6)})
    assert flags(doc) == {1: ["late"]} and res["summary"]["timing"]["constant_offset_ms"] == 0


def test_a_repeat_across_a_cut_is_not_a_second_attack(tmp_path):
    """The two sides of a cut are apart in the recording: the note before the cut says nothing about the one after it."""
    class Cut:
        def __init__(self, part):
            self.part = part

        def span(self, tick, length):
            return FIRST + tick / 96 * Q, FIRST + (tick + length) / 96 * Q

    wav = stem(tmp_path / "v.wav", line())
    notes = sorted([{"tick": i * 96, "len": 96, "pitch": p} for i, p in enumerate(LINE) if i != 5]
                   + [{"tick": 480 + k, "len": 48, "pitch": 72} for k in (0, 48)], key=lambda n: n["tick"])
    one, _ = lt.measure(wav, notes, Cut(lambda t: 0), 0)
    two, _ = lt.measure(wav, notes, Cut(lambda t: int(t >= 528)), 0)
    assert one[6]["flags"] == ["extra_attack"] and "extra_attack" not in two[6]["flags"]


def test_a_voice_in_opposite_phase_between_the_channels_is_tracked(tmp_path):
    y = np.concatenate([np.zeros(SR // 4), sing([(0, 69), (1.0, 69)])[1], np.zeros(SR // 4)])
    wav = synth.write_wav(tmp_path / "phase.wav", np.stack([y, -y], axis=1).astype(np.float32))
    v = lt.Voice(lt.track(wav, 0.0, 1.5, 60, 80), 0.0)
    assert np.nanmedian(v.midi[v.at(0.4):v.at(1.1)]) == pytest.approx(69, abs=0.1)


def test_flags_change_no_verdict_and_count_only_notes_that_agree(tmp_path, monkeypatch):
    """A wrong note with a late voice stays a wrong note; without the time side every other field is the same."""
    voices = line({5: [held(5, 72, 0.15)], 9: [held(9, 71, 0.15)]})
    change = {9: [(0, 96, 75)]}                             # written D#5, sung B4
    res, doc = check(tmp_path, voices, change)
    assert doc["notes"][9]["verdict"] == "wrong" and [d["index"] for d in doc["doubtful"]] == [6]
    tm = res["summary"]["timing"]
    assert tm["agree_doubtful"] == 1 and tm["by_flag"]["late"] == 1
    assert [p for s in doc["summary"]["sections"] for p in s["doubtful_at"]] == [doc["notes"][5]["pos"]]

    blank = {"flags": [], "numbers": {}, "severity": 0.0, "start_other_note": None}
    real = lt.measure
    monkeypatch.setattr(lt, "measure", lambda *a: ([dict(blank) for _ in a[1]], real(*a)[1]))
    res2, doc2 = check(tmp_path, voices, change)
    assert res2["summary"]["counts"] == res["summary"]["counts"]
    strip = lambda d: [{k: v for k, v in x.items() if k != "timing"} for x in d["notes"]]  # noqa: E731
    assert strip(doc) == strip(doc2) and doc["wrong"] == doc2["wrong"] and doc["uncertain"] == doc2["uncertain"]


def test_a_note_that_agrees_without_a_measured_time_is_named(tmp_path):
    from mabiear import leadcheck

    _, doc = check(tmp_path, line())
    doc["notes"][3]["timing"]["unmeasured"] = "voice_not_on_pitch"
    tm = doc["summary"]["timing"] = leadcheck.timing_summary(doc["notes"], doc["analysis"]["timing"])
    assert tm["agree_not_measured"] == 1 and tm["not_measured_at"] == [doc["notes"][3]["pos"]]
    assert f"들어 본다: {doc['notes'][3]['pos']}." in leadcheck.markdown(doc)


def test_a_mix_says_that_time_was_not_measured(tmp_path):
    res, doc = check(tmp_path, line({5: [held(5, 72, 0.15)]}), source="mix")
    assert res["summary"]["timing"]["measured"] is False and doc["doubtful"] == []
    assert "timing" not in doc["notes"][5] and "stem" in res["summary_text"]


def test_the_reply_grows_by_one_line_and_the_md_lists_the_worst_first(tmp_path):
    voices = line({5: [held(5, 72, 0.15)], 6: [held(6, 71, 0.0, 0.2)], 9: [held(9, 71, 0.25)]})
    res, doc = check(tmp_path, voices)
    lines = [x for x in res["summary_text"].splitlines() if "박자 의심" in x]
    assert len(lines) == 1 and "의심 3음(늦게 닿음 2 · 길게 남음 1; " in lines[0] and "늦게 닿음 +" in lines[0]
    assert [d["index"] for d in doc["doubtful"]] == [10, 6, 7]
    assert [d["kind"] for d in doc["doubtful"]] == ["late", "late", "overhang"]
    md = Path(res["summary"]["md_path"]).read_text(encoding="utf-8")
    assert "일치 14(그중 박자 의심 3)" in md
    rows = md.split("## 박자가 의심스러운 음")[1].split("## 음마다")[0]
    assert rows.index(doc["doubtful"][0]["pos"]) < rows.index(doc["doubtful"][2]["pos"])


def flagged(i: int, start: float, **numbers) -> dict:
    """A row of lead_check that agrees and carries these flags; the limit of each is 60."""
    sev = {f: abs(v) / 60 for f, v in numbers.items()}
    slide = "start_pitch" in numbers
    return {"index": i, "pos": f"{i}:1:0", "measure": i, "sec": float(i), "name": "C5", "verdict": "agree",
            "timing": {"flags": list(numbers), "numbers": numbers, "severity": max(sev.values()), "severity_by_flag": sev,
                       "start_other_note": "A#4" if slide else None, "start_other_semitones": start if slide else None}}


def md_places(md: str) -> list[int]:
    """The measures (= the notes of ``flagged``) in the tables of the md, in their order."""
    return [int(x.split("|")[1]) for x in md.splitlines() if x.startswith("| ") and x.split("|")[1].strip().isdigit()]


def reply_line(rows) -> str:
    from mabiear import leadcheck

    info = {"constant_offset_ms": 0, "limit_ms": {}, "at_search_edge": False}
    return leadcheck.timing_line(leadcheck.timing_summary(rows, info), leadcheck.doubtful_rows(rows))


def reply_places(line: str) -> list[int]:
    return [int(x) for x in re.findall(r"(\d+):1:0 ", line)]


MIXED = [flagged(10, 0, late=200), flagged(11, 0, late=190), flagged(12, 0, early=-180), flagged(13, 0, early=-170),
         flagged(14, 0, overhang=300), flagged(15, 0, overhang=290), flagged(16, 0, extra_attack=1), flagged(17, 0, late=70)]
LATE = [flagged(i, 0, late=300 - i) for i in range(10, 18)]
SLIDES = [flagged(1, -2.0, start_pitch=70), flagged(2, 1.0, start_pitch=90), flagged(3, -2.0, start_pitch=80)]


@pytest.mark.parametrize("others,then", [(MIXED, [10, 12, 14]), (LATE, [10, 11, 12])])
def test_slides_have_two_of_the_five_first_places(others, then):
    """In the reply and in the md alike, however mild the slides are beside the eight other notes."""
    from mabiear import leadcheck

    md = "\n".join(leadcheck.doubtful_table(leadcheck.doubtful_rows(others + SLIDES)))
    assert reply_places(reply_line(others + SLIDES)) == [2, 3, *then] == md_places(md)[:5]
    assert sorted(md_places(md)) == sorted(x["index"] for x in others + SLIDES)          # every note once
    top = md[:md.index("| 2 |")]
    assert "첫머리 다른 음 3개(아래에서 2, 위에서 1)" in top and "미끄러져" in top and "마이크" in top


def test_one_slide_takes_one_place_and_a_third_takes_none():
    assert reply_places(reply_line(MIXED + SLIDES[:1])) == [1, 10, 12, 14, 16]
    assert reply_places(reply_line(LATE[:1] + SLIDES)) == [2, 3, 10]


@pytest.mark.parametrize("flag,value", [("overhang", 400), ("extra_attack", 0)])
def test_a_third_slide_enters_by_no_other_flag(flag, value):
    """The two places are the most a singer's slides get, also when each is the worst note of another kind as well."""
    from mabiear import leadcheck

    slides = [flagged(i, -2.0, start_pitch=300 - i, **{flag: value}) for i in (1, 2, 3, 4)]
    for others, then in ((LATE, [10, 11, 12]), (MIXED, [10, 12, 14]), (LATE[:1], [10]), ([], [])):
        doubt = leadcheck.doubtful_rows(slides + others)
        md = "\n".join(leadcheck.doubtful_table(doubt))
        assert reply_places(reply_line(slides + others)) == [1, 2, *then] == md_places(md)[:2 + len(then)]
        assert sorted(md_places(md)) == sorted(x["index"] for x in doubt)


def test_without_a_slide_the_places_are_the_worst_of_each_kind():
    from mabiear import leadcheck

    md = "\n".join(leadcheck.doubtful_table(leadcheck.doubtful_rows(MIXED)))
    assert reply_places(reply_line(MIXED)) == [10, 12, 14, 16] and reply_places(reply_line(LATE)) == [10]
    assert md_places(md) == [10, 11, 17, 12, 13, 14, 15, 16]
    assert "마이크" not in md and "먼저 들어" not in md and md.count("| 마디 |") == 1


def test_the_reply_and_the_md_take_the_places_from_one_function(monkeypatch):
    from mabiear import leadcheck

    monkeypatch.setattr(leadcheck, "short_list", lambda doubt: [(x["kind"], x) for x in doubt if x["index"] in (17, 1)])
    md = "\n".join(leadcheck.doubtful_table(leadcheck.doubtful_rows(MIXED + SLIDES)))
    assert reply_places(reply_line(MIXED + SLIDES)) == [17, 1] == md_places(md)[:2]


def test_a_sung_slide_comes_first_in_the_reply_and_in_the_file(tmp_path):
    glide = [sing([(at(5), 70), (at(5) + 0.2, 72), (at(5) + 0.48, 72)])]
    res, doc = check(tmp_path, line({5: glide, 9: [held(9, 71, 0.25)]}))
    slide, late = doc["notes"][5]["pos"], doc["notes"][9]["pos"]
    assert [d["index"] for d in doc["doubtful"]] == [10, 6]                               # the JSON keeps its order
    md = Path(res["summary"]["md_path"]).read_text(encoding="utf-8").split("## 박자가 의심스러운 음")[1].split("## 음마다")[0]
    said = next(x for x in res["summary_text"].splitlines() if "박자 의심" in x)
    for text in (md, said):
        assert 0 < text.index(slide) < text.index(late)


def test_many_slides_hide_no_late_note():
    """Sixty long slides, each more severe than the one late, the early and the two notes held too long."""
    from mabiear import leadcheck

    rows = [flagged(i, -2.0 if i > 3 else 1.0, start_pitch=200 + i) for i in range(1, 61)]
    rows += [flagged(70, 0, late=65), flagged(71, 0, early=-70), flagged(72, 0, overhang=80),
             flagged(73, -2.0, start_pitch=300, overhang=90)]
    doubt = leadcheck.doubtful_rows(rows)
    assert [x["index"] for x in doubt[:4]] == [70, 71, 73, 72] and len(doubt) == 64
    assert [x["index"] for x in doubt[4:7]] == [60, 59, 58] and {x["kind"] for x in doubt[4:]} == {"start_pitch"}

    md = "\n".join(leadcheck.doubtful_table(doubt))
    assert md_places(md) == [73, 60, 70, 71, 72, 59, 58, 57] and "한 번만" in md and "61개 중 5개" in md
    intro = md.index("첫머리 다른 음 61개(아래에서 58, 위에서 3)")
    assert intro < md.index("| 73:1:0 |")

    line = reply_line(rows)
    assert "\n" not in line and reply_places(line) == [73, 60, 70, 71, 72] and line.endswith(" …")


def test_a_frequent_kind_is_cut_at_its_own_cap():
    from mabiear import leadcheck

    rows = [flagged(i, 0, overhang=100 + i) for i in range(1, 31)] + [flagged(40, 0, late=65), flagged(41, 0, extra_attack=1)]
    md = "\n".join(leadcheck.doubtful_table(leadcheck.doubtful_rows(rows)))
    assert "| 40:1:0 |" in md and "| 41:1:0 |" in md and "| 21:1:0 |" in md and "| 20:1:0 |" not in md
    assert "길게 남음 30개 중 10개" in md and "먼저 들어" not in md
    assert sum(leadcheck.DOUBTFUL_SHOWN.values()) == 40


# ---------------------------------------------------------------- one constant offset, echoes, edges

def late_ones(idx, delay=0.15) -> dict:
    return {i: [held(i, LINE[i], delay)] for i in idx}


@pytest.mark.parametrize("late", [range(7), range(9), range(0, 14, 2)], ids=["half", "most", "every second"])
def test_a_song_with_two_offsets_calls_no_note_late_or_early(tmp_path, late):
    """7 of 14 starts 150 ms late: the median between them would make 7 late and 7 early. 9 of 14: it would hide the 9
    and call the 5 exact ones early. Neither constant is there."""
    res, doc = check(tmp_path, line(late_ones(late)))
    assert flags(doc) == {} and res["summary"]["counts"]["agree"] == 14
    tm = res["summary"]["timing"]
    assert tm["constant_offset_ms"] is None
    groups = sorted((g["offset_ms"], g["notes"]) for g in tm["offset_groups"])
    assert [n for _, n in groups] == [14 - len(late), len(late)]
    assert groups[0][0] == pytest.approx(0, abs=15) and groups[1][0] == pytest.approx(150, abs=15)
    raw = [x["timing"]["arrival_ms"] for x in doc["notes"]]
    assert raw == pytest.approx([150 if i in late else 0 for i in range(14)], abs=20)
    text = [x for x in res["summary_text"].splitlines() if "박자 의심" in x]
    md = Path(res["summary"]["md_path"]).read_text(encoding="utf-8")
    assert len(text) == 1
    for shown in (text[0], md):
        assert f"{len(late)}음 +1" in shown and "한 값으로 모이지 않" in shown and "는 뺌" not in shown and "빼고 쟀다" not in shown


def test_without_one_constant_a_flag_stays_when_every_constant_gives_it(tmp_path):
    change = {**late_ones(range(7)), 10: [held(10, LINE[10], 0.0, 0.1)]}
    _, doc = check(tmp_path, line(change))
    assert flags(doc) == {10: ["overhang"]}


def test_a_late_phrase_in_a_song_with_one_constant_stays_late(tmp_path):
    """Four notes in a row are late together: a phrase written too soon, not a second constant to give up for."""
    res, doc = check(tmp_path, line(late_ones(range(4, 8))))
    assert flags(doc) == {i: ["late"] for i in range(4, 8)}
    tm = res["summary"]["timing"]
    assert abs(tm["constant_offset_ms"]) <= 10 and tm["offset_groups"] == []


def test_a_singer_who_slides_into_many_notes_still_has_a_constant(tmp_path):
    slides = {i: [sing([(at(i), LINE[i] - 4), (at(i) + 0.14, LINE[i] - 4), (at(i) + 0.15, LINE[i]), (at(i) + 0.48, LINE[i])])]
              for i in (1, 3, 6, 8, 10)}
    res, doc = check(tmp_path, line({**slides, **late_ones([12])}))
    assert flags(doc) == {**{i: ["start_pitch"] for i in slides}, 12: ["late"]}
    assert abs(res["summary"]["timing"]["constant_offset_ms"]) <= 15


def test_a_faint_echo_is_not_the_voice(tmp_path):
    """30 dB under the note, after a silence: it neither prolongs the voice nor starts it."""
    faint = dict(amp=0.3 * 0.03)
    _, doc = check(tmp_path, line({6: [held(6, 71, 0.0, 0.2), held(6, 71, 0.35, 0.48, **faint)]}))
    assert flags(doc) == {6: ["overhang"]}
    assert doc["notes"][6]["timing"]["overhang_ms"] == pytest.approx(300, abs=25)
    _, doc = check(tmp_path, line({6: [held(6, 71, 0.0, 0.08, **faint), held(6, 71, 0.15)]}))
    assert flags(doc) == {6: ["late"]}


def cut_off(d: Path, voices, sec: float):
    """The same check with a recording that ends at ``sec``."""
    wav = stem(d / "in" / "whole.wav", voices)
    import soundfile as sf

    y, sr = sf.read(str(wav))
    synth.write_wav(d / "in" / "v.wav", y[:int(round(sec * sr))].astype(np.float32))
    nj = score(d / "in" / "n.json")
    (d / "out").mkdir(exist_ok=True)
    res = server.tool_lead_check(str(d / "in" / "v.wav"), str(nj), source="stem", pyin=False, bpm=120.0,
                                 first_downbeat_sec=FIRST, out_dir=str(d / "out"), name="t", overwrite=True)
    return res, json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))


def test_a_note_that_ends_with_the_recording_keeps_both_edges(tmp_path):
    _, doc = cut_off(tmp_path, line({13: [held(13, 67, 0.0, 0.28)]}), at(14))
    x = doc["notes"][13]["timing"]
    assert "unmeasured" not in x and x["arrival_ms"] == pytest.approx(0, abs=15)
    assert x["overhang_ms"] == pytest.approx(220, abs=25) and x["flags"] == ["overhang"]


def test_a_note_cut_off_by_the_end_of_the_recording_keeps_its_start(tmp_path):
    _, doc = cut_off(tmp_path, line({13: [held(13, 67, 0.1)]}), at(13) + 0.35)
    x = doc["notes"][13]["timing"]
    assert x["flags"] == ["late"] and x["arrival_ms"] == pytest.approx(100, abs=20)
    assert x["overhang_ms"] is None and x["clipped"] == "end"          # the voice sounds on when the recording stops


def test_a_note_cut_off_by_the_start_of_the_recording_keeps_its_end(tmp_path):
    from mabiear.scorenotes import grid_map

    voices = [sing([(max(0.0, i * Q - 0.1), p), (i * Q - 0.1 + (0.2 if i == 0 else 0.48), p)]) for i, p in enumerate(LINE)]
    wav = stem(tmp_path / "v.wav", voices)
    rows, _ = lt.measure(wav, [{"tick": i * 96, "len": 96, "pitch": p} for i, p in enumerate(LINE)],
                         grid_map(120.0, -0.1, 4, 4, 1), 0)
    assert rows[0]["clipped"] == "start" and rows[0]["arrival_ms"] is None and rows[0]["flags"] == ["overhang"]
    assert not any(x["flags"] for x in rows[1:])


@pytest.mark.parametrize("s, e, clipped", [(0.25, 0.75, None), (-0.25, 0.75, "start"), (0.25, 1.25, "end"),
                                           (-0.25, 1.25, "both")])
def test_nothing_is_measured_beyond_the_recording(tmp_path, s, e, clipped):
    """One note over a recording of one second, reaching beyond it on neither, one or both sides."""
    import soundfile as sf

    from mabiear.scorenotes import grid_map

    def measured(name, until):
        wav = stem(tmp_path / name, [sing([(max(0.0, s), 69), (until, 69)])], sec=max(1.0, until))
        y, sr = sf.read(str(wav))
        synth.write_wav(wav, y[:sr].astype(np.float32))
        note = {"tick": 0, "len": int(round((e - s) * 192)), "pitch": 69}
        x = lt.measure(wav, [note], grid_map(120.0, s, 4, 4, 1), 0)[0][0]
        assert "unmeasured" not in x and x.get("clipped") == clipped
        assert x["arrival_ms"] is None if s < 0 else x["arrival_ms"] == pytest.approx(0, abs=15)
        return x

    full = measured("full.wav", 1.2 if e > 1 else e)               # the voice holds the note as long as it is recorded
    assert full["flags"] == [] and (full["overhang_ms"] is None if e > 1 else full["overhang_ms"] == pytest.approx(0, abs=20))
    short = measured("short.wav", 0.5)                              # it stops at 0.5 s: counted to the end of the recording
    assert short["flags"] == ["overhang"] and short["overhang_ms"] == pytest.approx(1000 * (min(1.0, e) - 0.5), abs=25)


def test_the_text_tells_a_note_outside_the_recording_from_one_the_voice_never_holds(tmp_path):
    from mabiear import leadcheck

    _, doc = check(tmp_path, line())
    doc["notes"][3]["timing"]["unmeasured"] = "voice_not_on_pitch"
    doc["notes"][13]["timing"]["unmeasured"] = "outside"
    tm = doc["summary"]["timing"] = leadcheck.timing_summary(doc["notes"], doc["analysis"]["timing"])
    assert tm["agree_not_measured"] == 2 and tm["outside_recording_at"] == [doc["notes"][13]["pos"]]
    md = leadcheck.markdown(doc)
    assert f"들어 본다: {doc['notes'][3]['pos']}." in md and f"녹음 밖에 걸려 재지 못했다: {doc['notes'][13]['pos']}." in md


@pytest.mark.parametrize("bpm,ticks", [(120, 24), (120, 18), (150, 24), (160, 24), (180, 24)])
def test_a_short_pair_between_silences_is_one_sound(tmp_path, bpm, ticks):
    """What lies beyond the pair is not a new syllable; a new vowel inside it still is."""
    from mabiear.scorenotes import grid_map

    ln = ticks / 96 * 60 / bpm
    notes = [{"tick": k * ticks, "len": ticks, "pitch": 69} for k in (0, 1)]
    grid = grid_map(float(bpm), FIRST, 4, 4, 1)
    rows, _ = lt.measure(stem(tmp_path / "one.wav", [sing([(FIRST, 69), (FIRST + 2 * ln, 69)])], 2.0), notes, grid, 0)
    assert rows[1]["flags"] == ["extra_attack"], rows[1]
    bright, dark = (1, .2, .1, .4, .5, .4, .1, .05), (1, .7, .1, .03, .02, .02, .01, .01)
    two = [sing([(FIRST, 69), (FIRST + ln + 0.01, 69)], partials=bright),
           sing([(FIRST + ln - 0.01, 69), (FIRST + 2 * ln, 69)], partials=dark)]
    rows, _ = lt.measure(stem(tmp_path / "two.wav", two, 2.0), notes, grid, 0)
    assert rows[1]["flags"] == [], rows[1]


def test_the_worst_of_a_kind_is_shown_even_as_a_second_flag():
    """Ten notes are later than the one that alone is held 320 ms too long."""
    from mabiear import leadcheck

    rows = [flagged(i, 0, late=100 + i) for i in range(1, 11)] + [flagged(11, 0, late=80, overhang=320)]
    rows += [flagged(i, -2.0, overhang=70, start_pitch=100 + i) for i in range(20, 32)]
    doubt = leadcheck.doubtful_rows(rows)
    md = "\n".join(leadcheck.doubtful_table(doubt))
    info = {"constant_offset_ms": 0, "limit_ms": {}, "at_search_edge": False}
    line_ = leadcheck.timing_line(leadcheck.timing_summary(rows, info), doubt)
    assert "| 11:1:0 |" in md and "11:1:0 " in line_ and "31:1:0 " in line_
    assert "| 31:1:0 |" in md and md.count("| 31:1:0 |") == 1 and "길게 남음 13개 중 10개" in md
