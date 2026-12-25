"""정렬을 얼마나 믿을 수 있는가: 의심이 정렬을 쓰는 도구들의 결과까지 가는가."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

import synth
from mabiear import align, server

CH12 = [["C4", "E4", "G4"], ["A3", "C4", "E4"], ["F3", "A3", "C4"], ["G4", "B3", "D4"],
        ["E4", "G4", "B3"], ["D4", "F3", "A3"], ["C4", "E4", "A4"], ["G2", "B3", "D4"],
        ["A4", "C4", "E4"], ["B3", "D4", "G4"], ["F3", "C4", "A4"], ["E2", "B3", "E4"]]


def _doc(res) -> dict:
    return json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))


def _bars(chords, beat: float) -> list[np.ndarray]:
    return [synth.chord_beats(c, 4, beat) for c in chords]


# ---------------------------------------------------------------- 정렬의 의심을 전한다

@pytest.fixture(scope="module")
def tune(tmp_path_factory):
    """12마디 렌더와, 같은 음악이 1초 뒤에 시작하는 원곡. 리드와 전사도 원곡과 같다."""
    d = tmp_path_factory.mktemp("tune")
    rend = synth.write_wav(d / "r.wav", synth.song(CH12, 120, tail=1.0))
    orig = synth.write_wav(d / "o.wav", synth.song(CH12, 120, lead=1.0, tail=1.0))
    meta = synth.write_json(d / "r.json", synth.meta_for(120, 12, wav="r.wav"))
    pitch = [60 + (5 * k) % 12 for k in range(48)]
    notes = synth.write_json(d / "n.json", [{"tick": 96 * k, "len": 96, "pitch": p, "vel": 12} for k, p in enumerate(pitch)])
    csv = d / "v.csv"
    csv.write_text("onset,offset,pitch\n" + "".join(f"{1 + k / 2:.3f},{1.45 + k / 2:.3f},{p}\n"
                                                    for k, p in enumerate(pitch)), encoding="utf-8")
    return {"rend": str(rend), "orig": str(orig), "meta": str(meta), "notes": str(notes), "csv": str(csv)}


def _table(tmp_path, tune, **more) -> str:
    """정렬표를 손으로 만든다(원곡 = 렌더 + 1초). more 로 의심을 얹는다."""
    ms = [{"measure": m["measure"], "render_start_sec": m["start_sec"], "render_end_sec": m["end_sec"],
           "orig_start_sec": m["start_sec"] + 1, "orig_end_sec": m["end_sec"] + 1, "beats_render": m["beats"],
           "beats_orig": [x + 1 for x in m["beats"]]} for m in json.loads(Path(tune["meta"]).read_text(encoding="utf-8"))["measures"]]
    al = {"schema": "mabiear.align/1", "offset_sec": 1.0, "tempo_ratio": 1.0, "mapping_used": "path", "measures": ms,
          "beat_sec": 0.5, "confidence": {"level": "높음", "text": "경로 비용이 낮다", "warnings": []},
          "repeat_ambiguous": False, "ratio_at_bound": False, "alternatives": [], "segments": None,
          "segment_candidates": [], "beat_repairs": {"count": 0, "share": 0.0, "beats": []}, **more}
    return str(synth.write_json(tmp_path / "in" / "hand_align.json", al))


def _run(tool, tune, aj, out, a, b):
    """도구 하나를 a~b마디에 돌린다. 반환 (요약, 요약문)."""
    f, kw = tune, dict(align_json=aj, out_dir=str(out), overwrite=True)
    three, bars = (f["rend"], f["meta"], f["orig"]), dict(from_measure=a, to_measure=b)
    res = {
        "excerpt_ab": lambda: server.tool_excerpt_ab(f["rend"], f["orig"], [[a, b]], **kw),
        "chroma_compare": lambda: server.tool_chroma_compare(*three, **bars, **kw),
        "onset_compare": lambda: server.tool_onset_compare(*three, **bars, **kw),
        "richness_compare": lambda: server.tool_richness_compare(*three, **bars, **kw),
        "loudness_compare": lambda: server.tool_loudness_compare(
            [{"name": "x", "ours": f["rend"], "original": [f["orig"]]}], f["meta"], **bars, **kw),
        "lead_check": lambda: server.tool_lead_check(f["orig"], f["notes"], source="stem", pyin=False,
                                                     render_meta=f["meta"], **bars, **kw),
        "vocal_agreement": lambda: server.tool_vocal_agreement(f["csv"], f["notes"], key="none", render_meta=f["meta"],
                                                               **bars, **kw),
    }[tool]()
    return res["summary"], res["summary_text"], res["out_path"]


TOOLS = ("excerpt_ab", "chroma_compare", "onset_compare", "richness_compare", "loudness_compare", "lead_check",
         "vocal_agreement")
REPAIRED = {"count": 3, "share": 0.06, "beats": [{"measure": m, "beat": 2, "was_sec": 0.0, "orig_sec": 0.0} for m in (5, 6, 11)]}
DOUBTFUL = dict(confidence={"level": "낮음", "text": "경로 비용이 높다", "warnings": []}, repeat_ambiguous=True,
                alternatives=[{"offset_sec": 13.0, "score": 0.9, "score_ratio": 0.99, "shift_sec": 12.0},
                              {"offset_sec": 30.0, "score": 0.8, "score_ratio": 0.88, "shift_sec": 29.0}],
                beat_repairs=REPAIRED)


@pytest.mark.parametrize("tool", TOOLS)
def test_every_reader_of_an_alignment_passes_its_doubts_on(tmp_path, tune, tool):
    s, text, path = _run(tool, tune, _table(tmp_path, tune, **DOUBTFUL), tmp_path / "out", 5, 8)
    al = s["alignment"]
    assert (al["confidence"], al["repeat_ambiguous"]) == ("낮음", True), al
    assert al["repaired_beats"] == {"count": 3, "in_range": 2, "measures": "5-6"}, al
    low, repeat, beats = al["warnings"]
    assert "신뢰도가 낮음" in low and "경로 비용이 높다" in low
    assert "반복 구간" in repeat and "+12.0초" in repeat and "29" not in repeat  # 거의 같은 점수인 자리만
    assert beats.startswith("5-6마디의 박 2개") and "전체에서 3개" in beats
    assert all(f"경고: {w}" in text for w in al["warnings"]), text
    if "warnings" in s:
        assert set(al["warnings"]) <= set(s["warnings"]), s["warnings"]
    if tool != "excerpt_ab":  # 파일에도 남는다
        assert json.loads(Path(path).read_text(encoding="utf-8"))["alignment"] == al


@pytest.mark.parametrize("tool", TOOLS)
def test_a_sound_alignment_is_passed_on_quietly(tmp_path, tune, tool):
    s, text, _ = _run(tool, tune, _table(tmp_path, tune), tmp_path / "out", 5, 8)
    assert s["alignment"]["confidence"] == "높음" and s["alignment"]["warnings"] == [], s["alignment"]
    assert "경고" not in text or tool == "lead_check", text


def test_doubts_name_only_the_bars_in_use(tmp_path, tune):
    """고친 박·구간·건너뜀 후보는 쓰는 마디에 걸릴 때만 말로 적고, 전체 수는 언제나 싣는다."""
    seg = [{"render_from_sec": a, "render_to_sec": b, "offset_sec": 1.0, "tempo_ratio": 1.0, "confidence": c,
            "confidence_notes": n} for a, b, c, n in ((0.0, 8.0, "높음", []), (8.0, 16.0, "보통", ["다른 위치 점수가 거의 같음"]))]
    al = json.loads(Path(_table(tmp_path, tune, mapping_used="segments", segments=seg, beat_repairs=REPAIRED, repeat_ambiguous=True,
                                ratio_at_bound=True, segment_candidates=[
                                    {"render_from_sec": 18.0, "render_to_sec": 20.0, "shift_sec": -4.0}])).read_text(encoding="utf-8"))
    said = {name: " / ".join(align.align_doubts(al, bars)["warnings"]) for name, bars in (
        ("first", [1, 2]), ("second", [4, 5]), ("outside", [9, 10]), ("last", [11, 12]))}
    assert said["first"] == ""
    assert "segments[1](8.0~16.0초)" in said["second"] and "점수가 거의 같음" in said["second"] and "5마디의 박 1개" in said["second"]
    assert "반복 구간" not in said["second"] and "반복 구간" in said["outside"] and "범위의 끝" in said["outside"]
    assert "18.0~20.0초" in said["outside"] and "-4.0초" in said["outside"] and "박" not in said["outside"]
    assert "11마디의 박 1개" in said["last"] and "18.0~20.0초" not in said["last"]
    assert align.align_doubts(al, [1, 2])["repaired_beats"]["count"] == 3


def test_bars_outside_the_searched_part_are_said(tmp_path, tune):
    more = dict(inputs={"search_sec": [0, 15]}, params={"search_sec": [0.0, 15.0]})
    al = json.loads(Path(_table(tmp_path, tune, **more)).read_text(encoding="utf-8"))
    assert align.align_doubts(al, [1, 7])["warnings"] == []
    w, = align.align_doubts(al, [7, 8])["warnings"]
    assert "13.0~17.0초" in w and "0.0~15.0초" in w


@pytest.mark.parametrize("change", [{"confidence": None}, {"confidence": "?"}, {"beat_repairs": None, "alternatives": None},
                                    {"segments": {}, "mapping_used": "segments"}, {"params": [], "mapping_decision": 3}])
def test_a_table_that_says_nothing_about_itself_is_not_doubted(tmp_path, tune, change):
    al = json.loads(Path(_table(tmp_path, tune, **change)).read_text(encoding="utf-8"))
    assert align.align_doubts(al)["warnings"] == [] and align.align_doubts({"measures": []})["warnings"] == []


def test_an_excerpt_of_only_the_render_does_not_warn_about_the_original(tmp_path, tune):
    res = server.tool_excerpt_ab(tune["rend"], tune["orig"], [[5, 6]], align_json=_table(tmp_path, tune, **DOUBTFUL),
                                 out_dir=str(tmp_path / "out"), write_b=False)
    assert res["summary"]["warnings"] == [] and "경고" not in res["summary_text"]


@pytest.mark.parametrize("case", ["repeat", "another_song"])
def test_an_excerpt_from_an_alignment_that_is_not_sure_says_so(tmp_path, case):
    """align 이 스스로 의심한 결과로 자르면 그 의심이 발췌의 결과에 있다(처음부터 끝까지)."""
    d = tmp_path / "in"
    rend = synth.write_wav(d / "r.wav", synth.song(CH12[:8], 120, tail=1.0))
    meta = synth.write_json(d / "r.json", synth.meta_for(120, 8, wav="r.wav"))
    if case == "repeat":
        y = synth.song(CH12[:8] + CH12[8:10] + CH12[:8], 120, lead=1.0)
    else:
        rng = np.random.default_rng(1)
        names = list(synth.NOTE)
        y = np.concatenate([synth.chord_beats([names[i] for i in rng.integers(0, len(names), 3)], 1, 0.37) for _ in range(80)])
    orig = synth.write_wav(d / "o.wav", y)
    al = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"))
    s = server.tool_excerpt_ab(str(rend), str(orig), [2, 3], align_json=al["out_path"], out_dir=str(tmp_path / "ab"))["summary"]
    assert s["alignment"]["confidence"] == al["summary"]["confidence"]
    if case == "repeat":
        assert al["summary"]["repeat_ambiguous"] and any("반복 구간" in w for w in s["warnings"]), s["warnings"]
    else:
        assert al["summary"]["confidence"] == "낮음" and any("신뢰도가 낮음" in w for w in s["warnings"]), s["warnings"]


# ---------------------------------------------------------------- auto 는 믿지 못할 경로를 쓰지 않는다

def _align(d: Path, rend, orig, out, bars=12, **kw):
    meta = d / "r.json"
    if not meta.exists():
        synth.write_json(meta, synth.meta_for(120, bars, wav="r.wav"))
    return server.tool_align(str(rend), str(meta), str(orig), out_dir=str(out), **kw)


def _starts(s) -> np.ndarray:
    return np.array([m["orig_start_sec"] for m in s["measures"]])


@pytest.fixture
def lost_bar(tmp_path):
    """템포가 일정한 녹음인데 6마디가 짧은 쉼으로 줄었다: 경로가 박을 몰아 놓아 신뢰도가 낮음이 된다."""
    d = tmp_path / "in"
    rend = synth.write_wav(d / "r.wav", synth.song(CH12, 120, tail=1.0))
    bars = _bars(CH12, 0.5)
    bars[5] = synth.silence(0.4)
    return d, rend, synth.write_wav(d / "o.wav", np.concatenate([synth.silence(1.0)] + bars + [synth.silence(1.0)]))


def test_auto_uses_the_line_when_its_path_is_not_to_be_trusted(tmp_path, lost_bar):
    d, rend, orig = lost_bar
    got = {m: _align(d, rend, orig, tmp_path / "out", mapping=m, name=m) for m in ("auto", "path", "linear")}
    auto, path, line = (got[m]["summary"] for m in ("auto", "path", "linear"))
    assert path["confidence"] == "낮음" and path["beat_repairs"]["count"] > 0  # 이 시험의 전제
    assert path["mapping_used"] == "path" and path["mapping_reason"] == "mapping='path' 지정"
    assert auto["mapping_requested"] == "auto" and auto["mapping_used"] == "linear" and auto["confidence"] == "낮음"
    assert _doc(got["auto"])["measures"] == _doc(got["linear"])["measures"] and line["mapping_used"] == "linear"
    assert np.abs(_starts(auto) - _starts(path)).max() > 0.2
    # 까닭은 결과 어디서나 보인다: 요약, 경고, 요약문, 파일
    dec = _doc(got["auto"])["mapping_decision"]
    assert "신뢰도가 낮음이라 직선" in auto["mapping_reason"] and auto["mapping_reason"] in got["auto"]["summary_text"]
    assert any("경로 대신 전역 직선" in w for w in auto["warnings"]), auto["warnings"]
    assert dec["mapping_used"] == "linear" and dec["path_refused"]["repaired_beats"] == path["beat_repairs"]["count"]
    assert auto["beat_repairs"]["count"] == 0 and _doc(got["path"])["mapping_decision"]["path_refused"] is None
    ex = server.tool_excerpt_ab(str(rend), str(orig), [[2, 3]], align_json=got["auto"]["out_path"], out_dir=str(tmp_path / "ab"))
    assert ex["summary"]["alignment"]["mapping_reason"] == auto["mapping_reason"]
    assert any("경로 대신 전역 직선" in w for w in ex["summary"]["warnings"])


def test_auto_keeps_a_path_it_can_trust(tmp_path):
    """원곡 템포가 실제로 바뀌고 신뢰도가 낮음이 아니면 전처럼 경로다."""
    d = tmp_path / "in"
    rend = synth.write_wav(d / "r.wav", synth.song(CH12[:8], 120, tail=1.0))
    orig = synth.write_wav(d / "o.wav", np.concatenate([synth.silence(1.0)] + _bars(CH12[:4], 60 / 104)
                                                       + _bars(CH12[4:8], 60 / 136) + [synth.silence(1.0)]))
    res = _align(d, rend, orig, tmp_path / "out", bars=8)
    s = res["summary"]
    assert s["confidence"] != "낮음" and s["mapping_used"] == "path" and "신뢰도" not in s["mapping_reason"], s["mapping_reason"]


def test_music_outside_the_segments_follows_the_same_rule(tmp_path, lost_bar):
    d, rend, orig = lost_bar
    segs = [{"render_from_sec": 0.0, "render_to_sec": 4.0}]
    auto, path = (_align(d, rend, orig, tmp_path / "out", mapping=m, segments=segs, name=m)["summary"] for m in ("auto", "path"))
    assert path["confidence"] == auto["confidence"] == "낮음" and auto["mapping_used"] == path["mapping_used"] == "segments"
    line = auto["offset_sec"] + auto["tempo_ratio"] * 2.0 * np.arange(2, 12)
    assert np.abs(_starts(auto)[2:] - line).max() < 2e-3 < np.abs(_starts(path)[2:] - line).max()
    assert "신뢰도가 낮음이라" in auto["mapping_reason"] and "신뢰도" not in path["mapping_reason"]


# ---------------------------------------------------------------- 이웃과 동떨어진 구간

A4, X2, B4, C4 = CH12[:4], CH12[4:6], CH12[6:10], [CH12[10], CH12[11], CH12[9], CH12[2]]


def _blend(chords, other: float) -> list[np.ndarray]:
    """화음에 다른 화음을 other 만큼 섞는다: 같은 대목이지만 악보와 덜 닮은 연주."""
    return [a + other * b for a, b in zip(_bars(chords, 0.5), _bars([["A1", "D4", "G2"]] * len(chords), 0.5))]


def _pieces(tmp_path, record: list[np.ndarray], sizes, score) -> tuple[dict, dict]:
    d = tmp_path / "in"
    rend = synth.write_wav(d / "r.wav", synth.song(score, 120, tail=1.0))
    orig = synth.write_wav(d / "o.wav", np.concatenate([synth.silence(1.0)] + record + [synth.silence(1.0)]))
    edge = np.cumsum([0, *sizes]) * 2.0
    segs = [{"render_from_sec": float(a), "render_to_sec": float(b)} for a, b in zip(edge, edge[1:])]
    s = _align(d, rend, orig, tmp_path / "out", bars=len(score), segments=segs)["summary"]
    return s, s["segments"]


@pytest.mark.parametrize("other, moved", [(0.25, True), (1.0, False)])
def test_a_short_piece_is_not_believed_far_from_its_neighbours(tmp_path, other, moved):
    """가운데 두 마디는 그 자리의 연주보다 한참 뒤의 되풀이와 조금 더 닮았다. 앞뒤 구간은 꼭 두 마디를 비워 둔다."""
    s, (a, x, b) = _pieces(tmp_path, _bars(A4, 0.5) + _blend(X2, other) + _bars(B4 + C4 + X2, 0.5), (4, 2, 4), A4 + X2 + B4)
    assert abs(a["orig_from_sec"] - 1.0) < 0.05 and abs(b["orig_from_sec"] - 13.0) < 0.05, (a, b)
    assert abs(x["orig_from_sec"] - 9.0) < 0.1 or x["confidence"] == "낮음", x  # 먼 자리를 보통이나 높음으로 말하지 않는다
    named = [w for w in s["warnings"] if w.startswith("segments[1](8.0~12.0초)")]
    assert len(named) == 1 and "앞뒤" in named[0], s["warnings"]
    assert x["neighbour_orig_from_sec"] == pytest.approx(9.0, abs=0.1)
    if moved:  # 점수가 비슷하면 이웃이 비워 둔 자리에 놓고, 혼자 찾은 자리를 적어 둔다
        assert x["placed_by"] == "neighbours" and x["orig_from_sec"] == pytest.approx(9.0, abs=0.1), x
        assert x["own_orig_from_sec"] == pytest.approx(29.0, abs=0.1) and x["confidence"] != "높음", x
        assert np.abs(_starts(s) - (1.0 + 2.0 * np.arange(10))).max() < 0.1
    else:      # 점수가 갈리면 옮기지 않되 믿지 않는다
        assert x["placed_by"] == "own" and x["orig_from_sec"] == pytest.approx(29.0, abs=0.1), x
        assert x["confidence"] == "낮음" and s["confidence"] == "낮음", x


def test_a_repeated_piece_between_real_cuts_is_doubted_but_not_moved(tmp_path):
    """앞뒤를 정말 잘라 낸 편곡: 이웃 사이가 구간보다 넓어 빈자리가 어디인지 모른다. 같은 대목이 둘이면 낮음으로 두고 옮기지 않는다."""
    s, (a, x, b) = _pieces(tmp_path, _bars(A4 + C4[:2] + X2 + C4[2:] + B4 + C4[:1] + X2, 0.5), (4, 2, 4), A4 + X2 + B4)
    assert abs(a["orig_from_sec"] - 1.0) < 0.05 and abs(b["orig_from_sec"] - 21.0) < 0.05, (a, b)
    assert x["placed_by"] == "own" and min(abs(x["orig_from_sec"] - v) for v in (13.0, 31.0)) < 0.05, x
    assert x["confidence"] == "낮음" and any("이어지지 않고" in n for n in x["confidence_notes"]), x


def test_pieces_that_decide_their_own_place_keep_it(tmp_path):
    """옮긴 편곡: 자리는 그대로 두고, 원곡 순서와 어긋나는 짧은 쪽만 낮춘다."""
    s, (b, a) = _pieces(tmp_path, _bars(A4 + X2 + B4 + C4, 0.5), (4, 6), B4 + A4 + X2)
    assert abs(b["orig_from_sec"] - 13.0) < 0.05 and abs(a["orig_from_sec"] - 1.0) < 0.05, (a, b)
    assert a["placed_by"] == b["placed_by"] == "own" and a["confidence"] == "높음" and a["confidence_notes"] == [], a
    assert b["confidence"] != "높음" and any("원곡 순서" in n for n in b["confidence_notes"]), b


def test_music_between_segments_is_a_neighbour_but_not_a_segment():
    """구간들이 덮지 않은 렌더는 견줄 이웃일 뿐이다: 그 자리를 고치려다 다른 구간을 건드리지 않는다."""
    from types import SimpleNamespace

    t = np.arange(0, 60, 0.05)
    c = SimpleNamespace(unit=np.abs(np.random.default_rng(0).normal(size=(12, t.size))), times=t)
    c.unit /= np.linalg.norm(c.unit, axis=0)

    def fit(t0, t1, a):
        return {"_a": a, "_b": 1.0, "_s": 0.9, "_t0": t0, "_t1": t1, "_unsure": False, "ratio_fixed": False, "placed_by": "own",
                "confidence": "높음", "confidence_notes": []}
    for line_at in (5.0, 1.0):  # 직선이 구간들과 다른 자리 / 같은 자리
        fits = [fit(0.0, 10.0, 1.0), fit(20.0, 40.0, 1.0)]
        want = [dict(f, confidence_notes=[]) for f in fits]
        align.settle_segments(c, c, fits, 0.9, 1.1, (line_at, 1.0, 0.0, 40.0), True)
        assert [(f["_a"], f["confidence"], f["placed_by"]) for f in fits] == [(f["_a"], f["confidence"], f["placed_by"]) for f in want]


def test_the_longest_set_in_order_is_kept():
    """이웃 견주기의 기준: 렌더 차례대로 원곡도 앞으로 가는, 가장 무거운 묶음."""
    assert align.in_order([(0, 10, 10), (50, 55, 5), (10, 30, 20)]) == [0, 2]
    assert align.in_order([(50, 90, 40), (0, 10, 10), (90, 95, 5)]) == [0, 2]
    assert align.in_order([(0, 10, 10), (9.5, 20, 10)]) == [0, 1]  # 1초 안의 겹침은 자리의 오차다
    assert align.in_order([(5, 6, 1)]) == [0]
