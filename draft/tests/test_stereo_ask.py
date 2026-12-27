"""When the report asks about channels that cancel: only where a band loses 12 dB in their mean, with how much of the role's
sound that is. What loses 6 dB stays in the JSON. The measure is the mabi-ear of this tree, on stems made up here."""
import re
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from punchstrip_draft import ear_worker, models
from punchstrip_draft import pipeline as PL
from punchstrip_draft import report as RP
from test_draft_detectors import sibling_mabiear  # noqa: F401
from test_pipeline import DOWN, DUR, mocked  # noqa: F401
from test_questions import _place
from test_sounding import run  # noqa: F401
from test_stereo_cancel import GONE, questions
from test_two_channels import told

SR = 44100
T = np.arange(int(DUR * SR)) / SR
STEM = {"lead": "vocals", "bass": "bass", "chords": "other"}
HZ = {"lead": (330, 494), "bass": (55, 82.4), "chords": (262, 392)}          # the steady tone, the one that cancels
SHARE = re.compile(r"좌우를 합치기 전 (멜로디를 뽑은|베이스를 뽑은|화음을 읽은) 소리에서 잰 전체 에너지 중, 상쇄가 일어난 시간대와 음역에 해당하는 비율은 "
                   r"(0\.1% 미만|[\d.]+%)입니다\. ")
WHOLE = "마디로 나누지 않고 소리 파일 전체에서 잰 비율입니다. "       # after the share of a reading in seconds
OF = {"lead": "멜로디를 뽑은", "bass": "베이스를 뽑은", "chords": "화음을 읽은"}


def stem(role, lost, amp=0.1, length=1.4):
    """A steady tone alike in both channels, and in each bar of `lost` (bar -> dB) another one whose mean of the channels is
    that much weaker than the channels. -> (samples, bar -> its share of the energy in percent)"""
    low, high = HZ[role]
    y, one = np.repeat(0.1 * np.sin(2 * np.pi * low * T)[:, None], 2, 1), np.sin(2 * np.pi * high * T)
    part = {}
    for bar, db in lost.items():
        t = T - (DOWN[0] + 2 * (bar - 2) + 0.3)                              # bars of 2 s; the tone ends inside its bar
        mid = 10 ** (-db / 20)
        x = (amp * one * np.clip(np.minimum(t, length - t) / 0.01, 0, 1))[:, None] * (mid + np.sqrt(1 - mid ** 2) * np.array([1, -1]))
        y, part[bar] = y + x, float((x ** 2).sum())
    return y, {bar: 100 * e / float((y ** 2).sum()) for bar, e in part.items()}


@pytest.fixture
def hear(sibling_mabiear, run, monkeypatch):  # noqa: F811
    """hear(role=stem(...)) -> (JSON, md): a run on these stems. The channel check is the real one, and so is what the bass
    tool says of its stem."""
    def go(**stems):
        make, inner = models.separate, PL.run_ear

        def separate(mix, d, *a, **k):
            r = make(mix, d, *a, **k)
            for role, (y, _) in stems.items():
                sf.write(str(d / f"{STEM[role]}.wav"), y, SR, subtype="FLOAT")
            return r

        def run_ear(paths, croot, d, job):
            if job["task"] == "stereo":
                return ear_worker.stereo(job)
            r = inner(paths, croot, d, job)
            if job["task"] == "bass_raw":
                from mabiear.stereo import open_block
                b = open_block(Path(job["bass"]), *ear_worker.STEREO_RANGE["bass"])
                r = {**r, **({"stereo": b, "stereo_handled": b["handled"]} if b else {})}
            return r
        monkeypatch.setattr(models, "separate", separate)
        monkeypatch.setattr(PL, "run_ear", run_ear)
        return run()
    return go


def printed(pct):
    return f"{round(pct, 1):g}%"


def said_share(text):
    (of, share), = SHARE.findall(text)
    return of, share


