"""onset_compare: 원곡에 온셋이 없는 마디는 0점이 아니라 '견줄 것 없음'이고 평균에서 빠진다."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import synth
from test_onset_bar_lines import CH, _doc, _files, _run

from mabiear import server

SR = synth.SR


def _bars(plan: str) -> np.ndarray:
    """마디마다 한 글자(120, 4/4): b = 박마다 치는 화음, r = 첫 박에 한 번 쳐서 다음 글자가 '-'인 동안 울림, . = 쉼."""
    out, i = [], 0
    while i < len(plan):
        n = 1 + len(plan[i + 1:]) - len(plan[i + 1:].lstrip("-")) if plan[i] == "r" else 1
        notes = CH[i % 4]
        t = np.arange(int(2.0 * n * SR)) / SR
        out.append({"b": lambda: synth.chord_beats(notes, 4, 0.5), ".": lambda: synth.silence(2.0),
                    "r": lambda: 0.25 * np.exp(-0.4 * t) * sum(np.sin(2 * np.pi * synth.NOTE[x] * t) for x in notes)}[plan[i]]())
        i += n
    return np.concatenate([*out, synth.silence(1.0)]).astype(np.float32)


def _compare(tmp_path, ours, original, **kw):
    three = _files(tmp_path, _bars(ours), np.concatenate([synth.silence(1.0), _bars(original)]), bars=len(ours))
    res = _run(server.tool_onset_compare, tmp_path, three, 1.0, **kw)
    return res, _doc(res)


def test_a_ringing_chord_in_the_original_is_not_scored(tmp_path):
    """4마디: 원곡은 3마디의 화음이 울리고만 있고 우리는 박마다 친다. 8마디: 둘 다 울리고만 있다."""
    res, doc = _compare(tmp_path, "bbrbbbr-b", "bbr-bbr-b")
    m = {x["measure"]: x for x in doc["measures"]}
    assert (m[4]["render_onsets"], m[4]["orig_onsets"]) == (4, 0) and (m[8]["render_onsets"], m[8]["orig_onsets"]) == (0, 0), doc["measures"]
    for k in (4, 8):
        assert m[k]["nothing_to_compare"] is True and m[k]["f"] is m[k]["precision"] is m[k]["recall"] is None
    assert [k for k, x in m.items() if x["f"] == 1.0 and "nothing_to_compare" not in x] == [1, 2, 3, 5, 6, 7, 9]
    assert doc["mean_f"] == res["summary"]["mean_f"] == 1.0  # 전에는 4마디를 0으로 세어 0.875
    assert doc["nothing_to_compare"] == res["summary"]["nothing_to_compare"] == {"count": 2, "measures": [4, 8]}
    assert not {4, 8} & {b["measure"] for b in doc["bottom"]}
    assert (res["summary"]["measures"], res["summary"]["scored_measures"], doc["scored_measures"]) == (9, 7, 7)
    assert "9마디 중 7마디 온셋 F-점수 평균 1.000" in res["summary_text"]
    assert "원곡에 온셋이 없어 비교에서 뺀 마디 2개: 4, 8" in res["summary_text"]
    assert len(m[4]["render_only_sec"]) == 4 and {b["measure"] for b in doc["mismatched_beats"]} == {4}  # 우리만 친 때는 그대로 남는다


def test_attacks_that_only_the_original_has_still_score_zero(tmp_path):
    """우리 쪽이 울리고만 있으면 그것은 빠진 음이다: 0점이고 평균에 든다."""
    res, doc = _compare(tmp_path, "bbr-bb", "bbbbbb")
    m = {x["measure"]: x for x in doc["measures"]}
    assert (m[4]["f"], m[4]["recall"], m[4]["render_onsets"], m[4]["orig_onsets"]) == (0.0, 0.0, 0, 4)
    assert doc["bottom"][0]["measure"] == 4 and doc["nothing_to_compare"] == {"count": 0, "measures": []}
    assert doc["mean_f"] == pytest.approx(np.mean([x["f"] for x in doc["measures"]]), abs=1e-4)
    assert "비교에서 뺀" not in res["summary_text"] and res["summary_text"].startswith("6마디 온셋")
    assert res["summary"]["measures"] == res["summary"]["scored_measures"] == 6


def test_when_no_measure_can_be_compared_there_is_no_mean(tmp_path):
    res, doc = _compare(tmp_path, "bbrbb", "bbr-b", from_measure=4, to_measure=4)
    assert doc["mean_f"] is None and doc["bottom"] == [] and doc["nothing_to_compare"] == {"count": 1, "measures": [4]}
    assert res["summary"]["scored_measures"] == 0 and res["summary"]["measures"] == 1
    text = res["summary_text"]
    assert "비교한 마디가 없습니다" in text and "알 수 없습니다" in text and "None" not in text
    assert "가장 낮은 마디: 없음" not in text  # 흠이 없다는 말로 읽힌다
    rep = server.tool_report(onset_json=res["out_path"], out_dir=str(tmp_path / "rep"))
    md = Path(rep["out_path"]).read_text(encoding="utf-8")
    assert "온셋을 비교한 마디가 없습니다" in md and "리듬이 덜 맞는 마디" not in md
    assert "온셋을 비교한 마디가 없습니다" in rep["summary_text"]
    assert (rep["summary"]["onset_mean_f"], rep["summary"]["onset_measures"], rep["summary"]["onset_scored_measures"]) == (None, 1, 0)


def test_nearly_nothing_compared_does_not_look_like_nearly_everything(tmp_path):
    """평균이 같은 1.0이어도 여섯 마디 중 두 마디를 비교한 것과 다섯 마디를 비교한 것은 답에서 구별된다."""
    seen = []
    for plan, scored in (("r----b", 2), ("bbr-bb", 5)):
        res, _ = _compare(tmp_path / plan[0], plan, plan)
        s = res["summary"]
        assert s["mean_f"] == 1.0 and (s["measures"], s["scored_measures"], s["nothing_to_compare"]["count"]) == (6, scored, 6 - scored)
        rep = server.tool_report(onset_json=res["out_path"], out_dir=str(tmp_path / plan[0] / "rep"))
        assert (rep["summary"]["onset_measures"], rep["summary"]["onset_scored_measures"]) == (6, scored)
        assert f"6마디 중 {scored}마디" in Path(rep["out_path"]).read_text(encoding="utf-8")
        assert f"6마디 중 {scored}마디" in rep["summary_text"] and f"6마디 중 {scored}마디" in res["summary_text"]
        seen.append(res["summary_text"])
    assert seen[0] != seen[1]


def test_the_report_passes_it_on(tmp_path):
    """B 쪽 결과의 마디 번호는 보고서의 다른 줄처럼 두 번호로 적는다. 이 알림이 없는 예전 결과도 읽는다."""
    res, _ = _compare(tmp_path, "bbrbb", "bbr-b")
    rep = server.tool_report(onset_json=res["out_path"], b_onset_json=res["out_path"], b_measure_offset=1, out_dir=str(tmp_path / "rep"))
    md = Path(rep["out_path"]).read_text(encoding="utf-8")
    assert md.count("원곡에 온셋이 없어 비교에서 뺀 마디 1개") == 2 and rep["summary"]["onset_nothing_to_compare"] == 1
    old = synth.write_json(tmp_path / "old_onset.json", {"schema": "mabiear.onset/1", "mean_f": 0.5, "measures": [
        {"measure": 1, "f": 0.5, "render_onsets": 1, "orig_onsets": 3}], "bottom": [], "mismatched_beats": []})
    rep = server.tool_report(onset_json=str(old), out_dir=str(tmp_path / "rep2"))
    assert "비교에서 뺀" not in Path(rep["out_path"]).read_text(encoding="utf-8")
