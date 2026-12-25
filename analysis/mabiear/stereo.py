"""Where the two channels cancel in the average that the pitch tools analyse (the ``stereo`` block of their results).

The tools listed in ``TOOLS`` average left and right before they look for pitch or harmony. A sound that is in nearly
opposite phase between the channels (one guitar take per side, a widened or doubled voice) is weakened or erased by
that, while each channel still holds it. This module measures the loss; it changes nothing in any analysis.

One measure, ``cancelling``: STFT of both channels (0.19 s window, 46 ms steps), summed into semitone bands (single
bins where a semitone is narrower than one). In a band and frame, ``mid`` = power of the channel average, ``side`` =
power of half the difference, and mid + side = mean power of the channels. The loss ``10 log10(mid / (mid + side))``
is 0 dB for in-phase sound, -3 dB for a sound in one channel only and for unrelated channels, -6 dB for equal channels
120 degrees apart, -11.7 dB at 150 degrees.

A cell counts when the side has a spectral peak there, within ``CARRY_DB`` of all the sound of its frame, in a frame
within ``QUIET_DB`` of the loud ones. It is cancelling when its own band loses more than ``LOSS_DB`` over ``POOL`` frames
around it. Neighbouring cells make a region (``MIN_FRAMES`` or more). Its seconds are read from the side in a window four
times shorter (``_Side``): from where a sound sets in to where it ends (``_heard``), each for itself, so neither the end of
the long window nor a rest between two sounds adds anything. A sound under ``MIN_SEC`` (a click, a blip) is left out,
however many follow each other. Only the seconds a tool analyses count (``spans``): sound outside them is not reported.

``LOSS_DB`` = 6: half the amplitude. Measured on a tone as strong as its two neighbours: its chroma falls from 0.53 to 0.27 at
this loss, and just past it ``chroma_compare`` calls the tone absent from the recording (``missing_lo`` 0.25). A sound in one
channel stays 3 dB away from the limit: it is not cancellation and is not reported.

What it cannot see (``LIMIT_TEXT``): a sound that cancels under a louder centred one of the same band, which below about
130 Hz takes in the semitones next to it. It is a measure of two channels: a file with more raises ``NotMeasured``.
"""
from __future__ import annotations

import functools
import math
from pathlib import Path

from . import io
from .io import EarError, r

# Every tool that estimates pitch or harmony from a channel average (tests/test_stereo.py walks this list).
TOOLS = ("stem_melody_notes", "stem_bass_notes", "stem_chords", "lead_check", "chroma_compare", "structure_repeats")

LOSS_DB = 6.0
CARRY_DB = 20.0
QUIET_DB = 30.0
FLOOR = 1e-8                # mean square (-80 dBFS): below this there is no sound
WIN_SEC = 8192 / 44100
POOL = 5
MIN_FRAMES = 5              # of a region: a click or a passing beat between two notes lasts fewer
MIN_SEC = 0.08              # of a sound without a break: a 16th note at 150 BPM is 0.1 s
MIN_PART = 0.05             # of the part of it that the tool analyses in one measure
GONE = 0.3                  # of its amplitude: less is left of a sound two steps after it ended
SHORT_WIN = WIN_SEC / 4     # the window that times it
CHROMA_RANGE = (24, 108)    # what chroma_cqt covers: C1, 7 octaves
MAX_MEASURES = 40
MAX_BANDS = 4
BATCH = 256
LIMIT_TEXT = ("loss_db = power of the channel average over the mean power of the channels (0 = in phase, -3 = in one channel "
              "only, not reported). Not seen: a sound that cancels under a louder centred sound of the same semitone, or "
              "below about 130 Hz of the next one; no warning is not a proof that nothing cancels. The note names are those of "
              "frequency bands, not of detected notes: low noise that differs between the sides (rumble) is reported as well")


class NotMeasured(EarError):
    """The loss of a channel average is defined here for two channels only."""

    def __init__(self, files: list[Path], channels: int):
        super().__init__("STEREO_NOT_MEASURED", f"채널이 {channels}개인 소리의 좌우 상쇄는 재지 않습니다.",
                         {"files": [p.name for p in files], "channels": channels})
        self.files, self.channels = files, channels


