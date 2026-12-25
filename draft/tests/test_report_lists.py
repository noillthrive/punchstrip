"""The lists of the report: each names bar and time, says what it counts, and leaves out what a manifest has settled, the
same in the JSON and in the md. Whole runs on made-up music."""
import random
import re

import mido
import pytest

from punchstrip_draft import midi_out as MO
from punchstrip_draft import report as RP
from punchstrip_draft.notes import Note
from test_pipeline import BASS, Q, mocked  # noqa: F401  (fixture)
from test_sounding import BAR, run  # noqa: F401  (fixture)

E8 = Q / 2                                          # the bass line is one eighth after another


def _at(bar, eighth):
    """The start of an eighth (from 0) of a bar of the report."""
    return BAR[bar - 2] + eighth * E8


def _doubtful(bars=(5,)):
    """mabi-ear's answers for a bass that pYIN mostly loses in `bars`. In each of them the third eighth may be a third
    partial, the fifth is lowered an octave and the sixth, on the same pitch, may be a true high note."""
    hop = 256 / 22050
    lost = [(BAR[b - 2] / hop, BAR[b - 1] / hop) for b in bars]

    def raw(r):
        v = [0 if any(a <= i < b for a, b in lost) else x for i, x in enumerate(r["frames"]["voiced"])]
        return dict(r, frames=dict(r["frames"], voiced=v))

    def tests(r):
        def row(o):
            for b in bars:
                for k, more in ((2, {"third": True}), (4, {"lower": True}), (5, {"both": True})):
                    if abs(o["t0"] - _at(b, k)) < 0.01:
                        return dict(o, **more)
            return o
        return dict(r, octave=[row(o) for o in r["octave"]])
    return {"bass_raw": raw, "bass_detect": tests}


def _printed(md):
    """(bar, beat, m:ss, pitch, other pitch) of every place on the bass-octave lines."""
    line = next(x for x in md.splitlines() if x.startswith("- 켠 검출기"))
    return [x for part in line.split("; ") if part.startswith("bass-octave: ")
            for x in re.findall(r"(\d+)마디 ([\d.]+)박\((\d+:\d\d)\) ([A-G]#?\d)→([A-G]#?\d)", part)]


def test_the_two_bass_octave_lines_give_bar_beat_and_time(run):  # noqa: F811
    J, md = run(**_doubtful((5, 9)))
    x = J["roles"]["bass"]["detectors"]["bass-octave"]
    assert (x["listed_19"], x["listed_12"]) == (2, 2)
    for key, k in (("listed_19_at", 2), ("listed_12_at", 5)):
        assert [(a["bar"], a["sec"]) for a in x[key]] == [(b, pytest.approx(_at(b, k), abs=0.011)) for b in (5, 9)]
    want = [(str(a["bar"]), f"{a['beat']:g}", RP.clock(a["sec"]), a["pitch"], a["if_lower"])
            for key in ("listed_19_at", "listed_12_at") for a in x[key]]
    assert _printed(md) == want


def test_the_count_of_unread_bars_says_what_it_counts(run):  # noqa: F811
    """Those bars have bass notes: what is missing is the pitch of most of their sound."""
    J, md = run(**_doubtful((5, 20)))
    b = J["roles"]["bass"]
    bars = [d["bar"] for d in J["per_bar"]["bass"] if d["untracked"]]
    assert bars == [5, 20] and b["untracked_bars"] == 2 and all(J["per_bar"]["bass"][n - 1]["notes"] for n in bars)
    line = next(x for x in md.splitlines() if x.startswith("- bass: "))
    assert line.endswith("소리는 나는데 음높이를 대부분 읽지 못한 마디 2") and "못 잡은" not in md
    left, = [x for x in b["not_asked"] if x["code"] == "BASS_UNTRACKED"]
    assert left["bars"] == [[5, 5], [20, 20]] and "음높이를 대부분 읽지 못한 곳 5마디(" in md


def _deep(places):
    """bass_raw with the eighths at `places` ((bar, eighth) -> pitch) on another pitch."""
    at = {round(_at(*k), 3): p for k, p in places.items()}
    return lambda r: dict(r, notes=[dict(n, pitch=at.get(round(n["t0"], 3), n["pitch"])) for n in r["notes"]])


