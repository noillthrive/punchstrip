"""What the report says of a recording whose two channels differ: one line and one value when their mean lost half the
amplitude or more, the bars a mabi-ear tool left open, nothing about a mono recording. And nothing of it changes what a run
reads: stages that hear the channel mean keep their place in the cache. mabi-ear and the models are made up here."""
import json

import numpy as np
import pytest
import soundfile as sf

from punchstrip_draft import audio as A
from punchstrip_draft import ear_worker, models
from punchstrip_draft import pipeline as PL
from punchstrip_draft import report as RP
from punchstrip_draft.config import WorkerError
from test_draft_detectors import sibling_mabiear  # noqa: F401
from test_pipeline import DOWN, _paths, _write_mix, mocked  # noqa: F401
from test_sounding import run  # noqa: F401
from test_stereo_cancel import GONE, NOT_MEASURED, NOTHING, _fake_mabiear, found, questions, says

TASK = {"lead": "melody", "bass": "bass_raw", "chords": "chords"}
CALM = "좌우를 따로 읽었습니다"
LINE = "- 좌우 상쇄: "


def told(md):
    return [x for x in md.splitlines() if GONE in x and "에이전트용" not in x]


def two(path, right):
    """The mix of the pipeline tests with its right channel times `right`."""
    y, sr = sf.read(str(_write_mix(path)), always_2d=True)
    sf.write(str(path), y * [1, right], sr, subtype="FLOAT")
    return path


# ----------------------------------------------------------------------------------- the mean lost half or more

@pytest.mark.parametrize("right,want", [(1, None), (0, None), (-0.26, None), (-0.27, -6.0), (-0.6, -12.3), (-1, -60.0)])
def test_a_run_that_goes_on_says_how_much_the_mean_of_the_channels_lost(mocked, tmp_path, right, want):  # noqa: F811
    """At 6 dB and more one value and one line, below it neither. The line says it in the words of a run that stopped."""
    mix = two(tmp_path / "s.wav", right)
    R = PL.run(mix, tmp_path / "o", _paths(tmp_path), PL.Options(quiet=True))
    J = json.loads((tmp_path / "o" / "draft_report.json").read_text(encoding="utf-8"))
    md = (tmp_path / "o" / "draft_report.md").read_text(encoding="utf-8")
    lines = [x for x in md.splitlines() if x.startswith(LINE)]
    assert ("mean_loss_db" in J["input"]) == bool(lines) == (want is not None) and len(lines) <= 1
    if want is None:
        assert A.cancel_note(mix) is None and not told(md)
        return
    assert J["input"]["mean_loss_db"] == pytest.approx(want, abs=0.06) and R["input"] == J["input"]
    same = lines[0].removeprefix(LINE).split(". ")[0]
    assert A.cancel_note(mix).startswith(same + ". 이 도구는 좌우를 합쳐서 분석하므로 ") and "~" not in lines[0]
    assert ("거의 아무 소리도" in same) == (want == -60.0) and told(md) == lines


# -------------------------------------------------------------------------------- the bars a tool left open

BAR2 = DOWN[0]                                              # bar 1 holds what sounds before the first downbeat


def sec(*places):
    """(bar, from, to) in bars of 2 s -> seconds."""
    return [[BAR2 + 2 * (n - 2 + a), BAR2 + 2 * (n - 2 + b)] for n, a, b in places]


def block(read, unresolved=()):
    """The `stereo` block of mabi-ear's bass_notes_sec."""
    return {"handled": "warned" if unresolved or not read else "per_channel", "warning": "x", "read_sec": sec(*read),
            "unresolved_sec": sec(*unresolved), "signals": []}


def bass(b):
    return {"bass_raw": lambda r: {**r, "stereo": b, "stereo_handled": b["handled"]}}


HELD = [(5, 0.1, 0.32), (5, 0.35, 0.57), (12, 0.8, 1), (13, 0, 0.5)]            # notes with short gaps between them
OPEN = [[5, 5], [12, 13]]


