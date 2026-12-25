"""excerpt_ab: 이은 파일(join)과 두 판 비교(b_wav + b_meta).

소리는 합성한다: 마디마다 높이가 다른 음 하나. 그래서 이은 파일의 어느 때를 들어도 어느 쪽의 몇째 마디인지 알 수 있다.
"""
from __future__ import annotations

import json

import numpy as np
import pytest
import soundfile as sf

import synth
from mabiear import balance, io, listen, server
from mabiear.io import EarError

SR = 22050
HZ = [300.0, 400.0, 500.0, 600.0, 700.0, 800.0]  # 마디마다의 음
FIXED = [300.0, 400.0, 500.0, 950.0, 700.0, 800.0]  # 고친 판: 4마디만 다르다


def _tones(path, hz, bpm=120, start=0.0, amp=0.3, sr=SR, ch=1, tail=1.0):
    bar = 240.0 / bpm
    t = np.arange(int(round((start + bar * len(hz) + tail) * sr))) / sr
    n = np.clip(((t - start) / bar).astype(int), 0, len(hz) - 1)
    amps = np.broadcast_to(np.asarray(amp, dtype=float), len(hz))
    y = amps[n] * np.sin(2 * np.pi * np.asarray(hz)[n] * t) * ((t >= start) & (t < start + bar * len(hz)))
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.repeat(y[:, None], ch, axis=1), sr, subtype="PCM_16" if ch == 1 else "PCM_24")
    return str(path)


@pytest.fixture()
def two(tmp_path):
    """고치기 전(0초에 시작)과 고친 뒤(0.4초에 시작, 4마디만 다름). 마디는 2초."""
    d = tmp_path / "in"
    return {"render_wav": _tones(d / "v1.wav", HZ), "render_meta": str(synth.write_json(d / "v1.json", synth.meta_for(120, 6))),
            "b_wav": _tones(d / "v2.wav", FIXED, start=0.4), "original_audio": None,
            "b_meta": str(synth.write_json(d / "v2.json", synth.meta_for(120, 6, start=0.4)))}


@pytest.fixture()
def recording(tmp_path):
    """우리 렌더와 1.3초에 시작하는 원곡(음마다 5도 위)."""
    d = tmp_path / "in"
    return {"render_wav": _tones(d / "ours.wav", HZ), "original_audio": _tones(d / "song.wav", [1.5 * h for h in HZ], start=1.3)}


GRID = {"grid": {"bpm": 120, "measure1_sec": 1.3}}


def _joined(out, measures, **kw):
    return server.tool_excerpt_ab(measures=measures, out_dir=str(out), **kw)["summary"]["joined"]


def _hz(path, sec, dur=0.4):
    y, sr = sf.read(str(path), always_2d=True)
    x = y[int(round(sec * sr)):int(round((sec + dur) * sr))].mean(axis=1)
    return float(np.argmax(np.abs(np.fft.rfft(x * np.hanning(x.size), 8 * sr)))) / 8


def _level(path, sec, dur):
    """K-가중 세기(도구가 쓰는 창 없이 통째로 잰 값)."""
    y, sr = sf.read(str(path), always_2d=True)
    return balance.k_db(balance.k_weight(y.mean(axis=1), sr), sr, sec, sec + dur)


def _silences(path, least=0.2):
    """[(시작 초, 길이)]: 소리가 끊긴 곳."""
    y, sr = sf.read(str(path), always_2d=True)
    on = np.flatnonzero(np.abs(y).max(axis=1) > 1e-3)
    gaps = np.diff(on)
    return [(on[i] / sr, gaps[i] / sr) for i in np.flatnonzero(gaps > least * sr)]


def _refused(fn, code="BAD_ARGUMENT"):
    with pytest.raises(EarError) as e:
        fn()
    assert e.value.code == code, (e.value.code, e.value.message)
    return e.value.message


# ---------------------------------------------------------------- 두 판

