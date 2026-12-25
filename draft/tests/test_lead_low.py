"""The lead-low detector: lead notes far below the rest of the song that the second tracker does not hear are left out
and named in the report. Every note here is made up. Each test closes a class: what is dropped and what stays, when the
detector must not act at all, what the report says, and how a note comes back."""
import json
import re

import mido
import pytest

from conftest import steady_beats
from punchstrip_draft import cli
from punchstrip_draft import detectors as DET
from punchstrip_draft import lead as L
from punchstrip_draft import manifest as MF
from punchstrip_draft import pipeline as PL
from punchstrip_draft.grid import build_grid
from test_pipeline import MEL, Q, _paths, _write_mix, mocked  # noqa: F401  (fixture)

ON = ("lead-low",)


def _grid(n_bars=48):
    beats, downbeats = steady_beats(bpm=120.0, n=n_bars * 4 + 8)
    return build_grid(beats, downbeats, [], (n_bars * 4 + 8) * Q + 1, auto_rephase=False)


def _notes(g, low, n=60):
    """A song of `n` quarter notes at 64 from bar 1, with the pitches of `low` {index: pitch} put in."""
    t0 = g.bars[0].start
    return L.build(g, [[t0 + i * Q, t0 + (i + 1) * Q, float(low.get(i, 64))] for i in range(n)])


def _heard(notes, i, pitch, share=1.0, start=0.0):
    """A second-tracker row over `share` of note i, from `start` (a share too)."""
    n = notes[i]
    w = n.sec_end - n.sec
    return [n.sec + start * w, n.sec + (start + share) * w, pitch, 0.8]


def _rows(notes):
    return [(n.tick, n.end, n.pitch, n.vel) for n in notes]


def _drop(notes, tracker, on=ON, replace=(), g=None):
    kept, dropped, info = L.apply_detectors(g or _grid(), notes, tracker, on, replace)
    return kept, [n.pitch for n in dropped], info


# ------------------------------------------------------------------------------------------- the rule

def test_low_notes_the_tracker_does_not_hear_are_dropped_and_nothing_else_moves():
    g = _grid()
    low = {i: 40 for i in (10, 11, 12, 30, 31)}
    notes = _notes(g, {**low, 20: 40, 25: 52, 26: 51, 27: 90})
    before = _rows(notes)
    kept, gone, info = _drop(notes, [_heard(notes, 20, 52)], g=g)       # 20: the tracker has it an octave up
    assert gone == [40, 40, 40, 51, 40, 40]                             # 51 is 13 under the median 64, 52 exactly 12
    ticks = {before[i][0] for i in (*low, 26)}
    assert _rows(kept) == [r for r in before if r[0] not in ticks]
    x = info["lead-low"]
    assert x["ran"] and x["removed"] == 6 and x["put_back"] == 0
    first = x["removed_at"][0]                                          # note 10 = the third beat of bar 3
    assert first == {"pos": "3:3:0", "bar": 3, "beat": 3.0, "sec": round(g.bars[2].start + 2 * Q, 2),
                     "length_sec": Q, "pitch": 40, "name": "E2"}


@pytest.mark.parametrize("rows,stays", [
    ([(40, 0.29, 0.0)], False), ([(40, 0.31, 0.6)], True),               # under and over 30 % of the note
    ([(52, 0.16, 0.0), (52, 0.16, 0.5)], True),                          # one held note heard as two pieces
    ([(41, 1.0, 0.0)], False), ([(64, 1.0, 0.0)], True),                 # another pitch class; the same, two octaves up
    ([(47, 1.0, 0.0), (40, 0.1, 0.0)], False)])
def test_what_counts_as_heard_by_the_tracker(rows, stays):
    notes = _notes(_grid(), {10: 40})
    _, gone, _ = _drop(notes, [_heard(notes, 0, 64)] + [_heard(notes, 10, p, w, at) for p, w, at in rows])
    assert gone == ([] if stays else [40])


