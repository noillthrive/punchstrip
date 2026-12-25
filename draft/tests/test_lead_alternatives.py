"""lead-alternatives: the places where the second tracker and GAME's finer cut have something the written lead does not.
Every row here is made up. The rule of each kind and what falls just short of it, that no note changes, what the report
prints, and when the extra GAME run does not happen."""
import copy
import json
import re

import mido
import pytest

from conftest import steady_beats
from punchstrip_draft import detectors as DET
from punchstrip_draft import game as GAME
from punchstrip_draft import lead as L
from punchstrip_draft import manifest as MF
from punchstrip_draft import pipeline as PL
from punchstrip_draft import report as RP
from punchstrip_draft.grid import build_grid
from test_pipeline import MEL, Q, _paths, _write_mix, mocked  # noqa: F401  (fixture)

NAME = "lead-alternatives"
C = Q / 4                                                      # one 16th cell at 120 BPM


def _grid(n_bars=48):
    beats, downbeats = steady_beats(bpm=120.0, n=n_bars * 4 + 8)
    return build_grid(beats, downbeats, [], (n_bars * 4 + 8) * Q + 1, auto_rephase=False)


G = _grid()
T0 = G.bars[2].start                                           # bar 3


def _row(cell, cells, pitch):
    return [T0 + cell * C, T0 + (cell + cells) * C, pitch]


def _list(rows, tracker, fine, **kw):
    """The list for a lead built from `rows`; the notes must come out of it as they went in."""
    notes = L.build(G, rows)
    was = copy.deepcopy(notes)
    out = L.alternatives(G, notes, L.clean(rows), tracker, fine, **kw)
    assert notes == was
    return out


def _kinds(*a, **kw):
    return [e["kinds"] for e in _list(*a, **kw)]


# -------------------------------------------------------------------------------------------- the four kinds

NOTE = [_row(4, 8, 64.0)]                                      # one written note: E4, 8 cells from beat 2 of bar 3


def test_nothing_is_listed_where_all_three_agree():
    assert _list(NOTE, [_row(4, 8, 64)], [_row(4, 8, 64.1)]) == []


def test_step_needs_the_same_other_pitch_from_both():
    split = [_row(4, 2, 62), _row(6, 6, 64)]
    e, = _list(NOTE, split, split)
    assert e["kinds"] == ["step"] and (e["pos"], e["bar"], e["beat"]) == ("3:2:0", 3, 2.0)
    assert e["written"] == {"pitch": 64, "name": "E4", "length_sec": 1.0, "cells": 8.0}
    assert [(h["source"], h["pitch"], h["cells"]) for h in e["heard"]] == [
        ("tracker", 62, 2.0), ("tracker", 64, 6.0), ("fine_cut", 62, 2.0), ("fine_cut", 64, 6.0)]
    assert _kinds(NOTE, split, NOTE) == [] and _kinds(NOTE, NOTE, split) == []        # only one of them heard it
    assert _kinds(NOTE, split, [_row(4, 2, 61), _row(6, 6, 64)]) == []               # they name different pitches


@pytest.mark.parametrize("tracker,fine,listed", [
    ((4, 2, 60), (4, 2, 60), True), ((4, 2, 59), (4, 2, 59), False),       # four semitones away, five
    ((3, 2.6, 62), (4, 1.5, 62), True), ((3, 2.4, 62), (4, 1.3, 62), False),   # over and under 60 % of it in the note
    ((4, 2, 62), (5, 1.9, 62), True), ((4, 2, 62), (5, 2.2, 62), False)])  # over and under half of the finer cut
def test_the_limits_of_a_step(tracker, fine, listed):
    assert _kinds(NOTE, [_row(*tracker)], [_row(*fine), _row(8, 4, 64)]) == ([["step"]] if listed else [])


W = [[1.0, 2.0, 64.0]]                                         # a written note in seconds, for rows around its edges


def _of_the_note(tracker, fine):
    """The kinds listed for W itself: what both have beside it is a rest of its own."""
    return [k for e in _list(W, tracker, fine) if e["written"] for k in e["kinds"]]


@pytest.mark.parametrize("fine,listed", [
    ([[0.6, 0.9, 62.0], [1.0, 2.0, 64.0]], False),                         # its other pitch ends before the note starts
    ([[0.6, 1.1, 62.0], [1.1, 2.0, 64.0]], False),                         # a fifth of it reaches in
    ([[0.9, 1.2, 62.0], [1.2, 2.0, 64.0]], True),                          # two thirds
    ([[1.0, 1.01, 62.0], [1.01, 2.0, 64.0]], False),                       # inside, but too short to be a note
    ([[1.0, 1.055, 62.0], [1.055, 2.0, 64.0]], False), ([[1.0, 1.065, 62.0], [1.065, 2.0, 64.0]], True)])
