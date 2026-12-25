"""excerpt_ab: A(렌더)와 B(원곡)는 같은 마디의 같은 박에서 시작한다. 지킬 수 없으면 알리거나 거절한다.

소리는 합성한다: 4분음표마다 딸깍 소리(마디 첫 박은 높은 소리), 마디마다 다른 화음. 그래서 잘린 파일만 듣고도 몇째 마디의 몇째 박인지 알 수 있다.
"""
from __future__ import annotations

import numpy as np
import pytest
import soundfile as sf

import synth
from mabiear import listen, server
from mabiear.io import EarError

SR = 22050
ROOTS = [0, 5, 10, 3, 8, 1, 6, 11, 4, 9, 2, 7]  # 마디마다 다른 으뜸음


def _click(first):
    t = np.arange(int(0.006 * SR)) / SR
    return 0.55 * np.sin(2 * np.pi * (9500 if first else 7000) * t) * np.exp(-t * 500)


def _play(bars, start=0.0, tail=2.0):
    """bars = [(이름표, 4분음표 수, bpm)] -> (소리, [마디 시작 초..., 끝])."""
    at = [start]
    for _, q, bpm in bars:
        at.append(at[-1] + q * 60.0 / bpm)
    y = np.zeros(int(round((at[-1] + tail) * SR)))
    for (name, q, bpm), t0, t1 in zip(bars, at, at[1:]):
        i, j = int(round(t0 * SR)), int(round(t1 * SR))
        t = np.arange(j - i) / SR
        root = 60 + ROOTS[name % 12]
        for p, amp in ((root, 0.16), (root + (4 if name % 2 else 3), 0.06), (root + 7, 0.06)):
            y[i:j] += amp * np.sin(2 * np.pi * 440 * 2 ** ((p - 69) / 12) * t) * np.minimum(1, t / 0.01)
        for k in range(int(np.ceil(q))):
            c = i + int(round(k * 60.0 / bpm * SR))
            y[c:c + _click(k == 0).size] += _click(k == 0)
    return y, at


def _clicks(path):
    """딸깍 소리의 시각(초)."""
    y, sr = sf.read(str(path))
    f = np.fft.rfft(y)
    f[: int(6000 / sr * y.size)] = 0
    e = np.abs(np.fft.irfft(f, y.size))
    on = np.flatnonzero(e > 0.35 * e.max())
    return on[np.r_[True, np.diff(on) > 0.05 * sr]] / sr


def _is_first_beat(path, t):
    """t초의 딸깍 소리가 마디 첫 박의 높은 소리인가."""
    y, sr = sf.read(str(path))
    f = np.abs(np.fft.rfft(y[int((t - 0.001) * sr):int((t + 0.007) * sr)], 4096))
    f[: int(6000 / sr * 4096)] = 0
    return np.argmax(f) / 4096 * sr > 8250


def _bar_name(path, t):
    """t초부터 나는 화음의 으뜸음 -> 이름표(12로 나눈 나머지)."""
    y, sr = sf.read(str(path))
    x = y[int((t + 0.05) * sr):int((t + 0.45) * sr)]
    f = np.abs(np.fft.rfft(x * np.hanning(x.size), 8 * sr))
    f[: 8 * 200], f[8 * 520:] = 0, 0
    return ROOTS.index(int(round(69 + 12 * np.log2(np.argmax(f) / 8 / 440))) % 12)


def _sig(q):
    return f"{int(q)}/4" if q == int(q) else f"{int(q * 2)}/8"


def _files(tmp_path, score, record, render_start=0.0, record_start=1.0):
    """score, record = [(이름표, 4분음표 수, bpm)]. 렌더·원곡 파일과 렌더 메타(마디마다 tick)."""
    ya, at = _play(score, render_start)
    yb, bt = _play(record, record_start)
    ticks = np.r_[0, np.cumsum([int(q * 96) for _, q, _ in score])]
    ms = [{"measure": i + 1, "tick": int(ticks[i]), "sig": _sig(q), "start_sec": at[i], "end_sec": at[i + 1],
           "beats": [at[i] + k * 60.0 / bpm for k in range(int(np.ceil(q)))]} for i, (_, q, bpm) in enumerate(score)]
    tm = [{"tick": int(ticks[i]), "bpm": bpm} for i, (_, _, bpm) in enumerate(score) if i == 0 or bpm != score[i - 1][2]]
    meta = {**synth.meta_for(120, 1), "measures": ms, "tempo_map": tm}
    d = tmp_path / "in"
    return (str(synth.write_wav(d / "r.wav", ya, SR)), str(synth.write_wav(d / "o.wav", yb, SR)),
            str(synth.write_json(d / "r.json", meta)), at, bt)


