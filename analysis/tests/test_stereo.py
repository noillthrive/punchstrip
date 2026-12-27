"""A sound in opposite phase between the channels disappears from the average the pitch tools analyse: every one of them says
so (``stereo``), with the measures and the band, and says nothing for sound that the average keeps (synthetic audio only)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

import synth
from mabiear import server, stereo
from mabiear.align import Piece
from mabiear.scorenotes import TickMap

SR = synth.SR
FIRST, BAR = 0.5, 2.0                                       # 4/4 at 120 bpm
TUNE = [67, 64, 69, 67, 64, 74, 67, 64]                     # one tone per measure over a held C3 + G3
A4, D5 = 3, 6                                               # the measures whose tone gets a phase between the channels
GRID = {"bpm": 120.0, "time_signature": "4/4", "measure_offset": 1, "first_downbeat_sec": FIRST}


def name(m: int) -> str:
    return ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")[m % 12] + str(m // 12 - 1)


def hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def sine(m: float, a: float, b: float, amp: float = 0.2, phase: float = 0.0, sec: float = FIRST + 8 * BAR + 0.5, sr: int = SR):
    """A steady tone from second a to b; phase in degrees."""
    t = np.arange(int(sec * sr)) / sr
    env = np.clip(np.minimum((t - a) / 0.01, (b - t) / 0.01), 0, 1)
    return amp * env * np.sin(2 * np.pi * hz(m) * t + np.deg2rad(phase))


def bed(**kw):
    return sum(sine(m, FIRST, FIRST + 8 * BAR, 0.08, **kw) for m in (48, 55))


def tune(phases: dict[int, float] | None = None, right: float = 1.0):
    """(n, 2): the tune, with {measure: phase of the right channel}; right = gain of those tones on the right."""
    out = np.stack([bed(), bed()], axis=1)
    for i, p in enumerate(TUNE):
        ph = (phases or {}).get(i + 1, 0.0)
        a = FIRST + i * BAR
        out[:, 0] += sine(p, a, a + 1.95)
        out[:, 1] += sine(p, a, a + 1.95, 0.2 * (right if i + 1 in (phases or {}) else 1.0), ph)
    return out


def wav(path: Path, x) -> Path:
    return synth.write_wav(path, np.asarray(x, np.float32))


CANCEL = {A4: 180.0, D5: 150.0}


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d = tmp_path_factory.mktemp("stereo")
    out = {"cancel": wav(d / "cancel.wav", tune(CANCEL)), "in phase": wav(d / "in_phase.wav", tune()),
           "nearly the same": wav(d / "nearly.wav", tune() * [1.0, 0.8]), "mono": wav(d / "mono.wav", tune()[:, 0]),
           "one side": wav(d / "one_side.wav", tune(CANCEL, right=0.0))}
    meta = synth.meta_for(120, 8, start=FIRST, wav="mono.wav")
    ms = [{"measure": m["measure"], "render_start_sec": m["start_sec"], "render_end_sec": m["end_sec"],
           "orig_start_sec": m["start_sec"], "orig_end_sec": m["end_sec"], "beats_render": m["beats"], "beats_orig": m["beats"]}
          for m in meta["measures"]]
    out["meta"] = synth.write_json(d / "mono.json", meta)
    out["align"] = synth.write_json(d / "a" / "align.json", {
        "schema": "mabiear.align/1", "offset_sec": 0.0, "tempo_ratio": 1.0, "mapping_used": "path", "measures": ms, "beat_sec": 0.5,
        "confidence": {"level": "높음", "text": "", "warnings": []}, "repeat_ambiguous": False, "ratio_at_bound": False,
        "alternatives": [], "segments": None, "segment_candidates": [], "beat_repairs": {"count": 0, "share": 0.0, "beats": []}})
    out["notes"] = synth.write_json(d / "a" / "notes.json", {"track": 1, "part": "melody", "notes": [
        {"tick": i * 384, "len": 372, "pitch": p, "vel": 12, "sounding_pitch": p, "silent": False} for i, p in enumerate(TUNE)]})
    return out


def _grid_tool(fn, arg, **kw):
    return lambda f, src, out: fn(arg(f, src), 120.0, FIRST, out_json=str(out / "r.json"), overwrite=True, **kw)


def _one(f, src):
    return str(f[src])


def _list(f, src):
    return [str(f[src])]


# How each tool of the list is run. A tool added to stereo.TOOLS needs a row here, and with it passes the tests below.
RUN = {
    "stem_melody_notes": _grid_tool(server.tool_stem_melody_notes, _one, method="salience"),
    "stem_bass_notes": _grid_tool(server.tool_stem_bass_notes, _one),
    "stem_chords": _grid_tool(server.tool_stem_chords, _list),
    "structure_repeats": _grid_tool(server.tool_structure_repeats, _list),
    "lead_check": lambda f, src, out: server.tool_lead_check(
        str(f[src]), str(f["notes"]), source="stem", pyin=False, bpm=120.0, first_downbeat_sec=FIRST, out_dir=str(out),
        name="r", overwrite=True),
    "chroma_compare": lambda f, src, out: server.tool_chroma_compare(
        str(f["mono"]), str(f["meta"]), str(f[src]), str(f["align"]), out_dir=str(out), name="r", overwrite=True),
}
# Tools outside this list and the one of the tools that report no pitch (stereo.LEVEL_TOOLS, test_stereo_measures.py), each with
# its reason.
EXEMPT = {
    "audio_info": "reads every channel", "loudness_compare": "adds channel power", "balance": "levels of our own renders",
    "phone_version": "writes a mono file, says so in its own words (test_playback_loss.py)",
    "excerpt_ab": "writes a mono file, as phone_version", "vocal_agreement": "reads no audio",
    "report": "reads no audio, passes on the warning of every result it is given (test_stereo_measures.py)"}


def run(tool: str, f, src: str, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    res = RUN[tool](f, src, out)
    return res, json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def cancelled(files, tmp_path_factory):
    """tool -> its (reply, file) for the input that cancels, run once."""
    done = {}

    def get(tool):
        if tool not in done:
            done[tool] = run(tool, files, "cancel", tmp_path_factory.mktemp(tool))
        return done[tool]
    return get


def test_every_tool_is_on_the_list_or_exempt_with_a_reason():
    tools = {n[5:] for n in dir(server) if n.startswith("tool_")}
    listed = {*stereo.TOOLS, *stereo.LEVEL_TOOLS}
    assert listed | set(EXEMPT) == tools and not listed & set(EXEMPT)


@pytest.mark.parametrize("tool", stereo.TOOLS)
def test_every_tool_reports_tones_that_cancel(cancelled, tool):
    res, doc = cancelled(tool)
    s, = doc["stereo"]["signals"]
    assert [m["measure"] for m in s["measures"]] == [A4, D5] and s["measures_at"] == [[A4, A4], [D5, D5]]
    for m, note, pitch, loss in zip(s["measures"], ("A4", "D5"), (69, 74), (-60.0, -11.7)):
        b, = m["bands"]
        assert b["note"] == note and b["hz"][0] <= hz(pitch) <= b["hz"][1] and b["hz"][1] - b["hz"][0] < 0.15 * hz(pitch)
        assert b["sec"] == pytest.approx(1.95, abs=0.15)
        assert b["loss_db"] <= -30 if loss < -30 else b["loss_db"] == pytest.approx(loss, abs=1.0)
    assert 10 <= s["affected_pct"] <= 30
    # one line in the reply, the same in the block
    lines = [x for x in res["summary_text"].splitlines() if "좌우 상쇄" in x]
    assert lines == [f"경고: {doc['stereo']['warning']}"] and doc["summary_text"] == res["summary_text"]
    assert "3·6마디" in lines[0] and "A4" in lines[0] and "D5" in lines[0] and "들어 본다" in lines[0]
    assert "좌우 상쇄" not in json.dumps(res["summary"], ensure_ascii=False)


@pytest.mark.parametrize("src", ["in phase", "nearly the same", "mono", "one side"])
@pytest.mark.parametrize("tool", stereo.TOOLS)
def test_no_tool_reports_sound_the_average_keeps(tmp_path, files, tool, src):
    res, doc = run(tool, files, src, tmp_path)
    assert "stereo" not in doc and "좌우 상쇄" not in res["summary_text"]


@pytest.mark.parametrize("tool", stereo.TOOLS)
def test_the_block_changes_nothing_else(tmp_path, files, cancelled, tool, monkeypatch):
    def bare(doc):
        text = "\n".join(x for x in doc["summary_text"].splitlines() if "좌우 상쇄" not in x and "초 걸림" not in x)
        return {**{k: v for k, v in doc.items() if k not in ("stereo", "created_at", "timing_sec")}, "summary_text": text}

    _, doc = cancelled(tool)
    monkeypatch.setattr(stereo, "block", lambda signals: None)
    _, before = run(tool, files, "cancel", tmp_path)
    assert "stereo" in doc and "stereo" not in before and bare(doc) == bare(before)


def test_ridge_reports_inside_its_own_span(tmp_path, files):
    kw = dict(method="ridge", out_json=str(tmp_path / "r.json"), overwrite=True)
    for span, want in ((dict(), [A4, D5]), (dict(from_sec=FIRST + 4 * BAR + 0.3), [D5])):     # past the end of the last note before
        res = server.tool_stem_melody_notes(str(files["cancel"]), 120.0, FIRST, **kw, **span)
        doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
        assert [m["measure"] for m in doc["stereo"]["signals"][0]["measures"]] == want


def test_a_result_without_a_file_carries_the_block(files):
    res = server.tool_stem_chords([str(files["cancel"])], 120.0, FIRST)
    assert res["result"]["stereo"]["signals"][0]["signal"] == "harmony"


def test_lead_check_writes_the_line_in_its_markdown(cancelled):
    res, doc = cancelled("lead_check")
    md = Path(res["summary"]["md_path"]).read_text(encoding="utf-8")
    assert md.count("좌우 상쇄") == 1 and f"- 경고: {doc['stereo']['warning']}" in md


def test_lead_check_on_a_mix_says_what_the_centre_emphasis_takes_as_well(tmp_path, files):
    kw = dict(bpm=120.0, first_downbeat_sec=FIRST, out_dir=str(tmp_path), overwrite=True, name="m")
    res = server.tool_lead_check(str(files["cancel"]), str(files["notes"]), source="mix", side_k=0.3, **kw)
    s, = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))["stereo"]["signals"]
    d5, = s["measures"][1]["bands"]
    # at 150 degrees the side is 3.7 times the mid, so 0.3 of it takes the whole mid
    assert s["side_k"] == 0.3 and d5["note"] == "D5" and d5["loss_side_k_db"] < d5["loss_db"] - 10
    assert "side_k 0.3" in res["summary_text"]


def test_the_report_passes_the_line_of_chroma_compare_on(tmp_path, cancelled):
    (tmp_path / "c").mkdir()
    res, doc = cancelled("chroma_compare")
    rep = server.tool_report(chroma_json=res["out_path"], out_dir=str(tmp_path / "c"), name="r")
    assert doc["stereo"]["warning"] in Path(rep["out_path"]).read_text(encoding="utf-8")


def test_a_render_that_cancels_is_named_apart_from_the_recording(tmp_path, files):
    res = server.tool_chroma_compare(str(files["cancel"]), str(files["meta"]), str(files["mono"]), str(files["align"]),
                                     out_dir=str(tmp_path), name="r")
    s, = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))["stereo"]["signals"]
    assert s["signal"] == "render" and "렌더 3·6마디" in res["summary_text"]


# ---------------------------------------------------------------- more than two channels

def _wide(tmp_path, files, cols):
    """The input that cancels as a file of len(cols) channels, each the left (0) or right (1) of it, or silent (None)."""
    x = tune(CANCEL)
    p = wav(tmp_path / "in" / "wide.wav", np.stack([x[:, c] if c is not None else np.zeros(len(x)) for c in cols], axis=1))
    return {**files, "wide": p}


@pytest.mark.parametrize("cols", [(0, 0, 1, 1), (0, None, None, None)])
@pytest.mark.parametrize("tool", stereo.TOOLS)
def test_more_than_two_channels_are_called_not_measured(tmp_path, files, tool, cols):
    """The limit is that of two channels: neither a warning nor silence, which would read as "nothing cancels"."""
    res, doc = run(tool, _wide(tmp_path, files, cols), "wide", tmp_path / "out")
    blk = doc["stereo"]
    assert blk["signals"] == [] and [(x["files"], x["channels"]) for x in blk["not_measured"]] == [(["wide.wav"], 4)]
    line, = [x for x in res["summary_text"].splitlines() if "좌우 상쇄" in x]
    assert "재지 않" in line and "wide.wav" in line and "4" in line and doc["summary_text"] == res["summary_text"]


@pytest.mark.parametrize("cols, want", [((0, 0, 1, 1), None), ((0, 1, None, None), [[A4, A4], [D5, D5]])])
def test_lead_check_on_a_mix_measures_the_front_pair_it_analyses(tmp_path, files, cols, want):
    f = _wide(tmp_path, files, cols)
    res = server.tool_lead_check(str(f["wide"]), str(files["notes"]), source="mix", side_k=0.3, pyin=False, bpm=120.0,
                                 first_downbeat_sec=FIRST, out_dir=str(tmp_path / "out"), name="w")
    doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
    if want is None:
        assert "stereo" not in doc and "좌우 상쇄" not in res["summary_text"]
    else:
        assert doc["stereo"]["signals"][0]["measures_at"] == want and "not_measured" not in doc["stereo"]


def test_a_wide_file_beside_a_pair_that_cancels(tmp_path, files):
    """stem_chords averages two signals: the one that can be measured is reported, the other named."""
    f = _wide(tmp_path, files, (0, 0, 1, 1))
    res = server.tool_stem_chords([str(files["cancel"])], 120.0, FIRST, bass_stem_path=str(f["wide"]))
    blk = res["result"]["stereo"]
    assert [s["signal"] for s in blk["signals"]] == ["harmony"] and [s["signal"] for s in blk["not_measured"]] == ["bass"]
    line, = [x for x in res["summary_text"].splitlines() if "좌우 상쇄" in x]
    assert "3·6마디" in line and "재지 않" in line


# ---------------------------------------------------------------- files with different numbers of channels in one sum

def _pad(tmp_path, n, stem="pad"):
    """A tone in n channels that their average does not hold (n = 1: it does)."""
    x = sine(60, FIRST, FIRST + 8 * BAR, 0.05)
    return wav(tmp_path / "in" / f"{stem}.wav", x if n == 1 else np.stack([x * (-1) ** c for c in range(n)], axis=1))


CHORDS, REPEATS = server.tool_stem_chords, server.tool_structure_repeats


def _sum(tool, paths, **kw):
    res = tool([str(p) for p in paths], 120.0, FIRST, **kw)
    return res["result"].get("stereo"), [x for x in res["summary_text"].splitlines() if "좌우 상쇄" in x]


def _named(blk):
    return [(x["signal"], x["files"], x["channels"]) for x in blk.get("not_measured", [])]


@pytest.mark.parametrize("tool", [CHORDS, REPEATS])
@pytest.mark.parametrize("wide_first", [False, True])
def test_a_wide_file_does_not_hide_the_pair_it_is_added_to(tmp_path, files, tool, wide_first):
    ps = [files["cancel"], _pad(tmp_path, 4)]
    blk, (line,) = _sum(tool, ps[::-1] if wide_first else ps)
    assert [s["measures_at"] for s in blk["signals"]] == [[[A4, A4], [D5, D5]]] and _named(blk) == [("harmony", ["pad.wav"], 4)]
    assert "3·6마디" in line and "pad.wav(채널 4개)에서는 재지 않" in line


def test_a_wide_file_to_subtract_does_not_hide_the_pair(tmp_path, files):
    blk, _ = _sum(CHORDS, [files["cancel"]], subtract_paths=[str(_pad(tmp_path, 4))])
    assert [s["measures_at"] for s in blk["signals"]] == [[[A4, A4], [D5, D5]]] and _named(blk) == [("harmony", ["pad.wav"], 4)]


@pytest.mark.parametrize("src", ["in phase", "mono"])
def test_a_wide_drum_file_is_named(tmp_path, files, src):
    """structure_repeats keeps drum files out of the harmony, but its texture and its silent measures come from all files."""
    blk, (line,) = _sum(REPEATS, [files[src], _pad(tmp_path, 4, "Drums")])
    assert blk["signals"] == [] and _named(blk) == [("texture", ["Drums.wav"], 4)] and "Drums.wav" in line and "재지 않" in line


@pytest.mark.parametrize("n", [1, 2])
def test_drum_files_of_one_or_two_channels_in_phase_change_no_word(tmp_path, files, n):
    drums = _pad(tmp_path, 1, "drums") if n == 1 else wav(tmp_path / "two" / "drums.wav", sine(60, FIRST, FIRST + 8 * BAR, 0.05)[:, None] * [1, 0.8])
    assert _sum(REPEATS, [files["in phase"], drums]) == (None, [])
    blk, _ = _sum(REPEATS, [files["cancel"], drums])
    assert blk == _sum(REPEATS, [files["cancel"], _pad(tmp_path, 1, "drums")])[0] and "좌우 상쇄: 3·6마디" in blk["warning"]


def test_every_wide_file_is_named_with_its_own_channels(tmp_path, files):
    blk, (line,) = _sum(CHORDS, [files["in phase"], _pad(tmp_path, 4), _pad(tmp_path, 6, "six")], bass_stem_path=str(_pad(tmp_path, 6, "bass")))
    assert blk["signals"] == [] and _named(blk) == [("harmony", ["pad.wav"], 4), ("harmony", ["six.wav"], 6), ("bass", ["bass.wav"], 6)]
    assert "pad.wav(채널 4개), six.wav(채널 6개), bass.wav(채널 6개)" in line


def test_a_wide_file_counts_as_the_average_of_its_channels(tmp_path, files):
    """What a tool adds of it: the block of the pair is the same beside the file and beside its average."""
    x = np.stack([sine(69, FIRST, FIRST + 16, 0.3 * k) for k in (1.0, 0.6, 0.2, 0.2)], axis=1)       # hides A4, not D5
    wide, mean = wav(tmp_path / "wide.wav", x), wav(tmp_path / "mean.wav", x.mean(1))
    spans = stereo.grid_spans(GRID, 8)
    got, want = (stereo.cancelling([files["cancel"], p], [], spans, 24, 108, average=True) for p in (wide, mean))
    assert got == want and got["measures_at"] == [[D5, D5]]
    with pytest.raises(stereo.NotMeasured):                 # who asks for the measure itself is not told "nothing cancels"
        stereo.cancelling([files["cancel"], wide], [], spans, 24, 108)


@pytest.mark.parametrize("tool", stereo.TOOLS)
def test_every_block_says_what_the_tool_did_about_the_loss(tmp_path, files, cancelled, tool):
    assert cancelled(tool)[1]["stereo"]["handled"] == "warned"
    _, doc = run(tool, _wide(tmp_path, files, (0, 0, 1, 1)), "wide", tmp_path / "out")
    assert doc["stereo"]["handled"] == "warned"


# ---------------------------------------------------------------- the seconds measured are the seconds analysed

def _spans_of(monkeypatch):
    """What the tools ask ``cancelling`` to measure: [(files, spans)]."""
    seen, real = [], stereo.cancelling
    monkeypatch.setattr(stereo, "cancelling", lambda plus, minus, spans, *a, **k: (
        seen.append(([p.name for p in plus], list(spans))), real(plus, minus, spans, *a, **k))[1])
    return seen


def _union(spans):
    out = []
    for a, b in sorted((float(a), float(b)) for a, b in spans if b > a):
        if out and a <= out[-1][1] + 2e-3:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _same(spans, want, tol=2e-3):
    a, b = _union(spans), _union(want)
    assert len(a) == len(b) and np.abs(np.array(a) - np.array(b)).max() <= tol, (a, b)


START, WHOLE, OFFSET = 2.5, 6, 5                             # a lead-in, six whole bars (tool numbers 5 to 10), 1.2 s more
END = START + WHOLE * BAR + 1.2


@pytest.fixture(scope="module")
def awkward(tmp_path_factory):
    """Tones that cancel in the lead-in, in the third bar and in the unfinished last bar."""
    d = tmp_path_factory.mktemp("awkward")
    x = sum(sine(m, 0.1, END, 0.08, sec=END) for m in (48, 55))
    y = sum(sine(p, START + i * BAR, START + i * BAR + 1.9, sec=END) for i, p in enumerate([67, 64, 60, 67, 64, 72, 67]) if i != 2)
    z = sine(76, 0.2, 2.3, sec=END) + sine(69, START + 2 * BAR, START + 2 * BAR + 1.9, sec=END) + sine(74, END - 0.8, END, sec=END)
    return wav(d / "awkward.wav", np.stack([x + y + z, x + y - z], axis=1))


GRID_TOOLS = {"stem_melody_notes": (server.tool_stem_melody_notes, dict(method="salience"), True),
              "stem_bass_notes": (server.tool_stem_bass_notes, {}, True),
              "stem_chords": (server.tool_stem_chords, {}, False), "structure_repeats": (server.tool_structure_repeats, {}, False)}


@pytest.mark.parametrize("tool", list(GRID_TOOLS))
def test_a_grid_tool_measures_the_seconds_it_analyses(monkeypatch, awkward, tool):
    fn, kw, to_the_end = GRID_TOOLS[tool]
    seen = _spans_of(monkeypatch)
    doc = fn(str(awkward) if to_the_end else [str(awkward)], 120.0, START, measure_offset=OFFSET, **kw)["result"]
    (_, spans), = seen
    # number and second of every measure, and nothing before the first downbeat or after the last thing analysed
    assert [m for m, _, _ in spans] == list(range(OFFSET, OFFSET + WHOLE + to_the_end))
    assert all(a == pytest.approx(START + (m - OFFSET) * BAR) for m, a, _ in spans)
    _same([(a, min(b, END)) for _, a, b in spans], [(START, END if to_the_end else START + WHOLE * BAR)])
    if to_the_end:                       # the notes of the result: each inside the seconds of its own measure and the next
        at = {m: (a, b) for m, a, b in spans}
        assert doc["notes"] and all(at[int(n["pos"].split(":")[0])][0] - 0.07 <= n["sec"] <= at[int(n["pos"].split(":")[0])][1] for n in doc["notes"])
    else:
        assert doc["grid"]["measures"] == WHOLE
        if tool == "stem_chords":
            assert [m["measure"] for m in doc["measures"]] == [m for m, _, _ in spans]
    s, = doc["stereo"]["signals"]
    assert s["measures_at"] == [[7, 7]] + ([[11, 11]] if to_the_end else []) and "E5" not in s["strongest"]
    assert [m["bands"][0]["sec"] for m in s["measures"]] == pytest.approx([1.9, 0.8][:len(s["measures"])], abs=0.03)


def test_ridge_measures_the_whole_of_the_notes_it_reports(monkeypatch, files):
    """Notes that reach over from_sec or to_sec are analysed whole."""
    seen = _spans_of(monkeypatch)
    a, b = FIRST + 4 * BAR + 0.8, FIRST + 6 * BAR + 0.6       # inside the fifth and the seventh tone
    doc = server.tool_stem_melody_notes(str(files["cancel"]), 120.0, FIRST, method="ridge", from_sec=a, to_sec=b)["result"]
    (_, spans), = seen
    lo, hi = min(n["sec"] for n in doc["notes"]), max(n["sec_end"] for n in doc["notes"])
    assert lo < a - 0.5 and hi > b + 0.5
    _same([x[1:] for x in spans], [(min(a, lo), max(b, hi))])


# A recording of 12 s: the score plays 0.5 to 3.5 s, leaves 3.5 to 7.5 s out (the cut is in the middle of measure 2) and
# goes on to 12 s. What cancels: a tone left out, one after the cut, one held over the bar line from measure 3 to 4.
CUT = [(0.0, 3.0, 0.5), (3.0, 8.0, 4.5)]                    # render seconds from, to, recording less render
LEFT_OUT, AFTER, HELD = (76, 3.8, 7.3), (69, 7.5, 8.5), (74, 10.0, 11.0)
PLAIN = [(60, 0.5, 3.5), (64, 8.5, 10.0), (60, 11.0, 12.5)]
CUT_NOTES = [(0, 384, 60), (384, 288, 60), (672, 96, 69), (768, 288, 64), (1056, 192, 74), (1248, 288, 60)]  # the second runs over the cut


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    d = tmp_path_factory.mktemp("cut")
    x = sum(sine(m, 0.1, 12.9, 0.05, sec=13) for m in (48, 55)) + sum(sine(p, a, b, sec=13) for p, a, b in PLAIN)
    z = sum(sine(p, a, b, sec=13) for p, a, b in (LEFT_OUT, AFTER, HELD))
    meta = synth.meta_for(120, 4, wav="render.wav")

    def at(t, side):
        return next(round(o + t, 3) for a, b, o in CUT if a <= t + side * 1e-3 < b)
    ms = [{"measure": m["measure"], "render_start_sec": m["start_sec"], "render_end_sec": m["end_sec"],
           "orig_start_sec": at(m["start_sec"], 1), "orig_end_sec": at(m["end_sec"], -1), "beats_render": m["beats"],
           "beats_orig": [at(b, 1) for b in m["beats"]]} for m in meta["measures"]]
    al = {"schema": "mabiear.align/1", "offset_sec": 0.5, "tempo_ratio": 1.0, "mapping_used": "segments", "measures": ms, "beat_sec": 0.5,
          "confidence": {"level": "높음", "text": "", "warnings": []}, "repeat_ambiguous": False, "ratio_at_bound": False,
          "alternatives": [], "segment_candidates": [], "beat_repairs": {"count": 0, "share": 0.0, "beats": []},
          "segments": [{"render_from_sec": a, "render_to_sec": b, "offset_sec": o, "tempo_ratio": 1.0, "confidence": "높음",
                        "confidence_notes": []} for a, b, o in CUT]}
    return {"orig": str(wav(d / "orig.wav", np.stack([x + z, x - z], axis=1))),
            "render": str(wav(d / "render.wav", sum(sine(m, 0, 8, 0.1, sec=8) for m in (48, 55, 60)))),
            "meta": str(synth.write_json(d / "render.json", meta)), "align": str(synth.write_json(d / "a" / "align.json", al)),
            "notes": str(synth.write_json(d / "a" / "notes.json", {"track": 1, "part": "melody", "notes": [
                {"tick": t, "len": n, "pitch": p, "vel": 12, "sounding_pitch": p, "silent": False} for t, n, p in CUT_NOTES]}))}


def _by_measure(doc):
    s, = doc["stereo"]["signals"]
    return {m["measure"]: (m["bands"][0]["note"], m["bands"][0]["sec"], m["bands_total"]) for m in s["measures"]}


def test_chroma_compare_measures_the_seconds_it_analyses(tmp_path, monkeypatch, cut):
    seen = _spans_of(monkeypatch)
    res = server.tool_chroma_compare(cut["render"], cut["meta"], cut["orig"], cut["align"], out_dir=str(tmp_path), name="r")
    doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
    spans, = [s for f, s in seen if f == ["orig.wav"]]
    for m in doc["measures"]:             # each measure: the parts the result itself names
        parts = m.get("orig_parts") or [(m["beats"][0]["orig"][0], m["beats"][-1]["orig"][1])]
        _same([(a, b) for k, a, b in spans if k == m["measure"]], parts)
    assert _by_measure(doc) == {2: ("A4", pytest.approx(1.0, abs=0.03), 1), 3: ("D5", pytest.approx(0.5, abs=0.03), 1),
                                4: ("D5", pytest.approx(0.5, abs=0.03), 1)}
    rendered, = [s for f, s in seen if f == ["render.wav"]]
    _same([x[1:] for x in rendered], [(0.0, 8.0)])


def test_lead_check_measures_the_seconds_of_its_notes(tmp_path, monkeypatch, cut):
    seen = _spans_of(monkeypatch)
    res = server.tool_lead_check(cut["orig"], cut["notes"], source="stem", pyin=False, render_meta=cut["meta"],
                                 align_json=cut["align"], out_dir=str(tmp_path), name="r")
    doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
    (_, spans), = seen
    _same([x[1:] for x in spans], [(n["sec"], n["sec_end"]) for n in doc["notes"]])
    # the note over the cut ends there; the tone after it is judged where the next note is, the second half of a second
    assert _by_measure(doc) == {2: ("A4", pytest.approx(0.5, abs=0.05), 1), 3: ("D5", pytest.approx(0.5, abs=0.05), 1),
                                4: ("D5", pytest.approx(0.5, abs=0.05), 1)}


@pytest.mark.parametrize("off", [0.0, 0.05, -0.05])
def test_the_spans_of_notes_follow_cuts_bar_lines_and_the_time_correction(off):
    ms = [(m, (m - 1) * 384, 384, 96) for m in (1, 2, 3)]
    tmap = TickMap([Piece(np.array([0, 192]), np.array([0.0, 1.0]), 0.0), Piece(np.array([192, 1152]), np.array([3.0, 8.0]), 2.0)], ms, "align", {})
    def spans(*notes):
        return [(m, pytest.approx(a), pytest.approx(b)) for m, a, b in stereo.score_spans(
            tmap, [{"tick": t, "len": n, "time_offset_ms": int(1000 * off)} for t, n in notes])]
    assert spans((240, 96)) == [(1, 3.25 + off, 3.75 + off)]                    # after the cut in the bar
    assert spans((96, 192)) == [(1, 0.5 + off, 1.0 + off)]                      # over the cut: ends there
    assert spans((336, 480)) == [(1, 3.75 + off, 4.0 + off), (2, 4.0 + off, 6.0 + off), (3, 6.0 + off, 6.25 + off)]
    tmap.measures = [ms[0], ms[2]]                                              # measure 2 is not in the table
    assert spans((336, 480)) == [(1, 3.75 + off, 6.0 + off), (3, 6.0 + off, 6.25 + off)]
    tmap.measures = ms
    assert spans((192, 96), (240, 96), (0, 48)) == [(1, 0.0 + off, 0.25 + off), (1, 3.0 + off, 3.75 + off)]  # merged, in order


# ---------------------------------------------------------------- the measure itself

def look(d: Path, x, spans=None, lo=24, hi=108, sr=SR, **kw):
    p = d / "x.wav"
    synth.write_wav(p, np.asarray(x, np.float32), sr)
    return stereo.cancelling([p], [], spans or stereo.grid_spans(GRID, 8), lo, hi, **kw)


@pytest.mark.parametrize("phase, reported", [(90, False), (112, False), (128, True), (150, True)])
def test_the_limit_is_half_the_amplitude(tmp_path, phase, reported):
    got = look(tmp_path, tune({A4: phase}))
    assert (got is not None) == reported
    if reported:
        assert got["measures"][0]["bands"][0]["loss_db"] == pytest.approx(20 * np.log10(np.cos(np.deg2rad(phase / 2))), abs=0.5)


@pytest.mark.parametrize("alone", [False, True])
@pytest.mark.parametrize("sec, reported", [(0.02, False), (0.05, False), (0.125, True), (0.25, True), (0.6, True)])
def test_the_seconds_are_those_of_the_sound_wherever_it_starts(tmp_path, sec, reported, alone):
    """Eight places across one step of the analysis: a click or a blip is never a note, a 16th note always is."""
    x = np.stack([bed(), bed()], axis=1) * (not alone)
    starts = [FIRST + i * BAR + 0.7 + i * 0.0058 for i in range(8)]
    for a in starts:
        x += sine(69, a, a + sec)[:, None] * [1, -1]
    got = look(tmp_path, x)
    assert (got is not None) == reported
    if reported:
        assert got["measures_at"] == [[1, 8]]
        assert [m["bands"][0]["sec"] for m in got["measures"]] == pytest.approx([sec] * 8, abs=0.02)


@pytest.mark.parametrize("many, alone", [(False, True), (True, False)])
@pytest.mark.parametrize("sec, gap", [(0.025, 0.03), (0.025, 0.075), (0.04, 0.08), (0.05, 0.1), (0.05, 0.15), (0.06, 0.065),
                                      (0.12, 0.04), (0.15, 0.15), (0.3, 0.05)])
def test_the_silence_between_two_sounds_is_no_loss(tmp_path, sec, gap, many, alone):
    """Bursts at eight places across one step of the analysis: short ones do not add up to a sound, however many follow each
    other, and the seconds between two are not reported, neither in the sum nor when they alone are analysed."""
    n = min(12, int(1.6 / (sec + gap))) if many else 2
    x = np.stack([bed(), bed()], axis=1) * (not alone)
    silent = []
    for i in range(8):
        a = FIRST + i * BAR + 0.2 + i * 0.0058
        for k in range(n):
            x += sine(69, a + k * (sec + gap), a + k * (sec + gap) + sec)[:, None] * [1, -1]
        silent += [(i + 1, a + k * (sec + gap) + sec + 0.001, a + (k + 1) * (sec + gap) - 0.001) for k in range(n - 1)]
        silent += [(i + 1, a - 0.2, a - 0.001), (i + 1, a + n * (sec + gap) - gap + 0.001, FIRST + (i + 1) * BAR)]
    assert look(tmp_path, x, silent) is None
    got = look(tmp_path, x)
    if sec < 0.08:
        assert got is None
    else:
        assert got["measures_at"] == [[1, 8]]
        assert [m["bands"][0]["sec"] for m in got["measures"]] == pytest.approx([n * (sec - 0.01)] * 8, abs=0.01 * n)


def test_a_held_sound_has_no_more_seconds_than_its_measures(tmp_path):
    x = sine(69, FIRST, FIRST + 16)
    got = look(tmp_path, np.stack([x, -x], axis=1))
    assert [m["bands"][0]["sec"] for m in got["measures"]] == pytest.approx([2.0] * 8, abs=0.011)


@pytest.mark.parametrize("phase", [150, 180])
def test_a_loss_in_the_middle_of_a_sound_counts_from_its_start_to_its_end(tmp_path, phase):
    t = np.arange(len(bed())) / SR
    turned = sum((t > FIRST + i * BAR + 0.5 + i * 0.0058) & (t < FIRST + i * BAR + 1.3 + i * 0.0058) for i in range(8))
    x, y = (np.sin(2 * np.pi * 440 * t + np.deg2rad(phase) * turned * k) for k in (0, 1))
    got = look(tmp_path, 0.2 * np.stack([x, y], axis=1))
    assert [m["bands"][0]["sec"] for m in got["measures"]] == pytest.approx([0.8] * 8, abs=0.03)
    for sr in (22050, 44100):                       # a sound to the very end of the file
        x = sine(69, 0.4, 9, sec=2.95, sr=sr)
        end = look(tmp_path, np.stack([x, -x], axis=1), [(1, 0, 2), (2, 2, 4)], sr=sr)["measures"][1]
        assert end["bands"][0]["sec"] == pytest.approx(0.95, abs=0.02)


def test_staccato_counts_the_sound_and_not_the_rests(tmp_path):
    x = sum(sine(69, FIRST + k * 0.5, FIRST + k * 0.5 + 0.25) for k in range(32))
    got = look(tmp_path, np.stack([bed() + x, bed() - x], axis=1))
    assert [m["bands"][0]["sec"] for m in got["measures"]] == pytest.approx([1.0] * 8, abs=0.1)


def test_a_decaying_note_struck_again_has_not_ended(tmp_path):
    t = np.arange(len(bed())) / SR
    x = sine(69, FIRST, FIRST + 16, 0.3) * np.exp(-4 * ((t - FIRST) % 0.5))                 # 17 dB down before the next
    got = look(tmp_path, np.stack([x, -x], axis=1))
    assert [m["bands"][0]["sec"] for m in got["measures"]] == pytest.approx([2.0] * 8, abs=0.05)


@pytest.mark.parametrize("lower", [50, 57, 69, 81])
def test_a_centred_tone_a_semitone_away_does_not_hide_the_loss(tmp_path, lower):
    a = FIRST + 2 * BAR
    x = np.stack([bed(), bed()], axis=1) + sine(lower + 1, a, a + 4)[:, None] + sine(lower, a, a + 4)[:, None] * [1, -1]
    got = look(tmp_path, x)
    assert got["measures_at"] == [[3, 4]] and got["strongest"] == [name(lower)]
    assert all(m["bands"][0]["loss_db"] < -7 and m["bands"][0]["sec"] == pytest.approx(2.0, abs=0.05) for m in got["measures"])


def test_low_names_are_said_to_be_bands_that_may_hold_noise(tmp_path):
    """Rumble that differs between the sides cancels in places and is reported by the names of its bands: in the same line."""
    n, f = len(bed()), np.fft.rfftfreq(len(bed()), 1 / SR)
    rumble = np.fft.irfft(np.fft.rfft(np.random.default_rng(7).standard_normal((n, 2)), axis=0) * ((f > 32) & (f < 95))[:, None], n, axis=0)
    for x, low in ((rumble * 0.1 / np.abs(rumble).max(), True), (tune(CANCEL), False)):
        p = wav(tmp_path / f"{low}.wav", x)
        blk = stereo.block([dict(name="stem", plus=[p], spans=stereo.grid_spans(GRID, 8), lo=24, hi=108)])
        assert ("저음 잡음일 수도 있다" in blk["warning"]) == low and stereo.line(blk).count("\n") == 1
        assert "frequency bands, not of detected notes" in blk["limit"]["meaning"]


def test_unrelated_channels_are_not_cancellation(tmp_path):
    rng = np.random.default_rng(2)
    n = len(bed())
    assert look(tmp_path, rng.standard_normal((n, 2)) * 0.05) is None                    # noise
    assert look(tmp_path, np.stack([bed(), sine(69, FIRST, FIRST + 16)], axis=1)) is None    # another line on each side
    assert look(tmp_path, np.stack([sine(68, FIRST, FIRST + 16), sine(69, FIRST, FIRST + 16)], axis=1)) is None  # a semitone apart


def test_a_voice_with_vibrato_stays_one_region(tmp_path):
    t = np.arange(len(bed())) / SR
    v = 0.2 * np.sin(2 * np.pi * np.cumsum(hz(69 + 0.8 * np.sin(2 * np.pi * 5.5 * t))) / SR)
    got = look(tmp_path, np.stack([bed() + v, bed() - v], axis=1))
    assert got["measures_total"] == 8 and all(m["bands"][0]["sec"] > 1.8 for m in got["measures"])


def test_silence_and_sound_under_the_loud_parts_are_left_alone(tmp_path):
    x = np.stack([bed(), bed()], axis=1)
    faint = sine(69, FIRST, FIRST + 16, 0.002)
    assert look(tmp_path, x + faint[:, None] * [1, -1]) is None
    assert look(tmp_path, np.zeros((len(x), 2))) is None


def test_files_are_summed_channel_by_channel(tmp_path):
    tone = sine(69, FIRST, FIRST + 4)
    pair = wav(tmp_path / "pair.wav", np.stack([bed() + tone, bed() - tone], axis=1))
    mono = wav(tmp_path / "mono.wav", bed())
    half = synth.write_wav(tmp_path / "half.wav", np.stack([sine(69, FIRST, FIRST + 4, sr=44100)] * 2, axis=1).astype(np.float32), 44100)
    spans = stereo.grid_spans(GRID, 8)
    assert stereo.cancelling([pair, mono], [], spans, 24, 108)["measures_at"] == [[1, 2]]
    assert stereo.cancelling([mono], [pair], spans, 24, 108)["measures_at"] == [[1, 2]]
    assert stereo.cancelling([pair, half], [], spans, 24, 108) is None      # +2 left, 0 right: one side only
    assert stereo.cancelling([mono, mono], [], spans, 24, 108) is None


def test_the_order_of_the_files_changes_nothing(tmp_path):
    """The top of the range is above what an 8 kHz file can hold: the first file must not set the limit."""
    n, m = int(16.5 * 44100), 107.8
    pair = synth.write_wav(tmp_path / "pair.wav", (sine(m, FIRST, FIRST + 4, sr=44100)[:n, None] * [1, -1]).astype(np.float32), 44100)
    low = synth.write_wav(tmp_path / "low.wav", sine(48, FIRST, FIRST + 16, 0.08, sr=8000).astype(np.float32), 8000)
    spans = stereo.grid_spans(GRID, 8)
    a, b = (stereo.cancelling(x, [], spans, 24, 108) for x in ([pair, low], [low, pair]))
    assert a["measures_at"] == b["measures_at"] == [[1, 2]] and a["strongest"] == b["strongest"] == ["C8"]
    assert stereo.cancelling([low], [pair], spans, 24, 108)["measures_at"] == [[1, 2]]
    res = server.tool_stem_chords([str(low), str(pair)], 120.0, FIRST)["result"]
    assert res["stereo"]["signals"][0]["measures_at"] == [[1, 2]]


def test_the_same_seconds_may_serve_two_measures(tmp_path):
    a = FIRST + (A4 - 1) * BAR
    got = look(tmp_path, tune(CANCEL), spans=[(1, 0.5, 2.5), (5, a, a + BAR), (9, a, a + BAR)])
    assert got["measures_at"] == [[5, 5], [9, 9]]


def test_lists_are_capped_and_the_totals_are_not(tmp_path, monkeypatch):
    monkeypatch.setattr(stereo, "MAX_MEASURES", 3)
    x = sum(sine(m, FIRST, FIRST + 16, 0.05) for m in (50, 57, 62, 66, 69, 74))
    got = look(tmp_path, np.stack([x, -x], axis=1))
    assert got["measures_total"] == 8 and len(got["measures"]) == 3 and got["affected_pct"] > 95
    assert all(m["bands_total"] == 6 and len(m["bands"]) == stereo.MAX_BANDS for m in got["measures"])