def test_the_finer_cut_must_have_the_step_as_a_note_inside_the_written_one(fine, listed):
    """The tracker's piece may begin before the note; where the finer cut agrees with the written note there is no step."""
    assert _of_the_note([[0.61, 1.6, 62]], fine) == (["step"] if listed else [])


def test_the_step_may_be_the_end_of_the_note():
    assert _of_the_note([[1.4, 2.38, 62]], [[1.0, 2.0, 64.0], [2.1, 2.38, 62.0]]) == []
    assert _of_the_note([[1.5, 2.2, 62]], [[1.0, 1.5, 64.0], [1.5, 2.2, 62.0]]) == ["step"]


def test_the_other_kinds_take_no_row_outside_the_note_and_none_too_short_to_be_one():
    # reading: only what the tracker has inside the note counts (a quarter of the note = 2 cells)
    for cells, listed in ((5.9, False), (6.1, True)):
        assert _kinds([_row(4, 8, 64.4)], [_row(0, cells, 65)], []) == ([["reading"]] if listed else [])
    # end: a scrap of the finer cut, or a note that lies mostly after the end, does not hold the note up to there
    long, cut = [_row(0, 16, 64.0)], _row(0, 10, 64.0)
    assert _kinds(long, [], [cut, [T0 + 15 * C, T0 + 15 * C + 0.05, 64.0]]) == [["end"]]
    assert _kinds(long, [], [cut, _row(15.5, 3, 64.0)]) == [["end"]]
    assert _kinds(long, [], [cut, _row(14, 2, 64.0)]) == []
    # rest: a scrap both hear is no note
    assert _kinds([_row(0, 4, 64.0)], [_row(0, 4, 64), _row(8, 2, 60)],
                  [_row(0, 4, 64.0), [T0 + 8 * C, T0 + 8 * C + 0.09, 60.0]]) == []


def test_a_scrap_is_not_among_what_was_heard():
    e, = _list([_row(4, 8, 64.4)], [_row(4, 8, 65)], [_row(4, 7, 64.4), [T0 + 11 * C, T0 + 11 * C + 0.03, 71.0]])
    assert [(h["source"], h["pitch"]) for h in e["heard"]] == [("tracker", 65), ("fine_cut", 64)]


def test_a_note_of_one_cell_has_no_step():
    one = [_row(4, 1, 64.0)]
    assert _kinds(one, [_row(4, 1, 62)], [_row(4, 1, 62)]) == []


@pytest.mark.parametrize("pitch,heard,cells,listed", [
    (64.31, 65, 8, True), (63.69, 63, 8, True), (64.29, 65, 8, False),     # how far from the semitone
    (64.4, 64, 8, False), (64.4, 76, 8, False),                            # the written pitch, or its octave
    (64.4, 65, 2.1, True), (64.4, 65, 1.9, False)])                        # a quarter of the note
def test_a_reading_needs_a_pitch_between_two_semitones_and_another_one_heard(pitch, heard, cells, listed):
    assert _kinds([_row(4, 8, pitch)], [_row(5, cells, heard)], [_row(4, 8, 64.0)]) == ([["reading"]] if listed else [])


@pytest.mark.parametrize("fine_cells,listed", [(12.4, True), (12.6, False), (16, False)])
def test_an_early_end_is_four_cells_or_more(fine_cells, listed):
    assert _kinds([_row(0, 16, 64.0)], [], [_row(0, fine_cells, 64.0)]) == ([["end"]] if listed else [])


def test_a_finer_cut_that_goes_on_in_pieces_is_no_early_end():
    assert _kinds([_row(0, 16, 64.0)], [], [_row(0, 6, 64.0), _row(6, 10, 64.0)]) == []
    assert _kinds([_row(0, 16, 64.0)], [], []) == []                       # nothing heard at all says nothing of an end


@pytest.mark.parametrize("tracker,fine,listed", [
    ((8, 2, 60), (8, 2, 60.2), True), (None, (8, 2, 60), False), ((8, 2, 60), None, False),    # both must hear it
    ((8, 2, 61), (8, 2, 60), False), ((8, 0.9, 60), (8, 2, 60), False),    # another pitch; under half of it
    ((8, 0.7, 60), (8, 0.7, 60), False),                                   # shorter than a lead note may be
    ((3, 2, 60), (3, 2, 60), False)])                                      # it lies over the written note