@pytest.mark.parametrize("first", [None, "A", "B"])
def test_before_then_after_in_the_order_given(two, tmp_path, first):
    out = tmp_path / "out"
    j = _joined(out, [[4, 4], [2, 3]], join="only", join_first=first, lead_in_sec=0.5, tail_sec=0.25, **two)
    order = "BA" if first == "B" else "AB"
    assert [p.name for p in out.iterdir()] == [f"v1_{'after-before' if first == 'B' else 'before-after'}_phone.wav"]
    assert j["first"] == order[0] and [p["measures"] for p in j["pairs"]] == [[4, 4], [2, 3]]
    at, ends = 0.0, []
    for p, bars, gap in zip(j["pairs"], ([4], [2, 3]), (1.2, 0.0)):
        for k, pause in zip(order, (0.6, gap)):
            s = p[k]["start_sec"]
            assert s == pytest.approx(at, abs=2e-3)
            for i, m in enumerate(bars):
                want = (HZ if k == "A" else FIXED)[m - 1]
                assert _hz(j["path"], s + 0.5 + 2.0 * i + 0.02) == pytest.approx(want, abs=3), (k, m)
                assert _hz(j["path"], s + 0.5 + 2.0 * i + 1.58) == pytest.approx(want, abs=3), (k, m)
            at = s + 0.75 + 2.0 * len(bars) + pause
            ends.append((at - pause, pause))
    assert j["duration_sec"] == pytest.approx(at, abs=2e-3)
    assert _silences(j["path"]) == [pytest.approx(x, abs=5e-3) for x in ends[:-1]]


def test_the_silences_are_arguments(two, tmp_path):
    j = _joined(tmp_path / "out", [[1, 1], [2, 2], [3, 3]], join="only", join_gap_sec=0.3, join_pair_gap_sec=2.0, lead_in_sec=0.0,
                tail_sec=0.0, **two)
    assert [round(n, 2) for _, n in _silences(j["path"])] == [0.3, 2.0, 0.3, 2.0, 0.3]
    j = _joined(tmp_path / "out0", [[2, 2], [3, 3]], join="only", join_gap_sec=0.0, join_pair_gap_sec=0.0, **two)
    assert _silences(j["path"]) == [] and j["duration_sec"] == pytest.approx(4 * 3.5, abs=2e-3)


def test_the_cut_ends_do_not_click(two, tmp_path):
    """음악 한가운데를 자르고 무음을 붙인다: 어느 쪽도 갑자기 시작하거나 끝나지 않는다."""
    j = _joined(tmp_path / "out", [[2, 2], [4, 4]], join="only", lead_in_sec=0.3, tail_sec=0.2, **two)
    y, sr = sf.read(j["path"])
    for p in j["pairs"]:
        for k in "AB":
            i, n = int(round(p[k]["start_sec"] * sr)), int(round(2.5 * sr))
            assert np.abs(y[i + 400:i + n - 400]).max() > 0.9
            assert max(np.abs(y[i:i + 15]).max(), np.abs(y[i + n - 15:i + n]).max()) < 0.1, (p["measures"], k)


def test_each_version_is_cut_by_its_own_bars(tmp_path):
    """고친 판의 빠르기가 달라도 같은 마디를 낸다. 짧은 쪽이 다음 마디까지 들리는 것은 알린다."""
    d = tmp_path / "in"
    kw = {"render_wav": _tones(d / "a.wav", HZ), "render_meta": str(synth.write_json(d / "a.json", synth.meta_for(120, 6))),
          "b_wav": _tones(d / "b.wav", HZ, bpm=80, start=0.7), "original_audio": None,
          "b_meta": str(synth.write_json(d / "b.json", synth.meta_for(80, 6, start=0.7)))}
    s = server.tool_excerpt_ab(measures=[[3, 4]], join="only", out_dir=str(tmp_path / "out"), **kw)["summary"]
    p, path = s["joined"]["pairs"][0], s["joined"]["path"]
    for k, bar in (("A", 2.0), ("B", 3.0)):
        for i in (0, 1):
            assert _hz(path, p[k]["start_sec"] + 1.0 + bar * i + 0.05) == pytest.approx(HZ[2 + i], abs=3), (k, i)
    assert p["B"]["start_sec"] == pytest.approx(1.0 + 6.0 + 0.5 + 0.6, abs=2e-3)
    assert len(s["warnings"]) == 1 and "3~4마디" in s["warnings"][0] and "다음 마디까지" in s["warnings"][0]


