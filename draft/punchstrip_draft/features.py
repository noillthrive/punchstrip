"""Cheap signal features (grid-independent, in seconds) used by the flags.

stem_feats: per 50 ms frame
  bass_db      bass stem level, 40-250 Hz band (dB)
  bass_sub_db  bass stem level below 45 Hz (dB): very low notes pYIN cannot follow
  bass_env_db  bass stem level, 30-300 Hz, at 11.6 ms hops (bass_env_hop_s): the repeated-note dip test
  drum_harm    harmonic share of the drum stem (HPSS): pitched bleed (distorted guitars) inside the drum stem
  drum_db      drum stem level (dB)
  vocal_db     vocal stem level (dB);  mix_db  mix level (dB)
salience: per lead note, the two-pitch test (is a second, different pitch as strong as the sung one?)
"""
from __future__ import annotations

import numpy as np

from .audio import read_mono

SR = 22050
HOP_S = 0.05


def _db(x):
    return 10 * np.log10(np.maximum(x, 1e-12))


def _band_db(S, f, lo, hi):
    sel = (f >= lo) & (f < hi)
    return _db(S[sel].sum(0)) if sel.any() else np.full(S.shape[1], -120.0)


def bass_envelope(y: np.ndarray, sr: int = SR, hop: int = 256) -> tuple[np.ndarray, float]:
    """Bass level 30-300 Hz in dB at `hop` samples (11.6 ms at 22.05 kHz): the repeated-note test reads the rise
    of this envelope at each re-attack."""
    import librosa
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop)) ** 2
    f = librosa.fft_frequencies(sr=sr, n_fft=2048)
    return _band_db(S, f, 30, 300), hop / sr


TONE_PRE = (0.13, 0.01)      # seconds before the later note's start: the window on the earlier sound
TONE_POST = (0.02, 0.14)     # seconds after it: the window on the later one, past the attack noise
TONE_FFT = 2 ** 15            # zero-padded length: under 1 Hz per bin at 22.05 kHz
TONE_END_DB = 15.0           # a sound that has fallen this much inside a window has ended there
TONE_FLOOR_DB = 30.0         # a partial this far below the strongest one of its window is not there
ODD = (3, 5)                 # the odd partials that are read, each beside its two even neighbours


def _halves_db(y: np.ndarray, sr: int, t0: float, t1: float, pitch: float) -> tuple[np.ndarray, float] | None:
    """Level (dB) between t0 and t1 at every half of `pitch`'s frequency up to its sixth partial, each at its best within
    40 cents: the partials of the pitch and those of the octave under it; and the window's length in periods of the
    pitch. The window ends where the sound does: where the last stretch of one period begins that is within TONE_END_DB
    of the loudest one, when more follows. The edge of a sound that stops inside it has a spectrum of its own. None when it
    is shorter than two periods, where neighbouring partials cannot be told apart."""
    a, b = max(0, round(t0 * sr)), min(len(y), round(t1 * sr))
    f = 440.0 * 2 ** ((pitch - 69) / 12)
    n = round(sr / f)
    if b - a < 2 * n:
        return None
    c = np.concatenate(([0.0], np.cumsum(np.asarray(y[a:b], float) ** 2)))
    e = c[n:] - c[:-n]                                     # the energy of every stretch of one period
    last = int(np.flatnonzero(e >= e.max() * 10 ** (-TONE_END_DB / 10))[-1])
    if last < len(e) - 1:
        b = a + last
        if last < 2 * n:
            return None
    w = np.hanning(b - a)
    S = (np.abs(np.fft.rfft(y[a:b] * w, max(TONE_FFT, b - a))) * 2 / w.sum()) ** 2
    bins = f / 2 * np.arange(1, 2 * (max(ODD) + 1) + 1) * max(TONE_FFT, b - a) / sr
    lo, hi = np.floor(bins * 2 ** (-40 / 1200)).astype(int), np.ceil(bins * 2 ** (40 / 1200)).astype(int)
    return _db(np.array([S[p:q + 1].max() if p < len(S) else 0.0 for p, q in zip(lo, hi)])), (b - a) * f / sr