def test_a_rest_needs_both(tracker, fine, listed):
    got = _list([_row(0, 4, 64.0)], [_row(0, 4, 64)] + [_row(*x) for x in [tracker] if x],
                [_row(0, 4, 64.0)] + [_row(*x) for x in [fine] if x])
    rest = [e for e in got if "rest" in e["kinds"]]
    assert bool(rest) == listed
    if listed:
        assert (rest[0]["written"], rest[0]["pos"], {h["pitch"] for h in rest[0]["heard"]}) == (None, "3:3:0", {60})


# ------------------------------------------------------------------------------------ after the manifest

def _edited(m, rows, tracker, fine):
    notes = L.build(G, rows)
    before = [(n, n.pitch, n.sec, n.sec_end) for n in notes]
    m = MF.validate(m)
    notes, _ = MF.apply_notes(m, "lead", notes, G)
    return L.alternatives(G, notes, L.clean(rows), tracker, fine, before,
                          L.reviewed_ids(G, notes, m["lead"].get("replace")))


READ = ([_row(4, 8, 64.4)], [_row(4, 8, 65)], [_row(4, 8, 64.0)])


@pytest.mark.parametrize("pitch", [65, 64, 60])
def test_a_place_a_reviewer_settled_is_not_asked_again(pitch):
    """The other pitch taken over, the written one confirmed, or a third one."""
    assert _kinds(*READ) == [["reading"]]
    assert _edited({"lead": {"replace": [{"pos": "3:2:0", "pitch": pitch}]}}, *READ) == []


def test_what_was_heard_moves_with_an_octave_edit():
    e, = _edited({"lead": {"octave": [{"bars": [3, 3], "shift": -12}]}}, *READ)
    assert e["written"]["pitch"] == 52 and [h["pitch"] for h in e["heard"]] == [53, 52]


@pytest.mark.parametrize("lead", [{"drop": [{"pos": "3:2:0"}]}, {"voice": [{"bars": [3, 3], "use": "mute"}]}])
def test_a_rest_a_reviewer_made_is_not_offered_back(lead):
    assert _edited({"lead": lead}, NOTE, NOTE, NOTE) == []


# ------------------------------------------------------------------------------------------ the question

def _entries(n_step, n_read):
    rows, tracker, fine = [], [], []
    for i in range(n_step + n_read):
        read = i < n_read                                       # the readings come first in the song
        rows.append(_row(16 * i, 8, 64.4 if read else 64.0))
        tracker += [_row(16 * i, 8, 65)] if read else [_row(16 * i, 2, 62), _row(16 * i + 2, 6, 64)]
        fine += [_row(16 * i, 8, 64.0)] if read else [_row(16 * i, 2, 62), _row(16 * i + 2, 6, 64)]
    return _list(rows, tracker, fine)


@pytest.mark.parametrize("n_step,n_read", [(1, 0), (2, 3), (4, 8), (4, 9), (15, 5)])
def test_the_line_names_twelve_places_steps_first_and_counts_the_rest(n_step, n_read):
    n = n_step + n_read
    q = RP.questions([], grid=G, alternatives=_entries(n_step, n_read))[-1]
    assert q["kind"] == "lead_alternatives" and len(q["bars"]) == len(q["times"]) == n
    text, place, agent = RP.question_lines(2, q)
    assert text == f"2. {q['text']}" and place.startswith("   - 구간: ") and agent.startswith("   - 에이전트용: ")
    found = re.findall(r"(\d+)마디\((\d+):(\d\d)\) (\S+?)→([^\s,]+)", place)
    want = [(3 + n_read + i, "E4", "D4·E4") for i in range(n_step)] + [(3 + i, "E4", "F4") for i in range(n_read)]
    assert [(int(b), w, h) for b, _, _, w, h in found] == want[:RP.MAX_PLACES] and RP.MAX_PLACES == 12
    assert all(int(m) * 60 + int(s) == int(G.bars[int(b) - 1].start + 1e-6) for b, m, s, _, _ in found)
    assert re.findall(r" 외 (\d+)곳$", place) == ([str(n - 12)] if n > 12 else [])


def test_the_question_is_plain_and_the_agent_line_can_be_used_as_it_stands():
    q = RP.alternatives_question(_entries(1, 2))
    assert not re.search(r"[A-Za-z~]", q["text"]) and q["text"].count("?") == 1 and "~" not in q["agent"]
    assert all(x in q["agent"] for x in ("lead.replace", "roles.lead.alternatives.entries", f"--no-try {NAME}"))
    m = MF.validate(json.loads(re.search(r"\{.*\}", q["agent"]).group(0)))
    assert m["lead"]["replace"] == [{"pos": "3:1:0", "pitch": 65}]
    only_steps = RP.alternatives_question(_entries(2, 0))["agent"]         # lead.replace cannot split a note: no example
    assert "{" not in only_steps and "예:" not in only_steps


