"""stem_melody_notes on stems that end abruptly or hold almost nothing: notes (or none), never a crash.

A level dip in the very last frame used to make the onset look-ahead take the argmax of an empty slice
(ValueError: attempt to get argmax of an empty sequence), e.g. a vocal or lead stem cut in the middle of a note."""
from __future__ import annotations

import numpy as np

import synth
from mabiear import server
from mabiear.melody import HOP, SR, onsets

PHRASE = [(0, 1, 67), (1, 1, 69), (2, 1, 71), (3, 2, 72)]


def test_onsets_with_a_dip_in_the_last_frame():
    nf = 200
    y = np.random.default_rng(0).standard_normal(nf * HOP) * 0.1
    edb = np.zeros(nf)
    edb[-1] = -20.0                        # the level drops in the last frame: a dip with nothing after it
    on = onsets(y, SR, nf, edb=edb)
    assert on.shape == (nf,) and on.dtype == bool


def test_stem_cut_mid_note_gives_notes(tmp_path):
    y = synth.vocal_stem(PHRASE)
    for cut in (1.0, 1.468):               # cut points that crashed before the fix
        p = synth.write_wav(tmp_path / f"cut_{cut}.wav", y[: int(cut * synth.SR)])
        res = server.tool_stem_melody_notes(str(p), 120, 0.0, "4/4")["result"]
        assert res["notes"] and res["notes"][0]["pitch"] == 67


def test_silent_stem_gives_no_notes(tmp_path):
    p = synth.write_wav(tmp_path / "silence.wav", np.zeros(3 * synth.SR))
    assert server.tool_stem_melody_notes(str(p), 120, 0.0, "4/4")["result"]["notes"] == []
