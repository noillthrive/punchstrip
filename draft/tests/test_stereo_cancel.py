"""Where left and right cancel in the average that the trackers listen to: what mabi-ear measured stands under its role in
the JSON, in the report's own bars, and is one question (a few bars) or one sentence (most of the song); what was not
measured is said to be so. A run that stops for want of sound names channels that cancel. All sound here is made up."""
import ast
import importlib
import json
import re
import sys

import numpy as np
import pytest
import soundfile as sf

from punchstrip_draft import audio as A
from punchstrip_draft import ear_worker, models
from punchstrip_draft import pipeline as PL
from punchstrip_draft import report as RP
from punchstrip_draft.config import InputError, WorkerError
from punchstrip_draft.grid import build_grid
from test_pipeline import DUR, _paths, _write_mix, mocked  # noqa: F401
from test_questions import _place
from test_sounding import run  # noqa: F401

SR = A.SR
GONE = "지워"                                              # the word of every sentence about cancelling channels
NOT_MEASURED = "지워지는 곳이 있는지 확인하지 못했습니다"


def found(*ranges):
    """What mabi-ear's stereo.cancelling returns for these measures (numbers invented)."""
    ms = [n for a, b in ranges for n in range(a, b + 1)]
    return {"affected_pct": 18.0, "strongest": ["E2"], "measures_at": [list(x) for x in ranges], "measures_total": len(ms),
            "measures": [{"measure": n, "bands": [{"note": "E2", "hz": [80, 85], "sec": 0.9, "loss_db": -60.0}],
                          "bands_total": 1} for n in ms[:40]]}


def says(ask=None, sec=None, **roles):
    """What the stage found of these roles, the same at both limits; or `ask` at the second one (role -> found), and `sec`,
    the seconds the bass is left open there."""
    return lambda r: {"roles": {**r["roles"], **roles}, "ask": {
        **r["ask"], "roles": {**r["ask"]["roles"], **(roles if ask is None else ask)}, "unresolved_sec": {"bass": sec or []},
        "whole": {"bass": {"affected_pct_exact": 7.0, "strongest": ["A1"]}} if sec else {}}}


NOTHING = {"measured": True, "bars": [], "bars_total": 0, "whole_song": False}


def questions(J):
    return [q for q in J["questions"] if q["kind"] == "stereo"]


# ------------------------------------------------------------------------------------------- in the report

def test_three_bars_of_the_bass_are_one_question_with_their_times(run, tmp_path, monkeypatch):  # noqa: F811
    J0, md0 = run()
    midi = (tmp_path / "o" / "roles.mid").read_bytes()
    monkeypatch.setattr(PL, "ear_fingerprint", lambda pkg: "another mabi-ear")          # so it is measured again
    J, md = run(stereo=says(bass=found((5, 5), (12, 13))))
    x = J["roles"]["bass"]["stereo"]
    bars = J["grid"]["bars"]
    assert x["measured"] and x["bars"] == [[5, 5], [12, 13]] and x["bars_total"] == 3 and not x["whole_song"]
    assert x["times"] == [[pytest.approx(bars[a - 1]["start"], abs=0.01), pytest.approx(bars[b - 1]["end"], abs=0.01)]
                          for a, b in x["bars"]]
    assert x["stem"] == "bass" and x["affected_pct"] == 18.0 and [p["bar"] for p in x["per_bar"]] == [5, 12, 13]
    assert x["per_bar"][0]["bands"][0]["loss_db"] == -60.0
    q, = questions(J)
    assert q["codes"] == ["BASS_STEREO_CANCEL"] and q["bars"] == x["bars"] and q["times"] == x["times"]
    assert "베이스" in q["text"] and "\n".join(RP.question_lines(J["questions"].index(q) + 1, q)) in md
    assert re.findall(r"\d+(?:–\d+)?(?=마디)", _place(q)) == ["5", "12–13"] and "roles.bass.stereo" in q["agent"]
    for s in J["sections"]:
        here = any(s["bars"][0] <= n <= s["bars"][1] for n in (5, 12, 13))
        assert ("BASS_STEREO_CANCEL" in s["hints"]["bass"]) == ("BASS_STEREO_CANCEL" in s["codes"]) == here
    # nothing about the other roles, and the notes and the verdict are what they were
    assert not J["roles"]["lead"]["stereo"]["bars"] and not J["roles"]["chords"]["stereo"]["bars"]
    assert (tmp_path / "o" / "roles.mid").read_bytes() == midi and J["headline"] == J0["headline"]
    assert not J["skipped"] and GONE not in md0