def test_an_extra_bar_in_front_of_one_version_is_reported(tmp_path):
    """한 판에만 앞 마디가 있으면 같은 번호가 다른 대목이다. 메타만으로는 모르니 소리로 알아낸다. 같은 판이면 조용하다."""
    chords = [["C4", "E4", "G4"], ["A3", "C4", "E4"], ["F3", "A3", "C4"], ["G4", "B3", "D4"], ["E4", "G4", "B3"], ["D4", "F3", "A3"]]
    d = tmp_path / "in"
    a = {"render_wav": str(synth.write_wav(d / "a.wav", synth.song(chords, 120, tail=1))), "original_audio": None,
         "render_meta": str(synth.write_json(d / "a.json", synth.meta_for(120, 6)))}
    for name, song, away in (("same", chords, False), ("one_more", [["A4"], *chords], True)):
        b = {"b_wav": str(synth.write_wav(d / f"{name}.wav", synth.song(song, 120, tail=1) * 0.5)),
             "b_meta": str(synth.write_json(d / f"{name}.json", synth.meta_for(120, len(song))))}
        s = server.tool_excerpt_ab(measures=[[3, 4]], join="only", out_dir=str(tmp_path / name), **a, **b)["summary"]
        assert (s["windows"][0]["heard"]["result"] == "elsewhere") is away
        assert (len(s["warnings"]) == 1 and "앞 마디" in s["warnings"][0]) if away else s["warnings"] == []


# ---------------------------------------------------------------- 원곡과 우리

def _align(tmp_path, render):
    ms = [{"measure": i + 1, "render_start_sec": 2.0 * i, "render_end_sec": 2.0 * (i + 1),
           "orig_start_sec": 1.3 + 2.0 * i, "orig_end_sec": 1.3 + 2.0 * (i + 1)} for i in range(6)]
    return str(synth.write_json(tmp_path / "in" / "al.json", {"schema": "mabiear.align/1", "tempo_ratio": 1.0,
                                                              "inputs": {"render_wav": render}, "measures": ms}))


@pytest.mark.parametrize("way", ["grid", "align"])
@pytest.mark.parametrize("first", [None, "A", "B"])
def test_original_then_ours(recording, tmp_path, way, first):
    kw = GRID if way == "grid" else {"align_json": _align(tmp_path, recording["render_wav"])}
    out = tmp_path / "out"
    j = _joined(out, [[2, 2], [5, 6]], join="only", join_first=first, **kw, **recording)
    order = "AB" if first == "A" else "BA"
    assert [p.name for p in out.iterdir()] == [f"ours_{'ours-original' if first == 'A' else 'original-ours'}_phone.wav"]
    starts = [p[k]["start_sec"] for p in j["pairs"] for k in order]
    assert starts == pytest.approx([0.0, 4.1, 8.8, 14.9], abs=2e-3)
    for p, m in zip(j["pairs"], (2, 5)):
        for k, up in (("A", 1.0), ("B", 1.5)):
            assert _hz(j["path"], p[k]["start_sec"] + 1.05) == pytest.approx(up * HZ[m - 1], abs=3), (k, m)


# ---------------------------------------------------------------- 세기

@pytest.mark.parametrize("phone", [True, False])
def test_the_two_sides_of_a_pair_are_equally_loud(tmp_path, phone):
    """B가 더 큰 마디, 더 작은 마디, 음색이 다른 마디. 고친 만큼을 짝마다 알린다. A의 마디끼리의 크기 차이는 그대로다."""
    d = tmp_path / "in"
    amp_a, amp_b = [0.3, 0.3, 0.1, 0.3], [0.6, 0.05, 0.1, 0.3]
    hz_a, hz_b = [500, 500, 500, 200], [500, 500, 500, 4000]
    kw = {"render_wav": _tones(d / "a.wav", hz_a, amp=amp_a), "render_meta": str(synth.write_json(d / "a.json", synth.meta_for(120, 4))),
          "b_wav": _tones(d / "b.wav", hz_b, amp=amp_b, sr=44100, ch=2), "original_audio": None,
          "b_meta": str(synth.write_json(d / "b.json", synth.meta_for(120, 4)))}
    j = _joined(tmp_path / "out", [[m, m] for m in (1, 2, 3, 4)], join="only", lead_in_sec=0.0, tail_sec=0.0, phone=phone, **kw)
    info = sf.info(j["path"])
    assert (info.samplerate, info.channels, info.subtype) == ((22050, 1, "PCM_16") if phone else (44100, 2, "PCM_24"))
    got = [[_level(j["path"], p[k]["start_sec"] + 0.02, 1.96) for k in "AB"] for p in j["pairs"]]
    for (a, b), m in zip(got, (1, 2, 3, 4)):
        assert a == pytest.approx(b, abs=0.5), (m, a, b)
    gains = [p["b_gain_db"] for p in j["pairs"]]
    # 스테레오로 이으면 모노인 A는 두 채널에서 난다: 세기 차는 음량 차 그대로다
    assert gains[:3] == pytest.approx([20 * np.log10(a / b) for a, b in zip(amp_a[:3], amp_b[:3])], abs=0.1)
    assert gains[3] < -1.0  # 4 kHz 는 200 Hz 보다 크게 들린다
    assert got[0][0] - got[2][0] == pytest.approx(20 * np.log10(3), abs=0.1)
    assert j["peak"] == pytest.approx(0.98, abs=2e-3) if phone else j["peak"] <= 0.981


