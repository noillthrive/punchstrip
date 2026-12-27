"""align at the end of the music: bars that are soft but still sound are placed by running the map on, and marked; bars without
sound stay unplaced. The path and the bars it places are the same either way."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import synth
from test_align_lead_in import BAR, CHORDS

from mabiear import align, server

BARS = 8                                                        # of music, before the end


def music() -> np.ndarray:
    """The last note ends a fifth of a second before the bar line, so that no level frame of the next bar hears it."""
    y = synth.song([CHORDS[i % 4] for i in range(BARS)], 120)
    y[-int(0.2 * synth.SR):] = 0
    return y


def tail(*levels, bar=BAR) -> np.ndarray:
    """One bar of the last chord per level (dB from the music; None = silence)."""
    return np.concatenate([synth.silence(0), *(synth.silence(bar) if x is None else synth.chord_beats(CHORDS[3], 4, bar / 4) * 10 ** (x / 20)
                                               for x in levels)])


def run(tmp_path, render, record=None, after=3.0, name="r", mapping="auto", sr=synth.SR, **kw):
    """Aligns eight bars of music and a tail to a recording of the same at the same tempo, three seconds in."""
    record = render if record is None else record
    n = BARS + render.size / synth.SR / BAR
    d = tmp_path / name
    wav = synth.write_wav(d / "in" / "r.wav", np.concatenate([music(), render]))
    orig = synth.write_wav(d / "in" / "o.wav", np.concatenate([synth.silence(3), music(), record, synth.silence(after)]))
    meta = synth.write_json(d / "in" / "r.json", synth.meta_for(120, round(n), wav=str(wav)))
    res = server.tool_align(str(wav), str(meta), str(orig), mapping=mapping, out_dir=str(d / "out"), **kw)
    doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
    return res, doc, np.array([1000 * (m["orig_start_sec"] - 3 - BAR * i) for i, m in enumerate(doc["measures"])])


def after(doc):
    return doc.get("not_placed", {}).get("after", []), doc.get("extrapolated", {}).get("measures", [])


@pytest.mark.parametrize("ratio", [(0.9, 1.1), None], ids=["range", "free"])
@pytest.mark.parametrize("mapping", ["auto", "path"])
def test_a_soft_ending_is_placed_and_marked(tmp_path, mapping, ratio):
    res, doc, off = run(tmp_path, tail(-34, -38, None), mapping=mapping, tempo_ratio_range=ratio)
    assert after(doc) == ([11], [9, 10]) and np.abs(off).max() < 60, off.round()
    note = doc["extrapolated"]
    assert note["render_sec"] == [16.0, 20.0] and note["text"].startswith(align.bars_text([9, 10]) + "마디는"), note
    assert "정렬을 연장해 원곡 시각을 추정했다" in note["text"] and "먼저 들어 본다" in note["text"] and "작아" not in note["text"]
    assert res["summary"]["extrapolated"] == note and res["summary_text"].count(note["text"]) == 1
    assert ", 10마디 끝 = 원곡" in res["summary_text"].splitlines()[0]
    assert doc["not_placed"]["text"].startswith("11마디는 원곡에 놓지 않았다: 곡의 음악이 없는 마디")
    assert doc["path"][-1][0] <= BAR * BARS + 1e-6               # the path itself ends with the music


@pytest.mark.parametrize("mapping", ["auto", "path"])
def test_only_the_names_of_the_bars_change(tmp_path, monkeypatch, mapping):
    """The same render, taken to be silent after the music: path, line, every time and the confidence stay as they are."""
    a = run(tmp_path, tail(-34, -38, None), name="a", mapping=mapping)[1]
    monkeypatch.setattr(align, "sounding_end", lambda wav, meta, j: j)
    b = run(tmp_path, tail(-34, -38, None), name="b", mapping=mapping)[1]
    assert after(a) == ([11], [9, 10]) and after(b) == ([9, 10, 11], [])
    own = {"not_placed", "extrapolated", "timing_sec", "inputs", "generated_at", "summary_text"}
    assert {k for k in {*a, *b} - own if a.get(k) != b.get(k)} <= {"created_at", "stereo"}


def test_a_silent_tail_is_not_placed(tmp_path):
    res, doc, _ = run(tmp_path, tail(None, None))
    assert after(doc) == ([9, 10], []) and "extrapolated" not in doc and "extrapolated" not in res["summary"]


def test_where_the_end_is(tmp_path):
    """The last bar that sounds, whatever lies between; 45 dB under the loudest second of the render, never under -60 dBFS."""
    assert after(run(tmp_path, tail(-34, None, -40, None), name="between")[1]) == ([12], [9, 10, 11])
    assert after(run(tmp_path, tail(-38, -49), name="under")[1]) == ([10], [9])
    meta, quiet = synth.meta_for(120, BARS + 2), 0.01
    y = np.concatenate([music(), tail(-31, -36)])
    assert align.sounding_end(synth.write_wav(tmp_path / "loud.wav", y), meta, BARS - 1) == BARS + 1
    assert align.sounding_end(synth.write_wav(tmp_path / "quiet.wav", y * quiet), meta, BARS - 1) == BARS - 1


def test_a_click_is_no_ending(tmp_path):
    """Two blocks of a tenth of a second in a row, counted from the bar line; one is a click or a stray hit."""
    meta = synth.meta_for(120, BARS + 1)
    for blocks, want in ((1, BARS - 1), (2, BARS)):
        for channels in (1, 2):
            t = tail(-30)
            t[:int(0.5 * synth.SR)] = 0
            t[int((0.5 + 0.1 * blocks) * synth.SR):] = 0
            y = np.concatenate([music(), t])
            wav = synth.write_wav(tmp_path / f"{blocks}{channels}.wav", y if channels == 1 else np.stack([y, y], axis=1))
            assert align.sounding_end(wav, meta, BARS - 1) == want, (blocks, channels)


def test_a_tail_in_the_render_only(tmp_path):
    """The arrangement rings on where the recording is silent: placed and marked, for that difference is what a comparison is
    there to show. The other way round the render has nothing to compare."""
    assert after(run(tmp_path, tail(-34, -38), tail(None, None), name="render")[1]) == ([], [9, 10])
    assert after(run(tmp_path, tail(None, None), tail(-34, -38), name="recording")[1]) == ([9, 10], [])


def test_a_recording_that_ends_first(tmp_path):
    """Bars that sound in the render but begin after the last second of the recording are named as that, not as bars without music."""
    res, doc, _ = run(tmp_path, tail(-34, -36, -38, None), tail(-34)[:int(1.5 * synth.SR)], after=0.0)
    assert after(doc) == ([12], [9]) and doc["outside_recording"] == {"measures": [[10, 11]]}
    assert "녹음 밖이라" in res["summary_text"]


def test_a_line_asked_for_and_a_given_segment_place_every_bar(tmp_path):
    _, doc, off = run(tmp_path, tail(-34, None), name="line", mapping="linear")
    assert after(doc) == ([], []) and np.abs(off).max() < 20
    _, doc, _ = run(tmp_path, tail(-34, -36, None), name="segment", segments=[{"render_from_sec": 0.0, "render_to_sec": BAR * 9}])
    assert doc["mapping_used"] == "segments" and after(doc) == ([11], [10])


def test_what_the_other_tools_say_of_it(tmp_path):
    _, doc, _ = run(tmp_path, tail(-34, -38, None))
    said = align.align_doubts(doc, [8, 9, 10])
    assert said["extrapolated"] == [9, 10] and "not_placed" not in said
    assert len([w for w in said["warnings"] if "추정값이다" in w and "듣고 비교한다" in w]) == 1 and "뜻이 없다" not in " ".join(said["warnings"])
    assert "extrapolated" not in align.align_doubts(doc, [1, 8])
    said = align.align_doubts(doc, [11])
    assert said["not_placed"] == [11] and "뜻이 없다" in " ".join(said["warnings"])
    # a file from before the field reads as it did
    old = {**doc, "not_placed": {**doc["not_placed"], "after": [9, 10, 11]}}
    del old["extrapolated"]
    assert align.align_doubts(old, [9])["not_placed"] == [9] and "extrapolated" not in align.align_doubts(old, [9])