WORD = {"lead": "멜로디", "bass": "베이스", "chords": "화음"}


@pytest.mark.parametrize("last", [{"lead": 16, "bass": 17, "chords": 17}, {"lead": 17, "bass": 16, "chords": 0}])
def test_more_than_half_of_the_song_is_one_sentence_and_no_question(run, last):  # noqa: F811
    J, md = run(stereo=says(**{r: found((1, n)) for r, n in last.items() if n}))
    n, L = J["grid"]["n_bars"], md.splitlines()
    assert n == 33 and [q["codes"] for q in questions(J)] == [[RP.STEREO_CODE[r]] for r in last if last[r] == 16]
    told = [x for x in L if GONE in x and "에이전트용" not in x]
    assert len(told) == sum(map(bool, last.values()))
    for role, k in last.items():
        x, code, mine = J["roles"][role]["stereo"], RP.STEREO_CODE[role], [t for t in told if WORD[role] in t.split("좌우")[0]]
        assert x["whole_song"] == (k == 17) and x["bars_total"] == k and len(mine) == bool(k) and x.get("code") == (code if k else None)
        assert any(code in s["codes"] for s in J["sections"]) == (k == 16)
        if k == 17:
            at = L.index(mine[0])
            assert mine[0].startswith("   - 곡 전체: ") and f"({n}마디 중 17마디)" in mine[0]
            assert L[at + 1].startswith("   - 에이전트용: ") and f"roles.{role}.stereo" in L[at + 1]
            assert next(y for y in reversed(L[:at]) if y.startswith("- ")).startswith(f"- {RP.ROLE_TRACK[role]}: ")
    assert all(e["channels"] == (2 if e["bars"][0] <= 17 else 1) for e in J["excerpts"])


def test_nothing_cancels_nothing_is_said(run):  # noqa: F811
    J, md = run()
    for role, stem in (("lead", "vocals"), ("bass", "bass"), ("chords", "other")):
        assert J["roles"][role]["stereo"] == {**NOTHING, "stem": stem, "ask": {**NOTHING, "loss_db": -12.0}}
    assert not questions(J) and GONE not in md and "STEREO" not in json.dumps([J["sections"], J["questions"]])
    assert {e["channels"] for e in J["excerpts"]} == {1}


def test_the_excerpt_of_cancelling_bars_keeps_both_channels(run, tmp_path, monkeypatch):  # noqa: F811
    """A mono cut would lose the very sound the question is about."""
    def inverted(path):
        y, sr = sf.read(str(_write_mix(path)), always_2d=True)
        sf.write(str(path), y * [1, -1], sr)
        return path
    import test_sounding
    monkeypatch.setattr(test_sounding, "_write_mix", inverted)
    J, _ = run(stereo=says(chords=found((20, 20))), opts={"n_excerpts": 12})
    seen = set()
    for e in J["excerpts"]:
        y, _ = sf.read(str(tmp_path / "o" / e["file"]), always_2d=True)
        holds = e["bars"][0] <= 20 <= e["bars"][1]
        assert y.shape[1] == e["channels"] == (2 if holds else 1) and (np.abs(y).max() > 0.1) == holds
        seen.add(holds)
    assert seen == {True, False}


def test_a_role_that_was_left_out_is_not_asked_about(run):  # noqa: F811
    def fails(r):
        raise WorkerError("mabi-ear 작업 'bass_raw'이(가) 실패했습니다(X)")
    J, md = run(bass_raw=fails, stereo=says(bass=found((5, 5))))
    assert J["roles"]["bass"]["stereo"]["bars"] == [[5, 5]] and J["roles"]["bass"]["stereo"]["role_left_out"]
    assert not questions(J) and GONE not in md


# --------------------------------------------------------------------------------- what the worker is asked for

