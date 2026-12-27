"""stems.bass_notes_sec (the notes of a bass stem in seconds): where left and right cancel in the average it reads, the seconds are
reported as open (``stereo.unresolved_sec``); the notes, the frames and the settings are the same with and without that."""
from __future__ import annotations

import numpy as np
import pytest

import synth
from mabiear import server, stems, stereo

SR, BAR, BARS, STEP, LEN = 22050, 2.0, 5, 0.5, 0.45                 # 4/4 at 120 bpm, a note on every beat
SEC = BARS * BAR
ROOTS = (33, 38, 40, 36, 33)
OPEN = 3                                                            # the bar (from 0) whose right channel is turned: 6 to 8 s


def line(bars=range(BARS)) -> np.ndarray:
    y, u = np.zeros(int(SEC * SR)), np.arange(int(LEN * SR)) / SR
    env = np.minimum(1, np.minimum(u, LEN - u) / 0.01) * np.exp(-1.2 * u)
    for b in bars:
        for k in range(4):
            i, f = int((b * BAR + k * STEP) * SR), 440 * 2 ** ((ROOTS[b] - 69) / 12)
            y[i:i + u.size] += 0.2 * env * sum(g * np.sin(2 * np.pi * f * (h + 1) * u) for h, g in enumerate((1, 0.5, 0.33, 0.2)))
    return y


def turned(bars=(OPEN,)) -> np.ndarray:
    y = line()
    s = np.ones(y.size)
    for b in bars:
        s[int(b * BAR * SR):int((b + 1) * BAR * SR)] = -1
    return np.stack([y, y * s], axis=1)


def noise(seed: int) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal(int(SEC * SR)) * line().std()


@pytest.fixture()
def put(tmp_path):
    return lambda x: str(synth.write_wav(tmp_path / "in" / "bass.wav", np.asarray(x, np.float32), SR))


def notes_of(bars) -> list[tuple[float, float]]:
    return [(b * BAR + k * STEP, b * BAR + k * STEP + LEN) for b in bars for k in range(4)]


@pytest.mark.parametrize("bars", [(OPEN,), (0, 2), tuple(range(BARS))], ids=["one bar", "two bars", "all"])
def test_the_seconds_that_cancel_are_reported_as_open(put, bars):
    blk = stems.bass_notes_sec(put(turned(bars)))["stereo"]
    assert blk["handled"] == "warned" and blk["read_sec"] == [] and "not_measured" not in blk
    want = notes_of(bars)
    assert len(blk["unresolved_sec"]) == len(want)
    for (a, b), (c, d) in zip(blk["unresolved_sec"], want):         # the whole note, at most half a slot more at each end
        assert c - stereo.SLOT_SEC / 2 - 0.02 <= a <= c + 0.02 and d - 0.02 <= b <= d + stereo.SLOT_SEC / 2 + 0.02
    s, = blk["signals"]
    assert s["signal"] == "stem" and s["files"] == ["bass.wav"] and s["range_midi"] == [23, 83] and s["affected_pct"] > 10
    assert not {"measures", "measures_at", "measures_total"} & set(s)


def test_the_warning_names_seconds_and_no_measures(put):
    text = stems.bass_notes_sec(put(turned()))["stereo"]["warning"]
    assert text.startswith("좌우 상쇄: 6.0–") and "초 C2" in text and "마디" not in text and "들어 본다" in text


@pytest.mark.parametrize("x", [
    line(), np.stack([line()] * 2, axis=1), np.stack([line(), 0 * line()], axis=1),
    np.stack([line() + 0.03 * noise(1), 0.8 * line() + 0.03 * noise(2)], axis=1),
    np.stack([line() + 0.3 * noise(3), line() - 0.3 * noise(3)], axis=1), np.zeros((int(SEC * SR), 2))],
    ids=["mono", "the same", "one side", "ordinary", "residue", "silence"])
def test_sound_the_average_keeps_leaves_nothing_open(put, x):
    assert "stereo" not in stems.bass_notes_sec(put(x))


@pytest.mark.parametrize("bars", [(OPEN,), tuple(range(BARS))], ids=["one bar", "all"])
def test_the_block_changes_nothing_else(put, monkeypatch, bars):
    p = put(turned(bars))
    got = stems.bass_notes_sec(p)
    assert got.pop("stereo")
    monkeypatch.setattr(stereo, "open_block", lambda *a: None)
    assert stems.bass_notes_sec(p) == got and set(got) == {"notes", "frames", "pyin"}


def test_the_tool_with_measures_reports_the_same_place(put):
    p = put(turned((1, OPEN)))
    s, = server.tool_stem_bass_notes(p, 120.0, 0.0)["result"]["stereo"]["signals"]
    seconds = stems.bass_notes_sec(p)["stereo"]["unresolved_sec"]
    assert s["measures_at"] == [[2, 2], [4, 4]] and sorted({int(a / BAR + 0.05) + 1 for a, _ in seconds}) == [2, 4]


def test_a_sound_to_the_end_of_the_file_is_open_to_the_end(put):
    x = turned((BARS - 1,))[:int((SEC - 0.2) * SR)]
    assert stems.bass_notes_sec(put(x))["stereo"]["unresolved_sec"][-1][1] == pytest.approx(SEC - 0.2, abs=0.011)


def test_a_held_sound_is_one_span(put):
    t = np.arange(int(SEC * SR)) / SR
    x = 0.2 * np.sin(2 * np.pi * 65.41 * t)
    assert stems.bass_notes_sec(put(np.stack([x, -x], axis=1)))["stereo"]["unresolved_sec"] == [[0.0, SEC]]


def test_only_the_pitches_that_are_searched_count(put):
    t = np.arange(int(SEC * SR)) / SR
    high = 0.1 * np.sin(2 * np.pi * 2093 * t)                       # C7, over an octave above the highest note
    p = put(np.stack([line() + high, line() - high], axis=1))
    assert "stereo" not in stems.bass_notes_sec(p) and stems.bass_notes_sec(p, 23, 84)["stereo"]["unresolved_sec"]


def test_more_than_two_channels_are_called_not_measured(put):
    x = turned()
    blk = stems.bass_notes_sec(put(np.concatenate([x, x], axis=1)))["stereo"]
    assert blk["signals"] == blk["read_sec"] == blk["unresolved_sec"] == [] and blk["handled"] == "warned"
    assert [(s["files"], s["channels"]) for s in blk["not_measured"]] == [(["bass.wav"], 4)] and "재지 않" in blk["warning"]