@pytest.mark.parametrize("rest", [0.0, 0.0008])  # 아주 무음, 들리지 않는 찌꺼기(-65 LUFS)
def test_a_silent_side_is_not_matched(tmp_path, rest):
    """무음에 맞추면 소리 나는 쪽까지 사라진다: 맞추지 않고 그렇다고 말한다."""
    d = tmp_path / "in"
    kw = {"render_wav": _tones(d / "a.wav", HZ[:3], amp=[0.3, rest, 0.3]), "original_audio": None,
          "render_meta": str(synth.write_json(d / "a.json", synth.meta_for(120, 3))),
          "b_wav": _tones(d / "b.wav", HZ[:3]), "b_meta": str(synth.write_json(d / "b.json", synth.meta_for(120, 3)))}
    res = server.tool_excerpt_ab(measures=[[1, 1], [2, 2]], join="only", lead_in_sec=0.0, tail_sec=0.0, out_dir=str(tmp_path / "out"), **kw)
    j = res["summary"]["joined"]
    assert j["pairs"][0]["b_gain_db"] == pytest.approx(0.0, abs=0.05) and j["pairs"][1]["b_gain_db"] is None
    assert _level(j["path"], j["pairs"][1]["B"]["start_sec"], 2.0) > -20
    assert "맞추지 못함" in res["summary_text"] and any("A 고치기 전" in w for w in res["summary"]["warnings"])


# ---------------------------------------------------------------- 답과 파일

def test_the_reply_holds_the_table(two, tmp_path):
    res = server.tool_excerpt_ab(measures=[[1, 2], [3, 6], [4, 4]], join="only", lead_in_sec=1.0, tail_sec=0.5, out_dir=str(tmp_path / "o"), **two)
    j = res["summary"]["joined"]
    assert [(p["A"]["at"], p["B"]["at"]) for p in j["pairs"]] == [("0:00.0", "0:06.1"), ("0:12.8", "0:22.9"), ("0:33.6", "0:37.7")]
    assert "1~2마디: 고치기 전 0:00.0, 고친 뒤 0:06.1 (B 세기 " in res["summary_text"] and "v1_before-after_phone.wav" in res["summary_text"]
    assert res["summary"]["files"] == []


@pytest.mark.parametrize("join", ["only", "also"])
@pytest.mark.parametrize("phone", [True, False])
def test_silence_added_to_a_side_is_said(tmp_path, join, phone):
    """1마디가 원곡은 0.4초, 렌더는 0초에 시작한다. 앞 여유 1초를 다 채울 소리가 없고, 끝에서도 모자란다. 가운데 구간은 다 있다."""
    d = tmp_path / "in"
    kw = {"render_wav": _tones(d / "ours.wav", HZ, tail=0.2), "original_audio": _tones(d / "song.wav", HZ, tail=0.4),
          "grid": {"bpm": 120, "measure1_sec": 0.4}}
    res = server.tool_excerpt_ab(measures=[[1, 1], [3, 4], [6, 6]], join=join, phone=phone, out_dir=str(tmp_path / "o"), **kw)
    j = res["summary"]["joined"]
    pads = [{k: {x: v for x, v in p[k].items() if x.startswith("pad_")} for k in "AB"} for p in j["pairs"]]
    assert pads == [{"A": {"pad_start_sec": 1.0}, "B": {"pad_start_sec": 0.6}}, {"A": {}, "B": {}},
                    {"A": {"pad_end_sec": 0.3}, "B": {"pad_end_sec": 0.5}}]
    assert ("무음으로 채운 곳: 1~1마디 원곡 앞 0.6초, 1~1마디 렌더 앞 1초, 6~6마디 원곡 뒤 0.5초, 6~6마디 렌더 뒤 0.3초"
            in res["summary_text"])
    y, sr = sf.read(j["path"])  # 말한 만큼이 정말로 무음이다
    for p, sec in ((j["pairs"][0]["A"], 1.0), (j["pairs"][0]["B"], 0.6)):
        i = int(round(p["start_sec"] * sr))
        assert np.abs(y[i:i + int((sec - 0.02) * sr)]).max() < 0.02 < np.abs(y[i + int((sec + 0.02) * sr):i + int((sec + 0.2) * sr)]).max()