def _job(run, **more):  # noqa: F811
    jobs = []
    inner = PL.run_ear

    def spy(paths, croot, d, job):
        jobs.append(job)
        return inner(paths, croot, d, job)
    PL.run_ear, J = spy, None
    try:
        J, _ = run(**more)
    finally:
        PL.run_ear = inner
    job, = [j for j in jobs if j["task"] == "stereo"]
    return job, J


def test_the_bars_measured_are_the_bars_of_the_report(run):  # noqa: F811
    """After a short bar, a fixed grid of 4/4 bars would name the wrong ones."""
    for manifest in (None, {"grid": {"meter_changes": [{"bar": 9, "ts": "2/4", "bars": 1}]}}):
        job, J = _job(run, manifest=manifest)
        bars = J["grid"]["bars"]
        assert [b[0] for b in job["bars"]] == [b["n"] for b in bars] == list(range(1, len(bars) + 1))
        for (_, t0, t1), b in zip(job["bars"], bars):
            assert t0 == pytest.approx(max(0.0, b["start"]), abs=0.002) and t1 == pytest.approx(min(DUR, b["end"]), abs=0.002)
        assert {r: p.replace("\\", "/").rsplit("/", 1)[1] for r, p in job["signals"].items()} == {
            "lead": "vocals.wav", "bass": "bass.wav", "chords": "other.wav"}


def test_an_instrumental_is_measured_on_the_stem_its_lead_comes_from(run, monkeypatch):  # noqa: F811
    monkeypatch.setattr(PL.FE, "vocal_presence", lambda feats: {"active_share": 0.0})
    job, J = _job(run)
    assert job["signals"]["lead"] == job["signals"]["chords"] and J["roles"]["lead"]["stereo"]["stem"] == "other"


def _fake_mabiear(monkeypatch, tmp_path, src):
    pkg = tmp_path / "pkg" / "mabiear"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    if src:
        (pkg / "stereo.py").write_text(src, encoding="utf-8")
    for m in [m for m in sys.modules if m == "mabiear" or m.startswith("mabiear.")]:
        monkeypatch.delitem(sys.modules, m)
    monkeypatch.syspath_prepend(str(pkg.parent))
    importlib.invalidate_caches()


def test_the_worker_measures_each_stem_on_the_given_bars(monkeypatch, tmp_path):
    """At mabi-ear's own limit and at the one the report asks from, which it passes: mabi-ear's LOSS_DB is what it was, in
    every call and after them."""
    _fake_mabiear(monkeypatch, tmp_path, "LOSS_DB = 6.0\n"
                                         "SEEN = []\n"
                                         "def cancelling(plus, minus, spans, lo, hi, loss_db=LOSS_DB, exact=False):\n"
                                         "    p, = plus\n"
                                         "    SEEN.append(LOSS_DB)\n"
                                         "    return None if p.name == 'v.wav' else {'got': [p.name, minus, spans, lo, hi, loss_db, exact]}\n"
                                         "def open_block(p, lo, hi, loss_db=LOSS_DB, exact=False):\n"
                                         "    SEEN.append(LOSS_DB)\n"
                                         "    s = {'affected_pct': 0.0, 'affected_pct_exact': 0.03, 'strongest': ['A1']}\n"
                                         "    assert exact\n"
                                         "    return {'unresolved_sec': [[lo, hi], [1.0, loss_db]], 'signals': [s]} if p.name == 'b.wav' else None\n")
    job = {"bars": [[1, 0.0, 1.5], [2, 1.5, 3.5]], "signals": {"lead": "v.wav", "bass": "b.wav"}, "ask_db": 12.0}

    def got(db, exact):
        return {"lead": None, "bass": {"got": ["b.wav", [], [(1, 0.0, 1.5), (2, 1.5, 3.5)], 23, 83, db, exact]}}
    share = {"bass": {"affected_pct_exact": 0.03, "strongest": ["A1"]}}
    for seconds, want, whole in ((["bass"], {"bass": [[23, 83], [1.0, 12.0]]}, share), (["lead"], {"lead": []}, {})):
        r = ear_worker.TASKS["stereo"]({**job, "seconds": seconds})
        assert r == {"roles": got(6.0, False), "ask": {"loss_db": -12.0, "roles": got(12.0, True), "unresolved_sec": want, "whole": whole}}
    measure = sys.modules["mabiear.stereo"]
    assert measure.LOSS_DB == 6.0 and measure.SEEN == [6.0] * 10


