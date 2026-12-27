"""The questions of the report ("들어 볼 사람에게 묻기") state only what the hint code behind them guarantees, name the
exact bars where they are known, and give every bar range its time in the recording. All material here is made up."""
import json
import re
from dataclasses import replace

import numpy as np
import pytest

from conftest import steady_beats
from punchstrip_draft import bass as B
from punchstrip_draft import chords as CH
from punchstrip_draft import drums as DR
from punchstrip_draft import lead as L
from punchstrip_draft import report as RP
from punchstrip_draft.grid import build_grid
from punchstrip_draft.notes import monophonic, place
from test_pipeline import MEL, mocked  # noqa: F401
from test_sounding import BAR, run  # noqa: F401

PLACE = "   - 구간: "
RANGE = r"(\d+)(?:–(\d+))?마디"
TOTAL = r" 외 (\d+)곳\(전체 (\d+)마디\)$"             # the ranges not printed, and the bars of all of them
TIMED = RANGE + r"\((\d+):(\d\d)부터 (\d+):(\d\d)\)"


def _grid():
    beats, downbeats = steady_beats(bpm=120.0, n=200)          # 2-second bars, bar 1 starts before the recording
    return build_grid(beats, downbeats, [], 101.0)


def _section(g, a, b, codes, **more):
    return {"bars": [a, b], "codes": codes, "lights": {"grid": "green"}, **more}


def _one(g, sections, code, exact=None):
    """The question `code` leads to, or None."""
    qs = [q for q in RP.questions(sections, grid=g, exact=exact) if code in q["codes"]]
    assert len(qs) <= 1
    return qs[0] if qs else None


def _place(q):
    """The bar ranges as printed: the one line under the question that says where to listen."""
    line, = [x for x in RP.question_lines(3, q) if x.startswith(PLACE)]
    return line[len(PLACE):]


# ------------------------------------------------------------------------------------- code -> claim
# Each case raises its code (bars 5-8) with the code's own rule, close to that rule's limit, and returns (grid, section,
# exact bars, is the claim true of bars a..b?). CLAIM is the whole statement the listener reads, word for word.

def _grid_event(kind, **more):
    g = _grid()
    g.events = [{"type": kind, "bar": 6, **more}]
    light, codes = RP.grid_light(g, 5, 8)
    return g, _section(g, 5, 8, codes), RP.exact_bars(g, [], []), lambda a, b: light != "green" and (a, b) == (
        6, more.get("bar_end", 6))


def _tempo():
    g, s, exact, _ = _grid_event("tempo_segment", bar_end=8, bpm_quarter=118.5)
    return g, s, exact, lambda a, b: (a, b) == (6, 8) and g.events[0]["bpm_quarter"] != round(g.quarter_bpm, 1)


def _octave():
    g = _grid()
    pitch = [60.0] * len(g.bars)
    pitch[4:7] = [62.0, 67.0, 64.0]          # bar 6: exactly the limit above the bars around it, nearer to 5 and to 7
    jumps = L.octave_jumps([{"bar": i + 1, "median_pitch": p} for i, p in enumerate(pitch)])
    _, codes = RP.lead_light([{"bar": i + 1, "raw_onsets": 1} for i in range(len(pitch))], None, jumps, 5, 8, False)
    return g, _section(g, 5, 8, codes), RP.exact_bars(g, jumps, []), lambda a, b: all(
        abs(pitch[n - 1] - np.median(pitch[n - 5:n - 1] + pitch[n:n + 4])) >= 7 for n in range(a, b + 1))


def _bass(rows, true, mode="none", feats=None, raw=None):
    """rows: [(bar, beat from 0, beats, pitch)]."""
    g = _grid()
    at = [{"t0": g.bars[n - 1].start + 0.5 * q, "t1": g.bars[n - 1].start + 0.5 * (q + d) - 0.01, "pitch": p,
           "onset": True, "confidence": 0.8} for n, q, d, p in rows]
    notes, _ = B.build(g, {"notes": at}, None, 0.05, mode=mode)
    flags = B.bar_flags(g, notes, raw or {}, feats)
    _, codes = RP.bass_light(flags, 5, 8)
    return g, _section(g, 5, 8, codes), RP.exact_bars(g, [], flags), lambda a, b: true(g, notes, flags, a, b)


def _repeats():
    """Two short repeats, one across a barline and one inside a bar: the bass stays nowhere near two bars on a note. A
    range holds both notes of a pair, and every bar of it belongs to one."""
    return _bass([(5, 0, 3, 43), (5, 3, 1, 40), (6, 0, 1, 40), (6, 1, 3, 45), (8, 0, 1, 41), (8, 1, 1, 41), (8, 2, 2, 38)],
                 lambda g, ns, fl, a, b: all(any(x.pitch == y.pitch and a <= x.bar <= n <= y.bar <= b
                                                 for x, y in zip(ns, ns[1:])) for n in range(a, b + 1)))


def _one_pitch():
    return _bass([(6, 0, 8, 40), (8, 0, 4, 45)],
                 lambda g, ns, fl, a, b: (a, b) == (6, 7) and len({n.pitch for n in ns if a <= n.bar <= b}) == 1)


def _untracked():
    n = int(100 / 0.05)
    voiced = [0.0 if 8.5 <= i * 0.05 < 12.5 and i % 10 > 2 else 1.0 for i in range(n)]       # bars 6 and 7: 3 in 10
    return _bass([(5, 0, 4, 45)], lambda g, ns, fl, a, b: all(fl[k - 1]["voiced_share"] < 0.5 for k in range(a, b + 1)),
                 feats={"hop_s": 0.05, "bass_db": [-10.0] * n, "bass_sub_db": [-20.0] * n},
                 raw={"frames": {"hop_s": 0.05, "voiced": voiced}})


def _low():
    return _bass([(5, 0, 4, 45), (6, 0, 4, 35), (7, 0, 4, 43)],               # one of three notes, exactly B1
                 lambda g, ns, fl, a, b: all(any(x.bar == n and x.pitch <= 35 for x in ns) for n in range(a, b + 1)))


def _drums(cls, n, harm, true):
    g = _grid()
    t0, t1 = g.bar_span(5, 8)
    hits = [[t0 + i * (t1 - t0) / n + 0.001, cls, 0.9] for i in range(n)]
    lab = DR.section_labels(g, hits, {"hop_s": 0.05, "drum_harm": [harm] * 2020, "drum_db": [-10.0] * 2020}, (5, 8))
    return g, _section(g, 5, 8, lab["codes"], drums=lab), RP.exact_bars(g, [], []), lambda a, b: (a, b) == (5, 8) and true


def _chords():
    g = _grid()
    beats = [[g.bars[4].start + 0.5 * i, g.bars[4].start + 0.5 * i + 0.5, "C", "maj", 0.29] for i in range(16)]
    lab = CH.section_labels(beats, *g.bar_span(5, 8))
    return g, _section(g, 5, 8, lab["codes"]), RP.exact_bars(g, [], []), lambda a, b: lab["conf"] < CH.LOW_CONF