def _bars_are_where_the_reply_says(j, hz, lead):
    """joined.pairs 의 bars: 그 시각에 정말로 그 마디의 음이 시작한다(마디마다 음이 다르다)."""
    y, sr = sf.read(j["path"], always_2d=True)
    for p in j["pairs"]:
        a, b = p["measures"]
        for k in "AB":
            assert [x[0] for x in p[k]["bars"]] == list(range(a, b + 1))
            assert p[k]["bars"][0][1] == pytest.approx(p[k]["start_sec"] + lead, abs=2e-3)
            for m, sec, at in p[k]["bars"]:
                assert at == listen.clock(sec) and _hz(j["path"], sec + 0.03) == pytest.approx(hz[k][m - 1], abs=4), (k, m)
                if m > a:  # 바로 앞은 앞 마디의 음이다
                    assert _hz(j["path"], sec - 0.43) == pytest.approx(hz[k][m - 2], abs=4), (k, m)


@pytest.mark.parametrize("way", ["grid", "meta", "align", "versions"])
@pytest.mark.parametrize("first", ["A", "B"])
def test_the_reply_says_where_every_measure_falls(recording, tmp_path, way, first):
    d, lead = tmp_path / "in", 0.7
    kw, hz = {**recording, **GRID}, {"A": HZ, "B": [1.5 * h for h in HZ]}
    if way == "meta":
        kw["render_meta"] = str(synth.write_json(d / "ours.json", synth.meta_for(120, 6)))
    elif way == "align":
        kw = {**recording, "align_json": _align(tmp_path, recording["render_wav"])}
    elif way == "versions":  # 고친 판이 느리고 늦게 시작한다: 마디 시각은 쪽마다 제 것이다
        kw = {"render_wav": recording["render_wav"], "render_meta": str(synth.write_json(d / "a.json", synth.meta_for(120, 6))),
              "original_audio": None, "b_wav": _tones(d / "b.wav", HZ, bpm=80, start=0.7),
              "b_meta": str(synth.write_json(d / "b.json", synth.meta_for(80, 6, start=0.7)))}
        hz["B"] = HZ
    res = server.tool_excerpt_ab(measures=[[4, 6], [1, 1], [2, 3]], join="only", join_first=first, lead_in_sec=lead,
                                 out_dir=str(tmp_path / "o"), **kw)
    _bars_are_where_the_reply_says(res["summary"]["joined"], hz, lead)
    assert all("bars" not in w for w in res["summary"]["windows"])


def test_measures_of_other_lengths_and_a_tempo_change_have_their_own_times(tmp_path):
    """렌더: 3마디가 두 박이고 4마디부터 두 배 느리다. 원곡은 grid 하나(120)라 4마디도 2초다."""
    d = tmp_path / "in"
    ticks, a, b = [0, 384, 768, 960, 1344], [0.0, 2.0, 4.0, 5.0, 9.0], [1.0, 3.0, 5.0, 6.0, 8.0]
    meta = {**synth.meta_for(120, 4), "tempo_map": [{"tick": 0, "bpm": 120}, {"tick": 960, "bpm": 60}],
            "time_signatures": [{"tick": 0, "sig": "4/4"}, {"tick": 768, "sig": "2/4"}, {"tick": 960, "sig": "4/4"}],
            "measures": [{"measure": i + 1, "tick": ticks[i], "start_sec": a[i], "end_sec": a[i + 1],
                          "beats": list(np.arange(a[i], a[i + 1] - 1e-9, 0.5 if i < 3 else 1.0))} for i in range(4)]}

    def tones(path, at):
        t = np.arange(int((at[-1] + 1) * SR)) / SR
        n = np.clip(np.searchsorted(at, t, side="right") - 1, 0, 3)
        path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(path), 0.3 * np.sin(2 * np.pi * np.asarray(HZ)[n] * t), SR, subtype="PCM_16")
        return str(path)

    j = _joined(tmp_path / "o", [[1, 4], [3, 4]], join="only", render_wav=tones(d / "a.wav", a), original_audio=tones(d / "b.wav", b),
                render_meta=str(synth.write_json(d / "a.json", meta)), grid={"bpm": 120, "measure1_sec": 1.0}, lead_in_sec=0.5)
    _bars_are_where_the_reply_says(j, {"A": HZ, "B": HZ}, 0.5)
    whole = j["pairs"][0]
    assert [round(x[1] - whole["A"]["start_sec"], 2) for x in whole["A"]["bars"]] == [0.5, 2.5, 4.5, 5.5]
    assert [round(x[1] - whole["B"]["start_sec"], 2) for x in whole["B"]["bars"]] == [0.5, 2.5, 4.5, 5.5]