@pytest.mark.parametrize("src", [None, "def cancelling(p, loss_db=6): pass\n",
                                 "LOSS_DB = 6\ndef cancelling(p): pass\ndef open_block(p): pass\n",
                                 "def cancelling(p, loss_db=6): pass\ndef open_block(p): pass\n",
                                 "def cancelling(p, loss_db=6, exact=0): pass\ndef open_block(p, loss_db=6): pass\n"])
def test_the_worker_refuses_an_older_mabi_ear(monkeypatch, tmp_path, src):
    """Also one whose measure takes no limit: it could give the bars of its own limit only."""
    _fake_mabiear(monkeypatch, tmp_path, src)
    with pytest.raises(ear_worker.MabiEarTooOld, match="cancelling"):
        ear_worker.stereo({"bars": [], "signals": {}, "ask_db": 12.0})


def test_the_ranges_are_those_the_tools_of_this_tree_listen_to():
    """Read from the source of the mabi-ear beside this folder; nothing of it is imported."""
    src = RP.__file__.replace("\\", "/").rsplit("/", 3)[0] + "/analysis/mabiear/"
    try:
        server, stereo = (ast.parse(open(src + f, encoding="utf-8").read()) for f in ("server.py", "stereo.py"))
    except OSError:
        pytest.skip("not inside a punchstrip tree")
    funcs = {f.name: f for f in server.body if isinstance(f, ast.FunctionDef)}

    def signals(tool):
        """name -> its lo and hi as written, for each signal the tool gives to _stereo()."""
        for c in ast.walk(funcs[tool]):
            if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "dict":
                kw = {k.arg: k.value for k in c.keywords}
                if "lo" in kw and "name" in kw:
                    yield kw["name"].value, ast.unparse(kw["lo"]), ast.unparse(kw["hi"])
    for role, tool in (("lead", "tool_stem_melody_notes"), ("bass", "tool_stem_bass_notes")):
        a = funcs[tool].args
        default = dict(zip([x.arg for x in a.args][-len(a.defaults):], a.defaults))
        assert list(signals(tool)) == [("stem", "lo", "hi + 12")]
        assert ear_worker.STEREO_RANGE[role] == (default["range_low"].value, default["range_high"].value + 12)
    whole, = [ast.literal_eval(x.value) for x in stereo.body if isinstance(x, ast.Assign) and x.targets[0].id == "CHROMA_RANGE"]
    assert ("harmony", "CHROMA_RANGE[0]", "CHROMA_RANGE[1]") in set(signals("tool_stem_chords"))
    assert ear_worker.STEREO_RANGE["chords"] == whole
    cancelling, = [f for f in stereo.body if isinstance(f, ast.FunctionDef) and f.name == "cancelling"]
    assert [x.arg for x in cancelling.args.args][:5] == ["plus", "minus", "spans", "lo", "hi"]
    for name, more in (("cancelling", {"loss_db", "exact"}), ("open_block", {"loss_db", "exact"})):
        assert more <= {x.arg for f in stereo.body if isinstance(f, ast.FunctionDef) and f.name == name for x in f.args.args}
    # the lower limit is named in the agents' line, and the one the report asks from in every sentence
    own, = [ast.literal_eval(x.value) for x in stereo.body if isinstance(x, ast.Assign) and x.targets[0].id == "LOSS_DB"]
    asks = [q for q in RP.ASKS if q.kind == "stereo"]
    assert len(asks) == 3 and all(f" {RP.STEREO_ASK_DB:g} dB 넘게" in q.text and f"({own:g} dB 넘게" in q.agent for q in asks)


# --------------------------------------------------------------------------------- not measured is not "clean"

def _twice(tmp_path, change):
    """Two runs on one cache; between them `change` edits the cached stereo result. -> (report, md, status)"""
    mix, paths = _write_mix(tmp_path / "s.wav"), _paths(tmp_path)
    PL.run(mix, tmp_path / "o", paths, PL.Options(quiet=True))
    f, = (tmp_path / "cache").glob("*/stereo-*/result.json")
    f.write_text(json.dumps(change(json.loads(f.read_text(encoding="utf-8")))), encoding="utf-8")
    R = PL.run(mix, tmp_path / "o", paths, PL.Options(quiet=True))
    return R, (tmp_path / "o" / "draft_report.md").read_text(encoding="utf-8"), [
        t["status"] for t in R["timing"] if t["stage"] == "stereo"]