def test_the_limit_follows_the_song_not_a_fixed_pitch():
    g = _grid()
    t0 = g.bars[0].start
    deep = L.build(g, [[t0 + i * Q, t0 + (i + 1) * Q, 45.0 + i % 3] for i in range(40)])      # a low voice throughout
    assert _drop(deep, [_heard(deep, 0, 70)], g=g)[1] == []


@pytest.mark.parametrize("tracker,on", [(None, ON), ([], ON), ("some", ()), ("some", ("hats", "bass"))])
def test_without_a_second_opinion_or_switched_off_nothing_happens(tracker, on):
    notes = _notes(_grid(), {10: 40, 11: 30})
    before = _rows(notes)
    kept, gone, info = _drop(notes, [_heard(notes, 0, 64)] if tracker == "some" else tracker, on)
    assert _rows(kept) == before and gone == [] and info is None
    assert DET.report_lines(None, None, info) == ([], []) and DET.agent_lines(info) == []


def test_a_song_without_lead_notes_is_no_error():
    kept, gone, info = _drop([], [[0.0, 1.0, 60, 0.5]])
    assert kept == [] and gone == [] and DET.report_lines(None, None, info)[0] == ["lead-low: 뺀 음 0개"]


# ------------------------------------------------------------------------------------- the report line

@pytest.mark.parametrize("n", [1, DET.LISTED_MAX, DET.LISTED_MAX + 1, DET.LISTED_MAX + 8])
def test_the_line_names_bars_with_times_and_counts_the_rest(n):
    g = _grid()
    notes = _notes(g, {4 * b + k: 40 for b in range(n) for k in (1, 3)}, n=180)           # two notes in each bar
    _, gone, info = _drop(notes, [_heard(notes, 0, 64)], g=g)
    assert len(gone) == 2 * n
    line, = DET.report_lines(None, None, info)[0]
    assert line.startswith(f"lead-low: 멜로디의 다른 음보다 훨씬 낮은 음 {2 * n}개를 뺐습니다.")
    text, where = line.partition(": ")[2].rsplit(": ", 1)
    named = re.findall(r"(\d+)마디\((\d+):(\d\d)\)", where)
    assert [int(b) for b, _, _ in named] == list(range(1, min(n, DET.LISTED_MAX) + 1))   # each bar once
    for bar, m, s in named:                                                # the time of its first removed note
        assert int(m) * 60 + int(s) == int(g.bars[int(bar) - 1].start + Q + 1e-6)
    assert re.findall(r" 외 (\d+)곳$", where) == ([str(n - DET.LISTED_MAX)] if n > DET.LISTED_MAX else [])
    assert not re.search(r"[A-Za-z_~]", text + where) and "말소리나 숨소리" in text and "들어 보고" in text
    assert len(info["lead-low"]["removed_at"]) == 2 * n                    # the JSON has them all


def test_the_example_on_the_agent_line_puts_the_note_back():
    """The agent copies the example as it stands: it is a valid manifest and brings exactly that note back."""
    g = _grid()
    notes = _notes(g, {9: 40, 30: 41})
    before = _rows(notes)
    _, _, info = _drop(notes, [_heard(notes, 0, 64)], g=g)
    text, = DET.agent_lines(info)
    assert "--no-try lead-low" in text and "roles.lead.detectors.lead-low.removed_at" in text and "~" not in text
    m = MF.validate(json.loads(re.search(r"\{.*\}", text).group(0)))
    kept, gone, info = _drop(notes, [_heard(notes, 0, 64)], replace=m["lead"]["replace"], g=g)
    kept, log = MF.apply_notes(m, "lead", kept, g)
    assert gone == [41] and _rows(kept) == [r for r in before if r[2] != 41]
    assert info["lead-low"]["put_back"] == 1 and info["lead-low"]["removed"] == 1 and "skipped" not in log[0]


# ----------------------------------------------------------------------------------------- whole runs

LOW_BAR = 9                                                                 # 0-based among the bars from 0.5 s
T0 = 0.5 + 4 * Q * LOW_BAR
LEAD = [[s, s + d, 37.0 if T0 - 0.01 <= s < T0 + 4 * Q - 0.01 else float(m)] for s, d, m in MEL]    # one spoken bar