def test_a_rest_and_an_early_end_are_worded_as_such():
    rows = [_row(0, 16, 64.0)]
    e = _list(rows, [_row(0, 16, 64), _row(20, 2, 60)], [_row(0, 11, 64.0), _row(20, 2, 60)])
    assert [RP.alternative_text(x).split(") ")[1] for x in e] == ["E4→더 짧은 E4", "쉼표→C4"]
    assert RP.alternatives_question([]) is None and RP.alternatives_question(None) is None


# ------------------------------------------------------------------------------------------ whole runs

HEARD = [[s, s + d, float(m)] for s, d, m in MEL]


def _finer(rows):
    """The first beat of every eighth note of the tune, split: a whole tone under it, then the pitch itself."""
    out = []
    for i, (a, b, p) in enumerate(rows):
        out += [[a, a + 0.2, p - 2], [a + 0.2, b, p]] if i % 8 == 0 else [[a, b, p]]
    return out


@pytest.fixture
def go(mocked, tmp_path, monkeypatch):  # noqa: F811
    runs = []

    def run_game(*a, seed=0, seg_threshold=None, **k):
        runs.append((seed, seg_threshold))
        return {"seed": seed, "notes": _finer(HEARD) if seg_threshold else [list(x) for x in HEARD]}
    monkeypatch.setattr(GAME, "run_game", run_game)
    inner = PL.run_ear

    def ear(paths, croot, d, job):
        r = inner(paths, croot, d, job)
        return {"notes": [[a, b, int(p), 0.5] for a, b, p in _finer(HEARD)]} if job["task"] == "melody" else r
    monkeypatch.setattr(PL, "run_ear", ear)
    mix = _write_mix(tmp_path / "s.wav")

    def run(name, **options):
        del runs[:]
        out = tmp_path / name
        PL.run(mix, out, _paths(tmp_path), PL.Options(quiet=True, **options))
        return (json.loads((out / "draft_report.json").read_text(encoding="utf-8")),
                (out / "draft_report.md").read_text(encoding="utf-8"), (out / "roles.mid").read_bytes(), sorted(runs, key=str))
    return run


OFF = tuple(n for n in DET.DEFAULT_ON if n != NAME)
FINE_RUN = (0, 0.1)


def _silent(J, md, runs):
    assert "alternatives" not in J["roles"]["lead"] and not any(t["stage"] == "game_fine" for t in J["timing"])
    assert not any(q["kind"] == "lead_alternatives" for q in J["questions"])
    assert NAME not in md and NAME not in json.dumps(J["try"]["lines_ko"]) and FINE_RUN not in runs


def test_default_run_lists_and_changes_nothing(go):
    J, md, midi, runs = go("on")
    J0, md0, midi0, runs0 = go("off", try_detectors=OFF)
    assert runs == [FINE_RUN, (0, None), (1, None)] and runs0 == []           # GAME as before, and once more
    assert midi == midi0
    _silent(J0, md0, runs0)
    E = J["roles"]["lead"]["alternatives"]["entries"]
    assert [e["kinds"] for e in E] == [["step"]] * 7 and [e["sec"] for e in E] == [round(r[0], 2) for r in HEARD[::8]]
    q = J["questions"][-1]
    assert "\n".join(RP.question_lines(len(J["questions"]), q)) in md and q["kind"] == "lead_alternatives"
    assert f"{NAME}: 다르게 들린 곳 7곳, 고치지 않고 아래 질문에 적었습니다" in md
    t, = [t for t in J["timing"] if t["stage"] == "game_fine"]
    assert t["status"] == "computed" and "| game_fine | computed |" in md
    assert any(len(J["questions"]) in e["questions"] for e in J["excerpts"])       # its first place is cut out to hear
    # everything else of the report is the same; the excerpts follow the questions
    for x in (J, J0):
        x["roles"]["lead"].pop("alternatives", None)
        x["questions"] = [q for q in x["questions"] if q["kind"] != "lead_alternatives"]
        x["try"]["lines_ko"] = [s for s in x["try"]["lines_ko"] if not s.startswith(NAME)]
        for k in ("created", "timing", "excerpts"):
            x.pop(k)
        x["try"].pop("on")
    assert J == J0


