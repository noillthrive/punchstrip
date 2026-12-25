"""align 의 마디·박 시각 표를 믿을 수 있는가: 몰린 박, 구간 경계와 반올림, 짧은 구간의 비율, 첫 마디 시각."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

import synth
from mabiear import server

CH12 = [["C4", "E4", "G4"], ["A3", "C4", "E4"], ["F3", "A3", "C4"], ["G4", "B3", "D4"],
        ["E4", "G4", "B3"], ["D4", "F3", "A3"], ["C4", "E4", "A4"], ["G2", "B3", "D4"],
        ["A4", "C4", "E4"], ["B3", "D4", "G4"], ["F3", "C4", "A4"], ["E2", "B3", "E4"]]
EXTRA = [["C3", "G2", "E4"], ["A1", "E2", "C4"], ["D4", "A4", "F3"], ["B3", "E4", "G2"]]


def _doc(res) -> dict:
    return json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))


def _bars(chords, beat: float) -> list[np.ndarray]:
    return [synth.chord_beats(c, 4, beat) for c in chords]


def _times(doc) -> np.ndarray:
    """모든 박과 마지막 마디 끝의 원곡 시각."""
    ms = doc["measures"]
    return np.array([x for m in ms for x in m["beats_orig"]] + [ms[-1]["orig_end_sec"]])


# ---------------------------------------------------------------- 몰린 박

@pytest.fixture(params=["lost_bar", "swapped_bars"])
def folding(tmp_path: Path, request):
    """녹음과 악보가 한두 마디 다르다(6마디가 짧은 쉼으로 줄었거나 5·6마디가 바뀜). 경로가 박을 한 시각에 몬다."""
    d = tmp_path / "in"
    rend = synth.write_wav(d / "r.wav", synth.song(CH12, 120, tail=1.0))
    meta = synth.write_json(d / "r.json", synth.meta_for(120, 12, wav=str(rend)))
    if request.param == "lost_bar":
        bars = _bars(CH12, 0.5)
        bars[5] = synth.silence(0.4)
    else:
        bars = _bars(CH12[:4] + [CH12[5], CH12[4]] + CH12[6:], 0.5)
    orig = synth.write_wav(d / "o.wav", np.concatenate([synth.silence(1.0)] + bars + [synth.silence(1.0)]))
    return d, rend, meta, orig


@pytest.mark.parametrize("mapping, ratio_range", [("auto", [0.9, 1.1]), ("path", [0.9, 1.1]), ("path", None)])
def test_path_map_never_puts_two_beats_on_one_instant(tmp_path, folding, mapping, ratio_range):
    d, rend, meta, orig = folding
    res = server.tool_align(str(rend), str(meta), str(orig), mapping=mapping, tempo_ratio_range=ratio_range,
                            out_dir=str(tmp_path / "out"))
    doc = _doc(res)
    refused = mapping == "auto" and doc["confidence"]["level"] == "낮음"  # auto 는 그런 경로를 쓰지 않는다
    assert doc["mapping_used"] == ("linear" if refused else "path")
    gaps = np.diff(_times(doc))
    assert gaps.min() > 0.14, np.round(gaps, 3)  # 렌더 한 박은 0.5초
    for m, n in zip(doc["measures"], doc["measures"][1:]):
        assert m["orig_start_sec"] == m["beats_orig"][0] and m["orig_end_sec"] == n["orig_start_sec"], (m, n)
    # 저장한 경로(온셋을 렌더로 옮길 때 씀)도 같은 시각을 준다
    p = np.array(doc["path"])
    t = np.array([x for m in doc["measures"] for x in m["beats_render"]])
    assert np.max(np.abs(np.interp(t, p[:, 0], p[:, 1]) - _times(doc)[:-1])) < 0.03
    rep, short = doc["beat_repairs"], res["summary"]["beat_repairs"]
    assert rep["count"] == len(rep["beats"]) == short["count"], (rep, short)
    if ratio_range is None or refused:
        return  # 자유 DTW는 경우에 따라 몰리지 않는다: 순서만 본다
    assert rep["count"] > 0, rep
    rows = {m["measure"]: m for m in doc["measures"]}
    for x in rep["beats"]:
        now = rows[x["measure"]]["orig_end_sec"] if x["beat"] == "end" else rows[x["measure"]]["beats_orig"][x["beat"] - 1]
        assert now == x["orig_sec"] != x["was_sec"], x
        assert str(x["measure"]) in short["measures"] or "-" in short["measures"]
    warn = [w for w in res["summary"]["warnings"] if "beat_repairs" in w]
    assert len(warn) == 1 and f"박 {rep['count']}개" in warn[0], res["summary"]["warnings"]


def test_straight_map_reports_no_repairs(tmp_path, folding):
    d, rend, meta, orig = folding
    res = server.tool_align(str(rend), str(meta), str(orig), mapping="linear", out_dir=str(tmp_path / "out"))
    assert res["summary"]["beat_repairs"]["count"] == 0
    assert not any("beat_repairs" in w for w in res["summary"]["warnings"])


def _spread(t, v, piece=None, a=0.0, b=1.0):
    from mabiear.align import apply_spans, collapsed_spans

    t, v = np.asarray(t, dtype=float), np.asarray(v, dtype=float)
    piece = np.full(t.size, -1) if piece is None else np.asarray(piece)
    return apply_spans(t, v, collapsed_spans(t, v, piece, a, b))


def test_collapsed_beats_are_spread_between_good_neighbours():
    t = np.arange(8.0)
    got = _spread(t, [0, 1, 2, 2, 2, 5, 6, 7])
    assert got == pytest.approx([0, 1, 2, 3, 4, 5, 6, 7])
    # 거꾸로 간 박, 거의 0인 박도 같은 결함이다
    assert _spread(t, [0, 1, 2, 1.5, 4, 5, 6, 7]) == pytest.approx(t)
    assert _spread(t, [0, 1, 2, 2.01, 4, 5, 6, 7]) == pytest.approx(t)
    # 표의 처음과 끝: 한쪽 이웃만으로 비율대로
    assert _spread(t, [3, 3, 3, 3, 4, 5, 6, 7]) == pytest.approx(t)
    assert _spread(t, [0, 1, 2, 3, 4, 4, 4, 4]) == pytest.approx(t)
    # 전부 한 시각이면 전역 직선
    assert _spread(t, np.full(8, 5.0), a=2.0, b=1.1) == pytest.approx(2.0 + 1.1 * t)
    # 바로 옆 이웃끼리도 너무 가까우면 더 넓혀서 나눈다
    got = _spread(np.arange(10.0), [0, 1, 2, 3, 3, 3, 3, 3.4, 8, 9])
    assert np.diff(got).min() > 0.4, got


def test_collapsed_beats_any_path_comes_out_in_order():
    rng = np.random.default_rng(5)
    for _ in range(300):
        n = int(rng.integers(2, 60))
        b = float(rng.uniform(0.5, 2.0))
        t = np.cumsum(rng.uniform(0.2, 1.0, n))
        step = np.diff(t, prepend=0.0) * b * rng.choice([0.0, 0.001, 0.2, 0.9, 1.0, 1.1, 3.0, -0.5], n)
        got = _spread(t, np.cumsum(step), a=0.0, b=b)
        assert (np.diff(got) >= 0.3 * b * np.diff(t)).all(), (t, step, got)


def test_jump_between_pieces_is_not_a_collapse():
    """구간을 옮긴 편곡: 경계에서 원곡 시각이 되돌아가는 것은 그대로 두고, 한 구간 안의 몰린 박만 편다."""
    t = np.arange(8.0)
    v = [20, 21, 22, 23, 4, 5, 5, 7]
    got = _spread(t, v, piece=[0, 0, 0, 0, -1, -1, -1, -1], a=0.0)
    assert got == pytest.approx([20, 21, 22, 23, 4, 5, 6, 7])


# ---------------------------------------------------------------- 예전 판이 쓴 파일

def _old_file(tmp_path, beats_orig, name="old_align.json", **more):
    """마디 하나 = 박 네 개(렌더 0.5초씩)인 예전 형식의 정렬표."""
    ms = []
    for i, bo in enumerate(beats_orig):
        end = beats_orig[i + 1][0] if i + 1 < len(beats_orig) else bo[-1] + 0.5
        ms.append({"measure": i + 1, "render_start_sec": 2.0 * i, "render_end_sec": 2.0 * i + 2.0, "orig_start_sec": bo[0],
                   "orig_end_sec": end, "beats_render": [2.0 * i + 0.5 * k for k in range(4)], "beats_orig": list(bo)})
    path = [[t, v] for m in ms for t, v in zip(m["beats_render"], m["beats_orig"])]
    return synth.write_json(tmp_path / name, {
        "schema": "mabiear.align/1", "offset_sec": 1.0, "tempo_ratio": 1.0, "mapping_used": "path", "measures": ms,
        "path": path, "confidence": {"level": "보통", "warnings": ["예전 경고"]}, **more})


def test_old_file_with_collapsed_beats_is_repaired_on_load(tmp_path):
    from mabiear.chroma import load_align
    from mabiear.scorenotes import meta_align_map

    f = _old_file(tmp_path, [[1.0, 1.5, 2.0, 2.5], [3.0, 3.8, 3.8, 4.5], [5.0, 5.5, 6.0, 6.5]])
    before = f.read_bytes()
    al = load_align(f)
    assert al["measures"][1]["beats_orig"] == pytest.approx([3.0, 3.5, 4.0, 4.5])
    assert al["measures"][0]["beats_orig"] == [1.0, 1.5, 2.0, 2.5]
    assert al["beat_repairs"]["by"] == "loader" and [x["beat"] for x in al["beat_repairs"]["beats"]] == [2, 3]
    assert al["confidence"]["warnings"][0] == "예전 경고" and "2마디" in al["confidence"]["warnings"][1]
    assert al["confidence"]["level"] == "낮음"  # 박 13개 가운데 2개(15%)를 고쳤다: 보통에서 한 단계
    assert np.diff([y for _, y in al["path"]]).min() > 0.3
    assert f.read_bytes() == before
    meta = synth.write_json(tmp_path / "r.json", synth.meta_for(120, 3))
    doc = json.loads(meta.read_text(encoding="utf-8"))
    for m in doc["measures"]:
        m["sig"] = "4/4"
    synth.write_json(meta, doc)
    tm = meta_align_map(meta, f)  # 음 단위 도구가 읽는 길
    assert np.diff(tm.sec(np.arange(0, 3 * 384 + 1, 96))).min() > 0.3


def test_old_segment_file_first_bar_after_the_cut(tmp_path):
    """예전 판이 경계를 0.001초로 반올림해, 경계 마디에 앞 구간의 시각을 적은 파일."""
    from mabiear.chroma import load_align

    segs = [{"render_from_sec": 0.0, "render_to_sec": 2.001, "offset_sec": 1.0, "tempo_ratio": 1.0},
            {"render_from_sec": 2.001, "render_to_sec": 6.0, "offset_sec": 11.0, "tempo_ratio": 1.0}]
    f = _old_file(tmp_path, [[1.0, 1.5, 2.0, 2.5], [3.0, 13.5, 14.0, 14.5], [15.0, 15.5, 16.0, 16.5]],
                  mapping_used="segments", segments=segs)
    al = load_align(f)
    assert [m["orig_start_sec"] for m in al["measures"]] == pytest.approx([1.0, 13.0, 15.0])
    assert al["measures"][1]["beats_orig"] == pytest.approx([13.0, 13.5, 14.0, 14.5])
    assert al["measures"][0]["orig_end_sec"] == pytest.approx(3.0)


@pytest.mark.parametrize("change", [
    {"measures": [{"measure": 1, "orig_start_sec": 0.0, "orig_end_sec": 2.0}]}, {"measures": [1, 2]}, {"measures": []},
    {"tempo_ratio": None}, {"offset_sec": "x"}, {"path": [[1]]}, {"path": None}, {"confidence": None},
    {"mapping_used": "segments", "segments": [{}]}, {"mapping_used": "segments", "segments": None}])
def test_old_or_odd_file_still_loads(tmp_path, change):
    from mabiear.chroma import load_align

    f = _old_file(tmp_path, [[1.0, 1.5, 2.0, 2.5], [3.0, 3.8, 3.8, 4.5]], **change)
    al = load_align(f)
    want = change.get("measures")
    assert len(al["measures"]) == (2 if want is None else len(want))


# ---------------------------------------------------------------- 구간 경계와 반올림

def _cut_song(d: Path, bpm: float, after: int):
    """렌더 12마디. 원곡에는 렌더 after 마디 뒤에 네 마디가 더 있다(같은 템포, 1초 무음 뒤 시작)."""
    beat = 60.0 / bpm
    rend = synth.write_wav(d / "r.wav", synth.song(CH12, bpm, tail=1.0))
    meta = synth.write_json(d / "r.json", synth.meta_for(bpm, 12, wav=str(rend)))
    orig = synth.write_wav(d / "o.wav", np.concatenate(
        [synth.silence(1.0)] + _bars(CH12[:after] + EXTRA + CH12[after:], beat) + [synth.silence(1.0)]))
    true = 1.0 + np.array([i + (4 if i >= after else 0) for i in range(12)]) * 4 * beat
    return rend, meta, orig, true, 4 * beat


@pytest.mark.parametrize("bpm, after, digits", [(90, 4, 9), (90, 4, 3), (90, 5, 3), (90, 4, 1), (110, 5, 3), (110, 5, 1),
                                                (70, 4, 3), (70, 3, 1)])
def test_first_bar_after_a_cut_follows_its_own_segment(tmp_path, bpm, after, digits):
    """경계를 정확한 마디 시각으로 주든, 도구가 보여 주는 대로 반올림해 주든(올림·내림) 결과가 같다."""
    rend, meta, orig, true, bar = _cut_song(tmp_path / "in", bpm, after)
    cut, end = round(after * bar, digits), round(12 * bar, digits)
    res = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"), segments=[
        {"render_from_sec": 0.0, "render_to_sec": cut}, {"render_from_sec": cut, "render_to_sec": end}])
    doc = _doc(res)
    ms = doc["measures"]
    assert np.abs(np.array([m["orig_start_sec"] for m in ms]) - true).max() < 0.05
    assert np.abs(np.array([m["orig_end_sec"] for m in ms]) - true - bar).max() < 0.05
    assert all(0.95 < m["local_tempo_ratio"] < 1.05 for m in ms)
    assert doc["beat_repairs"]["count"] == 0
    # 건너뛴 원곡 구간은 정확히 두 마디 선 사이다: 경계 마디의 첫 온셋이 그 안에 들지 않는다
    (g0, g1), = doc["orig_gaps"]
    assert g0 == pytest.approx(ms[after - 1]["orig_end_sec"], abs=2e-3) and g1 == pytest.approx(true[after], abs=0.05)
    assert g1 <= ms[after]["orig_start_sec"] + 1e-3
    # 저장한 경로로 원곡 → 렌더: 경계 바로 앞과 뒤도 제자리
    from mabiear.align import orig_to_render
    t = np.array([g0 - 0.02, g1 + 0.02])
    assert orig_to_render(doc, t) == pytest.approx([after * bar - 0.02, after * bar + 0.02], abs=0.01)


def test_segment_times_are_printed_as_given(tmp_path):
    """요약문과 경고의 구간 시각을 옮겨 적어도 마디 선을 잃지 않는다(10.667을 10.7로 줄이지 않는다)."""
    rend, meta, orig, _, bar = _cut_song(tmp_path / "in", 90, 4)
    free = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"), name="free")
    assert any("0.0~10.667초" in w for w in free["summary"]["warnings"]), free["summary"]["warnings"]
    seg = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"), name="seg", segments=[
        {"render_from_sec": 0.0, "render_to_sec": 4 * bar}, {"render_from_sec": 4 * bar, "render_to_sec": 12 * bar}])
    assert "구간 10.667~32.0초" in seg["summary_text"]


def test_cut_inside_a_bar_is_said(tmp_path):
    rend, meta, orig, _, bar = _cut_song(tmp_path / "in", 120, 4)
    res = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"), segments=[
        {"render_from_sec": 0.0, "render_to_sec": 9.0}, {"render_from_sec": 9.0, "render_to_sec": 24.0}])
    w = [x for x in res["summary"]["warnings"] if "구간 경계가 있어" in x]
    assert len(w) == 1 and w[0].startswith("5마디 안(렌더 9.0초)"), res["summary"]["warnings"]


def test_tail_after_the_last_bar_leaves_no_stray_path_points(tmp_path):
    """렌더 꼬리(마지막 마디 뒤)가 전역 직선의 점으로 경로에 섞이면 마지막 구간의 원곡 → 렌더가 그 근처에서 튄다."""
    from mabiear.align import orig_to_render

    d = tmp_path / "in"
    rend = synth.write_wav(d / "r.wav", synth.song(CH12, 120, tail=3.0))
    meta = synth.write_json(d / "r.json", synth.meta_for(120, 12, wav=str(rend)))
    order = CH12[:8] + EXTRA[:2] + CH12[8:]  # 앞 8마디가 전역 직선을 정하고, 뒤 네 마디는 4초 늦다
    orig = synth.write_wav(d / "o.wav", np.concatenate([synth.silence(1.0)] + _bars(order, 0.5) + [synth.silence(1.0)]))
    res = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"), tempo_ratio_range=[0.99, 1.01],
                            segments=[{"render_from_sec": 0.0, "render_to_sec": 16.0},
                                      {"render_from_sec": 16.0, "render_to_sec": 24.0}])
    doc = _doc(res)
    assert abs(doc["offset_sec"] - 1.0) < 0.1  # 전제: 전역 직선이 마지막 구간의 직선과 다르다
    t = np.arange(21.1, 28.9, 0.1)
    assert np.abs(orig_to_render(doc, t) - (t - 5.0)).max() < 0.05


# ---------------------------------------------------------------- 짧은 구간의 템포 비율

@pytest.fixture
def two_short_cuts(tmp_path: Path):
    """렌더 12마디 120BPM. 원곡은 같은 템포인데 4마디와 8마디 뒤에 한 마디씩 더 있다: 전역 직선은 비율을 늘려 메우려 한다."""
    d = tmp_path / "in"
    rend = synth.write_wav(d / "r.wav", synth.song(CH12, 120, tail=1.0))
    meta = synth.write_json(d / "r.json", synth.meta_for(120, 12, wav=str(rend)))
    order = CH12[:4] + EXTRA[:1] + CH12[4:8] + EXTRA[1:2] + CH12[8:]
    orig = synth.write_wav(d / "o.wav", np.concatenate([synth.silence(1.0)] + _bars(order, 0.5) + [synth.silence(1.0)]))
    true = 1.0 + 2.0 * np.array([0, 1, 2, 3, 5, 6, 7, 8, 10, 11, 12, 13])
    return rend, meta, orig, true


THIRDS = [{"render_from_sec": 8.0 * i, "render_to_sec": 8.0 * i + 8.0} for i in range(3)]


@pytest.mark.parametrize("ratio_range, bound", [([0.9, 1.1], True), ([0.8, 1.25], False)])
def test_short_segments_do_not_inherit_a_failed_global_ratio(tmp_path, two_short_cuts, ratio_range, bound):
    """전역 비율이 범위 끝에 걸렸을 때도, 끝에 걸리지 않고 그냥 틀렸을 때도 구간들은 제 비율(1.0)로 제자리에 온다."""
    rend, meta, orig, true = two_short_cuts
    res = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"), tempo_ratio_range=ratio_range,
                            segments=THIRDS)
    s = res["summary"]
    assert abs(s["tempo_ratio"] - 1.0) > 0.05 and s["ratio_at_bound"] is bound, s["tempo_ratio"]  # 전역은 틀렸다
    assert np.abs(np.array([m["orig_start_sec"] for m in s["measures"]]) - true).max() < 0.03
    for sg in s["segments"]:
        assert sg["ratio_fixed"] is True and sg["ratio_source"] == "shared", sg
        assert abs(sg["tempo_ratio"] - 1.0) < 0.003 and sg["confidence"] == "높음" and sg["confidence_notes"] == [], sg
    assert "(구간들이 함께 고른 비율)" in res["summary_text"]


def test_short_segment_keeps_a_global_ratio_that_fits(tmp_path):
    rend, meta, orig, true, bar = _cut_song(tmp_path / "in", 120, 4)
    s = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"), segments=[
        {"render_from_sec": 0.0, "render_to_sec": 8.0}, {"render_from_sec": 8.0, "render_to_sec": 24.0}])["summary"]
    assert [x["ratio_source"] for x in s["segments"]] == ["global", "own"], s["segments"]
    assert s["segments"][0]["tempo_ratio"] == pytest.approx(s["tempo_ratio"], abs=1e-4)
    assert [x["confidence"] for x in s["segments"]] == ["높음", "높음"]


def test_short_segment_without_evidence_for_its_ratio_is_not_high(tmp_path):
    """화음이 거의 바뀌지 않는 짧은 구간은 어떤 비율로도 잘 맞는다: 점수는 높아도 신뢰도는 높음이 아니고 까닭을 말한다."""
    d = tmp_path / "in"
    chords = CH12[:4] + [CH12[4]] * 4 + CH12[8:]
    rend = synth.write_wav(d / "r.wav", synth.song(chords, 120, tail=1.0))
    meta = synth.write_json(d / "r.json", synth.meta_for(120, 12, wav=str(rend)))
    order = chords[:4] + EXTRA[:1] + chords[4:8] + EXTRA[1:2] + chords[8:]
    orig = synth.write_wav(d / "o.wav", np.concatenate([synth.silence(1.0)] + _bars(order, 0.5) + [synth.silence(1.0)]))
    res = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"), segments=THIRDS[1:2])
    s = res["summary"]
    sg, = s["segments"]
    assert s["ratio_at_bound"] is True and sg["warp_score"] > 0.85
    assert 0.95 < sg["tempo_ratio"] < 1.05, sg  # 범위 끝이 아니라 구별되지 않는 비율들의 가운데
    assert sg["confidence"] != "높음" and any("템포 비율을 확인하지 못함" in x for x in sg["confidence_notes"]), sg
    assert any(w.startswith("segments[0](8.0~16.0초)") and "확인하지 못함" in w for w in s["warnings"]), s["warnings"]
    assert ["낮음", "보통", "높음"].index(s["confidence"]) <= ["낮음", "보통", "높음"].index(sg["confidence"])


def test_long_segment_at_the_edge_of_the_ratio_range_is_not_high(tmp_path):
    """스스로 비율을 찾은 구간도 범위 끝에 걸리면 신뢰도를 낮추고 알린다(실제 비율 1.0, 범위 1.02부터)."""
    rend, meta, orig, _, _ = _cut_song(tmp_path / "in", 120, 4)
    s = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"), tempo_ratio_range=[1.02, 1.1],
                          segments=[{"render_from_sec": 8.0, "render_to_sec": 24.0}])["summary"]
    sg, = s["segments"]
    assert sg["ratio_source"] == "own" and sg["ratio_at_bound"] is True and sg["confidence"] != "높음", sg
    assert any(w.startswith("segments[0]") and "끝에 걸림" in w for w in s["warnings"]), s["warnings"]


# ---------------------------------------------------------------- 첫 마디 시각

@pytest.fixture
def played_twice(tmp_path: Path):
    """원곡이 같은 8마디를 두 번 연주하고 그때마다 뒤 네 마디가 느려진다: 경로를 쓰고, 두 자리의 점수가 같다."""
    d = tmp_path / "in"
    rend = synth.write_wav(d / "r.wav", synth.song(CH12[:8], 120, tail=1.0))
    meta = synth.write_json(d / "r.json", synth.meta_for(120, 8, wav=str(rend)))
    once = _bars(CH12[:4], 60 / 136) + _bars(CH12[4:8], 60 / 104)
    orig = synth.write_wav(d / "o.wav", np.concatenate([synth.silence(1.5)] + once + once + [synth.silence(1.0)]))
    return rend, meta, orig, 16 * (60 / 136 + 60 / 104)


def test_first_bar_is_named_from_the_active_map(tmp_path, played_twice):
    """경로를 쓰면 전역 직선의 절편은 첫 마디 시각이 아니다: 요약문과 반복 경고는 마디 표의 시각을 말한다."""
    import re

    rend, meta, orig, once = played_twice
    res = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"))
    s = res["summary"]
    first = s["measures"][0]["orig_start_sec"]
    assert s["mapping_used"] == "path" and s["repeat_ambiguous"] is True
    assert abs(first - s["offset_sec"]) > 0.15  # 렌더 0초 = 첫 마디인데 두 값이 다르다(이 시험의 전제)
    assert min(abs(first - 1.5), abs(first - 1.5 - once)) < 0.1 and s["first_measure_orig_sec"] == first
    lines = res["summary_text"].splitlines()
    assert lines[0].startswith(f"1마디 시작 = 원곡 {first:.2f}초") and "경로 지도" in lines[0], lines
    named = [x for x in lines if "렌더 0초 = 원곡" in x]
    assert len(named) == 1 and named[0].startswith("전역 직선: ") and "참고값" in named[0], lines
    w, = [x for x in s["warnings"] if "반복 구간일 수 있음" in x]
    chosen, other = (float(x) for x in re.search(r"첫 마디 원곡 ([-\d.]+)초\(.*?다른 후보 ([-\d.]+)초", w).groups())
    assert chosen == pytest.approx(first, abs=0.006), (w, first)
    # 후보도 같은 기준이라 두 시각의 차가 두 자리의 거리다
    assert abs(other - chosen) == pytest.approx(once, abs=0.1)
    alt = s["alternatives"][0]
    assert alt["first_measure_orig_sec"] == pytest.approx(first + alt["shift_sec"], abs=2e-3)


def test_first_bar_and_window_warning_agree_with_the_table(tmp_path, played_twice):
    rend, meta, orig, _ = played_twice
    s = server.tool_align(str(rend), str(meta), str(orig), search_sec=[0.0, 12.0], mapping="path",
                          out_dir=str(tmp_path / "out"))["summary"]
    w, = [x for x in s["warnings"] if "search_sec 구간" in x]
    assert f"원곡 {s['measures'][0]['orig_start_sec']:.1f}~{s['measures'][-1]['orig_end_sec']:.1f}초" in w, (w, s["measures"])


def test_report_labels_the_line_intercept(tmp_path, played_twice):
    rend, meta, orig, _ = played_twice
    res = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"))
    rep = server.tool_report(align_json=res["out_path"], out_dir=str(tmp_path / "rep"))
    text = Path(rep["out_path"]).read_text(encoding="utf-8")
    line, = [x for x in text.splitlines() if "렌더 0초" in x]
    assert line.startswith("- 전역 직선: ")
    assert f"- 첫 마디 시작 = 원곡 **{res['summary']['first_measure_orig_sec']:.3f}초**" in text