@pytest.fixture
def go(mocked, tmp_path, monkeypatch):  # noqa: F811
    import punchstrip_draft.game as G

    def run_game(*a, seed=0, **k):
        mocked["game"] += 1
        return {"seed": seed, "notes": [list(x) for x in LEAD]}
    monkeypatch.setattr(G, "run_game", run_game)
    mix = _write_mix(tmp_path / "s.wav")

    def run(name, manifest=None, **options):
        out = tmp_path / name
        PL.run(mix, out, _paths(tmp_path),
               PL.Options(quiet=True, manifest=MF.validate(manifest) if manifest else {}, **options))
        track = next(t for t in mido.MidiFile(str(out / "roles.mid")).tracks
                     if any(x.type == "track_name" and x.name == "lead" for x in t))
        pitches = [x.note for x in track if x.type == "note_on" and x.velocity > 0]
        return (json.loads((out / "draft_report.json").read_text(encoding="utf-8")),
                (out / "draft_report.md").read_text(encoding="utf-8"), pitches)
    run.calls = mocked
    return run


OFF = tuple(n for n in DET.DEFAULT_ON if n != "lead-low")


def _silent(J, md):
    assert "detectors" not in J["roles"]["lead"] and "agent_ko" not in J["try"]
    assert "lead-low" not in md and "lead-low" not in json.dumps([J["try"]["lines_ko"], J["try"]["suggestions_ko"]])


def test_default_run_drops_the_low_bar_and_says_where(go):
    J, md, pitches = go("on")
    J0, md0, pitches0 = go("off", try_detectors=OFF)
    assert pitches0.count(37) == 4 and pitches == [p for p in pitches0 if p != 37]
    _silent(J0, md0)
    bar, = [b["n"] for b in J["grid"]["bars"] if abs(b["start"] - T0) < 0.05]
    x = J["roles"]["lead"]["detectors"]["lead-low"]
    assert [(a["bar"], a["beat"], a["pitch"]) for a in x["removed_at"]] == [(bar, b, 37) for b in (1, 2, 3, 4)]
    assert x["removed"] == 4 and J["roles"]["lead"]["notes"] == len(pitches) == J0["roles"]["lead"]["notes"] - 4
    lines = md.splitlines()
    k, = [i for i, s in enumerate(lines) if s.startswith("- 켠 검출기")]
    a = x["removed_at"][0]["sec"]
    assert lines[k].split("; lead-alternatives: ")[0].endswith(f"알려 주세요: {bar}마디(0:{int(a):02d})")
    assert lines[k + 1] == f"   - 에이전트용: {J['try']['agent_ko'][0]}" and "lead.replace" not in lines[k]
    # the octave question speaks of the lead as written: that bar is empty now, so only the run without asks about it
    assert J0["roles"]["lead"]["octave_jump_bars"] == [bar] and J["roles"]["lead"]["octave_jump_bars"] == []
    assert any(q["kind"] == "octave" for q in J0["questions"]) and not any(q["kind"] == "octave" for q in J["questions"])


def test_every_other_part_of_the_midi_and_every_cached_stage_is_shared(go, tmp_path):
    go("on")
    calls = {k: (list(v) if isinstance(v, list) else v) for k, v in go.calls.items()}
    go("off", try_detectors=OFF)
    assert go.calls == calls                                               # no model or mabi-ear stage ran again

    def others(name):
        return [[str(x) for x in t] for t in mido.MidiFile(str(tmp_path / name / "roles.mid")).tracks
                if not any(x.type == "track_name" and x.name == "lead" for x in t)]
    assert others("on") == others("off")


def test_a_failed_tracker_drops_nothing_and_the_report_is_silent(go, monkeypatch):
    inner = PL.run_ear

    def ear(paths, croot, d, job):
        if job["task"] == "melody":
            raise PL.WorkerError("melody 실패")
        return inner(paths, croot, d, job)
    monkeypatch.setattr(PL, "run_ear", ear)
    J, md, pitches = go("o")
    assert pitches.count(37) == 4 and any("melody" in s["stage"] for s in J["skipped"])
    _silent(J, md)


