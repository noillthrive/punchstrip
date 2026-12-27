"""One sample that is not a number in a recording: every tool that opens audio reads the file at every rate, takes that sample as 0 and
nothing else, names the place and says what it did (synthetic audio only)."""
from __future__ import annotations

import json
from pathlib import Path

import librosa
import numpy as np
import pytest
import soundfile as sf

import synth
from mabiear import io, server, stereo
from test_stereo_measures import BAR, BARS, SR, lines, pair, song

HURT, TURNED = 5.0, 5                                       # the second of the damaged sample (bar 3); the later bar that cancels
FOUND = "파일 전체에서 손상된 샘플을 찾았습니다"
WORDS = "0:05–0:06. "
VALUES, FRAMES = "손상된 값만 0으로 바꿨습니다.", "손상된 값이 있는 순간에는 모든 채널을 0으로 처리했습니다."
BOTH = "모노로 섞을 때는 손상된 값만 0으로 바꿨습니다. 좌우를 함께 분석할 때는 그 순간의 모든 채널을 0으로 처리했습니다."
LEFT_OUT = "손상된 샘플이 포함된 측정 구간의 음은 판정하지 않았습니다."


def put(p: Path, x, sr: int, broken=None, other=None) -> Path:
    x = np.array(x, np.float32).reshape(len(x), -1)
    if sr != SR:
        x = librosa.resample(x, orig_sr=SR, target_sr=sr, axis=0)
    if broken is not None:
        x[int(HURT * sr), 0] = broken
        if other is not None:
            x[int(HURT * sr), 1] = other
    p.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(p), x, sr, subtype="FLOAT")
    return p


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d, y = tmp_path_factory.mktemp("damaged"), song()
    out = {"mono": put(d / "in" / "mono.wav", y, SR), "hurt": put(d / "in" / "hurt.wav", y, 44100, np.nan)}
    out["meta"] = synth.write_json(d / "in" / "mono.json", synth.meta_for(120, BARS, wav="mono.wav"))
    split = synth.meta_for(120, BARS, files=[dict(path=f"{n}.wav", tracks=[i], parts="all") for i, n in enumerate(("mono", "hurt"), 1)], split="track")
    split["tracks"] = [dict(track=i, name=n) for i, n in enumerate(("mono", "hurt"), 1)]
    out["split"] = synth.write_json(d / "in" / "split.json", split)
    notes = [dict(tick=96 * (4 * b + k), len=88, pitch=p, vel=12, sounding_pitch=p, silent=False)
             for b, p in enumerate((60, 65, 67, 69, 62, 64, 65, 67)) for k in range(4)]
    out["notes"] = synth.write_json(d / "in" / "notes.json", dict(track=1, part="melody", notes=notes))
    out["align"] = server.tool_align(str(out["mono"]), str(out["meta"]), str(out["mono"]), out_dir=str(d / "a"), name="m")["out_path"]
    return out


def _compare(tool):
    return lambda f, p, kw: tool(str(f["mono"]), str(f["meta"]), p, f["align"], **kw)


def _json(tool, *args, **more):
    return lambda f, p, kw: tool(p, *args, out_json=str(Path(kw["out_dir"]) / "r.json"), overwrite=True, **more)