def test_a_cached_result_without_a_role_says_not_measured(mocked, tmp_path):  # noqa: F811
    R, md, status = _twice(tmp_path, lambda r: {"roles": {"lead": None, "chords": found((3, 3))}, "ask": {
        "roles": {"lead": None, "chords": found((3, 3))}, "unresolved_sec": {}, "whole": {}}})
    x = R["roles"]["bass"]["stereo"]
    assert status == ["cached"] and x["measured"] is False and x["reason"] and "bars" not in x
    line, = [x for x in md.splitlines() if NOT_MEASURED in x]
    assert "(bass)" in line and R["roles"]["lead"]["stereo"]["measured"] and len(questions(R)) == 1


def test_a_damaged_cached_result_is_measured_again(mocked, tmp_path):  # noqa: F811
    one = [{"roles": {}}, {"roles": {"bass": None}}, {"roles": {"bass": found((3, 4), (9, 9))}}]
    no = [{}, {"roles": []}, {"roles": {"bass": 3}}, {"roles": {"bass": {}}}, {"roles": {"bass": {"measures_at": [[3]]}}},
          {"roles": {"bass": {"measures_at": [["3", "4"]]}}}, {"roles": {"bass": {"measures_at": [[4, 3]]}}}]
    share = {"bass": {"affected_pct_exact": 0.02, "strongest": ["A1"]}}
    sec = {"unresolved_sec": {"bass": [[1, 2.5]], "lead": []}, "whole": share}
    good = [{**x, "ask": {**y, **sec}} for x in one for y in one]
    bad = [None, [], *one, *({**one[0], "ask": x} for x in (None, [], one[0], {**one[0], **sec, "unresolved_sec": []},
                                                            {**one[0], **sec, "unresolved_sec": {"bass": [["1", 2]]}}, sec,
                                                            *({**one[0], **sec, "whole": w} for w in (
                                                                None, {}, {"bass": None}, {"bass": {"affected_pct_exact": None}})))),
           *({**x, "ask": {**one[2], **sec}} for x in no), *({**one[2], "ask": {**x, **sec}} for x in no)]
    assert [PL._stereo_ok(tmp_path, r) for r in good] == [None] * 9 and all(PL._stereo_ok(tmp_path, r) for r in bad)
    R, md, status = _twice(tmp_path, lambda r: bad[-1])
    assert status == ["computed"] and R["roles"]["bass"]["stereo"]["measured"] and GONE not in md


def test_a_mabi_ear_without_the_measure_costs_the_notice_only(run, capsys, monkeypatch):  # noqa: F811
    J0, _ = run()
    monkeypatch.setattr(PL, "ear_fingerprint", lambda pkg: "another mabi-ear")

    def old(r):
        raise WorkerError("mabi-ear 작업 'stereo'이(가) 실패했습니다(MabiEarTooOld)")
    J, md = run(stereo=old)
    assert [J["roles"][r]["stereo"]["measured"] for r in RP.STEREO_CODE] == [False] * 3
    assert "MabiEarTooOld" in J["roles"]["bass"]["stereo"]["reason"] and "재지 못한 채 계속합니다" in capsys.readouterr().err
    assert sum(NOT_MEASURED in x and "(lead, bass, chord_hint)" in x for x in md.splitlines()) == 1
    assert not J["skipped"] and J["headline"] == J0["headline"] and not questions(J)


# ------------------------------------------------------------------------------------------- the run that stops

T = np.arange(12 * SR) / SR
TONE = 0.2 * np.sin(2 * np.pi * 330 * T)
NOISE = 0.05 * np.random.default_rng(3).standard_normal((2, len(T)))


def _wav(p, left, right):
    sf.write(str(p), np.c_[left, right].astype(np.float32), SR, subtype="FLOAT")
    return p


