"""A recording read in parts: the samples are those of one continuous decode, whatever the parts and their order (synthetic audio only).

A decoder that is told to seek begins anew, and its next samples can be others: in an MP3 of quiet, clean tones as here thousands of
them, in an OGG file with some noise a few at its end. The other formats here give the same either way."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

import synth
from mabiear import io, leadcheck, server
from test_stereo_measures import BARS, SR, lines, pair, song

RATE = 44100
KINDS = {"mp3": dict(format="MP3", subtype="MPEG_LAYER_III"), "ogg": dict(format="OGG", subtype="VORBIS"),
         "opus": dict(format="OGG", subtype="OPUS"), "adpcm": dict(format="WAV", subtype="IMA_ADPCM"), "flac": dict(format="FLAC", subtype="PCM_16")}


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """Per kind: a file of 16.5 s, about three times the piece that is read at once, and all of its samples from one read."""
    import librosa

    d, out = tmp_path_factory.mktemp("parts"), {}
    x = pair(song(), (3, 5, 7))
    noise = np.random.default_rng(5).normal(0, 2e-3, x.shape)
    for kind, kw in KINDS.items():
        rate = 48000 if kind == "opus" else RATE
        y = librosa.resample((x if kind == "mp3" else x + noise).astype(np.float32), orig_sr=SR, target_sr=rate, axis=0)
        p = d / "in" / kind / f"x.{kw['format'].lower()}"
        p.parent.mkdir(parents=True)
        with sf.SoundFile(str(p), "w", rate, 2, **kw) as f:
            for i in range(0, len(y), 8192):                # one large write breaks the Vorbis encoder
                f.write(y[i:i + 8192])
        out[kind] = p, sf.read(str(p), dtype="float32", always_2d=True)[0]
        assert len(out[kind][1]) > 2 * io.BLOCK
    out["mono"] = d / "in" / "mono.wav"
    sf.write(str(out["mono"]), song(), SR, subtype="FLOAT")
    out["meta"] = synth.write_json(d / "in" / "mono.json", synth.meta_for(120, BARS, wav="mono.wav"))
    out["align"] = server.tool_align(str(out["mono"]), str(out["meta"]), str(out["mono"]), out_dir=str(d / "a"), name="m")["out_path"]
    return out


@pytest.mark.parametrize("kind", KINDS)
def test_the_samples_do_not_depend_on_the_parts(files, kind, monkeypatch):
    p, whole = files[kind]
    n = len(whole)
    for size in (io.BLOCK, 100003, 4096):
        got = [x for x, _ in io.audio_pieces(p, None, size)]
        assert np.array_equal(np.concatenate(got), whole), size
    walk = [(a, a + 30000) for a in range(0, n, 20000)]                              # forwards, each part over the end of the last one
    jumps = [(400000, 500000), (10, 20), (600001, 600700), (300000, n), (299000, 300500), (0, n), (n - 5, n)]
    for back in (io.BACK_SEC, 1):
        monkeypatch.setattr(io, "BACK_SEC", back)
        for keep in (io.files_noted, io.parts_kept):
            with keep():
                for a, b in [*walk, *jumps, *walk[::-3]]:
                    assert np.array_equal(io.read_audio(p, a, b)[0], whole[a:b]), (back, a, b)
    for a, b in jumps:                                      # each by itself
        assert np.array_equal(io.read_audio(p, a, b)[0], whole[a:b]), (a, b)


@pytest.mark.parametrize("kind", KINDS)
def test_every_loader_gives_the_samples_of_one_decode(files, kind, tmp_path):
    p, whole = files[kind]
    sr = io.probe(p)["sample_rate"]
    y, _ = io.load_mono(p, sr=sr, offset=7.0, duration=3.0)
    assert np.array_equal(y, whole[7 * sr:10 * sr].mean(axis=1))
    x, start = leadcheck.load_stereo(p, 7.0, 10.0, sr=sr)
    assert start == 7.0 and np.array_equal(x, whole[7 * sr:10 * sr])
    sf.write(str(tmp_path / "x.wav"), whole, sr, subtype="FLOAT")
    a, b = (io.audio_stats(q) for q in (p, tmp_path / "x.wav"))
    assert {k: v for k, v in a.items() if k not in ("format", "subtype")} == {k: v for k, v in b.items() if k not in ("format", "subtype")}


@pytest.mark.parametrize("bars", [(None, None), (5, 5)], ids=["whole", "bar 5"])
@pytest.mark.parametrize("kind", ["mp3", "ogg"])
def test_a_tool_says_of_it_what_it_says_of_its_samples(files, kind, bars, tmp_path):
    p, whole = files[kind]
    w = tmp_path / "in" / p.with_suffix(".wav").name
    w.parent.mkdir()
    sf.write(str(w), whole, RATE, subtype="FLOAT")
    got = []
    for q in (p, w):
        res = server.tool_chroma_compare(str(files["mono"]), str(files["meta"]), str(q), files["align"], *bars, out_dir=str(tmp_path / q.suffix[1:]), name="r")
        doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
        block = json.dumps(doc["stereo"], sort_keys=True).replace(q.name, "x")
        assert [5, 5] in doc["stereo"]["signals"][0]["measures_at"] and len(lines(res)) == 1
        got.append([block, doc["measures"], lines(res)])
    assert got[0] == got[1]


def test_a_part_read_leaves_no_file_open(files, tmp_path):
    p = tmp_path / "x.mp3"
    p.write_bytes(files["mp3"][0].read_bytes())
    with io.files_noted():
        io.read_audio(p, 300000, 300100)
    p.unlink()                                              # Windows refuses this for an open file