# How every tool that opens audio is run on one file.
RUN = {
    "audio_info": lambda f, p, kw: server.tool_audio_info(p, save=True, **kw),
    "align": lambda f, p, kw: server.tool_align(str(f["mono"]), str(f["meta"]), p, **kw),
    "chroma_compare": _compare(server.tool_chroma_compare), "onset_compare": _compare(server.tool_onset_compare),
    "richness_compare": _compare(server.tool_richness_compare),
    "balance": lambda f, p, kw: server.tool_balance(str(f["split"]), **kw),
    "loudness_compare": lambda f, p, kw: server.tool_loudness_compare([dict(name="x", ours=[str(f["mono"])], original=[p])], str(f["meta"]), f["align"], **kw),
    "compare_renders": lambda f, p, kw: server.tool_compare_renders(str(f["mono"]), str(f["meta"]), p, str(f["meta"]), **kw),
    "stem_drum_hits": _json(server.tool_stem_drum_hits, 120, 0, detectors=["hats"]),
    "stem_bass_notes": _json(server.tool_stem_bass_notes, 120, 0), "stem_melody_notes": _json(server.tool_stem_melody_notes, 120, 0, method="salience"),
    "lead_check": lambda f, p, kw: server.tool_lead_check(p, str(f["notes"]), source="stem", bpm=120, first_downbeat_sec=0, **kw),
    "stem_chords": lambda f, p, kw: _json(server.tool_stem_chords, 120, 0)(f, [p], kw),
    "structure_repeats": lambda f, p, kw: _json(server.tool_structure_repeats, 120, 0, min_run_measures=2)(f, [p], kw),
    "phone_version": lambda f, p, kw: server.tool_phone_version(p, out=str(Path(kw["out_dir"]) / "phone.wav"), overwrite=True),
    "excerpt_ab": lambda f, p, kw: server.tool_excerpt_ab(str(f["mono"]), p, [2, 4], grid=dict(bpm=120, measure1_sec=0), out_dir=kw["out_dir"], overwrite=True),
    "downbeat_check": _json(server.tool_downbeat_check, 120, candidates=[0.0, 0.5]),
}
NO_AUDIO = {"vocal_agreement", "report"}


def run(tool, f, p, out):
    out.mkdir(parents=True, exist_ok=True)
    res = RUN[tool](f, str(p), dict(out_dir=str(out), name="r", overwrite=True))
    json.dumps(res, allow_nan=False)                        # no broken number in any reading
    file = Path(res["out_path"] or "")
    return res, json.loads(file.read_text(encoding="utf-8")) if file.suffix == ".json" else None


def test_every_tool_that_opens_audio_is_run_here():
    assert {n[5:] for n in dir(server) if n.startswith("tool_")} == set(RUN) | NO_AUDIO


@pytest.mark.parametrize("tool", RUN)
def test_every_tool_reads_a_damaged_file_and_names_the_place(tmp_path, files, tool):
    want = [{"file": "hurt.wav", "seconds_at": [[5, 6]], "handled": ["values"]}]
    for call in ("read", "from the cache"):
        res, doc = run(tool, files, files["hurt"], tmp_path / "out")
        line, = lines(res, FOUND)
        assert line == f"경고: {FOUND}(1초 단위 표시). hurt.wav 0:05–0:06. {VALUES}" and (res.get("summary") or res["result"])["damaged"] == want, call
        assert doc is None or doc["damaged"] == [{**want[0], "path": str(files["hurt"])}] and doc["summary_text"] == res["summary_text"], call


@pytest.mark.parametrize("tool", sorted(set(RUN) - {"balance"}))                    # which takes the renders of a meta file
def test_the_line_says_what_was_done_about_a_stereo_file(tmp_path, files, tool):
    p = put(tmp_path / "in" / "x.wav", pair(song(), right=0.6), SR, np.nan)
    res, _ = run(tool, files, p, tmp_path / "out")
    line, = lines(res, FOUND)
    assert line.endswith(f"x.wav 0:05–0:06. {dict(lead_check=FRAMES, stem_drum_hits=BOTH).get(tool, VALUES)}")


@pytest.mark.parametrize("broken", [np.nan, np.inf], ids=["nan", "inf"])
@pytest.mark.parametrize("sr", [22050, 44100, 48000])
@pytest.mark.parametrize("tool", ["downbeat_check", "chroma_compare"])
def test_a_later_measure_that_cancels_is_still_named(tmp_path, files, tool, sr, broken):
    p = put(tmp_path / "in" / "x.wav", pair(song(), (TURNED,)), sr, broken)
    res, _ = run(tool, files, p, tmp_path / "out")
    warned, = lines(res)
    hurt, = lines(res, FOUND)
    assert ("0:08–0:10(" if tool == "downbeat_check" else f"원곡 {TURNED}마디 ") in warned and f"x.wav {WORDS}" in hurt