def test_the_seconds_a_tool_left_open_are_bars_of_the_report(run):  # noqa: F811
    J, md = run(stereo=says(bass=found((5, 5), (12, 13))), **bass(block([], HELD)))
    x = J["roles"]["bass"]["stereo"]
    assert x["bars"] == x["unresolved_bars"] == OPEN and x["handled"] == "warned"
    q, = questions(J)
    assert q["codes"] == ["BASS_STEREO_CANCEL"] and q["bars"] == OPEN and CALM not in md


@pytest.mark.parametrize("stage", ["finds nothing", "fails"])
def test_open_seconds_are_not_lost_when_the_measure_on_the_grid_says_nothing(run, stage):  # noqa: F811
    def fails(r):
        raise WorkerError("mabi-ear 작업 'stereo'이(가) 실패했습니다(X)")
    J, md = run(stereo=fails if stage == "fails" else says(sec=sec(*HELD)), **bass(block([], HELD)))
    x = J["roles"]["bass"]["stereo"]
    assert x["measured"] and x["bars"] == x["unresolved_bars"] == OPEN
    assert J["roles"]["lead"]["stereo"]["measured"] == x["ask"]["measured"] == (stage != "fails")
    # the tool's own seconds are those of the lower limit: without the stage nobody knows which of them the report asks about
    assert [q["bars"] for q in questions(J)] == ([OPEN] if stage != "fails" else []) and "잰 에너지" not in md
    assert sum(NOT_MEASURED in y and "(lead, bass, chord_hint)" in y for y in md.splitlines()) == (stage == "fails")


@pytest.mark.parametrize("over,bars", [(0.0, [[5, 5]]), (0.02, [[5, 5]]), (0.05, [[5, 6]])])
def test_a_place_that_ends_at_a_bar_line_is_not_a_place_in_the_next_bar(run, over, bars):  # noqa: F811
    """mabi-ear counts in steps of 0.05 s, so the end of a place may lie that far past the bar line."""
    J, _ = run(**bass(block([], [(5, 0.5, 1 + over)])))
    assert J["roles"]["bass"]["stereo"]["bars"] == bars


def test_open_bars_do_not_depend_on_what_happens_to_the_notes(run, tmp_path, monkeypatch):  # noqa: F811
    """They come from the stem on the final grid: splitting, merging, the detectors and the manifest change notes only."""
    b, seen, files, count = block([], HELD), [], [], {}
    monkeypatch.setattr(PL, "ear_fingerprint", lambda pkg: str(len(seen)))                # every run computes them again
    every = {"bars": [1, 33]}

    def lost(r):                                            # bars without a pitch: the detectors work in those only
        return {**bass(b)["bass_raw"](r), "frames": {**r["frames"], "voiced": [0] * len(r["frames"]["voiced"])}}

    def finds(r):
        return {"attacks": [{**x, "pitch": 40 if x["t"] > 40 else None} for x in r["attacks"]],
                "octave": [{**x, "lower": True} for x in r["octave"]],
                "octave_reasons_interp": r["octave_reasons_interp"]}
    for name, manifest, opts, ear in (
            ("split", None, {"bass_mode": "split"}, {}), ("merge", None, {"bass_mode": "merge"}, {}),
            ("answered", {"bass": {"repeats": [{**every, "mode": "merge"}]}}, {"bass_mode": "none"}, {}),
            ("higher", {"bass": {"octave": [{**every, "shift": 12}]}}, {}, {}),
            ("fewer", {"bass": {"drop": [{"pos": f"5:{k}:0"} for k in (1, 2, 3, 4)]}}, {}, {}),
            ("detectors", None, {}, {"bass_raw": lost, "bass_detect": finds})):
        J, _ = run(stereo=says(bass=found((5, 5), (12, 13))), manifest=manifest, opts=opts, **{**bass(b), **ear})
        seen.append((J["roles"]["bass"]["stereo"], [q["bars"] for q in questions(J)]))
        files.append((tmp_path / "o" / "roles.mid").read_bytes())
        count[name] = J["roles"]["bass"]["notes"]
    d = J["roles"]["bass"]["detectors"]
    assert d["bass"]["added"] and d["bass-octave"]["lowered"] and count["fewer"] == count["split"] - 4 > count["merge"]
    assert len(set(files)) == 5 and files[1] == files[2]                                  # the two ways to merge are the same
    assert seen[0][0]["unresolved_bars"] == OPEN and seen[0][1] == [OPEN] and all(x == seen[0] for x in seen)