def _loses(role, bars, weaker=()):
    """What the stage found of a role: `bars` at the limit the report asks from, those and `weaker` at the lower one."""
    at = {r: {"measures_at": [[n, n] for n in sorted(x)], "affected_pct": 5.0} for r, x in (("ask", bars), ("all", {*bars, *weaker}))}
    return {"roles": {role: at["all"]}, "ask": {"roles": {role: at["ask"]}}}


def _cancels(role):
    """The role's stem loses that much sound in bars 6 and 7, and less than that around them."""
    g = _grid()
    x = RP.stereo_role(_loses(role, {6, 7}, {2, 5, 8}), role, "x", g)
    return g, _section(g, 5, 8, RP.stereo_codes({role: x}, role, 5, 8)), RP.exact_bars(g, [], [], {role: x}), \
        lambda a, b: (a, b) == (6, 7)


BARLINE = "마디의 첫 박이 확실하지 않은 곳입니다."
SAME_NOTE = "베이스에서 같은 음이 이어지는 것으로 잡혔습니다."
CLAIMS = {
    "GRID_REPHASED": (BARLINE, lambda: _grid_event("rephase")),
    "GRID_ODD_BAR": (BARLINE, lambda: _grid_event("odd_bar")),
    "GRID_DOWNBEAT_MISMATCH": (BARLINE, lambda: _grid_event("downbeat_mismatch", bar_end=8)),
    "GRID_ODD_DETECTED_BAR": (BARLINE, lambda: _grid_event("odd_detected_bar")),
    "GRID_DOWNBEAT_EXCURSION": (BARLINE, lambda: _grid_event("downbeat_excursion", bar_end=8)),
    "GRID_TEMPO_SEGMENT": ("빠르기가 곡의 주된 빠르기와 다르게 잡혔습니다.", _tempo),
    "LEAD_OCTAVE_JUMP": ("멜로디가 주변 몇 마디의 보통 음높이보다 훨씬 높거나 낮게 잡혔습니다.", _octave),
    "BASS_REPEATS_SPLIT": (SAME_NOTE, _repeats),
    "BASS_ONE_PITCH_RUN": (SAME_NOTE, _one_pitch),
    "BASS_UNTRACKED": ("베이스 소리는 나는데 음높이를 대부분 읽지 못했습니다.", _untracked),
    "BASS_LOW_NOTES": ("베이스에 낮은 시(B1) 이하의 음이 있습니다.", _low),
    "DRUMS_BLEED": ("드럼만 떼어 낸 소리에 다른 악기가 섞인 듯합니다.",
                    lambda: _drums("snare", 3, DR.BLEED_HARM, 0.45 <= DR.BLEED_HARM)),
    "SNARE_DENSE": ("스네어(작은북)가 약하게 치는 소리와 테두리 소리까지 합쳐 한 박(4분음표)에 평균 한 번 넘게 잡혔습니다.",
                    lambda: _drums("ghost", 17, 0.0, 17 / 16 > 1)),
    "HAT_DENSE": ("하이햇·라이드 심벌 소리가 합쳐서 한 박(4분음표)에 평균 4번 넘게 잡혔습니다.",
                  lambda: _drums("ride", 65, 0.0, 65 / 16 > 4)),
    "CHORDS_LOW_CONF": ("화음을 또렷하게 읽지 못했습니다.", _chords),
    "LEAD_STEREO_CANCEL": ("멜로디를 뽑을 때 좌우를 평균하면서 소리가 서로 지워져 일부 음역의 신호가 12 dB 넘게 약해진 곳입니다.",
                           lambda: _cancels("lead")),
    "BASS_STEREO_CANCEL": ("베이스를 뽑을 때 좌우를 평균하면서 소리가 서로 지워져 일부 음역의 신호가 12 dB 넘게 약해진 곳입니다.",
                           lambda: _cancels("bass")),
    "CHORDS_STEREO_CANCEL": ("화음을 읽을 때 좌우를 평균하면서 소리가 서로 지워져 일부 음역의 신호가 12 dB 넘게 약해진 곳입니다.",
                             lambda: _cancels("chords")),
}


def test_every_asked_code_has_its_claim_written_down():
    assert set(CLAIMS) == RP.ASKED == {c for q in RP.ASKS for c in q.codes}
    assert len([c for q in RP.ASKS for c in q.codes]) == len(RP.ASKED)        # one text per code


@pytest.mark.parametrize("code", sorted(CLAIMS))
def test_a_question_claims_only_what_its_code_guarantees(code):
    claim, case = CLAIMS[code]
    g, s, exact, true = case()
    assert code in s["codes"] and not (set(s["codes"]) & RP.ASKED) - {code}, s["codes"]
    q = _one(g, [s], code, exact)
    assert re.split(r"(?<=\.) ", q["text"])[0] == claim
    assert q["bars"] and all(true(a, b) for a, b in q["bars"]), (q["bars"], q["text"])


@pytest.mark.parametrize("ts,beat,k", [("6/8", "점4분음표", 6), ("4/8", "8분음표", 2), ("2/2", "2분음표", 8)])
def test_the_drum_questions_name_the_beat_they_count_by(ts, beat, k):
    beats, downbeats = steady_beats(bpm={"6/8": 90.0, "4/8": 200.0, "2/2": 60.0}[ts], n=200)
    g = build_grid(beats, downbeats, [], 60.0, forced_ts=ts)
    assert g.meter.k == k
    n = (sum(b.cells for b in g.bars[4:8])) + 1
    s = _section(g, 5, 8, ["SNARE_DENSE", "HAT_DENSE"], drums={"kept_hits": {"kick": 0, "snare": n, "hat": n}})
    assert f"한 박({beat})에 평균 한 번 넘게" in _one(g, [s], "SNARE_DENSE")["text"]
    assert f"한 박({beat})에 평균 {k}번 넘게" in _one(g, [s], "HAT_DENSE")["text"]


@pytest.mark.parametrize("rows,bars", [
    ([(5, 3, 1, 40), (6, 0, 1, 40), (6, 1, 3, 43), (7, 3, 1, 41), (8, 0, 1, 41), (8, 1, 3, 38)], [[5, 8]]),
    ([(4, 3, 1, 40), (5, 0, 1, 40), (5, 1, 3, 43), (8, 0, 1, 41), (8, 1, 1, 41)], [[4, 5], [8, 8]]),    # section edge
    ([(5, 1, 7, 40), (7, 0, 1, 40), (7, 1, 1, 40), (7, 2, 2, 43)], [[5, 7]]),              # a long note, then again
])
def test_a_repeat_across_a_barline_names_the_bars_of_both_notes(rows, bars):
    g, s, exact, _ = _bass(rows, None)
    assert "BASS_REPEATS_SPLIT" in s["codes"]
    assert _one(g, [s], "BASS_REPEATS_SPLIT", exact)["bars"] == bars


