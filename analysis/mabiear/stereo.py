"""Where the two channels cancel in the average that the pitch tools analyse (the ``stereo`` block of their results).

The tools listed in ``TOOLS`` average left and right before they look for pitch or harmony. A sound that is in nearly
opposite phase between the channels (one guitar take per side, a widened or doubled voice) is weakened or erased by
that, while each channel still holds it. This module measures the loss; it changes nothing in any analysis. The tools that
write a mono file to listen to lose the same sound in it and say so with ``mono_block``; ``open_block`` is for notes in seconds.
The tools of ``LEVEL_TOOLS`` read attacks, levels or silence from that average: for them ``level`` measures whole measures.

Every block says in ``handled`` what the tool did about the loss: "warned" = nothing, it read the average (or wrote it), so
the sound may be missing from its result.

The measure of the pitch tools, ``cancelling``: STFT of both channels (0.19 s window, 46 ms steps), summed into semitone bands (single
bins where a semitone is narrower than one). In a band and frame, ``mid`` = power of the channel average, ``side`` =
power of half the difference, and mid + side = mean power of the channels. The loss ``10 log10(mid / (mid + side))``
is 0 dB for in-phase sound, -3 dB for a sound in one channel only and for unrelated channels, -6 dB for equal channels
120 degrees apart, -11.7 dB at 150 degrees.

A cell counts when the side has a spectral peak there, within ``CARRY_DB`` of all the sound of its frame, in a frame
within ``QUIET_DB`` of the loud ones. It is cancelling when its own band loses more than ``LOSS_DB`` over ``POOL`` frames
around it. Neighbouring cells make a region (``MIN_FRAMES`` or more). Its seconds are read from the side in a window four
times shorter (``_side``): from where a sound sets in to where it ends (``_heard``), each for itself, so neither the end of
the long window nor a rest between two sounds adds anything. A sound under ``MIN_SEC`` (a click, a blip) is left out,
however many follow each other. Only the seconds a tool analyses count (``spans``): sound outside them is not reported.

``LOSS_DB`` = 6: half the amplitude. Measured on a tone as strong as its two neighbours: its chroma falls from 0.53 to 0.27 at
this loss, and just past it ``chroma_compare`` calls the tone absent from the recording (``missing_lo`` 0.25). A sound in one
channel stays 3 dB away from the limit: it is not cancellation and is not reported. It is the limit of every tool; a caller that
wants only the stronger losses gives its own (``loss_db`` of ``cancelling``, ``block`` and ``open_block``).

The measure of the others, ``level``: the power of the average over one whole measure of the music, all frequencies together,
against the mean power of the channels, with the same limit. A measure counts when its channels carry sound: within ``QUIET_DB`` of
the loudest second (the residue that a separation leaves in the rests of a stem may differ between the sides), above ``FLOOR``, and
not silent by the rule that calls a measure silent (chroma.py). A tool must not call a measure silent that is named so (``measures_of``).

Both measures read the whole file, whatever part of it a tool was asked for: what counts as sound, and where the frames lie, never
depends on the ``spans``. A rest looked at alone is still a rest, and a measure gets the same answer alone and among the others.
They read it piece by piece (``_Sum``) and keep a value per frame or second, not the sound, so that the length of a recording costs time and no memory.

A sample that is not a number, or far beyond any level (``MAX_SAMPLE``), is damaged: it counts as 0 on both sides, and the measure that
holds it is not measured but named in ``not_measured``.

What it cannot see (``LIMIT_TEXT``): a sound that cancels under a louder centred one of the same band, which below about
130 Hz takes in the semitones next to it. It is a measure of two channels: ``cancelling`` refuses a file with more
(``NotMeasured``); ``block`` takes such a file as the tools do, as the average of its channels, measures the files beside it
and names it in ``not_measured``.
"""
from __future__ import annotations

import contextlib
import functools
import math
from pathlib import Path

from . import io
from .io import EarError, r

# Every tool that estimates pitch or harmony from a channel average (tests/test_stereo.py walks this list).
TOOLS = ("stem_melody_notes", "stem_bass_notes", "stem_chords", "lead_check", "chroma_compare", "structure_repeats")
# Every tool that reads attacks, levels, texture or silence from one (tests/test_stereo_measures.py walks this one).
LEVEL_TOOLS = ("align", "onset_compare", "richness_compare", "compare_renders", "stem_drum_hits", "downbeat_check",
               "chroma_compare", "structure_repeats")