ALL = [(5, 0.1, 0.9), (12, 0, 1), (13, 0, 0.5)]


@pytest.mark.parametrize("b,left,settled", [
    (block(ALL), [], 3), (block(ALL, [(12, 0.1, 0.12)]), [], 3), (block(ALL, [(12, 0.1, 0.2)]), [[12, 12]], 2),
    (block(ALL[1:]), [[5, 5]], 2), (block(ALL, [(5, 0.2, 0.8), (13, 0, 0.5)]), [[5, 5], [13, 13]], 1),
    (block(ALL, ALL), OPEN, 0), (block([(20, 0, 1)]), OPEN, 0)])
def test_only_the_bars_left_open_are_asked_about(run, b, left, settled):  # noqa: F811
    J, md = run(stereo=says(bass=found((5, 5), (12, 13))), **bass(b))
    x = J["roles"]["bass"]["stereo"]
    assert x["bars"] == OPEN and x["handled"] == ("warned" if left else "per_channel") and x.get("unresolved_bars", []) == left
    assert [q["bars"] for q in questions(J)] == ([left] if left else [])
    assert any("BASS_STEREO_CANCEL" in s["codes"] for s in J["sections"]) == bool(left)
    line = [y for y in told(md) if CALM in y]
    assert len(line) == bool(settled) and (not left or not line or f"3마디 중 {settled}마디는" in line[0])


@pytest.mark.parametrize("n,open_bars,asked", [(20, range(3, 4), [[3, 3]]), (20, range(1, 21), None), (25, range(1, 21), None),
                                               (20, range(0), [])])
def test_bars_left_open_decide_whether_it_is_most_of_the_song(run, n, open_bars, asked):  # noqa: F811
    J, md = run(stereo=says(bass=found((1, n))), **bass(block([(i, 0, 1) for i in range(1, n + 1)], [(i, 0, 1) for i in open_bars])))
    whole = [y for y in told(md) if "곡 전체" in y]
    assert [q["bars"] for q in questions(J)] == ([asked] if asked else []) and len(whole) == (asked is None)
    assert all("33마디 중 20마디" in y for y in whole) and J["roles"]["bass"]["stereo"]["bars_total"] == n
    calm = [y for y in told(md) if CALM in y]
    assert len(calm) == (n > len(open_bars))
    assert not calm or (f"33마디 중 {n}마디" if not open_bars else f"{n}마디 중 {n - len(open_bars)}마디는") in calm[0]


# ------------------------------------------------------------------------------ what each role's tool says it did

@pytest.mark.parametrize("role", list(TASK))
@pytest.mark.parametrize("how", ["warned", None, "pooled", "per_channel"])
def test_a_role_is_asked_about_unless_its_tool_read_both_channels(run, role, how):  # noqa: F811
    J, md = run(stereo=says(**{role: found((5, 5), (12, 13))}), opts={"lead": "ear"},
                **{TASK[role]: lambda r: {**r, **({"stereo_handled": how} if how else {})}})
    x, both = J["roles"][role]["stereo"], how in RP.STEREO_HANDLED
    assert x["bars"] == OPEN and x.get("handled") == how and x.get("unresolved_bars") == (None if both else OPEN)
    assert [q["codes"] for q in questions(J)] == ([] if both else [[RP.STEREO_CODE[role]]]) and (CALM in md) == both
    assert any(RP.STEREO_CODE[role] in s["codes"] for s in J["sections"]) == (not both)
    if both:
        line, = told(md)
        assert line.startswith("   " + LINE) and RP.where_text(x["bars"], x["times"]) in line and "~" not in line


def test_a_lead_of_game_is_open_whatever_the_second_tracker_did(run):  # noqa: F811
    """GAME reads the mean of the vocal stem and wrote these notes."""
    J, _ = run(stereo=says(lead=found((5, 5))), melody=lambda r: {**r, "stereo_handled": "per_channel"})
    x = J["roles"]["lead"]["stereo"]
    assert "handled" not in x and x["unresolved_bars"] == [[5, 5]] and [q["codes"] for q in questions(J)] == [["LEAD_STEREO_CANCEL"]]