def _cut(tmp_path, rw, oa, measures, **kw):
    """(요약, [(A 파일, B 파일)])."""
    s = server.tool_excerpt_ab(rw, oa, measures, out_dir=str(tmp_path / "out"), name_prefix="x", overwrite=True, **kw)["summary"]
    a, b = ([f["path"] for f in s["files"] if f["side"] == k] for k in "AB")
    return s, list(zip(a, b))


def _same_beat(a, b, name, lead=1.0):
    """둘 다 여유 뒤에 name 마디의 첫 박이 온다(2ms 안). 길이도 같다."""
    assert sf.info(a).frames == sf.info(b).frames
    first = []
    for p in (a, b):
        c = _clicks(p)
        first.append(float(c[np.argmin(np.abs(c - lead))]))
        assert first[-1] == pytest.approx(lead, abs=2e-3) and _bar_name(p, lead) == name % 12, (p, c[:6])
        assert _is_first_beat(p, first[-1]), (p, "첫 박이 아님")
    assert abs(first[0] - first[1]) < 2e-3


def _const(names, bpm=120, q=4):
    return [(n, q, bpm) for n in names]


B12 = list(range(12))
SHORT = [(n, 2 if n == 3 else 4, 120) for n in B12]                    # 4마디만 2/4
ODD = [(n, 2.5 if n == 4 else 2, 100) for n in range(20)]              # 4/8인데 5마디만 5/8
SLOWER = [(n, 4, 120 if n < 4 else 112) for n in B12]                  # 렌더만 5마디부터 느려진다
MUCH_SLOWER = [(n, 4, 120 if n < 4 else 100) for n in B12]
LEAD_IN = [(11, 4, 120), *_const(range(11))]                           # 악보에만 있는 첫 마디
ALL = [(11, 4, 120), *[(n, 2 if n == 3 else 4, 120 if n < 5 else 112) for n in range(11)]]
CASES = {  # 이름: (악보, 원곡, grid 의 나머지, 마디, 경고가 있는가)
    "plain": (_const(B12), _const(B12), {}, [[1, 2], [6, 7]], False),
    "short_bar": (SHORT, SHORT, {}, [[2, 3], [4, 5], [7, 8], [10, 11]], False),
    "short_bar_4": (SHORT, SHORT, {"beats_per_measure": 4}, [[7, 8]], False),
    "odd_eighths": (ODD, ODD, {"beats_per_measure": 2}, [[4, 5], [6, 9], [15, 18]], False),
    "render_tempo": (SLOWER, _const(B12), {}, [[2, 3], [5, 5], [9, 9]], True),
    "lead_in": (LEAD_IN, _const(range(11)), {"measure_offset": 2}, [[2, 3], [7, 8]], False),
    "all": (ALL, [(n, q, 120) for n, q, _ in ALL[1:]], {"measure_offset": 2}, [[4, 5], [6, 6], [10, 10]], True),
}


@pytest.mark.parametrize("case", list(CASES))
@pytest.mark.parametrize("way", ["grid+render_meta", "align_json"])
def test_a_and_b_start_on_the_same_beat(tmp_path, case, way):
    score, record, more, measures, tempo = CASES[case]
    rw, oa, rm, at, bt = _files(tmp_path, score, record)
    shift = more.get("measure_offset", 1) - 1
    if way == "align_json":
        q = [k for k in range(shift, len(score))]
        aj = synth.write_json(tmp_path / "in" / "al.json", {
            "schema": "mabiear.align/1", "offset_sec": 1.0, "tempo_ratio": 1.0, "mapping_used": "path", "beat_sec": 0.5,
            "confidence": {"level": "높음", "warnings": []},
            "measures": [{"measure": k + 1, "render_start_sec": at[k], "render_end_sec": at[k + 1], "orig_start_sec": bt[k - shift],
                          "orig_end_sec": bt[k - shift + 1], "beats_render": [at[k]], "beats_orig": [bt[k - shift]]} for k in q]})
        kw = {"align_json": str(aj)}
    else:
        kw = {"grid": {"bpm": record[0][2], "measure1_sec": 1.0, **more}, "render_meta": rm}
    s, pairs = _cut(tmp_path, rw, oa, measures, **kw)
    for (a, b), (m, _) in zip(pairs, measures):
        _same_beat(a, b, score[m - 1][0])
    if way == "align_json" or not tempo:
        assert s["warnings"] == []
    else:  # 원곡도 렌더처럼 느려졌을 수 있다: 숫자만으로는 모르니 알린다
        assert s["warnings"] and all("렌더는 템포가 바뀌는데" in w for w in s["warnings"]), s["warnings"]


