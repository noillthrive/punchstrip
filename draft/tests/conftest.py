"""Synthetic material for the tests: generated here, no recordings, no models.

- beat lists for a steady tempo, a half-time stretch, a 2/4 bar, a downbeat slip
- audio: click track, sine/saw melodies, a two-voice passage, an eighth-note bass vs a held bass
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SR = 22050


def frame_quantise(t, frame=0.02):
    """Beat This reports times on a 20 ms frame grid."""
    return [round(x / frame) * frame for x in t]


def steady_beats(bpm=120.0, n=160, t0=0.5, bpb=4, frame=0.02):
    p = 60.0 / bpm
    beats = [t0 + i * p for i in range(n)]
    downbeats = beats[::bpb]
    return frame_quantise(beats, frame), frame_quantise(downbeats, frame)


def beats_with_short_bar(bpm=140.0, bars_before=24, short=2, bars_after=24, bpb=4, t0=0.3):
    """bars_before 4/4 bars, one bar of `short` beats, bars_after 4/4 bars (Beat This follows the short bar)."""
    p = 60.0 / bpm
    beats, downbeats = [], []
    t = t0
    for _ in range(bars_before):
        downbeats.append(t)
        beats += [t + i * p for i in range(bpb)]
        t += bpb * p
    downbeats.append(t)
    beats += [t + i * p for i in range(short)]
    t += short * p
    for _ in range(bars_after):
        downbeats.append(t)
        beats += [t + i * p for i in range(bpb)]
        t += bpb * p
    return frame_quantise(beats), frame_quantise(downbeats), t


def saw(f, dur, sr=SR, harmonics=12):
    t = np.arange(int(dur * sr)) / sr
    y = np.zeros_like(t)
    for h in range(1, harmonics + 1):
        if f * h < sr / 2:
            y += np.sin(2 * np.pi * f * h * t) / h
    return y


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def tone_seq(notes, sr=SR, total=None, wave="saw", decay=None):
    """notes: [(start_s, dur_s, midi)] -> mono signal. decay: per-note exponential decay time (plucked bass)."""
    end = total or max(s + d for s, d, _ in notes) + 0.5
    y = np.zeros(int(end * sr))
    for s, d, m in notes:
        x = saw(hz(m), d, sr) if wave == "saw" else np.sin(2 * np.pi * hz(m) * np.arange(int(d * sr)) / sr)
        env = np.ones_like(x)
        a = min(len(x), int(0.005 * sr))
        env[:a] = np.linspace(0, 1, a)
        if decay:
            env *= np.exp(-np.arange(len(x)) / sr / decay)
        r = min(len(x), int(0.01 * sr))
        env[-r:] *= np.linspace(1, 0, r)
        i = int(s * sr)
        y[i:i + len(x)] += 0.3 * x * env
    return y


def click_track(beats, total, sr=SR):
    y = np.zeros(int(total * sr))
    n = int(0.02 * sr)
    burst = np.random.default_rng(0).standard_normal(n) * np.exp(-np.arange(n) / (0.004 * sr))
    for b in beats:
        i = int(b * sr)
        if 0 <= i < len(y) - n:
            y[i:i + n] += 0.5 * burst
    return y


@pytest.fixture
def tmp_out(tmp_path):
    return tmp_path


def exe_stub(path, script: str):
    """A real Windows program (PE .exe) that runs `script` with this interpreter, for tests that need a fake external
    tool (yt-dlp). Built like pip's console-script launchers: pip's distlib launcher + a '#!<python>' line + a zip
    holding __main__.py. Arguments reach the script through CreateProcess, never through cmd.exe, exactly as with
    the real yt-dlp.exe. Skips the test when the launcher is not available (not Windows, or pip without distlib)."""
    import io
    import zipfile
    if sys.platform != "win32":
        pytest.skip("the .exe stub is a Windows program")
    try:
        import pip
    except ImportError:
        pytest.skip("pip (for its launcher) is not installed")
    launcher = Path(pip.__file__).parent / "_vendor" / "distlib" / "t64.exe"
    if not launcher.is_file():
        pytest.skip("pip's distlib launcher t64.exe is not available")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("__main__.py", script)
    path = Path(path)
    path.write_bytes(launcher.read_bytes() + b'#!"' + sys.executable.encode("utf-8") + b'"\n' + buf.getvalue())
    return path
