"""The input checks (level, active time, bandwidth) and the scale of the separation input do not depend on the phase
between the channels: the mean of left and right is silence for an inverted pair, the sound is still there. What the
checks accepted when they read that mean they still accept (`_before`: the old formulas themselves)."""
import sys
import types

import numpy as np
import pytest
import soundfile as sf

from punchstrip_draft import audio as A
from punchstrip_draft import models
from punchstrip_draft import pipeline as PL
from punchstrip_draft.cache import SongCache, key_of, sha256_file
from punchstrip_draft.config import InputError, Paths
from test_pipeline import _paths, _write_mix, mocked  # noqa: F401

SR = A.SR
T4 = np.arange(4 * SR) / SR


def _tone(f=440.0, amp=0.2, t=T4):
    return (amp * np.sin(2 * np.pi * f * t)).astype(np.float32)


def _noise(lo, hi, amp, seed=0, n=len(T4)):
    """Noise between `lo` and `hi` Hz with an RMS of `amp`."""
    X = np.fft.rfft(np.random.default_rng(seed).standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    X[(f < lo) | (f > hi)] = 0
    y = np.fft.irfft(X, n)
    return (y * amp / np.sqrt(np.mean(y * y))).astype(np.float32)


def _wav(tmp_path, left, right, name="x.wav"):
    p = tmp_path / name
    sf.write(str(p), np.c_[left, right].astype(np.float32), SR, subtype="FLOAT")
    return p


def _checks(p):
    d = A.loudness(p)
    return d["peak_dbfs"], d["active_sec"], A.bandwidth_hz(p)


def _before(p):
    """(peak, active seconds, bandwidth) as the checks computed them from the channel mean: the old code, line by line."""
    peak, active = 0.0, 0
    for y in sf.blocks(str(p), blocksize=SR // 10, dtype="float32", always_2d=True):
        m = y.mean(1)
        peak = max(peak, float(np.max(np.abs(m))))
        active += float(np.sqrt(np.mean(m * m))) > 10 ** (-50 / 20)
    P, win = 0, np.hanning(4096).astype(np.float32)
    for k, y in enumerate(sf.blocks(str(p), blocksize=4096, dtype="float32", always_2d=True), 1):
        if len(y) == 4096 and k % 4 == 0:
            P = P + np.abs(np.fft.rfft(y.mean(1) * win)) ** 2
    Ps = np.convolve(P, np.ones(18) / 18, mode="same")
    above = np.where(10 * np.log10(Ps / (Ps.max() + 1e-30) + 1e-30) > -60)[0]
    return (round(20 * np.log10(max(peak, 1e-12)), 1), round(active * (SR // 10) / SR, 1),
            float(np.fft.rfftfreq(4096, 1 / SR)[above[-1]]) if len(above) else 0.0)


# ------------------------------------------------------------------------------------------------ the measures

@pytest.mark.parametrize("sign", [-1.0, -0.999])
def test_an_inverted_pair_measures_like_the_same_sound_in_phase(tmp_path, sign):
    y = _tone() + _noise(50, 15000, 0.02)
    same = _checks(_wav(tmp_path, y, abs(sign) * y, "same.wav"))
    inv = _checks(_wav(tmp_path, y, sign * y, "inv.wav"))
    assert same[0] > -14.5 and same[1] == 4.0 and same[2] == pytest.approx(15000, abs=250)
    assert inv[0] == pytest.approx(same[0], abs=0.1) and inv[1] == same[1]
    assert inv[2] == pytest.approx(same[2], abs=25)                       # two bins of the spectrum


def test_a_band_in_opposite_phase_counts_for_the_bandwidth(tmp_path):
    low, high = _tone(300), _noise(3000, 12000, 0.03)
    same = A.bandwidth_hz(_wav(tmp_path, low + high, low + high, "same.wav"))
    anti = A.bandwidth_hz(_wav(tmp_path, low + high, low - high, "anti.wav"))
    assert same == pytest.approx(12000, abs=250) and anti == pytest.approx(same, abs=25)


def test_seconds_in_opposite_phase_count_as_active(tmp_path):
    y = _tone()
    sign = np.where(T4 < 2.0, 1.0, -1.0)                                  # in phase for 2 s, then inverted
    assert A.loudness(_wav(tmp_path, y, y * sign))["active_sec"] == 4.0


def test_the_residue_of_a_cancellation_is_not_bandwidth(tmp_path):
    """The mean of a nearly inverted pair is rounding noise up to 22 kHz: a narrow-band file must still read narrow."""
    y, rest = _noise(100, 3500, 0.1), _noise(20, 22000, 1e-6, seed=1)
    p = _wav(tmp_path, y + rest, -y + rest)
    assert A.bandwidth_hz(p) == pytest.approx(3500, abs=250)


BASS, CENTRE = _noise(60, 200, 0.2, seed=4), _noise(60, 400, 0.02) + _noise(400, 12000, 1.2e-4, seed=2)
SIDE = _noise(60, 9000, 0.01, seed=3)
PAIRS = {
    "mono": (CENTRE, CENTRE),
    "wide": (CENTRE + SIDE, CENTRE - SIDE),
    "one side": (CENTRE, 0 * CENTRE),
    "unrelated": (CENTRE, SIDE),
    "opposite bass over faint treble": (CENTRE + BASS, CENTRE - BASS),
    "an offset in one channel": (CENTRE + 0.2, SIDE),
}


@pytest.mark.parametrize("kind", PAIRS)
def test_turning_one_channel_over_changes_no_measure(tmp_path, kind):
    """The bandwidth decides on a yellow grid light: the same two spectra must give the same light."""
    left, right = PAIRS[kind]
    assert _checks(_wav(tmp_path, left, right, "a.wav")) == _checks(_wav(tmp_path, left, -right, "b.wav"))


@pytest.mark.parametrize("kind", PAIRS)
def test_what_the_mean_of_the_channels_passed_still_passes(tmp_path, kind):
    p = _wav(tmp_path, *PAIRS[kind])
    now, before = _checks(p), _before(p)
    assert now[0] >= before[0] and now[1] >= before[1], (now, before)
    if kind != "opposite bass over faint treble":       # there the treble really is more than 60 dB below the bass
        assert now[2] >= before[2] - 25 and before[2] > 8000, (now, before)


def test_an_offset_between_the_channels_does_not_narrow_the_band(tmp_path):
    y = 0.05 * _tone(300) + _noise(3000, 12000, 1e-4)
    plain = A.bandwidth_hz(_wav(tmp_path, y, y, "plain.wav"))
    assert plain == pytest.approx(12000, abs=250)
    assert A.bandwidth_hz(_wav(tmp_path, y + 0.3, y - 0.3, "offset.wav")) == pytest.approx(plain, abs=25)


def test_a_mono_file_exactly_at_the_limit_is_not_lost_to_rounding(tmp_path):
    """The RMS over both columns of a mono file can come out a rounding step below the RMS of their mean."""
    limit, rng, hit = 10 ** (-50 / 20), np.random.default_rng(3), 0
    for _ in range(1000):
        a = rng.normal(size=SR // 10)
        a = (a * limit / np.sqrt(np.mean(a * a))).astype(np.float32)
        y = np.stack([a, a], axis=1)
        if float(np.sqrt(np.mean(a * a))) > limit >= float(np.sqrt(np.mean(y * y))):
            hit += 1
            p = _wav(tmp_path, np.tile(a, 40), np.tile(a, 40))
            assert _before(p)[1] == 4.0 and A.loudness(p)["active_sec"] == 4.0
            turned = _wav(tmp_path, np.tile(a, 40), -np.tile(a, 40), "turned.wav")
            assert A.loudness(turned)["active_sec"] == 4.0
        if hit == 5:
            break
    assert hit, "no block at the limit found: the test shows nothing"


@pytest.mark.parametrize("right", [-0.05, 0.05, 0.02, 0.0])
@pytest.mark.parametrize("rest", [0.0, 3e-5])
def test_a_constant_offset_is_not_sound(tmp_path, right, rest):
    """Alone or with noise under the -60 dBFS limit, in opposite or the same direction."""
    noise = _noise(50, 15000, rest) if rest else 0 * _tone()
    d = A.loudness(_wav(tmp_path, 0.05 + noise, right + noise))
    assert d["active_sec"] == 0.0 and d["peak_dbfs"] < -60


def test_an_offset_that_changes_direction_is_not_sound(tmp_path):
    step = np.where(T4 < 2.0, 0.05, -0.05)
    assert A.loudness(_wav(tmp_path, step, -step))["active_sec"] == 0.0


@pytest.mark.parametrize("turn", [1, -1])
def test_a_click_on_an_offset_makes_only_its_own_block_active(tmp_path, turn):
    y = np.full(len(T4), 0.05)
    y[SR] += 0.01
    assert A.loudness(_wav(tmp_path, y, turn * y))["active_sec"] == 0.1


@pytest.mark.parametrize("offset", [0.0, 0.002, 0.05])
@pytest.mark.parametrize("hz", [20.0, 35.0, 55.0, 82.4, 105.0])
def test_a_low_tone_around_the_limit_gets_one_verdict_in_both_polarities(tmp_path, hz, offset):
    """100 ms hold only a few periods of the bass, so what a block's own mean takes away is part of the sound."""
    seen = set()
    for share in (0.98, 0.9999, 1.0, 1.0001, 1.00064, 1.003, 1.02):
        y = _tone(hz, share * 10 ** (-50 / 20) * np.sqrt(2)) + offset
        same, turned = _wav(tmp_path, y, y, "same.wav"), _wav(tmp_path, y, -y, "turned.wav")
        active, before = A.loudness(same)["active_sec"], _before(same)[1]
        assert active == A.loudness(turned)["active_sec"], share
        assert active == before or share == 1.0 and active > before, share          # rounding at the limit only accepts
        seen.add(active >= 3.0)
    assert offset or seen == {False, True}                                          # the sweep does cross the limit


@pytest.mark.parametrize("hz", [35.0, 55.0, 105.0])
@pytest.mark.parametrize("share,active", [(0.997, 0.0), (1.003, 4.0)])
def test_a_low_tone_a_quarter_turn_apart_gets_the_verdict_of_the_tone_in_phase(tmp_path, hz, share, active):
    amp = share * 10 ** (-50 / 20) * np.sqrt(2)
    right = amp * np.cos(2 * np.pi * hz * T4)
    for r in (_tone(hz, amp), right, -right):
        assert A.loudness(_wav(tmp_path, _tone(hz, amp), r))["active_sec"] == active


# ------------------------------------------------------------------------------------------------ the gate

class _PastTheGate(Exception):
    pass


def _gate(monkeypatch, tmp_path, p):
    """Run the pipeline up to the first step after the input checks."""
    def stop(paths):
        raise _PastTheGate
    monkeypatch.setattr(PL, "check_ear", stop)
    paths = Paths(models_dir=tmp_path / "models", cache_dir=tmp_path / "cache", game_dir=None, game_model=None,
                  ear_python=None, ear_pkg=None, yt_dlp=None)
    PL.run(p, tmp_path / "out", paths, PL.Options(quiet=True, lead="ear"))


def test_an_inverted_pair_passes_the_gate(tmp_path, monkeypatch):
    y = _tone()
    for name, right in (("same.wav", y), ("inv.wav", -y)):
        with pytest.raises(_PastTheGate):
            _gate(monkeypatch, tmp_path, _wav(tmp_path, y, right, name))


def test_silence_faint_noise_and_short_input_are_refused_with_the_same_messages(tmp_path, monkeypatch):
    y = _tone()
    tail = "음악 파일인지 확인하세요. 아무것도 쓰지 않았습니다."
    faint, two = 1e-4 * y / 0.2, np.where(T4 < 2.0, y, 0)
    for name, left, right, what in (
            ("zero.wav", 0 * y, 0 * y, "디지털 무음, -50 dBFS를 넘는 시간 0.0초"),
            ("faint.wav", faint, -faint, "최고 -80.0 dBFS, -50 dBFS를 넘는 시간 0.0초"),
            ("two.wav", two, -two, "최고 -14.0 dBFS, -50 dBFS를 넘는 시간 2.0초"),
            ("offset.wav", 0 * y + 0.05, 0 * y - 0.05, "디지털 무음, -50 dBFS를 넘는 시간 0.0초")):
        with pytest.raises(InputError) as e:
            _gate(monkeypatch, tmp_path, _wav(tmp_path, left, right, name))
        assert str(e.value) == f"'{name}'에 들리는 소리가 거의 없습니다({what}). {tail}"
    half = SR // 2
    with pytest.raises(InputError) as e:
        _gate(monkeypatch, tmp_path, _wav(tmp_path, y[:half], -y[:half], "half.wav"))
    assert str(e.value) == "'half.wav'이(가) 1초보다 짧습니다."


# ------------------------------------------------------------------------------------------------ the scale

@pytest.fixture
def separated(tmp_path, monkeypatch):
    """`separate` with Demucs replaced by a model that hands its input back as every stem -> (model input, vocals)."""
    torch = pytest.importorskip("torch")
    fed = {}

    def apply_model(model, x, **kw):
        fed["x"] = x
        return x[:, None].repeat(1, len(model.sources), 1, 1)

    class Model:
        sources = list(models.STEMS)

        def eval(self):
            return self
    pkg = types.ModuleType("demucs")
    pkg.apply, pkg.pretrained = types.ModuleType("demucs.apply"), types.ModuleType("demucs.pretrained")
    pkg.apply.apply_model, pkg.pretrained.get_model = apply_model, lambda name: Model()
    for name, mod in (("demucs", pkg), ("demucs.apply", pkg.apply), ("demucs.pretrained", pkg.pretrained)):
        monkeypatch.setitem(sys.modules, name, mod)

    def go(left, right):
        p = _wav(tmp_path, left, right)
        models.separate(p, tmp_path, cpu=True, offline=False)
        wav = torch.from_numpy(sf.read(str(p), always_2d=True, dtype="float32")[0].T.copy())
        return wav, fed["x"][0], sf.read(str(tmp_path / "vocals.wav"), always_2d=True, dtype="float32")[0]
    return go


C, S = _tone() + _noise(50, 15000, 0.02), _noise(100, 9000, 0.05, seed=3)


@pytest.mark.parametrize("left,right", [
    (C, C), (C + S, C - S), (C, 0 * C), (0 * C, S), (C, S), (C + 0.01, C - 0.02), (C + 0.3 * S, -0.6 * C),
    (C, -0.8 * C), (0.05 * C + 0.3, 0.05 * C - 0.3), (0 * C, 0 * C)])
def test_ordinary_stereo_is_fed_to_the_model_bit_for_bit_as_before(separated, left, right):
    """Offset and deviation of the channel mean (Demucs's own front end), written out here."""
    wav, x, _ = separated(left, right)
    ref = wav.mean(0)
    assert bool((x == (wav - ref.mean()) / (ref.std() + 1e-8)).all())


@pytest.mark.parametrize("offset", [(0.0, 0.0), (1 / 128, 1 / 128), (0.3, -0.3)])
@pytest.mark.parametrize("gain", [1.0, -1.0, -0.999999, -0.99])
def test_a_cancelled_pair_is_scaled_like_the_same_sound_in_phase(separated, gain, offset):
    y = np.rint(_tone() * 32768) / 32768                 # exact sums: with an offset the mean is constant to the last bit
    left, right = y + offset[0], gain * y + offset[1]
    _, x, vocals = separated(left, right)
    assert float((x - x.mean(1, keepdim=True)).std()) == pytest.approx(1.0, rel=0.01)
    assert np.max(np.abs(vocals - np.c_[left, right])) < 1e-5


# ------------------------------------------------------------------------------------------------ the cached stems

@pytest.mark.parametrize("right,again", [(1, 0), (0, 0), (-1, 1)])
def test_only_stems_made_with_a_collapsed_scale_are_separated_again(mocked, tmp_path, right, again):  # noqa: F811
    """Stems in the cache from before the fix, under the key every version used. A recording whose channels cancel but
    whose offset took it past the old checks has flat ones."""
    mix = _write_mix(tmp_path / "song.wav")
    y, sr = sf.read(str(mix), always_2d=True)
    sf.write(str(mix), y * [1, right] + 1 / 128, sr, subtype="FLOAT")
    paths = _paths(tmp_path)
    old = SongCache(paths.cache_dir, sha256_file(mix)[:16])
    key = key_of("separate", key_of("decode", 1), PL.SEP_MODEL, 1)
    old.run("separate", key, lambda d: models.separate(mix, d))
    n = mocked["separate"]
    for run in (again, 0):                               # the second run finds the new stems
        PL.run(mix, tmp_path / "out", paths, PL.Options(quiet=True, shifts=1))
        assert mocked["separate"] - n == run
        n = mocked["separate"]