@pytest.mark.parametrize("tool", ["downbeat_check", "chroma_compare", "stem_drum_hits", "loudness_compare", "lead_check", "phone_version"])
def test_the_readings_are_those_of_the_file_with_that_sample_at_0(tmp_path, files, tool):
    def bare(res, doc):
        drop = ("damaged", "created_at", "timing_sec", "elapsed_sec", "inputs", "summary_text", "stereo")
        cut = lambda x: {k: cut(v) for k, v in x.items() if k not in drop} if isinstance(x, dict) else x
        text = [s for s in res["summary_text"].splitlines() if "손상된" not in s and "초 걸림" not in s]
        return json.dumps([cut(doc or res), text], sort_keys=True)

    got = []
    for d, broken in (("hurt", np.nan), ("silent", 0)):
        # mid and side need both channels of a moment: there the other one counts as 0. The drums are read in both ways: it is 0 in both files
        other = 0 if tool == "stem_drum_hits" or tool == "lead_check" and d == "silent" else None
        p = put(tmp_path / d / "x.wav", pair(song(), right=0.6), 48000, broken, other)
        before = p.read_bytes()
        res, doc = run(tool, files, p, tmp_path / "out")
        assert p.read_bytes() == before and ("손상" in res["summary_text"]) == (d == "hurt") == ("damaged" in (doc or res["summary"]))
        got.append(bare(res, doc).replace(d + "\\\\x.wav", "<x.wav>"))
    assert got[0] == got[1]


@pytest.mark.parametrize("sr", [22050, 48000])              # their own rate, at which nothing is resampled, and another
def test_the_lead_tools_read_it_in_every_mode(tmp_path, files, sr):
    p, kw = str(put(tmp_path / "in" / "x.wav", pair(song()), sr, np.nan)), dict(out_dir=str(tmp_path), overwrite=True)
    for source in ("mix", "stem"):
        res = server.tool_lead_check(p, str(files["notes"]), source=source, bpm=120, first_downbeat_sec=0, name="r", **kw)
        assert json.dumps(res, allow_nan=False) and f"x.wav {WORDS}{FRAMES}" in res["summary_text"]
    res = server.tool_stem_melody_notes(p, 120, 0, method="ridge")                  # a mono average and both channels
    assert json.dumps(res, allow_nan=False) and f"x.wav {WORDS}{BOTH}" in res["summary_text"]


@pytest.mark.parametrize("sr", [22050, 44100, 48000])
def test_the_accompaniment_mode_leaves_out_the_notes_it_touches(tmp_path, files, sr):
    """It measures each note by itself: a note over the damaged sample is not measured, which silence there would hide."""
    p = put(tmp_path / "in" / "x.wav", song(), sr, np.nan)
    res = server.tool_lead_check(str(p), str(files["notes"]), bpm=120, first_downbeat_sec=0, mode="accompaniment", out_dir=str(tmp_path), name="r")
    notes = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))["notes"]
    bad = [i for i, n in enumerate(notes) if "bad_samples" in n["reasons"]]
    assert bad == [10] and f"x.wav {WORDS}" in res["summary_text"]                                # the note at 5.0 s


def test_the_place_is_named_whatever_measures_are_chosen(tmp_path, files):
    for first, last in ((3, 3), (7, 8)):
        res = server.tool_chroma_compare(str(files["mono"]), str(files["meta"]), str(files["hurt"]), files["align"], first, last,
                                         out_dir=str(tmp_path), name="r", overwrite=True)
        assert f"hurt.wav {WORDS}" in res["summary_text"]


