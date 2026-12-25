"""The chord stage works through the tempo segments one by one. When it fails on all of them it is a failed stage (left
out, said so, never cached); when it fails on some, the report names them. The worker runs for real, in its own process,
on a stand-in mabi-ear package; the other stages are mocked."""
import json

import pytest

from punchstrip_draft import pipeline as PL
from test_pipeline import Q, _paths, _write_mix, mocked  # noqa: F401

RUN_EAR = PL.run_ear                 # the shipped one, before `mocked` replaces it
SERVER = """
class EarError(Exception):
    pass


def tool_stem_chords(paths, bpm, first, ts, bass_stem_path=None):
    if {fails}:
        raise EarError("cannot read this")
    beats = [dict(measure=m, beat=b, root="C", quality="maj", confidence=0.8) for m in range(1, 60) for b in (1, 2, 3, 4)]
    return dict(result=dict(beats=beats[:{n}], key="C major"))
"""


@pytest.fixture
def ear(mocked, tmp_path, monkeypatch):  # noqa: F811
    """ear(condition): the stand-in mabi-ear fails where the condition on `first` (first downbeat, s) holds."""
    inner = PL.run_ear
    monkeypatch.setattr(PL, "run_ear",
                        lambda paths, croot, d, job: (RUN_EAR if job["task"] == "chords" else inner)(paths, croot, d, job))
    monkeypatch.setattr(PL, "ear_fingerprint", lambda pkg: "same")       # so only the cache rule itself is tested

    def write(fails, n=240):
        p = tmp_path / "mabiear"
        p.mkdir(exist_ok=True)
        (p / "__init__.py").write_text("", encoding="utf-8")
        (p / "server.py").write_text(SERVER.format(fails=fails, n=n), encoding="utf-8")
    return write


def two_segments(monkeypatch):
    one = PL._tool_segments

    def split(grid):
        s = one(grid)[0]
        cut = grid.bars[16].start
        return [dict(s, end=cut), dict(s, start=cut, first_downbeat=round(cut, 4))]
    monkeypatch.setattr(PL, "_tool_segments", split)


def chord_status(R):
    return [t["status"] for t in R["timing"] if t["stage"] == "chords"]


@pytest.mark.parametrize("segments", [1, 2])
def test_failure_on_every_segment_is_a_skipped_stage_and_never_cached(ear, tmp_path, monkeypatch, capsys, segments):
    if segments == 2:
        two_segments(monkeypatch)
    mix, paths = _write_mix(tmp_path / "s.wav"), _paths(tmp_path)
    ear("True")
    for k in (1, 2):                                                     # the second run must not find a "success"
        R = PL.run(mix, tmp_path / f"o{k}", paths, PL.Options(quiet=True))
        assert R["headline"]["label"] == "draft" and "ROLE_SKIPPED" in R["headline"]["codes"]
        assert [(s["stage"], s["role"]) for s in R["skipped"]] == [("chords", "chord_hint")]
        assert "EarError" in R["skipped"][0]["reason"] and chord_status(R) == []
        assert "chord_hint 없이 계속합니다" in capsys.readouterr().err
        md = (tmp_path / f"o{k}" / "draft_report.md").read_text(encoding="utf-8")
        assert "chord_hint 빠짐" in md and "- chord_hint: 없음" in md and "None" not in md
    ear("False")                                                         # repaired: the same cache folder recovers
    R = PL.run(mix, tmp_path / "o3", paths, PL.Options(quiet=True))
    assert chord_status(R) == ["computed"] and not R["skipped"] and R["roles"]["chords"]["beats"] > 100
    assert R["roles"]["chords"]["errors"] == []


def test_failure_on_one_segment_is_named_in_the_report(ear, tmp_path, monkeypatch):
    two_segments(monkeypatch)
    mix, paths = _write_mix(tmp_path / "s.wav"), _paths(tmp_path)
    ear("first > 20")
    for k, status in ((1, "computed"), (2, "cached")):
        R = PL.run(mix, tmp_path / f"o{k}", paths, PL.Options(quiet=True))
        n = len(R["grid"]["bars"])
        assert chord_status(R) == [status] and not R["skipped"]
        (e,) = R["roles"]["chords"]["errors"]
        assert e["bars"] == [17, n] and e["error"].startswith("EarError") and e["end_sec"] > e["start_sec"] > 20
        md = (tmp_path / f"o{k}" / "draft_report.md").read_text(encoding="utf-8")
        line = next(x for x in md.splitlines() if x.startswith("- chord_hint"))
        assert f"17-{n}마디" in line and "EarError" in line and "실패" in line
        assert R["roles"]["chords"]["beats"] > 40


def test_nothing_from_the_segments_that_worked_is_a_failure_too(ear, tmp_path, monkeypatch):
    two_segments(monkeypatch)
    ear("first > 20", n=0)
    R = PL.run(_write_mix(tmp_path / "s.wav"), tmp_path / "o", _paths(tmp_path), PL.Options(quiet=True))
    assert [s["stage"] for s in R["skipped"]] == ["chords"]


@pytest.mark.parametrize("old", [{"chords": [], "key": None, "errors": ["EarError: cannot read this"]},
                                 {"chords": [[0.5, 1.0, "C", "maj", 0.8]], "key": None, "errors": ["EarError: x"]}])
def test_a_failed_result_an_older_version_cached_is_computed_again(ear, tmp_path, old):
    mix, paths = _write_mix(tmp_path / "s.wav"), _paths(tmp_path)
    ear("False")
    good = PL.run(mix, tmp_path / "o1", paths, PL.Options(quiet=True))
    (f,) = (tmp_path / "cache").glob("*/chords-*/result.json")
    f.write_text(json.dumps(old), encoding="utf-8")
    R = PL.run(mix, tmp_path / "o2", paths, PL.Options(quiet=True))
    assert chord_status(R) == ["computed"] and R["roles"]["chords"] == good["roles"]["chords"]
    assert {t["status"] for t in R["timing"] if t["stage"] not in ("chords", "total")} == {"cached"}
