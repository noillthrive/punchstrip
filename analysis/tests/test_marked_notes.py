"""Notes the bridge marks with a role: the cue in front of a finished score and its tuning notes are no music of the song and are not
compared with the recording, in both modes of lead_check and in vocal_agreement. Every reply says so, and keep_marked compares all."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

import synth
from mabiear import server
from mabiear.io import EarError
from mabiear.scorenotes import load_notes

BPM, BAR = 120.0, 384                                      # ticks of a bar
SONG = [(BAR + 96 * i, 90, p) for i, p in enumerate([67, 69, 71, 72, 74, 72, 71, 69, 67, 64, 62, 64, 67, 71, 74, 72])]     # bars 2 to 5
CUE = [(0, 24, 59), (24, 24, 62), (48, 24, 67), (72, 120, 76)]
TOOLS = ["voice", "accompaniment", "vocal"]


def note(tick, ln, pitch, role=None, **kw):
    m, at = divmod(tick, BAR)
    n = {"tick": tick, "pos": f"{m + 1}:{at // 96 + 1}:{at % 96}", "len": ln, "pitch": pitch, "vel": 12, "sounding_pitch": pitch, "silent": False, **kw}
    return {**n, "role": role} if role else n


def pad(tick, role="end_padding"):
    return note(tick, 6, 48, role, vel=0, sounding_pitch=None, silent=True)


def cue(shift=0, role="opening_cue"):
    return [note(t + shift, n, p, role) for t, n, p in CUE]


def song(shift=0):
    return [note(t + shift, n, p) for t, n, p in SONG]


def ask(tmp_path, tool, notes, name="n", sung=SONG, **kw):
    """(reply, file, md) for these notes against a recording of ``sung`` alone."""
    d = tmp_path / "in"
    nj = str(synth.write_json(d / f"{name}.json", {"track": 1, "part": "melody", "count": len(notes), "notes": notes}))
    kw = {"bpm": BPM, "first_downbeat_sec": 0.0, "out_dir": str(tmp_path / f"out_{name}_{tool}"), "overwrite": True, **kw}
    if tool == "vocal":
        csv = d / "t.csv"
        csv.write_text("onset,offset,pitch\n" + "".join(f"{t / 192:.3f},{(t + n * 0.95) / 192:.3f},{p}\n" for t, n, p in sung), encoding="utf-8")
        res = server.tool_vocal_agreement(str(csv), nj, **kw)
    else:
        wav = d / "v.wav"
        if not wav.exists():
            synth.write_wav(wav, synth.vocal_stem([(t / 96, n / 96, p) for t, n, p in sung], BPM, 0.0), 22050)
        extra = {"mode": "accompaniment"} if tool == "accompaniment" else {"pyin": False, "detail": kw.pop("detail", True)}
        res = server.tool_lead_check(str(wav), nj, source="stem", **extra, **kw)
    return res, json.loads(Path(res["out_path"]).read_text(encoding="utf-8")), Path(res["summary"]["md_path"]).read_text(encoding="utf-8")


def judged(tool, doc):
    """Everything the file says about the notes: counts, lists, shares, sections."""
    keys = {"voice": ("notes", "summary", "warnings", "wrong", "uncertain", "doubtful", "alignment"),
            "accompaniment": ("notes", "counts", "coverage", "warnings"),
            "vocal": ("total", "sections", "score_disagreements", "recording_not_in_score", "key")}[tool]
    return {k: doc[k] for k in keys}


def places(doc):
    return {k: (x["notes"], x["first"], x["last"]) for k, x in doc["marked"]["left_out"].items()}


@pytest.mark.parametrize("tool", TOOLS)
def test_a_finished_score_is_judged_as_the_song_alone(tmp_path, tool):
    end = [pad(5 * BAR + 90), pad(5 * BAR + 186)]
    res, doc, md = ask(tmp_path, tool, cue() + song() + end, "finished")
    _, plain, plain_md = ask(tmp_path, tool, song(), "song")
    assert judged(tool, doc) == judged(tool, plain)
    assert places(doc) == {"opening_cue": (4, "1:1:0", "1:1:72"), "end_padding": (2, "6:1:90", "6:2:90")} and doc["marked"]["kept"] == {}
    line = "시그니처(신호음)로 표시된 음 4개(1:1:0–1:1:72), 끝 여백 2개(6:1:90–6:2:90)는 녹음과 견주지 않았다"
    assert doc["marked"]["text"].startswith(line) and "keep_marked: true" in doc["marked"]["text"]
    for text in (res["summary_text"], doc["summary_text"], md):
        assert text.count(line) == 1 and "소리 없는 음" not in text            # the padding is named once, by its name
    assert res["summary"]["marked"] == doc["marked"] and "marked" not in plain and "견주지 않았다" not in plain_md
    assert doc["inputs"]["notes"] == {**plain["inputs"]["notes"], "notes_in_file": 22, "skipped": {
        "silent": 2, "velocity": 0, "range": 0, "no_pitch": 0, "marked": 4}}


@pytest.mark.parametrize("tool", TOOLS)
def test_a_tuning_note_is_left_out_in_the_lead_in_only(tmp_path, tool):
    """One in the bar of the cue, one in an empty bar before the music, and a long note of the song that carries the same mark."""
    late = [(t + BAR, n, p) for t, n, p in SONG]
    music = [note(t, n, p, "tuning_mark" if t == late[8][0] else None) for t, n, p in late]
    lead_in = [note(192, 96, 57, "tuning_mark"), note(BAR + 96, 192, 57, "tuning_mark")]
    res, doc, _ = ask(tmp_path, tool, cue() + lead_in + music, "marked", late)
    _, plain, _ = ask(tmp_path, tool, [note(t, n, p) for t, n, p in late], "song", late)
    assert judged(tool, doc) == judged(tool, plain)
    assert places(doc) == {"opening_cue": (4, "1:1:0", "1:1:72"), "tuning_mark": (2, "1:3:0", "2:2:0")}
    assert doc["marked"]["kept"] == {"tuning_mark": {"notes": 1, "first": "5:1:0", "last": "5:1:0"}}
    assert "조율음으로 표시된 음 2개(1:3:0–2:2:0)는 녹음과 견주지 않았다. 곡 안에 있는 조율음 1개(5:1:0)는 견주었다" in res["summary_text"]


@pytest.mark.parametrize("tool", TOOLS)
def test_a_tuning_mark_without_a_lead_in_is_music(tmp_path, tool):
    """No cue, and the marked note begins together with the first note of the song: compared, and nothing to say."""
    notes = song()
    marked = [{**n, "role": "tuning_mark"} if i in (1, 9) else n for i, n in enumerate(notes)] + [note(BAR, 90, 79, "tuning_mark")]
    res, doc, _ = ask(tmp_path, tool, marked, "marked")
    assert judged(tool, doc) == judged(tool, ask(tmp_path, tool, notes + [note(BAR, 90, 79)], "plain")[1])
    assert "marked" not in doc and "marked" not in res["summary"] and "견주" not in res["summary_text"]


@pytest.mark.parametrize("tool", TOOLS)
def test_music_right_after_the_cue_in_its_bar_is_compared(tmp_path, tool):
    first = [(192, 90, 67), (288, 90, 69)]
    sung = first + SONG
    tail = [note(300, 60, 57, "tuning_mark")]                                   # in the bar of the cue, after the music began
    _, doc, _ = ask(tmp_path, tool, cue() + [note(*x) for x in sung] + tail, "marked", sung)
    assert judged(tool, doc) == judged(tool, ask(tmp_path, tool, [note(*x) for x in sung], "plain", sung)[1])
    assert places(doc) == {"opening_cue": (4, "1:1:0", "1:1:72"), "tuning_mark": (1, "1:4:12", "1:4:12")}


def marked_song(*bars):
    """The song with the notes of these bars marked: the first three as a cue, the last one as a tuning note."""
    return [{**n, "role": "tuning_mark" if n["tick"] % BAR == 288 else "opening_cue"} if n["tick"] // BAR + 1 in bars else n for n in song()]


@pytest.mark.parametrize("tool", TOOLS)
def test_a_cue_inside_the_music_is_music_and_is_named(tmp_path, tool):
    """Notes of the song in the shape of a cue: compared like any note, together with a tuning mark in the same bar."""
    res, doc, md = ask(tmp_path, tool, marked_song(3, 5), "inside")
    assert judged(tool, doc) == judged(tool, ask(tmp_path, tool, song(), "song")[1])
    line = "곡 안에 있는 시그니처(신호음)로 표시된 음 6개(3:1:0–3:3:0, 5:1:0–5:3:0)는 곡의 음으로 보고 견주었다"
    assert all(text.count(line) == 1 and "견주지 않았다" not in text and "keep_marked" not in text for text in (res["summary_text"], md))
    assert doc["marked"]["left_out"] == {} and "marked" not in doc["inputs"]["notes"]["skipped"]
    assert doc["marked"]["kept"] == {
        "opening_cue": {"notes": 6, "first": "3:1:0", "last": "5:3:0", "places": [["3:1:0", "3:3:0"], ["5:1:0", "5:3:0"]]},
        "tuning_mark": {"notes": 2, "first": "3:4:0", "last": "5:4:0"}}


@pytest.mark.parametrize("tool", TOOLS)
def test_a_lead_in_cue_is_left_out_and_a_later_one_compared(tmp_path, tool):
    res, doc, _ = ask(tmp_path, tool, cue() + marked_song(4), "both")
    assert judged(tool, doc) == judged(tool, ask(tmp_path, tool, song(), "song")[1])
    assert places(doc) == {"opening_cue": (4, "1:1:0", "1:1:72")} and doc["marked"]["kept"]["opening_cue"]["places"] == [["4:1:0", "4:3:0"]]
    assert "4개(1:1:0–1:1:72)는 녹음과 견주지 않았다" in res["summary_text"] and "3개(4:1:0–4:3:0)는 곡의 음으로 보고 견주었다" in res["summary_text"]


def test_a_cue_that_sounds_together_with_the_music_is_music(tmp_path):
    """A figure is left out or compared as a whole: the other part begins with it, inside it, with its last note, and after that."""
    for at, kept in ((0, True), (48, True), (72, True), (96, False)):
        got, info = load_notes(synth.write_json(tmp_path / f"{at}.json", cue() + [note(at, 90, 43)] + song()))
        assert [m["kept"] for m in info["marks"]] == [kept] * 4 and len(got) == 1 + len(SONG) + 4 * kept


@pytest.mark.parametrize("named", [True, False])
def test_the_figures_of_several_parts_are_told_apart(tmp_path, named):
    """Two parts with the cue at the same ticks, whether or not the file says which part a note is of; a third figure in bar 3."""
    of = (lambda ns, k: [{**n, "track": k} for n in ns]) if named else (lambda ns, k: ns)
    p = synth.write_json(tmp_path / "n.json", of(cue(), 1) + of(cue(), 2) + of(cue(2 * BAR), 1) + song())
    marks = load_notes(p)[1]["marks"]
    assert len(marks) == 12 and all(m["kept"] is (m["tick"] >= 2 * BAR) for m in marks)


@pytest.mark.parametrize("tool", TOOLS)
def test_a_part_that_enters_late_with_the_figure_keeps_it(tmp_path, tool):
    """The file holds one part alone, so no other note stands before its entrance in bar 40; the recording begins there."""
    at = 39 * BAR
    sung = CUE + [(192, 180, 72)] + SONG
    kw = {"first_downbeat_sec": -78.0}
    entrance = cue(at) + [note(at + 192, 180, 72, "tuning_mark")] + song(at)
    res, doc, _ = ask(tmp_path, tool, entrance, "late", sung, **kw)
    plain = ask(tmp_path, tool, [{k: v for k, v in n.items() if k != "role"} for n in entrance], "plain", sung, **kw)[1]
    assert judged(tool, doc) == judged(tool, plain) and doc["marked"]["left_out"] == {}
    assert "곡 안에 있는 시그니처(신호음)로 표시된 음 4개(40:1:0–40:1:72)는 곡의 음으로 보고 견주었다" in res["summary_text"]


def test_a_tuning_note_far_from_the_lead_in_is_music(tmp_path):
    """The first note of a part in bar 40, alone in its file; also when the cue of a finished score stands in bar 1."""
    for head, left in (([], 0), (cue(), 4)):
        got, info = load_notes(synth.write_json(tmp_path / f"{left}.json", head + [note(39 * BAR, 288, 57, "tuning_mark")] + song(40 * BAR)))
        assert info["marks"][-1] == {"role": "tuning_mark", "tick": 39 * BAR, "kept": True} and len(got) == 1 + len(SONG)
        assert info["skipped"].get("marked", 0) == left


def test_a_long_figure_has_a_lead_in_of_several_bars(tmp_path):
    """Bars of 2/4 and a figure in eighths: it fills two bars, a third one holds the rest, and the bar after them was the first."""
    slow = [note(t * 2, n * 2, p, "opening_cue") for t, n, p in CUE]
    marks = [note(192 * b, 96, 57, "tuning_mark") for b in (2, 3, 4)]
    info = load_notes(synth.write_json(tmp_path / "n.json", slow + marks + song(6 * 192)), bar_of=lambda t: t // 192 + 1)[1]
    assert [m["kept"] for m in info["marks"]] == [False] * 4 + [False, False, True]


def test_a_long_list_of_places_is_cut_in_the_sentence_only():
    from mabiear.scorenotes import marked_block

    got = marked_block([{"role": "opening_cue", "tick": BAR * b, "kept": True} for b in range(1, 13)], lambda t: f"{t // BAR + 1}:1:0")
    assert len(got["kept"]["opening_cue"]["places"]) == 12 and "9:1:0 외 4곳)" in got["text"] and "10:1:0" not in got["text"]


@pytest.mark.parametrize("tool", TOOLS)
def test_keep_marked_reads_the_file_as_if_it_had_no_marks(tmp_path, tool):
    notes = cue() + [note(192, 96, 57, "tuning_mark")] + song() + [pad(5 * BAR + 90)]
    res, doc, _ = ask(tmp_path, tool, notes, "marked", keep_marked=True)
    old, plain, _ = ask(tmp_path, tool, [{k: v for k, v in n.items() if k != "role"} for n in notes], "plain")
    assert judged(tool, doc) == judged(tool, plain) and doc["inputs"]["notes"] == plain["inputs"]["notes"]
    count = {"voice": lambda d: d["summary"]["counts"]["notes"], "accompaniment": lambda d: d["counts"]["notes"], "vocal": lambda d: d["total"]["score_notes"]}[tool]
    assert count(doc) == 21 and "marked" not in doc and doc["inputs"]["keep_marked"] is True
    assert "keep_marked" not in plain["inputs"] and "marked" not in plain and "marked" not in plain["inputs"]["notes"]["skipped"]
    assert all("소리 없는 음 1개" in x["summary_text"] and "견주지 않았다" not in x["summary_text"] for x in (res, old))


@pytest.mark.parametrize("tool", TOOLS)
def test_only_marks_among_the_notes_asked_for_are_named(tmp_path, tool):
    notes = cue() + song() + [pad(5 * BAR + 90)]
    res, doc, _ = ask(tmp_path, tool, notes, "range", from_measure=2, to_measure=4)
    assert "marked" not in doc and "신호음" not in res["summary_text"] and "소리 없는 음 1개" in res["summary_text"]
    quiet = [{**n, "vel": 8} for n in cue()] + song()
    res, doc, _ = ask(tmp_path, tool, quiet, "vel", velocities=[12])
    assert "marked" not in doc and doc["inputs"]["notes"]["skipped"]["velocity"] == 4
    for kw in ({"to_measure": 1}, {"velocities": [8]}):
        with pytest.raises(EarError) as e:
            ask(tmp_path, tool, quiet if "velocities" in kw else notes, "none", **kw)
        assert e.value.code == "BAD_ARGUMENT" and "표시된 음 4개" in e.value.message and "keep_marked: true" in e.value.message


def test_where_the_music_begins_is_a_fact_of_the_whole_file(tmp_path):
    """The tuning note stands before every note asked for, yet after the music of the other part began."""
    other = [note(0, 90, 48, vel=8)]
    p = synth.write_json(tmp_path / "n.json", other + [note(192, 96, 57, "tuning_mark")] + song())
    notes, info = load_notes(p, velocities=[12])
    assert [n["tick"] for n in notes][:2] == [192, BAR] and info["marks"] == [{"role": "tuning_mark", "tick": 192, "kept": True}]


@pytest.mark.parametrize("role", ["melody", "", 5, None, ["opening_cue"], {"a": 1}])
def test_a_role_that_is_no_mark_is_an_ordinary_note(tmp_path, role):
    p = synth.write_json(tmp_path / "n.json", [{**n, "role": role} for n in song()])
    notes, info = load_notes(p)
    assert len(notes) == len(SONG) and "marks" not in info and "marked" not in info["skipped"] and all("role" not in n for n in notes)


def test_a_cue_still_ends_the_note_before_it(tmp_path):
    """The longer window of a low note stops at the next attack of its part, also when that note is left out."""
    low = [note(0, 384, 45)] + [note(t + 48, n, p, "opening_cue") for t, n, p in CUE] + song()
    rows = [ask(tmp_path, "accompaniment", low, "low", keep_marked=k)[1]["notes"][0] for k in (False, True)]
    assert rows[0] == rows[1] and rows[0]["pitch"] == 45


def test_the_short_reply_says_it_too(tmp_path):
    res, doc, _ = ask(tmp_path, "voice", cue() + song(), detail=False)
    assert res["summary"]["marked"] == doc["marked"] and "omitted" in res["summary"]


@pytest.mark.parametrize("tool,first", [("lead_check", "original_audio"), ("vocal_agreement", "transcription_path")])
def test_the_registered_tools_pass_the_argument_on(tmp_path, tool, first):
    ask(tmp_path, "voice", cue() + song())
    ask(tmp_path, "vocal", cue() + song())
    given = {first: str(tmp_path / "in" / ("v.wav" if tool == "lead_check" else "t.csv")), "notes_json": str(tmp_path / "in" / "n.json"),
             "bpm": BPM, "first_downbeat_sec": 0.0, **({"source": "stem"} if tool == "lead_check" else {})}
    mcp = server.build_server()
    for keep in (False, True):
        got = asyncio.run(mcp.call_tool(tool, {**given, "keep_marked": keep, "out_dir": str(tmp_path / f"r{keep}")}))
        body = json.loads(got.content[0].text)["summary"]
        assert ("marked" in body) is not keep
        assert (body["counts"]["notes"] if tool == "lead_check" else body["total"]["score_notes"]) == len(SONG) + 4 * keep
    with pytest.raises(EarError):
        server.tool_lead_check(given.get("original_audio", str(tmp_path / "in" / "v.wav")), given["notes_json"], bpm=BPM, first_downbeat_sec=0.0, keep_marked="yes")


@pytest.mark.parametrize("shift", [-96, 96])
def test_a_shift_moves_the_marks_with_the_notes(tmp_path, shift):
    """The ticks move; the first bar is the one of the score, wherever the shift puts it in the recording."""
    p = synth.write_json(tmp_path / "n.json", cue() + [note(192, 90, 57, "tuning_mark")] + song())
    got, info = load_notes(p, tick_shift=shift)
    assert [n["tick"] for n in got] == [t + shift for t, _, _ in SONG]
    assert [(m["tick"], m["kept"]) for m in info["marks"]] == [(t + shift, False) for t in (0, 24, 48, 72, 192)]


@pytest.mark.parametrize("tool", TOOLS)
def test_a_finished_score_beside_a_recording_without_the_lead_in(tmp_path, tool):
    """The shift takes the lead-in bar away again, so the cue lies in the bar before bar 1."""
    sung = [(t - BAR, n, p) for t, n, p in SONG]
    res, doc, _ = ask(tmp_path, tool, cue() + song(), "finished", sung, tick_shift=-BAR)
    assert judged(tool, doc) == judged(tool, ask(tmp_path, tool, song(), "song", sung, tick_shift=-BAR)[1])
    assert places(doc) == {"opening_cue": (4, "0:1:0", "0:1:72")} and doc["marked"]["kept"] == {}