def test_a_repeat_whose_first_note_is_gone_is_no_repeat():
    """The manifest takes out the first note of a pair: the later one repeats nothing, and an older note of that pitch is
    not taken for it."""
    g = _grid()
    at = [{"t0": g.bars[n - 1].start + 0.5 * q, "t1": g.bars[n - 1].start + 0.5 * q + 0.49, "pitch": 40, "onset": True}
          for n, q in ((3, 0), (5, 3), (6, 0))]
    notes, _ = B.build(g, {"notes": at}, None, 0.05, mode="none")
    assert [d["bar"] for d in B.bar_flags(g, notes, {}, None) if d["repeat_pair"]] == [5, 6]
    del notes[1]
    assert not [d["bar"] for d in B.bar_flags(g, notes, {}, None) if d["repeat_pair"] or d["repeats"]]


def _pair(*rows):
    """rows: [(bar, cell, cells, pitch)] -> (grid, the bass line, {what bar_flags counts})."""
    g = _grid()
    at = [{"t0": g.bars[n - 1].start + 0.125 * c, "t1": g.bars[n - 1].start + 0.125 * (c + d) - 0.01, "pitch": p, "onset": True}
          for n, c, d, p in rows]
    notes, _ = B.build(g, {"notes": at}, None, 0.05, mode="none")

    def count():
        fl = B.bar_flags(g, notes, {}, None)
        return ([d["bar"] for d in fl if d["repeat_pair"]], sum(d["repeats"] for d in fl),
                sum(d["repeats_octave_apart"] for d in fl))
    return g, notes, count


@pytest.mark.parametrize("which,to,want", [(0, 28, ([5, 6], 1, 1)), (1, 28, ([5, 6], 1, 1)), (1, 52, ([5, 6], 1, 1)),
                                           (0, 45, ([], 0, 0)), (1, 33, ([], 0, 0))])
def test_a_repeat_with_one_note_moved_by_an_octave_is_still_the_kept_pair(which, to, want):
    """Tracked twice on one pitch, kept as two notes by the split rule, then one moved: an octave leaves the question
    (played again or held?) as open as before, any other pitch settles it."""
    _, notes, count = _pair((5, 12, 4, 40), (6, 0, 4, 40))
    assert count() == ([5, 6], 1, 0)
    notes[which].pitch = to
    assert count() == want


def test_a_note_an_octave_away_that_was_never_the_other_half_is_no_repeat():
    """The manifest takes out the first note of a pair; the note before that one was tracked an octave lower."""
    _, notes, count = _pair((5, 8, 6, 28), (5, 14, 2, 40), (6, 0, 4, 40))
    assert count() == ([5, 6], 1, 0)
    del notes[1]
    assert notes[1].tick - notes[0].end == 2 * 120 and count() == ([], 0, 0)
    notes[0].pitch = 40                     # nor when an edit then writes it on the same pitch: bass.repeats cannot merge them
    assert count() == ([], 0, 0)


@pytest.mark.parametrize("gone,want", [(False, ([5, 6], 1, 0)), (True, ([], 0, 0))])
def test_an_added_attack_between_the_two_halves_does_not_stand_in_for_the_earlier_one(gone, want):
    """The bass detector cuts the earlier half with an attack on the same pitch: still the kept pair while that half is
    on the line; the attack alone was never tracked."""
    g, notes, count = _pair((5, 8, 8, 40), (6, 0, 4, 40))
    assert count() == ([5, 6], 1, 0)
    t = g.bars[4].start + 0.125 * 15
    notes[:] = monophonic(notes + [place(g, t, t + 0.125, 40, tags=["ATTACK_ADDED"])])
    assert [n.tracked for n in notes] == [40, None, 40]
    if gone:
        del notes[0]
    assert count() == want


def test_the_snare_is_explained_once_at_its_first_mention():
    g, s, exact, _ = CLAIMS["SNARE_DENSE"][1]()
    both = dict(s, codes=["DRUMS_BLEED", "SNARE_DENSE"])
    texts = [q["text"] for q in RP.questions([both], grid=g, exact=exact) if q["kind"] == "drums"]
    assert len(texts) == 2 and "스네어(작은북)나 하이햇" in texts[0] and texts[1].startswith("스네어가 약하게")
    assert "작은북" in _one(g, [s], "SNARE_DENSE", exact)["text"]                 # alone, it is the first mention


@pytest.mark.parametrize("suggested,asked", [(True, True), (True, False), (False, True), (False, False)])
def test_the_report_explains_the_snare_at_its_first_mention_wherever_that_is(mocked, tmp_path, suggested, asked):
    """The filter's suggestion stands in the summary, before the questions; the list of limits, which always names the
    snare, comes last. A file name is no mention."""
    from test_pipeline import _paths, _write_mix
    from punchstrip_draft import pipeline as PL
    PL.run(_write_mix(tmp_path / "스네어.wav"), tmp_path / "o", _paths(tmp_path), PL.Options(quiet=True))
    R = json.loads((tmp_path / "o" / "draft_report.json").read_text(encoding="utf-8"))
    g, s, exact, _ = CLAIMS["SNARE_DENSE"][1]()
    R["questions"] = RP.questions([dict(s, codes=["DRUMS_BLEED", "SNARE_DENSE"])] if asked else [], grid=g, exact=exact)
    line = "필터가 스네어 8타 중 8타를 뺐으니, 모두 살려 들으려면 --drums-snare all로 다시 돌려 보세요."
    R["roles"]["drums"]["filter"]["suggestions_ko"] = [line] if suggested else []
    md = RP.render_md(R)
    said = [x for x in md.splitlines() if "스네어" in x and "스네어.wav" not in x]
    assert len(said) == 1 + suggested + 2 * asked and "`스네어.wav`" in md
    assert "스네어(작은북)" in said[0] and md.count("작은북") == 1
    first = "- 필터가" if suggested else r"\d+\. 드럼만" if asked else "- 드럼 클래스"
    assert re.match(first, said[0])


def test_merged_neighbours_keep_the_claim_and_share_one_question():
    g, s, exact, _ = CLAIMS["SNARE_DENSE"][1]()
    q = _one(g, [s, dict(s, bars=[9, 12]), dict(s, bars=[21, 24])], "SNARE_DENSE", exact)
    assert q["bars"] == [[5, 12], [21, 24]]


# ------------------------------------------------------------------- a range that contradicts its question

@pytest.mark.parametrize("cls,n,harm", [("kick", 6, 0.9), ("low_tom", 40, 0.9), ("kick", 60, 0.9)])
def test_a_range_without_snare_and_hat_is_not_asked_about_them(cls, n, harm):
    g, s, exact, _ = _drums(cls, n, harm, True)
    assert not [q for q in RP.questions([s], grid=g, exact=exact) if q["kind"] == "drums"]
    # a neighbour with hits is asked, and only the neighbour
    other = dict(_drums("snare", 3, 0.9, True)[1], bars=[9, 12])
    s = dict(s, codes=["DRUMS_BLEED"])
    assert [q["bars"] for q in RP.questions([s, other], grid=g, exact=exact) if q["kind"] == "drums"] == [[[9, 12]]]