@pytest.mark.parametrize("role", list(STEM))
@pytest.mark.parametrize("bars", [(5, 9, 10), range(3, 25)])
def test_a_loss_of_8_db_is_detail_and_no_question(hear, role, bars):
    """In a few bars and in most of the song."""
    J, md = hear(**{role: stem(role, dict.fromkeys(bars, 8))})
    assert not questions(J) and GONE not in md and not any("STEREO" in c for s in J["sections"] for c in s["codes"])
    x = J["roles"][role]["stereo"]
    assert x["bars"] == x["unresolved_bars"] == RP._merged([n, n] for n in bars) and x["whole_song"] == (len(bars) > 16)
    assert x["affected_pct"] > 0 and x["strongest"] and [p["bar"] for p in x["per_bar"]] == list(bars)
    assert all(b["loss_db"] == pytest.approx(-8, abs=0.3) for p in x["per_bar"] for b in p["bands"])
    assert x["ask"] == {"loss_db": -12.0, "measured": True, "bars": [], "bars_total": 0, "whole_song": False}
    assert all(e["channels"] == 2 for e in J["excerpts"] if any(e["bars"][0] <= n <= e["bars"][1] for n in bars))


@pytest.mark.parametrize("role", list(STEM))
def test_a_loss_of_14_db_is_asked_about_at_its_bars_with_its_share(hear, role):
    y, part = stem(role, {5: 8, 9: 8, 14: 14, 20: 14})
    J, md = hear(**{role: (y, part)})
    x, (q,) = J["roles"][role]["stereo"], questions(J)
    assert q["bars"] == [[14, 14], [20, 20]]
    assert x["bars"] == [[5, 5], [9, 9], [14, 14], [20, 20]] and q["codes"] == [RP.STEREO_CODE[role]]
    assert q["bars"] == x["ask"]["bars"] == x["ask"]["unresolved_bars"] == [[14, 14], [20, 20]] and q["times"] == x["ask"]["times"]
    assert re.findall(r"\d+(?=마디)", _place(q)) == ["14", "20"] and f"roles.{role}.stereo.ask" in q["agent"]
    assert [p["bar"] for p in x["ask"]["per_bar"]] == [14, 20]
    # the share is that of these two bars, of this role's sound alone
    assert x["ask"]["affected_pct"] == pytest.approx(part[14] + part[20], rel=0.15) and x["affected_pct"] > 1.7 * x["ask"]["affected_pct"]
    assert said_share(q["text"]) == (OF[role], printed(x["ask"]["affected_pct"])) and q["text"] in md
    assert x["ask"]["affected_pct_of"] == "bars" and WHOLE not in q["text"] and "affected_pct_of" not in x
    here = [s["bars"] for s in J["sections"] if RP.STEREO_CODE[role] in s["codes"]]
    assert here == [s["bars"] for s in J["sections"] if any(s["bars"][0] <= n <= s["bars"][1] for n in (14, 20))]


@pytest.mark.parametrize("role", list(STEM))
def test_most_of_the_song_at_12_db_is_one_sentence_and_no_list(hear, role):
    J, md = hear(**{role: stem(role, {**dict.fromkeys(range(3, 22), 14), **dict.fromkeys(range(22, 30), 8)})})
    x, (line,) = J["roles"][role]["stereo"], told(md)
    assert "(33마디 중 19마디)" in line
    assert x["bars_total"] == 27 and x["ask"]["whole_song"] and not questions(J) and "STEREO" not in str(J["questions"])
    assert line.startswith("   - 곡 전체: ") and "구간" not in line and "3–21" not in line
    assert said_share(line) == (OF[role], printed(x["ask"]["affected_pct"]))


def test_each_role_has_its_own_sentence_and_share(hear):
    """Three stems, three wholes to be a share of: never one number for the song."""
    J, md = hear(lead=stem("lead", {6: 14}), bass=stem("bass", {8: 8}), chords=stem("chords", {12: 14, 13: 14, 17: 14}))
    asked = {q["codes"][0]: (q["bars"], *said_share(q["text"])) for q in questions(J)}
    pct = {r: J["roles"][r]["stereo"]["ask"].get("affected_pct") for r in STEM}
    assert asked == {"LEAD_STEREO_CANCEL": ([[6, 6]], OF["lead"], printed(pct["lead"])),
                     "CHORDS_STEREO_CANCEL": ([[12, 13], [17, 17]], OF["chords"], printed(pct["chords"]))}
    assert pct["chords"] == pytest.approx(3 * pct["lead"], rel=0.2) and pct["bass"] is None and len(told(md)) == 2