def test_the_documents_pass_the_place_on(tmp_path, files):
    res, _ = run("chroma_compare", files, files["hurt"], tmp_path / "out")
    on, _ = run("align", files, files["hurt"], tmp_path / "align")
    md = Path(server.tool_report(chroma_json=res["out_path"], align_json=on["out_path"], out_dir=str(tmp_path / "rep"), name="r")["out_path"])
    assert md.read_text(encoding="utf-8").count(f"- 경고: {FOUND}(1초 단위 표시). hurt.wav 0:05–0:06. {VALUES}\n") == 1
    lead, _ = run("lead_check", files, files["hurt"], tmp_path / "lead")
    assert f"- 경고: {FOUND}(1초 단위 표시). hurt.wav {WORDS}" in Path(lead["summary"]["md_path"]).read_text(encoding="utf-8")


def test_the_places_of_several_samples(tmp_path):
    x = np.zeros((10 * SR, 2), np.float32)
    x[[0, 2 * SR - 1, 2 * SR, 7 * SR + 5], [0, 1, 0, 1]] = [np.nan, np.inf, -np.inf, np.nan]
    p = tmp_path / "x.wav"
    sf.write(str(p), x, SR, subtype="FLOAT")
    with io.files_noted():
        y, _ = io.load_mono(p)
        assert not y.any() and io.damaged_files() == [{"file": "x.wav", "seconds_at": [[0, 3], [7, 8]], "handled": ["values"]}]
    assert io.damaged_files() == []


# ---------------------------------------------------------------- the sound beside it

@pytest.fixture
def one_good(tmp_path):
    """Two seconds of nothing but one frame: a damaged sample on the left, a sound one on the right."""
    x = np.zeros((4 * SR, 2), np.float32)
    x[SR] = np.nan, 0.75
    (tmp_path / "in").mkdir()
    sf.write(str(tmp_path / "in" / "x.wav"), x, SR, subtype="FLOAT")
    sf.write(str(tmp_path / "in" / "still.wav"), np.zeros_like(x), SR, subtype="FLOAT")
    return tmp_path / "in" / "x.wav"


def test_the_sample_of_the_other_channel_is_kept(tmp_path, one_good):
    res = server.tool_audio_info(str(one_good))["summary"]
    assert res["channel_peak_dbfs"] == [-120.0, -2.5] and res["peak_dbfs"] == -2.5
    y, _ = io.load_mono(one_good, sr=SR)
    assert y.max() == 0.375 and np.count_nonzero(y) == 1
    cut = server.tool_excerpt_ab(str(one_good.with_name("still.wav")), str(one_good), [1, 2], grid=dict(bpm=120, measure1_sec=0), out_dir=str(tmp_path / "cut"),
                                 phone=False, float_wav=True)
    b, = [f["path"] for f in cut["summary"]["files"] if f["side"] == "B"]
    got = sf.read(b, always_2d=True)[0]
    assert got.shape[1] == 2 and got.max(axis=0).tolist() == [0.0, 0.75]


def test_an_analysis_of_both_channels_has_a_mask_of_the_frames():
    x = np.array([[0.1, 0.2], [np.nan, 0.75], [0.3, -np.inf], [0.5, 0.6]], np.float32)
    for treat, want in ((io.VALUES, [[0, 0.75], [0.3, 0]]), (io.FRAMES, [[0, 0], [0, 0]])):
        y = x.copy()
        assert io.silence_damage(y, treat=treat).tolist() == [1, 2]
        assert np.array_equal(y, np.array([x[0], *want, x[3]], np.float32))


# ---------------------------------------------------------------- the accompaniment mode