def read_channels(plus: list[Path], minus: list[Path], t0: float, t1: float, front: bool = False):
    """The sum of ``plus`` less ``minus`` between t0 and t1 with left and right kept: (x (n, 2), rate, start second). None
    when every file is mono or the channels are the same: averaging then loses nothing. The files' own rate if they share
    one, else the one the tools analyse at. A file of more than two channels raises NotMeasured, or with ``front`` gives its
    first two (lead_check on a mix)."""
    import numpy as np

    files = [(p, 1.0) for p in plus] + [(p, -1.0) for p in minus]
    infos = [io.probe(p) for p, _ in files]
    wide = [(p, i["channels"]) for (p, _), i in zip(files, infos) if i["channels"] > 2]
    if wide and not front:
        raise NotMeasured([p for p, _ in wide], max(c for _, c in wide))
    if all(i["channels"] < 2 for i in infos):
        return None
    rates = {i["sample_rate"] for i in infos}
    sr = rates.pop() if len(rates) == 1 else io.ANALYSIS_SR
    a = max(0, int(math.floor(t0 * sr)))
    n = int(math.ceil(min([t1] + [i["duration_sec"] for i in infos[:len(plus)]]) * sr)) - a
    if n <= 0:
        return None
    x = np.zeros((n, 2), np.float32)
    for (path, sign), info in zip(files, infos):
        rate = info["sample_rate"]
        try:
            d, _ = io._sf().read(str(path), dtype="float32", always_2d=True, start=min(info["frames"], round(a / sr * rate)),
                                 stop=min(info["frames"], math.ceil((a + n) / sr * rate)))
        except Exception as e:
            raise EarError("AUDIO_READ_FAILED", f"오디오를 읽지 못했습니다: {path}", {"path": str(path), "reason": str(e)})
        if not len(d):
            continue
        d = d[:, :2]                                        # a mono file goes to both sides
        if rate != sr:
            import librosa

            d = librosa.resample(d, orig_sr=rate, target_sr=sr, res_type="soxr_hq", axis=0)
        k = min(n, len(d))
        x[:k] += sign * d[:k]
    if np.array_equal(x[:, 0], x[:, 1]):
        return None
    return x, sr, a / sr