@pytest.mark.parametrize("why", ["instrumental", "ear"])
def test_a_lead_that_is_not_games_reading_of_a_voice_is_left_alone(go, monkeypatch, why):
    """On an instrumental, and with --lead-tracker ear, the lead is the tracker's own line: there is no second
    opinion. The tracker hears the low bar in the first case only on the stem the lead does not come from."""
    inner = PL.run_ear

    def ear(paths, croot, d, job):
        r = inner(paths, croot, d, job)
        if job["task"] == "melody" and (why == "ear" or "other" in job["vocals"]):
            r = dict(r, notes=[[a, b, int(p), 0.5] for a, b, p in LEAD])
        return r
    monkeypatch.setattr(PL, "run_ear", ear)
    if why == "instrumental":
        inner_vp = PL.FE.vocal_presence
        monkeypatch.setattr(PL.FE, "vocal_presence", lambda f: {**inner_vp(f), "active_share": 0.0})
    J, md, pitches = go("o", **({"lead": "ear"} if why == "ear" else {}))
    assert J["roles"]["lead"]["instrumental"] == (why == "instrumental") and pitches.count(37) == 4
    _silent(J, md)


@pytest.mark.parametrize("pitch", [37, 49])
def test_a_manifest_puts_a_dropped_note_back(go, pitch):
    """At its own pitch, or at the one the reviewer hears; an old manifest that corrected such a note works as before."""
    J, _, pitches = go("on")
    a = J["roles"]["lead"]["detectors"]["lead-low"]["removed_at"][1]
    m = {"lead": {"replace": [{"pos": a["pos"], "pitch": pitch}]}}
    J1, md1, back = go("back", manifest=m)
    assert sorted(back) == sorted(pitches + [pitch]) and J1["roles"]["lead"]["notes"] == len(pitches) + 1
    x = J1["roles"]["lead"]["detectors"]["lead-low"]
    assert x["removed"] == 3 and x["put_back"] == 1 and a["pos"] not in [b["pos"] for b in x["removed_at"]]
    assert "낮은 음 3개를 뺐습니다" in md1 and "no note there" not in " ".join(J1["manifest"]["log"])
    _, _, off = go("off", manifest=m, try_detectors=OFF)
    assert [p for p in off if p != 37] == [p for p in back if p != 37]


def test_the_command_line_switches_it_off(tmp_path, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(PL, "run", lambda audio, out, paths, opts: seen.append(opts.try_detectors))
    monkeypatch.setattr(cli, "resolve", lambda **k: None)
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"x")
    for args in ([], ["--no-try", "lead-low"]):
        assert cli.run_cmd([str(wav), "--out", str(tmp_path / "o"), *args], False) == 0
    assert "lead-low" in seen[0] and seen[1] == tuple(n for n in seen[0] if n != "lead-low")
    assert cli.main(["--help"]) == 0
    assert "lead-low" in capsys.readouterr().out


@pytest.mark.parametrize("edit", ["mute", "drop"])
def test_what_a_reviewer_took_out_as_well_is_not_listed(go, edit):
    J, _, pitches = go("on")
    at = J["roles"]["lead"]["detectors"]["lead-low"]["removed_at"]
    bar = at[0]["bar"]
    m = {"voice": [{"bars": [bar, bar], "use": "mute"}]} if edit == "mute" else {"drop": [{"pos": a["pos"]} for a in at]}
    J1, md1, p1 = go("answered", manifest={"lead": m})
    x = J1["roles"]["lead"]["detectors"]["lead-low"]
    assert p1 == pitches and x["removed"] == 4 and x["removed_at"] == [] and "agent_ko" not in J1["try"]
    assert "lead-low: 뺀 음 4개" in md1 and "들어 보고, 가수가" not in md1
    J2, md2, _ = go("one", manifest={"lead": {"drop": [{"pos": at[0]["pos"]}]}})
    assert J2["roles"]["lead"]["detectors"]["lead-low"]["removed_at"] == at[1:] and "낮은 음 4개를 뺐습니다" in md2