def _turned(deg):
    return 0.2 * np.sin(2 * np.pi * 330 * T + np.radians(deg))


@pytest.mark.parametrize("left,right,want", [
    (TONE, TONE, 0.0), (TONE, -TONE, -60.0), (TONE, 0 * T, -3.01), (NOISE[0], NOISE[1], -3.0), (TONE, _turned(120), -6.02),
    (TONE, 0.5 * TONE, -0.46), (TONE + 0.3, 0.3 - TONE, -60.0), (0 * T, 0 * T, 0.0), (0 * T + 0.3, 0 * T - 0.3, 0.0)])
def test_the_loss_of_the_channel_mean_over_the_whole_file(tmp_path, left, right, want):
    assert A.mean_loss_db(_wav(tmp_path / "x.wav", left, right)) == pytest.approx(want, abs=0.05)


def _stops(monkeypatch, tmp_path, left, right, name, beats=()):
    """The message of a run on this input when the beat model finds only `beats`."""
    monkeypatch.setattr(models, "beats", lambda mix, cpu=False: {"beats": list(beats), "downbeats": list(beats)[:1]})
    with pytest.raises(InputError) as e:
        PL.run(_wav(tmp_path / f"{name}.wav", left, right), tmp_path / "out", _paths(tmp_path), PL.Options(quiet=True))
    assert not (tmp_path / "out" / "roles.mid").exists()
    return str(e.value), type(e.value).__name__


CANCELS = "왼쪽과 오른쪽 소리가 서로 지워져서"


@pytest.mark.parametrize("beats", [(), (1.0, 1.5), tuple(0.02 * i for i in range(400))])
def test_a_stop_for_want_of_beats_names_cancelling_channels(mocked, monkeypatch, tmp_path, beats):  # noqa: F811
    with pytest.raises(InputError) as e:
        build_grid(list(beats), list(beats)[:1], [], 12.0)
    plain = str(e.value), type(e.value).__name__
    for name, left, right in (("same", TONE, TONE), ("one_side", TONE, 0 * T), ("wide", *NOISE), ("near", TONE, _turned(100))):
        assert _stops(monkeypatch, tmp_path, left, right, name, beats) == plain, name
    for name, left, right, what in (("inverted", TONE, -TONE, "거의 아무 소리도 남지 않습니다"),
                                    ("mostly", TONE + NOISE[0], NOISE[1] - TONE, "정도로 줄어듭니다"),
                                    ("past", TONE, _turned(125), "46% 정도로")):
        text, kind = _stops(monkeypatch, tmp_path, left, right, name, beats)
        assert text.startswith(plain[0] + " ") and kind == plain[1], name
        added = text[len(plain[0]):]
        assert CANCELS in added and what in added and "반전(Invert)" in added and "모노 파일" in added
        assert added.endswith("다시 실행해 주세요.") and "~" not in added


def test_a_worker_that_fails_on_it_names_them_too(mocked, monkeypatch, tmp_path, capsys):  # noqa: F811
    import punchstrip_draft.game as G
    from punchstrip_draft import cli

    def fails(*a, **k):
        raise WorkerError("GAME이 실패했습니다(exit 1)", tail="t")
    monkeypatch.setattr(G, "run_game", fails)
    for right, named in ((TONE, False), (-TONE, True)):
        mix = _wav(tmp_path / f"{named}.wav", TONE, right)
        with pytest.raises(WorkerError) as e:
            PL.run(mix, tmp_path / "out", _paths(tmp_path), PL.Options(quiet=True))
        assert (CANCELS in str(e.value)) == named and e.value.tail == "t" and str(e.value).startswith("GAME이 실패했습니다(exit 1)")
        err = e.value
        cli._guard(lambda: (_ for _ in ()).throw(err), False)
        assert ".." not in capsys.readouterr().err


def test_a_stop_before_the_sound_is_judged_is_left_alone(mocked, tmp_path):  # noqa: F811
    faint = 1e-4 * TONE
    with pytest.raises(InputError) as e:
        PL.run(_wav(tmp_path / "f.wav", faint, -faint), tmp_path / "out", _paths(tmp_path), PL.Options(quiet=True))
    assert "들리는 소리가 거의 없습니다" in str(e.value) and CANCELS not in str(e.value)
