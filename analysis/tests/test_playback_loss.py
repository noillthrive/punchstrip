"""The tools that write a mono file to listen to (phone_version, excerpt_ab): a sound in opposite phase between the channels is not
in that file, and the reply says where; the files themselves are the same with and without the word (synthetic audio only)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

import synth
from mabiear import io, listen, server, stereo

SR = synth.SR
FIRST, BAR, BARS = 0.5, 2.0, 8                                      # 4/4 at 120 bpm
SEC = FIRST + BARS * BAR + 0.5
GONE = (3, 6)                                                       # the bars in which the tone cancels
SIGN = {2: [1, -1], 4: [1, -1, 1, -1]}                              # channels -> the tone's sign in each: their mean is silence


def tone(hz: float, amp: float, bars=range(1, BARS + 1)) -> np.ndarray:
    t = np.arange(int(SEC * SR)) / SR
    env = sum(np.clip(np.minimum(t - a, a + 1.9 - t) / 0.01, 0, 1) for a in (FIRST + (m - 1) * BAR for m in bars))
    return amp * env * np.sin(2 * np.pi * hz * t)


def clean(n: int, hz: float = 330.0) -> np.ndarray:
    """n channels in phase at different levels."""
    return np.stack([tone(hz, 0.12 * 0.9 ** c) for c in range(n)], axis=1).astype(np.float32)


def cancelled(n: int = 2) -> np.ndarray:
    """The same with an A4 in the bars GONE that the mean of the channels does not hold."""
    return clean(n) + np.stack([s * tone(440.0, 0.2, GONE) for s in SIGN[n]], axis=1).astype(np.float32)


@pytest.fixture()
def put(tmp_path):
    return lambda name, x: synth.write_wav(tmp_path / "in" / f"{name}.wav", x)


def said(res) -> list[str]:
    return [x for x in res["summary_text"].splitlines() if "좌우 상쇄" in x]


# ---------------------------------------------------------------- phone_version

def test_a_phone_file_says_what_the_mono_fold_loses(put, tmp_path):
    res = server.tool_phone_version(str(put("song", cancelled())), out=str(tmp_path / "p.wav"))
    line, = said(res)
    blk = res["summary"]["stereo"]
    # bars 3 and 6 are the seconds 4.5 to 6.4 and 10.5 to 12.4
    assert line == f"경고: {blk['warning']}" and "좌우 상쇄: 0:04–0:07·0:10–0:13 A4 부근" in line and "마디" not in line
    assert "이 도구가 듣는" not in line and "스테레오로도 들어 본다" in line
    assert blk["handled"] == "warned" and blk["signals"][0]["seconds_at"] == [[4, 7], [10, 13]]
    assert not {"measures", "measures_at", "measures_total"} & set(blk["signals"][0])


def test_the_seconds_read_as_on_a_player():
    assert [stereo._clock(s) for s in (0, 59, 60, 64, 3661)] == ["0:00", "0:59", "1:00", "1:04", "61:01"]


@pytest.mark.parametrize("x", [clean(2), np.repeat(clean(1), 2, axis=1), clean(1)[:, 0],
                               np.stack([tone(440, 0.2), 0 * tone(440, 0.2)], axis=1)], ids=["in phase", "the same", "mono", "one side"])
def test_a_phone_file_that_loses_nothing_gets_no_word(put, tmp_path, x):
    res = server.tool_phone_version(str(put("song", x)), out=str(tmp_path / "p.wav"))
    assert "stereo" not in res["summary"] and not said(res)


def test_a_phone_file_of_four_channels_is_called_not_measured(put, tmp_path):
    res = server.tool_phone_version(str(put("song", cancelled(4))), out=str(tmp_path / "p.wav"))
    line, = said(res)
    blk = res["summary"]["stereo"]
    assert "재지 않" in line and "song.wav" in line and "4" in line
    assert blk["signals"] == [] and [(x["files"], x["channels"]) for x in blk["not_measured"]] == [(["song.wav"], 4)]


# ---------------------------------------------------------------- excerpt_ab

GRID = {"bpm": 120, "measure1_sec": FIRST}


def excerpt(put, tmp_path, a, b, measures, **kw):
    return server.tool_excerpt_ab(str(put("a", a)), str(put("b", b)), measures, grid=GRID, render_offset_sec=FIRST,
                                  **{"out_dir": str(tmp_path / "out"), "name_prefix": "x", **kw})


def test_a_phone_excerpt_says_which_side_and_measure_lose_a_sound(put, tmp_path):
    res = excerpt(put, tmp_path, clean(1)[:, 0], cancelled(), [[2, 4], [8, 8]])
    line, = said(res)
    blk = res["summary"]["stereo"]
    assert line == f"경고: {blk['warning']}" and "B 원곡 3마디 A4" in line and "A 렌더" not in line and "6마디" not in line
    assert [(s["signal"], s["measures_at"]) for s in blk["signals"]] == [("B 원곡", [[3, 3]])] and blk["handled"] == "warned"
    # the lead-in and the tail are in the file too, and belong to the first and the last measure of the excerpt
    near = excerpt(put, tmp_path, cancelled(), clean(2), [[4, 5]], overwrite=True)["summary"]["stereo"]["signals"]
    assert [(s["signal"], s["measures_at"]) for s in near] == [("A 렌더", [[4, 5]])]


def test_an_excerpt_without_a_mono_fold_or_a_loss_gets_no_word(put, tmp_path):
    for kw in (dict(phone=False), dict(phone=False, join="only"), dict(phone=True, write_b=False)):
        res = excerpt(put, tmp_path, clean(2), cancelled(), [[2, 4]], overwrite=True, **kw)
        assert "stereo" not in res["summary"] and not said(res), kw
    assert not said(excerpt(put, tmp_path, clean(2), cancelled(), [[8, 8]], overwrite=True))


def test_a_joined_file_that_becomes_mono_says_so(put, tmp_path):
    """Two sides with 2 and 4 channels are joined as mono, also in the original format: the pair is measured, the other named."""
    res = excerpt(put, tmp_path, cancelled(), clean(4), [[2, 4]], phone=False, join="only")
    line, = said(res)
    assert io.probe(Path(res["summary"]["joined"]["path"]))["channels"] == 1 and "A 렌더 3마디 A4" in line and "b.wav" in line


# ---------------------------------------------------------------- the files

def test_the_word_changes_nothing_in_the_files(put, tmp_path, monkeypatch):
    def everything(d):
        p = server.tool_phone_version(str(put("song", cancelled())), out=str(tmp_path / d / "p.wav"))
        x = excerpt(put, tmp_path, cancelled(), cancelled(), [[2, 4], [6, 6]], out_dir=str(tmp_path / d / "cut"), join="also", overwrite=True)
        for res in (p, x):
            res["summary"].pop("stereo", None)
            res["summary_text"] = "\n".join(s for s in res["summary_text"].splitlines() if "좌우 상쇄" not in s)
        files = {q.name: q.read_bytes() for q in sorted((tmp_path / d).rglob("*.wav"))}
        return files, repr([p, x]).replace(repr(str(tmp_path / d))[1:-1], "")
    with_word = everything("a")
    monkeypatch.setattr(listen, "mono_loss", lambda *a, **k: None)
    assert everything("b") == with_word and len(with_word[0]) == 6
