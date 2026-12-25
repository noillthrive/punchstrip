"""richness_compare: 무음 마디는 세기 평균에 들지 않고, 몇 마디인지 따로 나온다."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import synth

from mabiear import server

CH = [["C4", "E4", "G4"], ["A3", "C4", "E4"], ["F3", "A3", "C4"], ["G4", "B3", "D4"]]
BEAT, BAR = 0.5, 2.0


def _doc(res):
    return json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))


def _files(tmp_path, render, orig, bars):
    d = tmp_path / "in"
    r = synth.write_wav(d / "r.wav", render)
    o = synth.write_wav(d / "o.wav", orig)
    return str(r), str(synth.write_json(d / "r.json", synth.meta_for(120, bars, wav=str(r)))), str(o)


def _run(tool, tmp_path, three, offset, **kw):
    out = dict(out_dir=str(tmp_path / "out"), name="x", overwrite=True)
    al = server.tool_align(*three, offset_sec=offset, tempo_ratio=1.0, **out)
    return tool(*three, al["out_path"], **out, **kw)


def _bars(n, silent=(), gain=1.0):
    rng = np.random.default_rng(1)
    out = []
    for i in range(n):
        y = synth.chord_beats(CH[i % 4], 4, BEAT) + 0.01 * rng.standard_normal(int(BAR * synth.SR))
        out.append(gain * y * (i + 1 not in silent))
    return np.concatenate([*out, synth.silence(1.0)]).astype(np.float32)


def _rich(tmp_path, render, orig, bars):
    return _run(server.tool_richness_compare, tmp_path, _files(tmp_path, render, orig, bars), 0.0)


@pytest.mark.parametrize("render_silent, orig_silent", [((8,), ()), ((), (3,)), ((1, 8), (3,)), ((5,), (5,)),
                                                        ((1, 2, 3, 4, 5), ())])
def test_silent_bars_leave_the_band_levels_alone(tmp_path, render_silent, orig_silent):
    """렌더는 같은 음악을 6dB 작게 튼 것: 무음 마디가 어느 쪽에 몇 개 있어도 세기 차 -6dB, 대역 모양 차 0."""
    res = _rich(tmp_path, _bars(8, render_silent, 0.5), _bars(8, orig_silent), 8)
    doc, sm = _doc(res), res["summary"]
    assert sm["level_offset_db"] == pytest.approx(-6.02, abs=0.05)
    assert list(sm["band_db_diff_mean"].values()) == pytest.approx([-6.02] * 3, abs=0.05)
    assert list(sm["band_db_rel_mean"].values()) == pytest.approx([0.0] * 3, abs=0.05)
    want = {m: "both" if m in render_silent and m in orig_silent else "render" if m in render_silent else "original"
            for m in sorted({*render_silent, *orig_silent})}
    assert sm["silent_measures"] == [{"measure": m, "silent": v} for m, v in want.items()]
    assert sm["measures"] == 8 and sm["level_measures"] == 8 - len(want)
    for m in doc["measures"]:
        assert m["silent"] == want.get(m["measure"])
        assert (m["band_db_diff"] is None) == (m["band_db_rel"] is None) == (m["full_db_diff"] is None) == (m["silent"] is not None)
    assert f"세기 차에서 뺀 마디 {len(want)}개" in res["summary_text"]
    first = [m for m, v in want.items() if v == "render"][:3]
    assert [x["measure"] for x in doc["emptiest"]][:len(first)] == first  # 원곡은 울리는데 렌더가 무음이면 가장 빈 마디다
    md = Path(server.tool_report(richness_json=res["out_path"], out_dir=str(tmp_path / "rep"), overwrite=True)["out_path"]).read_text(encoding="utf-8")
    assert f"세기 차에서 뺀 마디 {len(want)}개" in md and ("무음이라 세기 차 없음" in md) == bool(first)


def test_bars_past_the_end_of_the_recording_are_silent_bars(tmp_path):
    res = _rich(tmp_path, _bars(8), _bars(8)[:int(6 * BAR * synth.SR)], 8)
    sm = res["summary"]
    assert sm["silent_measures"] == [{"measure": 7, "silent": "original"}, {"measure": 8, "silent": "original"}]
    assert list(sm["band_db_rel_mean"].values()) == pytest.approx([0.0] * 3, abs=0.1) and abs(sm["level_offset_db"]) < 0.1


def test_a_silent_render_bar_ranks_before_a_bar_with_as_few_note_starts(tmp_path):
    """음 시작 비율이 같은 두 마디(3마디는 잡음만, 5마디는 무음): 무음인 마디가 더 비어 있다."""
    y = _bars(6, (5,))
    y[int(2 * BAR * synth.SR):int(3 * BAR * synth.SR)] = 0.01 * np.random.default_rng(2).standard_normal(int(BAR * synth.SR))
    doc = _doc(_rich(tmp_path, y, _bars(6), 6))
    a, b = doc["emptiest"][:2]
    assert (a["measure"], a["silent"], b["measure"], b["silent"]) == (5, "render", 3, None) and a["onset_ratio"] == b["onset_ratio"]


def test_nothing_but_silence_has_no_level(tmp_path):
    res = _rich(tmp_path, _bars(2, (1, 2)), _bars(2), 2)
    sm = res["summary"]
    assert sm["level_offset_db"] is None and set(sm["band_db_rel_mean"].values()) == {None} and sm["level_measures"] == 0
    assert "전체 세기 차 -를 뺀 값" in res["summary_text"]
    server.tool_report(richness_json=res["out_path"], out_dir=str(tmp_path / "rep"))


def test_no_silent_bar_no_line(tmp_path):
    res = _rich(tmp_path, _bars(4, gain=0.5), _bars(4), 4)
    assert res["summary"]["silent_measures"] == [] and "무음" not in res["summary_text"]
