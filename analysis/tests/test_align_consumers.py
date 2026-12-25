"""정렬표를 쓰는 도구들: 구간별 정렬(segments)을 음 단위·온셋 도구가 맞게 읽는가, 소리 없는 음을 판정하지 않는가."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

import synth
from mabiear import align, server
from mabiear.io import EarError
from mabiear.scorenotes import meta_align_map

BEAT, BAR = 0.5, 2.0
CH12 = [["C4", "E4", "G4"], ["A3", "C4", "E4"], ["F3", "A3", "C4"], ["G4", "B3", "D4"],
        ["E4", "G4", "B3"], ["D4", "F3", "A3"], ["C4", "E4", "A4"], ["G2", "B3", "D4"],
        ["A4", "C4", "E4"], ["B3", "D4", "G4"], ["F3", "C4", "A4"], ["E2", "B3", "E4"]]
EXTRA = [["C3", "G2", "E4"], ["A1", "E2", "C4"], ["D4", "A4", "F3"], ["B3", "E4", "G2"]]
# 마디마다 네 음: 이웃한 음이나 다른 마디의 같은 박과 음이름이 겹치지 않는다
LEAD = [[60 + (5 * b + d) % 12 for d in (0, 3, 7, 10)] for b in range(16)]


def _doc(res) -> dict:
    return json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))


def _align(tmp_path, meta: Path, segs, name="hand_align.json", **more) -> Path:
    """align 이 segments 로 쓰는 것과 같은 표를 손으로 만든다. segs = [(렌더 시작, 렌더 끝, 원곡 절편)], 비율 1."""
    def at(t, side):
        return next(round(o + t, 3) for a, b, o in segs if a <= t + side * 1e-3 < b)

    ms = [{"measure": m["measure"], "render_start_sec": round(m["start_sec"], 3), "render_end_sec": round(m["end_sec"], 3),
           "orig_start_sec": at(m["start_sec"], 1), "orig_end_sec": at(m["end_sec"], -1),
           "beats_render": [round(x, 3) for x in m["beats"]], "beats_orig": [at(x, 1) for x in m["beats"]]}
          for m in json.loads(meta.read_text(encoding="utf-8"))["measures"]]
    return synth.write_json(tmp_path / "an" / name, {
        "schema": "mabiear.align/1", "offset_sec": segs[0][2], "tempo_ratio": 1.0, "mapping_used": "segments",
        "segments": [{"render_from_sec": round(a, 3), "render_to_sec": round(b, 3), "offset_sec": o, "tempo_ratio": 1.0,
                      "confidence": "높음", "confidence_notes": []} for a, b, o in segs],
        "measures": ms, "beat_repairs": {"count": 0, "share": 0.0, "beats": []}, **more})


# 악보 12마디가 원곡(16마디, 1초에 시작)의 어디에서 왔는가: 이름 -> (악보 마디마다 원곡 마디, 구간들)
def _segs(where):
    out = []
    for b, w in enumerate(where):
        o = 1.0 + (w - b) * BAR
        if out and out[-1][2] == o:
            out[-1][1] = (b + 1) * BAR
        else:
            out.append([b * BAR, (b + 1) * BAR, o])
    return [tuple(x) for x in out]


SHAPES = {"same": list(range(12)),
          "cut": [0, 1, 2, 3, 8, 9, 10, 11, 12, 13, 14, 15],
          "moved": [6, 7, 8, 9, 10, 11, 0, 1, 2, 3, 4, 5],
          "moved_back": [0, 1, 2, 3, 12, 13, 14, 15, 6, 7, 8, 9],
          "twice": [0, 1, 2, 3, 4, 5, 2, 3, 4, 5, 6, 7]}


@pytest.fixture(scope="module")
def singer(tmp_path_factory):
    """원곡 노래 16마디(전부 다른 가락)와 그 전사, 악보 메타."""
    d = tmp_path_factory.mktemp("singer")
    sung = [(4 * b + k, 1, LEAD[b][k]) for b in range(16) for k in range(4)]
    voice = synth.write_wav(d / "voice.wav", synth.vocal_stem(sung, 120, first=1.0))
    csv = d / "voice.csv"
    csv.write_text("onset,offset,pitch\n" + "".join(
        f"{1.0 + q * BEAT:.3f},{1.0 + q * BEAT + 0.45:.3f},{p}\n" for q, _, p in sung), encoding="utf-8")
    meta = synth.write_json(d / "r.json", synth.meta_for(120, 12))
    return d, voice, csv, meta


def _lead(where, vel=12):
    return [{"tick": 384 * b + 96 * k, "len": 96, "pitch": LEAD[w][k], "vel": vel} for b, w in enumerate(where) for k in range(4)]


@pytest.mark.parametrize("shape", list(SHAPES))
def test_note_checks_follow_segments(tmp_path, singer, shape):
    """악보의 리드가 원곡의 그 자리 노래와 모두 같다: 잘랐든 옮겼든 두 번 쓰든 틀린 음도 빠진 음도 없다."""
    d, voice, csv, meta = singer
    where = SHAPES[shape]
    aj = _align(tmp_path, meta, _segs(where))
    notes = synth.write_json(tmp_path / "n.json", _lead(where))
    kw = dict(render_meta=str(meta), align_json=str(aj), out_dir=str(tmp_path / "out"))
    res = server.tool_lead_check(str(voice), str(notes), source="stem", pyin=False, **kw)
    c = res["summary"]["counts"]
    assert c["wrong"] == 0 and c["agree"] >= 45, (c, res["summary_text"])
    doc = _doc(res)
    true = [1.0 + w * BAR + k * BEAT for w in where for k in range(4)]
    dt = [n["time_offset_ms"] / 1000 for n in doc["notes"]]
    assert np.abs(np.array([n["sec"] for n in doc["notes"]]) - dt - true).max() < 2e-3
    assert np.abs(np.array([n["sec_end"] for n in doc["notes"]]) - dt - true - BEAT).max() < 2e-3
    # 시간 보정의 구(phrase)는 원곡이 끊긴 곳을 넘지 않는다
    starts = {round(a / BEAT) + 1 for a, _, _ in _segs(where)}
    firsts = {p["first_note"] for p in doc["analysis"]["time_offset"]["phrases"]}
    assert starts <= firsts, (starts, firsts)

    t = server.tool_vocal_agreement(str(csv), str(notes), key="none", **kw)["summary"]["total"]
    assert (t["agree"], t["voice_heard"], t["score_notes"]) == (48, 48, 48), t
    # 노래 → 악보: 두 번 쓴 원곡은 두 번 센다. 편곡이 쓰지 않은 원곡의 노래는 '빠진 음'이 아니라 따로 센다
    if shape == "same":  # 끊긴 곳이 없으면 표를 앞뒤로 늘린다: 악보가 끝난 뒤의 노래는 전처럼 악보에 없는 음
        assert (t["covered"], t["sung_notes"], t["sung_not_in_arrangement"]) == (48, 64, 0), t
    else:
        assert (t["covered"], t["sung_notes"], t["sung_not_in_arrangement"]) == (48, 48, 4 * (16 - len(set(where)))), t


def test_early_sung_notes_at_a_cut_belong_to_the_bar_after_it(tmp_path, singer):
    """노래는 박보다 조금 일찍 들어오기도 한다. 구간의 첫 음이 30ms 일러도 그 마디의 음이다."""
    d, voice, csv, meta = singer
    early = tmp_path / "in" / "early.csv"
    early.parent.mkdir()
    rows = [ln.split(",") for ln in csv.read_text(encoding="utf-8").splitlines()[1:]]
    early.write_text("onset,offset,pitch\n" + "".join(f"{float(a) - 0.03:.3f},{b},{p}\n" for a, b, p in rows), encoding="utf-8")
    for shape in ("cut", "moved", "moved_back"):
        where = SHAPES[shape]
        aj = _align(tmp_path, meta, _segs(where), name=f"{shape}.json")
        notes = synth.write_json(tmp_path / f"{shape}_n.json", _lead(where))
        t = server.tool_vocal_agreement(str(early), str(notes), key="none", render_meta=str(meta), align_json=str(aj),
                                        out_dir=str(tmp_path / "out"))["summary"]["total"]
        assert t["agree"] == t["voice_heard"] == 48 and t["covered"] == t["sung_notes"] == 48, (shape, t)


def test_a_note_over_a_cut_ends_there(tmp_path, singer):
    d, _, _, meta = singer
    tm = meta_align_map(meta, _align(tmp_path, meta, _segs(SHAPES["cut"])))
    line = 4 * 384
    assert tm.span(line - 96, 96) == pytest.approx((8.5, 9.0))      # 경계에서 끝나는 음: 앞 구간의 끝
    assert tm.span(line - 96, 384) == pytest.approx((8.5, 9.0))     # 경계를 넘는 음: 경계까지만
    assert tm.span(line, 96) == pytest.approx((17.0, 17.5))         # 경계에서 시작하는 음: 뒤 구간
    assert float(tm.sec(line)) == pytest.approx(17.0) and float(tm.sec(line - 1)) == pytest.approx(9.0, abs=0.01)
    assert tm.part(line - 1) == 0 and tm.part(line) == 1
    assert tm.ticks(12.0, 24) == ([], [], False)                            # 잘려 나간 원곡
    assert tm.ticks(16.95, 24) == ([(line, 1)], [], False)           # 뒤 구간의 첫 음을 조금 일찍 부른 것
    (k, part), = tm.ticks(8.95, 24)[0]
    assert k == pytest.approx(line - 9.6) and part == 0 and tm.ticks(8.95, 24)[2]


@pytest.mark.parametrize("cut_at", [9.0, 9.25])
def test_cut_inside_a_bar(tmp_path, singer, cut_at):
    """경계가 5마디의 3박이거나 2박 한가운데: 그 앞 음은 앞 구간, 뒤 음은 뒤 구간의 시각을 받는다."""
    d, _, _, meta = singer
    aj = _align(tmp_path, meta, [(0.0, cut_at, 1.0), (cut_at, 24.0, 9.0)])
    tm = meta_align_map(meta, aj)
    for t in np.arange(8.0, 11.0, 0.125):
        assert float(tm.sec(t * 192)) == pytest.approx(t + (1.0 if t < cut_at else 9.0), abs=2e-3), t
    al = json.loads(aj.read_text(encoding="utf-8"))
    assert [round(p.jump, 3) for p in align.map_pieces(al)] == [0.0, 8.0]
    i, x = align.orig_places(al, [cut_at + 0.9, cut_at + 5.0, cut_at + 9.1])
    assert i.tolist() == [0, 2] and x == pytest.approx([cut_at - 0.1, cut_at + 0.1], abs=2e-3)


def test_touching_segments_are_one_piece_of_music(tmp_path, singer):
    """두 구간이 원곡에서 몇 ms 차이로 이어지면 끊긴 것이 아니다: 음은 경계를 넘어가고, 온셋을 잃거나 두 번 세지 않는다."""
    d, _, _, meta = singer
    for gap in (0.02, -0.02):
        aj = _align(tmp_path, meta, [(0.0, 8.0, 1.0), (8.0, 24.0, 1.0 + gap)])
        tm = meta_align_map(meta, aj)
        assert tm.span(4 * 384 - 96, 192) == pytest.approx((8.5, 9.5 + gap)) and tm.part(4 * 384) == 0
        al = json.loads(aj.read_text(encoding="utf-8"))
        t = np.arange(8.0, 10.0, 0.005)
        i, x = align.orig_places(al, t)
        assert i.tolist() == list(range(t.size)) and np.abs(x - (t - 1.0)).max() < 0.03
        assert align.unused_ranges(align.map_pieces(al)) == []


def test_one_map_is_read_as_before(tmp_path, singer):
    """구간이 없는 정렬(경로): 박 사이는 곧게, 표 밖은 첫·끝 박의 기울기로, 거꾸로도 같은 자리."""
    d, _, _, meta = singer
    raw = json.loads(meta.read_text(encoding="utf-8"))["measures"]
    warp = lambda t: 1.0 + 1.05 * t + 0.1 * np.sin(t)  # noqa: E731
    ms = [{"measure": m["measure"], "render_start_sec": m["start_sec"], "render_end_sec": m["end_sec"],
           "orig_start_sec": float(warp(m["start_sec"])), "orig_end_sec": float(warp(m["end_sec"])), "beats_render": m["beats"],
           "beats_orig": [float(warp(x)) for x in m["beats"]]} for m in raw]
    f = synth.write_json(tmp_path / "p_align.json", {"schema": "mabiear.align/1", "offset_sec": 1.0, "tempo_ratio": 1.05,
                                                     "mapping_used": "path", "measures": ms})
    tm = meta_align_map(meta, f)
    k = np.arange(0, 12 * 384 + 1, 96)
    assert len(tm.pieces) == 1 and tm.sec(k) == pytest.approx(warp(k / 192))
    assert float(tm.sec(48)) == pytest.approx(0.5 * (warp(0.0) + warp(0.5)))
    assert float(tm.sec(-96)) == pytest.approx(2 * warp(0.0) - warp(0.5))
    for t in (-50, 0, 700, 4607, 4800):
        (k, part), = tm.ticks(float(tm.sec(t)), 24)[0]
        assert k == pytest.approx(t) and part == 0, t


def test_an_excerpt_does_not_run_over_a_cut(tmp_path, singer):
    """원곡이 끊기는 곳을 넘어 자르면 그 뒤로 A와 B가 다른 음악이다: 나눌 자리를 알려 주며 거절한다. 바로 앞뒤의 여유는 알려 준다."""
    d, voice, _, meta = singer
    al = [str(_align(tmp_path, meta, segs, name=f"{i}.json")) for i, segs in enumerate((
        _segs(SHAPES["cut"]), [(0.0, 9.25, 1.0), (9.25, 24.0, 9.0)], [(0.0, 8.0, 1.0), (8.0, 24.0, 1.1)]))]

    def cut(aj, measures, **kw):
        return server.tool_excerpt_ab(str(voice), str(voice), measures, align_json=aj, out_dir=str(tmp_path / "out"),
                                      overwrite=True, **kw)["summary"]

    for aj, inside, split in ((al[0], False, [[1, 2], [3, 4], [5, 6]]), (al[1], True, [[1, 2], [3, 4], [6, 6]])):
        with pytest.raises(EarError) as e:
            cut(aj, [[1, 2], [3, 6]])
        assert e.value.details["measures"] == split and e.value.details["cuts"][0]["inside_measure"] is inside
        assert not (tmp_path / "out").exists()
    s = cut(al[0], [[3, 4], [5, 6]])
    assert [w["b_measure_sec"] for w in s["windows"]] == [5.0, 17.0] and len(s["warnings"]) == 2
    assert "4마디 뒤에서" in " ".join(s["warnings"]) and "5마디 앞에서" in " ".join(s["warnings"])
    assert cut(al[0], [[3, 4], [5, 6]], lead_in_sec=0, tail_sec=0)["warnings"] == []
    assert cut(al[0], [[1, 3], [6, 9]])["warnings"] == []
    assert cut(al[0], [[3, 6]], write_b=False)["warnings"] == []
    small, = cut(al[2], [[3, 6]])["warnings"]  # 0.1초 차이는 같은 박이다: 자르되 알린다
    assert "+0.10초" in small


# ---------------------------------------------------------------- 온셋, orig_gaps

def _onsets(tmp_path, where, order, segs=None, edit=None):
    """렌더 12마디 = 원곡 마디 where. align(segments)을 정말로 돌리고 onset_compare 결과와 정렬표를 돌려준다."""
    d = tmp_path / "in"
    bars = CH12 + EXTRA
    rend = synth.write_wav(d / "r.wav", synth.song([bars[order[w]] for w in where], 120, tail=1.0))
    meta = synth.write_json(d / "r.json", synth.meta_for(120, len(where), wav=str(rend)))
    orig = synth.write_wav(d / "o.wav", synth.song([bars[i] for i in order], 120, lead=1.0, tail=1.0))
    al = server.tool_align(str(rend), str(meta), str(orig), out_dir=str(tmp_path / "out"), tempo_ratio_range=[0.99, 1.01],
                           segments=[{"render_from_sec": a, "render_to_sec": b} for a, b, _ in _segs(where)])
    doc = _doc(al)
    true = [1.0 + w * BAR for w in where]
    assert np.abs(np.array([m["orig_start_sec"] for m in doc["measures"]]) - true).max() < 0.03, "전제: 정렬이 맞다"
    if edit is not None:
        edit(doc)
        Path(al["out_path"]).write_text(json.dumps(doc), encoding="utf-8")
    on = server.tool_onset_compare(str(rend), str(meta), str(orig), al["out_path"], out_dir=str(tmp_path / "out"))
    return _doc(on), doc


@pytest.mark.parametrize("shape", ["cut", "moved", "moved_back", "twice"])
def test_onsets_and_gaps_follow_segments(tmp_path, shape):
    where = SHAPES[shape]
    on, doc = _onsets(tmp_path, where, list(range(16)))
    for m in on["measures"]:
        # 온셋은 23ms 틀에서 재므로 마디 선 둘레의 하나쯤은 옆 마디로 갈 수 있다. 마디가 비거나 겹쳐 세면 안 된다
        assert m["orig_onsets"] in (3, 4, 5) and m["f"] > 0.7, m
        if m["measure"] > 1:
            assert m["envelope_corr"] > 0.8, m
    used = sorted(set(where))
    holes = [(p + 1, q) for p, q in zip(used, used[1:]) if q > p + 1]
    want = [[1.0 + p * BAR, 1.0 + q * BAR] for p, q in holes]
    assert np.array(doc["orig_gaps"]).reshape(-1, 2) == pytest.approx(np.array(want).reshape(-1, 2), abs=0.05), doc["orig_gaps"]


def test_onsets_of_a_file_with_wide_gaps(tmp_path):
    """앞 판은 다른 구간이 쓰는 원곡까지 orig_gaps 에 넣었다. 그런 파일도 온셋을 잃지 않는다."""
    on, _ = _onsets(tmp_path, SHAPES["moved_back"], list(range(16)),
                    edit=lambda doc: doc.update(orig_gaps=[[9.0, 25.0]]))
    assert min(m["f"] for m in on["measures"]) > 0.7 and min(m["orig_onsets"] for m in on["measures"]) >= 3


def test_onset_just_before_a_cut_bar_counts_in_it(tmp_path, singer):
    d, _, _, meta = singer
    al = json.loads(_align(tmp_path, meta, _segs(SHAPES["cut"])).read_text(encoding="utf-8"))
    # 원곡 9.0초 = 잘려 나간 5마디의 시작, 17.0초 = 악보 5마디가 쓰는 9마디의 시작
    i, x = align.orig_places(al, [8.9, 8.97, 9.0, 16.0, 16.97, 17.0, 17.03], early=0.05)
    assert i.tolist() == [0, 4, 5, 6] and x == pytest.approx([7.9, 8.0, 8.0, 8.03])
    # 옮긴 편곡: 원곡 13.0초는 악보 마지막 마디의 끝이자 첫 마디의 시작이다. 그 바로 앞 온셋은 첫 마디의 것
    al = json.loads(_align(tmp_path, meta, _segs(SHAPES["moved"])).read_text(encoding="utf-8"))
    i, x = align.orig_places(al, [12.9, 12.97, 13.01], early=0.05)
    assert i.tolist() == [0, 1, 2] and x == pytest.approx([23.9, 0.0, 0.01])


# ---------------------------------------------------------------- 소리 없는 음

@pytest.mark.parametrize("mode", ["sounding", "written"])
def test_velocity_zero_notes_are_not_judged(tmp_path, singer, mode):
    """마무리한 악보의 끝 여백(v0)이나 띄어쓰기로 넣은 v0 음은 소리가 없다: 판정도, 불린 음·빠진 음 계산도 하지 않는다."""
    d, voice, csv, meta = singer
    real = _lead(range(12))
    real[10]["pitch"] += 1  # 정말로 틀린 음은 그대로 잡힌다
    quiet = [{"tick": 384 * 12 + 90, "len": 6, "pitch": 71, "vel": 0}, {"tick": 0, "len": 384, "pitch": 66, "vel": 0},
             {"tick": 96, "len": 6, "pitch": 71, "vel": 0, "silent": False}]
    got = []
    for name, notes in (("plain", real), ("padded", real + quiet)):
        nj = synth.write_json(tmp_path / f"{name}.json", {"track": 1, "notes": notes})
        kw = dict(bpm=120, first_downbeat_sec=1.0, pitch_mode=mode, out_dir=str(tmp_path / "out"))
        lead = server.tool_lead_check(str(voice), str(nj), source="stem", pyin=False, **kw)
        voc = server.tool_vocal_agreement(str(csv), str(nj), **kw)
        got.append((lead["summary"]["counts"], voc["summary"]["total"], voc["summary"]["key"]))
        info = _doc(lead)["inputs"]["notes"]
        assert info["skipped"]["silent"] == _doc(voc)["inputs"]["notes"]["skipped"]["silent"] == len(notes) - 48
        assert info["notes_in_file"] == len(notes) and info["notes_used"] == 48
        said = "소리 없는 음 3개" in lead["summary_text"] and "소리 없는 음 3개" in voc["summary_text"]
        assert said is (name == "padded")
    assert got[0] == got[1]
    assert got[0][0]["notes"] == got[0][1]["score_notes"] == 48 and got[0][0]["wrong"] == 1


def test_only_silent_notes_is_an_error(tmp_path, singer):
    from mabiear.io import EarError

    d, voice, csv, meta = singer
    nj = synth.write_json(tmp_path / "n.json", [{"tick": 0, "len": 6, "pitch": 71, "vel": 0}])
    for vel in (None, [0]):
        with pytest.raises(EarError) as e:
            server.tool_vocal_agreement(str(csv), str(nj), bpm=120, first_downbeat_sec=1.0, velocities=vel,
                                        out_dir=str(tmp_path / "out"))
        assert e.value.code == "BAD_ARGUMENT" and "소리 없는 음 1개" in e.value.message
