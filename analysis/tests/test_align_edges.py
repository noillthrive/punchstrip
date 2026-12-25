"""정렬을 쓰는 도구들이 가장자리에서 틀리지 않는가: 예전 파일의 구간 경계, 마디 안에서 바뀌는 템포, 마디 안에서 원곡이
끊기는 구간별 정렬, 소리 없는 발췌, 구간 첫 음을 일찍 부른 노래.

틀린 시각이 그럴듯해 보이는 것이 가장 나쁘다: 맞는 값이거나, 경고가 있어야 한다.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

import synth
from mabiear import align, server
from mabiear.chroma import load_align
from mabiear.scorenotes import meta_align_map


def _doc(res) -> dict:
    return json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 예전 판이 쓴 파일: 구간 경계의 마디

def _r(x):
    return round(float(x), 3)


def _old_table(d: Path, bpm, n, segs, base, digits=3, path=True, beats=4, name="old.json", at=None):
    """앞 판의 규칙 그대로 쓴 정렬표. segs = [(처음 박, 끝 박, 원곡 절편, 비율)](박은 0부터), base(t) = 구간 밖의 지도.
    at(박 번호) = 렌더 시각(템포가 바뀌는 렌더; 없으면 bpm 하나).

    앞 판은 구간 경계를 반올림해 적고(사람이 옮겨 적은 0.1초 단위도 그대로), 반올림하지 않은 마디·박 시각이 [시작, 끝) 안에 드는지를
    보았다. 그래서 경계에 놓인 마디의 시작이나 끝이 경계 너머의 시각을 받곤 했다. 반환 (파일, 줄마다 맞는 시각, 줄마다 적힌 시각).
    """
    at = at or (lambda q: q * 60.0 / bpm)
    cut = [(round(at(i), digits), round(at(j), digits), o, k) for i, j, o, k in segs]

    def old(t):
        return next((o + k * t for a, b, o, k in cut if a <= t < b), base(t))

    def right(q, end=False):  # q = 박 번호. 마디 끝은 바로 앞 박의 지도로
        return next((o + k * at(q) for i, j, o, k in segs if (i < q <= j if end else i <= q < j)), base(at(q)))

    ms, true, got = [], [], []
    for m in range(n):
        t = [at(4 * m + k * 4 / beats) for k in range(beats)]
        e = at(4 * m + 4)
        ms.append({"measure": m + 1, "render_start_sec": _r(t[0]), "render_end_sec": _r(e), "orig_start_sec": _r(old(t[0])),
                   "orig_end_sec": _r(old(e - 1e-6)), "beats_render": [_r(x) for x in t], "beats_orig": [_r(old(x)) for x in t]})
        true += [right(4 * m), *(right(4 * m + k * 4 // beats) for k in range(beats)), right(4 * m + 4, True)]
        got += [old(t[0]), *map(old, t), old(e - 1e-6)]
    pts = np.unique([*np.arange(0.0, at(4 * n), 0.07), *(x for a, b, _, _ in cut for x in (a, b))])
    doc = {"schema": "mabiear.align/1", "offset_sec": 1.0, "tempo_ratio": 1.0, "mapping_used": "segments", "measures": ms,
           "segments": [{"render_from_sec": a, "render_to_sec": b, "offset_sec": o, "tempo_ratio": k, "confidence": "높음"}
                        for a, b, o, k in cut],
           "confidence": {"level": "높음", "warnings": []}, "path": [[_r(x), _r(old(x))] for x in pts] if path else []}
    return synth.write_json(d / name, doc), np.array(true), np.array(got)


def _rows(al):
    return np.array([x for m in al["measures"] for x in (m["orig_start_sec"], *m["beats_orig"], m["orig_end_sec"])])


line = lambda t: 1.0 + t  # noqa: E731
bent = lambda t: 1.0 + t + 0.3 * np.sin(t / 3)  # noqa: E731  구간 밖이 경로인 정렬


@pytest.mark.parametrize("base", [line, bent], ids=["line", "bent"])
@pytest.mark.parametrize("where, bar", [("after", 5), ("before", 4)])
def test_old_file_bar_beside_a_segment_keeps_the_global_map(tmp_path, base, where, bar):
    """구간이 끝난 뒤의 첫 마디가 앞 구간의 시각(약 11초 이름)을, 구간 바로 앞 마디의 끝이 뒤 구간의 시각을 받았다."""
    # 90BPM의 마디 선 10.6667초는 10.667로 적힌다(올림: 뒤 마디의 시작이 구간 안). 95BPM의 10.1053초는 10.105(내림: 앞 마디의 끝이 구간 안)
    bpm, segs = (90, [(0, 16, -9.67, 1.0)]) if where == "after" else (95, [(16, 48, 12.0, 1.0)])
    f, true, got = _old_table(tmp_path, bpm, 12, segs, base)
    assert np.abs(got - true).max() > 9  # 전제: 적힌 표는 틀렸다
    al = load_align(f)
    assert np.abs(_rows(al) - true).max() < 0.02
    assert {x["measure"] for x in al["beat_repairs"]["beats"]} == {bar} and al["confidence"]["level"] == "높음"
    # 어느 구간을 쓰든 그 마디를 고쳤다는 말이 함께 간다
    named = align.align_doubts(al, [bar])
    assert named["repaired_beats"]["in_range"] > 0 and any("예전 판" in w for w in named["warnings"]), named
    # 음 단위 도구: 마디 첫 음도 제자리
    meta = synth.write_json(tmp_path / "r.json", synth.meta_for(bpm, 12))
    tm = meta_align_map(meta, f)
    want = base(4 * 4 * 60 / bpm) if where == "after" else 12.0 + 4 * 4 * 60 / bpm
    assert float(tm.sec(4 * 384)) == pytest.approx(want, abs=0.02)
    assert tm.span(4 * 384 - 96, 96)[1] == pytest.approx(-9.67 + 4 * 4 * 60 / bpm if where == "after" else base(4 * 4 * 60 / bpm), abs=0.02)


@pytest.mark.parametrize("path", [True, False])
@pytest.mark.parametrize("digits", [3, 1])
def test_old_file_no_row_is_far_off_without_a_word(tmp_path, digits, path):
    """구간을 어떻게 놓았든, 어떻게 반올림했든, 구간 밖이 직선이든 경로든: 맞는 시각이거나, 그 마디를 대며 신뢰도를 낮춘다."""
    rng = np.random.default_rng(11)
    wrong = 0
    for n in range(120):
        bpm = float(rng.uniform(66, 170))
        unit = 4 if n % 3 else 1  # 마디 선에서, 때로는 박 선에서 끊는다
        marks = np.sort(rng.choice(np.arange(8 // unit, 64 // unit), 4, replace=False)) * unit
        spans = [(marks[0], marks[1]), (marks[2], marks[3])] if n % 2 else [(0, marks[1]), (marks[1], marks[2])]
        spans = [(int(i), int(j)) for i, j in spans if (j - i) * 60 / bpm >= 2.0]
        segs = [(i, j, float(rng.uniform(-20, 40)), float(rng.uniform(0.97, 1.03))) for i, j in spans]
        f, true, got = _old_table(tmp_path, bpm, 16, segs, line if n % 5 < 2 else bent, digits, path, beats=4 if n % 7 else 1)
        al = load_align(f)
        off = np.abs(_rows(al) - true)
        wrong += int((np.abs(got - true) > 0.1).any())
        per = off.size // 16
        far = {i // per + 1 for i in np.nonzero(off > 0.05)[0].tolist()}
        if far:
            said = " ".join(al["confidence"]["warnings"])
            assert al["confidence"]["level"] != "높음" and "어림" in said and off.max() < 1.0, (segs, off.max(), said)
            assert not path, (n, segs, off.max())  # 경로가 적혀 있으면 되찾는다
            named = {x["measure"] for x in al["beat_repairs"]["beats"]}
            assert far <= named, (far, named)
    assert wrong > 40  # 전제: 앞 판의 표는 자주 틀렸다


def test_old_file_that_was_right_is_left_alone(tmp_path):
    """경계가 딱 떨어지면(120BPM) 앞 판의 표도 맞다: 값도 신뢰도도 그대로이고 고쳤다고 하지 않는다."""
    f, true, got = _old_table(tmp_path, 120, 12, [(0, 16, -9.0, 1.0), (32, 40, 30.0, 1.0)], bent)
    al = load_align(f)
    assert np.abs(got - true).max() < 1e-3 and np.abs(_rows(al) - true).max() < 1e-3
    assert al["beat_repairs"]["count"] == 0 and al["confidence"] == {"level": "높음", "warnings": []}


def _join(bpm, n, change, side, shape):
    """8마디 렌더에서 16박(5마디 처음)이 구간과 전역 지도의 경계이고, 전역 지도는 거기서 구간의 직선(1 + t)에 이어진다.

    side "after" = 경계 뒤가 전역. change = (몇째 박에서, 새 bpm) 또는 None: 렌더의 템포가 바뀌는 곳. shape = 전역 지도의 모양.
    반환 (구간들, 전역 지도, at)."""
    q0, bpm2 = change or (0, bpm)
    at = lambda q: min(q, q0) * 60.0 / bpm + max(q - q0, 0) * 60.0 / bpm2  # noqa: E731
    t0 = at(16)
    beat = at(17) - t0 if side == "after" else t0 - at(15)
    f = {"fast": lambda u: 0.13 * u, "slow": lambda u: -0.09 * u, "curve": lambda u: 0.3 * np.sin(u / 3),
         "arch": lambda u: 0.05 * u - 0.012 * u * abs(u), "late": lambda u: 0.13 * np.sign(u) * max(abs(u) - beat, 0.0)}[shape]
    return [(0, 16, 1.0, 1.0) if side == "after" else (16, 4 * n + 1, 1.0, 1.0)], lambda t: 1.0 + t + f(t - t0), at


JOIN_TEMPOS = [(60, None), (90, None), (120, None),
               *((a, (q, b)) for a, b in ((60, 120), (120, 60), (90, 133)) for q in (12, 14, 16, 18, 20))]


@pytest.mark.parametrize("side", ["after", "before"])
@pytest.mark.parametrize("bpm, change", JOIN_TEMPOS)
def test_old_file_keeps_a_time_its_own_side_confirms(tmp_path, bpm, change, side):
    """구간과 전역 지도가 그대로 이어지면 경계의 시각은 두 지도 모두의 시각이다: 옮기지도, 고쳤다거나 어림했다고 하지도 않는다."""
    for shape in ("fast", "slow", "curve", "arch", "late"):
        segs, base, at = _join(bpm, 8, change, side, shape)
        for path, beats in ((False, 4), (True, 4), *([(False, 1)] if shape in ("fast", "slow") else [])):  # 1 = 마디 시각만 적힌 표
            f, true, got = _old_table(tmp_path, bpm, 8, segs, base, path=path, beats=beats, at=at)
            assert np.abs(got - true).max() < 1e-3  # 전제: 적힌 표는 맞다
            al = load_align(f)
            assert np.abs(_rows(al) - true).max() < 1e-3, (shape, path, beats)
            assert al["beat_repairs"]["count"] == 0 and al["confidence"] == {"level": "높음", "warnings": []}, (shape, path, beats)


@pytest.mark.parametrize("side", ["after", "before"])
@pytest.mark.parametrize("bpm, change", JOIN_TEMPOS)
def test_old_file_repairs_a_time_its_own_side_contradicts(tmp_path, bpm, change, side):
    """같은 표에서 전역 지도가 구간과 떨어져 있으면 경계의 시각은 구간의 것일 뿐이다: 제 쪽으로 돌리고 그 마디를 댄다."""
    for shape in ("fast", "slow", "curve", "arch", "late"):
        segs, joined, at = _join(bpm, 8, change, side, shape)
        i, j, o, k = segs[0]
        for jump in (10.0, -10.0, 0.4, -0.4):
            f, true, _ = _old_table(tmp_path, bpm, 8, segs, lambda t: joined(t) + jump, path=False, at=at)
            doc = json.loads(f.read_text(encoding="utf-8"))
            m = doc["measures"][4 if side == "after" else 3]  # 전역 쪽에서 경계에 닿은 마디가 구간의 시각을 받았다
            if side == "after":
                m["orig_start_sec"] = m["beats_orig"][0] = _r(o + k * at(16))
            else:
                m["orig_end_sec"] = _r(o + k * at(16))
            al = load_align(synth.write_json(f, doc))
            assert np.abs(_rows(al) - true).max() < 0.14, (shape, jump)  # 가장 가까운 박에서 전역 비율로 늘린 만큼
            assert [x["measure"] in (4, 5) for x in al["beat_repairs"]["beats"]] == [True], (shape, jump)  # 경계는 두 마디가 함께 가진 시각
            assert any("예전 판" in w for w in al["confidence"]["warnings"]), (shape, jump)


def test_old_file_music_beyond_a_segment_confirms_nothing(tmp_path):
    """두 구간 사이의 전역 토막이 한 박뿐이라 제 쪽에 견줄 시각이 없다. 구간 너머의 전역 시각들이 마침 구간의 직선 위에 있어도 그
    토막의 자리를 말해 주지 않는다(여기서는 5초 다르다): 맞다고 하지 않고 어림이라고 말한다."""
    base = lambda t: 1.0 + t + (5.0 if 8 <= t < 8.5 else 0.3 if t > 20 else 0.0)  # noqa: E731
    f, _, _ = _old_table(tmp_path, 120, 12, [(4, 16, 1.0, 1.0), (17, 32, 40.0, 1.0)], base, path=False)
    doc = json.loads(f.read_text(encoding="utf-8"))
    doc["measures"][4]["orig_start_sec"] = doc["measures"][4]["beats_orig"][0] = 9.0  # 앞 구간의 시각
    al = load_align(synth.write_json(f, doc))
    assert al["confidence"]["level"] == "보통" and any("5마디" in w and "어림" in w for w in al["confidence"]["warnings"]), al["confidence"]


# ---------------------------------------------------------------- 마디 안에서 바뀌는 템포

def _tempo_meta(bars, sig="4/4", beats=True, tempo_map=True):
    """bars = 마디마다 [(틱 수, bpm), ...]. 렌더 메타와 {틱: 렌더 초}(틱마다)."""
    ms, tm, sec, tick, clock = [], [], 0.0, 0, {0: 0.0}
    unit = 96 * 4 // int(sig.split("/")[1])
    for n, parts in enumerate(bars, start=1):
        t0 = tick
        for ticks, bpm in parts:
            if not tm or tm[-1]["bpm"] != bpm:
                tm.append({"tick": tick, "bpm": bpm})
            for _ in range(ticks):
                tick, sec = tick + 1, sec + 60.0 / bpm / 96
                clock[tick] = sec
        ms.append({"measure": n, "tick": t0, "sig": sig, "start_sec": clock[t0], "end_sec": clock[tick],
                   "beats": [round(clock[t], 6) for t in range(t0, tick, unit)] if beats else None})
    return {**synth.meta_for(120, 1), "measures": ms, "tempo_map": tm if tempo_map else []}, clock


EVEN, SWAY = [(384, 120)], [(192, 80), (192, 240)]          # 둘 다 2초: 마디 선에서는 차이가 없다
OFFBEAT = [(48, 60), (48, 240), (240, 120), (48, 80), (0, 120)]  # 박 한가운데(8분음표)에서 바뀐다


def _excerpt(tmp_path, meta, measures, **grid):
    secs = meta["measures"][-1]["end_sec"] + 3
    w = str(synth.write_wav(tmp_path / "in" / "r.wav", synth.song([["C4", "E4"], ["A3", "F3"], ["G4", "D4"]] * int(secs / 6 + 1), 120)))
    rm = str(synth.write_json(tmp_path / "in" / "r.json", meta))
    return server.tool_excerpt_ab(w, w, measures, grid={"bpm": 120, "measure1_sec": 0.0, **grid}, render_meta=rm,
                                  out_dir=str(tmp_path / "out"), overwrite=True)["summary"]


@pytest.mark.parametrize("beats, tempo_map", [(True, True), (True, False), (False, True)])
def test_excerpt_says_when_the_tempo_sways_inside_a_bar(tmp_path, beats, tempo_map):
    """마디 길이는 같고 안에서만 느렸다 빨라진다: 3박에서 A와 B가 한 박(0.5초) 벌어진다. 마디 선만 보면 0이다."""
    meta, _ = _tempo_meta([EVEN] * 5 + [SWAY] + [EVEN] * 4, beats=beats, tempo_map=tempo_map)
    s = _excerpt(tmp_path, meta, [[2, 3], [6, 6], [5, 8]])
    assert [round(w["max_drift_sec"], 3) for w in s["windows"]] == [0.0, -0.5, -0.5]
    for name in ("6~6마디", "5~8마디"):
        said = [w for w in s["warnings"] if w.startswith(name)]
        assert any("벌어진다" in w and "1.0박" in w for w in said) and any("템포가 바뀌는데" in w and "0.50초" in w for w in said), said
    assert not [w for w in s["warnings"] if w.startswith("2~3마디")], s["warnings"]


DIRECTION = ("느려", "빨라", "늦어", "일러")  # 어느 쪽이 빠르다는 말


@pytest.mark.parametrize("bar, sig, peak, end", [
    ([(192, 80), (384, 240)], "12/8", "-0.50초(1.0박)", "+0.50초"), ([(204, 80), (372, 240)], "12/8", "-0.53초(1.1박)", "+0.44초"),
    ([(216, 80), (360, 240)], "12/8", "-0.56초(1.1박)", "+0.3"),
    ([(240, 200), (144, 60)], "4/4", "+0.50초(1.0박)", "-0.25초"),   # 빨랐다가 느려진다
    ([(96, 40), (288, 450)], "4/4", "-1.00초(2.0박)", "+0.10초"),   # 끝의 차이는 가장 벌어진 곳보다 훨씬 작다
])
def test_a_drift_that_turns_round_names_no_faster_side(tmp_path, bar, sig, peak, end):
    """마디 안에서 원곡이 이르다가 끝에서는 늦다(또는 거꾸로): 어느 쪽이 빠르다고 하면 틀린 쪽으로 고치게 된다. 두 값을 부호로 적는다."""
    n = sum(k for k, _ in bar)
    meta, _ = _tempo_meta([[(n, 120)]] * 2 + [bar] + [[(n, 120)]] * 2, sig=sig)
    said, = [w for w in _excerpt(tmp_path, meta, [[3, 3]])["warnings"] if "벌어진다" in w]
    assert peak in said and end in said and "뒤집힌다" in said and not any(k in said for k in (*DIRECTION, "뒤로 갈수록")), said


def test_a_drift_that_does_not_turn_round_keeps_its_direction():
    """한쪽으로만 벌어지면 어느 쪽이 빠른지 말한다. 끝이 0초이거나 반올림만큼 넘어간 것은 뒤집힌 것이 아니다."""
    from mabiear.listen import check_pace

    def said(*off):
        a = [0.5 * i for i in range(len(off))]
        return check_pace({"from": 1, "to": 2}, a, [x + 3 + d for x, d in zip(a, off)], 0.5)

    for sign, late, slow in ((1, "늦어", "느려"), (-1, "일러", "빨라")):
        for off in ((0, 0.1, 0.2, 0.3), (0, 0.4, 0.5, 0.45)):
            text = said(*(sign * x for x in off))
            assert slow in text and "뒤로 갈수록" in text and "뒤집힌다" not in text, text
        for peak, end in ((0.3, 0.0), (0.3, 0.004), (0.3, -0.004), (0.2503, -0.0004)):
            text = said(*(sign * x for x in (0, peak, 0.2, end)))
            assert late in text and "가운데" in text and "뒤집힌다" not in text, text
        assert "뒤집힌다" in said(*(sign * x for x in (0, 0.3, 0.1, -0.02)))
    assert said(0, 0.2, -0.2) is None


def test_excerpt_with_an_alignment_looks_inside_the_bar(tmp_path):
    """정렬표의 박이 마디 안에서 벌어지는 것도 같은 결함이다."""
    raw = synth.meta_for(120, 6)["measures"]
    ms = [{"measure": m["measure"], "render_start_sec": m["start_sec"], "render_end_sec": m["end_sec"], "orig_start_sec": m["start_sec"],
           "orig_end_sec": m["end_sec"], "beats_render": m["beats"], "beats_orig": list(m["beats"])} for m in raw]
    ms[2]["beats_orig"][1:] = [4.75, 5.5, 5.75]
    aj = synth.write_json(tmp_path / "in" / "al.json", {"schema": "mabiear.align/1", "offset_sec": 0.0, "tempo_ratio": 1.0, "beat_sec": 0.5,
                                                        "mapping_used": "path", "measures": ms, "beat_repairs": {"count": 0, "beats": []}})
    w = str(synth.write_wav(tmp_path / "in" / "r.wav", synth.song([["C4", "E4"]] * 7, 120)))
    s = server.tool_excerpt_ab(w, w, [[1, 2], [3, 3]], align_json=str(aj), out_dir=str(tmp_path / "out"))["summary"]
    assert [x["max_drift_sec"] for x in s["windows"]] == [0.0, 0.5]
    assert len(s["warnings"]) == 1 and s["warnings"][0].startswith("3~3마디") and "1.0박" in s["warnings"][0], s["warnings"]


def test_a_steady_render_stays_quiet_in_odd_bars(tmp_path):
    """마디 안의 점을 더해도 한 템포의 악보에는 경고가 없다(6/8, 5/8, 반올림한 박 시각)."""
    for sig, ticks in (("6/8", 288), ("5/8", 240), ("4/4", 384), ("3/4", 288)):
        meta, _ = _tempo_meta([[(ticks, 97)]] * 12, sig=sig)
        meta["measures"] = [{**m, "beats": [round(x, 3) for x in m["beats"]]} for m in meta["measures"]]
        s = _excerpt(tmp_path, meta, [[2, 3], [9, 11]], bpm=97)
        assert all(abs(w["max_drift_sec"]) < 0.002 for w in s["windows"]), (sig, s["windows"])
        assert not any("템포가 바뀌는데" in w or "벌어진다" in w for w in s["warnings"]), (sig, s["warnings"])


@pytest.mark.parametrize("table", ["beats", "no_render_beats", "bars_only"])
def test_notes_follow_a_tempo_change_inside_a_bar_or_a_beat(tmp_path, table):
    """음 단위 도구의 시간 지도: 원곡이 렌더와 똑같이 연주되면(원곡 = 렌더 + 1초) 마디 안 어느 틱이든 그 시각이다."""
    meta, clock = _tempo_meta([EVEN, SWAY, OFFBEAT, EVEN])
    ms = []
    for m in meta["measures"]:
        x = {"measure": m["measure"], "render_start_sec": _r(m["start_sec"]), "render_end_sec": _r(m["end_sec"]),
             "orig_start_sec": _r(m["start_sec"] + 1), "orig_end_sec": _r(m["end_sec"] + 1)}
        if table != "bars_only":
            x["beats_orig"] = [_r(b + 1) for b in m["beats"]]
        if table == "beats":
            x["beats_render"] = [_r(b) for b in m["beats"]]
        ms.append(x)
    aj = synth.write_json(tmp_path / "al.json", {"schema": "mabiear.align/1", "offset_sec": 1.0, "tempo_ratio": 1.0,
                                                 "mapping_used": "path", "measures": ms})
    tm = meta_align_map(synth.write_json(tmp_path / "r.json", meta), aj)
    k = np.arange(0, 4 * 384 + 1, 12)
    assert np.abs(tm.sec(k) - 1.0 - [clock[int(t)] for t in k]).max() < 3e-3


# ---------------------------------------------------------------- 마디 안에서 원곡이 끊기는 구간별 정렬

CUTS = {  # 렌더 = 원곡의 두 토막을 이은 것: [(렌더 시작, 렌더 끝, 원곡 절편)]. 3마디(4~6초) 안에서 끊긴다
    "back": [(0.0, 5.0, 12.0), (5.0, 12.0, -5.0)],            # 원곡 16~17초 다음에 0~1초
    "back_inside_a_beat": [(0.0, 5.25, 12.0), (5.25, 12.0, -5.25)],
    "forward": [(0.0, 5.0, 0.0), (5.0, 12.0, 12.0)],          # 원곡 4~5초 다음에 17~18초
    "forward_inside_a_beat": [(0.0, 4.75, 0.0), (4.75, 12.0, 12.0)],
}


@pytest.fixture(params=list(CUTS))
def spliced(tmp_path, request):
    from test_align_consumers import CH12, EXTRA, _align

    segs = CUTS[request.param]
    y = synth.song(CH12 + EXTRA[:3], 120)
    sr = synth.SR
    a = np.concatenate([y[round((s + o) * sr):round((e + o) * sr)] for s, e, o in segs])
    d = tmp_path / "in"
    meta = synth.write_json(d / "r.json", synth.meta_for(120, 6, wav="r.wav"))
    return (str(synth.write_wav(d / "r.wav", a)), str(meta), str(synth.write_wav(d / "o.wav", y)),
            str(_align(tmp_path, meta, segs)), [(s + o, e + o) for s, e, o in segs])


def _parts(where, a=4.0, b=6.0):
    """3마디가 내는 원곡 두 토막."""
    (s0, e0), (s1, _) = where
    return [[pytest.approx(s0 + a, abs=2e-3), pytest.approx(e0, abs=2e-3)],
            [pytest.approx(s1, abs=2e-3), pytest.approx(s1 + b - a - (e0 - s0 - a), abs=2e-3)]]


def test_a_bar_with_a_cut_inside_is_heard_in_its_own_pieces(tmp_path, spliced):
    """렌더가 원곡을 이어 붙인 것 그대로다: 어느 도구도 그 마디가 무음이거나 비었거나 다르다고 하지 않는다."""
    rend, meta, orig, aj, where = spliced
    kw = dict(out_dir=str(tmp_path / "out"))
    ch = _doc(server.tool_chroma_compare(rend, meta, orig, aj, **kw))
    assert ch["one_sided_silence"] == []
    assert min(m["measure_cos"] for m in ch["measures"]) > 0.97 and min(b["cos"] for m in ch["measures"] for b in m["beats"]) > 0.9
    bar = ch["measures"][2]
    assert bar["orig_parts"] == _parts(where) and bar["missing"] == bar["added"] == [], bar
    assert all("orig_parts" not in m for m in ch["measures"] if m is not bar)
    for b in bar["beats"]:
        assert sum(q - p for p, q in b.get("orig_parts", [b["orig"]])) == pytest.approx(0.5, abs=5e-3), b

    rich = _doc(server.tool_richness_compare(rend, meta, orig, aj, **kw))["measures"]
    assert all(m["silent"] is None and abs(m["render_onsets"] - m["orig_onsets"]) <= 1 for m in rich), rich
    assert max(abs(m["full_db_diff"]) for m in rich) < 1.0 and rich[2]["orig_parts"] == _parts(where)

    loud = _doc(server.tool_loudness_compare([{"name": "x", "ours": rend, "original": [orig]}], meta, aj, window_measures=1, **kw))
    assert [w["pairs"][0]["status"] for w in loud["windows"]] == ["ok"] * 6, loud["windows"]
    assert loud["windows"][2]["original_sec"] == _parts(where)
    assert sum(q - p for p, q in loud["whole_song"]["original_sec"]) == pytest.approx(12.0, abs=5e-3)

    on = _doc(server.tool_onset_compare(rend, meta, orig, aj, **kw))["measures"]
    assert min(m["f"] for m in on) > 0.7, on
    # 한 마디만 골라도(그 마디의 원곡만 읽는다) 같다
    one = _doc(server.tool_chroma_compare(rend, meta, orig, aj, from_measure=3, to_measure=3, name="one", **kw))["measures"][0]
    assert one["one_sided_silence"] is None and one["measure_cos"] > 0.97


def test_the_window_holds_every_piece_of_a_long_bar():
    """박이 적히지 않은 표: 마디의 시작(20초)과 끝(3초)만 보면 두 토막의 끝(23초)과 시작(0초)이 빠진다."""
    from mabiear.chroma import orig_window

    al = {"mapping_used": "segments", "offset_sec": 20.0, "tempo_ratio": 1.0,
          "segments": [{"render_from_sec": 0.0, "render_to_sec": 3.0, "offset_sec": 20.0, "tempo_ratio": 1.0},
                       {"render_from_sec": 3.0, "render_to_sec": 6.0, "offset_sec": -3.0, "tempo_ratio": 1.0}],
          "measures": [{"measure": 1, "render_start_sec": 0.0, "render_end_sec": 6.0, "orig_start_sec": 20.0, "orig_end_sec": 3.0}]}
    cuts = align.cut_bars(al)
    assert cuts[1].bar == [(20.0, 23.0), (0.0, 3.0)] and cuts[1].beats == [cuts[1].bar]
    assert orig_window({1: al["measures"][0]}, [{"measure": 1}], cuts, margin=0.5) == (0.0, 23.5)


# ---------------------------------------------------------------- 소리 없는 발췌

@pytest.fixture(scope="module")
def rests(tmp_path_factory):
    """12마디(120BPM, 마디마다 다른 화음). 네 가지로 쉰다: 4~9마디 전부, 6마디만, 처음부터 9마디까지, 쉬지 않음."""
    from test_excerpt_same_beat import SR, _const, _play

    d = tmp_path_factory.mktemp("rests")
    y, _ = _play(_const(range(12)))
    out = {}
    for name, (a, b) in {"long": (6, 18), "bar": (10, 12), "start": (0, 18), "none": (0, 0)}.items():
        z = y.copy()
        z[a * SR:b * SR] = 0
        out[name] = str(synth.write_wav(d / f"{name}.wav", z, SR))
    return out, str(synth.write_json(d / "r.json", synth.meta_for(120, 12)))


def _ab(tmp_path, rests, a, b, measures, way):
    files, rm = rests
    kw = {"render_meta": {"render_meta": rm}, "render_offset_sec": {"render_offset_sec": 0.0}}.get(way)
    if kw is None:
        ms = [{"measure": m["measure"], "render_start_sec": m["start_sec"], "render_end_sec": m["end_sec"], "orig_start_sec": m["start_sec"],
               "orig_end_sec": m["end_sec"]} for m in synth.meta_for(120, 12)["measures"]]
        kw = {"align_json": str(synth.write_json(tmp_path / "al.json", {"schema": "mabiear.align/1", "offset_sec": 0.0, "tempo_ratio": 1.0,
                                                                        "mapping_used": "linear", "measures": ms}))}
    else:
        kw["grid"] = {"bpm": 120, "measure1_sec": 0.0}
    return server.tool_excerpt_ab(files[a], files[b], measures, out_dir=str(tmp_path / "out"), **kw)["summary"]


@pytest.mark.parametrize("way", ["render_meta", "render_offset_sec", "align_json"])
@pytest.mark.parametrize("a, b, side", [("long", "long", "both"), ("bar", "bar", "both"), ("start", "start", "both"),
                                        ("long", "none", "A"), ("none", "long", "B"), ("bar", "none", "A"), ("none", "bar", "B")])
def test_a_silent_excerpt_is_cut_and_named(tmp_path, rests, a, b, side, way):
    """고른 마디가 쉬는 곳이어도 파일은 나오고, 무음이라고 말한다. 둘레의 소리가 맞는 것을 두고 '맞는 자리'라고 하지 않는다."""
    s = _ab(tmp_path, rests, a, b, [[2, 2], [6, 6], [11, 12]], way)
    assert len(s["files"]) == 6 and all(Path(f["path"]).is_file() for f in s["files"])
    first = side if a == "start" else None
    assert [w["silent"] for w in s["windows"]] == [first, side, None]
    said, = [w for w in s["warnings"] if "무음" in w]
    assert "6~6마디" in said and ("2~2마디" in said) is (first is not None) and "11~12" not in said, said
    if way != "align_json":
        assert s["windows"][1]["heard"]["result"] != "fits" and s["windows"][2]["heard"]["result"] == "fits", s["windows"]


@pytest.mark.parametrize("a, b", [("flip", "flip"), ("flip", "same"), ("same", "flip"), ("left", "left"), ("same", "same")])
def test_sound_that_only_cancels_when_mixed_is_no_rest(tmp_path, rests, a, b):
    """좌우의 위상이 반대인 소리는 스테레오 파일에서 들린다: 쉬는 마디라고 하지 않는다. 폰 파일에서는 정말로 지워지므로 그렇다고 한다.
    진짜로 쉬는 6마디는 어느 쪽에서도 무음이다."""
    y, _ = sf.read(rests[0]["bar"], dtype="float32")
    files = {k: str(synth.write_wav(tmp_path / f"{k}.wav", np.stack([y, y * right], axis=1), 22050)) for k, right in (("same", 1), ("flip", -1), ("left", 0))}
    kw = dict(grid={"bpm": 120, "measure1_sec": 0.0}, render_meta=rests[1], overwrite=True)
    for phone in (False, True):
        s = server.tool_excerpt_ab(files[a], files[b], [[2, 3], [6, 6]], phone=phone, out_dir=str(tmp_path / f"out{phone}"), **kw)["summary"]
        lost = "".join(side for side, k in (("A", a), ("B", b)) if phone and k == "flip")
        assert [w["silent"] for w in s["windows"]] == [{"": None, "AB": "both"}.get(lost, lost), "both"], (phone, s["windows"])
        assert any("무음이다" in w and "2~3마디" in w for w in s["warnings"]) is bool(lost), s["warnings"]
        heard = [f["peak"] for f in s["files"] if f["measures"] == [2, 3]]
        assert [p < 1e-3 for p in heard] == [side in lost for side in "AB"], heard  # 내보낸 파일에 정말 소리가 있는가


def test_sounding_excerpts_beside_a_rest_stay_quiet(tmp_path, rests):
    s = _ab(tmp_path, rests, "bar", "bar", [[4, 5], [6, 7], [7, 8]], "render_meta")
    assert s["warnings"] == [] and [w["heard"]["result"] for w in s["windows"]] == ["fits"] * 3, s["windows"]


# ---------------------------------------------------------------- 구간의 첫 음을 일찍 부른 노래: 자리마다 제 악보로

C4, D4, E4, G4 = 60, 62, 64, 67


def _sung(tmp_path, segs, score, sung, name="v"):
    """(녹음→악보 [불린 음, 맞은 음, 편곡에 없는 음], 맞지 않은 자리들). score = [(박, 박 수, 음)], sung = [(시작, 끝, 음)]초."""
    from test_align_consumers import _align

    bars, tmp_path, out = round(segs[-1][1] / 2), tmp_path / "in", tmp_path / "out"
    meta = synth.write_json(tmp_path / f"{name}_r.json", synth.meta_for(120, bars))
    aj = _align(tmp_path, meta, segs, name=f"{name}_al.json")
    notes = synth.write_json(tmp_path / f"{name}_n.json", [{"tick": round(96 * b), "len": round(96 * n), "pitch": p, "vel": 10} for b, n, p in score])
    csv = tmp_path / f"{name}.csv"
    csv.write_text("onset,offset,pitch\n" + "".join(f"{a},{b},{p}\n" for a, b, p in sung), encoding="utf-8")
    d = _doc(server.tool_vocal_agreement(str(csv), str(notes), key="none", render_meta=str(meta), align_json=str(aj), name=name,
                                         out_dir=str(out), overwrite=True))
    return [d["total"][k] for k in ("sung_notes", "covered", "sung_not_in_arrangement")], [x["pos"] for x in d["recording_not_in_score"]]


@pytest.mark.parametrize("on", [1.0, 0.97, 0.9])
def test_every_repeat_of_a_passage_is_judged_by_its_own_notes(tmp_path, on):
    """원곡 1~5초를 두 번(또는 세 번) 쓰는데 첫 음은 한 번만 맞다. 노래가 박보다 일러도 틀린 반복은 틀린 채로 남는다."""
    twice, thrice = [(0, 4, 1), (4, 8, -3)], [(0, 4, 1), (4, 8, -3), (8, 12, -7)]
    sung = [(on, 1.45, C4)]
    assert _sung(tmp_path, twice, [(0, 1, C4), (8, 1, D4)], sung) == ([2, 1, 0], ["3:1:0"])
    assert _sung(tmp_path, twice, [(0, 1, D4), (8, 1, C4)], sung) == ([2, 1, 0], ["1:1:0"])
    assert _sung(tmp_path, twice, [(0, 1, C4), (8, 1, C4)], sung) == ([2, 2, 0], [])
    assert _sung(tmp_path, thrice, [(0, 1, C4), (8, 1, D4)], sung) == ([3, 1, 0], ["3:1:0", "5:1:0"])
    if on < 1.0:  # 짧아서 대부분이 대목 앞에 있어도, 그 순간을 쓰는 다른 자리가 없으면 두 반복의 첫 음이다
        assert _sung(tmp_path, twice, [(0, 1, C4), (8, 1, D4)], [(0.88, 1.02, C4)]) == ([2, 1, 0], ["3:1:0"])


@pytest.mark.parametrize("on", [5.0, 4.97])
def test_a_repeat_that_starts_where_other_music_is_playing(tmp_path, on):
    """원곡 5초에서 시작하는 대목을 다시 쓴다. 그 순간을 이어서 지나가는 자리, 거기서 끝나는 자리, 거기서 시작하는 자리를 가른다."""
    sung = [(on, 5.45, C4)]
    # 악보 1~4마디 = 원곡 1~9초(5초를 이어서 지나감), 5~6마디 = 원곡 5~9초를 다시
    runs_on = [(0, 8, 1), (8, 12, -3)]
    assert _sung(tmp_path, runs_on, [(8, 1, C4), (16, 1, D4)], sung) == ([2, 1, 0], ["5:1:0"])
    miss, where = _sung(tmp_path, runs_on, [(8, 1, D4), (16, 1, C4)], sung)
    assert miss == [2, 1, 0] and where[0] in ("3:1:0", "2:4:90"), where
    assert _sung(tmp_path, runs_on, [(8, 1, C4), (16, 1, C4)], sung) == ([2, 2, 0], [])
    # 악보 1~2마디 = 원곡 1~5초(5초에서 끝남), 그다음 5~9초를 두 번. 끝나는 자리는 그 음을 연주하지 않는다
    ends = [(0, 4, 1), (4, 8, 13), (8, 12, -3), (12, 16, -7)]
    tail = (7, 1, E4)
    assert _sung(tmp_path, ends, [tail, (16, 1, C4), (24, 1, D4)], sung) == ([2, 1, 0], ["7:1:0"])
    assert _sung(tmp_path, ends, [tail, (16, 1, C4), (24, 1, C4)], sung) == ([2, 2, 0], [])


def test_a_short_note_before_the_line_belongs_to_the_music_before_it(tmp_path):
    """대목이 끝나기 직전에 부른 짧은 음은 그 대목의 음이다: 다음 대목이 마침 같은 음으로 시작해도 빠진 음을 가려 주지 않는다."""
    segs = [(0, 4, 1), (4, 8, 13), (8, 12, -3)]
    pickup = [(4.88, 5.01, C4)]  # 원곡 5초 앞의 16분음표
    assert _sung(tmp_path, segs, [(7, 0.75, E4), (7.75, 0.25, C4), (16, 1, G4)], pickup) == ([1, 1, 0], [])
    got, where = _sung(tmp_path, segs, [(7, 1, E4), (16, 1, C4)], pickup)
    assert got == [1, 0, 0] and where[0].startswith("2:4:"), where


def test_one_passage_leaving_does_not_excuse_another(tmp_path):
    """같은 순간을 두 자리가 쓰는데 하나는 거기서 끝난다: 끝나는 자리의 너그러움이 이어 가는 자리의 빠진 음을 숨기지 않는다."""
    segs = [(0, 4, 1), (4, 12, -3), (12, 16, 20)]  # 원곡 1~5초, 다시 1~9초, 다른 곳
    got, where = _sung(tmp_path, segs, [(7, 1, E4), (15, 2, E4)], [(4.97, 5.45, C4)])
    assert got == [1, 0, 1] and len(where) == 1 and where[0].startswith("4:4:"), (got, where)


def test_a_few_ms_between_touching_segments_lose_no_repeat(tmp_path):
    """이어진 두 구간 사이의 20ms 틈에서 시작한 음도, 그 대목을 쓰는 자리마다 한 번씩 센다."""
    joined = [(0, 4, 1), (4, 8, 1.02), (8, 12, -7), (12, 16, -6.98)]  # 원곡 1~5, 5.02~9.02초를 두 번
    score = [(8, 1, C4), (24, 1, D4)]
    assert _sung(tmp_path, joined, score, [(5.01, 5.45, C4)]) == ([2, 1, 0], ["7:1:0"])
    plain = [(0, 4, 1), (4, 8, 1.02), (8, 16, -7)]  # 두 번째는 틈 없이 지나간다
    assert _sung(tmp_path, plain, score, [(5.01, 5.45, C4)], name="plain")[0] == [2, 1, 0]