def _odd_stand(L: np.ndarray, step: int) -> float | None:
    """L: _halves_db; step 2 = the partials of the pitch, 1 = those of the octave under it -> how far the odd partials stand
    over the weaker of their neighbours (dB, mean). One that is not there (TONE_FLOOR_DB) beside a neighbour that is not
    there either says nothing; None when none says anything."""
    floor = L.max() - TONE_FLOOR_DB
    L = np.maximum(L, floor)
    at = [(L[k * step - 1], min(L[(k - 1) * step - 1], L[(k + 1) * step - 1])) for k in ODD]
    at = [a - b for a, b in at if max(a, b) > floor + 1e-9]
    return float(np.mean(at)) if at else None


def tone_changes(y: np.ndarray, notes: list[dict], sr: int = SR) -> list[list[float] | None]:
    """notes: raw bass notes [{t0, t1, pitch}]. Per note that follows one of its pitch: how far the odd partials stand over
    their even neighbours in the sound before its start and in the sound after it, [the higher, the lower] in dB; read for
    the pitch and for the octave under it, whichever differs more. None for the first note, after a note of another
    pitch or in a window too short to tell.
    The level is left out. A leap of an octave that the tracker read as one pitch takes the odd partials of the lower
    note away or brings them: they stand on one side and are gone on the other. A filter that opens, a string that brightens
    or a note that decays moves neighbouring partials together, and the two numbers stay close."""
    out: list[list[float] | None] = [None] * len(notes)
    order = sorted(range(len(notes)), key=lambda i: notes[i]["t0"])
    for j, k in zip(order[:-1], order[1:]):
        a, b = notes[j], notes[k]
        if a["pitch"] != b["pitch"]:
            continue
        t = b["t0"]
        u = _halves_db(y, sr, max(a["t0"], t - TONE_PRE[0]), t - TONE_PRE[1], b["pitch"])
        v = _halves_db(y, sr, t + TONE_POST[0], min(b["t1"], t + TONE_POST[1]), b["pitch"])
        if u is None or v is None:
            continue
        (u, n), (v, m) = u, v
        best = [0.0, 0.0]
        for step in (2, 1) if min(n, m) >= 4 else (2,):         # two periods of the octave under it, too
            s = [_odd_stand(L, step) for L in (u, v)]
            if None not in s and abs(s[0] - s[1]) > best[0] - best[1]:
                best = [max(s), min(s)]
        out[k] = [round(x, 2) for x in best]
    return out


def stem_feats(stems: dict, mix_path) -> dict:
    import librosa
    hop = int(SR * HOP_S)
    out = {"hop_s": hop / SR}
    yb = read_mono(stems["bass"], SR)[0]
    S = np.abs(librosa.stft(yb, n_fft=8192, hop_length=hop)) ** 2
    f = librosa.fft_frequencies(sr=SR, n_fft=8192)
    out["bass_db"] = np.round(_band_db(S, f, 40, 250), 1).tolist()
    out["bass_sub_db"] = np.round(_band_db(S, f, 20, 45), 1).tolist()
    env, ehop = bass_envelope(yb, SR)
    out["bass_env_db"] = np.round(env, 1).tolist()
    out["bass_env_hop_s"] = ehop
    yd = read_mono(stems["drums"], SR)[0]
    D = librosa.stft(yd, n_fft=2048, hop_length=hop)
    H, P = librosa.decompose.hpss(np.abs(D) ** 2, margin=2.0)
    hs, ps = H.sum(0), P.sum(0)
    out["drum_harm"] = np.round(hs / (hs + ps + 1e-12), 3).tolist()
    out["drum_db"] = np.round(_db((np.abs(D) ** 2).sum(0)), 1).tolist()
    yv = read_mono(stems["vocals"], SR)[0]
    ym = read_mono(mix_path, SR)[0]
    out["vocal_db"] = np.round(_db(librosa.feature.rms(y=yv, frame_length=2048, hop_length=hop)[0] ** 2), 1).tolist()
    out["mix_db"] = np.round(_db(librosa.feature.rms(y=ym, frame_length=2048, hop_length=hop)[0] ** 2), 1).tolist()
    return out