@pytest.mark.parametrize("cls,n,code", [("snare", 17, "SNARE_DENSE"), ("closed_hat", 65, "HAT_DENSE")])
def test_dense_is_judged_on_the_beats_that_are_there(cls, n, code):
    """The code counts four beats a bar; in bars of seven beats the same number of hits is not dense."""
    g, s, exact, _ = _drums(cls, n, 0.0, True)
    assert code in s["codes"] and _one(g, [s], code, exact)
    g.bars = [replace(b, cells=28) if 5 <= b.n <= 8 else b for b in g.bars]
    assert _one(g, [s], code, exact) is None


# ------------------------------------------------------------------------------------- bars and times

def _times_match(g, q, duration=1e9):
    """Every printed bar range carries the time of those bars on the grid; the JSON has the same ranges, and more."""
    place = re.sub(TOTAL, "", _place(q))
    found = re.findall(TIMED, place)
    assert len(found) == len(re.findall(RANGE, place)) == min(RP.MAX_SPANS, len(q["bars"]))
    assert not re.search(RANGE, q["text"])
    assert len(q["bars"]) == len(q["times"])
    for (a, b, m0, s0, m1, s1), bars, (x, y) in zip(found, q["bars"], q["times"]):
        t0, t1 = g.bar_span(int(a), int(b or a))
        t0, t1 = max(0.0, t0), min(t1, duration)
        assert [int(a), int(b or a)] == bars and x == pytest.approx(t0, abs=0.01) and y == pytest.approx(t1, abs=0.01)
        assert t0 - 1 < 60 * int(m0) + int(s0) <= t0 + 0.01 and t1 - 0.01 <= 60 * int(m1) + int(s1) < t1 + 1
        assert int(s0) < 60 and int(s1) < 60


@pytest.mark.parametrize("code", sorted(CLAIMS))
def test_every_printed_range_has_its_time(code):
    g, s, exact, _ = CLAIMS[code][1]()
    _times_match(g, _one(g, [s], code, exact))


def test_the_first_and_the_last_bar_stay_inside_the_recording():
    g = _grid()
    n = len(g.bars)
    assert g.bars[0].start < 0
    secs = [_section(g, 1, 4, ["CHORDS_LOW_CONF"]), _section(g, n - 1, n, ["CHORDS_LOW_CONF"])]
    end = g.bars[-1].end - 0.7
    q = next(q for q in RP.questions(secs, grid=g, duration=end) if q["kind"] == "chords")
    _times_match(g, q, end)
    assert _place(q).startswith("1–4마디(0:00부터") and q["times"][-1][1] == pytest.approx(end, abs=0.01)


def test_octave_jumps_are_named_by_bar_and_the_list_is_capped():
    g = _grid()
    secs = [_section(g, a, a + 3, ["LEAD_OCTAVE_JUMP"] if a < 45 else []) for a in range(1, 49, 4)]
    jumps = [2, 6, 7, 11, 15, 19, 23, 27, 31, 35, 39, 43]
    few = _one(g, secs[:4], "LEAD_OCTAVE_JUMP", RP.exact_bars(g, [6, 7, 15], []))
    assert few["bars"] == [[6, 7], [15, 15]] and "6–7마디(" in _place(few) and "15마디(" in _place(few)
    assert "외" not in _place(few)
    q = _one(g, secs, "LEAD_OCTAVE_JUMP", RP.exact_bars(g, jumps, []))
    assert len(q["bars"]) == len(q["times"]) == 11 and len(re.findall(TIMED, _place(q))) == RP.MAX_SPANS == 3
    assert _place(q).endswith(") 외 8곳(전체 12마디)")
    three = _one(g, secs, "LEAD_OCTAVE_JUMP", RP.exact_bars(g, [2, 6, 11], []))
    assert len(re.findall(TIMED, _place(three))) == 3 and "외" not in _place(three)


def test_a_section_code_and_its_exact_bars_agree():
    """Whatever raises an exact code in a section also puts a bar of that section on the exact list."""
    for code, (_, case) in CLAIMS.items():
        g, s, exact, _ = case()
        if code in exact:
            assert any(a <= 8 and b >= 5 for a, b in exact[code]), code
    assert set(exact) & RP.ASKED == {c for c in RP.ASKED if c.startswith(("GRID_", "LEAD_", "BASS_"))} | {
        "CHORDS_STEREO_CANCEL"}


# ---------------------------------------------------------------------- every bar that is named, and every one that is