def test_no_word_about_silence_when_none_was_added(two, tmp_path):
    res = server.tool_excerpt_ab(measures=[[2, 3], [4, 4]], join="only", lead_in_sec=0.5, out_dir=str(tmp_path / "o"), **two)
    assert "무음으로 채운" not in res["summary_text"]
    assert all(set(p[k]) <= {"start_sec", "at", "bars"} for p in res["summary"]["joined"]["pairs"] for k in "AB")


def test_many_padded_sides_are_counted_in_the_text(two, tmp_path):
    """렌더가 끝난 뒤까지 넘어가는 구간이 많아도 글은 짧다. 표에는 다 있다."""
    res = server.tool_excerpt_ab(measures=[[a, 6] for a in range(1, 7)], join="only", tail_sec=3.0, out_dir=str(tmp_path / "o"), **two)
    pairs = res["summary"]["joined"]["pairs"]
    assert all(p[k]["pad_end_sec"] == 2.0 for p in pairs for k in "AB") and "뒤 2초 외 4곳" in res["summary_text"]


@pytest.mark.parametrize("sec, text", [(0, "0:00.0"), (9.96, "0:10.0"), (59.94, "0:59.9"), (59.96, "1:00.0"), (605.25, "10:05.2")])
def test_clock(sec, text):
    assert listen.clock(sec) == text


def test_the_name_is_ascii(recording, two, tmp_path):
    d = tmp_path / "in"
    for render, want in (("곡 v2.wav", "v2_original-ours_phone.wav"), ("愛.wav", "excerpt_original-ours_phone.wav"),
                         ("v1.5 b.wav", "v1.5_b_original-ours_phone.wav")):
        kw = {**recording, "render_wav": _tones(d / render, HZ)}
        assert io.Path(_joined(tmp_path / "o1", [[2, 2]], join="only", **GRID, **kw)["path"]).name == want
    j = _joined(tmp_path / "o2", [[2, 2]], join="only", name_prefix="x", label="fix3", phone=False, **two)
    assert io.Path(j["path"]).name == "x_fix3_before-after.wav"
    for bad in ({"name_prefix": "곡"}, {"label": "드럼"}):  # 지우면 다른 이은 파일과 이름이 겹친다
        assert "영문" in _refused(lambda bad=bad: _joined(tmp_path / "o3", [[2, 2]], join="only", **bad, **two))
    assert not (tmp_path / "o3").exists()


def test_the_sides_carry_the_names_given(two, recording, tmp_path):
    """두 파일이 고치기 전과 뒤가 아니라 두 가지 안일 때(같은 대목을 두 악기로). 한쪽만 줘도 되고, 안 준 쪽은 하던 대로다."""
    song = {**recording, **GRID}
    cases = [(two, {"a_label": "piano", "b_label": "Grand harp 2"}, ["v1_2-2_A_piano_phone.wav", "v1_2-2_B_Grand_harp_2_phone.wav",
                                                                    "v1_piano-Grand_harp_2_phone.wav"], ("piano", "Grand harp 2")),
             (two, {"b_label": "v1.5-b"}, ["v1_2-2_A_before_phone.wav", "v1_2-2_B_v1.5-b_phone.wav", "v1_before-v1.5-b_phone.wav"],
              ("고치기 전", "v1.5-b")),
             (song, {"a_label": "flute"}, ["ours_2-2_A_flute_폰용.wav", "ours_2-2_B_원곡_폰용.wav", "ours_original-flute_phone.wav"],
              ("flute", "원곡"))]
    for i, (kw, names, files, (a, b)) in enumerate(cases):
        out = tmp_path / f"o{i}"
        res = server.tool_excerpt_ab(measures=[2, 2], join="also", out_dir=str(out), **names, **kw)
        assert sorted(p.name for p in out.iterdir()) == sorted(files)
        assert res["summary"]["labels"] == {"A": a, "B": b}
        assert f"A {a} 2.000초부터" in res["summary_text"] or f"A {a} 1.000초부터" in res["summary_text"]
        first, second = (a, b) if kw is two else (b, a)
        assert f"구간마다 {first} 다음 {second}:" in res["summary_text"] and f"2~2마디: {first} 0:00.0, {second} 0:" in res["summary_text"]
    d = tmp_path / "in"  # 경고도 그 이름으로 부른다
    quiet = {**two, "render_wav": _tones(d / "q.wav", HZ, amp=[0.3, 0, 0.3, 0.3, 0.3, 0.3])}
    s = server.tool_excerpt_ab(measures=[2, 2], join="only", lead_in_sec=0, tail_sec=0, out_dir=str(tmp_path / "q"), a_label="piano", **quiet)
    assert any("A piano" in w for w in s["summary"]["warnings"])
    assert "labels" not in server.tool_excerpt_ab(measures=[2, 2], join="only", out_dir=str(tmp_path / "plain"), **two)["summary"]