# (tick, length, pitch): a note at the damaged sample that is too short to be measured; one elsewhere beside one after the end of the file;
# one that is measured, elsewhere
@pytest.mark.parametrize("written", [[(960, 6, 36)], [(0, 6, 36), (96 * 4 * 40, 96, 60)], [(96 * 4, 96, 65)]], ids=["short", "outside", "elsewhere"])
def test_the_accompaniment_mode_names_the_place_whatever_it_measures(tmp_path, files, written):
    notes = synth.write_json(tmp_path / "in.json", dict(track=1, part="melody", notes=[dict(tick=t, len=n, pitch=p, vel=12, sounding_pitch=p, silent=False)
                                                                                       for t, n, p in written]))
    res = server.tool_lead_check(str(files["hurt"]), str(notes), bpm=120, first_downbeat_sec=0, mode="accompaniment", out_dir=str(tmp_path / "out"), name="r")
    line, = lines(res, FOUND)
    doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
    assert line.endswith(f"hurt.wav 0:05–0:06. {LEFT_OUT}") and res["summary"]["damaged"][0]["seconds_at"] == [[5, 6]] == doc["damaged"][0]["seconds_at"]
    assert not any("bad_samples" in n["reasons"] for n in doc["notes"])
    assert Path(res["summary"]["md_path"]).read_text(encoding="utf-8").count(f"- {line}\n") == 1


# ---------------------------------------------------------------- files of the same name

def test_two_files_of_the_same_name_are_told_apart(tmp_path, files):
    a, b = (put(tmp_path / "in" / d / "mix.wav", song(), SR, broken) for d, broken in (("A", np.nan), ("B", np.inf)))
    whole = put(tmp_path / "in" / "C" / "mix.wav", song(), SR)
    meta, kw = str(files["meta"]), dict(out_dir=str(tmp_path / "out"), overwrite=True)
    res = server.tool_compare_renders(str(a), meta, str(b), meta, name="ab", **kw)
    line, = lines(res, FOUND)
    assert "A/mix.wav 0:05–0:06, B/mix.wav 0:05–0:06" in line and [x["file"] for x in res["summary"]["damaged"]] == ["A/mix.wav", "B/mix.wav"]
    line, = lines(server.tool_compare_renders(str(whole), meta, str(b), meta, name="cb", **kw), FOUND)
    assert "B/mix.wav" in line and "C/mix.wav" not in line and str(tmp_path) not in line
    # each of two results knows one of them only
    one = [server.tool_chroma_compare(str(files["mono"]), meta, str(p), files["align"], name=n, **kw) for p, n in ((a, "a"), (b, "b"))]
    assert all(" mix.wav 0:05" in lines(x, FOUND)[0] for x in one)
    md = server.tool_report(chroma_json=one[0]["out_path"], b_chroma_json=one[1]["out_path"], name="r", **kw)["out_path"]
    text = Path(md).read_text(encoding="utf-8")
    assert text.count(FOUND) == 1 and f"A/mix.wav 0:05–0:06, B/mix.wav 0:05–0:06. {VALUES}\n" in text


def test_a_balance_report_names_the_part_as_the_reply_does(tmp_path, files):
    y = song()
    for d, broken in (("A", None), ("B", np.nan)):
        put(tmp_path / "in" / d / "mix.wav", y, SR, broken)
    meta = synth.meta_for(120, BARS, files=[dict(path=f"{d}/mix.wav", tracks=[i], parts="all") for i, d in enumerate("AB", 1)], split="track")
    meta["tracks"] = [dict(track=i, name=d) for i, d in enumerate("AB", 1)]
    kw = dict(out_dir=str(tmp_path / "out"), overwrite=True)
    res = server.tool_balance(str(synth.write_json(tmp_path / "in" / "split.json", meta)), name="b", **kw)
    line, = lines(res, FOUND)
    assert "B/mix.wav 0:05–0:06" in line
    for arg in ("balance_json", "b_balance_json"):
        other = {} if arg == "balance_json" else dict(balance_json=res["out_path"])
        text = Path(server.tool_report(name="r", **{arg: res["out_path"]}, **other, **kw)["out_path"]).read_text(encoding="utf-8")
        assert text.count(f"- {line}\n") == 1 == text.count(FOUND), arg