def _in_the_file(path):
    """{track: [(bar, pitch)]} of roles.mid; every bar of the made-up song is 4/4."""
    out = {}
    m = mido.MidiFile(str(path))
    for t in m.tracks[1:]:
        now, rows = 0, []
        for x in t:
            now += x.time
            if x.type == "note_on" and x.velocity:
                rows.append((now // (4 * m.ticks_per_beat) + 1, x.note))
        out[t.name] = rows
    return out


def _bass_pitches(path):
    return [p for _, p in _in_the_file(path)["bass"]]


def _d1_line(J, md, path):
    """The line about D1, checked against the notes in roles.mid: their count, and every bar with one, printed. All
    counts of written notes are checked with it."""
    file = _in_the_file(path)
    R, x = J["roles"], J["roles"]["bass"]["below_game"]
    assert J["outputs"]["tracks"] == {k: len(v) for k, v in file.items()}
    assert (R["lead"]["notes"], R["bass"]["notes"], R["drums"]["notes_in_midi"]) == tuple(
        len(file[k]) for k in ("lead", "bass", "drums"))
    assert R["bass"]["low_notes"] == sum(p <= 35 for _, p in file["bass"])
    low = [(b, p) for b, p in file["bass"] if p < 26]
    bars = sorted({b for b, _ in low})
    assert x["notes"] == len(low) and [n for a, b in x["bars"] for n in range(a, b + 1)] == bars
    lines = [s for s in md.splitlines() if "D1" in s]
    if not low:
        assert not lines
        return None
    line, = lines
    printed = re.findall(r"(\d+)(?:–(\d+))?마디\(\d+:\d\d부터 \d+:\d\d\)", line)
    assert [n for a, b in printed for n in range(int(a), int(b or a) + 1)] == bars and "외 " not in line
    assert f"낮은 음이 {len(low)}개" in line
    return line


def test_notes_the_game_cannot_sound_are_named_and_not_moved(run, tmp_path):  # noqa: F811
    """B0 and C#1 lie below the game's bass, D1 does not."""
    J, md = run(bass_raw=_deep({(6, 0): 23, (6, 3): 25, (7, 1): 23, (12, 0): 26}))
    x = J["roles"]["bass"]["below_game"]
    assert x["lowest"] == "D1" and x["notes"] == 3 and x["bars"] == [[6, 7]]
    assert x["times"] == [[pytest.approx(BAR[4], abs=0.02), pytest.approx(BAR[6], abs=0.02)]]
    line, = [s for s in md.splitlines() if "D1" in s]
    assert line == _d1_line(J, md, tmp_path / "o" / "roles.mid") and line.endswith(": 6–7마디(0:08부터 0:13)")
    pitches = _bass_pitches(tmp_path / "o" / "roles.mid")
    assert sorted(pitches)[:5] == [23, 23, 25, 26, 40] and len(pitches) == J["roles"]["bass"]["notes"]


def test_the_line_about_the_games_bass_is_gone_when_nothing_lies_below(run):  # noqa: F811
    J, md = run(bass_raw=_deep({(6, 0): 23, (12, 0): 26}), manifest={"bass": {"octave": [{"bars": [6, 6], "shift": 12}]}})
    assert J["roles"]["bass"]["below_game"] == {"lowest": "D1", "notes": 0, "bars": [], "times": []} and "D1" not in md


@pytest.mark.parametrize("shift", [-24, -36])
def test_what_the_file_cannot_hold_is_in_no_count(run, tmp_path, shift):  # noqa: F811
    """An octave shift takes B0 below MIDI pitch 0: the writer leaves the note out, so the report does not count it."""
    J, md = run(bass_raw=_deep({(6, 0): 23, (7, 2): 25}), manifest={"bass": {"octave": [{"bars": [6, 6], "shift": shift}]}})
    assert _d1_line(J, md, tmp_path / "o" / "roles.mid") and min(_bass_pitches(tmp_path / "o" / "roles.mid")) >= 0


def test_every_bar_below_the_games_bass_is_printed(run, tmp_path):  # noqa: F811
    J, md = run(bass_raw=_deep({(b, 0): 23 for b in (6, 9, 12, 15, 18, 21)}))
    assert len(J["roles"]["bass"]["below_game"]["bars"]) == 6 > RP.MAX_SPANS
    assert _d1_line(J, md, tmp_path / "o" / "roles.mid").count("마디(") == 6


def test_the_advice_for_a_note_two_octaves_too_low_holds(run, tmp_path):  # noqa: F811
    """One octave up from C0 is still below D1."""
    J, md = run(manifest={"bass": {"replace": [{"pos": "5:2:0", "pitch": 12}]}})
    line = _d1_line(J, md, tmp_path / "o" / "roles.mid")
    assert "때까지 한 옥타브씩 올려 주세요" in line and "한 옥타브 올려" not in line


def test_written_names_the_notes_of_the_file():
    """Against clean_notes, on lists with duplicates, overlaps, empty notes and pitches outside MIDI."""
    rnd = random.Random(1)
    for _ in range(200):
        notes = [Note(tick=t, end=t + rnd.choice([0, 120, 240, 480]), pitch=rnd.choice([-1, 0, 23, 60, 127, 128]), sec=0.0,
                      sec_end=0.0, raw_sec=0.0) for t in (120 * rnd.randrange(8) for _ in range(12))]
        got = MO.written(notes)
        assert [n for n in notes if any(n is g for g in got)] == got
        assert sorted((n.tick, n.pitch) for n in got) == sorted((t, p) for t, _, p, _ in MO.clean_notes(notes))
        assert MO.clean_notes(got) == MO.clean_notes(notes)


# ------------------------------------------------------------------- what a manifest has settled leaves the lists

def _lists(J, md):
    """The bass-octave lists of the JSON as (bar, eighth), checked against the md and against the counts."""
    x = J["roles"]["bass"]["detectors"]["bass-octave"]
    assert (x["listed_19"], x["listed_12"]) == (len(x["listed_19_at"]), len(x["listed_12_at"]))
    both = x["listed_19_at"] + x["listed_12_at"]
    assert [(int(a), float(b)) for a, b, *_ in _printed(md)] == [(a["bar"], a["beat"]) for a in both]
    return [(a["bar"], round((a["beat"] - 1) * 2)) for a in both]


def _pos(bar, eighth):
    return f"{bar}:{1 + eighth // 2}:{48 * (eighth % 2)}"


@pytest.mark.parametrize("edit", [
    lambda p: {"replace": [{"pos": x, "pitch": 28} for x in p]},                  # the pitch after the arrow
    lambda p: {"replace": [{"pos": x, "pitch": 40} for x in p]},                  # the written one, confirmed
    lambda p: {"drop": [{"pos": x} for x in p]},
    lambda p: {"octave": [{"bars": [5, 5], "shift": -12}]},
])
def test_a_bass_note_the_manifest_settled_leaves_the_lists(run, edit):  # noqa: F811
    ear = _doubtful((5, 9))
    assert _lists(*run(**ear)) == [(5, 2), (9, 2), (5, 5), (9, 5)]
    J, md = run(manifest={"bass": edit([_pos(5, 2), _pos(5, 5)])}, **ear)
    assert "no note there" not in " ".join(J["manifest"]["log"]) and _lists(J, md) == [(9, 2), (9, 5)]
    left = J["per_bar"]["bass"]
    assert left[4]["amb"] < left[8]["amb"]                      # nor does it count as doubtful any more
    J, md = run(manifest={"bass": edit([_pos(b, k) for b in (5, 9) for k in (2, 5)])
                          if "octave" not in edit([]) else {"octave": [{"bars": [5, 9], "shift": -12}]}}, **ear)
    assert _lists(J, md) == [] and "그대로 두었습니다" not in md


@pytest.mark.parametrize("mode", ["split", "none", "merge"])
def test_the_repeats_the_manifest_settled_are_not_asked_about_again(run, mode):  # noqa: F811
    """The line stands on one pitch for two bars at a time from bar 2 on, struck again on every eighth."""
    def asked(J):
        return [n for q in J["questions"] if q["kind"] == "bass_repeat" for a, b in q["bars"] for n in range(a, b + 1)]
    J, _ = run()
    every = asked(J)
    assert len(every) >= 20 and {10, 11, 12, 13} <= set(every)
    J, md = run(manifest={"bass": {"repeats": [{"bars": [10, 13], "mode": mode}]}})
    assert asked(J) == [n for n in every if n not in (10, 11, 12, 13)]
    here = J["per_bar"]["bass"][9:13]                           # the bars themselves are described as written
    assert all((d["repeats"] > 0) == (mode != "merge") and d["one_pitch"] for d in here)
    assert J["roles"]["bass"]["repeats_kept"] == sum(d["repeats"] for d in J["per_bar"]["bass"])
    assert f"되풀이 살림 {J['roles']['bass']['repeats_kept']}" in md
    J, md = run(manifest={"bass": {"repeats": [{"bars": [1, len(J["grid"]["bars"])], "mode": mode}]}})
    assert asked(J) == [] and J["roles"]["bass"]["not_asked"] == []
    assert not {"BASS_REPEATS_SPLIT", "BASS_ONE_PITCH_RUN"} & {c for s in J["sections"] for c in s["codes"]}


def test_low_notes_the_manifest_wrote_are_not_asked_about(run):  # noqa: F811
    """The answer "an octave lower" writes them there: they are counted, but nobody asks whether they are that low."""
    J, md = run(manifest={"bass": {"octave": [{"bars": [6, 9], "shift": -12}]}})
    b = J["roles"]["bass"]
    assert b["low_notes"] == sum(d["low"] for d in J["per_bar"]["bass"]) > 8 and f"낮은 음(B1 이하) {b['low_notes']}" in md
    assert not [q for q in J["questions"] if q["kind"] == "bass_low"] and b["not_asked"] == []


def test_the_same_low_notes_heard_that_low_are_asked_about(run):  # noqa: F811
    J, _ = run(bass_raw=lambda r: dict(r, notes=[dict(n, pitch=n["pitch"] - 12) if BAR[4] - 0.01 <= n["t0"] < BAR[8] - 0.01
                                                 else n for n in r["notes"]]))
    q, = [q for q in J["questions"] if q["kind"] == "bass_low"]
    assert q["bars"] == [[6, 9]]
