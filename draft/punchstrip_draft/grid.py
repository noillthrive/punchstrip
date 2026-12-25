"""Grid: Beat This beats/downbeats -> bars with a constant tempo, a meter, bar 1 and grid events.

Rules (all measured in the audio-only benchmark; none uses ground truth):
1. Comb-fitted beat period. Beat This times sit on a 20 ms frame grid, so the median inter-beat interval is quantised;
   the period is the constant one whose best phase catches the most detected beats within +-30 ms.
2. Tempo-octave folding. A sustained run of beats at 2x, 3x, 1/2 or 1/3 of the main period is the same tempo tracked
   at another metrical level and is refolded (real tempo changes are rarely exact multiples).
3. Metrical level. Triple vs duple subdivision from the drum-stem onset phases inside each beat; the grid cell is the
   16th when a 16th stays >= 80 ms, else the detected beat is read as an eighth (x/8 meter).
4. Barline re-phasing. Inside a constant-tempo segment, when Beat This downbeats move persistently to another beat
   of the bar (e.g. one 2/4 bar), the barlines are re-anchored there and the short or long bar is reported as a
   suspected meter change.

Bars are the unit everything else uses: each bar has a start and end time in the audio and a whole number of grid
cells. A note snaps to the nearest cell; its MIDI tick is the bar's first tick + cell index x ticks per cell, so the
MIDI is bar-aligned with one constant tempo even where the recording's tempo moves.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

from .config import InputError

TPQ = 480  # MIDI ticks per quarter note in roles.mid
MIN_BEATS = 8           # fewer detected beats than this: no grid can be built
MIN_BAR_SEC = 0.1       # every bar lasts longer than this


class GridError(InputError):
    """The beats cannot give a sane grid (no music, no beat, nonsense tempo). Raised instead of writing nonsense."""


class GridManifestProblem(ValueError):
    """The manifest's grid part cannot be applied to these beats (tempo_bpm fits no beat level, a fold that changes
    the meter). manifest.corrected_grid turns it into a ManifestError (exit 3)."""


class BarOneError(GridError):
    """Bar 1 would not lie at the start of the recording."""


class GridInvariantError(RuntimeError):
    """An internal inconsistency that must never reach roles.mid (e.g. MIDI tempo and bar lengths disagree)."""


# ---------------------------------------------------------------------------------------------------- detection side

def onset_times(y: np.ndarray, sr: int) -> np.ndarray:
    import librosa
    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=256)
    on = librosa.onset.onset_detect(onset_envelope=env, sr=sr, hop_length=256, units="time", backtrack=False)
    return np.asarray(on, float)


def subdivision(beats, onsets) -> tuple[bool, dict]:
    """True = triple (compound) subdivision. Onset phase histogram inside each detected beat."""
    beats = np.asarray(beats, float)
    ph = []
    for t in onsets:
        i = np.searchsorted(beats, t) - 1
        if 0 <= i < len(beats) - 1:
            ph.append((t - beats[i]) / (beats[i + 1] - beats[i]))
    ph = np.asarray(ph)

    def near(c, w=0.06):
        return float(np.mean(np.abs(((ph - c + 0.5) % 1) - 0.5) < w)) if len(ph) else 0.0

    triple = near(1 / 3) + near(2 / 3)
    duple = near(1 / 2) + 0.5 * (near(1 / 4) + near(3 / 4))
    return triple > duple, {"triple": round(triple, 3), "duple": round(duple, 3)}


def _phase(beats, P, t0, t1, tol=0.04) -> float:
    """Phase (s) of a constant grid with period P that catches the most detected beats in [t0, t1)."""
    b = np.asarray([x for x in beats if t0 <= x < t1])
    if len(b) == 0:
        return t0
    best = (-1, 0.0)
    for ph in np.arange(0, P, 0.005):
        r = ((b - ph) / P) % 1
        hit = np.sum(np.minimum(r, 1 - r) * P < tol)
        if hit > best[0]:
            best = (hit, ph)
    ph = best[1]
    r = (b - ph) / P
    d = (r - np.round(r)) * P
    ok = np.abs(d) < tol
    return ph + float(np.mean(d[ok])) if ok.any() else ph


def _refine_period(beats, p0, t0, t1, tol=0.03) -> float:
    """Comb fit: the period within +-5 % of p0 (0.02 % steps) whose best phase catches the most beats within tol;
    ties broken by the mean absolute residual."""
    b = np.asarray([x for x in beats if t0 <= x < t1])
    if len(b) < 8:
        return p0
    best = (-1, 9.0, p0)
    for p in p0 * np.exp(np.arange(-0.05, 0.05, 0.0002)):
        r = (b / p) % 1.0
        h = np.histogram(r, bins=100, range=(0, 1))[0]
        hh = h + np.roll(h, 1) + np.roll(h, -1)
        c = (np.argmax(hh) + 0.5) / 100
        d = ((r - c + 0.5) % 1 - 0.5) * p
        ok = np.abs(d) < tol
        n = int(ok.sum())
        e = float(np.mean(np.abs(d[ok] - d[ok].mean()))) if n else 9.0
        if n > best[0] or (n == best[0] and e < best[1]):
            best = (n, e, float(p))
    return best[2]


def _clip_runs(runs, forced):
    """Remove the forced time ranges from the automatic runs (pieces shorter than 2 s are dropped)."""
    out = []
    for a, b, p in runs:
        pieces = [(a, b)]
        for f0, f1 in forced:
            nxt = []
            for x0, x1 in pieces:
                if f1 <= x0 or f0 >= x1:
                    nxt.append((x0, x1))
                    continue
                if f0 > x0:
                    nxt.append((x0, f0))
                if f1 < x1:
                    nxt.append((f1, x1))
            pieces = nxt
        out += [(x0, x1, p) for x0, x1 in pieces if x1 - x0 >= 2.0]
    return out


def robust_segments(beats, downbeats, bpb, tol=0.03, min_beats=16, fold=True, forced=()):
    """Constant-tempo segments: main period P (mode of the local period) plus runs of a sustained other period
    (>= min_beats beats). Phase per segment from the detected beats; first downbeat = mode of the bar phase of the
    detected downbeats in the segment.
    forced: [(t0, t1)] time ranges that are their own segment, at the period of the beats inside them, never
    folded (manifest tempo_fold overrides: the reviewer's beat level wins over the automatic folding there)."""
    beats = np.asarray(beats, float)
    ibi = np.diff(beats)
    loc = np.array([np.median(ibi[max(0, i - 4): i + 5]) for i in range(len(ibi))])
    hist, edges = np.histogram(np.log(loc), bins=np.arange(np.log(0.15), np.log(2.0), 0.01))
    if not hist.any():
        raise GridError(f"찾은 박 간격(중앙값 {float(np.median(loc)):.3f}초)이 음악의 박(0.15–2초) 범위에 하나도 들지 않습니다. "
                        "박이 분명한 음악인지 확인하세요.")
    P = float(np.exp(edges[np.argmax(hist)] + 0.005))
    sel = np.abs(loc - P) / P < tol
    P = float(np.median(loc[sel])) if sel.any() else P
    runs = []
    i, n = 0, len(loc)
    while i < n:
        if abs(loc[i] - P) / P >= tol:
            j = i
            while j < n and abs(loc[j] - P) / P >= tol and abs(loc[j] - loc[i]) / loc[i] < tol:
                j += 1
            if j - i >= min_beats:
                runs.append((float(beats[i]), float(beats[j]), float(np.median(loc[i:j]))))
                i = j
                continue
        i += 1
    forced = sorted((float(a), float(b)) for a, b in forced)
    if forced:
        runs = _clip_runs(runs, forced)
        for f0, f1 in forced:
            inb = beats[(beats >= f0) & (beats < f1)]
            pf = float(np.median(np.diff(inb))) if len(inb) >= 3 else P
            runs.append((f0, f1, pf, "forced"))
        runs = sorted(runs, key=lambda r: r[0])
    spans, cur = [], -1e9
    for r in runs:
        a, b, p = r[:3]
        if a > cur:
            if cur <= -1e8 and not np.any(beats < a):
                a = cur                 # nothing detected before the first run: it starts the song
            else:
                spans.append((cur, a, P, False))
        spans.append((a, b, p, len(r) > 3))
        cur = b
    spans.append((cur, 1e9, P, False))
    res = []
    db = np.asarray(downbeats, float)
    for a, b, p, is_forced in spans:
        folded = None
        if fold and not is_forced:
            for m in (2.0, 3.0, 0.5, 1 / 3):
                if abs(p / P / m - 1) < 0.04:
                    p, folded = p / m, m
                    break
        lo, hi = max(a, -1e5), min(b, 1e5)
        p = _refine_period(beats, p, lo, hi)
        ph = _phase(beats, p, lo, hi)
        dd = db[(db >= a) & (db < b)]
        n_db, share = int(len(dd)), 0.0
        if len(dd):
            idx = np.round(((dd - ph) / p)).astype(int) % bpb
            cnt = np.bincount(idx, minlength=bpb)
            k0 = int(cnt.argmax())
            share = float(cnt[k0] / cnt.sum())
            fd = ph + k0 * p
        else:
            fd = ph
        res.append({"start": a, "end": b, "beat_sec": p, "phase": ph, "first_downbeat": fd, "folded_from": folded,
                    "downbeats_in_segment": n_db, "downbeat_phase_share": round(share, 3),
                    **({"override": True} if is_forced else {})})
    res[0]["start"] = -1e9
    return res, P


def transform_beats(beats, downbeats, factor: float, t0=-1e9, t1=1e9):
    """Manifest tempo fold override: densify (factor 2 or 3) or thin out (1/2, 1/3) the detected beats in [t0, t1)."""
    beats = list(map(float, beats))
    inside = [b for b in beats if t0 <= b < t1]
    outside = [b for b in beats if not (t0 <= b < t1)]
    if factor >= 1.5:
        m = int(round(factor))
        new = []
        for a, b in zip(inside[:-1], inside[1:]):
            new += [a + j * (b - a) / m for j in range(m)]
        if inside:
            new.append(inside[-1])
        inside = new
    elif factor <= 0.75:
        m = int(round(1 / factor))
        db = np.asarray(downbeats, float)
        best, bo = -1, 0
        for off in range(m):  # keep the phase that keeps the most downbeats
            kept = np.asarray(inside[off::m])
            hit = int(sum(np.min(np.abs(kept - d)) < 0.07 for d in db if t0 <= d < t1)) if len(kept) else 0
            if hit > best:
                best, bo = hit, off
        inside = inside[bo::m]
    return sorted(outside + inside)


# ---------------------------------------------------------------------------------------------------- bars

@dataclass
class Bar:
    n: int
    start: float
    end: float
    cells: int          # grid cells in this bar
    cell_ticks: int     # MIDI ticks per cell
    ts: str
    tick: int = 0       # first MIDI tick
    seg: int = 0

    @property
    def ticks(self) -> int:
        return self.cells * self.cell_ticks

    def as_dict(self):
        return {"n": self.n, "start": round(self.start, 4), "end": round(self.end, 4), "cells": self.cells,
                "cell_ticks": self.cell_ticks, "ts": self.ts, "tick": self.tick, "seg": self.seg}


@dataclass
class Meter:
    bpb: int            # detected beats per bar
    k: int              # grid cells per detected beat
    num: int
    den: int
    qfac: float         # quarter = beat_sec / qfac  ... quarter BPM = 60 / beat_sec * qfac
    cell_ticks: int
    beat_unit: str

    @property
    def ts(self):
        return f"{self.num}/{self.den}"


def auto_meter(P: float, triple: bool, bpb: int) -> Meter:
    if triple:
        if P / 6 >= 0.08:     # beat = dotted quarter, cell = 16th
            return Meter(bpb, 6, 3 * bpb, 8, 1.5, TPQ // 4, "dotted quarter")
        return Meter(bpb, 3, 3 * bpb, 8, 1.5, TPQ // 2, "dotted quarter (eighth cells: fast)")
    if P / 4 >= 0.08:         # beat = quarter
        return Meter(bpb, 4, bpb, 4, 1.0, TPQ // 4, "quarter")
    return Meter(bpb, 2, bpb, 8, 0.5, TPQ // 4, "eighth")   # detected beat is an eighth: x/8


def forced_meter(P: float, ts: str) -> Meter:
    num, den = (int(x) for x in ts.split("/"))
    target = 0.11

    def dist(six):
        return abs(math.log(six / target))
    if den == 8 and num % 3 == 0:
        if dist(P / 6) < dist(P / 2):
            return Meter(num // 3, 6, num, 8, 1.5, TPQ // 4, "dotted quarter")
        return Meter(num, 2, num, 8, 0.5, TPQ // 4, "eighth")
    if den == 4:
        if dist(P / 4) <= dist(P / 2):
            return Meter(num, 4, num, 4, 1.0, TPQ // 4, "quarter")
        return Meter(2 * num, 2, num, 4, 0.5, TPQ // 4, "eighth")
    if den == 8:
        return Meter(num, 2, num, 8, 0.5, TPQ // 4, "eighth")
    if den == 2:
        return Meter(num, 8, num, 2, 2.0, TPQ // 4, "half")
    raise GridManifestProblem(f"grid.meter: {ts}은 곡 전체의 박자로 쓸 수 없습니다. 분모가 2, 4, 8인 박자로 적어 주세요(예: 6/8). "
                              "한두 마디만 그런 박자이면 grid.meter_changes에 적습니다.")


def ts_of_cells(cells: int, cell_ticks: int, den: int = 4) -> str:
    """Time signature string for a bar of `cells` cells of `cell_ticks` ticks. `den` = the song meter's denominator:
    a compound (x/8) song keeps eighths (12 sixteenths -> 6/8, not 3/4)."""
    t16 = cells * cell_ticks // (TPQ // 4)   # length in 16ths
    if den == 8 and t16 % 2 == 0:
        return f"{t16 // 2}/8"
    if t16 % 4 == 0:
        return f"{t16 // 4}/4"
    if t16 % 2 == 0:
        return f"{t16 // 2}/8"
    return f"{t16}/16"


@dataclass
class Grid:
    bars: list
    meter: Meter
    quarter_bpm: float          # measured quarter BPM of the main segment (exact)
    tempo_bpm: int              # integer tempo written to roles.mid (what a Mabinogi score would use)
    segments: list
    events: list = field(default_factory=list)
    evidence: dict = field(default_factory=dict)
    _starts: np.ndarray = None
    beats_used: np.ndarray = None   # the detected beats after manifest re-levelling and folds (not reported)
    folded: list = field(default_factory=list)   # [(start, end)] of the manifest's tempo_fold ranges (not reported)

    def __post_init__(self):
        self._starts = np.array([b.start for b in self.bars])

    def check_tempo(self, tol_abs: float = 0.002) -> dict:
        """Invariant before roles.mid is written: a regular bar of the main segment lasts, at the MIDI tempo, what it
        lasts in the recording (median), within the integer rounding of the tempo. Raises GridInvariantError."""
        main = self.evidence.get("main_segment")
        cells = self.meter.bpb * self.meter.k
        pick = [b for b in self.bars if b.seg == main and b.cells == cells] or \
               [b for b in self.bars if b.cells == cells] or list(self.bars)
        b0 = pick[0]
        grid_bar = float(np.median([b.end - b.start for b in pick]))
        midi_bar = b0.ticks / TPQ * 60.0 / self.tempo_bpm
        rel = abs(midi_bar - grid_bar) / grid_bar
        limit = 0.5 / self.tempo_bpm + tol_abs          # what rounding the tempo to an integer can cost
        if rel > limit:
            raise GridInvariantError(
                f"roles.mid의 템포 {self.tempo_bpm}와 박자 {b0.ts}로는 한 마디가 {midi_bar:.3f}초인데 녹음의 마디는 "
                f"{grid_bar:.3f}초입니다({100 * rel:.1f} % 차이). 이 MIDI는 쓰지 않았습니다. --debug로 다시 실행해 알려 주세요.")
        return {"midi_bar_sec": round(midi_bar, 4), "grid_bar_sec": round(grid_bar, 4), "rel_diff": round(rel, 5)}

    # --- lookups
    def bar_at(self, t: float) -> int:
        i = int(np.searchsorted(self._starts, t, side="right")) - 1
        return max(0, min(i, len(self.bars) - 1))

    def snap(self, t: float) -> tuple[int, int]:
        """(bar index, cell) of the nearest grid cell; a cell equal to the bar length rolls into the next bar."""
        i = self.bar_at(t)
        b = self.bars[i]
        c = int(round((t - b.start) / ((b.end - b.start) / b.cells)))
        while c >= b.cells and i + 1 < len(self.bars):
            c -= b.cells
            i += 1
            b = self.bars[i]
        while c < 0 and i > 0:
            i -= 1
            b = self.bars[i]
            c += b.cells
        return i, max(0, c)

    def cell_time(self, i: int, c: int) -> float:
        b = self.bars[i]
        return b.start + c * (b.end - b.start) / b.cells

    def snap_time(self, t: float) -> float:
        return self.cell_time(*self.snap(t))

    def tick_of(self, t: float) -> int:
        i, c = self.snap(t)
        return self.bars[i].tick + c * self.bars[i].cell_ticks

    def time_of_tick(self, tick: float) -> float:
        ticks = np.array([b.tick for b in self.bars])
        i = max(0, int(np.searchsorted(ticks, tick, side="right")) - 1)
        b = self.bars[i]
        return b.start + (tick - b.tick) / b.ticks * (b.end - b.start)

    def pos(self, t: float) -> str:
        """Bridge-style position 'bar:beat:tick' (bar from 1, beat from 1, tick at 96 per quarter)."""
        i, c = self.snap(t)
        return self.pos_of_cell(i, c)

    def pos_of_cell(self, i: int, c: int) -> str:
        b = self.bars[i]
        t96 = c * b.cell_ticks * 96 // TPQ
        _, den = (int(x) for x in b.ts.split("/"))
        beat96 = 96 * 4 // den
        return f"{b.n}:{t96 // beat96 + 1}:{t96 % beat96}"

    def time_of_pos(self, pos: str) -> float:
        m, beat, tk = (int(x) for x in pos.split(":"))
        b = self.bars[[x.n for x in self.bars].index(m)]
        _, den = (int(x) for x in b.ts.split("/"))
        t96 = (beat - 1) * 96 * 4 // den + tk
        return b.start + t96 / (b.ticks * 96 / TPQ) * (b.end - b.start)

    def bar_span(self, n0: int, n1: int) -> tuple[float, float]:
        """Audio seconds from the start of bar n0 to the end of bar n1 (bar numbers from 1, clipped)."""
        n0 = max(1, n0)
        n1 = min(len(self.bars), n1)
        return self.bars[n0 - 1].start, self.bars[n1 - 1].end

    def cells_times(self) -> np.ndarray:
        out = []
        for b in self.bars:
            d = (b.end - b.start) / b.cells
            out += [b.start + j * d for j in range(b.cells)]
        return np.asarray(out)

    def as_dict(self):
        return {"quarter_bpm": round(self.quarter_bpm, 3), "tempo_bpm": self.tempo_bpm, "meter": self.meter.ts,
                "beats_per_bar": self.meter.bpb, "cells_per_beat": self.meter.k, "cell_ticks": self.meter.cell_ticks,
                "beat_unit": self.meter.beat_unit, "bar1_sec": round(self.bars[0].start, 4),
                "n_bars": len(self.bars), "segments": self.segments, "events": self.events,
                "evidence": self.evidence, "bars": [b.as_dict() for b in self.bars]}


def _mode_share(vals):
    if not len(vals):
        return None, 0.0
    v, c = np.unique(vals, return_counts=True)
    i = int(np.argmax(c))
    return int(v[i]), float(c[i] / c.sum())


def _odd_bar_near(beats, downbeats, t, bpb, look=2) -> bool:
    """Did Beat This count an odd number of beats (not bpb) in one of the `look` detected bars ending at t? A real
    meter change shows up there; a downbeat phase that moves without it is a downbeat-tracking slip."""
    if beats is None:
        return True
    db = np.asarray(downbeats, float)
    k = int(np.searchsorted(db, t - 0.05))
    for j in range(max(1, k - look + 1), k + 1):
        if j >= len(db):
            continue
        a, b = db[j - 1], db[j]
        n = int(np.sum((beats >= a - 0.03) & (beats < b - 0.03)))
        if n != bpb and 1 <= n < 2 * bpb:
            return True
    return False


def _rephase_points(downbeats, anchor, p, bpb, t0, t1, window=8, min_share=0.6, protect=(), beats=None):
    """Persistent downbeat-phase changes inside [t0, t1): list of (time of the first new-phase downbeat, shift in
    beats). `anchor` is a barline of the current phase. Downbeats more than 0.3 beat from the beat lattice are
    ignored. Changes within a protected time span (manifest meter changes) are skipped. A change counts only when
    Beat This also counted an odd bar right before it (see _odd_bar_near)."""
    db = np.asarray([d for d in downbeats if t0 <= d < t1], float)
    out = []
    cur_anchor = anchor
    i = window
    while True:
        r = (db - cur_anchor) / p
        on = np.abs(r - np.round(r)) < 0.3
        ph = (np.round(r).astype(int) % bpb)
        idx = np.where(on)[0]
        found = False
        while i <= len(idx) - window:
            prev = ph[idx[i - window:i]]
            nxt = ph[idx[i:i + window]]
            mp, sp = _mode_share(prev)
            mn, sn = _mode_share(nxt)
            if mp == 0 and sp >= min_share and mn != 0 and sn >= min_share and ph[idx[i]] == mn:
                t = float(db[idx[i]])
                if (not any(a - 1e-6 <= t <= b + 1e-6 for a, b in protect)
                        and _odd_bar_near(beats, downbeats, t, bpb)):
                    out.append((t, int(mn)))
                    cur_anchor = t
                    i += 1          # keep looking right after it: a slip that comes back soon must be seen
                    found = True
                    break
            i += 1
        if not found:
            return out


def _drop_excursions(rp, bpb, bar_len, max_bars=16):
    """Two re-phasings that cancel out (shifts summing to whole bars) within max_bars are a downbeat-tracking
    excursion, not a meter change: drop both. Returns (kept, [(t_first, t_second)])."""
    rp = list(rp)
    exc = []
    i = 0
    while i < len(rp) - 1:
        (t1, s1), (t2, s2) = rp[i], rp[i + 1]
        if (s1 + s2) % bpb == 0 and t2 - t1 <= max_bars * bar_len:
            exc.append((t1, t2))
            del rp[i:i + 2]
            continue
        i += 1
    return rp, exc


LEVELS = (2.0, 3.0, 0.5, 1 / 3)


def _snap_overrides(beats, downbeats, overrides):
    """A manifest range names bars of the automatic grid; when it covers most of an automatically detected segment
    of another beat period (or that segment covers most of it), the segment's own edges, which come from the beats,
    are used instead of the bar edges (so a confirming override reproduces the automatic grid exactly)."""
    overrides = [(float(a), float(b), float(f)) for a, b, f in overrides]
    if not overrides:
        return overrides
    segs, P = robust_segments(beats, downbeats, 4, fold=False)
    runs = [(s["start"], s["end"]) for s in segs if abs(s["beat_sec"] / P - 1) > 0.03 and s["start"] > -1e8
            and s["end"] < 1e8]
    out = []
    for a, b, f in overrides:
        for r0, r1 in runs:
            ov = min(b, r1) - max(a, r0)
            if ov > 0 and ov >= 0.5 * min(b - a, r1 - r0):
                a, b = (r0 if abs(a - r0) < 0.25 * (r1 - r0) else a), (r1 if abs(b - r1) < 0.25 * (r1 - r0) else b)
                break
        out.append((a, b, f))
    return out


TEMPO_LEVEL_TOL = 0.06      # grid.tempo_bpm matches a beat level within 6 %
MIDI_TEMPO_RANGE = (32, 255)  # what roles.mid (and a Mabinogi score) can hold


def build_grid(beats, downbeats, drum_onsets, duration: float, *, fold=True, auto_rephase=True,
               forced_ts: str | None = None, downbeat_shift_beats: int = 0, meter_changes=(),
               tempo_bpm: float | None = None, fold_overrides=()) -> Grid:
    """meter_changes: [(time, cells_per_bar_or_ts, n_bars)], time = the start of the bar it names, on the grid built
    with the changes before it (MF.corrected_grid). Each change is applied once, to that bar and the n_bars - 1 after
    it, whichever tempo segment makes them; where two changes overlap, the later one has the bars it names. A fourth
    element True marks a bar inside a fold_overrides range (Grid.folded): the grid outside the range is built without
    it.

    fold_overrides: [(t0, t1, factor)] from the manifest, t0/t1 = the named bars' edges on the automatic grid: the
    detected beats in the range are densified (2, 3), thinned (0.5, 0.333) or kept (1), and the range is never folded
    automatically. Only the named range changes: the grid without the overrides is built too, and outside the range
    its bars are kept exactly (`splice`), so an override never moves a barline or undoes an automatic decision
    elsewhere.

    tempo_bpm (manifest): the song's tempo in QUARTER notes per minute, in every meter (in 6/8 the felt beat, the
    dotted quarter, is 2/3 of it). It only picks the beat level: the grid's quarter tempo (from the detected meter, or
    from forced_ts) must be tempo_bpm x1, x2, x3, x1/2 or x1/3 within 6 %, and the beats are re-levelled to match.
    Otherwise GridManifestProblem (the meter must be given too). The MIDI tempo is ALWAYS the measured quarter tempo
    of the grid's main segment (rounded), never the manifest's number, so bars in roles.mid last what they last in
    the recording."""
    named = [(float(a), float(b), float(f)) for a, b, f in fold_overrides]
    kw = dict(fold=fold, auto_rephase=auto_rephase, forced_ts=forced_ts, downbeat_shift_beats=downbeat_shift_beats,
              meter_changes=meter_changes, tempo_bpm=tempo_bpm)
    if not named:
        kw["meter_changes"] = [c[:3] for c in meter_changes]
        return _build(beats, downbeats, drum_onsets, duration, **kw)
    beats_a = np.asarray(beats, float)
    kw["meter_changes"] = [c[:3] for c in meter_changes]
    yes = _build(beats, downbeats, drum_onsets, duration, fold_overrides=_snap_overrides(beats_a, downbeats, named),
                 **kw)
    if any(a <= -1e8 and b >= 1e8 for a, b, _ in named):
        return yes                                       # a fold without bars: the whole song
    kw["meter_changes"] = [c[:3] for c in meter_changes if len(c) < 4 or not c[3]]
    no = _build(beats, downbeats, drum_onsets, duration, **kw)
    return splice(no, yes, [(a, b, f) for a, b, f in named], downbeats, duration)


def _cells_of_ts(ts: str, meter: Meter) -> int:
    num, den = (int(x) for x in ts.split("/"))
    cells = num * (4 / den) * TPQ / meter.cell_ticks
    if cells % 1:                                       # 15/16 on a grid of eighths: never rounded to another length
        raise GridManifestProblem(f"grid.meter_changes: 이 곡의 격자는 한 칸이 8분음표라 {ts} 마디를 쓸 수 없습니다. 8분음표로 "
                                  "나누어떨어지는 박자를 주세요.")
    return int(cells)


def _tempo_edges(beats, segs) -> list:
    """The time at which each tempo segment hands over to the next, to the beat. robust_segments takes an edge from the
    median of nine beats, and the short beat that ends a bar with a fraction (9/8) moves that by a beat. Here: the one
    of the nearest beats that leaves the beats before and after it closest to the tempo of their side."""
    ibi, out = np.diff(beats), []
    for a, b in zip(segs, segs[1:]):
        j = int(np.argmin(np.abs(beats - a["end"])))
        i = np.arange(max(0, j - 6), min(len(ibi), j + 6))
        miss = [np.minimum(np.abs(ibi[i] / (s["beat_sec"] * (s["folded_from"] or 1)) - 1), 0.2) for s in (a, b)]
        fixed = a.get("override") or b.get("override")       # the edge of a manifest range
        near = [0] if fixed else [d for d in (0, -1, 1, -2, 2) if 0 <= j + d < len(beats)]
        d = min(near, key=lambda d: round(float(np.sum(np.where(i < j + d, miss[0], miss[1]))), 3))
        out.append(a["end"] if d == 0 else float(beats[j + d]))
    return out + [1e9]


def _count_beats(t: float, n: float, segs, edges) -> float:
    """The time at which `n` beats of the recording have passed since `t`, each segment's at its own tempo."""
    for s, end in zip(segs, edges):
        left = (end - t) / s["beat_sec"]
        if left > 0:
            if n <= left:
                break
            t, n = end, n - left
    return t + n * s["beat_sec"]


def _on_the_beats(t: float, cells: int, s, meter: Meter, shortest: float) -> tuple[float, bool]:
    """(end of a bar of `cells` cells, is it a downbeat): the estimate `t` moved to the beats of tempo segment `s`. After
    whole beats that is the nearest beat. A bar with a fraction (9/8 = 4 1/2 beats) moves the beats after it, and those
    of the segment may be the ones after it or the ones before it: the nearer of a downbeat and of a beat + the fraction."""
    p, fd = s["beat_sec"], s["first_downbeat"]

    def nearest(origin, step):
        x = origin + round((t - origin) / step) * step
        while x < shortest - 1e-9:
            x += step
        return x
    down, beat = nearest(fd, meter.bpb * p), nearest(fd + cells / meter.k * p, p)
    return (down, True) if abs(down - t) < abs(beat - t) + 1e-6 else (beat, False)


def _last_part_end(t: float, cells: int, p: float, s, meter: Meter) -> float | None:
    """The downbeat of tempo segment `s` that ends the bar of `cells` cells from `t`, when only its part of a beat is in the
    tempo of `s`: 15/16 = three beats at 0.5 s (`p`) and 3/4 of a beat at 0.7 s. That part lasts about as long as a beat of
    the old tempo, so _tempo_edges leaves it there. None when no downbeat lies there, or when it lies as well at a whole
    beat of `p`: the bar is then one of whole beats in the recording, and the asked length counts."""
    whole, part = divmod(cells, meter.k)
    a, bar_len = t + whole * p, meter.bpb * s["beat_sec"]
    end = a + part / meter.k * s["beat_sec"]
    down = s["first_downbeat"] + round((end - s["first_downbeat"]) / bar_len) * bar_len
    return float(down) if abs(down - end) < min(0.1 * p, 0.5 * abs(down - a - p)) else None


def _manifest_bar_end(last: float, drawn: float | None, counted: float, cells: int, s, meter: Meter) -> float:
    """End of a bar of `cells` cells the manifest asks for at `last` where the tempo changes to that of segment `s`: in it,
    beside it, or inside the bar before, which was drawn in the old tempo to its end, so that `last` lies off the beats.
    In this order:
    1. a downbeat of `s` at the asked length from the barline as drawn, in one tempo (`drawn`);
    2. the downbeat of `s` that the asked beats reach when the recording's beats are counted from the last barline that
       is right (`counted`; 4/4 asked for a bar that only looks like 3/4 because the one before was drawn too long);
    3. the beat that count reaches: the barlines after it follow the manifest, as they do inside a segment.
    A bar never gets shorter than half of what was asked."""
    for t in (drawn, counted):
        if t is not None:
            end, down = _on_the_beats(t, cells, s, meter, last + 0.5 * cells / meter.k * s["beat_sec"])
            if down:
                break
    return end


def _build(beats, downbeats, drum_onsets, duration: float, *, fold=True, auto_rephase=True,
           forced_ts: str | None = None, downbeat_shift_beats: int = 0, meter_changes=(),
           tempo_bpm: float | None = None, fold_overrides=(), _level_from: float | None = None) -> Grid:
    """build_grid without the splice; fold_overrides are already snapped."""
    beats = np.asarray(beats, float)
    downbeats = np.asarray(downbeats, float)
    if len(beats) < MIN_BEATS or float(beats[-1] - beats[0]) < 4.0:
        raise GridError(f"박을 거의 찾지 못했습니다(박 {len(beats)}개). 박이 분명한 음악인지 확인하세요. 박이 있는데도 "
                        "이렇다면 매니페스트 grid.tempo_bpm과 grid.meter를 주어도 격자를 만들 수 없습니다.")
    forced = []
    for t0, t1, f in fold_overrides:
        if abs(f - 1) > 0.01:
            beats = np.asarray(transform_beats(beats, downbeats, f, t0, t1), float)
        forced.append((max(t0, -1e9), min(t1, 1e9)))
    triple, ev = subdivision(beats, drum_onsets)
    cnt = [int(np.sum((beats >= a - 0.03) & (beats < b - 0.03))) for a, b in zip(downbeats[:-1], downbeats[1:])]
    vals, cts = np.unique(cnt, return_counts=True) if cnt else (np.array([4]), np.array([1]))
    bpb_auto = int(vals[np.argmax(cts)]) if len(vals) else 4
    bpb_auto = bpb_auto if bpb_auto >= 2 else 4
    # provisional main period for the metrical-level rule
    segs0, P0 = robust_segments(beats, downbeats, bpb_auto, fold=fold, forced=forced)
    meter = forced_meter(P0, forced_ts) if forced_ts else auto_meter(P0, triple, bpb_auto)
    segs, P = (robust_segments(beats, downbeats, meter.bpb, fold=fold, forced=forced) if meter.bpb != bpb_auto
               else (segs0, P0))
    events = []
    main_i = max(range(len(segs)), key=lambda i: min(segs[i]["end"], duration) - max(segs[i]["start"], 0.0))
    main = segs[main_i]
    quarter_bpm = 60.0 / main["beat_sec"] * meter.qfac
    tempo_note = None
    if tempo_bpm and _level_from is None:
        r = float(tempo_bpm) / quarter_bpm
        for f in LEVELS:
            if abs(r / f - 1) < TEMPO_LEVEL_TOL:
                g = _build(transform_beats(beats, downbeats, f), downbeats, drum_onsets, duration, fold=fold,
                           auto_rephase=auto_rephase, forced_ts=forced_ts,
                           downbeat_shift_beats=downbeat_shift_beats, meter_changes=meter_changes,
                           tempo_bpm=tempo_bpm, fold_overrides=[(a, b, 1.0) for a, b in forced],
                           _level_from=quarter_bpm)
                g.events.insert(0, {"type": "manifest_tempo_level", "bar": 1, "bar_end": len(g.bars), "factor": f,
                                    "given_bpm": float(tempo_bpm), "measured_bpm": round(g.quarter_bpm, 2),
                                    "detail": f"detected quarter tempo {quarter_bpm:.1f}; the manifest says "
                                              f"{float(tempo_bpm):g}: beat level x{f:.3g}; the MIDI tempo is the "
                                              f"measured {g.tempo_bpm}"})
                return g
        if abs(r - 1) >= TEMPO_LEVEL_TOL:
            raise GridManifestProblem(_tempo_problem(float(tempo_bpm), quarter_bpm, meter, bool(forced_ts)))
        if abs(float(tempo_bpm) - quarter_bpm) >= 1.0:
            tempo_note = float(tempo_bpm)
    elif tempo_bpm and abs(float(tempo_bpm) / quarter_bpm - 1) >= TEMPO_LEVEL_TOL:
        # re-levelled beats, but the meter detection read them differently (e.g. 4/4 at 194 became 2/4 at 64.7
        # instead of 97): the manifest's tempo still does not fit, so the meter must be given
        raise GridManifestProblem(_tempo_problem(float(tempo_bpm), quarter_bpm, meter, bool(forced_ts)))
    for s in segs:
        s["first_downbeat"] += downbeat_shift_beats * s["beat_sec"]
        s["bpm_quarter"] = round(60.0 / s["beat_sec"] * meter.qfac, 3)
        s["ts"] = meter.ts
    mc = [(t0, spec if isinstance(spec, int) else _cells_of_ts(spec, meter), int(nb))
          for t0, spec, nb in sorted(meter_changes, key=lambda x: x[0])]
    # no automatic re-phasing in and right after the bars a change names; the ones before it stay: its bar number was
    # counted with them
    protect = [(t0 + 0.5 * main["beat_sec"], t0 + (nb * c / meter.k + 4 * meter.bpb) * main["beat_sec"])
               for t0, c, nb in mc]

    bars: list[Bar] = []
    bar_cells = meter.bpb * meter.k

    def add_bar(a, b, cells, seg, why=None):
        bars.append(Bar(0, a, b, cells, meter.cell_ticks, ts_of_cells(cells, meter.cell_ticks, meter.den), seg=seg))
        if why:
            events.append(dict(why, bar_start=round(a, 3), _bar=bars[-1]))

    edges = _tempo_edges(beats, segs)
    waiting = list(mc)      # changes no bar has reached yet
    runs = []               # changes being written: (cells, index of the first bar after them)

    def asked(t, p, end_of):
        """Cells the manifest gives the bar that starts at t, or None. end_of(cells or None): where the bar ends with
        that many cells, or without a change. Every bar of every segment is asked for here when it is made, so a change
        is taken up once, by the bar its time falls on, also when that bar is the one that joins two tempo segments."""
        while True:
            while runs and runs[-1][1] <= len(bars):
                runs.pop()
            want = runs[-1][0] if runs else None
            if not waiting:
                return want
            end = end_of(want)
            if waiting[0][0] >= end - 0.5 * min(p, end - t):
                return want
            _, cells, nb = waiting.pop(0)
            runs.append((cells, len(bars) + nb))

    def manifest_bar(a, b, cells, seg):
        add_bar(a, b, cells, seg, {"type": "manifest_meter", "cells": cells,
                                   "detail": "meter change from the manifest"})

    for si, s in enumerate(segs):
        p = s["beat_sec"]
        bar_len = meter.bpb * p
        a = max(s["start"], -1e5)
        b = min(s["end"], duration + bar_len)
        fd = s["first_downbeat"]
        if s["folded_from"]:
            events.append({"type": "tempo_fold", "factor": s["folded_from"], "start_sec": round(max(a, 0), 2),
                           "end_sec": round(min(b, duration), 2),
                           "detail": f"Beat This tracked x{s['folded_from']:.3g} of the main beat here; refolded"})
        if si != main_i and abs(s["beat_sec"] / main["beat_sec"] - 1) > 0.01:
            events.append({"type": "tempo_segment", "bpm_quarter": s["bpm_quarter"], "start_sec": round(max(a, 0), 2),
                           "end_sec": round(min(b, duration), 2),
                           "detail": f"sustained tempo {s['bpm_quarter']:.1f} vs main {quarter_bpm:.1f}; the MIDI keeps "
                                     "the main tempo, bars follow the recording"})
        # barline anchors for this segment
        if not bars:
            t = fd
            while t > 0:
                t -= bar_len
            start_bl = t
        else:
            last = bars[-1].end
            t = fd
            while t - bar_len >= last + 0.75 * bar_len - 1e-9:
                t -= bar_len
            while t < last + 0.75 * bar_len - 1e-9:
                t += bar_len
            gap = t - last
            raw_cells = gap / (p / meter.k)
            # whole beats only: the MIDI holds one tempo, so a bar must be exactly its meter's length in ticks
            # (a 17/16 bar would be an artefact of the tempo change, not a meter)
            nbeats = max(1, int(round(raw_cells / meter.k)))
            cells = nbeats * meter.k
            whole = int(round(raw_cells)) == bar_cells

            def end_of(c, end=t, own=bar_cells if whole else cells):
                if c in (None, own):              # the bar as it comes out by itself: naming it changes no barline
                    return last + bar_len if whole else end
                counted = _count_beats(bars[-1].start, (bars[-1].cells + c) / meter.k, segs, edges)
                return _manifest_bar_end(last, last + c / meter.k * p, counted, c, s, meter)
            want = asked(last, p, end_of)
            if want is not None:
                t = end_of(want)
                manifest_bar(last, t, want, si)
            elif whole:
                t = last                      # a whole bar to within half a cell: continue from the last barline
            elif cells == bar_cells:
                add_bar(last, t, cells, si)
                if abs(raw_cells - cells) >= 0.5:
                    events.append({"type": "segment_boundary", "bar_start": round(last, 3), "_bar": bars[-1],
                                   "cells_in_audio": round(raw_cells, 2),
                                   "detail": f"tempo segment starts here; this bar spans {raw_cells:.1f} cells of the "
                                             f"recording and is written as one {ts_of_cells(cells, meter.cell_ticks, meter.den)} bar"})
            else:
                add_bar(last, t, cells, si, {"type": "odd_bar", "cause": "segment_boundary", "cells": cells,
                                             "cells_in_audio": round(raw_cells, 2),
                                             "detail": f"tempo segment starts here; the bar before it holds {nbeats} beats "
                                                       f"({raw_cells:.1f} cells of the recording): suspected meter change"})
            start_bl = t
        # re-phasing inside the segment
        seg_end = b
        rp = []
        if auto_rephase:
            rp = _rephase_points(downbeats, start_bl, p, meter.bpb, max(a, start_bl), min(s["end"], duration),
                                 protect=protect, beats=beats)
            rp, exc = _drop_excursions(rp, meter.bpb, bar_len)
            for t_a, t_b in exc:
                events.append({"type": "downbeat_excursion", "start_sec": round(t_a, 2), "end_sec": round(t_b, 2),
                               "bar_start": round(t_a, 3),
                               "detail": "Beat This downbeats moved and came back to the same barlines within a few "
                                         "bars: kept the barlines (downbeat slip, or a short and a long bar that "
                                         "cancel out); check by ear"})
        t = start_bl
        while True:
            # does this segment make the bar that starts at t? If not, the next one does, in its own tempo
            here = t < seg_end - 1e-9 and (si == len(segs) - 1 and t < duration
                                           or t + bar_len <= s["end"] + 0.75 * bar_len)

            def end_of(c, t=t):
                if c in (None, bar_cells):
                    return t + bar_len
                end = t + c * p / meter.k
                if si == len(segs) - 1 or end < edges[si] - (0 if s.get("override") else p):
                    return end
                if end < edges[si] + 1e-6:              # it ends with the old tempo: on the first downbeat of the new one,
                    # which also corrects a part of a beat that _tempo_edges could not tell the tempo of
                    x, down = _on_the_beats(end, c, segs[si + 1], meter, end - 0.5 * p)
                    return x if down else _last_part_end(t, c, p, segs[si + 1], meter) or end
                counted = _count_beats(t, c / meter.k, segs, edges)
                to = next(g for i, g in enumerate(segs) if i > si and counted <= edges[i])
                return _manifest_bar_end(t, end if end < edges[si] + p else None, counted, c, to, meter)
            want = asked(t, p, end_of) if here else None
            if want is not None:
                manifest_bar(t, end_of(want), want, si)
                t = bars[-1].end
                rp = [x for x in rp if x[0] >= t - 0.5 * p]
            elif rp and t + bar_len > rp[0][0] + 0.5 * p:
                shift = int(rp.pop(0)[1])
                L = shift if shift >= 2 else shift + meter.bpb
                if L > meter.bpb and bars and bars[-1].seg == si:   # long bar: absorb the previous regular bar
                    prev = bars.pop()
                    t = prev.start
                cells = L * meter.k
                end = t + L * p
                add_bar(t, end, cells, si, {"type": "rephase", "cells": cells, "beats": L,
                                            "detail": f"Beat This downbeats move by {shift} beat(s) from here on; "
                                                      f"barlines re-phased with one {ts_of_cells(cells, meter.cell_ticks, meter.den)} bar "
                                                      "(suspected meter change, check by ear)"})
                t = end
            elif here:
                add_bar(t, t + bar_len, bar_cells, si)
                t += bar_len
            else:
                break
    # drop bars that start after the end of the audio (and what was said about them); number the rest; MIDI ticks
    gone = {id(x) for x in bars if x.start >= duration}
    events = [e for e in events if id(e.get("_bar")) not in gone]
    bars = [x for x in bars if x.start < duration]
    tick = 0
    for n, x in enumerate(bars, start=1):
        x.n, x.tick = n, tick
        tick += x.ticks
    sanity(bars, segs, meter, duration, named=bool(mc))
    # number the events
    starts = np.array([x.start for x in bars])
    for e in events:
        b_obj = e.pop("_bar", None)
        ref = e.get("bar_start", e.get("start_sec"))
        if b_obj is not None and b_obj.n:
            e["bar"] = b_obj.n
        elif ref is not None:
            e["bar"] = max(1, int(np.searchsorted(starts, ref + 1e-3, side="right")))
        if "end_sec" in e:
            e["bar_end"] = int(np.searchsorted(starts, e["end_sec"] - 1e-6, side="right"))
        if "cells" in e:
            e["ts"] = ts_of_cells(e["cells"], meter.cell_ticks, meter.den)
    segs_out = []
    for s in segs:
        d = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in s.items()}
        d["start"] = max(d["start"], 0.0)
        d["end"] = min(d["end"], round(duration, 3))
        segs_out.append(d)
    written = midi_tempo(quarter_bpm)
    if tempo_note is not None:
        events.insert(0, {"type": "manifest_tempo", "bar": 1, "bar_end": len(bars), "given_bpm": tempo_note,
                          "measured_bpm": round(quarter_bpm, 2),
                          "detail": f"the manifest says {tempo_note:g}; the recording's beats give {quarter_bpm:.1f}: "
                                    f"the MIDI tempo is {written} so the bars keep the recording's length"})
    g = Grid(bars=bars, meter=meter, quarter_bpm=quarter_bpm, tempo_bpm=written, segments=segs_out,
             events=events,
             evidence={"subdivision": ev, "triple": triple, "bar_beat_counts": {int(v): int(c) for v, c in zip(vals, cts)},
                       "main_segment": main_i})
    g.beats_used = beats
    g.evidence.update(downbeat_agreement(g, downbeats))
    g.evidence["beat_residual_ms"] = beat_residuals(g, beats)
    g.events += structural_events(g, beats, downbeats)
    return g


def _time_of(e):
    return e.get("bar_start", e.get("start_sec"))


def number_events(events, bars, meter) -> None:
    """Bar numbers of events from their times (bar_start / start_sec, end_sec)."""
    starts = np.array([x.start for x in bars])
    for e in events:
        ref = _time_of(e)
        if ref is not None:
            e["bar"] = max(1, int(np.searchsorted(starts, ref + 1e-3, side="right")))
        elif e.get("bar_end") is not None:
            e["bar_end"] = len(bars)
        if "end_sec" in e:
            e["bar_end"] = max(e.get("bar", 1), int(np.searchsorted(starts, e["end_sec"] - 1e-6, side="right")))
        if "cells" in e:
            e["ts"] = ts_of_cells(e["cells"], meter.cell_ticks, meter.den)


def _rest_problem(n: int, end: float, rest: float, longer: bool, earlier: bool) -> str:
    """What to change when bar `n` leaves `rest` seconds, too little for a bar, up to the end of a tempo_fold range."""
    ways = (["tempo_fold 범위를 뒤로 한 마디 늘려 주세요."] if longer else []) + (
        [f"이 박자가 마디 {n - 1}에서 끝나도록 박자 바꿈을 앞으로 옮겨 주세요."] if earlier else [])
    return (f"마디 {n} 뒤로 tempo_fold 범위의 끝({end:.2f}초)까지 {max(rest, 0):.2f}초가 남습니다. 마디 하나는 {MIN_BAR_SEC:g}초보다 "
            "길어야 합니다. " + (" 또는 ".join(ways) or "박이 딱 떨어지는 박자(예: 3/4, 4/4)를 주세요."))


def splice(no: Grid, yes: Grid, named, downbeats, duration: float) -> Grid:
    """The fold-override grid `yes` inside the named ranges, the grid without overrides `no` everywhere else.

    named: [(t0, t1, factor)] with t0/t1 the edges of the named bars (automatic grid). Each range is snapped to the
    nearest barlines of `no`, S and E. Outside [S, E) every bar of `no` is kept as it is (same start, end, cells,
    meter), so automatic re-phasings and segment edges elsewhere never change. Inside, the bars of `yes` that lie in
    [S, E); a remainder at either edge becomes one bar of whole beats (reported as an odd bar when it is not a full
    bar) or widens the edge bar when it is under half a beat. A named bar at E keeps its length:
    when a named fraction (9/8) puts its end off the beats of E, the remainder is what is left of the beat."""
    m, my = no.meter, yes.meter
    if (m.ts, m.k, m.cell_ticks, m.bpb) != (my.ts, my.k, my.cell_ticks, my.bpb):
        raise GridManifestProblem(f"grid.tempo_fold을 적용하면 박자 판단이 {m.ts}에서 {my.ts}로 바뀝니다. grid.meter로 곡의 "
                                  "박자를 함께 주세요.")
    nb = no.bars
    starts = np.array([b.start for b in nb])
    ends = np.array([b.end for b in nb])
    spans = []
    for a, b, f in sorted(named):
        i0 = int(np.argmin(np.abs(starts - a)))
        i1 = int(np.argmin(np.abs(ends - b)))
        if i1 >= i0:
            spans.append([i0, i1, f])
    if not spans:
        return no
    if spans[0][0] == 0 and spans[-1][1] == len(nb) - 1 and len(spans) == 1:
        return yes                                       # the range is the whole song
    full = m.bpb * m.k
    bars, events = [], []

    def new_bar(a, b, cells, why):
        x = Bar(0, a, b, cells, m.cell_ticks, ts_of_cells(cells, m.cell_ticks, m.den))
        if cells != full:
            events.append({"type": "odd_bar", "cause": "fold_override_edge", "cells": cells, "bar_start": round(a, 3),
                           "detail": f"edge of the manifest's tempo_fold range ({why}): one bar of "
                                     f"{cells / m.k:g} beat(s); check by ear"})
        return x

    cur = 0
    asked = {e["bar_start"] for e in yes.events if e["type"] == "manifest_meter"}
    T = []
    taken = {}              # start of a bar of `yes` that is used -> its start here, rounded as events have them
    for i0, i1, f in spans:
        bars += [replace(x) for x in nb[cur:i0]]
        S, E = nb[i0].start, nb[i1].end
        T.append((S, E))

        def half_beat(x):
            return 0.5 * (x.end - x.start) / x.cells * m.k
        mid, left, off = [], 0, 0       # left: cells from the last bar to E; off: cells past a whole beat since S
        for x in yes.bars:
            if x.start >= S - half_beat(x):
                off = (off + x.cells) % m.k                          # not 0 after a named bar with a fraction
                part = off if round(x.start, 3) in asked else 0
                n = int(round(((E - x.end) / (x.end - x.start) * x.cells + part) / m.k)) * m.k - part
                if n < 0:
                    if part and x.start < E - half_beat(x):
                        left = n + x.cells          # not the asked length: corrected_grid refuses the change
                    break
                mid.append(replace(x))
                left = n
        if not mid:
            bars += [replace(x) for x in nb[i0:i1 + 1]]          # nothing of `yes` fits: keep the range as it was
            cur = i1 + 1
            continue
        was = {id(x): round(x.start, 3) for x in mid}
        beat = 2 * half_beat(mid[0])
        g = mid[0].start - S
        if g > 0.5 * beat:
            k = max(1, int(round(g / beat)))
            mid.insert(0, new_bar(S, mid[0].start, k * m.k, "start"))
        else:
            mid[0].start = S
        if left:
            rest = E - mid[-1].end
            if rest <= MIN_BAR_SEC and asked:                # corrected_grid puts the entry in front of this text
                n, fraction = len(bars) + len(mid), 2 * left < m.k      # half a beat stays wherever the change goes
                beyond = max(asked) > was.get(id(mid[-1]), 0)           # the change goes on after the range
                raise GridError(_rest_problem(n, E, rest, longer=fraction and i1 + 1 < len(nb) and not beyond,
                                              earlier=fraction and n > 1))
            mid.append(new_bar(mid[-1].end, E, left, "end"))
        else:
            mid[-1].end = E
        bars += mid
        taken.update({was[id(x)]: round(x.start, 3) for x in mid if id(x) in was})
        events.append({"type": "manifest_tempo_fold", "factor": f, "start_sec": round(S, 3), "end_sec": round(E, 3),
                       "bar_start": round(S, 3),
                       "detail": f"manifest tempo_fold x{f:.3g} here; the bars outside this range are the automatic "
                                 "grid's, unchanged"})
        cur = i1 + 1
    bars += [replace(x) for x in nb[cur:]]

    def inside(t):
        return any(S - 1e-6 <= t < E - 1e-6 for S, E in T)
    for e in no.events:
        t = _time_of(e)
        if t is not None and e.get("type") == "manifest_meter":
            t += 0.01                               # a bar's own start, rounded: never the far side of S or E
        if t is None or not inside(t):
            events.append(dict(e))
    for e in yes.events:
        t = _time_of(e)
        if t is None:
            continue
        if e.get("type") == "manifest_meter":       # one bar's event: only with the bar itself
            if t in taken:
                events.append(dict(e, bar_start=taken[t]))
            continue
        for S, E in T:
            if S - 0.5 * (E - S) <= t < S:        # an event of the forced segment that starts just before S
                e = dict(e, start_sec=round(S, 3)) if "start_sec" in e else dict(e)
                if "bar_start" in e:
                    e["bar_start"] = round(S, 3)
                t = S
        if inside(t) and e.get("type") != "manifest_tempo_level":
            events.append(dict(e))
    # segments: `no` outside the ranges, `yes` inside
    segs = []
    for s in no.segments:
        pieces = [(s["start"], s["end"])]
        for S, E in T:
            nxt = []
            for x0, x1 in pieces:
                if E <= x0 or S >= x1:
                    nxt.append((x0, x1))
                    continue
                if S > x0:
                    nxt.append((x0, S))
                if E < x1:
                    nxt.append((E, x1))
            pieces = nxt
        segs += [dict(s, start=round(x0, 4), end=round(x1, 4)) for x0, x1 in pieces if x1 - x0 > 1e-6]
    for s in yes.segments:
        for S, E in T:
            x0, x1 = max(s["start"], S), min(s["end"], E)
            if x1 - x0 > 1e-6:
                segs.append(dict(s, start=round(x0, 4), end=round(x1, 4), override=True))
    segs.sort(key=lambda s: s["start"])
    main_beat = no.segments[no.evidence.get("main_segment", 0)]["beat_sec"]
    same = [i for i, s in enumerate(segs) if abs(s["beat_sec"] - main_beat) < 1e-9]
    main_i = max(same or range(len(segs)), key=lambda i: segs[i]["end"] - segs[i]["start"])
    seg_starts = np.array([s["start"] for s in segs])
    tick = 0
    for n, x in enumerate(bars, start=1):
        x.n, x.tick = n, tick
        tick += x.ticks
        x.seg = max(0, int(np.searchsorted(seg_starts, max(x.start, 0.0) + 1e-6, side="right")) - 1)
    sanity(bars, [dict(s) for s in segs], m, duration, named=bool(asked))
    number_events(events, bars, m)
    g = Grid(bars=bars, meter=m, quarter_bpm=no.quarter_bpm, tempo_bpm=no.tempo_bpm, segments=segs, events=events,
             evidence={k: v for k, v in no.evidence.items()
                       if k in ("subdivision", "triple", "bar_beat_counts")})
    g.evidence["main_segment"] = main_i
    b_no = np.asarray(no.beats_used if no.beats_used is not None else [], float)
    b_yes = np.asarray(yes.beats_used if yes.beats_used is not None else [], float)
    used = np.sort(np.concatenate([b_no[[not inside(t) for t in b_no]] if len(b_no) else b_no,
                                   b_yes[[inside(t) for t in b_yes]] if len(b_yes) else b_yes]))
    g.beats_used = used
    g.folded = T
    g.evidence.update(downbeat_agreement(g, downbeats))
    g.evidence["beat_residual_ms"] = beat_residuals(g, used)
    return g


def midi_tempo(quarter_bpm: float) -> int:
    """The integer tempo written to roles.mid: the grid's own quarter tempo, rounded. A tempo roles.mid cannot hold
    is refused (the beat level is then almost surely wrong)."""
    t = int(round(quarter_bpm))
    lo, hi = MIDI_TEMPO_RANGE
    if not lo <= t <= hi:
        raise GridError(f"찾은 템포(4분음표 {quarter_bpm:.0f})가 roles.mid와 마비노기 악보가 담을 수 있는 {lo}–{hi} 밖입니다. "
                        "박을 두 배나 절반으로 셌을 수 있습니다. 곡의 템포를 매니페스트 grid.tempo_bpm(4분음표 BPM)으로 "
                        "알려 주세요.")
    return t


def _tempo_problem(given: float, quarter: float, meter: Meter, meter_given: bool) -> str:
    r = given / quarter
    lv = "x1, x2, x3, x1/2, x1/3"
    if meter_given:
        return (f"grid.tempo_bpm {given:g}(4분음표 BPM)이 grid.meter {meter.ts}로 읽은 박(4분음표 {quarter:.1f})의 어느 "
                f"단위({lv})와도 맞지 않습니다. 템포는 4분음표 기준입니다(6/8이면 점4분음표 박의 1.5배). 템포나 박자를 "
                "확인하세요.")
    hint = ""
    if abs(r / 1.5 - 1) < TEMPO_LEVEL_TOL or abs(r / 0.75 - 1) < TEMPO_LEVEL_TOL or abs(r / 3.0 - 1) < TEMPO_LEVEL_TOL:
        hint = " 박이 점4분음표인 겹박자(6/8, 12/8 등)로 보입니다."
    elif abs(r / (2 / 3) - 1) < TEMPO_LEVEL_TOL or abs(r / (4 / 3) - 1) < TEMPO_LEVEL_TOL:
        hint = " 박이 4분음표인 홑박자(2/4, 3/4, 4/4)로 보입니다."
    return (f"grid.tempo_bpm {given:g}(4분음표 BPM)이 찾은 박자 {meter.ts}(4분음표 {quarter:.1f})의 어느 박 단위({lv})와도 "
            f"맞지 않습니다.{hint} grid.meter도 함께 주세요(예: {{\"grid\": {{\"tempo_bpm\": {given:g}, \"meter\": "
            f"\"6/8\"}}}}).")


def sanity(bars, segs, meter, duration: float, named=False) -> None:
    """Hard bounds: fail loudly instead of writing a grid that cannot be right. named: the bars hold meters from
    grid.meter_changes. The grid was sane before the last of them (corrected_grid), so the text says what to give there."""
    if not bars:
        raise GridError("마디를 하나도 만들지 못했습니다. 박이 분명한 음악인지 확인하세요.")
    for s in segs:
        q = 60.0 / s["beat_sec"] * meter.qfac
        if not 25.0 <= q <= 400.0 and min(s["end"], duration) - max(s["start"], 0.0) > 2.0:
            raise GridError(f"템포 {q:.0f}(4분음표)는 음악의 박으로 볼 수 없습니다. 박이 분명한 음악인지 확인하세요.")
    lens = np.array([b.end - b.start for b in bars])
    if bars[0].end <= 0 or bars[0].start < -float(np.max(lens)) - 0.05 or bars[0].start >= duration:
        if named:
            raise GridError("1마디가 녹음이 시작되기 전에 끝납니다. 더 긴 박자를 주세요.")
        # -1e5 stands for "no beat to place it by" (robust_segments), which is no time to print
        at = f"({bars[0].start:.2f}초)" if bars[0].start > -1e4 else ""
        raise BarOneError(f"1마디의 자리{at}를 녹음(0–{duration:.1f}초)의 시작에 맞출 수 없습니다. 박을 제대로 찾지 "
                          "못했습니다. 박이 분명한 음악인지 확인해 주세요.")
    if np.any(lens <= MIN_BAR_SEC) or np.any(lens > 16.0):
        raise GridError(f"마디 길이가 {lens.min():.2f}–{lens.max():.2f}초라 음악의 마디로 볼 수 없습니다."
                        + (f" 마디 하나가 {MIN_BAR_SEC:g}초보다 길고 16초를 넘지 않는 박자를 주세요." if named else ""))
    gaps = np.abs(np.array([b.start for b in bars[1:]]) - np.array([b.end for b in bars[:-1]]))
    if len(gaps) and float(gaps.max()) > 0.01:
        raise GridError("마디가 이어지지 않습니다(내부 오류). --debug로 다시 실행해 알려 주세요.")
    expect = (duration - bars[0].start) / float(np.median(lens))
    if not (0.5 * expect - 2 <= len(bars) <= 1.5 * expect + 2):
        raise GridError(f"마디 수({len(bars)})가 길이({duration:.1f}초)와 템포로 본 값({expect:.0f})과 맞지 않습니다."
                        + (" 이 박자로 쓸 마디 수(bars)를 줄이거나, 곡의 박자에 더 가까운 박자를 주세요." if named else ""))


def structural_events(g: Grid, beats, downbeats, min_run: int = 3) -> list:
    """Truth-free grid warnings: (a) runs of >= min_run bars whose barline has no Beat This downbeat while the bars
    around them do (a meter change the grid did not follow, or a wrong bar 1); (b) isolated detected bars with an odd
    beat count (Beat This saw a 2-, 3- or 5-beat bar between normal ones)."""
    ev = []
    per = g.evidence.get("downbeat_on_barline") or []
    i = 0
    while i < len(per):
        if per[i] is False:
            j = i
            while j < len(per) and per[j] is not True:
                j += 1
            n_false = sum(1 for x in per[i:j] if x is False)
            if n_false >= min_run:
                ev.append({"type": "downbeat_mismatch", "bar": g.bars[i].n, "bar_end": g.bars[j - 1].n,
                           "start_sec": round(g.bars[i].start, 2),
                           "detail": f"Beat This downbeats miss the barlines in bars {g.bars[i].n}-{g.bars[j - 1].n}: "
                                     "suspected meter change or shifted barline; check by ear"})
            i = j
        else:
            i += 1
    beats = np.asarray(beats, float)
    db = np.asarray(downbeats, float)
    bpb = g.meter.bpb
    cnt = [int(np.sum((beats >= a - 0.03) & (beats < b - 0.03))) for a, b in zip(db[:-1], db[1:])]
    for k in range(1, len(cnt) - 2):
        c = cnt[k]
        if c != bpb and 1 <= c < 2 * bpb and cnt[k - 1] == bpb and cnt[k + 1] == bpb and cnt[k + 2] == bpb:
            n = g.bars[g.bar_at(float(db[k]) + 0.05)].n
            ev.append({"type": "odd_detected_bar", "bar": n, "beats": c, "start_sec": round(float(db[k]), 2),
                       "detail": f"Beat This counted {c} beats in one bar (normally {bpb}) near bar {n}: "
                                 "suspected short or long bar"})
    return ev


def downbeat_agreement(g: Grid, downbeats) -> dict:
    """Per bar: is there a detected downbeat within 70 ms of the barline? Plus overall share."""
    db = np.asarray(downbeats, float)
    per = []
    for b in g.bars:
        if len(db) == 0:
            per.append(None)
            continue
        near = db[(db >= b.start - 0.25) & (db < b.end - 0.25)]
        if len(near) == 0:
            per.append(None)
        else:
            per.append(bool(np.min(np.abs(near - b.start)) < 0.07))
    vals = [x for x in per if x is not None]
    return {"downbeat_on_barline": per, "downbeat_agreement": round(float(np.mean(vals)), 3) if vals else None}


def beat_residuals(g: Grid, beats) -> list:
    """Per bar: mean |detected beat - nearest grid beat| in ms (None when no beat falls in the bar)."""
    beats = np.asarray(beats, float)
    out = []
    for b in g.bars:
        bb = beats[(beats >= b.start) & (beats < b.end)]
        if not len(bb):
            out.append(None)
            continue
        cell = (b.end - b.start) / b.cells
        beat = cell * g.meter.k
        r = (bb - b.start) / beat
        out.append(round(float(np.mean(np.abs(r - np.round(r))) * beat * 1000), 1))
    return out