def test_names_apart_never_give_the_whole_path():
    p = [Path(x) for x in (r"C:\w\one\in\mix.wav", r"C:\w\two\in\Mix.wav", r"C:\w\two\out\mix.wav", r"C:\w\two\in\bass.wav", r"D:\w\two\in\bass.wav", "drums.wav")]
    assert io.names_apart(p) == ["one/in/mix.wav", "two/in/Mix.wav", "out/mix.wav", "bass.wav (C:)", "bass.wav (D:)", "drums.wav"]


# ---------------------------------------------------------------- the length of a recording

def _long(p: Path, bars: int, sr: int = 8000, **kw) -> Path:
    """Bars of two seconds: every fourth cancels, and under them all a low tone that does from the beginning to the end. The last sample
    but one second is damaged."""
    t = np.arange(2 * sr) / sr
    with sf.SoundFile(str(p), "w", sr, 2, **kw) as f:
        for bar in range(bars):
            y, low = 0.2 * np.sin(2 * np.pi * (440 + 55 * (bar % 5)) * t) * np.exp(-t), 0.05 * np.sin(2 * np.pi * 110 * t)
            x = np.stack([y + low, (-y if bar % 4 == 0 else y) - low], 1).astype(np.float32)
            if bar == bars - 1 and kw["subtype"] == "FLOAT":
                x[sr, 0] = np.nan
            f.write(x)
    return p


@pytest.mark.parametrize("measure", ["cancelling", "level"])
def test_the_memory_does_not_grow_with_the_length_of_the_file(tmp_path, monkeypatch, measure):
    import tracemalloc

    monkeypatch.setattr(stereo, "KEEP_BYTES", 1 << 20, raising=False)       # else a short file does not fill the buffer
    peak = {}
    for bars in (40, 40, 400):                              # the first one loads the libraries
        p, hurt, last = _long(tmp_path / f"{bars}.wav", bars, subtype="FLOAT"), set(), bars - 1
        spans = [(m, 2.0 * m, 2.0 * m + 2) for m in (8, 9, last)]
        tracemalloc.start()
        if measure == "cancelling":
            got = stereo.cancelling([p], [], spans, 24, 108, damaged=hurt)
        else:
            got = stereo.level([p], spans, damaged=hurt)
        peak[bars] = tracemalloc.get_traced_memory()[1] / 2**20
        tracemalloc.stop()
        assert hurt == {last} and got["measures_at"] == ([[8, 9]] if measure == "cancelling" else [[8, 8]])
    assert peak[400] < peak[40] + 3, peak                   # MiB; the longer file is 98 as samples


@pytest.mark.parametrize("name, kw", [("x.wav", dict(subtype="FLOAT")), ("x.mp3", dict(subtype="MPEG_LAYER_III", format="MP3"))], ids=["wav", "mp3"])
def test_the_answer_does_not_depend_on_the_pieces(tmp_path, monkeypatch, name, kw):
    p, other = _long(tmp_path / name, 40, 16000, **kw), _long(tmp_path / "other.wav", 40, 8000, subtype="PCM_16")
    spans = [(m, 2.0 * m, 2.0 * m + 2) for m in range(40)]

    def ask():
        return [stereo.cancelling([p], [], spans, 24, 108, side_k=1.0), stereo.cancelling([p, other], [], spans[7:9], 24, 108), stereo._lost([p], spans)]

    whole = ask()
    assert whole[0]["measures_total"] >= 39 and whole[1]["measures_total"] == 2 and len(whole[2][1]) >= 9
    monkeypatch.setattr(io, "BACK_SEC", 1)
    for k, v in dict(PIECE=37, GROUP=50, KEEP_BYTES=1).items():
        monkeypatch.setattr(stereo, k, v)
    assert json.dumps(ask()) == json.dumps(whole)