def _song(seed):
    """A made-up song of 48 bars with the features of the exact questions strewn over it, thinly enough that most
    sections stay under the numbers their hints ask for, and drums and chords that differ from section to section:
    (grid, sections, exact, {code: the bars its claim is true of})."""
    rng = np.random.default_rng(seed)
    g = _grid()
    N = 48
    g.bars = g.bars[:N]
    g.events = [{"type": k, "bar": int(b), "bar_end": int(b) + int(rng.integers(0, 3))}
                for k, b in zip(("rephase", "odd_bar", "downbeat_mismatch", "odd_detected_bar", "downbeat_excursion",
                                 "tempo_segment"), rng.integers(1, N - 3, 6))]
    pitch = [None if rng.random() < 0.1 else 60.0 + 12 * (rng.random() < 0.12) + int(rng.integers(0, 6)) for _ in range(N)]
    at, last, deep = [], 0, int(rng.integers(N // 4))                # `deep`: the one section with many low notes
    for b in g.bars:
        beats = []
        for _ in range(4):                       # a beat each, the pitch of the beat before now and then
            last = last if last and rng.random() < 0.06 else int(rng.choice([p for p in (38, 41, 43, 45) if p != last]))
            beats.append(last)
        if rng.random() < 0.15:
            last = beats[-1] = int(rng.integers(31, 36))
        if (b.n - 1) // 4 == deep:
            beats[1:3] = [33, 35]
        at += [{"t0": b.start + 0.5 * q, "t1": b.start + 0.5 * q + 0.49, "pitch": p, "onset": True, "confidence": 0.8}
               for q, p in enumerate(beats)]
    long = int(rng.integers(3, N - 3))           # one note held for two whole bars
    t0, t1 = g.bar_span(long, long + 1)
    at = [x for x in at if not t0 - 0.01 <= x["t0"] < t1 - 0.01] + [
        {"t0": t0, "t1": t1 - 0.01, "pitch": 47, "onset": True, "confidence": 0.8}]
    if seed % 3 == 2:                            # every third song has no section with many low notes
        at = [dict(x, pitch=x["pitch"] + (12 if x["pitch"] in (33, 35) and i % 5 else 0)) for i, x in enumerate(at)]
    lost = {int(n) for n in rng.choice(np.arange(2, N), 6, replace=False)}                # bars without a pitch
    voiced = [0.0 if g.bar_at(i * 0.05 + 1e-6) + 1 in lost else 1.0 for i in range(2000)]
    notes, _ = B.build(g, {"notes": at}, None, 0.05, mode="none")
    flags = B.bar_flags(g, notes, {"frames": {"hop_s": 0.05, "voiced": voiced}},
                        {"hop_s": 0.05, "bass_db": [-10.0] * 2000, "bass_sub_db": [-20.0] * 2000})
    jumps = L.octave_jumps([{"bar": i + 1, "median_pitch": p} for i, p in enumerate(pitch)])
    sig = [{"bar": i + 1, "raw_onsets": int(p is not None)} for i, p in enumerate(pitch)]
    more, gone = np.random.default_rng(100 + seed), {}             # bars whose stem cancels: none, a few, most
    for role, n in zip(("lead", "bass", "chords"), np.roll([0, 5, 9 if seed % 2 else 25], seed)):
        gone[role] = {int(x) for x in more.choice(np.arange(1, N + 1), n, replace=False)}
    stereo = {r: RP.stereo_role(_loses(r, x, range(1, N + 1, 2)), r, r, g) for r, x in gone.items()}
    secs = [_section(g, a, a + 3, RP.grid_light(g, a, a + 3)[1] + RP.lead_light(sig, None, jumps, a, a + 3, False)[1]
                     + RP.bass_light(flags, a, a + 3)[1]
                     + [c for r in gone for c in RP.stereo_codes(stereo, r, a, a + 3)]) for a in range(1, N + 1, 4)]

    heard, harm, drums = [], np.zeros(2000), {"DRUMS_BLEED": set(), "SNARE_DENSE": set(), "HAT_DENSE": set()}
    beats, unclear = [], set()
    for s in secs:
        a, b = s["bars"]
        t0, t1 = g.bar_span(a, b)
        n_snare, n_hat, bled = int(rng.choice([0, 9, 16, 17])), int(rng.choice([0, 30, 64, 65])), rng.random() < 0.4
        for n, kinds in ((n_snare, ("snare", "ghost", "side_stick")), (n_hat, ("closed_hat", "open_hat", "ride"))):
            heard += [[t0 + (i + 0.5) * (t1 - t0) / n, str(rng.choice(kinds)), 0.9] for i in range(n)]
        harm[int(max(0, t0) / 0.05):int(t1 / 0.05)] = 0.8 if bled else 0.1
        conf = float(rng.choice([0.1, 0.29, 0.31, 0.8]))
        beats += [[t0 + 0.5 * i, t0 + 0.5 * i + 0.5, "C", "maj", conf] for i in range(16)]
        for c, yes in (("DRUMS_BLEED", bled and n_snare + n_hat), ("SNARE_DENSE", n_snare > 16), ("HAT_DENSE", n_hat > 64)):
            drums[c] |= set(range(a, b + 1)) if yes else set()
        unclear |= set(range(a, b + 1)) if conf < 0.3 else set()
    for s in secs:
        lab = DR.section_labels(g, heard, {"hop_s": 0.05, "drum_harm": harm, "drum_db": [-10.0] * 2000}, tuple(s["bars"]))
        s["drums"] = lab
        s["codes"] += lab["codes"] + CH.section_labels(beats, *g.bar_span(*s["bars"]))["codes"]

    def around(i):
        return [p for p in pitch[max(0, i - 4):i] + pitch[i + 1:i + 5] if p is not None]
    true = {c: {n for e in g.events if RP.EVENT_CODE[e["type"]] == c for n in range(e["bar"], e["bar_end"] + 1)}
            for c in RP.EVENT_CODE.values()}
    true["LEAD_OCTAVE_JUMP"] = {i + 1 for i, p in enumerate(pitch) if p is not None and len(around(i)) >= 3
                                and abs(p - np.median(around(i))) >= 7}
    ns = sorted(notes, key=lambda n: n.tick)
    true["BASS_REPEATS_SPLIT"] = {n for x, y in zip(ns, ns[1:]) if x.pitch == y.pitch for n in range(x.bar, y.bar + 1)}
    true["BASS_ONE_PITCH_RUN"] = {long, long + 1}
    true["BASS_UNTRACKED"] = lost
    true["BASS_LOW_NOTES"] = {n.bar for n in notes if n.pitch <= 35}
    true.update(drums, CHORDS_LOW_CONF=unclear)
    true.update({RP.STEREO_CODE[r]: x if 2 * len(x) <= N else set() for r, x in gone.items()})     # most: no question
    return g, secs, RP.exact_bars(g, jumps, flags, stereo), true


def test_a_question_names_every_bar_its_sentence_is_true_of_and_no_other():
    """Over whole songs, for every question of ASKS: the JSON has all of them, a section under its hint's limit included,
    with the codes they come from, and the count that is printed is the full one. Where no section reaches the limit
    nothing is asked, and the summary has the bars instead."""
    seen, quiet, short, thin = set(), set(), 0, 0
    for seed in range(12):
        g, secs, exact, true = _song(seed)
        assert {c for c in exact if exact[c]} <= set(true)
        left = {x["code"]: {n for y, z in x["bars"] for n in range(y, z + 1)} for x in RP.unasked(secs, g, exact)}
        for a in RP.ASKS:
            want = set().union(*(true[c] for c in a.codes))
            q = next((q for q in RP.questions(secs, grid=g, exact=exact) if set(q["codes"]) & set(a.codes)), None)
            assert {c: left[c] for c in a.codes if c in left} == {c: true[c] for c in a.codes if true[c] and q is None}
            if q is None:
                assert not any(c in s["codes"] for c in a.codes for s in secs)
                quiet |= {c for c in a.codes if true[c]}
                continue
            assert q["codes"] == [c for c in a.codes if true[c]]
            named = [n for x, y in q["bars"] for n in range(x, y + 1)]
            assert len(named) == len(set(named)) and set(named) == want, (seed, a.codes, sorted(want ^ set(named)))
            seen.add(a.codes)
            thin += any(not set(a.codes) & set(s["codes"]) and any(s["bars"][0] <= n <= s["bars"][1] for n in want)
                        for s in secs)
            total = re.search(TOTAL, _place(q))
            assert bool(total) == (len(q["bars"]) > RP.MAX_SPANS)
            if total:
                short += 1
                assert (int(total[1]), int(total[2])) == (len(q["bars"]) - RP.MAX_SPANS, len(want))
    # the songs do put the rule to the test
    assert len(seen) == len(RP.ASKS) and quiet >= {"BASS_LOW_NOTES", "BASS_UNTRACKED"} and short > 5 and thin > 5


@pytest.mark.parametrize("n", [1, 12, 13, 20])
def test_the_question_of_other_readings_names_every_place(n):
    g = _grid()
    note = {"name": "E4", "pitch": 64, "length_sec": 0.5}
    E = [{"bar": 2 * i + 2, "sec": g.bars[2 * i + 1].start, "pos": f"{2 * i + 2}:1:0", "written": note, "kinds": ["reading"],
          "heard": [dict(note, name="F4", pitch=65, source="tracker")]} for i in range(n)]
    q = RP.questions([], grid=g, alternatives=E)[-1]
    more = re.search(r" 외 (\d+)곳$", _place(q))
    assert q["bars"] == [[e["bar"], e["bar"]] for e in E]
    assert len(re.findall("마디", _place(q))) + (int(more[1]) if more else 0) == n


def test_a_question_and_an_excerpt_carry_the_code_of_every_bar_they_name():
    """One pitch for two bars raises the question; the one kept repeat elsewhere is under its own hint's limit."""
    g, s, exact, _ = _bass([(5, 0, 8, 40), (8, 0, 4, 45), (18, 0, 1, 41), (18, 1, 1, 41), (18, 2, 2, 38)], None)
    secs = [s, _section(g, 17, 20, [])]
    q = _one(g, secs, "BASS_ONE_PITCH_RUN", exact)
    assert "BASS_REPEATS_SPLIT" not in s["codes"] and q["bars"] == [[5, 6], [18, 18]]
    assert q["codes"] == ["BASS_REPEATS_SPLIT", "BASS_ONE_PITCH_RUN"]
    e, = RP.plan_excerpts([dict(q, bars=[[18, 18]], times=q["times"][1:])], secs, g, exact, 1)
    assert e["codes"] == ["BASS_REPEATS_SPLIT"]


# ---------------------------------------------------------------------------------------- excerpts

def _fewest(g, ranges):
    """The fewest cuts of at most EXCERPT_SEC that hold every range: from the left, each as long as it may be."""
    n, end = 0, 0.0
    for t0, t1 in sorted((g.bar_span(a, b) for a, b in ranges), key=lambda t: t[0]):
        if not n or t1 > end:
            n, end = n + 1, t0 + RP.EXCERPT_SEC - 2 * RP.EXCERPT_MARGIN
    return n


@pytest.mark.parametrize("k", [0, 1, 2, 4, 12])
def test_the_excerpts_hold_the_first_range_of_every_question(k):
    """None is left out that the number of excerpts has room for, and each question an excerpt claims is in it."""
    full = short = part = 0
    for seed in range(8):
        g, secs, exact, _ = _song(seed)
        for s in secs[seed:seed + (3 if seed % 2 else 1)]:                 # every second song: a range of twelve bars
            s["codes"].append("CHORDS_LOW_CONF")
        asked = RP.questions(secs, grid=g, exact=exact)
        plan = RP.plan_excerpts(asked, secs, g, exact, k)
        assert len(plan) <= k and len({tuple(e["bars"]) for e in plan}) == len(plan)
        firsts = {i: q["bars"][0] for i, q in enumerate(asked, 1) if q["bars"]}
        for e in plan:
            a, b = e["bars"]
            t0, t1 = g.bar_span(a, b)
            assert t1 - t0 + 2 * RP.EXCERPT_MARGIN <= RP.EXCERPT_SEC                    # the bars it names are all in it
            assert e["questions"] == [i for i, (x, y) in firsts.items() if a <= x and y <= b]
            assert all(a <= firsts[i][0] <= b < firsts[i][1] for i in e["questions_in_part"])
            for c in e["codes"]:
                assert c not in exact or any(x <= b and y >= a for x, y in exact[c]), (c, e)
            assert {c for q in asked for c in q["codes"] if any(x <= b and y >= a for x, y in exact.get(c, ()))} <= set(e["codes"])
            part += len(e["questions_in_part"])
        have = {i for e in plan for i in e["questions"] + e["questions_in_part"]}
        none = set(firsts) - have
        fit = [(a, min(b, a + 5)) for a, b in firsts.values()]                       # six two-second bars fit a cut
        assert not none if _fewest(g, fit) <= k else none
        lines = RP.excerpt_lines([dict(e, file="x.wav", start_sec=0.0, end_sec=1.0) for e in plan], asked)
        said = [x for x in lines if x.startswith("- 발췌가 없는 질문: ")]
        assert [int(n) for x in said for n in re.findall(r"\d+", x)] == sorted(none)
        full, short = full + (not none), short + bool(none)
    assert (full == 8 if k == 12 else short == 8 if k < 2 else full + short == 8) and (part or k < 4)


def test_an_excerpt_of_a_long_section_names_only_the_bars_it_holds():
    """Eight bars of 1.9 s do not fit: the cut is shorter, says so, and still holds the place the section is on for."""
    beats, downbeats = steady_beats(bpm=60 * 4 / 1.9, n=200)
    g = build_grid(beats, downbeats, [], 96.0)
    g.events = [{"type": "tempo_fold", "bar": 16}]
    secs = [dict(_section(g, a, a + 7, RP.grid_light(g, a, a + 7)[1]), lights={"grid": RP.grid_light(g, a, a + 7)[0]})
            for a in (1, 9, 17)]
    e, = RP.plan_excerpts([], secs, g, RP.exact_bars(g, [], []), 4)
    assert e["bars"] == [10, 16] and e["codes"] == ["GRID_FOLDED"] and e["questions"] == []


def test_an_excerpt_shows_what_is_around_the_bar_asked_about():
    g, s, exact, _ = CLAIMS["LEAD_OCTAVE_JUMP"][1]()
    asked = RP.questions([s], grid=g, exact=exact)
    e, = RP.plan_excerpts(asked, [s], g, exact, 4)
    assert asked[1]["bars"] == [[6, 6]] and e["bars"] == [4, 7] and e["questions"] == [2]


# ----------------------------------------------------------------------------------------- wording

def _all_texts():
    g = _grid()
    ev = {"uncertain": True, "reasons": ["짧은 입력(41초 < 60초)"], "light": "yellow"}
    out = RP.questions([], ev, grid=g)
    return out + [_one(*(lambda g, s, x, _: (g, [s], code, x))(*case())) for code, (_, case) in CLAIMS.items()]


def test_a_question_asks_one_thing_in_plain_korean():
    for q in _all_texts():
        words = set(re.findall(r"[A-Za-z][A-Za-z_.]+", q["text"]))
        assert words <= {"BPM"} | ({"dB"} if q["kind"] == "stereo" else set()), (words, q["text"])      # the limit by its name
        assert "매니페스트" not in q["text"] and "격자" not in q["text"] and "~" not in q["text"] + (q["agent"] or "")
        assert q["text"].count("?") == 1, q["text"]


def test_the_question_comes_first_then_where_then_the_agent():
    for q in _all_texts():
        lines = RP.question_lines(3, q)
        assert lines[0] == f"3. {q['text']}" and "마디(" not in lines[0]
        want = ["   - 구간"] * bool(q["bars"]) + ["   - 에이전트용"] * bool(q["agent"])
        assert [x.split(":")[0] for x in lines[1:]] == want
        assert RP.question_lines(10, q)[1:] == [" " + x for x in lines[1:]]           # "10. " is one wider
        assert q["text"].startswith("곡 전체: ") == (q["bars"] is None)
        assert "{" not in q["text"]


def test_the_tempo_question_gives_what_was_taken():
    g = _grid()
    q = next(q for q in RP.questions([], {"uncertain": True, "reasons": []}, grid=g) if q["kind"] == "grid_evidence")
    assert q["text"] == ("곡 전체: 이 곡의 빠르기를 4분음표 기준 BPM 120, 박자를 4/4박자로 잡았습니다. 이 빠르기와 박자가 "
                         "맞나요?")


def test_what_the_agent_needs_is_kept_on_its_own_line():
    by = {}
    for q in _all_texts():
        by.setdefault(q["kind"], "")
        by[q["kind"]] += q["agent"] or ""
    assert all(k in by["two_voices_standing"] for k in ("lead.voice", "upper", "lower", "mute", "0.95", "0.56"))
    assert all(k in by["bass_repeat"] for k in ("bass.repeats", "split", "merge", "none"))
    assert all(k in by["grid_evidence"] for k in ("grid.tempo_bpm", "grid.meter", "짧은 입력", '{"grid": {"tempo_bpm": 97'))


def test_every_question_tells_the_agent_what_takes_the_answer(capsys):
    """Each option an agent's line names is one the program has, each key one a manifest takes; and the snare question,
    which no manifest key answers, names the switches."""
    from punchstrip_draft import cli
    from punchstrip_draft import manifest as MF
    with pytest.raises(SystemExit):
        cli.run_cmd(["--help"])
    options = set(re.findall(r"--[a-z][a-z-]+", capsys.readouterr().out))
    span = {"bars": [1, 2]}
    KEYS = {"grid.meter_changes": [{"bar": 3, "ts": "2/4"}], "grid.bar1_shift_beats": 1, "grid.meter": "6/8",
            "grid.tempo_fold": [dict(span, factor=2)], "grid.meter_holds": [span], "grid.tempo_bpm": 97,
            "lead.octave": [dict(span, shift=12)],
            "lead.voice": [dict(span, use="upper")], "lead.replace": [{"pos": "1:1:0", "pitch": 60}],
            "bass.repeats": [dict(span, mode="split")], "bass.octave": [dict(span, shift=12)],
            "bass.replace": [{"pos": "1:1:0", "pitch": 40}]}
    for key, value in KEYS.items():
        role, k = key.split(".")
        MF.validate({role: {k: value}})                                          # raises when the key is not known
    asked = [(q.codes, q.agent) for q in RP.ASKS] + [((), RP.GRID_EVIDENCE.agent), ((), RP.ALTERNATIVES.agent)]
    for codes, agent in asked:
        assert agent, codes
        assert set(re.findall(r"--[a-z][a-z-]+", agent)) <= options, codes
        assert {x for x in re.findall(r"(?<![\w.])(?:grid|lead|bass|drums)\.[a-z_0-9]+", agent)} <= set(KEYS), codes
    snare, = [agent for codes, agent in asked if codes == ("SNARE_DENSE",)]
    assert all(x in snare for x in ("--drums-snare all", "--drums-ghosts", "--drums-side-stick none", "매니페스트"))


# --------------------------------------------------------------------------------------- whole runs

def _asked(J, md, kind):
    qs = [q for q in J["questions"] if q["kind"] == kind]
    assert all("\n".join(RP.question_lines(J["questions"].index(q) + 1, q)) in md for q in qs)
    return " / ".join([q["text"] for q in qs] + [_place(q) for q in qs])


def test_run_names_the_octave_bar_with_its_time(run):  # noqa: F811
    """One bar of the tune an octave up: that bar is named, not its section."""
    J, md = run(lead=[[s, s + d, float(m + 12 * (BAR[9] - 0.01 <= s < BAR[10] - 0.01))] for s, d, m in MEL])
    assert J["roles"]["lead"]["octave_jump_bars"] == [11]
    text, _, place = _asked(J, md, "octave").partition(" / ")
    b = J["grid"]["bars"][10]
    assert place.startswith(f"11마디(0:{int(b['start'] + 0.01):02d}부터 ") and re.findall(r"\d+(?=마디|–)", place) == ["11"]
    assert text.endswith("원곡에서도 그만큼 높거나 낮게 들리나요?")


@pytest.mark.parametrize("edit", [{"octave": [{"bars": [11, 11], "shift": -12}]},
                                  {"voice": [{"bars": [11, 11], "use": "mute"}]}])
def test_run_does_not_ask_again_about_an_octave_the_manifest_settled(run, edit):  # noqa: F811
    """The bar is no longer written high (or not at all): the sentence would be untrue of it."""
    J, _ = run(lead=[[s, s + d, float(m + 12 * (BAR[9] - 0.01 <= s < BAR[10] - 0.01))] for s, d, m in MEL],
               manifest={"lead": edit})
    assert J["roles"]["lead"]["octave_jump_bars"] == [] and not [q for q in J["questions"] if q["kind"] == "octave"]
    # the pitch listed for the bar is the one that was judged
    d, tune = J["per_bar"]["lead"][10], [m for s, _, m in MEL if BAR[9] - 0.01 <= s < BAR[10] - 0.01]
    assert d["bar"] == 11 and d.get("median_pitch") == (np.median(tune) if "octave" in edit else None)
    assert d["raw_onsets"] == 4 and d["notes"] == (4 if "octave" in edit else 0)


def test_run_does_not_say_two_bars_for_a_few_repeats(run):  # noqa: F811
    """Pairs of eighths, a new note on every beat: repeats are kept, no note stays two bars."""
    def bass(r):
        return dict(r, notes=[dict(n, pitch=40 + 2 * ((i // 2) % 3)) for i, n in enumerate(r["notes"])])
    J, md = run(bass_raw=bass)
    codes = {c for s in J["sections"] for c in s["codes"]}
    assert "BASS_REPEATS_SPLIT" in codes and "BASS_ONE_PITCH_RUN" not in codes
    assert _asked(J, md, "bass_repeat") and "두 마디" not in _asked(J, md, "bass_repeat")


@pytest.mark.parametrize("n", [4, 1, 0])
def test_run_cuts_what_is_asked_or_says_what_it_did_not_cut(run, tmp_path, n):  # noqa: F811
    """An octave bar, a low bass bar and unclear chords, far from each other."""
    import soundfile as sf

    def chords(r):
        return dict(r, chords=[[*c[:4], 0.1] if BAR[23] <= c[0] + 0.01 < BAR[27] else c for c in r["chords"]])
    J, md = run(lead=[[s, s + d, float(m + 12 * (BAR[9] - 0.01 <= s < BAR[10] - 0.01))] for s, d, m in MEL],
                chords=chords, opts={"n_excerpts": n})
    firsts = {i: q["bars"][0] for i, q in enumerate(J["questions"], 1) if q["bars"]}
    assert {"octave", "bass_repeat", "chords"} <= {J["questions"][i - 1]["kind"] for i in firsts}
    have = set()
    for e in J["excerpts"]:
        t0, t1 = (J["grid"]["bars"][e["bars"][0] - 1]["start"], J["grid"]["bars"][e["bars"][1] - 1]["end"])
        assert e["start_sec"] <= max(0.0, t0) + 0.01 and e["end_sec"] >= min(t1, J["input"]["duration_sec"]) - 0.01
        assert sf.info(str(tmp_path / "o" / e["file"])).duration == pytest.approx(e["end_sec"] - e["start_sec"], abs=0.02)
        assert e["end_sec"] - e["start_sec"] <= RP.EXCERPT_SEC + 0.01
        assert all(e["bars"][0] <= firsts[i][0] <= e["bars"][1] for i in e["questions"] + e["questions_in_part"])
        have |= {*e["questions"], *e["questions_in_part"]}
    part = md.split("## 먼저 들을 구간")[1].split("\n## ")[0]
    none = [int(x) for x in re.findall(r"\d+", (re.findall(r"- 발췌가 없는 질문: ([\d, ]+)\.", part) or [""])[0])]
    assert none == sorted(set(firsts) - have) and len(J["excerpts"]) <= n and bool(none) == (n < 4)


def test_run_counts_the_kept_repeats_as_the_written_line_has_them(run):  # noqa: F811
    """Some repeats are tracked twice on one cell (one note is written), the first note of others is taken out: the
    summary, the sections, the bars and the md give one number, that of the repeats left in the MIDI."""
    def bass(r):
        twice = [dict(n, t0=n["t0"] + 0.02, t1=n["t0"] + 0.04) for n in r["notes"][40:60:4]]
        return dict(r, notes=sorted(r["notes"] + twice, key=lambda n: n["t0"]))
    J, md = run(bass_raw=bass, manifest={"bass": {"drop": [{"pos": f"{b}:1:0"} for b in (15, 17, 19)]}})
    n = J["roles"]["bass"]["repeats_kept"]
    assert n == sum(d["repeats"] for d in J["per_bar"]["bass"]) == sum(s["bass"]["repeats_kept"] for s in J["sections"])
    assert 0 < n < J["roles"]["bass"]["notes"] and f"(같은 음 되풀이 살림 {n}, " in md


@pytest.mark.parametrize("edit", [None, {"octave": [{"bars": [11, 11], "shift": -12}]}])
def test_run_says_when_a_repeat_is_written_an_octave_apart(run, edit):  # noqa: F811
    """The second of two bars on one pitch is written an octave down: at its barline a pair of one tracked note stands
    octaves apart; the answer to the question still merges it."""
    J, md = run(manifest={"bass": edit} if edit else None)
    b, q = J["roles"]["bass"], next(q for q in J["questions"] if q["kind"] == "bass_repeat")
    assert b["repeats_octave_apart"] == sum(d["repeats_octave_apart"] for d in J["per_bar"]["bass"]) == int(bool(edit))
    said = "베이스에서 같은 음이 이어지는 것으로 잡혔습니다" + (". 일부는 옥타브가 다르게 적혀 있습니다. " if edit else ". ") + "그 음을 "
    assert q["text"].startswith(said) and q["text"] in md
    assert f"되풀이 살림 {b['repeats_kept']}" + (", 그중 옥타브가 다른 1 포함, 합침" if edit else ", 합침") in md
    if edit:
        J2, _ = run(manifest={"bass": dict(edit, repeats=[{"bars": [10, 11], "mode": "merge"}])})
        assert J2["roles"]["bass"]["repeats_octave_apart"] == 0


def test_run_does_not_count_a_note_the_manifest_moved_next_to_half_a_pair(run):  # noqa: F811
    """Bar 14 changes the pitch. It loses its first note, and the last note of bar 13 is written on the pitch of bar 14:
    the second note of bar 14 has lost its other half, and the moved note does not take that place."""
    J, _ = run(manifest={"bass": {"drop": [{"pos": "14:1:0"}], "replace": [{"pos": "13:4:48", "pitch": 40}]}})
    assert [x.split(": ")[1] for x in J["manifest"]["log"]] == ["removed 40", "45 -> 40"]
    x = J["per_bar"]["bass"][13]
    assert x["notes"] == 7 and x["repeats"] == 6


def test_run_says_where_the_low_notes_are_that_it_does_not_ask_about(run):  # noqa: F811
    """Two low notes, far apart, in a line of eighths: too few for the question, but the summary counts them."""
    def bass(r):
        return dict(r, notes=[dict(n, pitch=33) if i in (30, 90) else n for i, n in enumerate(r["notes"])])
    J, md = run(bass_raw=bass)
    bars = [d["bar"] for d in J["per_bar"]["bass"] if d["low"]]
    assert J["roles"]["bass"]["low_notes"] == len(bars) == 2 and not [q for q in J["questions"] if q["kind"] == "bass_low"]
    left, = J["roles"]["bass"]["not_asked"]
    assert left["code"] == "BASS_LOW_NOTES" and left["bars"] == [[b, b] for b in bars]
    line, = [x for x in md.splitlines() if x.startswith("   - 아래에서 따로 묻지 않은 곳: ")]
    assert [int(x[0]) for x in re.findall(TIMED, line)] == bars and "낮은 음(B1 이하) " in line


def test_run_does_not_say_the_low_bass_was_not_caught(run):  # noqa: F811
    """Low notes that were all read: the question speaks of low notes, not of notes that could not be caught."""
    J, md = run(bass_raw=lambda r: dict(r, notes=[dict(n, pitch=33 + (i // 2) % 2) for i, n in enumerate(r["notes"])]))
    codes = {c for s in J["sections"] for c in s["codes"]}
    assert "BASS_LOW_NOTES" in codes and "BASS_UNTRACKED" not in codes
    text = _asked(J, md, "bass_low")
    assert text and "못" not in text
    assert J["roles"]["bass"]["not_asked"] == [] and "따로 묻지 않은 곳" not in md


def test_run_gives_every_range_a_time_and_keeps_the_agent_line_apart(run):  # noqa: F811
    J, md = run()
    part = md.split("## 들어 볼 사람에게 묻기")[1].split("\n## ")[0]
    lines = part.splitlines()
    asked = [x for x in lines if re.match(r"\d+\. ", x)]
    places = [x for x in lines if x.startswith(PLACE)]
    assert len(asked) == len(J["questions"]) >= 2 and len(places) == sum(bool(q["bars"]) for q in J["questions"]) >= 1
    assert not re.findall(RANGE, " ".join(asked)) and all(re.search(TIMED, x) for x in places)
    places = [re.sub(TOTAL, "", x) for x in places]
    assert len(re.findall(RANGE, " ".join(places))) == len(re.findall(TIMED, " ".join(places)))
    assert sum(x.startswith("   - 에이전트용: ") for x in lines) == sum(bool(q["agent"]) for q in J["questions"])
    assert "bass.repeats" in part and not any("bass.repeats" in x or "lead.voice" in x for x in asked)
    for q in J["questions"]:
        assert {"kind", "bars", "text"} <= set(q)