def test_an_instrumental_lead_follows_the_tracker_that_gave_it(run, monkeypatch):  # noqa: F811
    monkeypatch.setattr(PL.FE, "vocal_presence", lambda feats: {"active_share": 0.0})
    J, md = run(stereo=says(lead=found((5, 5))), melody=lambda r: {**r, "stereo_handled": "per_channel"})
    assert not questions(J) and J["roles"]["lead"]["stereo"]["handled"] == "per_channel" and CALM in md


EAR = '''
import json
from pathlib import Path
BLOCKS = json.loads(Path(__file__).with_name("blocks.json").read_text(encoding="utf-8"))

def reply(**r):
    b = BLOCKS.pop(0) if BLOCKS else None
    return {**r, **({"stereo": b} if b else {})}

def bass_notes_sec(p, lo, hi):
    return reply(notes=[], frames={})

def tool_stem_melody_notes(p, bpm, first, ts, method="auto"):
    return {"result": reply(notes=[{"sec": 1.0, "sec_end": 1.5, "pitch": 60, "confidence": 0.5}])}

def tool_stem_chords(paths, bpm, first, ts, bass_stem_path=None):
    return {"result": reply(beats=[{"measure": 1, "beat": 1, "root": "C", "quality": "maj"}], key="C major")}
'''
W, C, P, OLD = {"handled": "warned"}, {"handled": "per_channel"}, {"handled": "pooled"}, {"warning": "x"}
SEG = {"start": 0.0, "end": 9.0, "bpm_quarter": 120, "first_downbeat": 0.0, "ts": "4/4"}


def reads(monkeypatch, tmp_path, task, blocks):
    """The worker's result when the tools of a made-up mabi-ear give these `stereo` blocks one after the other."""
    _fake_mabiear(monkeypatch, tmp_path, "")
    pkg = tmp_path / "pkg" / "mabiear"
    (pkg / "blocks.json").write_text(json.dumps(blocks), encoding="utf-8")
    for name in ("server", "stems"):
        (pkg / f"{name}.py").write_text(EAR, encoding="utf-8")
    return ear_worker.TASKS[task]({"bass_raw": {"bass": "b.wav"}, "melody": {"vocals": "v.wav", "bpm": 120, "first": 0.0, "ts": "4/4"},
                                   "chords": {"paths": ["o.wav"], "bass": "b.wav", "segments": [SEG] * len(blocks)}}[task])


@pytest.mark.parametrize("task", ["bass_raw", "melody", "chords"])
@pytest.mark.parametrize("b,want", [(W, "warned"), (C, "per_channel"), (P, "pooled"), (OLD, None), (None, None), ({"handled": "?"}, None)])
def test_the_worker_passes_on_what_the_tool_did(monkeypatch, tmp_path, task, b, want):
    r = reads(monkeypatch, tmp_path, task, [b])
    assert r.get("stereo_handled") == want and ("stereo_handled" in r) == bool(want)
    assert task != "bass_raw" or r.get("stereo") == b                                    # with its seconds, if it has any


@pytest.mark.parametrize("blocks,want", [([P, None, P], "pooled"), ([P, C, None], "per_channel"), ([P, W, C], "warned"),
                                         ([P, OLD, C], None), ([None, None, None], None)])
def test_the_worst_segment_speaks_for_the_chords(monkeypatch, tmp_path, blocks, want):
    assert reads(monkeypatch, tmp_path, "chords", blocks).get("stereo_handled") == want


# ------------------------------------------------------------------------------------------- a mono recording

def one_or_two(path, mono):
    """The mix of the pipeline tests with the same samples in both channels, or with a trace of difference."""
    y, sr = sf.read(str(_write_mix(path)), always_2d=True)
    y = y[:, [0, 0]]
    sf.write(str(path), y + (0 if mono else 1e-4) * np.sin(np.arange(len(y)))[:, None] * [1, -1], sr, subtype="FLOAT")
    return path