def test_the_extra_run_is_cached_and_leaves_the_other_entries_alone(go, tmp_path):
    J0, _, _, runs0 = go("off", try_detectors=OFF)
    assert runs0 == [(0, None), (1, None)]
    J, _, _, runs = go("on")
    assert runs == [FINE_RUN]                                                 # only the finer cut is new
    assert {t["stage"] for t in J["timing"] if t["status"] == "computed"} == {"game_fine"}
    J, _, _, runs = go("again", manifest=MF.validate({"grid": {"bar1_shift_beats": 1}}))
    assert runs == [] and J["roles"]["lead"]["alternatives"]["entries"]       # it does not depend on the grid


@pytest.mark.parametrize("why", ["failed", "empty", "instrumental", "ear"])
def test_without_a_second_opinion_there_is_no_run_and_no_word(go, monkeypatch, why):
    inner = PL.run_ear

    def ear(paths, croot, d, job):
        if job["task"] == "melody" and why == "failed":
            raise PL.WorkerError("melody 실패")
        r = inner(paths, croot, d, job)
        return {"notes": []} if job["task"] == "melody" and why == "empty" else r
    monkeypatch.setattr(PL, "run_ear", ear)
    if why == "instrumental":
        vp = PL.FE.vocal_presence
        monkeypatch.setattr(PL.FE, "vocal_presence", lambda f: {**vp(f), "active_share": 0.0})
    J, md, _, runs = go("o", **({"lead": "ear"} if why == "ear" else {}))
    _silent(J, md, runs)


def test_a_failed_extra_run_costs_the_list_only(go, monkeypatch, capsys):
    _, _, midi0, _ = go("off", try_detectors=OFF)
    ok = GAME.run_game

    def broken(*a, seg_threshold=None, **k):
        if seg_threshold:
            raise PL.WorkerError("GAME이 실패했습니다(exit 1)", tail="CUDA out of memory")
        return ok(*a, seg_threshold=seg_threshold, **k)
    monkeypatch.setattr(GAME, "run_game", broken)
    J, md, midi, _ = go("o")
    assert midi == midi0 and J["skipped"] == [] and "ROLE_SKIPPED" not in J["headline"]["codes"]
    assert J["roles"]["lead"]["alternatives"] == {"problem": "GAME을 한 번 더 돌리지 못했습니다"}
    assert f"{NAME}: 건너뛰었습니다 (GAME을 한 번 더 돌리지 못했습니다)" in md
    assert not any(q["kind"] == "lead_alternatives" for q in J["questions"])
    assert "한 번 더 돌리지 못해" in capsys.readouterr().err


def test_the_threshold_reaches_game_only_when_asked(tmp_path, monkeypatch):
    seen = []

    class P:
        returncode, stdout, stderr = 0, "", ""
    monkeypatch.setattr(GAME.subprocess, "run", lambda cmd, **k: seen.append(cmd) or P())
    for i, kw in enumerate(({}, {"seg_threshold": GAME.FINE_SEG_THRESHOLD})):
        GAME.run_game(tmp_path / "py", tmp_path, tmp_path / "m.pt", tmp_path / "v.wav", tmp_path / f"o{i}", **kw)
    assert "--seg-threshold" not in seen[0] and seen[1][-2:] == ["--seg-threshold", "0.1"]


def test_no_place_is_listed_in_a_bar_the_manifest_leaves_without_a_lead(go, monkeypatch):
    """Another voice is heard where GAME wrote nothing. Once a reviewer has said that the bar has no lead, the rest is
    theirs and is not offered back."""
    a = 0.5 + 72 * Q                                              # eight beats after the tune
    game, ear = GAME.run_game, PL.run_ear

    def run_game(*x, seg_threshold=None, **k):
        r = game(*x, seg_threshold=seg_threshold, **k)
        return dict(r, notes=r["notes"] + [[a, a + 2 * Q, 67.0]]) if seg_threshold else r

    def run_ear(paths, croot, d, job):
        r = ear(paths, croot, d, job)
        return dict(r, notes=r["notes"] + [[a, a + 2 * Q, 67, 0.5]]) if job["task"] == "melody" else r
    monkeypatch.setattr(GAME, "run_game", run_game)
    monkeypatch.setattr(PL, "run_ear", run_ear)
    J, md, *_ = go("on")
    E = J["roles"]["lead"]["alternatives"]["entries"]
    assert E[-1]["kinds"] == ["rest"] and "쉼표→G4" in md
    bar = E[-1]["bar"]
    J1, md1, *_ = go("mute", manifest=MF.validate({"lead": {"voice": [{"bars": [bar, bar], "use": "mute"}]}}))
    assert J1["roles"]["lead"]["alternatives"]["entries"] == E[:-1] and "쉼표→" not in md1
