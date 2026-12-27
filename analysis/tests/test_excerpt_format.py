"""The format of the excerpt_ab files with phone false: PCM a phone opens, 32-bit float only on request."""
from __future__ import annotations

import numpy as np
import pytest
import soundfile as sf

import synth
from mabiear import listen, server
from mabiear.io import EarError

SR, BPM = 44100, 120.0


def tones(path, subtype, amp=0.3, sr=SR, ch=2):
    t = np.arange(int(8 * sr)) / sr
    y = amp * np.sin(2 * np.pi * np.array([440.0, 550.0, 660.0, 880.0])[np.minimum(3, (t / 2).astype(int))] * t)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.repeat(y[:, None], ch, axis=1), sr, subtype=subtype)
    return str(path)


def ab(tmp_path, sub_a="FLOAT", sub_b="FLOAT", amp=0.3, **kw):
    a, b = tones(tmp_path / "in" / "a.wav", sub_a, amp), tones(tmp_path / "in" / "b.wav", sub_b)
    args = {"grid": {"bpm": BPM, "measure1_sec": 0.0}, "phone": False, "out_dir": str(tmp_path / "out"), "name_prefix": "x", **kw}
    return server.tool_excerpt_ab(a, b, [2, 2], **args)


def written(tmp_path):
    return {p.name: sf.info(str(p)).subtype for p in sorted((tmp_path / "out").glob("*.wav"))}


@pytest.mark.parametrize("sub", ["FLOAT", "DOUBLE"])
def test_an_excerpt_of_a_float_file_is_16_bit(tmp_path, sub):
    res = ab(tmp_path, sub, sub, join="also")
    assert len(written(tmp_path)) == 3 and set(written(tmp_path).values()) == {"PCM_16"}
    info = sf.info(res["summary"]["files"][0]["path"])
    assert (info.samplerate, info.channels) == (SR, 2)                       # the rest of the format is the source's
    assert "부동소수점이던 A·B는 16비트 PCM" in res["summary_text"]
    assert [f["subtype"] for f in res["summary"]["files"]] == ["PCM_16"] * 2 and all("gain_db" not in f for f in res["summary"]["files"])


def test_the_samples_are_the_source_s_within_one_step(tmp_path):
    f = ab(tmp_path)["summary"]["files"][0]
    y, sr = sf.read(str(tmp_path / "in" / "a.wav"))
    want, _, _ = listen.cut(y, sr, f["start_sec"], f["duration_sec"])
    got, _ = sf.read(f["path"])
    assert np.abs(got - want).max() <= 1.01 / 32768


def test_pcm_sources_keep_their_depth(tmp_path):
    res = ab(tmp_path, "PCM_24", "PCM_16", join="also")
    assert list(written(tmp_path).values()) == ["PCM_24", "PCM_16", "PCM_24"]        # A, B, joined: the deeper of the two
    assert "발췌(원래 형식)" in res["summary_text"] and all("subtype" not in f for f in res["summary"]["files"])


def test_a_joined_file_of_a_float_and_a_24_bit_side_is_pcm(tmp_path):
    ab(tmp_path, "FLOAT", "PCM_24", join="only")
    assert list(written(tmp_path).values()) == ["PCM_24"]


def test_float_is_written_on_request(tmp_path):
    res = ab(tmp_path, "FLOAT", "PCM_16", amp=1.5, float_wav=True, join="also")
    assert set(written(tmp_path).values()) == {"FLOAT"} and "32비트 부동소수점" in res["summary_text"]
    assert sf.read(res["summary"]["files"][0]["path"])[0].max() == pytest.approx(1.5, abs=0.01) and res["summary"]["warnings"] == []


def test_a_float_excerpt_above_full_scale_is_turned_down_and_named(tmp_path):
    res = ab(tmp_path, amp=1.5)
    a, b = res["summary"]["files"]
    y = sf.read(a["path"])[0]
    assert a["peak"] == pytest.approx(0.98, abs=1e-3) and a["gain_db"] == pytest.approx(20 * np.log10(0.98 / 1.5), abs=0.05)
    assert (np.abs(y) > 0.97).mean() < 0.15                                 # a sine at 0.98, no flat tops
    assert "gain_db" not in b and any("줄여 쓴 파일" in w and "float_wav" in w for w in res["summary"]["warnings"])


def test_the_phone_format_is_as_it_was_and_takes_no_float(tmp_path):
    res = ab(tmp_path, phone=True)
    assert set(written(tmp_path).values()) == {"PCM_16"} and {f["sample_rate"] for f in res["summary"]["files"]} == {22050}
    assert all("subtype" not in f and f["peak"] == pytest.approx(0.98, abs=1e-3) for f in res["summary"]["files"])
    with pytest.raises(EarError) as e:
        ab(tmp_path, phone=True, float_wav=True, overwrite=True)
    assert e.value.code == "BAD_ARGUMENT" and "phone: false" in e.value.message


def test_no_file_of_the_server_is_float_unless_asked():
    """phone_version and excerpt_ab are the only writers of audio, and they write what listen.py names."""
    from pathlib import Path

    calls = [ln for p in Path(listen.__file__).parent.glob("*.py") for ln in p.read_text(encoding="utf-8").splitlines()
             if "write_audio(" in ln or "sf.write(" in ln]
    assert len(calls) == 3, calls                                           # io.write_audio, its sf.write, listen.write_wav