@pytest.mark.parametrize("mono", [True, False])
@pytest.mark.parametrize("lead", ["game", "ear"])
def test_nothing_speaks_of_two_channels_in_the_report_of_a_mono_recording(mocked, monkeypatch, tmp_path, mono, lead):  # noqa: F811
    """Every tool says of its stem that it cancels: the measure on the grid, the bass block with its seconds, the others."""
    named = {**block([], [(9, 0, 1), (20, 0, 1)]), "signals": [{"affected_pct_exact": 0.2, "strongest": ["A1"]}]}
    _fake_mabiear(monkeypatch, tmp_path, "LOSS_DB = 6.0\n"
                                         f"def open_block(p, lo, hi, loss_db=LOSS_DB, exact=False):\n    return {named}\n"
                                         "def cancelling(plus, minus, spans, lo, hi, loss_db=LOSS_DB, exact=False):\n"
                                         "    return {'measures_at': [[5, 6]], 'measures': [], 'strongest': ['E2'], 'affected_pct': 0.1}\n")
    inner = PL.run_ear

    def run_ear(paths, croot, d, job):
        if job["task"] == "stereo":
            return ear_worker.stereo(job)
        r = inner(paths, croot, d, job)
        b = block([], [(9, 0, 1), (20, 0, 1)])
        return {**r, "stereo_handled": "warned", "stereo": b} if job["task"] in TASK.values() else r
    monkeypatch.setattr(PL, "run_ear", run_ear)
    R = PL.run(one_or_two(tmp_path / "s.wav", mono), tmp_path / "o", _paths(tmp_path), PL.Options(quiet=True, lead=lead, n_excerpts=12))
    md = (tmp_path / "o" / "draft_report.md").read_text(encoding="utf-8")
    roles = {r: R["roles"][r]["stereo"] for r in RP.STEREO_CODE}
    if mono:
        assert all(x == {**NOTHING, "stem": x["stem"], "ask": {**NOTHING, "loss_db": -12.0}} for x in roles.values())
        assert not questions(R) and "STEREO" not in json.dumps([R["sections"], R["questions"], R["excerpts"]])
        assert {e["channels"] for e in R["excerpts"]} == {1} and "mean_loss_db" not in R["input"]
        assert not any(x in md for x in (GONE, CALM, "좌우 상쇄", NOT_MEASURED))
    else:
        assert roles["bass"]["bars"] == [[5, 6], [9, 9], [20, 20]] and len(questions(R)) == 3 and GONE in md
        assert {e["channels"] for e in R["excerpts"]} == {1, 2}


@pytest.mark.parametrize("mono", [True, False])
def test_wide_residue_in_the_stems_of_a_mono_recording_is_no_cancelling_sound(sibling_mabiear, mocked, monkeypatch, tmp_path, mono):  # noqa: F811
    """The mabi-ear of this tree on stems with a residue of the separation at -10 dB in opposite phase: it finds that in a
    stem of either recording; the report has it for the stereo one only."""
    inner, make = PL.run_ear, models.separate

    def separate(mix, d, *a, **k):
        r = make(mix, d, *a, **k)
        for name, lo, hi in (("bass", 700, 950), ("other", 3000, 4000)):
            y, sr = sf.read(str(d / f"{name}.wav"), always_2d=True)
            y = y if y.any() else y + 0.05 * np.sin(2 * np.pi * 262 * np.arange(len(y)) / sr)[:, None]
            f = np.fft.rfftfreq(len(y), 1 / sr)
            z = np.fft.irfft(np.fft.rfft(np.random.default_rng(9).standard_normal(len(y))) * ((f > lo) & (f < hi)), len(y))
            sf.write(str(d / f"{name}.wav"), y + (z * y.std() * 10 ** (-10 / 20) / z.std())[:, None] * [1, -1], sr, subtype="FLOAT")
        return r
    monkeypatch.setattr(models, "separate", separate)
    said = {}

    def run_ear(paths, croot, d, job):
        if job["task"] not in ("stereo", "bass_raw"):
            return inner(paths, croot, d, job)
        said[job["task"]] = ear_worker.TASKS[job["task"]](job)
        return said[job["task"]]
    monkeypatch.setattr(PL, "run_ear", run_ear)
    R = PL.run(one_or_two(tmp_path / "s.wav", mono), tmp_path / "o", _paths(tmp_path), PL.Options(quiet=True))
    _, stems = sibling_mabiear
    assert ("stereo" in said["bass_raw"]) == ("unresolved_sec" in open(stems.__file__, encoding="utf-8").read())
    assert {r: bool(R["roles"][r]["stereo"]["bars"]) for r in RP.STEREO_CODE} == {"lead": False, "bass": not mono, "chords": not mono}
    assert bool(questions(R) or any(R["roles"][r]["stereo"]["ask"]["whole_song"] for r in RP.STEREO_CODE)) == (not mono)
    assert mono == ({e["channels"] for e in R["excerpts"]} == {1}) == (GONE not in (tmp_path / "o" / "draft_report.md").read_text(encoding="utf-8"))