@pytest.mark.parametrize("roff", [0.0, 0.7])
def test_grid_with_render_offset(tmp_path, roff):
    rw, oa, _, _, _ = _files(tmp_path, _const(B12), _const(B12), render_start=roff)
    s, pairs = _cut(tmp_path, rw, oa, [[2, 3], [9, 10]], grid={"bpm": 120, "measure1_sec": 1.0}, render_offset_sec=roff)
    for (a, b), m in zip(pairs, (2, 9)):
        _same_beat(a, b, m - 1)
    assert s["warnings"] == []
    rw, oa, _, _, _ = _files(tmp_path, LEAD_IN, _const(range(11)), render_start=roff)
    s, pairs = _cut(tmp_path, rw, oa, [[7, 8]], grid={"bpm": 120, "measure1_sec": 1.0, "measure_offset": 2}, render_offset_sec=roff)
    _same_beat(*pairs[0], LEAD_IN[6][0])
    assert s["warnings"] == []


WAVY = [(n, 4, 120 if n < 2 else 108 if n < 5 else 120) for n in B12]  # 원곡만 가운데가 느리다: 6마디부터 0.67초 늦다
WRONG = {  # 이름: (악보, 원곡, 마디, B가 옮겨 가야 할 초)
    "recording_not_constant": (_const(B12), WAVY, [7, 8], 3 * 4 * (60 / 108 - 0.5)),
    "recording_follows_the_render": (MUCH_SLOWER, MUCH_SLOWER, [8, 9], 3.5 * 4 * 0.1),
    "lead_in_not_named": (LEAD_IN, _const(range(11)), [6, 7], -2.0),
    "wrong_first_bar": (_const(B12), [(11, 4, 120), *_const(range(11))], [5, 6], 2.0),
}


# 렌더의 템포가 바뀌면 render_offset_sec 로는 A도 맞지 않는다: 그 조합은 아래 시험에서 본다
@pytest.mark.parametrize("way, case", [(w, c) for w in ("render_meta", "render_offset_sec") for c in WRONG
                                       if (w, c) != ("render_offset_sec", "recording_follows_the_render")])
def test_a_grid_that_does_not_fit_the_recording_is_reported(tmp_path, case, way):
    """grid 가 원곡과 맞지 않는 것은 소리로만 알 수 있다: 경고 없이 다른 박을 내지 않는다."""
    score, record, measures, away = WRONG[case]
    rw, oa, rm, _, _ = _files(tmp_path, score, record)
    s, _ = _cut(tmp_path, rw, oa, [measures], grid={"bpm": 120, "measure1_sec": 1.0},
                **({"render_meta": rm} if way == "render_meta" else {"render_offset_sec": 0.0}))
    p = s["windows"][0]["heard"]
    assert p["result"] == "elsewhere" and p["shift_sec"] == pytest.approx(away, abs=0.3), (p, away)
    assert any("소리를 견주면" in w for w in s["warnings"])
    if case == "recording_follows_the_render":
        assert any("처음은 1.20초, 끝은 2.00초" in w for w in s["warnings"]), s["warnings"]


def test_a_render_whose_tempo_changes_needs_its_bar_table(tmp_path):
    """render_offset_sec 는 렌더도 일정한 템포라고 본다. 아니면 소리가 어긋나고, 그것을 알린다."""
    rw, oa, _, _, _ = _files(tmp_path, MUCH_SLOWER, _const(B12))
    s, _ = _cut(tmp_path, rw, oa, [[2, 3], [6, 7], [8, 9], [10, 10]], grid={"bpm": 120, "measure1_sec": 1.0}, render_offset_sec=0.0)
    heard = [w["heard"]["result"] for w in s["windows"]]
    assert heard[0] == "fits" and "fits" not in heard[1:] and "elsewhere" in heard, heard
    assert all(any(f"{a}~{b}" in w for w in s["warnings"]) for a, b in ((6, 7), (8, 9), (10, 10))), s["warnings"]


