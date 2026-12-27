"""The limit of the two-channel measure is an argument: the tools pass none and get 6 dB, a caller that wants only the stronger
losses names its own, and no call depends on what another one asked for (synthetic audio only)."""
from __future__ import annotations

import inspect

import numpy as np
import pytest

import synth
from mabiear import stereo

SR = synth.SR
SPANS = [(m, 2.0 * (m - 1), 2.0 * m) for m in range(1, 9)]
WEAK, STRONG = 3, 6                                         # the measures whose tone loses 8 dB and 14 dB


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    """A held tone alike in both channels, and in two of eight measures one that the average weakens. -> (path, samples)"""
    t = np.arange(16 * SR) / SR
    y = np.repeat(0.1 * np.sin(2 * np.pi * 262 * t)[:, None], 2, 1)
    for m, db in ((WEAK, 8), (STRONG, 14)):
        at, mid = t - 2.0 * (m - 1) - 0.3, 10 ** (-db / 20)
        x = 0.1 * np.sin(2 * np.pi * 392 * t) * np.clip(np.minimum(at, 1.4 - at) / 0.01, 0, 1)
        y = y + x[:, None] * (mid + np.sqrt(1 - mid ** 2) * np.array([1, -1]))
    return synth.write_wav(tmp_path_factory.mktemp("pair") / "x.wav", y.astype(np.float32))


def look(p, **kw):
    return stereo.cancelling([p], [], SPANS, 24, 108, **kw)


def test_a_higher_limit_leaves_the_stronger_loss(pair):
    own, strong = look(pair), look(pair, loss_db=12.0)
    assert own["measures_at"] == [[WEAK, WEAK], [STRONG, STRONG]] and strong["measures_at"] == [[STRONG, STRONG]]
    assert [b["loss_db"] for m in own["measures"] for b in m["bands"]] == pytest.approx([-8, -14], abs=0.3)
    assert strong["measures"] == own["measures"][1:] and 0 < strong["affected_pct"] < own["affected_pct"]
    assert look(pair, loss_db=20.0) is None


def test_without_the_argument_the_limit_is_the_one_of_the_tools(pair, monkeypatch):
    """Nothing reads the constant at a call: who changes it changes no result, so nobody needs to put it back."""
    want, block, whole = look(pair), stereo.open_block(pair, 24, 108), stereo.level([pair], SPANS)
    assert stereo.LOSS_DB == 6.0 and look(pair, loss_db=6.0) == want and stereo.open_block(pair, 24, 108, loss_db=6.0) == block
    look(pair, loss_db=12.0)
    monkeypatch.setattr(stereo, "LOSS_DB", 12.0)
    assert look(pair) == want and stereo.open_block(pair, 24, 108) == block and stereo.level([pair], SPANS) == whole
    for f in (stereo.cancelling, stereo.block, stereo.open_block, stereo.warning, stereo._lost):
        assert inspect.signature(f).parameters["loss_db"].default == 6.0


def test_a_block_says_the_limit_it_was_made_with(pair):
    own, strong = stereo.open_block(pair, 24, 108), stereo.open_block(pair, 24, 108, loss_db=12.0)
    assert (own["limit"]["loss_db"], strong["limit"]["loss_db"]) == (-6.0, -12.0)
    assert "평균이 6 dB 넘게" in own["warning"] and "평균이 12 dB 넘게" in strong["warning"] and "%" not in strong["warning"].split("작아졌다")[1]
    a, b = own["unresolved_sec"], strong["unresolved_sec"]
    assert len(a) == 2 and b == a[1:] and 10.0 < b[0][0] < b[0][1] < 12.0


def test_a_whole_measure_is_judged_by_the_limit_of_its_block(tmp_path):
    """The other measure of a block follows the same argument."""
    t = np.arange(16 * SR) / SR
    x = 0.1 * np.sin(2 * np.pi * 262 * t)
    side = np.select([(t >= 4) & (t < 6), (t >= 10) & (t < 12)], [np.sqrt(10 ** 0.8 - 1), np.sqrt(10 ** 1.4 - 1)], 0.0)
    p = synth.write_wav(tmp_path / "x.wav", np.stack([x * (1 + side), x * (1 - side)], 1).astype(np.float32) / 6)
    named = lambda **kw: stereo.block([dict(name="stem", plus=[p], whole=SPANS)], **kw)
    assert named()["signals"][0]["measures_at"] == [[WEAK, WEAK], [STRONG, STRONG]]
    strong = named(loss_db=12.0)
    assert strong["signals"][0]["measures_at"] == [[STRONG, STRONG]] and "12 dB" in strong["warning"]


def test_the_share_in_full_is_there_for_who_asks(pair, tmp_path):
    """Everything else is the same, and no block of a tool has it."""
    for db in (6.0, 12.0):
        plain, full = look(pair, loss_db=db), look(pair, loss_db=db, exact=True)
        share = full.pop("affected_pct_exact")
        assert full == plain and round(share, 1) == plain["affected_pct"] != share
    t = np.arange(16 * SR) / SR
    at = np.clip(np.minimum(t - 4.5, 4.9 - t) / 0.01, 0, 1)
    y = 0.1 * np.sin(2 * np.pi * 262 * t)[:, None] + (0.013 * np.sin(2 * np.pi * 392 * t) * at)[:, None] * [1, -1]
    small = look(synth.write_wav(tmp_path / "x.wav", y.astype(np.float32)), exact=True)
    assert small["measures_at"] == [[WEAK, WEAK]] and small["affected_pct"] == 0.0
    assert small["affected_pct_exact"] == pytest.approx(100 * 0.13 ** 2 * 0.4 / 16, rel=0.15)
    # the reading in seconds counts each moment once, though its windows overlap: the share of the whole file in one span
    plain, full = (stereo.open_block(pair, 24, 108, loss_db=12.0, **kw) for kw in ({}, {"exact": True}))
    whole = stereo.cancelling([pair], [], [(1, 0.0, 16.0)], 24, 108, loss_db=12.0, exact=True)
    assert full["signals"][0].pop("affected_pct_exact") == pytest.approx(whole["affected_pct_exact"], rel=1e-6) and full == plain
    blk = stereo.block([dict(name="stem", plus=[pair], spans=SPANS, lo=24, hi=108)])
    assert "exact" not in str(blk) and "exact" not in str(stereo.open_block(pair, 24, 108, loss_db=12.0))
