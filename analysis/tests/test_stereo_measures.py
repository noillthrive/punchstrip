"""The tools that read attacks, levels, texture or silence from the average of left and right (stereo.LEVEL_TOOLS) name the measures
in which the two sides cancel as a whole, and do not call such a measure silent; for all other sound they say nothing new
(synthetic audio only)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

import synth
from mabiear import listen, server, stereo

SR, BAR, BARS = synth.SR, 2.0, 8                            # 4/4 at 120 bpm from second 0
SEC = BARS * BAR + 0.5
TURNED, REST = (3, 4), 6                                    # the bars with one side inverted; the bar with no sound at all
T = np.arange(int(SEC * SR)) / SR


def floats(p: Path, x) -> Path:
    """A file of floats: 16 bits hold neither a damaged sample nor noise at -90 dBFS."""
    p.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(p), np.asarray(x, np.float32), SR, subtype="FLOAT")
    return p


def bars(*ms) -> np.ndarray:
    """True in these bars."""
    return np.isin(np.floor(T / BAR).astype(int) + 1, ms)


def song(seed: int = 3) -> np.ndarray:
    """A chord in every bar with a hit on every beat."""
    roots = np.array([48, 53, 55, 57, 50, 52, 53, 55, 48])[(T // BAR).astype(int)]
    y = sum(0.07 * np.sin(2 * np.pi * 440 * 2 ** ((roots + i - 69) / 12) * T) for i in (0, 4, 7, 12)) * np.exp(-1.5 * (T % 0.5))
    hits = 0.25 * np.random.default_rng(seed).standard_normal(T.size) * np.exp(-40 * (T % 0.5))
    return ((y + hits) * (T < BARS * BAR)).astype(np.float32)


def pair(y, turned=(), rest=(), right=1.0):
    """The song on both sides: the right one inverted in the bars ``turned``, nothing in the bars ``rest``."""
    return np.stack([y, right * y * np.where(bars(*turned), -1, 1)], axis=1) * ~bars(*rest)[:, None]


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d, y = tmp_path_factory.mktemp("measures"), song()
    noise = 0.02 * np.random.default_rng(4).standard_normal((T.size, 2))
    put = lambda name, x: synth.write_wav(d / "in" / f"{name}.wav", np.asarray(x, np.float32))
    out = {"mono": put("mono", y), "turned": put("turned", pair(y, TURNED, (REST,))), "ordinary": put("ordinary", pair(y, right=0.6) + noise),
           "swapped": put("swapped", (pair(y, right=0.6) + noise)[:, ::-1]), "one side": put("one_side", pair(y, right=0.0)),
           "one side in some bars": put("some", pair(y) * np.stack([np.ones(T.size), ~bars(*TURNED)], axis=1)),
           "rest": put("rest", pair(y, rest=(REST,))), "residue": put("residue", pair(y, rest=(REST,)) + 0.07 * noise[:, :1] * [1, -1]),
           "four": put("four", np.stack([y, y, -y, -y], axis=1))}
    out["meta"] = synth.write_json(d / "in" / "mono.json", synth.meta_for(120, BARS, wav="mono.wav"))
    out["align"] = Path(server.tool_align(str(out["mono"]), str(out["meta"]), str(out["mono"]), out_dir=str(d / "a"), name="m")["out_path"])
    return out


def _compare(fn):
    return lambda f, src, kw: fn(str(f["mono"]), str(f["meta"]), str(f[src]), str(f["align"]), **kw)


def _json(kw):
    return dict(out_json=str(Path(kw["out_dir"]) / "r.json"), overwrite=True)


# How each tool of the list is run. A tool added to stereo.LEVEL_TOOLS needs a row here, and with it passes the tests below.
RUN = {
    "align": lambda f, src, kw: server.tool_align(str(f["mono"]), str(f["meta"]), str(f[src]), **kw),
    "chroma_compare": _compare(server.tool_chroma_compare), "onset_compare": _compare(server.tool_onset_compare),
    "richness_compare": _compare(server.tool_richness_compare),
    "compare_renders": lambda f, src, kw: server.tool_compare_renders(str(f["mono"]), str(f["meta"]), str(f[src]), str(f["meta"]), **kw),
    "stem_drum_hits": lambda f, src, kw: server.tool_stem_drum_hits(str(f[src]), 120, 0, **_json(kw)),
    "downbeat_check": lambda f, src, kw: server.tool_downbeat_check(str(f[src]), 120, candidates=[0.0, 0.5], **_json(kw)),
    "structure_repeats": lambda f, src, kw: server.tool_structure_repeats([str(f[src])], 120, 0, min_run_measures=2, **_json(kw)),
}
# What the name of the signal reads as in the line; nothing where a tool has one signal.
SAID = {"align": "원곡 ", "chroma_compare": "원곡 ", "onset_compare": "원곡 ", "richness_compare": "원곡 ", "compare_renders": "B "}


def run(tool, f, src, out):
    out.mkdir(parents=True, exist_ok=True)
    res = RUN[tool](f, src, dict(out_dir=str(out), name="r", overwrite=True))
    return res, json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def turned(files, tmp_path_factory):
    done = {}

    def get(tool):
        if tool not in done:
            done[tool] = run(tool, files, "turned", tmp_path_factory.mktemp(tool))
        return done[tool]
    return get


def lines(res, word="좌우 상쇄: "):
    return [x for x in res["summary_text"].splitlines() if word in x]


# ---------------------------------------------------------------- every tool of the list

@pytest.mark.parametrize("tool", stereo.LEVEL_TOOLS)
def test_every_tool_names_the_measures_that_cancel(turned, tool):
    res, doc = turned(tool)
    blk = doc["stereo"]
    line, = lines(res)
    assert blk["handled"] == "warned" and line == f"경고: {blk['warning']}" and doc["summary_text"] == res["summary_text"]
    where = f"좌우 상쇄: {SAID.get(tool, '')}" + ("0:04–0:08" if tool == "downbeat_check" else "3–4마디")
    assert where in line and "서로 지워져" in line and "6 dB 넘게 작아졌다" in line and "들어 본다" in line
    for s in blk["signals"]:
        assert s.get("measures_at") == [list(TURNED)] or s.get("seconds_at") == [[4, 8]]
    assert not stereo.measures_of(blk, "render") and not stereo.measures_of(blk, "a")
    assert "좌우 상쇄" not in json.dumps(res["summary"], ensure_ascii=False)


@pytest.mark.parametrize("src", ["mono", "ordinary", "swapped", "one side", "one side in some bars", "rest", "residue"])
@pytest.mark.parametrize("tool", stereo.LEVEL_TOOLS)
def test_no_tool_says_anything_new_about_other_sound(tmp_path, files, tool, src):
    res, doc = run(tool, files, src, tmp_path)
    assert "stereo" not in doc and "좌우 상쇄" not in res["summary_text"]


@pytest.mark.parametrize("tool", stereo.LEVEL_TOOLS)
def test_the_block_changes_no_reading(tmp_path, files, turned, tool, monkeypatch):
    def bare(doc):
        text = [x for x in doc["summary_text"].splitlines() if x and not any(w in x for w in ("좌우 상쇄", "무음", "초 걸림"))]
        return {**{k: v for k, v in doc.items() if k not in ("stereo", "created_at", "timing_sec")}, "summary_text": text}

    _, doc = turned(tool)                                   # before the block is taken out: the result is shared
    monkeypatch.setattr(stereo, "block", lambda signals: None)
    _, before = run(tool, files, "turned", tmp_path)
    assert "stereo" in doc and "stereo" not in before and bare(doc) == bare(before)


@pytest.mark.parametrize("tool", stereo.LEVEL_TOOLS)
def test_more_than_two_channels_are_named_once_as_not_measured(tmp_path, files, tool):
    res, doc = run(tool, files, "four", tmp_path)
    blk = doc["stereo"]
    assert blk["signals"] == [] and [(x["files"], x["channels"]) for x in blk["not_measured"]] == [(["four.wav"], 4)]
    assert "four.wav(채널 4개)에서는 재지 않았다" in lines(res)[0]


@pytest.mark.parametrize("tool", stereo.LEVEL_TOOLS)
def test_the_limit_of_the_measure_is_in_the_block(turned, tool):
    limit = turned(tool)[1]["stereo"]["limit"]
    pitch = tool in stereo.TOOLS
    assert limit["loss_db"] == -6.0 and ("min_sec" in limit) == pitch == ("frequency bands" in limit["meaning"])
    only_bands = all("range_midi" in s for s in turned(tool)[1]["stereo"]["signals"])
    assert ("a part that cancels under others" in limit["meaning"]) != only_bands


# ---------------------------------------------------------------- the sentences about silence

HEARD = "왼쪽과 오른쪽에는 소리가 있다"


def test_chroma_compare_calls_only_the_silent_measure_silent(turned):
    res, doc = turned("chroma_compare")
    assert doc["one_sided_silence"] == [{"measure": m, "silent": "original"} for m in (*TURNED, REST)]
    assert lines(res, "무음") == ["원곡만 무음인 마디 1개(크로마 점수와 따로 봄): 6",
                                f"좌우 상쇄로 무음처럼 읽힌 원곡 마디 2개({HEARD}, 크로마 점수와 따로 봄): 3, 4"]


def test_richness_compare_calls_only_the_silent_measure_silent(turned):
    res, doc = turned("richness_compare")
    assert doc["summary"]["silent_measures"] == [{"measure": m, "silent": "original"} for m in (*TURNED, REST)]
    assert lines(res, "무음") == ["무음이라 세기 차에서 뺀 마디 1개: 6(원곡 무음)",
                                f"좌우 상쇄로 무음처럼 읽혀 세기 차에서 뺀 마디 2개({HEARD}): 3(원곡), 4(원곡)"]


def test_richness_compare_says_which_side_cancels_and_which_is_silent(tmp_path, files):
    y = song()
    f = {**files, "mono": synth.write_wav(tmp_path / "in" / "render.wav", pair(y, (4, 5), (3, 6))),
         "both": synth.write_wav(tmp_path / "in" / "both.wav", pair(y, (3, 4), (5, 6)))}
    res, doc = run("richness_compare", f, "both", tmp_path / "out")
    assert [x["silent"] for x in doc["summary"]["silent_measures"]] == ["both"] * 4
    assert lines(res, "무음") == ["무음이라 세기 차에서 뺀 마디 1개: 6(둘 다 무음)",
                                f"좌우 상쇄로 무음처럼 읽혀 세기 차에서 뺀 마디 3개({HEARD}): 3(원곡; 렌더는 무음), 4(둘 다), 5(렌더; 원곡은 무음)"]


@pytest.mark.parametrize("off", [0, 2])
def test_compare_renders_calls_only_the_silent_measure_silent(tmp_path, files, off):
    """With an offset the warning names the measures of B by the numbers of B, the sentence gives both."""
    args = (str(files["mono"]), str(files["meta"]), str(files["turned"]), str(files["meta"]))
    res = server.tool_compare_renders(*args, b_measure_offset=off, out_dir=str(tmp_path), name="r")
    want = ("6", "3, 4") if not off else ("4마디(B 6마디)", "1마디(B 3마디), 2마디(B 4마디)")
    assert lines(res, "무음") == [f"B만 무음인 마디 1개(크로마 점수와 따로 봄): {want[0]}",
                                f"좌우 상쇄로 무음처럼 읽힌 B 마디 2개({HEARD}, 크로마 점수와 따로 봄): {want[1]}"]
    assert "좌우 상쇄: B 3–4마디" in lines(res)[0]


def test_a_measure_past_the_end_of_the_file_is_silent_and_not_cancelled(tmp_path, files):
    cut = {**files, "cut": synth.write_wav(tmp_path / "in" / "cut.wav", pair(song(), range(2, 9))[:int(6.08 * BAR * SR)])}
    res, _ = run("compare_renders", cut, "cut", tmp_path / "out")
    assert lines(res, "무음")[0].endswith("): 7, 8") and lines(res, "무음")[1].endswith("): 2, 3, 4, 5, 6")


def test_the_report_says_what_the_tools_say(tmp_path, turned):
    paths = {k: turned(t)[0]["out_path"] for k, t in (("chroma_json", "chroma_compare"), ("onset_json", "onset_compare"),
                                                     ("richness_json", "richness_compare"), ("ab_json", "compare_renders"))}
    md = Path(server.tool_report(**paths, out_dir=str(tmp_path / "rep"), name="r")["out_path"]).read_text(encoding="utf-8")
    for word in ("원곡만 무음인 마디 1개(크로마 점수와 따로 봄): 6마디", f"좌우 상쇄로 무음처럼 읽힌 원곡 마디 2개({HEARD}, 크로마 점수와 따로 봄): 3마디, 4마디",
                 "B만 무음인 마디 1개(크로마 점수와 따로 봄): 6마디", f"좌우 상쇄로 무음처럼 읽힌 B 마디 2개({HEARD}, 크로마 점수와 따로 봄): 3마디, 4마디",
                 "무음이라 세기 차에서 뺀 마디 1개: 6마디", f"좌우 상쇄로 무음처럼 읽혀 세기 차에서 뺀 마디 2개({HEARD}): 3마디, 4마디"):
        assert md.count(word) == 1, word
    assert md.count("좌우 상쇄: ") == 4


def test_the_report_keeps_its_sentences_about_measures_that_are_silent(tmp_path, files):
    paths = {k: run(t, files, "rest", tmp_path / t)[0]["out_path"] for k, t in (("chroma_json", "chroma_compare"), ("onset_json", "onset_compare"),
                                                                              ("richness_json", "richness_compare"), ("ab_json", "compare_renders"))}
    md = Path(server.tool_report(**paths, out_dir=str(tmp_path / "rep"), name="r")["out_path"]).read_text(encoding="utf-8").splitlines()
    for line in ("원곡만 무음인 마디 1개(크로마 점수와 따로 봄): 6마디", "B만 무음인 마디 1개(크로마 점수와 따로 봄): 6마디",
                 "- 렌더나 원곡이 무음이라 세기 차에서 뺀 마디 1개: 6마디"):
        assert md.count(line) == 1, line
    assert not [x for x in md if "상쇄" in x]


def test_the_report_passes_on_what_align_says(tmp_path, turned):
    res, doc = turned("align")
    md = Path(server.tool_report(align_json=res["out_path"], out_dir=str(tmp_path), name="r")["out_path"]).read_text(encoding="utf-8")
    assert md.splitlines().count(f"- {doc['stereo']['warning']}.") == 1 and "좌우 상쇄: 원곡 3–4마디" in md


def test_the_report_of_two_versions_gives_each_side_its_measures(tmp_path, files, turned):
    """B two bars later than A: the block names the measures of B by the numbers of B, the report gives both."""
    ab = server.tool_compare_renders(str(files["mono"]), str(files["meta"]), str(files["turned"]), str(files["meta"]), b_measure_offset=2,
                                     out_dir=str(tmp_path), name="r")["out_path"]
    quiet = run("chroma_compare", files, "rest", tmp_path / "a")[0]["out_path"]
    md = Path(server.tool_report(chroma_json=quiet, b_chroma_json=turned("chroma_compare")[0]["out_path"], b_onset_json=turned("onset_compare")[0]["out_path"],
                                 ab_json=ab, out_dir=str(tmp_path), name="two")["out_path"]).read_text(encoding="utf-8")
    said = [x for x in md.splitlines() if "무음" in x]
    assert said == ["A: 원곡만 무음인 마디 1개(크로마 점수와 따로 봄): 6마디(B 8마디)",
                    "B: 원곡만 무음인 마디 1개(크로마 점수와 따로 봄): B 6마디(A 4마디)",
                    f"B: 좌우 상쇄로 무음처럼 읽힌 원곡 마디 2개({HEARD}, 크로마 점수와 따로 봄): B 3마디(A 1마디), B 4마디(A 2마디)",
                    "B만 무음인 마디 1개(크로마 점수와 따로 봄): 4마디(B 6마디)",
                    f"좌우 상쇄로 무음처럼 읽힌 B 마디 2개({HEARD}, 크로마 점수와 따로 봄): 1마디(B 3마디), 2마디(B 4마디)"]
    assert [x.split("좌우 상쇄: ")[0] for x in md.splitlines() if "좌우 상쇄: " in x] == ["B: ", "B: ", ""]


# ---------------------------------------------------------------- one tool each

def test_structure_repeats_names_a_drum_pair_beside_a_harmony_in_phase(tmp_path, files):
    y = song(5)
    for name, turned_bars, want in (("drums", TURNED, [["texture", [[3, 4]]]]), ("Drums2", (), [])):
        drums = synth.write_wav(tmp_path / f"{name}.wav", pair(0.1 * y, turned_bars))
        res = server.tool_structure_repeats([str(files["ordinary"]), str(drums)], 120, 0, min_run_measures=2)
        blk = res["result"].get("stereo") or {"signals": []}
        assert [[s["signal"], s["measures_at"]] for s in blk["signals"]] == want
        assert ("좌우 상쇄: 드럼 3–4마디" in res["summary_text"]) == bool(want)


def test_stem_drum_hits_counts_measures_as_its_hits_do(files):
    res = server.tool_stem_drum_hits(str(files["turned"]), 120, BAR, measure_offset=10)["result"]
    assert res["stereo"]["signals"][0]["measures_at"] == [[11, 12]]        # the third and the fourth bar of the file


@pytest.mark.parametrize("sure", [False, True])
def test_align_in_doubt_looks_at_the_rest_of_the_recording(tmp_path, files, sure):
    """The song cancels in its place and the measures lie on the music after it. When that does not fit, the seconds of the first
    place are named; when it does, what the recording has elsewhere is no matter."""
    n = int(BARS * BAR * SR)
    after = song()[:n] if sure else np.concatenate(np.array_split(song(8)[:n], BARS)[::-1])
    x = np.concatenate([pair(song(), range(1, 9))[:n], np.stack([after, after], axis=1)]).astype(np.float32)
    res = server.tool_align(str(files["mono"]), str(files["meta"]), str(synth.write_wav(tmp_path / "in" / "x.wav", x)), offset_sec=16.0,
                            tempo_ratio=1.0, out_dir=str(tmp_path / "out"), name="r")
    doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
    assert (doc["confidence"]["level"] == "높음") == sure and doc["measures"][0]["orig_start_sec"] == 16.0
    if sure:
        assert "stereo" not in doc
    else:
        s, = doc["stereo"]["signals"]
        assert s["seconds_at"] == [[0, 16]] and "좌우 상쇄: 원곡 0:00–0:16(잰 소리의 100%)에서" in lines(res)[0]


@pytest.mark.parametrize("db", [-60, -75, -90])
def test_align_in_doubt_does_not_name_a_silent_intro(tmp_path, files, db):
    """Floor noise in opposite phase before the music: the seconds without a measure are silent, not cancelled."""
    n = int(BARS * BAR * SR)
    e, after = np.random.default_rng(1).standard_normal(n) * 10 ** (db / 20), np.concatenate(np.array_split(song(8)[:n], BARS)[::-1])
    x = np.concatenate([np.stack([e, -e], axis=1), np.stack([after, after], axis=1)])
    res = server.tool_align(str(files["mono"]), str(files["meta"]), str(floats(tmp_path / "in" / "x.wav", x)), offset_sec=16.0, tempo_ratio=1.0,
                            out_dir=str(tmp_path / "out"), name="r")
    doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
    assert doc["confidence"]["level"] != "높음" and "stereo" not in doc


def _alone(tool, f, p, out, first, last):
    """The measures that the block of this tool names for the recording, asked for first..last."""
    kw = dict(out_dir=str(out), overwrite=True)
    if tool == "chroma_compare":
        res = server.tool_chroma_compare(str(f["mono"]), str(f["meta"]), p, str(f["align"]), first, last, name="r", **kw)
    elif tool == "lead_check":
        notes = [dict(tick=96 * (4 * b + k), len=88, pitch=64, vel=12, sounding_pitch=64, silent=False) for b in range(BARS) for k in range(4)]
        score = synth.write_json(f["meta"].parent / "score.json", dict(track=1, part="melody", notes=notes))
        res = server.tool_lead_check(p, str(score), source="stem", bpm=120, first_downbeat_sec=0, from_measure=first, to_measure=last, name="r", **kw)
    elif tool == "excerpt_ab":
        res = server.tool_excerpt_ab(str(f["mono"]), p, [[first, last]], grid=dict(bpm=120, measure1_sec=0), **kw)
    else:
        res = server.tool_stem_melody_notes(p, 120, 0, from_sec=(first - 1) * BAR, to_sec=last * BAR, method="ridge", out_json=str(out / "r.json"), overwrite=True)
    blk = res["summary"].get("stereo") if tool == "excerpt_ab" else json.loads(Path(res["out_path"]).read_text(encoding="utf-8")).get("stereo")
    assert (blk is not None) == bool(lines(res))
    return [m for s in (blk or {"signals": []})["signals"] for a, b in s["measures_at"] for m in range(a, b + 1)]


@pytest.mark.parametrize("tool", ["chroma_compare", "lead_check", "stem_melody_notes", "excerpt_ab"])
def test_a_choice_of_measures_names_those_that_the_whole_file_names(tmp_path, files, tool):
    """Bar 3 cancels. Bar 6 is a rest with a tone of opposite phase in it, far below the music: silence, alone as among the others."""
    trace = 10 ** (-58 / 20) * np.sin(2 * np.pi * 330 * T) * bars(REST)
    p = str(floats(tmp_path / "in" / "x.wav", pair(song(), (3,), (REST,)) + trace[:, None] * [1, -1]))
    assert _alone(tool, files, p, tmp_path / "out", 1, BARS) == [3]
    assert {(a, b): _alone(tool, files, p, tmp_path / "out", a, b) for a, b in ((3, 3), (6, 6), (5, 7), (2, 4))} == {
        (3, 3): [3], (6, 6): [], (5, 7): [], (2, 4): [3]}


def test_every_measure_gets_the_same_answer_alone_and_among_the_others(tmp_path):
    """The bars cancel at levels around the limits: 0 to 75 dB under the loudest."""
    x = pair(song(), range(1, 9)) * np.select([bars(m) for m in range(1, 9)], [10 ** (-d / 20) for d in (0, 12, 24, 29, 31, 36, 50, 75)], 0)[:, None]
    p = floats(tmp_path / "x.wav", x)
    named = lambda spans: {m["measure"]: m["bands"] for m in (stereo.cancelling([p], [], spans, 24, 108) or {"measures": []})["measures"]}
    whole = named(SPANS)
    assert 1 in whole and 8 not in whole and 0 < len(whole) < 7
    assert {k: v for s in SPANS for k, v in named([s]).items()} == whole


SELECT = {"chroma_compare": server.tool_chroma_compare, "onset_compare": server.tool_onset_compare, "richness_compare": server.tool_richness_compare,
          "compare_renders": server.tool_compare_renders}


@pytest.mark.parametrize("tool", SELECT)
def test_a_rest_looked_at_alone_is_still_a_rest(tmp_path, files, tool):
    """The residue of a separation in a rest, 35 dB under the music: what counts as sound does not depend on the measures asked for."""
    said = []
    for name, sel in (("all", {}), ("rest", dict(from_measure=REST, to_measure=REST))):
        res = SELECT[tool](str(files["mono"]), str(files["meta"]), str(files["residue"]), str(files["meta" if tool == "compare_renders" else "align"]),
                           out_dir=str(tmp_path), name=name, **sel)
        blk = json.loads(Path(res["out_path"]).read_text(encoding="utf-8")).get("stereo")
        assert all("strongest" in x and x["whole_at"] == [] for x in (blk or {"signals": []})["signals"])     # at most a band, as before
        assert not stereo.measures_of(blk, "original") and not stereo.measures_of(blk, "b")
        said.append(lines(res, "무음"))
    assert said[0] == said[1] and "상쇄" not in "".join(said[1]) and len(said[1]) == (tool != "onset_compare")
    if tool == "chroma_compare":
        md = Path(server.tool_report(chroma_json=res["out_path"], out_dir=str(tmp_path), name="rep")["out_path"]).read_text(encoding="utf-8")
        assert "원곡만 무음인 마디 1개(크로마 점수와 따로 봄): 6마디" in md and "좌우 상쇄로 무음처럼" not in md


def test_the_seconds_outside_of_spans():
    assert stereo.between_spans([(1, 1.5, 3.0), (2, 3.0, 4.0)], 0.0, 5.5) == [(0, 0.0, 1.0), (1, 1.0, 1.5), (4, 4.0, 5.0), (5, 5.0, 5.5)]
    assert stereo.between_spans([(1, -1.0, 9.0)], 0.0, 5.0) == [] and stereo.between_spans([], 0.0, 1.2) == [(0, 0.0, 1.0), (1, 1.0, 1.2)]


# ---------------------------------------------------------------- the measure itself

SPANS = [(i + 1, i * BAR, (i + 1) * BAR) for i in range(BARS)]


def look(d, x, **kw):
    return stereo.level([synth.write_wav(d / "x.wav", np.asarray(x, np.float32))], SPANS, **kw)


@pytest.mark.parametrize("phase, reported", [(90, False), (112, False), (128, True), (180, True)])
def test_the_limit_is_half_the_amplitude_of_the_whole_measure(tmp_path, phase, reported):
    x = np.stack([0.2 * np.sin(2 * np.pi * 440 * T + np.deg2rad(phase) * bars(2) * k) for k in (0, 1)], axis=1)
    got = look(tmp_path, x)
    assert (got["measures_at"] if got else None) == ([[2, 2]] if reported else None)
    if 120 < phase < 180:
        assert got["measures"] == [{"measure": 2, "loss_db": pytest.approx(20 * np.log10(np.cos(np.deg2rad(phase / 2))), abs=0.1)}]
        assert got["affected_pct"] == pytest.approx(12.5, abs=0.1)


def test_what_is_not_seen_a_part_under_others_and_half_a_measure(tmp_path):
    y, part = song(), 0.1 * np.sin(2 * np.pi * 880 * T)
    assert look(tmp_path, np.stack([y + part, y - part], axis=1)) is None
    half = np.where((T > 4) & (T < 5), -1, 1)
    assert look(tmp_path, np.stack([y, y * half], axis=1)) is None


@pytest.mark.parametrize("db, reported", [(-20, True), (-28, True), (-32, False), (-75, False)])
def test_what_counts_as_sound(tmp_path, db, reported):
    """A bar that cancels, so many dB below the others: the residue of a separation in the rests of a stem is 30 dB down or more."""
    y = song()
    x = pair(y, (5,)) * np.where(bars(5), 10 ** (db / 20), 1)[:, None]
    assert (look(tmp_path, x) is not None) == reported


def test_a_measure_without_a_cancelling_band_is_named_beside_those_with_one(tmp_path):
    """Hits too short for the search of the pitch tools: the measure as a whole is named, and no measure twice."""
    hits = 0.3 * np.random.default_rng(6).standard_normal(T.size) * (T % 0.25 < 0.02)
    y = np.where(bars(4), hits, song())
    p = synth.write_wav(tmp_path / "x.wav", pair(y, TURNED).astype(np.float32))
    blk = stereo.block([dict(name="original", plus=[p], spans=SPANS, whole=SPANS, lo=24, hi=108), dict(name="render", plus=[p], spans=SPANS[4:], lo=24, hi=108)])
    band, whole = blk["signals"]
    assert (band["measures_at"], whole["measures_at"]) == ([[3, 3]], [[4, 4]]) and "strongest" in band and "strongest" not in whole
    assert stereo.measures_of(blk, "original") == {3, 4} and stereo.measures_of(blk, "render") == set() == stereo.measures_of(None, "original")
    assert "좌우 상쇄: 원곡 3마디 " in blk["warning"] and ", 원곡 4마디(잰 소리의 " in blk["warning"] and blk["warning"].count("서로 지워져") == 1


def test_a_quiet_file_is_measured_like_a_loud_one_down_to_the_floor(tmp_path):
    x = pair(song(), TURNED)
    level = 10 * np.log10(np.mean(x[bars(*TURNED)] ** 2))
    for db, reported in ((0, True), (-40, True), (-78 - level, True), (-82 - level, False)):              # the bars at -78 and -82 dBFS
        got = stereo.level([floats(tmp_path / "x.wav", 10 ** (db / 20) * x)], SPANS)
        assert (got["measures_at"] if got else None) == ([[3, 4]] if reported else None), db


def test_what_counts_as_sound_does_not_depend_on_the_measures_asked_for(tmp_path):
    x = pair(song(), range(1, 9)) * np.select([bars(2), bars(4), bars(6), bars(8)], [10 ** (-d / 20) for d in (20, 36, 50, 75)], 1)[:, None]
    p = floats(tmp_path / "x.wav", x)
    assert stereo.level([p], SPANS)["measures_at"] == [[1, 3], [5, 5], [7, 7]]
    assert [m for m, a, b in SPANS if stereo.level([p], [(m, a, b)])] == [1, 2, 3, 5, 7]
    assert stereo.level([p], stereo.between_spans(SPANS[:3] + SPANS[4:], 0.0, 16.0)) is None                    # bar 4 by its seconds


# ---------------------------------------------------------------- damaged samples

@pytest.fixture(params=[np.nan, -np.inf, 1e30], ids=["nan", "inf", "huge"])
def damaged(request, tmp_path):
    """(the bar with one damaged sample, a file in which bar 3 cancels): the damage before it, after it, and in it."""
    def make(bar):
        x = pair(song(), (3,)).astype(np.float32)
        x[int((bar - 0.5) * BAR * SR), 1] = request.param
        return floats(tmp_path / "in" / f"damaged{bar}.wav", x)
    return make


def clean(blk):
    """The block, when no value of it and no word is a broken number."""
    text = json.dumps(blk, ensure_ascii=False, allow_nan=False)
    assert not any(w in text for w in ("nan", "None", "null", "inf%"))
    return blk


@pytest.mark.parametrize("bar", [1, 5])
def test_a_damaged_sample_hides_no_other_measure_and_its_own_is_named(damaged, bar):
    p, both = damaged(bar), dict(spans=SPANS, lo=24, hi=108)
    got = clean(stereo.level([p], SPANS))
    assert got["measures_at"] == [[3, 3]] and got["affected_pct"] == pytest.approx(100 / 7, abs=0.6)            # of the seven bars measured
    for what in (dict(whole=SPANS), both, dict(whole=SPANS, **both)):
        blk = clean(stereo.block([dict(name="original", plus=[p], **what)]))
        assert [s["measures_at"] for s in blk["signals"]] == [[[3, 3]]]
        assert [(s["signal"], s["files"], s["measures_at"]) for s in blk["not_measured"]] == [("original", [p.name], [[bar, bar]])]
        assert blk["warning"].endswith(f". {bar}마디(손상된 샘플)에서는 재지 않았다") and blk["warning"].startswith("좌우 상쇄: 3마디")


def test_a_damaged_sample_in_the_measure_that_cancels(damaged):
    blk = clean(stereo.block([dict(name="original", plus=[damaged(3)], whole=SPANS), dict(name="render", plus=[damaged(3)], whole=SPANS[4:])]))
    assert blk["signals"] == [] and blk["warning"] == "좌우 상쇄: 원곡 3마디(손상된 샘플)에서는 재지 않았다"


@pytest.mark.parametrize("bar", [1, 5])
def test_a_damaged_sample_in_notes_and_files_by_the_second(damaged, tmp_path, bar):
    p, at = damaged(bar), (bar - 0.5) * BAR
    blk = clean(stereo.open_block(p, 24, 108))
    (a, b), = blk["not_measured"][0]["seconds_at"]
    assert a <= at < b <= a + 0.2 and "초(손상된 샘플)에서는 재지 않았다" in blk["warning"]
    assert blk["unresolved_sec"] == [[pytest.approx(4, abs=0.15), pytest.approx(6, abs=0.15)]]
    phone = clean(listen.phone_loss(p))
    assert phone["signals"][0]["seconds_at"] == [[4, 6]] and phone["not_measured"][0]["seconds_at"] == [[int(at), int(at) + 1]]
    res = server.tool_downbeat_check(str(p), 120, candidates=[0.0, 0.5], out_json=str(tmp_path / "out" / "r.json"))
    assert f"0:0{int(at)}–{'0:10' if bar == 5 else '0:02'}(손상된 샘플)에서는 재지 않았다" in lines(res)[0] and "0:04–0:06(잰 소리의 " in lines(res)[0]


def test_a_file_damaged_everywhere_is_named_and_not_measured(tmp_path):
    p = floats(tmp_path / "x.wav", np.full((int(16 * SR), 2), np.nan))
    blk = clean(stereo.block([dict(name="stem", plus=[p], whole=SPANS)]))
    assert blk["signals"] == [] and blk["not_measured"][0]["measures_at"] == [[1, 8]]


# ---------------------------------------------------------------- the words

def test_a_faint_loss_is_not_called_zero_percent(tmp_path):
    x = pair(song(), (5,)) * np.where(bars(5), 10 ** (-27 / 20), 1)[:, None]
    blk = stereo.block([dict(name="stem", plus=[floats(tmp_path / "x.wav", x)], spans=SPANS, lo=24, hi=108)])
    assert blk["signals"][0]["affected_pct"] < 0.1 and "strongest" in blk["signals"][0] and "(잰 소리의 1% 미만)" in blk["warning"]


def test_the_line_of_a_mono_file_speaks_of_all_files_made(files):
    text = listen.phone_loss(files["turned"])["warning"]
    assert ("에서 좌우 소리가 서로 지워져, 모노로 섞은 파일에서는 그 소리가 6 dB 넘게 작아지거나 들리지 않는다. "
            "그곳은 원본을 스테레오로도 들어 본다") in text


def test_files_of_a_sum_and_measures_already_named(tmp_path):
    y = song()
    a, b = (synth.write_wav(tmp_path / f"{n}.wav", np.asarray(x, np.float32)) for n, x in (("a", pair(y, (2, 3, 7))), ("b", 0.1 * y)))
    wide = synth.write_wav(tmp_path / "wide.wav", np.stack([0.1 * y] * 4, axis=1).astype(np.float32))
    for more in ([], [b], [wide]):
        assert stereo.level([a, *more], SPANS)["measures_at"] == [[2, 3], [7, 7]]
    assert stereo.level([a], SPANS, named={2, 3})["measures_at"] == [[7, 7]] and stereo.level([a], SPANS, named={2, 3, 7}) is None
    assert stereo.level([b], SPANS) is None and stereo.level([], SPANS) is None and stereo.level([a], []) is None


@pytest.mark.parametrize("x", [np.zeros((SR, 2)), np.zeros((0, 2)), np.ones((3, 2)) * [1, -1], np.full((SR, 2), np.nan), np.ones((SR, 2)) * [1, np.nan]])
def test_empty_silent_and_broken_files_say_nothing(tmp_path, x):
    sf.write(str(tmp_path / "x.wav"), x.astype(np.float32), SR, subtype="FLOAT")
    assert stereo.level([tmp_path / "x.wav"], SPANS) is None


def test_the_list_of_measures_is_capped_and_the_total_is_not(tmp_path, monkeypatch):
    monkeypatch.setattr(stereo, "MAX_MEASURES", 3)
    got = look(tmp_path, pair(song(), range(1, 9)))
    assert got["measures_total"] == 8 and got["measures_at"] == [[1, 8]] and len(got["measures"]) == 3 and got["affected_pct"] == 100