@pytest.mark.parametrize("role", list(STEM))
def test_a_share_too_small_to_print_is_still_said(hear, role):
    """There is no limit on the share below which a place is dropped, and the JSON has the share itself."""
    y, part = stem(role, {7: 14}, amp=0.02, length=0.5)
    J, md = hear(**{role: (y, part)})
    q, = questions(J)
    assert "0.1% 미만" in q["text"] and said_share(q["text"]) == (OF[role], "0.1% 미만") and q["text"] in md
    x = J["roles"][role]["stereo"]["ask"]
    assert part[7] < 0.05 and x["affected_pct"] == pytest.approx(part[7], rel=0.15) and q["bars"] == [[7, 7]]


def test_the_broad_sentence_starts_above_half_of_the_bars():
    """Twice the bars must exceed the song's, and only the bars that lose 12 dB count."""
    from test_questions import _grid, _loses
    g = _grid()
    N = len(g.bars)
    for n in (N // 2, N // 2 + 1):
        x = RP.stereo_role(_loses("bass", range(1, n + 1), range(1, N + 1)), "bass", "bass", g)
        whole = 2 * n > N
        assert x["whole_song"] and x["ask"]["whole_song"] == whole and x["ask"]["bars_total"] == n
        assert RP.stereo_asked({"bass": x}, "bass") == ([] if whole else [[1, n]]) and len(RP.stereo_lines(x, "bass", N)) == 2 * whole


def test_a_bar_its_tool_settled_is_not_asked_about_at_either_limit():
    """What the tool read in both channels does not depend on the limit: its own seconds decide at both."""
    from test_questions import _grid, _loses
    g = _grid()
    at = [list(g.bar_span(n, n)) for n in (6, 7)]
    block = {"handled": "warned", "read_sec": at, "unresolved_sec": [at[1]]}
    x = RP.stereo_role(_loses("bass", {6, 7}, {3}), "bass", "bass", g, handled="warned", block=block)
    assert x["unresolved_bars"] == [[3, 3], [7, 7]] and x["ask"]["bars"] == [[6, 7]] and x["ask"]["unresolved_bars"] == [[7, 7]]
    y = RP.stereo_role(_loses("bass", {6, 7}, {3}), "bass", "bass", g, handled="pooled")
    assert "unresolved_bars" not in y and "unresolved_bars" not in y["ask"] and not RP.stereo_asked({"bass": y}, "bass")


def pulses(*lines, length=0.09, amp=0.2):
    """A steady tone, and short opposing ones that sit on the lines at which these bars begin: each half is too short for the
    bar it falls in. -> (samples, the share of the pulses in percent)"""
    y = np.repeat(0.03 * np.sin(2 * np.pi * 330 * T)[:, None], 2, 1)
    at = [DOWN[0] + 2 * (n - 2) for n in lines]
    x = amp * np.sin(2 * np.pi * 220 * T) * np.clip((length / 2 - np.min([abs(T - a) for a in at], axis=0)) / 0.002, 0, 1)
    y = y + x[:, None] * [1, -1]
    return y, 100 * 2 * float((x ** 2).sum()) / float((y ** 2).sum())


def test_a_bar_that_only_the_seconds_name_is_asked_about_with_the_share_of_that_reading(hear):
    """The bars themselves hold nothing long enough. The windows of the reading overlap and the share counts each moment once."""
    y, part = pulses(9, 10)
    J, md = hear(bass=(y, part))
    x, (q,) = J["roles"]["bass"]["stereo"], questions(J)
    assert q["bars"] == x["ask"]["unresolved_bars"] == [[9, 9]] and x["ask"]["per_bar"] == []
    assert part > 5 and x["ask"]["affected_pct"] == pytest.approx(part, rel=0.25) and x["ask"]["affected_pct_of"] == "stem"
    assert x["ask"]["strongest"][0] == "A3" and "affected_pct_of" not in x
    assert said_share(q["text"]) == (OF["bass"], printed(x["ask"]["affected_pct"])) and WHOLE in q["text"] and q["text"] in md


def test_a_share_is_of_all_the_bars_a_question_names(hear):
    """One bar from the reading of the bars and one from the seconds: never the share of the first alone."""
    y, short = pulses(9, 10)
    t, mid = T - (DOWN[0] + 2 * 18 + 0.3), 10 ** (-14 / 20)                  # in the middle of bar 20
    x = (0.1 * np.sin(2 * np.pi * 220 * T) * np.clip(np.minimum(t, 1.4 - t) / 0.01, 0, 1))[:, None] * (mid + np.sqrt(1 - mid ** 2) * np.array([1, -1]))
    short, held, all_ = short * float((y ** 2).sum()), 100 * float((x ** 2).sum()), float(((y + x) ** 2).sum())
    J, _ = hear(bass=(y + x, None))
    got, (q,) = J["roles"]["bass"]["stereo"]["ask"], questions(J)
    assert q["bars"] == [[9, 9], [20, 20]] and [p["bar"] for p in got["per_bar"]] == [20] and got["affected_pct_of"] == "stem"
    assert got["affected_pct"] == pytest.approx((short + held) / all_, rel=0.1) and short > 0.2 * held and WHOLE in q["text"]


def test_the_share_of_the_seconds_is_taken_only_where_they_add_a_bar():
    from test_questions import _grid
    g = _grid()
    whole = {"bass": {"affected_pct_exact": 0.03, "strongest": ["A1"]}}

    def role(bars, *named):
        return RP.stereo_role({"roles": {"bass": None}, "ask": {"roles": {"bass": bars and {
            "measures_at": bars, "affected_pct_exact": 40.0, "strongest": ["E2"]}}, "unresolved_sec": {
                "bass": [list(g.bar_span(n, n)) for n in named]}, "whole": whole}}, "bass", "bass", g)
    x = role(None, 6)
    assert x["bars"] == [] and x["ask"]["unresolved_bars"] == [[6, 6]] and x["ask"]["affected_pct"] == 0.03
    assert "0.1% 미만입니다. " + WHOLE in RP.stereo_share(x, "bass")
    assert RP.cancels_in({"bass": x}, 5, 6) and not RP.cancels_in({"bass": x}, 1, 5)
    for bars, named, want in (([[5, 6]], (6,), (40.0, "bars", ["E2"])), ([[5, 6]], (6, 9), (0.03, "stem", ["A1"]))):
        ask = role(bars, *named)["ask"]
        assert (ask["affected_pct"], ask["affected_pct_of"], ask["strongest"]) == want


@pytest.mark.parametrize("role", list(STEM))
def test_the_sentences_are_true_just_above_the_limit(hear, role):
    """12.02 dB leave 25.06 % of the amplitude, which is more than a quarter: the sentences say the limit itself."""
    few, most = hear(**{role: stem(role, {7: 12.02})}), hear(**{role: stem(role, dict.fromkeys(range(3, 24), 12.02))})
    q, = questions(few[0])
    line, = told(most[1])
    assert q["bars"] == [[7, 7]] and 10 ** (-12.02 / 20) > 0.25
    for text in (q["text"], line):
        assert "12 dB 넘게 약해진" in text and "4분의 1" not in text
    assert "6 dB 넘게" in q["agent"] and "절반" not in q["agent"]
    # the two complete lists of bars come first; per_bar keeps the strongest bars only
    assert 0 < q["agent"].index(f"roles.{role}.stereo.bars") < q["agent"].index("stereo.ask.unresolved_bars") < q["agent"].index("per_bar")


def test_a_result_of_the_lower_limit_alone_is_not_measured():
    """As a mabi-ear stage that stopped halfway would leave it: the detail is told, and that the rest is not known."""
    from test_questions import _grid
    x = RP.stereo_role({"roles": {"bass": {"measures_at": [[6, 7]]}}}, "bass", "bass", _grid())
    assert x["bars"] == [[6, 7]] and x["ask"]["measured"] is False and x["ask"]["reason"] and not RP.stereo_asked({"bass": x}, "bass")