def vocal_presence(feats: dict) -> dict:
    """Is there a sung line at all? share of frames where the vocal stem is within 20 dB of the mix and above the
    song's quiet floor."""
    v = np.asarray(feats["vocal_db"])
    m = np.asarray(feats["mix_db"])
    n = min(len(v), len(m))
    v, m = v[:n], m[:n]
    loud = m > np.percentile(m, 95) - 30
    act = (v > m - 20) & (v > np.percentile(m, 95) - 40) & loud
    share = float(act.sum() / max(1, loud.sum()))
    rel = float(np.median(v[loud] - m[loud])) if loud.any() else -99.0
    return {"active_share": round(share, 3), "median_rel_db": round(rel, 1)}


# ----------------------------------------------------------------------------------------- two-pitch salience

BPO = 36                    # CQT bins per octave (3 per semitone)
FMIN_MIDI = 36              # C2


def vocal_cqt(path) -> tuple[np.ndarray, float]:
    import librosa
    y = read_mono(path, SR)[0]
    C = np.abs(librosa.cqt(y, sr=SR, hop_length=256, fmin=librosa.midi_to_hz(FMIN_MIDI), n_bins=BPO * 7,
                           bins_per_octave=BPO))
    return C, 256 / SR


def _bin(p: float) -> float:
    return (p - FMIN_MIDI) * 3


HARM = [(1, 1.0), (2, 0.6), (3, 0.4)]


def two_pitch(col: np.ndarray, p: float, search=range(-9, 10)) -> tuple[float, int | None]:
    """col: CQT magnitude (time-averaged) for one note; p: sung pitch (float MIDI).
    Mask +-50 cents around p's harmonics 1..10, then look for the strongest other pitch q (integer offsets from round(p),
    not unison or octave) using its first three harmonics on the residual; ratio = salience(q) / salience(p)."""
    n = len(col)
    mask = np.ones(n, bool)
    for h in range(1, 11):
        c = _bin(p + 12 * np.log2(h))
        a, b = int(np.floor(c - 1.5)), int(np.ceil(c + 1.5))
        if a < n:
            mask[max(0, a): min(n, b + 1)] = False
    R = np.where(mask, col, 0.0)

    def sal(arr, q, use_mask):
        num = den = 0.0
        for h, w in HARM:
            c = int(round(_bin(q + 12 * np.log2(h))))
            if not 0 <= c < n:
                continue
            if use_mask and not mask[c]:
                continue           # shared with the sung note's harmonics: neither evidence nor penalty
            v = float(arr[max(0, c - 1): c + 2].max())
            num += w * v
            den += w
        return num / den if den else 0.0

    base = sal(col, p, False)
    if base <= 0:
        return 0.0, None
    best, bq = 0.0, None
    p0 = int(round(p))
    for d in search:
        if abs(d) <= 1 or abs(d) == 12:
            continue
        q = p0 + d
        c = int(round(_bin(q)))
        if not 0 <= c < n or not mask[c]:
            continue
        s = sal(R, q, True)
        if s > best:
            best, bq = s, q
    return best / base, bq


def salience_notes(C: np.ndarray, hop: float, notes: list) -> list:
    """notes: [[on, off, pitch_float]] -> [[ratio, alt_pitch]] per note (middle 60 % of each note)."""
    out = []
    for on, off, p in notes:
        a = int((on + 0.2 * (off - on)) / hop)
        b = max(a + 1, int((off - 0.2 * (off - on)) / hop))
        if a >= C.shape[1]:
            out.append([0.0, None])
            continue
        col = C[:, a:b].mean(1)
        r, q = two_pitch(col, float(p))
        out.append([round(r, 3), q])
    return out