WARNED = "warned"           # ``handled`` of a block
LOSS_DB = 6.0
CARRY_DB = 20.0
QUIET_DB = 30.0
FLOOR = 1e-8                # mean square (-80 dBFS): below this there is no sound
MAX_SAMPLE = 1e6            # +120 dBFS: only a damaged sample of a float file is larger
WIN_SEC = 8192 / 44100
POOL = 5
MIN_FRAMES = 5              # of a region: a click or a passing beat between two notes lasts fewer
MIN_SEC = 0.08              # of a sound without a break: a 16th note at 150 BPM is 0.1 s
MIN_PART = 0.05             # of the part of it that the tool analyses in one measure
GONE = 0.3                  # of its amplitude: less is left of a sound two steps after it ended
SHORT_WIN = WIN_SEC / 4     # the window that times it
SLOT_SEC = 0.1              # of a result without measures: the spans measured, one every half of this
CHROMA_RANGE = (24, 108)    # what chroma_cqt covers: C1, 7 octaves
MAX_MEASURES = 40
MAX_BANDS = 4
BATCH = 256                 # frames worked on at a time
FFTS = 64                   # of these in one transform
PIECE = 4 * BATCH           # frames whose regions are looked for at a time, fewer than io.BACK_SEC
GROUP = 4 * PIECE           # frames of the regions that are timed at a time
REACH = 3 * (POOL // 2)     # frames that a cell depends on to each side: pooled, closed, grown
KEEP_BYTES = 32 << 20       # of band powers: those of a song, so that each is worked out once
DAMAGED_KEPT = 1 << 16      # damaged frames of a file up to which their numbers are kept for the next call
LIMIT_TEXT = ("loss_db = power of the channel average over the mean power of the channels (0 = in phase, -3 = in one channel "
              "only, not reported). Not seen: a sound that cancels under a louder centred sound of the same semitone, or "
              "below about 130 Hz of the next one, or in a passage 30 dB below the loud ones of the file; no warning is not a "
              "proof that nothing cancels. The note names are those of frequency bands, not of detected notes: low noise that "
              "differs between the sides (rumble) is reported as well")
LEVEL_TEXT = ("A signal without range_midi: loss_db = the same for all the sound of a whole measure (or second). Not seen there: a part "
              "that cancels under others that do not, a short hit, a loss of less than most of the measure, a measure 30 dB below the "
              "loudest second of the file or under -80 dBFS; no warning is not a proof that nothing cancels")


class NotMeasured(EarError):
    """The loss of a channel average is defined here for two channels only."""

    def __init__(self, files: list[Path], channels: int):
        super().__init__("STEREO_NOT_MEASURED", f"채널이 {channels}개인 소리의 좌우 상쇄는 재지 않습니다.",
                         {"files": [p.name for p in files], "channels": channels})
        self.files, self.channels = files, channels


def _wide(files: list[Path]) -> dict[int, list[Path]]:
    """The files of more than two channels, by their number of channels."""
    out: dict[int, list[Path]] = {}
    for p in files:
        n = io.probe(p)["channels"]
        if n > 2:
            out.setdefault(n, []).append(p)
    return out


class _Track:
    """One file of a ``_Sum`` at the rate of the sum. One that is brought to another rate is read from its beginning on."""

    def __init__(self, path: Path, info: dict, sr: int, stop: int, average: bool):
        self.path, self.rate, self.sr, self.stop = path, info["sample_rate"], sr, stop
        self.mean, self.width = average and info["channels"] > 2, 2 if info["channels"] == 2 or info["channels"] > 2 and not average else 1
        self.end = stop if self.rate == sr else math.ceil(stop * sr / self.rate)
        self.stream = None if self.rate == sr else io.Forward(self._resampled, io.BACK_SEC * sr)

    def _two(self, x):
        """Damaged samples taken out. A mono file goes to both sides, and so does the mean of a wide one."""
        io.silence_damage(x, MAX_SAMPLE, io.FRAMES)
        return x.mean(axis=1, keepdims=True) if self.mean else x[:, :2]

    def _resampled(self):
        import numpy as np
        import soxr

        stream = soxr.ResampleStream(self.rate, self.sr, self.width, dtype="float32", quality="soxr_hq")
        for x, last in io.audio_pieces(self.path, self.stop):
            yield stream.resample_chunk(np.ascontiguousarray(self._two(x), np.float32), last=last)

    def close(self) -> None:
        if self.stream is not None:
            self.stream.close()

    def read(self, i: int, j: int):
        """Its samples i to j (n, 1 or 2), fewer when it ends before."""
        import numpy as np

        j = min(j, self.end)
        if j <= i:
            return np.zeros((0, 1), np.float32)
        return self._two(io.read_part(self.path, i, j)) if self.stream is None else self.stream.read(i, j)

    def damaged(self):
        """``io.damaged_frames`` of what is used of the file."""
        import numpy as np

        def few():
            out = [np.zeros(0, np.int64)]
            for frames in io.damaged_frames(self.path, self.stop, MAX_SAMPLE):
                out.append(frames)
                if sum(map(len, out)) > DAMAGED_KEPT:
                    return None
            return np.concatenate(out)

        got = io.kept([self.path], ("damaged frames", self.stop), few)
        return io.damaged_frames(self.path, self.stop, MAX_SAMPLE) if got is None else [got] if len(got) else []


class _Sum:
    """The sum of ``plus`` less ``minus`` with left and right kept, read piece by piece: whatever the length of the files, no more of
    them is in memory than what is worked on. ``sr`` = the files' own rate if they share one, else the one the tools analyse at; ``n``
    = its samples. A damaged sample (``MAX_SAMPLE``) is 0 in it on both sides."""

    def __init__(self, tracks: list[tuple[_Track, float]], sr: int, n: int):
        self.tracks, self.sr, self.n = tracks, sr, n
        self.how = sr, n, tuple((t.stop, t.mean, t.width, sign) for t, sign in tracks)

    def kept(self, what: tuple, make):
        """What depends on the sum alone and on ``what`` (``io.kept``)."""
        return io.kept([t.path for t, _ in self.tracks], (*what, self.how), make)

    @classmethod
    def of(cls, plus: list[Path], minus: list[Path], front: bool = False, average: bool = False) -> _Sum | None:
        """None when every file is mono: averaging then loses nothing. A file of more than two channels raises NotMeasured, or gives
        with ``front`` its first two (lead_check on a mix), with ``average`` the mean of them all on both sides, which is what a tool
        adds of it."""
        files = [(p, 1.0) for p in plus] + [(p, -1.0) for p in minus]
        infos = [io.probe(p) for p, _ in files]
        wide = [(p, i["channels"]) for (p, _), i in zip(files, infos) if i["channels"] > 2]
        if wide and not (front or average):
            raise NotMeasured([p for p, _ in wide], max(c for _, c in wide))
        if all(i["channels"] < 2 or (average and i["channels"] > 2) for i in infos):
            return None
        rates = {i["sample_rate"] for i in infos}
        sr = rates.pop() if len(rates) == 1 else io.ANALYSIS_SR
        n = int(math.ceil(min(i["duration_sec"] for i in infos[:len(plus)]) * sr))
        for p, _ in files:
            io.note_read(p)
        return cls([(_Track(p, i, sr, min(i["frames"], math.ceil(n / sr * i["sample_rate"])), average), sign)
                    for (p, sign), i in zip(files, infos)], sr, n) if n > 0 else None

    def close(self) -> None:
        for track, _ in self.tracks:
            track.close()

    def read(self, i: int, j: int):
        """Samples i to j: (j - i, 2), 0 before the beginning and past the end."""
        import numpy as np

        x, a = np.zeros((j - i, 2), np.float32), max(i, 0)
        for track, sign in self.tracks:
            d = track.read(a, min(j, self.n))
            x[a - i:a - i + len(d)] += sign * d
        return x

    def pieces(self, size: int, i: int = 0, j: int | None = None):
        """Samples i to j, ``size`` at a time."""
        j = self.n if j is None else j
        for a in range(i, j, size):
            yield self.read(a, min(j, a + size))

    def same(self) -> bool:
        """Whether the channels are the same: averaging then loses nothing."""
        import numpy as np

        return self.kept(("same",), lambda: all(np.array_equal(x[:, 0], x[:, 1]) for x in self.pieces(io.BLOCK // 4)))

    def sound(self, at: dict[int, list], damaged: set | None) -> dict[int, list]:
        """The measures ``at`` (``_by_measure``) without those that hold a damaged sample of a file; ``damaged`` takes these."""
        import numpy as np

        rows = [(m, a, b) for m, parts in at.items() for a, b in parts]
        ms, a, b = np.array(rows, float).reshape(-1, 3).T
        hurt = np.zeros(len(rows), bool)
        for track, _ in self.tracks:
            for frames in track.damaged():
                t = frames / track.rate + 1e-6              # a sample on a bar line belongs to the bar that begins there
                hurt |= np.searchsorted(t, a) < np.searchsorted(t, b)
        names = set(ms[hurt].astype(int).tolist())
        if damaged is not None:
            damaged |= names
        return {m: x for m, x in at.items() if m not in names}


def _hz(midi: float) -> float:
    return 440.0 * 2.0 ** ((midi - 69.0) / 12.0)


class _Frames:
    """Band powers (mean square) of the frames of a ``_Sum``: P both channels (mean), M mid, K mid less side_k x side (None for side_k
    0); the bands' semitones and edges in Hz; the step in seconds; ``loss_db`` = the loss from which a cell cancels. Worked out BATCH frames at a time from the beginning of the file,
    whoever asks; the last KEEP_BYTES are kept."""

    def __init__(self, src: _Sum, lo: float, hi: float, side_k: float, loss_db: float):
        import numpy as np
        from scipy.fft import next_fast_len

        self.src, self.side_k, self.loss_db = src, side_k, loss_db
        self.n = n = next_fast_len(int(round(WIN_SEC * src.sr)), real=True)
        self.hop, df = n // 4, src.sr / n
        b0 = max(1, int(math.floor(_hz(lo - 0.5) / df)))
        b1 = min(n // 2, int(math.ceil(_hz(hi + 0.5) / df))) + 1
        semi = np.round(69 + 12 * np.log2(np.arange(b0, b1) * df / 440.0)).astype(int)
        self.first = first = np.concatenate([[0], np.nonzero(np.diff(semi))[0] + 1])
        last = np.concatenate([first[1:], [semi.size]]) - 1
        self.bins, self.semi, self.edges = slice(b0, b1), semi[first], np.stack([(b0 + first - 0.5) * df, (b0 + last + 0.5) * df], axis=1)
        self.w = np.hanning(n + 1)[:n].astype(np.float32)
        self.scale = 2.0 / (n * float(np.sum(self.w ** 2)))
        self.count, self.step = 1 + src.n // self.hop, self.hop / src.sr
        self.kept: dict[int, list] = {}
        self.room = max(4, KEEP_BYTES // (BATCH * first.size * 4 * (3 if side_k > 0 else 2)))

    def _batch(self, c: int) -> list:
        import numpy as np
        from numpy.lib.stride_tricks import sliding_window_view
        from scipy.fft import rfft

        if c in self.kept:
            self.kept[c] = self.kept.pop(c)                 # the last one used is the last to go
            return self.kept[c]
        f0, f1 = c * BATCH, min(self.count, (c + 1) * BATCH)
        x = self.src.read(f0 * self.hop - self.n // 2, (f1 - 1) * self.hop - self.n // 2 + self.n)
        y = [sliding_window_view(x[:, k].copy(), self.n)[::self.hop] for k in range(2)]
        out: list = [[], [], []]
        for a in range(0, f1 - f0, FFTS):
            X = [rfft(v[a:a + FFTS] * self.w, axis=1, workers=2)[:, self.bins] for v in y]
            mid = (X[0] + X[1]) / 2
            got = [sum(v.real ** 2 + v.imag ** 2 for v in X) / 2, mid.real ** 2 + mid.imag ** 2]
            if self.side_k > 0:
                got.append(np.maximum(np.abs(mid) - self.side_k * np.abs(X[0] - X[1]) / 2, 0.0) ** 2)
            for o, g in zip(out, got):
                o.append((np.add.reduceat(g, self.first, axis=1) * self.scale).astype(np.float32))
        while len(self.kept) >= self.room:
            del self.kept[next(iter(self.kept))]
        self.kept[c] = [np.concatenate(o) if o else None for o in out]
        return self.kept[c]

    def rows(self, f0: int, f1: int) -> list:
        """P, M, K of the frames f0 to f1."""
        import numpy as np

        got = [[A if A is None else A[max(0, f0 - c * BATCH):f1 - c * BATCH] for A in self._batch(c)] for c in range(f0 // BATCH, (f1 - 1) // BATCH + 1)]
        return got[0] if len(got) == 1 else [None if A[0] is None else np.concatenate(A) for A in zip(*got)]

    def survey(self):
        """Per frame: the power of all bands, and whether a cell would cancel in it if the frame counts as sound."""
        import numpy as np

        total, some = np.zeros(self.count, np.float32), np.zeros(self.count, bool)
        for f0 in range(0, self.count, BATCH):
            f1 = min(self.count, f0 + BATCH)
            a = max(0, f0 - POOL // 2)
            P, M, _ = self.rows(a, min(self.count, f1 + POOL // 2))
            carry, lossy = _carrying(P, M, self.loss_db)
            total[f0:f1], some[f0:f1] = P.sum(axis=1)[f0 - a:f1 - a], (carry & lossy).any(axis=1)[f0 - a:f1 - a]
        return total, some

    def cells(self, f0: int, f1: int, heard):
        """Of the frames f0 to f1: P, M, K; the cells whose own band loses more than ``loss_db``; those that carry sound and cancel, before
        and after they are grown to where the loss itself reaches. ``heard`` = the frames of the file that count as sound."""
        import numpy as np
        from scipy.ndimage import binary_closing, binary_dilation

        a, b = max(0, f0 - REACH), min(self.count, f1 + REACH)
        P, M, K = self.rows(a, b)
        carry, lossy = _carrying(P, M, self.loss_db)
        carry &= heard[a:b, None]
        got = carry & lossy
        got = binary_closing(got, np.ones((3, 1))) | got
        # pooling reaches up to POOL // 2 frames less far than the loss itself where the sound was in phase before or after
        grown = binary_dilation(got, np.ones((3, 3)), iterations=POOL // 2, mask=got | (carry & (M < P * 10 ** (-self.loss_db / 10))))
        return [None if A is None else A[f0 - a:f1 - a] for A in (P, M, K, lossy, got, grown)]


def _carrying(P, M, loss_db: float):
    """Per cell of some frames in a row: whether the side has a peak there that carries sound, and whether its own band loses more than
    ``loss_db`` over POOL frames (each band alone: a centred tone a semitone away hides nothing)."""
    import numpy as np
    from scipy.ndimage import maximum_filter1d

    S = np.maximum(P - M, 0.0)
    carry = (S >= maximum_filter1d(S, 3, axis=1)) & (S >= P.sum(axis=1)[:, None] * 10 ** (-CARRY_DB / 10))
    Pp, Mp = (sum(A[k:k + len(P)] for k in range(POOL)) for A in (np.pad(A.astype(np.float64), ((POOL // 2, POOL // 2), (0, 0))) for A in (P, M)))
    return carry, Mp < Pp * 10 ** (-loss_db / 10)


class _Regions:
    """The regions of cells that carry sound and cancel in the frames a to b, outside of which none reaches (``open_stretches``):
    ``box`` = (first frame, last + 1, first band, last + 1) of those of MIN_FRAMES or more. Labelled PIECE frames at a time and joined
    where a region goes on in the next piece."""

    def __init__(self, frames: _Frames, heard, a: int, b: int):
        import numpy as np
        from scipy.ndimage import find_objects

        self.frames, self.heard, self.last = frames, heard, (None, None)
        self.pieces = [(p, min(b, p + PIECE)) for p in range(a, b, PIECE)]
        up, found, self.base, before = [], [], [], None     # per label: the label it goes on from; its box and its frames with a cell of ``got``
        for p in self.pieces:
            got, lab = self._look(p)[4:]
            self.base.append(len(up))
            for i, (fs, bs) in enumerate(find_objects(lab), 1):
                rows = np.nonzero(((lab[fs, bs] == i) & got[fs, bs]).any(axis=1))[0] + p[0] + fs.start
                found.append([p[0] + fs.start, p[0] + fs.stop, bs.start, bs.stop, *((rows[0], rows[-1]) if rows.size else (b, a - 1))])
                up.append(len(up))
            if before is not None:
                here = np.pad(lab[0], 1)
                for k in range(3):                          # the same band or the next one, in the next frame
                    for u, v in {*zip(before.tolist(), here[k:k + len(before)].tolist())}:
                        if u and v:
                            u, v = sorted((_root(up, self.base[-2] + u - 1), _root(up, self.base[-1] + v - 1)))
                            up[v] = u
            before = lab[-1]
        joined: dict[int, list] = {}
        for i, x in enumerate(found):
            y = joined.setdefault(_root(up, i), x)
            for k, pick in enumerate((min, max, min, max, min, max)):
                y[k] = pick(y[k], x[k])
        number = {i: k for k, i in enumerate(i for i, x in joined.items() if x[5] - x[4] + 1 >= MIN_FRAMES)}
        self.box = [joined[i][:4] for i in number]
        self.number = np.array([-1] + [number.get(_root(up, i), -1) for i in range(len(up))])          # of each label, after "none"

    def _look(self, p):
        """P, M, K, lossy, got and the labels of a piece."""
        import numpy as np
        from scipy.ndimage import label

        if self.last[0] != p:
            *cells, grown = self.frames.cells(*p, self.heard)
            self.last = p, [*cells, label(grown, np.ones((3, 3)))[0]]
        return self.last[1]

    def __iter__(self):
        """Per piece: (its frames, P, M, K, lossy, the number of the region of each cell or -1)."""
        import numpy as np

        for p, base in zip(self.pieces, self.base):
            P, M, K, lossy, _, lab = self._look(p)
            yield p, P, M, K, lossy, self.number[np.where(lab > 0, lab + base, 0)]


def _root(up: list[int], i: int) -> int:
    while up[i] != i:
        up[i] = i = up[up[i]]
    return i


def _stretches(open_, wanted) -> list[tuple[int, int]]:
    """The runs of frames of ``open_`` that hold a wanted one; short ones that lie together as one of up to PIECE frames."""
    import numpy as np

    out: list[tuple[int, int]] = []
    edges = np.nonzero(np.diff(np.concatenate([[0], open_, [0]])))[0]
    for a, b in zip(edges[::2].tolist(), edges[1::2].tolist()):
        if not wanted[a:b].any():
            continue
        if out and b - out[-1][0] <= PIECE:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


@functools.lru_cache(maxsize=256)
def _edge_level(bins: int) -> float:
    """What is left of a steady tone's amplitude in a band of ``bins`` / 4 bins to each side of it when the sound begins or
    ends at the middle of the window: 0.5 at the tone itself, towards 0.71 (half the energy) in a wide band."""
    import numpy as np

    w = np.hanning(65)[:64]
    half, whole = (np.abs(np.fft.fft(v, 1024)) ** 2 for v in (w * (np.arange(64) < 32), w))
    k = np.arange(-4 * bins, 4 * bins + 1)
    return float(np.sqrt(half[k].sum() / whole[k].sum()))


def _side(src: _Sum, asks: list[tuple[float, float, float, float]]) -> list[tuple]:
    """Half the difference of the channels in short windows (SHORT_WIN; twice that for bands too low for three periods in one), a
    quarter of a window apart: when a sound of a region is there. Per (lo, hi, t0, t1): (amplitude per frame of lo..hi Hz from t0 to
    t1, the first frame's second, the step, ``_edge_level`` of the band)."""
    import numpy as np
    from numpy.lib.stride_tricks import sliding_window_view
    from scipy.fft import next_fast_len, rfft

    plan, out = {}, [None] * len(asks)
    for i, (lo, hi, t0, t1) in enumerate(asks):
        n = 4 * next_fast_len(int(round(SHORT_WIN * src.sr / 4 * (1 if lo * SHORT_WIN >= 3 else 2))), real=True)
        step, mid = n / 4 / src.sr, round((lo + hi) / 2 * n / src.sr)
        k0, k1 = max(1, min(mid - 1, int(lo * n / src.sr))), max(mid + 1, math.ceil(hi * n / src.sr))
        f0, f1 = max(0, math.floor(t0 / step)), min((src.n + n // 2) // (n // 4) + 1, math.ceil(t1 / step) + 1)
        plan.setdefault(n, []).append((f0, f1, k0, k1, i))
        out[i] = np.zeros(f1 - f0, np.float32), f0 * step, step, _edge_level(min(120, 2 * (k1 - k0 + 1)))
    for n, rows in plan.items():
        begin, end = (np.array(v) for v in list(zip(*rows))[:2])
        w, count = np.hanning(n + 1)[:n].astype(np.float32), (src.n + n // 2) // (n // 4) + 1
        top = max(x[3] for x in rows) + 1
        for c in sorted({c for f0, f1, *_ in rows for c in range(f0 // BATCH, (f1 - 1) // BATCH + 1)}):
            a, b = c * BATCH, min(count, (c + 1) * BATCH)
            x = src.read(a * (n // 4) - n // 2, (b - 1) * (n // 4) - n // 2 + n)
            X = rfft(sliding_window_view((x[:, 0] - x[:, 1]) / 2, n)[::n // 4] * w, axis=1, workers=2)[:, :top]
            power = (X.real ** 2 + X.imag ** 2) * (2.0 / (n * float(np.sum(w ** 2))))
            for j in np.nonzero((begin < b) & (end > a))[0]:
                f0, f1, k0, k1, i = rows[j]
                out[i][0][max(a, f0) - f0:min(b, f1) - f0] = np.sqrt(power[max(a, f0) - a:min(b, f1) - a, k0:k1 + 1].sum(axis=1))
    return out


def _near(frames: _Frames, asks: list[tuple[int, int, slice]]) -> list:
    """Per (first frame, last + 1, bands): the amplitude of the side in these bands, the strongest of 5 frames."""
    import numpy as np
    from scipy.ndimage import maximum_filter1d

    out = [np.zeros(b - a, np.float32) for a, b, _ in asks]
    begin, end = (np.array(v) for v in list(zip(*asks))[:2])
    for c in sorted({c for a, b, _ in asks for c in range(a // BATCH, (b - 1) // BATCH + 1)}):
        f0, f1 = c * BATCH, min(frames.count, (c + 1) * BATCH)
        P, M, _ = frames.rows(f0, f1)
        S = np.maximum(P - M, 0.0)
        for i in np.nonzero((begin < f1) & (end > f0))[0]:
            a, b, bands = asks[i]
            out[i][max(a, f0) - a:min(b, f1) - a] = S[max(a, f0) - f0:min(b, f1) - f0, bands].sum(axis=1)
    return [maximum_filter1d(np.sqrt(x), 5) for x in out]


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


def _by_measure(spans) -> dict[int, list[tuple[float, float]]]:
    at: dict[int, list] = {}
    for m, a, b in spans:
        if b > a:
            at.setdefault(int(m), []).append((float(a), float(b)))
    return {m: _merged(x) for m, x in at.items()}


def _lost(plus: list[Path], spans: list[tuple[int, float, float]], damaged: set | None = None,
          loss_db: float = LOSS_DB) -> tuple[dict, list[int]]:
    """(measure -> its power in the channels and in their average (sums of squares) and its samples; the measures that cancel as a
    whole). What counts as sound is taken from the whole of the files, so it is the same for every caller and every choice of ``spans``."""
    import numpy as np

    from .chroma import HOP, SILENT_SHARE, silent_share
    from .listen import frame_power, quiet_parts

    at, power = _by_measure(spans), {}
    src = _Sum.of(plus, [], average=True) if at else None
    if src is None:
        return power, []
    with io.parts_kept(), contextlib.closing(src):
        sr, at = src.sr, src.sound(at, damaged)
        if src.same():
            return power, []
        for m, parts in at.items():
            cut = [(min(src.n, max(0, round(a * sr))), min(src.n, max(0, round(b * sr)))) for a, b in parts]
            n = sum(b - a for a, b in cut)
            if n >= MIN_PART * sr:
                got = [x for a, b in cut for x in src.kept(("power", a, b), lambda: tuple(
                    (float((c ** 2).sum()), float((c.mean(axis=1) ** 2).sum())) for c in (x.astype(np.float64) for x in src.pieces(4 * io.BLOCK, a, b))))]
                power[m] = (sum(p for p, _ in got) / 2, sum(mid for _, mid in got), n)
        lost = [m for m, (p, mid, n) in sorted(power.items()) if p / n >= FLOOR and mid <= p * 10 ** (-loss_db / 10)]
        if lost:                                            # by second of the file, without a last one of less than half
            loudest = src.kept(("loudest second",), lambda: max(
                float((src.read(i, min(src.n, i + sr)).astype(np.float64) ** 2).mean()) for i in range(0, max(1, src.n - sr // 2), sr)))
            # silence as chroma.py calls it, of the channels and not of their average
            heard = src.kept(("silence",), lambda: quiet_parts(np.concatenate([frame_power(x) for x in src.pieces(512 * HOP)]), sr, src.n / sr))
            lost = [m for m in lost if power[m][0] / power[m][2] >= loudest * 10 ** (-QUIET_DB / 10) and silent_share(heard, at[m]) < SILENT_SHARE]
    return power, lost


def level(plus: list[Path], spans: list[tuple[int, float, float]], named=(), damaged: set | None = None) -> dict | None:
    """The measures (``spans`` as in ``cancelling``) whose sound as a whole loses LOSS_DB or more in the average of the channels
    of the sum of ``plus``, without those of ``named``. None when there are none. ``damaged`` as in ``cancelling``."""
    power, lost = _lost(plus, spans, damaged)
    return _whole(power, [m for m in lost if m not in named])


def _whole(power: dict, lost: list[int]) -> dict | None:
    if not lost:
        return None
    kept = sorted(sorted(lost, key=lambda m: -power[m][0])[:MAX_MEASURES])
    return {"affected_pct": r(100 * sum(power[m][0] for m in lost) / sum(p for p, _, _ in power.values()), 1),
            "measures_at": ranges(lost), "measures_total": len(lost),
            "measures": [{"measure": m, "loss_db": r(_db(power[m][1], power[m][0]), 1)} for m in kept]}


def cancelling(plus: list[Path], minus: list[Path], spans: list[tuple[int, float, float]], lo: float, hi: float,
               side_k: float = 0.0, front: bool = False, average: bool = False, damaged: set | None = None,
               loss_db: float = LOSS_DB, exact: bool = False) -> dict | None:
    """The one measure. ``spans`` = [(measure, start, end)] in seconds of the audio, the seconds the tool analyses (a measure
    may have several, and the same seconds may serve two measures); ``lo``..``hi`` = MIDI range the tool listens to. None
    when nothing cancels; NotMeasured (an EarError) for a file of more than two channels unless ``front`` or ``average``
    (``_Sum.of``): then None says nothing about that file. ``damaged`` takes the measures left out for a damaged sample.
    ``loss_db``: the loss (a positive number) from which a band counts as cancelling. ``exact``: also ``affected_pct_exact``, the share
    before it is rounded, for a caller that must tell a small one from none."""
    at = _by_measure(spans)
    src = _Sum.of(plus, minus, front, average) if at else None
    if src is None:
        return None
    with io.parts_kept(), contextlib.closing(src):
        at = src.sound(at, damaged)
        return _cancelling(src, at, lo, hi, side_k, loss_db, exact) if at and not src.same() else None


def _groups_of(sizes: list[int], room: int) -> list[range]:
    """Consecutive items whose sizes add up to ``room`` at most, one at least."""
    out, first, held = [], 0, 0
    for i, n in enumerate(sizes):
        if i > first and held + n > room:
            out.append(range(first, i))
            first, held = i, 0
        held += n
    return out + [range(first, len(sizes))] if sizes else []


def _cancelling(src: _Sum, at: dict[int, list], lo: float, hi: float, side_k: float, loss_db: float, exact: bool) -> dict | None:
    import numpy as np
    from scipy.ndimage import binary_dilation

    frames = _Frames(src, lo, hi, side_k, loss_db)
    semi, edges, step, end = frames.semi, frames.edges, frames.step, src.n / src.sr
    whole, some = src.kept(("survey", lo, hi, loss_db), frames.survey)
    loud = whole[whole > FLOOR]                             # of the whole recording: what is asked for does not decide what is loud
    if not loud.size:
        return None
    heard = whole >= max(FLOOR, float(np.percentile(loud, 95)) * 10 ** (-QUIET_DB / 10))
    t = np.arange(frames.count) * step
    used = _share(_merged(s for x in at.values() for s in x), t, step)
    ma = np.array([(m, a, b) for m, x_ in at.items() for a, b in x_])
    parts: dict[int, list] = {}                             # measure -> [(first band, last band, seconds, P, M, K per band)]
    near = np.zeros(frames.count)                           # per frame: the power of the bands in which something cancels
    # a region reaches up to three frames past the cells that ``some`` counts, and is asked about when it lies a frame beside a used one
    for stretch in _stretches(binary_dilation(some & heard, np.ones(7)), binary_dilation(used > 0, np.ones(3))):
        regions = _Regions(frames, heard, *stretch)
        wide = [slice(max(0, g0 - 1), g1 + 1) for _, _, g0, g1 in regions.box]
        mine: dict[int, tuple] = {}                         # region -> [(measure, its seconds in it, P, M, K per band)]
        asked = [k for k, (f0, f1, _, _) in enumerate(regions.box) if used[max(0, f0 - 1):f1 + 1].any()]
        for group in _groups_of([regions.box[k][1] - regions.box[k][0] for k in asked], GROUP):
            ks = [asked[i] for i in group]
            # its first frame lies up to 1.2 steps after the edge
            ab = [(float(t[f0]) - 1.5 * step, float(t[f1 - 1]) + 1.5 * step) for f0, f1, _, _ in (regions.box[k] for k in ks)]
            around = [(max(0, regions.box[k][0] - 3), min(frames.count, regions.box[k][1] + 3), wide[k]) for k in ks]
            sides = _side(src, [(float(edges[wide[k]][0, 0]), float(edges[wide[k]][-1, 1]), a, b) for k, (a, b) in zip(ks, ab)])
            for k, (a, b), (w0, w1, _), near_by, (amp, t0, short, level) in zip(ks, ab, around, _near(frames, around), sides):
                secs = _heard(amp, 10 ** (-CARRY_DB / 20) * np.interp(t0 + short * np.arange(len(amp)), t[w0:w1], near_by), t0, short, level)
                # a side that goes on past the region (the loss begins or ends in the middle of a sound): to its first and last frame
                lo_ = max(0.0, a + step) if secs and secs[0][0] < t0 else 0.0
                hi_ = min(end, b - step) if secs and secs[-1][1] > t0 + short * (len(amp) - 1) else end
                secs = [(max(lo_, c), min(hi_, d)) for c, d in secs if min(hi_, d) - max(lo_, c) >= MIN_SEC]
                if not secs:
                    continue
                hit = np.nonzero((ma[:, 1] < secs[-1][1]) & (ma[:, 2] > secs[0][0]))[0]
                mine[k] = []
                for m in dict.fromkeys(ma[hit, 0].astype(int).tolist()):
                    inside = [(max(a, c), min(b, d)) for a, b in secs for c, d in at[m] if min(b, d) - max(a, c) >= MIN_PART]
                    if inside:
                        mine[k].append((m, inside, np.zeros((3, regions.box[k][3] - regions.box[k][2]))))
        if not mine:
            continue
        for (p0, p1), P, M, K, lossy, number in regions:
            here = np.zeros(P.shape, bool)
            for k, measures in mine.items():
                f0, f1, g0, g1 = regions.box[k]
                fs, bs, at_ = slice(max(f0, p0) - p0, min(f1, p1) - p0), slice(g0, g1), slice(max(f0, p0), min(f1, p1))
                if at_.stop <= at_.start:
                    continue
                cells = number[fs, bs] == k
                for m, inside, power in measures:
                    w = _share(_merged(inside), t[at_], step)[:, None] * cells
                    for acc, A in zip(power, (P, M, K)):
                        if A is not None:
                            acc += (A[fs, bs] * w).sum(axis=0)
                here[fs, wide[k]] |= (cells.any(axis=1) & (used[at_] > 0))[:, None] & lossy[fs, wide[k]]
            near[p0:p1] = (P * here).sum(axis=1)
        for k in sorted(mine):
            for m, inside, power in mine[k]:
                if power[0].any():
                    parts.setdefault(m, []).append((*regions.box[k][2:], inside, *power))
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
    share = 100 * float((near * used).sum()) / float((whole * used).sum())
    return {"affected_pct": r(share, 1), **({"affected_pct_exact": share} if exact else {}),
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


SIGNAL_KO = {"original": "원곡", "render": "렌더", "bass": "베이스 스템", "harmony": "화음 소리", "stem": "스템", "texture": "드럼",
             "a": "A", "b": "B"}


def block(signals: list[dict], loss_db: float = LOSS_DB, exact: bool = False) -> dict | None:
    """The ``stereo`` block of a tool's result, None when no signal cancels. A signal = the arguments of
    ``cancelling`` plus ``name``: one per channel average the tool analyses. A file of more than two channels is named in
    ``not_measured`` and counts as its average, so that the files added to it are still measured. ``whole`` = the spans whose
    sound is measured as a whole (``level``): in place of ``spans``, or beside them for the measures in
    which no band was found; of those with one, ``whole_at`` holds the measures that cancel as a whole too. ``seconds``: the spans
    are whole seconds, and the signal carries ``seconds_at`` ([from, to]). ``not_measured`` also names the measures (or seconds)
    with a damaged sample. ``loss_db``: the loss from which a band or a whole measure is reported. ``exact`` as in ``cancelling``."""
    found, skipped = [], []
    for s in signals:
        front = s.get("front") or False
        if not front:
            wide = [{"signal": s["name"], "files": [p.name for p in ps], "channels": n,
                     "reason": "the loss of the channel average is defined for two channels"}
                    for n, ps in _wide([*s["plus"], *(s.get("minus") or [])]).items()]
            skipped += [x for x in wide if x not in skipped]
        what, new, hurt = {"signal": s["name"], "files": [p.name for p in s["plus"]]}, [], set()
        if "spans" in s:
            got = cancelling(s["plus"], s.get("minus") or [], s["spans"], s["lo"], s["hi"], s.get("side_k") or 0.0, front, not front, hurt, loss_db, exact)
            new += [{**what, "range_midi": [r(s["lo"], 1), r(s["hi"], 1)], **got}] if got else []
        if "whole" in s:
            power, lost = _lost(s["plus"], s["whole"], hurt, loss_db)
            named = {m for x in new for a, b in x["measures_at"] for m in range(a, b + 1)}
            for x in new:
                x["whole_at"] = ranges([m for m in lost if m in named])
            got = _whole(power, [m for m in lost if m not in named])
            new += [{**what, **got}] if got else []
        broken = [{"signal": s["name"], "files": [p.name for p in [*s["plus"], *(s.get("minus") or [])]], "measures_at": ranges(sorted(hurt)),
                   "reason": "damaged samples (not a number, or far beyond full scale)"}] if hurt else []
        for x in [*new, *broken] if s.get("seconds") else []:
            x["seconds_at"] = [[a, b + 1] for a, b in x["measures_at"]]
            _drop_measures(x)
        found += new
        skipped += broken
    if not found and not skipped:
        return None
    searched, whole = any("spans" in s for s in signals), any("range_midi" not in s for s in found)
    return {"handled": WARNED, "warning": warning(found, skipped, _several(signals, found, skipped), loss_db=loss_db), "signals": found,
            **({"not_measured": skipped} if skipped else {}),
            "limit": {"loss_db": -loss_db, **({"min_sec": MIN_SEC} if searched else {}),
                      "meaning": ". ".join([LIMIT_TEXT] * searched + [LEVEL_TEXT] * (whole or not searched))}}


def measures_of(blk: dict | None, signal: str) -> set[int]:
    """The measures of one signal that a block says cancel as a whole: they are not silent, whatever the average holds. Not those in
    which only a band cancels (a rest with a trace of sound in it)."""
    return {m for s in (blk or {}).get("signals", []) if s["signal"] == signal
            for a, b in s.get("whole_at", [] if "strongest" in s else s.get("measures_at", [])) for m in range(a, b + 1)}


def mono_block(signals: list[dict], seconds: bool = False) -> dict | None:
    """``block`` for a tool that writes a mono file to listen to: the sounds that the file loses. ``seconds``: of every signal."""
    blk = block([{**s, "seconds": seconds} for s in signals])
    if blk is None:
        return None
    found, skipped = blk["signals"], blk.get("not_measured", [])
    return {**blk, "warning": warning(found, skipped, _several(signals, found, skipped), IN_MONO)}


def open_block(path: Path, lo: float, hi: float, loss_db: float = LOSS_DB, exact: bool = False) -> dict | None:
    """The block of a result that has seconds and no measures. ``unresolved_sec`` ([[from, to]]) = where a sound between MIDI
    lo and hi cancels in the average, up to half a SLOT_SEC wider at each end: what the result says there, or that it says
    nothing, is open. ``read_sec`` = the part of it that was read in another way than from the average: none. ``loss_db`` and ``exact`` as
    in ``block``; the share is that of the whole file, each moment counted once."""
    return io.kept_block(path, ("open", lo, hi, loss_db, exact), lambda: _open_block(path, lo, hi, loss_db, exact))


def _open_block(path: Path, lo: float, hi: float, loss_db: float, exact: bool) -> dict | None:
    end, step = io.probe(path)["duration_sec"], SLOT_SEC / 2
    slots = [(i, i * step, min(end, i * step + SLOT_SEC)) for i in range(math.ceil(end / step))]
    blk = block([dict(name="stem", plus=[path], spans=slots, lo=lo, hi=hi)], loss_db, exact)
    if blk is None:
        return None
    def secs(at):
        return [[r(a, 2), r(b, 2)] for a, b in _merged((slots[a][1], slots[b][2]) for a, b in at)]

    left = []
    for s in blk["signals"]:
        left = secs(s["measures_at"])
        _drop_measures(s)
    for s in blk.get("not_measured", []):
        if "measures_at" in s:
            s["seconds_at"] = secs(s.pop("measures_at"))
    text = warning(blk["signals"], blk.get("not_measured", []), False, at=[_places(left, lambda sec: f"{sec:.1f}") + "초"], loss_db=loss_db)
    return {**blk, "warning": text, "read_sec": [], "unresolved_sec": left}


def _several(signals: list[dict], found: list[dict], skipped: list[dict]) -> bool:
    """Whether the line must say which signal it means: not for the one that is searched for pitches."""
    searched = [s["name"] for s in signals if "spans" in s]
    named = [*found, *(s for s in skipped if "channels" not in s)]              # a file of too many channels goes by its name
    return len(searched) > 1 or len(signals) > 1 and any(s["signal"] not in searched for s in named)


def _drop_measures(s: dict) -> None:
    for k in ("measures", "measures_at", "measures_total"):
        s.pop(k, None)


def _clock(sec: int) -> str:
    """As on a player: 1:04."""
    return f"{sec // 60}:{sec % 60:02d}"


def _places(at: list, text=str) -> str:
    return "·".join(text(a) if a == b else f"{text(a)}–{text(b)}" for a, b in at[:6]) + ("…" if len(at) > 6 else "")


def _where(s: dict) -> str:
    """The measures of an entry, or its seconds: whole ones as on a player, others to a tenth."""
    if "measures_at" in s:
        return _places(s["measures_at"]) + "마디"
    whole = all(isinstance(v, int) for x in s["seconds_at"] for v in x)
    return _places(s["seconds_at"], _clock) if whole else _places(s["seconds_at"], lambda sec: f"{sec:.1f}") + "초"


# What the loss means, after "...에서 좌우 소리가 서로 지워져": the limit in dB, then what else took part in it
IN_RESULT = (" 이 도구가 듣는 좌우 평균이 %g dB 넘게 작아졌다%s. 실제 음이 빠지거나 약하게 잡힐 수 있으니, 왼쪽과 오른쪽을 "
             "따로 재거나 들어 본다")
IN_LEVEL = (" 이 도구가 듣는 좌우 평균이 %g dB 넘게 작아졌다%s. 그곳의 결과는 실제 소리와 다를 수 있으니, 왼쪽과 오른쪽을 "
            "따로 재거나 들어 본다")
IN_MONO = (", 모노로 섞은 파일에서는 그 소리가 %g dB 넘게 작아지거나 들리지 않는다%s. 그곳은 원본을 스테레오로도 들어 "
           "본다")


def warning(found: list[dict], skipped: list[dict], several: bool, means: str | None = None, at: list[str] | None = None,
            loss_db: float = LOSS_DB) -> str:
    """One line for the reader: what was seen, what it can cause, what to do (``means``); and what was not measured. ``at``: where
    each of ``found`` is, when that is not its measures or seconds."""
    means = means or (IN_RESULT if any("strongest" in s for s in found) else IN_LEVEL)
    at = at or [_where(s) for s in found]

    def who(s):
        return f"{SIGNAL_KO.get(s['signal'], s['signal'])} " if several else ""

    seen = [who(s) + where
            + (f" {'·'.join(s['strongest'])} 부근" if "strongest" in s else "") + f"(잰 소리의 {'1% 미만' if s['affected_pct'] < 1 else format(s['affected_pct'], 'g') + '%'})"
            for s, where in zip(found, at)]
    k = next((s["side_k"] for s in found if s.get("side_k")), None)
    said = [", ".join(seen) + "에서 좌우 소리가 서로 지워져" + means % (loss_db, f"(side_k {k:g}가 더 깎음)" if k else "")] if found else []
    said += [", ".join(f"{'·'.join(s['files'])}(채널 {s['channels']}개)" if "channels" in s else f"{who(s)}{_where(s)}(손상된 샘플)" for s in skipped)
             + "에서는 재지 않았다" + (". 재는 것은 두 채널까지다" if any("channels" in s for s in skipped) else "")] if skipped else []
    if any(int(name.lstrip("ABCDEFG#")) < 3 for s in found for name in s.get("strongest", [])):        # below C3, 131 Hz
        said.insert(1, "음이름은 주파수 대역 표시라, 낮은 대역은 실제 음이 아니라 저음 잡음일 수도 있다")
    return "좌우 상쇄: " + ". ".join(said)


def line(blk: dict | None) -> str:
    return f"\n경고: {blk['warning']}" if blk else ""


def damage_text(files: list[dict]) -> str:
    """What the reader has to know of io.damaged_files(): where, and what was done about it."""
    done = {x for f in files for x in f.get("handled", [])}
    said = ["파일 전체에서 손상된 샘플을 찾았습니다(1초 단위 표시)", ", ".join(f"{f['file']} {_places(f['seconds_at'], _clock)}" for f in files)]
    if {io.VALUES, io.FRAMES} <= done:
        said += ["모노로 섞을 때는 손상된 값만 0으로 바꿨습니다", "좌우를 함께 분석할 때는 그 순간의 모든 채널을 0으로 처리했습니다"]
    elif io.VALUES in done:
        said.append("손상된 값만 0으로 바꿨습니다")
    elif io.FRAMES in done:
        said.append("손상된 값이 있는 순간에는 모든 채널을 0으로 처리했습니다")
    if io.LEFT_OUT in done:
        said.append("손상된 샘플이 포함된 측정 구간의 음은 판정하지 않았습니다")
    return ". ".join(said) + "."


# ---------------------------------------------------------------- measures of a tool, in seconds of the audio

def grid_spans(grid: dict, n: int, t0: float | None = None, t1: float | None = None) -> list[tuple[int, float, float]]:
    """n measures of the fixed grid in a result (its ``grid`` block), cut to t0..t1."""
    num, den = (int(v) for v in grid["time_signature"].split("/"))
    sec = num * 4 / den * 60.0 / grid["bpm"]
    out = [(grid["measure_offset"] + i, grid["first_downbeat_sec"] + i * sec, grid["first_downbeat_sec"] + (i + 1) * sec)
           for i in range(n)]
    return [(m, a if t0 is None else max(a, t0), b if t1 is None else min(b, t1)) for m, a, b in out]


def recorded_grid(grid: dict, first_measure: int | None = None) -> dict:
    """The same grid counted from first_measure (left out: from its first measure that is in the recording)."""
    from .stems import bars_outside

    num, den = (int(v) for v in grid["time_signature"].split("/"))
    k = bars_outside(grid["bpm"], grid["first_downbeat_sec"], num, den) if first_measure is None else first_measure - grid["measure_offset"]
    return {**grid, "measure_offset": grid["measure_offset"] + k,
            "first_downbeat_sec": grid["first_downbeat_sec"] + k * num * 4 / den * 60.0 / grid["bpm"]}


def file_spans(path: Path, grid: dict, t0: float | None = None, t1: float | None = None):
    """Every measure of the fixed grid from the first that is in the file up to its end."""
    grid = recorded_grid(grid)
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


def between_spans(spans, t0: float, t1: float) -> list[tuple[int, float, float]]:
    """The seconds t0..t1 that lie outside ``spans``, by whole second of the audio."""
    edges = [t0, *(min(t1, max(t0, v)) for s in _merged((a, b) for _, a, b in spans if b > a) for v in s), t1]
    return [(i, max(a, float(i)), min(b, i + 1.0)) for a, b in zip(edges[::2], edges[1::2]) for i in range(math.floor(a), math.ceil(b))]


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
