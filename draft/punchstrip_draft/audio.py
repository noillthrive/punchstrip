"""Decoding and small audio helpers.

Decoder choice (no external program is ever started to read the input):
1. soundfile (libsndfile 1.2, bundled in the wheel): wav, flac, ogg/vorbis, opus, mp3.
2. PyAV (`av`, FFmpeg's own libraries bundled in the wheel): m4a/aac, webm, mp4 and anything else FFmpeg reads.
There is no third step such as an `ffmpeg` program found on PATH: PyAV already carries FFmpeg's audio decoders inside
this process, so it would only run for files that are not audio at all, and it would start a program found by a search
(current folder included) with an untrusted file name as argument.
Every stage reads one canonical decode: 44.1 kHz stereo float WAV in the cache.
"""
from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path

import numpy as np

SR = 44100


from .config import InputError


class DecodeError(InputError):
    pass


SILENT_PEAK_DB = -60.0      # an input whose peak stays below this is refused as silent


def loudness(path: Path, block: int = SR // 10) -> dict:
    """Peak and active time of a decoded WAV (100 ms blocks; a block is active when its RMS is above -50 dBFS).
    The peak is the largest sample of any channel and the RMS is pooled over the channels, so neither depends on the
    phase between them (the mean of an inverted pair is silence). A constant offset alone is no sound: a block in which
    no channel moves more than SILENT_PEAK_DB from its own mean is never active. In any other block the RMS is taken of
    the samples as they are: the mean of 100 ms of bass is part of the bass."""
    import soundfile as sf
    peak, swing, active, n, quiet = 0.0, 0.0, 0, 0, 10 ** (SILENT_PEAK_DB / 20)
    for y in sf.blocks(str(path), blocksize=block, dtype="float32", always_2d=True):
        if not len(y):
            continue
        peak = max(peak, float(np.max(np.abs(y))))
        moves = float(np.max(np.abs(y - y.mean(0, dtype=np.float64))))
        swing = max(swing, moves)
        # Half the sum and half the difference are never above the pooled RMS but for rounding: with them a sound right
        # at the limit is not lost to that rounding, and both polarities get the same answer.
        rms = max(float(np.sqrt(np.mean(x * x))) for x in (y, (y[:, 0] + y[:, -1]) / 2, (y[:, 0] - y[:, -1]) / 2))
        active += moves >= quiet and rms > 10 ** (-50 / 20)
        n += 1
    if swing < quiet:                              # nothing but an offset: its height is not the peak of a sound
        peak = swing
    return {"peak_dbfs": round(20 * np.log10(max(peak, 1e-12)), 1), "active_sec": round(active * block / SR, 1),
            "blocks": n}


CANCEL_DB = -6.0            # whole-file loss of the channel mean from which a stopped run names it (0 to -3: ordinary)


def mean_loss_db(path: Path, block: int = 10 * SR) -> float:
    """Power of the channel mean over the mean power of the channels, whole file, in dB, constant offsets left out:
    0 = the same sound in both channels, -3 = unrelated channels or one side only, -60 (the floor) = inverted."""
    import soundfile as sf
    n, s1, s2 = 0, 0.0, 0.0                        # sums over (channel 1, channel 2, ..., mean)
    for y in sf.blocks(str(path), blocksize=block, dtype="float64", always_2d=True):
        y = np.c_[y, y.mean(1)]
        n, s1, s2 = n + len(y), s1 + y.sum(0), s2 + (y * y).sum(0)
    if not n:
        return 0.0
    var = np.maximum(s2 / n - (s1 / n) ** 2, 0.0)
    chans = float(var[:-1].mean())
    return 0.0 if chans < 1e-12 else max(-60.0, 10 * float(np.log10(max(float(var[-1]), 1e-30) / chans)))


MEAN_GONE_DB = -20.0        # loss of the channel mean from which its deviation is no scale any more (see mean_is_gone)


def mean_is_gone(path: Path) -> bool:
    """Do the channels cancel so far that the channel mean cannot scale the input of the separation? Both the scale
    (models.separate) and the cache key of the stems (pipeline) ask here, so stems made with one scale are never taken
    for stems made with the other."""
    return mean_loss_db(path) < MEAN_GONE_DB


def cancel_note(path: Path) -> str | None:
    """What a run that found no sound to work on adds to its message when the input's channels cancel strongly (every
    model of this tool reads their mean); None when they do not. Without the final full stop."""
    db = mean_loss_db(path)
    if db > CANCEL_DB:
        return None
    left = 100 * 10 ** (db / 20)
    return ("이 녹음은 왼쪽과 오른쪽 소리가 서로 지워져서, 둘을 합치면 "
            + (f"크기가 원래의 {left:.0f}% 정도로 줄어듭니다" if left >= 1 else "거의 아무 소리도 남지 않습니다")
            + ". 이 도구는 좌우를 합쳐서 분석하므로 그 때문일 수 있습니다. 오디오 편집 프로그램에서 한쪽 채널을 "
              "반전(Invert)하거나 한쪽 채널만 모노 파일로 저장한 뒤, 그 파일로 다시 실행해 주세요")


def _resample(y: np.ndarray, sr: int, target: int) -> np.ndarray:
    if sr == target:
        return y
    import librosa
    return librosa.resample(y.T, orig_sr=sr, target_sr=target, res_type="soxr_hq").T


@contextlib.contextmanager
def _quiet_stderr():
    """Silence what C libraries print themselves while a decoder probes a file (mpg123's "Note: Trying to resync...",
    FFmpeg's log lines). Only the process's own stderr file descriptor is redirected, and only for that moment."""
    try:
        sys.stderr.flush()
        saved = os.dup(2)
    except OSError:
        yield
        return
    try:
        with open(os.devnull, "w") as dn:
            os.dup2(dn.fileno(), 2)
            yield
    finally:
        os.dup2(saved, 2)
        os.close(saved)


# Inputs that make a decoder open OTHER files: FFmpeg's HLS, concat and DASH demuxers follow a playlist to every
# file it names (another recording on this PC, or a network path, which makes Windows sign in to that host).
# They are refused before any decoder sees the file: by name, by the first bytes, and once more by the demuxer FFmpeg
# picked (belt and braces).
PLAYLIST_EXT = {".m3u", ".m3u8", ".pls", ".xspf", ".asx", ".wax", ".wvx", ".wpl", ".mpd", ".smil", ".smi", ".sdp",
                ".ffconcat", ".concat", ".cue", ".txt", ".url", ".strm", ".vlc", ".zpl", ".b4s", ".ram", ".rpm", ".qtl"}
PLAYLIST_HEADS = (b"#EXTM3U", b"#EXT-X-", b"ffconcat", b"[playlist]", b"<?xml", b"<asx", b"<smil", b"<mpd",
                  b"<playlist", b"v=0", b"file ", b"[reference]", b"#extm3u")
FOLLOWING_DEMUXERS = {"hls", "applehttp", "concat", "dash", "image2", "image2pipe", "sdp", "rtp", "rtsp", "tee", "lavfi",
                      "data", "mpl2", "webm_dash_manifest", "imf", "mcc"}


def playlist_problem(path: Path) -> str | None:
    """Why `path` is refused as an input (a playlist or another file that names files), or None."""
    if path.suffix.lower() in PLAYLIST_EXT:
        return f"재생 목록이나 다른 파일을 가리키는 형식({path.suffix.lower()})은 입력으로 받지 않습니다"
    try:
        with open(path, "rb") as f:
            head = f.read(64)
    except OSError:
        return None
    h = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if any(h.startswith(x.lower()) for x in PLAYLIST_HEADS):
        return "파일 내용이 재생 목록(다른 파일을 가리키는 글)입니다. 입력으로 받지 않습니다"
    return None


def _via_soundfile(path: Path):
    import soundfile as sf
    with _quiet_stderr():
        y, sr = sf.read(str(path), always_2d=True, dtype="float32")
    return y, sr, "soundfile"


def _via_av(path: Path):
    import av  # PyAV: FFmpeg libraries inside the wheel
    with _quiet_stderr():
        return _via_av_inner(path, av)


def _via_av_inner(path: Path, av):
    with av.open(str(path)) as c:
        fmt = (getattr(getattr(c, "format", None), "name", "") or "").lower()
        if any(part in FOLLOWING_DEMUXERS for part in fmt.split(",")):
            raise DecodeError(f"FFmpeg이 이 파일을 다른 파일을 가리키는 형식({fmt})으로 읽으려 합니다. 입력으로 받지 않습니다")
        st = next(s for s in c.streams if s.type == "audio")
        res = av.AudioResampler(format="flt", layout="stereo", rate=st.rate or SR)
        chunks = []
        for frame in c.decode(st):
            for f in res.resample(frame):
                chunks.append(f.to_ndarray().reshape(-1, 2))
        for f in res.resample(None):
            chunks.append(f.to_ndarray().reshape(-1, 2))
        sr = st.rate or SR
    if not chunks:
        raise DecodeError(f"no audio frames in {path.name}")
    return np.concatenate(chunks).astype(np.float32), sr, "pyav"


def _why(name: str, e: Exception) -> str:
    """One short reason per decoder, without the libraries' misleading wording (libsndfile says "File does not exist"
    for a file it cannot parse) and without paths."""
    t = type(e).__name__
    if name == "soundfile":
        return "soundfile: 형식을 알아보지 못함"
    if name == "av":
        return "PyAV: 오디오 데이터가 아님" if "InvalidData" in t or "Invalid data" in str(e) else f"PyAV: {t}"
    return f"{name}: {t}"


def decode(path: Path) -> tuple[np.ndarray, str]:
    """-> (samples x 2 float32 at 44.1 kHz, decoder name)."""
    path = Path(path)
    bad = playlist_problem(path)
    if bad:
        raise DecodeError(f"'{path.name}': {bad}. 오디오 파일(wav, flac, mp3, m4a 등)을 직접 주세요.")
    errors = []
    for fn in (_via_soundfile, _via_av):
        try:
            y, sr, how = fn(path)
            break
        except ImportError as e:
            errors.append(f"{fn.__name__}: {e}")
        except Exception as e:  # noqa: BLE001 - try the next decoder
            errors.append(_why(fn.__name__.replace("_via_", ""), e))
    else:
        raise DecodeError(
            f"'{path.name}'을(를) 오디오로 읽지 못했습니다. 파일은 있지만 어느 방법도 오디오 형식을 알아보지 못했습니다"
            f"({'; '.join(errors)}). wav/flac/ogg/mp3는 기본으로, m4a 등은 PyAV(setup이 설치)로 읽습니다. 다른 형식이면 "
            "wav나 flac으로 바꿔 주세요.")
    if y.ndim == 1:
        y = y[:, None]
    if y.shape[1] == 1:
        y = np.repeat(y, 2, axis=1)
    elif y.shape[1] > 2:
        y = y[:, :2]
    y = _resample(y, sr, SR).astype(np.float32)
    if len(y) < SR:
        raise DecodeError(f"'{path.name}'이(가) 1초보다 짧습니다.")
    return y, how


def input_rate(path: Path) -> int | None:
    """The input file's own sample rate (before the 44.1 kHz decode), or None when no reader tells it."""
    import contextlib
    try:
        import soundfile as sf
        with _quiet_stderr():
            return int(sf.info(str(path)).samplerate)
    except Exception:  # noqa: BLE001
        pass
    with contextlib.suppress(Exception):
        import av
        with av.open(str(path)) as c:
            st = next(s for s in c.streams if s.type == "audio")
            return int(st.rate) if st.rate else None
    return None


def bandwidth_hz(mix_path: Path, n: int = 4096, floor_db: float = -60.0) -> float:
    """Effective bandwidth of the decoded mix: the highest frequency whose long-term power (200 Hz smoothing) is within
    `floor_db` of the spectrum's peak. Real recordings reach 16-22 kHz; a file upsampled from 8 kHz stops near 4 kHz.
    The spectrum is the mean of the channels' power spectra without their constant offset, so the phase between the
    channels changes nothing."""
    import soundfile as sf
    P, k = None, 0
    win = np.hanning(n).astype(np.float32)
    for y in sf.blocks(str(mix_path), blocksize=n, overlap=0, dtype="float32", always_2d=True):
        k += 1
        if len(y) < n or k % 4:
            continue                               # every fourth block is enough for a long-term spectrum
        X = np.mean([np.abs(np.fft.rfft((c - c.mean()) * win)) ** 2 for c in y.T], axis=0)
        P = X if P is None else P + X
    if P is None:
        return 0.0
    f = np.fft.rfftfreq(n, 1 / SR)
    m = max(1, int(200 / (SR / n)))
    Ps = np.convolve(P, np.ones(m) / m, mode="same")
    db = 10 * np.log10(Ps / (Ps.max() + 1e-30) + 1e-30)
    above = np.where(db > floor_db)[0]
    return float(f[above[-1]]) if len(above) else 0.0


def write_wav(path: Path, y: np.ndarray, sr: int, subtype: str = "FLOAT") -> None:
    """Write through a new temporary file and a rename (a link already sitting at `path` is replaced as a name)."""
    import tempfile
    import soundfile as sf
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    os.close(fd)
    try:
        sf.write(tmp, y, sr, subtype=subtype, format="WAV")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_mono(path: Path, sr: int | None = None) -> tuple[np.ndarray, int]:
    """(mono float32, sample rate) of a WAV this tool wrote into the cache, resampled to `sr` when given (soxr_hq, the
    same result as librosa.load). Read with soundfile only: librosa.load falls back to audioread, which starts an
    `ffmpeg` program found by a search that includes the current folder, so it is never used in this package."""
    import soundfile as sf
    y, s = sf.read(str(path), always_2d=True, dtype="float32")
    y = y.mean(1)
    if sr is not None and sr != s:
        y = _resample(y[:, None], s, sr)[:, 0]
        s = sr
    return np.ascontiguousarray(y, dtype=np.float32), int(s)


def load_mono(path: Path, sr: int) -> np.ndarray:
    return read_mono(path, sr)[0]


def excerpt(mix_path: Path, t0: float, t1: float, out: Path, sr: int = 22050, fade: float = 0.03,
            stereo: bool = False) -> float:
    """Write a 22.05 kHz 16-bit excerpt of the original; returns its length in seconds. Mono, or with both channels where
    they cancel (`stereo`): the mono cut would lose the very sound the listener is asked about."""
    import soundfile as sf
    info = sf.info(str(mix_path))
    a = max(0, int(t0 * info.samplerate))
    b = min(info.frames, int(t1 * info.samplerate))
    y, s = sf.read(str(mix_path), start=a, stop=b, always_2d=True, dtype="float32")
    y = y if stereo else y.mean(1)[:, None]
    y = _resample(y, s, sr)
    n = int(fade * sr)
    if len(y) > 2 * n:
        ramp = np.linspace(0, 1, n, dtype=np.float32)[:, None]
        y[:n] *= ramp
        y[-n:] *= ramp[::-1]
    peak = float(np.max(np.abs(y))) if len(y) else 0.0
    if peak > 0.99:
        y = y * (0.99 / peak)
    write_wav(out, y.astype(np.float32), sr, subtype="PCM_16")
    return len(y) / sr
