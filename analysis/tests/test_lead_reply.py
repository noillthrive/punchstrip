"""lead_check answers in short unless asked: how many, where to listen first, the files. Nothing is lost: the files are the same."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import synth

from mabiear import server

BARS = 24
STEPS = (67, 69, 71, 72)
WRONG = tuple(range(5, 96, 7))                      # indices of the notes the score has wrong: 13, more than the reply lists


@pytest.fixture(scope="module")
def long_line(tmp_path_factory):
    """24 bars of quarters sung as written, but for the planted notes."""
    d = tmp_path_factory.mktemp("long")
    sung = [(i, 1, STEPS[i % 4]) for i in range(4 * BARS)]
    wav = synth.write_wav(d / "in" / "v.wav", synth.vocal_stem(sung))
    notes = [{"tick": 96 * i, "len": 96, "pitch": p + (3 if i in WRONG else 0), "vel": 12, "pos": f"{i // 4 + 1}:{i % 4 + 1}:0"}
             for i, _, p in sung]
    nj = synth.write_json(d / "notes.json", {"notes": notes})

    def run(name, source="stem", **kw):
        r = server._run("lead_check", lambda: server.tool_lead_check(
            str(wav), str(nj), source=source, pyin=False, bpm=120.0, first_downbeat_sec=0.5, out_dir=str(d / name), name="v", **kw))
        text = r.content[0].text
        return json.loads(text), len(text), json.loads((d / name / "v_leadcheck.json").read_text(encoding="utf-8"))

    return run


def test_the_short_reply(long_line):
    short, n_short, doc_short = long_line("short", detail=False)
    full, n_full, doc_full = long_line("full", detail=True)
    s, f = short["summary"], full["summary"]
    gone = {"sections", "wrong", "uncertain"}
    assert set(s) == set(f) - gone | {"listen", "omitted"}
    for k in ("counts", "transcription", "warnings", "alignment"):
        assert s[k] == f[k], k
    assert set(f["timing"]) - set(s["timing"]) == {"not_measured_at", "outside_recording_at", "offset_groups", "limit_ms"}
    assert all(f["timing"][k] == v for k, v in s["timing"].items())
    assert set(f["analysis"]) - set(s["analysis"]) == {"side_k_fit_scores", "voiced_pct"}
    assert set(s["analysis"]["time_offset"]) == {"global_offset_ms", "at_search_edge"}
    assert "detail: true" in s["omitted"]["how"] and gone < set(s["omitted"])
    assert n_short < 3000 and n_short < n_full / 2, (n_short, n_full)
    assert Path(s["md_path"]).exists() and Path(short["out_path"]).exists()
    # the wrong notes the reply names are wrong notes of the file, the most certain ones; the count says how many there are
    assert f["counts"]["wrong"] == len(f["wrong"]) > len(s["listen"]["wrong"]) == 10
    sure = {x["pos"]: x["confidence"] for x in f["wrong"]}
    named = [x["pos"] for x in s["listen"]["wrong"]]
    assert min(sure[p] for p in named) >= max(v for p, v in sure.items() if p not in named)
    # the files hold all of it, whichever reply was asked for
    for doc in (doc_short, doc_full):
        for k in ("created_at", "timing_sec", "summary_text"):
            doc.pop(k)
    assert doc_short == doc_full and len(doc_full["summary"]["sections"]) == 3


def test_a_mix_has_a_short_reply_too(long_line):
    s = long_line("mix", source="mix", detail=False)[0]["summary"]
    assert s["timing"]["measured"] is False and s["listen"]["timing"] == [] and "timing" not in s["omitted"]


def test_a_client_gets_the_short_reply_unless_it_asks(monkeypatch):
    import asyncio
    import inspect

    got, given = [], inspect.signature(server.tool_lead_check)
    monkeypatch.setattr(server, "tool_lead_check", lambda *a, **kw: got.append(given.bind(*a, **kw).arguments["detail"]) or {})
    srv = server.build_server()
    for kw in ({}, {"detail": True}, {"mode": "accompaniment"}):
        asyncio.run(srv.call_tool("lead_check", {"original_audio": "C:/a.wav", "notes_json": "C:/n.json", **kw}))
    assert got == [False, True, False]


@pytest.mark.parametrize("bad", ["true", 1])
def test_detail_is_true_or_false(long_line, tmp_path, bad):
    wav = synth.write_wav(tmp_path / "in" / "a.wav", synth.vocal_stem([(0, 1, 67)]))
    nj = synth.write_json(tmp_path / "n.json", {"notes": [{"tick": 0, "len": 96, "pitch": 67}]})
    with pytest.raises(server.EarError) as e:
        server.tool_lead_check(str(wav), str(nj), source="stem", bpm=120.0, first_downbeat_sec=0.5, out_dir=str(tmp_path / "o"), detail=bad)
    assert e.value.code == "BAD_ARGUMENT" and not (tmp_path / "o").exists()