def test_a_side_name_that_cannot_be_a_file_name_is_refused_first(two, recording, tmp_path):
    out = tmp_path / "out"
    for kw in (two, {**recording, **GRID}):
        for bad in ("피아노", "piano\u00e9", "a/b", "a\\b", "..", ".", "a:b", "a*", "x.", " x", "a\nb", "a\tb", "x" * 41, 3, ["x"], True):
            for arg in ("a_label", "b_label"):
                assert arg in _refused(lambda: server.tool_excerpt_ab(measures=[2, 2], join="also", out_dir=str(out), **{arg: bad}, **kw)), bad
    for kw, names in ((two, {"a_label": "x", "b_label": "X"}), (two, {"a_label": "a b", "b_label": "a_b"}), (two, {"a_label": "After"}),
                      ({**recording, **GRID}, {"b_label": "ours"})):
        assert "같습니다" in _refused(lambda: server.tool_excerpt_ab(measures=[2, 2], join="also", out_dir=str(out), **names, **kw)), names
    assert not out.exists()


def test_also_keeps_the_separate_files(two, recording, tmp_path):
    for kw, names in ((two, ["v1_2-2_A_before_phone.wav", "v1_2-2_B_after_phone.wav"]),
                      ({**recording, **GRID}, ["ours_2-2_A_우리_폰용.wav", "ours_2-2_B_원곡_폰용.wav"])):
        alone, also = tmp_path / names[0] / "alone", tmp_path / names[0] / "also"
        s = server.tool_excerpt_ab(measures=[2, 2], out_dir=str(alone), **kw)["summary"]
        assert "joined" not in s and sorted(p.name for p in alone.iterdir()) == names
        s = server.tool_excerpt_ab(measures=[2, 2], out_dir=str(also), join="also", **kw)["summary"]
        assert sorted(p.name for p in also.iterdir()) == sorted([*names, io.Path(s["joined"]["path"]).name])
        assert [io.Path(f["path"]).name for f in s["files"]] == names
        assert all((alone / n).read_bytes() == (also / n).read_bytes() for n in names)


@pytest.mark.parametrize("phone", [True, False])
def test_without_the_new_arguments_the_files_are_what_they_were(tmp_path, phone):
    """이은 파일이 생기기 전의 순서를 그대로 적은 것과 바이트까지 같다."""
    d = tmp_path / "in"
    rw, oa = _tones(d / "r.wav", HZ, sr=44100, ch=2), _tones(d / "o.wav", HZ, start=1.3, sr=48000)
    s = server.tool_excerpt_ab(rw, oa, [[1, 1], [5, 6]], phone=phone, out_dir=str(tmp_path / "out"), **GRID)["summary"]
    assert len(s["files"]) == 4 and "joined" not in s
    for f in s["files"]:
        y, sr, sub = listen.read_native(io.Path(rw if f["side"] == "A" else oa))
        length = 1.5 + 2.0 * (f["measures"][1] - f["measures"][0] + 1)
        seg, _, _ = listen.cut(y, sr, f["start_sec"], length)
        if phone:
            seg = listen.to_phone_mono(seg, sr, 22050)
            n = int(round(length * 22050))
            seg = seg[:n] if seg.size >= n else np.concatenate([seg, np.zeros(n - seg.size, np.float32)])
            seg, _ = listen.scale_peak(seg, 0.98, True)
            sr, sub = 22050, "PCM_16"
        want = tmp_path / "want.wav"
        sf.write(str(want), seg, sr, subtype=sub, format="WAV")
        assert io.Path(f["path"]).read_bytes() == want.read_bytes(), f["path"]