def test_a_mono_file_and_two_equal_channels_give_the_same_run(mocked, tmp_path):  # noqa: F811
    """roles.mid byte for byte, and the report but for what names the file and the clock."""
    both = one_or_two(tmp_path / "two.wav", True)
    y, sr = sf.read(str(both), always_2d=True, dtype="float32")
    (tmp_path / "m").mkdir()
    sf.write(str(tmp_path / "m" / "two.wav"), y[:, 0], sr)
    out = []
    for name, f in (("a", both), ("b", tmp_path / "m" / "two.wav")):
        R = PL.run(f, tmp_path / name, _paths(tmp_path / f"p{name}"), PL.Options(quiet=True))
        R = json.loads(json.dumps({k: v for k, v in R.items() if k not in ("created", "timing")}))
        R["input"].pop("sha256_16")
        out.append((R, (tmp_path / name / "roles.mid").read_bytes()))
    assert out[0] == out[1]


# ------------------------------------------------------------------------------------------------ the cache

# The folders in which 0.8.0 keeps the stages that hear the channel mean, for two passes of the separation and the notes of
# this file's song: they still hear it, so what 0.8.0 left there is used. A stage that is made to read something else needs
# a key of its own, and leaves this table.
KEPT = {1: {"separate": "4c3853a60f", "beats": "47387c06a6", "stem_feats": "b196cbb2f1", "drum_onsets": "12446b7e12",
            "salience": "cdd14e2927"},
        -1: {"separate": "88c131cadb", "beats": "47387c06a6", "stem_feats": "0f0aeea72b", "drum_onsets": "fa492325a3",
             "salience": "6bbd64f16e"}}
# What a change in mabi-ear makes anew: its own stages, and bass_tone, which is measured at the notes of bass_raw.
FROM_EAR = {"bass_raw", "bass_tone", "drums", "chords", "melody_vocals", "bass_detect", "stereo"}


@pytest.mark.parametrize("right", list(KEPT))
def test_what_an_earlier_version_left_in_the_cache_is_used(mocked, monkeypatch, tmp_path, right):  # noqa: F811
    paths, opts = _paths(tmp_path), PL.Options(quiet=True, shifts=2)
    mix, tool = two(tmp_path / "s.wav", right), paths.ear_pkg / "mabiear" / "stereo.py"
    tool.parent.mkdir()
    tool.write_text("A = 1\n", encoding="utf-8")
    PL.run(mix, tmp_path / "o", paths, opts)
    have = {d.name for d in (tmp_path / "cache").glob("*/*") if d.is_dir()}
    assert {f"{stage}-{key}" for stage, key in KEPT[right].items()} <= have, have

    def again(*a, **k):
        raise AssertionError("computed again")
    for name in ("separate", "beats"):
        monkeypatch.setattr(models, name, again)
    monkeypatch.setattr(PL.FE, "stem_feats", again)
    monkeypatch.setattr(PL.FE, "salience_notes", again)
    monkeypatch.setattr(PL, "onset_times", again)
    for change in (False, True):
        if change:
            tool.write_text("A = 2\n", encoding="utf-8")
        status = {t["stage"]: t["status"] for t in PL.run(mix, tmp_path / "o", paths, opts)["timing"]}
        assert [status[s] for s in KEPT[right]] == ["cached"] * 5
        assert {s for s, x in status.items() if x == "computed"} == (FROM_EAR if change else set())