def test_what_cannot_be_heard_is_said(tmp_path):
    """화음이 그대로인 곡, 편곡과 다른 곡, 너무 짧은 파일: 맞는지 알 수 없으면 맞다고 하지 않는다."""
    same = [(3, 4, 120)] * 12
    for score, record in ((same, same), (_const(B12), same), (_const([1, 2], 240), _const([1, 2], 240))):
        rw, oa, rm, _, _ = _files(tmp_path, score, record)
        s, _ = _cut(tmp_path, rw, oa, [[2, 2]], grid={"bpm": record[0][2], "measure1_sec": 1.0}, render_meta=rm)
        assert s["windows"][0]["heard"]["result"] == "unclear", s["windows"]
        assert len(s["warnings"]) == 1 and "확인하지 못했다" in s["warnings"][0]


def test_the_two_run_apart_inside_an_excerpt(tmp_path):
    """같이 시작해도 템포가 다르면 뒤에서 다른 박이 된다: 반 박을 넘으면 알린다."""
    score, record = _const(B12, 100), _const(B12, 120)
    rw, oa, rm, _, _ = _files(tmp_path, score, record)
    grid = {"bpm": 120, "measure1_sec": 1.0}
    s, pairs = _cut(tmp_path, rw, oa, [[3, 3], [5, 8]], grid=grid, render_meta=rm)
    _same_beat(*pairs[0], 2)
    _same_beat(*pairs[1], 4)
    assert s["windows"][1]["max_drift_sec"] == pytest.approx(-1.6)
    assert [w for w in s["warnings"] if "5~8마디" in w and "벌어진다" in w]


def test_grid_and_score_must_count_the_same_beats(tmp_path):
    three = _const(B12, 120, 3)
    rw, oa, rm, _, _ = _files(tmp_path, three, three)
    with pytest.raises(EarError) as e:
        _cut(tmp_path, rw, oa, [[2, 3]], grid={"bpm": 120, "measure1_sec": 1.0, "beats_per_measure": 4}, render_meta=rm)
    assert e.value.code == "BAD_ARGUMENT" and "beats_per_measure" in e.value.message
    assert not (tmp_path / "out").exists()
    for grid in ({"bpm": 120}, {"bpm": 120, "beats_per_measure": 3}, {"bpm": 240, "beats_per_measure": 6}, {"bpm": 80, "beats_per_measure": 2}):
        s, pairs = _cut(tmp_path, rw, oa, [[7, 8]], grid={"measure1_sec": 1.0, **grid}, render_meta=rm)
        _same_beat(*pairs[0], 6)
        assert s["warnings"] == [], grid


def test_a_render_that_starts_in_the_middle(tmp_path):
    """중간 마디부터 렌더한 파일: grid 의 1마디는 여전히 악보의 1마디다."""
    rw, oa, rm, at, _ = _files(tmp_path, SHORT, SHORT)
    meta = synth.json.loads(open(rm, encoding="utf-8").read())
    y, _ = sf.read(rw)
    t0 = at[5]
    synth.write_wav(tmp_path / "in" / "p.wav", y[int(round(t0 * SR)):], SR)
    meta["measures"] = [{**m, "start_sec": m["start_sec"] - t0, "end_sec": m["end_sec"] - t0, "beats": [b - t0 for b in m["beats"]]}
                        for m in meta["measures"][5:]]
    pm = synth.write_json(tmp_path / "in" / "p.json", meta)
    s, pairs = _cut(tmp_path, str(tmp_path / "in" / "p.wav"), oa, [[8, 9]], grid={"bpm": 120, "measure1_sec": 1.0}, render_meta=str(pm))
    _same_beat(*pairs[0], 7)
    assert s["warnings"] == []


def test_only_a_needs_no_place_in_the_recording(tmp_path):
    rw, oa, rm, _, _ = _files(tmp_path, LEAD_IN, _const(range(11)))
    s = server.tool_excerpt_ab(rw, oa, [[7, 8]], grid={"bpm": 120, "measure1_sec": 1.0}, render_meta=rm, write_b=False,
                               out_dir=str(tmp_path / "out"))["summary"]
    assert s["warnings"] == [] and [f["side"] for f in s["files"]] == ["A"]


@pytest.mark.parametrize("bad", [0, 1.5, True, "2"])
def test_measure_offset_is_a_whole_number(bad):
    with pytest.raises(EarError):
        listen.parse_grid({"bpm": 120, "measure1_sec": 0, "measure_offset": bad})