# ---------------------------------------------------------------- 거절

def test_usage_errors_write_nothing(two, recording, tmp_path):
    out = tmp_path / "out"
    versions = {k: two[k] for k in ("render_wav", "render_meta", "b_wav", "b_meta")}
    song = {"render_wav": recording["render_wav"], "original_audio": recording["original_audio"], **GRID}
    bad = {
        "both": {**versions, "original_audio": recording["original_audio"]},
        "neither": {"render_wav": two["render_wav"], "render_meta": two["render_meta"], **GRID},
        "b_wav alone": {**versions, "b_meta": None},
        "b_meta alone": {**song, "b_meta": two["b_meta"]},
        "no render_meta": {**versions, "render_meta": None},
        "grid": {**versions, **GRID},
        "align_json": {**versions, "align_json": _align(tmp_path, two["render_wav"])},
        "render_offset_sec": {**versions, "render_offset_sec": 0.0},
        "same file": {**versions, "b_wav": two["render_wav"]},
        "join": {**versions, "join": "yes"},
        "join true": {**versions, "join": True},
        "join_first": {**versions, "join": "only", "join_first": "original"},
        "gap": {**versions, "join": "only", "join_gap_sec": -0.1},
        "pair gap": {**versions, "join": "only", "join_pair_gap_sec": "1"},
        "write_b": {**song, "join": "also", "write_b": False},
        "no such bar": {**versions, "measures": [6, 7]},
    }
    for name, kw in bad.items():
        kw = {"measures": [2, 3], "original_audio": None, "join": "also", **kw}
        print(name, _refused(lambda kw=kw: server.tool_excerpt_ab(out_dir=str(out), **kw)))
        assert not out.exists(), name
    b5 = str(synth.write_json(tmp_path / "in" / "b5.json", synth.meta_for(120, 5, start=0.4)))
    assert "b_meta에 6~6마디" in _refused(lambda: _joined(out, [6, 6], join="only", **{**two, "b_meta": b5}))
    assert not out.exists()


def test_the_joined_file_passes_the_same_checks(two, tmp_path, monkeypatch):
    out = tmp_path / "out"
    j = _joined(out, [2, 2], join="only", **two)
    before = open(j["path"], "rb").read()
    _refused(lambda: _joined(out, [3, 3], join="also", **two), "EXISTS")  # 이은 파일 하나가 있어도 구간별 파일까지 쓰지 않는다
    assert [p.name for p in out.iterdir()] == ["v1_before-after_phone.wav"] and open(j["path"], "rb").read() == before
    assert _joined(out, [3, 3], join="only", overwrite=True, **two)["path"] == j["path"]
    assert open(j["path"], "rb").read() != before
    # 입력과 같은 이름이면 overwrite 로도 쓰지 않는다
    taken = _tones(tmp_path / "in" / "v1_before-after_phone.wav", FIXED, start=0.4)
    before = open(taken, "rb").read()
    _refused(lambda: _joined(tmp_path / "in", [2, 2], join="only", overwrite=True, **{**two, "b_wav": taken}), "PROTECTED_PATH")
    assert open(taken, "rb").read() == before
    monkeypatch.setattr(io.CONFIG, "extra_protect", [tmp_path / "safe"])
    _refused(lambda: _joined(tmp_path / "safe" / "x", [2, 2], join="only", **two), "PROTECTED_PATH")
    assert not (tmp_path / "safe").exists()


def test_through_the_mcp_call(two, tmp_path):
    import asyncio

    mcp = server.build_server()
    args = {**{k: v for k, v in two.items() if v}, "measures": [4, 4], "join": "only", "out_dir": str(tmp_path / "out")}
    res = json.loads(asyncio.run(mcp.call_tool("excerpt_ab", args)).content[0].text)
    assert res["ok"] and io.Path(res["summary"]["joined"]["path"]).is_file()
    res = json.loads(asyncio.run(mcp.call_tool("excerpt_ab", {**args, "b_wav": None, "b_meta": None})).content[0].text)
    assert res["ok"] is False and res["error"] == "BAD_ARGUMENT" and "original_audio" in res["message"]