def _bands(x, sr: int, lo: float, hi: float, side_k: float):
    """Band powers (mean square) per frame: both channels (mean), mid and, for side_k > 0, mid less side_k x side; the
    bands' semitones and edges in Hz; the step in seconds."""
    import numpy as np
    from numpy.lib.stride_tricks import sliding_window_view
    from scipy.fft import next_fast_len, rfft

    n = next_fast_len(int(round(WIN_SEC * sr)), real=True)
    hop = n // 4
    df = sr / n
    b0 = max(1, int(math.floor(_hz(lo - 0.5) / df)))
    b1 = min(n // 2, int(math.ceil(_hz(hi + 0.5) / df))) + 1
    semi = np.round(69 + 12 * np.log2(np.arange(b0, b1) * df / 440.0)).astype(int)
    first = np.concatenate([[0], np.nonzero(np.diff(semi))[0] + 1])
    last = np.concatenate([first[1:], [semi.size]]) - 1
    w = np.hanning(n + 1)[:n].astype(np.float32)
    scale = 2.0 / (n * float(np.sum(w ** 2)))
    nf = 1 + len(x) // hop
    y = [sliding_window_view(np.pad(x[:, c], (n // 2, n)), n)[::hop] for c in range(2)]
    out = [np.zeros((nf, first.size), np.float32) for _ in range(3)]
    for f0 in range(0, nf, BATCH):
        f1 = min(nf, f0 + BATCH)
        X = [rfft(c[f0:f1] * w, axis=1, workers=2)[:, b0:b1] for c in y]
        mid = (X[0] + X[1]) / 2
        got = [sum(c.real ** 2 + c.imag ** 2 for c in X) / 2, mid.real ** 2 + mid.imag ** 2]
        if side_k > 0:
            got.append(np.maximum(np.abs(mid) - side_k * np.abs(X[0] - X[1]) / 2, 0.0) ** 2)
        for o, g in zip(out, got):
            o[f0:f1] = np.add.reduceat(g, first, axis=1) * scale
    edges = np.stack([(b0 + first - 0.5) * df, (b0 + last + 0.5) * df], axis=1)
    return out, semi[first], edges, hop / sr


def _hz(midi: float) -> float:
    return 440.0 * 2.0 ** ((midi - 69.0) / 12.0)


def _cells(P, M, S, used):
    """(frames x bands: cells whose own band loses more than LOSS_DB; the regions of cells that carry sound and cancel, as
    labels; [(label, its slices)] of those of MIN_FRAMES or more). ``used`` = share of each frame the tool analyses: what
    counts as loud is taken from there. None when there are none."""
    import numpy as np
    from scipy.ndimage import binary_closing, binary_dilation, find_objects, label, maximum_filter1d, uniform_filter1d

    total = P.sum(axis=1)
    loud = total[(total > FLOOR) & (used > 0)]
    if not loud.size:
        return None
    heard = total >= max(FLOOR, float(np.percentile(loud, 95)) * 10 ** (-QUIET_DB / 10))
    carry = (S >= maximum_filter1d(S, 3, axis=1)) & (S >= total[:, None] * 10 ** (-CARRY_DB / 10)) & heard[:, None]
    Pp, Mp = (uniform_filter1d(A.astype(np.float64), POOL, axis=0, mode="constant") for A in (P, M))
    limit = 10 ** (-LOSS_DB / 10)                           # each band alone: a centred tone a semitone away hides nothing
    got = carry & (Mp < Pp * limit)
    got = binary_closing(got, np.ones((3, 1))) | got
    # pooling reaches up to POOL // 2 frames less far than the loss itself where the sound was in phase before or after
    grown = binary_dilation(got, np.ones((3, 3)), iterations=POOL // 2, mask=got | (carry & (M < P * limit)))
    lab, _ = label(grown, np.ones((3, 3)))
    regions = []
    for i, at in enumerate(find_objects(lab), 1):
        rows = np.nonzero(((lab[at] == i) & got[at]).any(axis=1))[0]
        if rows[-1] - rows[0] + 1 >= MIN_FRAMES:
            regions.append((i, at))
    return Mp < Pp * limit, lab, regions


@functools.lru_cache(maxsize=256)
def _edge_level(bins: int) -> float:
    """What is left of a steady tone's amplitude in a band of ``bins`` / 4 bins to each side of it when the sound begins or
    ends at the middle of the window: 0.5 at the tone itself, towards 0.71 (half the energy) in a wide band."""
    import numpy as np

    w = np.hanning(65)[:64]
    half, whole = (np.abs(np.fft.fft(v, 1024)) ** 2 for v in (w * (np.arange(64) < 32), w))
    k = np.arange(-4 * bins, 4 * bins + 1)
    return float(np.sqrt(half[k].sum() / whole[k].sum()))


class _Side:
    """Half the difference of the channels in short windows (SHORT_WIN; twice that for bands too low for three periods in
    one), a quarter of a window apart: when a sound of a region is there. Computed in pieces, where a region asks for it."""

    def __init__(self, x, sr: int, start: float, top: float):
        self.x, self.sr, self.start, self.top = x, sr, start, top
        self.y, self.got = {}, {}

    def _power(self, n: int, c: int):
        """Frames c * BATCH to (c + 1) * BATCH of window n: power (mean square) per bin, up to ``top`` Hz and a few more."""
        import numpy as np
        from numpy.lib.stride_tricks import sliding_window_view
        from scipy.fft import rfft

        if (n, c) not in self.got:
            if n not in self.y:
                self.y[n] = sliding_window_view(np.pad((self.x[:, 0] - self.x[:, 1]) / 2, (n // 2, n)), n)[::n // 4]
            w = np.hanning(n + 1)[:n].astype(np.float32)
            X = rfft(self.y[n][c * BATCH:(c + 1) * BATCH] * w, axis=1, workers=2)[:, :int(self.top * n / self.sr) + 4]
            self.got[n, c] = (X.real ** 2 + X.imag ** 2) * (2.0 / (n * float(np.sum(w ** 2))))
        return self.got[n, c]

    def band(self, lo: float, hi: float, t0: float, t1: float):
        """(amplitude per frame of lo..hi Hz from t0 to t1, the first frame's second, the step, ``_edge_level`` of the band)."""
        import numpy as np
        from scipy.fft import next_fast_len

        n = 4 * next_fast_len(int(round(SHORT_WIN * self.sr / 4 * (1 if lo * SHORT_WIN >= 3 else 2))), real=True)
        step, mid = n / 4 / self.sr, round((lo + hi) / 2 * n / self.sr)
        k0, k1 = max(1, min(mid - 1, int(lo * n / self.sr))), max(mid + 1, math.ceil(hi * n / self.sr))
        f0, f1 = max(0, math.floor((t0 - self.start) / step)), math.ceil((t1 - self.start) / step) + 1
        power = [self._power(n, c)[max(0, f0 - c * BATCH):f1 - c * BATCH, k0:k1 + 1].sum(axis=1) for c in range(f0 // BATCH, (f1 - 1) // BATCH + 1)]
        return np.sqrt(np.concatenate(power)), self.start + f0 * step, step, _edge_level(min(120, 2 * (k1 - k0 + 1)))


def _heard(amp, floor, t0: float, step: float, level: float) -> list[tuple[float, float]]:
    """The seconds in which a sound with this amplitude per frame (from t0) is there. It has ended when it falls under GONE
    of what it had in the two frames before, or under ``floor`` (CARRY_DB below the sound around it); a decaying note has
    not, nor when it is struck again. The edge itself is where the amplitude passes ``level`` of the sound."""
    import numpy as np
    from scipy.ndimage import maximum_filter1d

    there = (amp >= GONE * maximum_filter1d(amp, 5)) & (amp >= floor) & (amp > 0)
    for f in np.nonzero(~there)[0]:                         # quieter than the next stroke, but not than what it had
        there[f] = f > 0 and there[f - 1] and amp[f] >= max(floor[f], GONE * amp[max(0, f - 2):f].max())

    def at(i, h):                                           # the second between frames i and i + 1 at which it passes h
        return t0 + step * (i + (h - amp[i]) / (amp[i + 1] - amp[i]))

    out, edges = [], np.nonzero(np.diff(np.concatenate([[0], there, [0]])))[0]
    for i, j in zip(edges[::2].tolist(), edges[1::2].tolist()):                  # frames i to j - 1
        a, b = t0 + step * (i - 0.5), t0 + step * (j - 0.5)
        h, k = level * amp[i:min(j, i + 3)].max(), max(i - 1, 0)
        if amp[k] < h:
            while amp[k + 1] < h:
                k += 1
            a = at(k, h)
        h, k = level * amp[max(i, j - 3):j].max(), min(j, len(amp) - 1)
        if amp[k] < h:
            while amp[k] < h:
                k -= 1
            b = at(k, h)
        if b > a:
            out.append((float(a), float(b)))
    return out


def _merged(spans) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + 1e-9:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _share(spans, t, step: float):
    """The part of each frame's step that lies in the spans (merged), 0..1."""
    import numpy as np

    x = np.array([v for s in spans for v in s])
    y = np.concatenate([[0.0], np.cumsum(np.diff(x) * (np.arange(len(x) - 1) % 2 == 0))])
    return (np.interp(t + step / 2, x, y) - np.interp(t - step / 2, x, y)) / step


def _db(a: float, b: float) -> float:
    return max(-60.0, 10 * math.log10(max(a, 1e-30) / max(b, 1e-30)))


def cancelling(plus: list[Path], minus: list[Path], spans: list[tuple[int, float, float]], lo: float, hi: float,
               side_k: float = 0.0, front: bool = False) -> dict | None:
    """The one measure. ``spans`` = [(measure, start, end)] in seconds of the audio, the seconds the tool analyses (a measure
    may have several, and the same seconds may serve two measures); ``lo``..``hi`` = MIDI range the tool listens to. None
    when nothing cancels; NotMeasured (an EarError) for a file of more than two channels unless ``front``."""
    import numpy as np
    from scipy.ndimage import maximum_filter1d

    at: dict[int, list] = {}
    for m, a, b in spans:
        if b > a:
            at.setdefault(int(m), []).append((float(a), float(b)))
    if not at:
        return None
    at = {m: _merged(x) for m, x in at.items()}
    every = _merged(s for x in at.values() for s in x)
    got = read_channels(plus, minus, max(0.0, every[0][0] - 2 * WIN_SEC), every[-1][1] + 2 * WIN_SEC, front)
    if got is None:
        return None
    x, sr, start = got
    (P, M, K), semi, edges, step = _bands(x, sr, lo, hi, side_k)
    S = np.maximum(P - M, 0.0)
    t = start + np.arange(len(P)) * step
    used = _share(every, t, step)
    found = _cells(P, M, S, used)
    if found is None:
        return None
    lossy, lab, regions = found
    side, end = _Side(x, sr, start, float(edges[-1, 1])), start + len(x) / sr
    ma = np.array([(m, a, b) for m, x_ in at.items() for a, b in x_])
    parts: dict[int, list] = {}                             # measure -> [(first band, last band, seconds, P, M, K per band)]
    near = np.zeros(P.shape, bool)
    for k, (fs, bs) in regions:
        f0, f1, g0, g1 = fs.start, fs.stop, bs.start, bs.stop
        if not used[max(0, f0 - 1):f1 + 1].any():
            continue
        wide = slice(max(0, g0 - 1), g1 + 1)
        a, b = float(t[f0]) - 1.5 * step, float(t[f1 - 1]) + 1.5 * step       # its first frame lies up to 1.2 steps after the edge
        amp, t0, short, level = side.band(float(edges[wide][0, 0]), float(edges[wide][-1, 1]), a, b)
        w0, w1 = max(0, f0 - 3), min(len(P), f1 + 3)
        near_by = maximum_filter1d(np.sqrt(S[w0:w1, wide].sum(axis=1)), 5)
        secs = _heard(amp, 10 ** (-CARRY_DB / 20) * np.interp(t0 + short * np.arange(len(amp)), t[w0:w1], near_by), t0, short, level)
        # a side that goes on past the region (the loss begins or ends in the middle of a sound): to its first and last frame
        lo_ = max(start, a + step) if secs and secs[0][0] < t0 else start
        hi_ = min(end, b - step) if secs and secs[-1][1] > t0 + short * (len(amp) - 1) else end
        secs = [(max(lo_, c), min(hi_, d)) for c, d in secs if min(hi_, d) - max(lo_, c) >= MIN_SEC]
        if not secs:
            continue
        cells = lab[fs, bs] == k
        hit = np.nonzero((ma[:, 1] < secs[-1][1]) & (ma[:, 2] > secs[0][0]))[0]
        for m in dict.fromkeys(ma[hit, 0].astype(int).tolist()):
            inside = [(max(a, c), min(b, d)) for a, b in secs for c, d in at[m] if min(b, d) - max(a, c) >= MIN_PART]
            if not inside:
                continue
            w = (_share(_merged(inside), t[fs], step)[:, None] * cells)
            p = (P[fs, bs] * w).sum(axis=0)
            if p.any():
                parts.setdefault(m, []).append((g0, g1, inside, p, (M[fs, bs] * w).sum(axis=0), (K[fs, bs] * w).sum(axis=0)))
        near[fs, wide] |= (cells.any(axis=1) & (used[fs] > 0))[:, None] & lossy[fs, wide]
    if not parts:
        return None
    total: dict[str, float] = {}
    rows = []
    for m in sorted(parts):
        bands = []
        for group in _groups(sorted(parts[m], key=lambda x_: x_[:2])):
            g0, g1 = min(x_[0] for x_ in group), max(x_[1] for x_ in group)
            p, mid, less = np.zeros((3, g1 - g0))
            for a, b, _, *powers in group:
                for acc, v in zip((p, mid, less), powers):
                    acc[a - g0:b - g0] += v
            on = np.nonzero(p)[0]
            best = semi[g0 + int(np.argmax(p))]
            pitch = io.PITCH_NAMES[best % 12] + str(best // 12 - 1)
            total[pitch] = total.get(pitch, 0.0) + float(p.sum())
            bands.append((float(p.sum()), {
                "note": pitch, "hz": [r(float(edges[g0 + on[0], 0]), 0), r(float(edges[g0 + on[-1], 1]), 0)],
                "sec": r(sum(b - a for a, b in _merged(s for x_ in group for s in x_[2])), 2),
                "loss_db": r(_db(float(mid.sum()), float(p.sum())), 1),
                **({"loss_side_k_db": r(_db(float(less.sum()), float(p.sum())), 1)} if side_k > 0 else {})}))
        bands.sort(key=lambda x_: -x_[0])
        rows.append((sum(x_[0] for x_ in bands), {"measure": m, "bands": [x_[1] for x_ in bands[:MAX_BANDS]], "bands_total": len(bands)}))
    kept = sorted(sorted(rows, key=lambda x_: -x_[0])[:MAX_MEASURES], key=lambda x_: x_[1]["measure"])
    return {"affected_pct": r(100 * float(((P * near).sum(axis=1) * used).sum()) / float((P.sum(axis=1) * used).sum()), 1),
            "strongest": sorted(total, key=lambda k: -total[k])[:3], "measures_at": ranges(sorted(parts)), "measures_total": len(rows),
            "measures": [x_[1] for x_ in kept], **({"side_k": side_k} if side_k > 0 else {})}


def _groups(parts: list) -> list[list]:
    """Regions of one measure (sorted by band) whose bands touch: the same or neighbouring notes."""
    out: list[list] = []
    end = -1
    for x in parts:
        if out and x[0] <= end:
            out[-1].append(x)
        else:
            out.append([x])
        end = max(end, x[1]) if len(out[-1]) > 1 else x[1]
    return out


def ranges(ms: list[int]) -> list[list[int]]:
    out: list[list[int]] = []
    for m in ms:
        if out and m == out[-1][1] + 1:
            out[-1][1] = m
        else:
            out.append([m, m])
    return out


SIGNAL_KO = {"original": "원곡", "render": "렌더", "bass": "베이스 스템", "harmony": "화음 소리", "stem": "스템"}


def block(signals: list[dict]) -> dict | None:
    """The ``stereo`` block of a tool's result, None when no signal cancels. A signal = the arguments of
    ``cancelling`` plus ``name``: one per channel average the tool analyses."""
    found, skipped = [], []
    for s in signals:
        try:
            got = cancelling(s["plus"], s.get("minus") or [], s["spans"], s["lo"], s["hi"], s.get("side_k") or 0.0, s.get("front") or False)
        except NotMeasured as e:
            skipped.append({"signal": s["name"], "files": [p.name for p in e.files], "channels": e.channels,
                            "reason": "the loss of the channel average is defined for two channels"})
            continue
        if got:
            found.append({"signal": s["name"], "files": [p.name for p in s["plus"]], "range_midi": [r(s["lo"], 1), r(s["hi"], 1)], **got})
    if not found and not skipped:
        return None
    return {"warning": warning(found, skipped, len(signals) > 1), "signals": found, **({"not_measured": skipped} if skipped else {}),
            "limit": {"loss_db": -LOSS_DB, "min_sec": MIN_SEC, "meaning": LIMIT_TEXT}}


def warning(found: list[dict], skipped: list[dict], several: bool) -> str:
    """One line for the reader: what was seen, what it can cause, what to do; and what was not measured."""
    seen = []
    for s in found:
        at = "·".join(f"{a}" if a == b else f"{a}–{b}" for a, b in s["measures_at"][:6]) + ("…" if len(s["measures_at"]) > 6 else "")
        seen.append((f"{SIGNAL_KO.get(s['signal'], s['signal'])} " if several else "")
                    + f"{at}마디 {'·'.join(s['strongest'])} 부근(잰 소리의 {s['affected_pct']:g}%)")
    k = next((s["side_k"] for s in found if s.get("side_k")), None)
    said = [", ".join(seen) + f"에서 좌우 소리가 서로 지워져 이 도구가 듣는 좌우 평균이 {LOSS_DB:g} dB 넘게 작아졌다"
            + (f"(side_k {k:g}가 더 깎음)" if k else "")
            + ". 실제 음이 빠지거나 약하게 잡힐 수 있으니, 왼쪽과 오른쪽을 따로 재거나 들어 본다"] if found else []
    said += [", ".join(f"{'·'.join(s['files'])}(채널 {s['channels']}개)" for s in skipped)
             + "에서는 재지 않았다. 재는 것은 두 채널까지다"] if skipped else []
    if any(int(name.lstrip("ABCDEFG#")) < 3 for s in found for name in s["strongest"]):        # below C3, 131 Hz
        said.insert(1, "음이름은 주파수 대역 표시라, 낮은 대역은 실제 음이 아니라 저음 잡음일 수도 있다")
    return "좌우 상쇄: " + ". ".join(said)


def line(blk: dict | None) -> str:
    return f"\n경고: {blk['warning']}" if blk else ""


# ---------------------------------------------------------------- measures of a tool, in seconds of the audio

def grid_spans(grid: dict, n: int, t0: float | None = None, t1: float | None = None) -> list[tuple[int, float, float]]:
    """n measures of the fixed grid in a result (its ``grid`` block), cut to t0..t1."""
    num, den = (int(v) for v in grid["time_signature"].split("/"))
    sec = num * 4 / den * 60.0 / grid["bpm"]
    out = [(grid["measure_offset"] + i, grid["first_downbeat_sec"] + i * sec, grid["first_downbeat_sec"] + (i + 1) * sec)
           for i in range(n)]
    return [(m, a if t0 is None else max(a, t0), b if t1 is None else min(b, t1)) for m, a, b in out]


def file_spans(path: Path, grid: dict, t0: float | None = None, t1: float | None = None):
    """Every measure of the fixed grid up to the end of the file."""
    whole, = grid_spans(grid, 1)
    n = math.ceil(max(0.0, io.probe(path)["duration_sec"] - whole[1]) / (whole[2] - whole[1]))
    return grid_spans(grid, n, t0, t1)


def align_spans(al: dict, measures: list[int]) -> list[tuple[int, float, float]]:
    """The recording's seconds of the measures in an align result; a measure with a cut inside has several."""
    from .align import cut_bars

    cuts = cut_bars(al)
    rows = {int(m["measure"]): m for m in al["measures"]}
    return [(m, a, b) for m in measures if m in rows
            for a, b in (cuts[m].bar if m in cuts else [(rows[m]["orig_start_sec"], rows[m]["orig_end_sec"])])]


def score_spans(tmap, notes: list[dict]) -> list[tuple[int, float, float]]:
    """The recording's seconds of the notes, by measure (TickMap): each note from its start to its end as lead_check judges
    it, with its own time correction, split at the bar lines it is held over. A note that meets a cut ends there."""
    at: dict[int, list] = {}
    for n in notes:
        t0, end, off = int(n["tick"]), int(n["tick"]) + int(n["len"]), (n.get("time_offset_ms") or 0) / 1000
        a, last = tmap.span(t0, end - t0)
        tick = t0
        while tick < end and a < last:
            m, start, tpm, _ = tmap._measure_row(tick)
            after = next((row[1] for row in tmap.measures if row[1] > tick), end)       # a bar may be cut short, or missing
            tick = min(v for v in (end, start + tpm, after) if v > tick)
            b = min(last, tmap.span(t0, tick - t0)[1])
            if b > a:
                at.setdefault(m, []).append((a + off, b + off))
            a = b
    return [(m, a, b) for m in sorted(at) for a, b in _merged(at[m])]


def sung_spans(path: Path, grid: dict, notes: list[dict], t0: float | None, t1: float | None):
    """``file_spans`` of t0..t1, wider where a reported note reaches over them: such a note is analysed whole."""
    if t0 is not None:
        t0 = min([t0] + [n["sec"] for n in notes])
    if t1 is not None:
        t1 = max([t1] + [n["sec_end"] for n in notes])
    return file_spans(path, grid, t0, t1)
