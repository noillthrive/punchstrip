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
from functools import lru_cache
from itertools import combinations

import numpy as np

from .config import InputError

TPQ = 480  # MIDI ticks per quarter note in roles.mid
MIN_BEATS = 8           # fewer detected beats than this: no grid can be built
MIN_BAR_SEC = 0.1       # every bar lasts longer than this
BEAT_SEC = (0.15, 2.0)      # the beat periods the automatic reading takes for music
ANY_BEAT_SEC = (0.02, 20.0)  # with a manifest that says what the beat is: the bounds of the grid it gives count instead


class GridError(InputError):
    """The beats cannot give a sane grid (no music, no beat, nonsense tempo). Raised instead of writing nonsense."""


class GridManifestProblem(ValueError):
    """The manifest's grid part cannot be applied to these beats (tempo_bpm fits no beat level, a fold that changes
    the meter). manifest.corrected_grid turns it into a ManifestError (exit 3)."""


class TempoProblem(GridManifestProblem):
    """grid.tempo_bpm fits no beat level. fact: what does not fit; found: the quarter tempo of the beats as detected;
    meter: one that was tried and fits the given tempo (the text then says to add it)."""

    def __init__(self, fact: str, found: float, given: float = 0.0, meter: str | None = None):
        self.plain = fact + " 템포나 박자(grid.meter)를 확인하세요."
        super().__init__(fact + f" grid.meter도 함께 주세요(예: {{\"grid\": {{\"tempo_bpm\": {given:g}, \"meter\": \"{meter}\"}}}})."
                         if meter else self.plain)
        self.fact, self.found, self.meter = fact, found, meter


class NoBeatError(GridError):
    """Too few beats for any grid: no manifest entry helps."""


class BeatPeriodError(GridError):
    """No beat period within BEAT_SEC."""


class NoRoomError(GridError):
    """Bar `bar`, of a meter change, leaves too little for a bar up to `end`, the end of a tempo_fold range. fraction: it is
    less than half a beat, which goes into a longer bar elsewhere; half a beat or more would be left wherever the change goes."""

    def __init__(self, bar: int, end: float, rest: float, fraction: bool):
        super().__init__(f"마디 {bar} 뒤로 tempo_fold 범위의 끝({end:.2f}초)까지 {max(rest, 0):.2f}초가 남습니다. 마디 하나는 "
                         f"{MIN_BAR_SEC:g}초보다 길어야 합니다.")
        self.bar, self.end, self.fraction = bar, end, fraction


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
    b = np.asarray([x for x in beats if t0 <= x < t1], float)
    return p0 if len(b) < 8 else _comb(b.tobytes(), float(p0), tol)


@lru_cache(maxsize=512)
def _comb(beats: bytes, p0: float, tol: float) -> float:
    """_refine_period on these beats. Kept: the grids tried for one song ask for the same few periods again and again."""
    b = np.frombuffer(beats)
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


def robust_segments(beats, downbeats, bpb, tol=0.03, min_beats=16, fold=True, forced=(), wide=False):
    """Constant-tempo segments: main period P (mode of the local period) plus runs of a sustained other period
    (>= min_beats beats). Phase per segment from the detected beats; first downbeat = mode of the bar phase of the
    detected downbeats in the segment.
    forced: [(t0, t1)] time ranges that are their own segment, at the period of the beats inside them, never
    folded (manifest tempo_fold overrides: the reviewer's beat level wins over the automatic folding there).
    wide: take beat periods outside BEAT_SEC as well."""
    beats = np.asarray(beats, float)
    ibi = np.diff(beats)
    loc = np.array([np.median(ibi[max(0, i - 4): i + 5]) for i in range(len(ibi))])
    lo, hi = ANY_BEAT_SEC if wide else BEAT_SEC
    hist, edges = np.histogram(np.log(loc), bins=np.arange(np.log(lo), np.log(hi), 0.01))
    if not hist.any():
        raise BeatPeriodError(f"찾은 박 간격(중앙값 {float(np.median(loc)):.3f}초)이 음악의 박(0.15–2초) 범위에 하나도 들지 않습니다. "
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
    if cur < 1e9:                       # a forced range over the whole song leaves nothing after it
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
        res.append({**_fit_span(beats, db, bpb, p, a, b, folded), **({"override": True} if is_forced else {})})
    res[0]["start"] = -1e9
    return res, P


def _fit_span(beats, db, bpb, p, a, b, folded) -> dict:
    """One constant-tempo segment [a, b) near the period p."""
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
    return {"start": a, "end": b, "beat_sec": p, "phase": ph, "first_downbeat": fd, "folded_from": folded,
            "downbeats_in_segment": n_db, "downbeat_phase_share": round(share, 3)}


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
    raise GridManifestProblem(f"grid.meter: {ts} 박자는 곡 전체의 박자로 쓸 수 없습니다. 분모가 2, 4, 8인 박자로 적어 주세요. "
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
    idle: list = field(default_factory=list)     # which of the fold_overrides change no bar and were left out (not in as_dict)
    made_from: dict | None = None   # the manifest entries of a grid that stands in for the automatic one (see manifest.py)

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
                f"roles.mid의 템포 {self.tempo_bpm} BPM과 {b0.ts} 박자로는 한 마디가 {midi_bar:.3f}초인데 녹음의 마디는 "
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
        return {"quarter_bpm": float(enough_digits(self.quarter_bpm, self.tempo_bpm, 3)), "tempo_bpm": self.tempo_bpm,
                "meter": self.meter.ts,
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


# ---------------------------------------------------------------------------------------------------- a tempo that drifts

EVEN_BARS = 8           # an even run is at least this long (as long as the window of _rephase_points)
BARLINE_TOL = 0.07      # a downbeat this near a barline (s) is on it
MIN_REST = 1e-3         # what is left of a tempo segment beside a run is longer than this (s)
NOISE = 1e-9            # times that differ by less are the same (s)
MIN_PIECE = 4           # bars: the shortest tempo piece
MISSED = 3              # so many downbeats in a row beside the barlines of a held range are reported


@dataclass
class Run:
    """A stretch in which the meter holds: bar number (from its first barline) and time of the downbeats that say so."""
    n: list
    t: list
    knots: list = field(default_factory=list)       # [(bar number, time)]: the tempo is constant between two of them
    off: int = 0            # downbeats in a row that lie beside its barlines (_beside)

    @property
    def start(self):
        return self.t[0]

    @property
    def end(self):
        return self.t[-1]


def _seg_at(segs, t) -> int:
    return next((i for i, s in enumerate(segs) if t < s["end"]), len(segs) - 1)


def even_runs(downbeats, segs, bpb) -> list:
    """The stretches of EVEN_BARS bars or more whose detected downbeats are evenly spaced: each comes within the tolerance
    of the spacing of the four before it (one downbeat may be missing or one too many between four regular bars on either
    side). The spacing may move from bar to bar, as it does when a band speeds up a little. The tolerance, 60 ms or 4 %
    of the bar but never over a quarter of a beat, is what the 20 ms frames and the tracker's own spread cost; a bar with
    a beat more or less is outside it, and so is a tempo that jumps. A run ends where the beat level changes (a folded or a
    manifest segment)."""
    db = [float(x) for x in downbeats]
    level = [i if s["folded_from"] or s.get("override") else -1 for i, s in enumerate(segs)]
    at = [_seg_at(segs, t) for t in db]
    out, i = [], 0
    while i < len(db) - 1:
        n, t, steps, j, plain, mark = [0], [db[i]], [], i, 0, None
        while j + 1 < len(db):
            beat = segs[at[j]]["beat_sec"]
            want = float(np.median(steps[-4:])) if steps else bpb * beat
            tol = min(max(0.06, 0.04 * want) if steps else 0.1 * want, 0.25 * beat) + 1e-6
            ways = [(1, 1)] + ([(1, 2), (2, 1)] if plain >= 4 else [])     # (downbeats on, bars on)
            nxt = next(((j + m, q) for m, q in ways if j + m < len(db) and level[at[j + m]] == level[at[j]]
                        and abs(db[j + m] - db[j] - q * want) <= tol), None)
            if nxt is None:
                break
            m, q = nxt
            if m == j + 1 and q == 1:
                plain += 1
            else:
                plain, mark = 0, (len(n), j)
            steps.append((db[m] - db[j]) / q)
            n.append(n[-1] + q)
            t.append(db[m])
            j = m
        if mark and plain < 4:                      # nothing regular came after the last gap: the run ended before it
            n, t, j = n[:mark[0]], t[:mark[0]], mark[1]
        if n[-1] >= EVEN_BARS:
            out.append(Run(n, t))
            i = j
        else:
            i += 1
    return out


def _held_run(downbeats, segs, bpb, t0, t1) -> Run:
    """The run of a manifest range [t0, t1) in which the meter holds: barlines from t0 on, a whole number of bars. Every
    downbeat that lies there within 0.3 beat (a part of a beat, never a whole one) is one of them, the others are left
    out, and so is t1 when no whole number of bars reaches it: the grid then leaves the downbeats and says so. The run
    has one bar at least, however short the range is."""
    beat = segs[_seg_at(segs, t0)]["beat_sec"]
    db = sorted([float(x) for x in downbeats if t0 - 0.3 * beat < x < t1 + 0.3 * beat] + [t1])

    def chain(first):
        n, t, steps = [0], [first], []
        for d in db:
            beat = segs[_seg_at(segs, t[-1])]["beat_sec"]
            # the bar: the median between any two of the last five downbeats; while there are fewer, the segment's own bar
            # stands in for the missing ones
            last = list(zip(n, t))[-5:]
            want = float(np.median([(y - x) / (j - i) for (i, x), (j, y) in combinations(last, 2)]
                                   + [bpb * beat] * (5 - len(last))))
            # counted from the last downbeat (the tempo may have jumped) or from where the last five put its barline (it
            # may itself be off): from one downbeat that is off, a good one looks wrong, and the count loses its way
            for at in (t[-1], float(np.median([x + (n[-1] - i) * want for i, x in last]))):
                q = int(round((d - at) / want))
                if q >= 1 and abs(d - at - q * want) <= (0.5 if d == t1 else 0.3) * beat:
                    steps.append((d - t[-1]) / q)
                    n.append(n[-1] + q)
                    t.append(d)
                    break
        return n, t, steps
    ways = [chain(min((x for x in db if abs(x - t0) < 0.3 * beat), default=t0, key=lambda x: abs(x - t0)))]
    ways += [chain(x) for x in db if x < t0 + 4.5 * bpb * beat]
    # the named barline, when a downbeat of its first two bars agrees with it (from the bar on that most downbeats
    # follow); else what most downbeats agree with
    if ways[0][0][1:2] and ways[0][0][1] <= 2:
        bars = [(w[1][0] - ways[0][1][0]) / (bpb * beat) for w in ways]
        ways = [w for w, x in zip(ways, bars) if abs(x - round(x)) * bpb < 0.3]
    n, t, steps = max(ways, key=lambda w: len(w[0]))
    step = float(np.median(steps[:4])) if steps else bpb * beat
    q = int(round((t[0] - t0) / step))
    if q >= 1:                                      # the bars before the first downbeat that fits
        n, t = [0] + [x + q for x in n], [t[0] - q * step] + t
    if len(n) < 2 or t1 - t[-1] > 0.5 * bpb * beat:     # the range goes on after the last downbeat that fits
        want = float(np.median(steps[-4:])) if steps else bpb * beat
        q = max(1, int(round((t1 - t[-1]) / want)))
        n.append(n[-1] + q)
        t.append(t[-1] + q * want)
    return Run(n, t)


def _beside(run: Run, downbeats, bpb) -> int:
    """How many downbeats in a row, at most, lie 0.3 beat or more beside the barlines of `run`."""
    k, t = zip(*run.knots)
    x = np.interp([d for d in downbeats if t[0] < d < t[-1]], t, k)
    most = row = 0
    for off in np.abs(x - np.round(x)) * bpb >= 0.3:
        row = row + 1 if off else 0
        most = max(most, row)
    return most


def _knots(run: Run) -> list:
    """The run's barlines as few constant tempos as follow it: a broken line through (bar number, time), refined until no
    three neighbouring downbeats lie on average more than 25 ms to one side of it, in pieces of MIN_PIECE bars or more."""
    n, t = np.asarray(run.n, float), np.asarray(run.t, float)
    last = int(n[-1])
    ks = [0, last]

    def fit(ks):
        a = np.array([np.interp(n, ks, np.eye(len(ks))[i]) for i in range(len(ks))]).T
        y = np.linalg.lstsq(a, t, rcond=None)[0]
        return y, t - a @ y
    y, r = fit(ks)
    while len(t) >= 3 and float(np.max(np.abs(np.convolve(r, np.ones(3) / 3, "valid")))) > 0.025:
        free = [k for k in range(MIN_PIECE, last - MIN_PIECE + 1) if min(abs(k - x) for x in ks) >= MIN_PIECE]
        # a piece needs downbeats of its own
        free = [k for k in free if all(np.sum((n >= a) & (n <= b)) >= 2 for x in [sorted(ks + [k])]
                                       for a, b in zip(x, x[1:]))]
        if not free:
            break
        ks = min((sorted(ks + [k]) for k in free), key=lambda x: float(np.sum(fit(x)[1] ** 2)))
        y, r = fit(ks)
    return [(k, float(v)) for k, v in zip(ks, y)]


def _contradicts(run: Run, bars, full: int) -> bool:
    """Does the grid leave the run? Either a bar of another length lies inside it, or the barlines of one constant tempo
    drift away from its downbeats, for three bars or more. Barlines that stay beside the downbeats do neither: a whole
    beat is a downbeat slip, which the re-phasing rule judges, and less than half a cell is what a joint costs. An odd
    bar in the first or last two bars of the run belongs to what is beside it: a tempo that jumps there may leave the
    spacing of the downbeats even by chance (five beats at 150 last as long as four at 120)."""
    t0, t1 = np.interp([2, run.n[-1] - 2], run.n, run.t)
    if any(b.cells != full and b.start >= t0 - BARLINE_TOL and b.end <= t1 + BARLINE_TOL for b in bars):
        return True
    starts = np.array([b.start for b in bars])
    if len(starts) < 2:
        return False
    near = [int(np.argmin(np.abs(starts - t))) for t in run.t if t <= starts[-1] + BARLINE_TOL]
    off = np.array([starts[i] - t for i, t in zip(near, run.t)])
    seg = np.array([bars[i].seg for i in near])
    if not len(off) or np.abs(off).min() > BARLINE_TOL:
        return False

    def moves(k):
        o = off[seg == k]
        return len(o) >= 4 and np.ptp(np.convolve(o, np.ones(3) / 3, "valid")) > 0.5 * BARLINE_TOL
    out = np.abs(off) > BARLINE_TOL
    return any(out[i:i + 3].all() and any(moves(k) for k in set(seg[i:i + 3])) for i in range(len(out) - 2))


def _keep_bar_1(r: Run, bars, s, bpb, shift: int) -> None:
    """The first run of the manifest keeps the bar numbers of the grid without it (`bars`, `s` = its first segment):
    bar 1 is the bar that holds 0 s, so the run has the barline next to 0 on the same side of 0. A fit that misses that
    by a few ms would leave a bar 1 without an end, or one bar more or less before every bar number. `shift` =
    downbeat_shift_beats, which moves every barline afterwards: the barlines are compared where they will be drawn. Only
    the knot nearer to that barline moves. A run whose barlines are others (half a beat away or more) is left as it is."""
    beat, by = s["beat_sec"], shift / bpb
    (n0, t0), (n1, t1) = r.knots[:2]
    m = n1 - n0
    full = (t1 - t0) / m
    lines = [bars[0].start - k * bpb * beat for k in range(abs(shift) // bpb + 1, 0, -1)] + [b.start for b in bars]
    line = min((x + shift * beat for x in lines), key=abs)
    j = round((line - t0) / full - by)
    drawn = t0 + (j + by) * full
    if j > m or j < 0 and t0 > bars[0].end - 0.5 * beat or abs(drawn - line) >= 0.5 * beat:
        return                                           # not a barline of this piece
    if line > 0 and drawn < MIN_REST:
        to = 2 * MIN_REST
    elif line <= 0 < drawn:
        to = 0.0
    else:
        return
    c = (j + by) / m                                     # where the barline lies between the two knots
    if c <= 0.5:
        t0 = (to - c * t1) / (1 - c)
    else:
        t1 = (to - (1 - c) * t0) / c
    r.knots[:2] = [(n0, t0), (n1, t1)]


def _pieces(r: Run, s, bpb) -> list:
    """The tempo pieces of run `r` as segments; `s` = the segment it starts in."""
    out = []
    for (n0, t0), (n1, t1) in zip(r.knots, r.knots[1:]):
        p = (t1 - t0) / (n1 - n0) / bpb
        out.append({"start": t0, "end": t1, "beat_sec": p, "phase": t0 % p, "first_downbeat": t0,
                    "folded_from": s["folded_from"], "downbeats_in_segment": sum(t0 <= x < t1 for x in r.t),
                    "downbeat_phase_share": 1.0, "follows_downbeats": True,
                    **({"override": True} if s.get("override") else {}), "_run": True, "_cont": n0 > 0})
    if r.off >= MISSED:
        out[0]["_off"] = (r.off, r.knots[-1][1])
    return out


def _end_at(s, t: float) -> None:
    """Segment `s` ends at `t`, where the run after it has its first barline."""
    s["end"] = t
    if s.get("_tail", -1e9) >= t:
        del s["_tail"]


def _with_runs(segs, runs, even, beats, downbeats, bpb) -> list:
    """The segments with every one of `runs` (in order, apart) drawn by its own tempo pieces. What is left of a segment
    beside a run goes on in the tempo of the piece next to it. It is a segment of its own when it holds an even run that
    is not in `runs` (it has barlines of its own to keep) or when its tempo is another one. A run begins and ends at its
    fitted barlines (`knots`), not at the downbeats they were fitted to, and what is beside it ends and begins there too.
    Marks for _draw: _run = a piece (its edges are exact), _cont = it goes on from the piece before it, _join = the
    segment starts at an edge of a run, with a barline at its first_downbeat, _tail = the last piece goes on after its run ended at this time."""
    out = []
    marks = [(r.start, r.end) for r in runs]

    def own(a, b, s, piece):
        """Is [a, b) of segment s more than the going on of `piece`?"""
        a, b = max(a, float(beats[0])), min(b, float(beats[-1]))
        part = MIN_PIECE * bpb * s["beat_sec"]
        return (any(min(e.end, b) - max(e.start, a) >= part for e in even if (e.start, e.end) not in marks)
                or abs(piece["beat_sec"] / s["beat_sec"] - 1) > 0.03 and b - a > 2 * bpb * s["beat_sec"])

    def rest(a, b, s, join):
        """[a, b) of segment s as a segment of its own. Behind a run it begins at its first barline from half a beat before
        `a`, or at the next one when only that one has a downbeat (what lies before its downbeats is not measured)."""
        new = _fit_span(beats, downbeats, bpb, s["beat_sec"], a, b, s["folded_from"])
        if join:
            p, fd = new["beat_sec"], new["first_downbeat"]
            x = fd + math.ceil((a - 0.5 * p - fd) / (bpb * p)) * bpb * p
            heard = [float(np.min(np.abs(downbeats - y))) < BARLINE_TOL for y in (x, x + bpb * p)]
            new.update({"first_downbeat": x + bpb * p if heard == [False, True] else x, "_join": True})
        return {**new, **({"override": True} if s.get("override") else {})}
    k = 0
    for s in segs:
        a, b = s["start"], s["end"]
        if out and out[-1]["end"] > a:                       # a run covers the start of this segment
            a = out[-1]["end"]
        if a >= b - 1e-6:
            continue
        while k < len(runs) and runs[k].start < b - 1e-6:
            r = runs[k]
            k += 1
            new = _pieces(r, s, bpb)
            s0 = new[0]["start"]
            while (out and s0 - a < 2 * bpb * s["beat_sec"] and out[-1]["end"] == a and not out[-1].get("_run")
                   and not (own(out[-1]["start"], a, out[-1], new[0]) or s["folded_from"] or s.get("override")
                            or out[-1]["folded_from"] or out[-1].get("override"))):
                a = out.pop()["start"]                       # a tempo segment of a beat or two: the run starts the song
            if s0 > max(a + 1e-6, MIN_REST):
                prev = out[-1] if out and out[-1].get("_run") and abs(out[-1]["end"] - a) < 1e-6 else None
                since = prev.get("_tail", a) if prev is not None else a             # the last barline of the run before
                gap = round((s0 - since) / prev["beat_sec"]) if prev is not None else 1
                if gap % bpb == 0 and 0 < gap <= 16 * bpb and prev is not None:
                    # downbeats that leave the barlines and are back on them within 16 bars: a slip, as in
                    # _drop_excursions. The bars between the two runs are as long as fits
                    p = (s0 - since) / gap
                    prev["end"] = since
                    prev.pop("_tail", None)
                    out.append({**prev, "start": since, "end": s0, "beat_sec": p, "phase": since % p, "_cont": True,
                                "first_downbeat": since, "downbeats_in_segment": 0, "downbeat_phase_share": 0.0})
                    new[0]["_cont"] = True
                elif prev is not None and not own(a, s0, s, prev):
                    prev.setdefault("_tail", prev["end"])
                    prev["end"] = s0
                    new[0]["_join"] = True
                elif own(a, s0, s, new[0]):
                    out.append(rest(a, s0, s, prev is not None))
                    new[0]["_join"] = True
                else:
                    new[0].update({"start": a}, **({"_join": True} if prev is not None else {}))
            elif out:                                        # at the end of what is before it, or a few ms inside that
                _end_at(out[-1], s0)
                new[0]["_join"] = True
            out += new
            a = out[-1]["end"]
        if a >= b - 1e-6:
            continue
        if out and out[-1].get("_run") and not (own(a, b, s, out[-1]) or s["folded_from"] or s.get("override")):
            out[-1].setdefault("_tail", out[-1]["end"])
            out[-1]["end"] = b
        elif a == s["start"]:
            out.append(dict(s))                              # no run touches it
        else:
            out.append(rest(a, b, s, True))
    out[0]["start"] = -1e9
    return out


def _with_ranges(segs, held, bars, events, downbeats, bpb, duration: float, shift: int = 0) -> list:
    """The segments `segs` with the runs of the manifest's ranges (`held`, in order, apart) laid over them. `bars` and
    `events` are what _draw makes of `segs`: outside the ranges these bars stay. So a segment goes on after a range at
    the first of its barlines there, and its re-phasings are the ones it had (_rp, _exc), not looked for again in what
    is left of it. Up to that barline the range goes on: a rest of less than a bar is an odd bar at its edge."""
    def lines(i, s):
        """The barlines from which a bar of segment `s` goes on in its own tempo, also where the segment before drew it."""
        p = s["beat_sec"]
        return [b.start for a, b in zip([None] + bars, bars) if b.start < duration
                and (a is not None and a.seg == b.seg == i
                     or s["start"] - 0.5 * p < b.start < s["end"] and abs(b.end - b.start - bpb * p) < 1e-3)]
    moves = [(e["_bar"].end, e["beats"] if e["beats"] <= bpb else e["beats"] - bpb) for e in events if e["type"] == "rephase"]
    slips = [(e["start_sec"], e["end_sec"]) for e in events if e["type"] == "downbeat_excursion"]

    def part(s, a, b, at):
        """[a, b) of segment `s`; at = its first barline, None = it starts as it did."""
        new = dict(s, start=a, downbeats_in_segment=int(np.sum((downbeats >= a) & (downbeats < b))))
        _end_at(new, b)
        if at is not None:
            new.update({"first_downbeat": at, "phase": at % s["beat_sec"], "_join": True, "_cont": False})
        since = a if at is None else at + 0.5 * s["beat_sec"]
        return dict(new, _rp=[m for m in moves if since < m[0] < b + 0.5 * s["beat_sec"]],
                    _exc=[x for x in slips if a <= x[0] < b])

    def go_on(t):
        """What was laid last lasts to `t`."""
        if t > out[-1]["end"]:
            if out[-1].get("_run"):
                out[-1].setdefault("_tail", out[-1]["end"])
            out[-1]["end"] = t
        else:
            _end_at(out[-1], t)
    whole = []
    for i, s in enumerate(segs):
        fd = s["first_downbeat"]
        if s.get("_join") and any(h.start < fd and h.end > s["start"] for h in held):
            # up to the edge at its first downbeat the segment before drew the bars, in the tempo of this one
            before = [x for x in lines(i, s) if s["start"] - 0.5 * s["beat_sec"] < x < fd - 1e-6]
            if before:
                whole.append((i, part(s, s["start"], fd, before[0])))
                s = dict(s, start=fd)
        whole.append((i, s))
    _keep_bar_1(held[0], bars, segs[0], bpb, shift)
    out, k, behind = [], 0, False                            # behind: the last one of `out` is a piece of a range
    for i, s in whole:
        a, b, p = s["start"], s["end"], s["beat_sec"]
        if out and out[-1]["end"] > a:
            a = out[-1]["end"]
        while a < b - 1e-6:
            r = held[k] if k < len(held) and held[k].start < b - 1e-6 else None
            end = r.knots[0][1] if r else b
            own = [x for x in lines(i, s) if x >= a - 0.5 * p] if r or behind else []
            at = own[0] if own and a < duration else 1e9
            if behind:                                       # does a barline of this segment lie before `end`?
                room = at < end - 1e-6
                if room and at < a:                          # a few ms inside the range: the segment starts there
                    _end_at(out[-1], at)
                    a = at
            elif r and out:
                room = at <= end + 0.5 * p and end > a + 0.5 * p
            else:                                            # no bar before the range: the range starts the song
                room = r is None or end > bars[0].end - 0.5 * p
            if room and min(end, duration) > max(a, 0.0) + MIN_REST:
                out.append(part(s, a, end, at if behind else None) if r or behind else dict(s))
                behind = False
            elif out:
                go_on(end)
            if r is None:
                break
            new = _pieces(r, s, bpb)
            new[0]["_join"] = bool(out)
            out += new
            a, k, behind = out[-1]["end"], k + 1, True
    out[0]["start"] = -1e9
    return out


def _follow(segs, beats, downbeats, meter: Meter, duration: float, holds=(), shift: int = 0) -> list:
    """The segments, with the tempo following the detected downbeats where these are evenly spaced and the constant
    tempos contradict them (_contradicts), and in the manifest's `holds` (ranges side by side are one range). Judged on
    the grid without the rest of the manifest, so a named bar never changes the tempo around it. Without a contradiction
    the segments stay as they are."""
    even = even_runs(downbeats, segs, meter.bpb)
    # a short run beside the barlines of the runs before and after it is a downbeat slip (see _drop_excursions)
    for x, y, z in list(zip(even, even[1:], even[2:])):
        beat = (y.end - y.start) / y.n[-1] / meter.bpb
        j1, j2 = round((y.start - x.end) / beat), round((z.start - y.end) / beat)
        if y.n[-1] <= 16 and j1 % meter.bpb and (j1 + j2) % meter.bpb == 0:
            even.remove(y)
    chosen, now = [], segs
    for _ in range(len(even) + 1 if even or holds else 0):
        bars, events = _draw(now, beats, downbeats, meter, duration)
        new = [e for e in even if e not in chosen and _contradicts(e, bars, meter.bpb * meter.k)]
        if not new:
            break
        chosen = sorted(chosen + new, key=lambda r: r.start)
        for r in new:
            r.knots = _knots(r)
        now = _with_runs(segs, chosen, even, beats, downbeats, meter.bpb)
    held = []
    for a, b in sorted(holds):
        r = _held_run(downbeats, segs, meter.bpb, a, b)
        while held and (a <= held[-1][1] + 1e-6 or r.start < held[-1][2].end - 1e-6):     # side by side: one range
            a0, b0, _ = held.pop()
            a, b = a0, max(b, b0)
            r = _held_run(downbeats, segs, meter.bpb, a, b)
        held.append((a, b, r))
    # a range inside a run that is drawn is held already
    held = [r for _, _, r in held
            if not any(e.start - BARLINE_TOL <= r.start and r.end <= e.end + BARLINE_TOL for e in chosen)]
    for r in held:
        r.knots = _knots(r)
        r.off = _beside(r, downbeats, meter.bpb)
    return _with_ranges(now, held, bars, events, downbeats, meter.bpb, duration, shift) if held else now


LEVELS = (2.0, 3.0, 0.5, 1 / 3)


def _snap_overrides(beats, downbeats, overrides):
    """A manifest range names bars of the automatic grid; when it covers most of an automatically detected segment
    of another beat period (or that segment covers most of it), the segment's own edges, which come from the beats,
    are used instead of the bar edges (so a confirming override reproduces the automatic grid exactly)."""
    overrides = [(float(a), float(b), float(f)) for a, b, f in overrides]
    if not overrides:
        return overrides
    try:
        segs, P = robust_segments(beats, downbeats, 4, fold=False)
    except BeatPeriodError:             # the manifest has said what the beat is
        segs, P = robust_segments(beats, downbeats, 4, fold=False, wide=True)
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
MIDI_TEMPO_RANGE = (32, 255)  # the game's: roles.mid is written for a score that has to stay in it


def build_grid(beats, downbeats, drum_onsets, duration: float, *, fold=True, auto_rephase=True,
               forced_ts: str | None = None, downbeat_shift_beats: int = 0, meter_changes=(),
               tempo_bpm: float | None = None, fold_overrides=(), meter_holds=()) -> Grid:
    """meter_changes: [(time, cells_per_bar_or_ts, n_bars)], time = the start of the bar it names, on the grid built
    with the changes before it (MF.corrected_grid). Each change is applied once, to that bar and the n_bars - 1 after
    it, whichever tempo segment makes them; where two changes overlap, the later one has the bars it names. A fourth
    element True marks a bar inside a fold_overrides range (Grid.folded): the grid outside the range is built without
    it.

    meter_holds: [(t0, t1)] from the manifest, t0/t1 = the named bars' edges on the automatic grid: no short or long bar
    lies there; the barlines follow the detected downbeats (see _held_run).

    fold_overrides: [(t0, t1, factor)] from the manifest, t0/t1 = the named bars' edges on the automatic grid: the
    detected beats in the range are densified (2, 3), thinned (0.5, 0.333) or kept (1), and the range is never folded
    automatically. Only the named range changes: the grid without the overrides is built too, and outside the range
    its bars are kept exactly (`splice`), so an override never moves a barline or undoes an automatic decision
    elsewhere. A range in which no barline comes or goes (_same_bars) changes nothing: the grid is the one without it, and
    Grid.idle has its index.

    tempo_bpm (manifest): the song's tempo in QUARTER notes per minute, in every meter (in 6/8 the felt beat, the
    dotted quarter, is 2/3 of it). It only picks the beat level: the grid's quarter tempo (from the detected meter, or
    from forced_ts) must be tempo_bpm x1, x2, x3, x1/2 or x1/3 within 6 %, and the beats are re-levelled to match.
    Otherwise TempoProblem (the meter must be given too), except where the detected meter puts the tempo outside what
    roles.mid can hold: that reading is wrong for sure, and a meter that fits the given tempo takes its place (event
    manifest_tempo_meter). The MIDI tempo is ALWAYS the measured quarter tempo
    of the grid's main segment (rounded), never the manifest's number, so bars in roles.mid last what they last in
    the recording."""
    named = [(float(a), float(b), float(f)) for a, b, f in fold_overrides]
    kw = dict(fold=fold, auto_rephase=auto_rephase, forced_ts=forced_ts, downbeat_shift_beats=downbeat_shift_beats,
              meter_changes=meter_changes, tempo_bpm=tempo_bpm, meter_holds=meter_holds)
    song, beats_a = (beats, downbeats, drum_onsets, duration), np.asarray(beats, float)
    left, changes, idle = dict(enumerate(named)), [(*c[:3], len(c) > 3 and c[3]) for c in meter_changes], []
    while left:
        kw["meter_changes"] = [c[:3] for c in changes]
        yes = _build(*song, fold_overrides=_snap_overrides(beats_a, downbeats, list(left.values())), **kw)
        whole = any(a <= -1e8 and b >= 1e8 for a, b, _ in left.values())           # a fold without bars: the whole song
        kw["meter_changes"] = [c[:3] for c in changes if not c[3]]
        try:
            no = _build(*song, **kw)
        except (GridError, GridManifestProblem):
            if not whole:
                raise
            g = yes                                      # the song has no grid without it
            break
        try:
            g = splice(no, yes, [(-1e9, 1e9, f) if whole else (a, b, f) for a, b, f in left.values()], downbeats, duration)
            break
        except _NoEffect as e:                           # once more without these; a change inside one is outside now
            for i in [list(left)[j] for j in e.spans]:
                del left[i]
                idle.append(i)
            changes = [(*c[:3], c[3] and not any(a - 1e-6 <= c[0] < b - 1e-6 for a, b in e.spans.values())) for c in changes]
    else:                                                # no range is left; `no` is that grid when it has all the changes
        every = [c[:3] for c in changes]
        g = no if named and kw["meter_changes"] == every else _build(*song, **{**kw, "meter_changes": every})
    g.idle = sorted(idle)
    return g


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
        # the edge of a manifest range, or of a tempo piece that was laid on the downbeats
        fixed = a.get("override") or b.get("override") or a.get("_run") or b.get("_run")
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


def _beats_between(t0: float, t1: float, segs, edges) -> float:
    """How many beats of the recording lie from t0 to t1, each segment's at its own tempo."""
    n, a = 0.0, -1e18
    for s, end in zip(segs, edges):
        n += max(0.0, min(t1, end) - max(t0, a)) / s["beat_sec"]
        a = end
    return n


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


def _meters_at(tempo: float, beats, downbeats) -> list:
    """Meters to try for the quarter tempo `tempo` when it fits no beat level in the detected one: the detected bar (twice
    that while it is shorter than two quarters) counted in that tempo, as the detected beat has it (a quarter: simple, a
    dotted quarter: compound) and then the other way, and last the two most common meters."""
    beat = float(np.median(np.diff(beats)))
    bar = float(np.median(np.diff(downbeats))) if len(downbeats) > 1 else 4 * beat
    n = max(1, int(round(bar * tempo / 30)))                       # eighths
    while n < 4:
        n *= 2
    simple, compound = [f"{n // 2}/4"] if n % 2 == 0 else [], [f"{n}/8"] if n % 2 or n % 3 == 0 else []

    def off(levels):
        return min(abs(math.log(max(tempo * beat, 1e-6) / 60 / x)) for x in levels)
    first = compound + simple if off((1.5, 0.75)) < off((1, 2, 0.5)) else simple + compound
    return (first if n <= 32 else []) + ["4/4", "6/8"]


def tempos_to_try(beats, downbeats, rates=()) -> list:
    """Quarter tempos the MIDI can hold that these beats may fit, the likeliest first: the beat levels, simple and compound,
    of `rates` (the quarter tempos of grids that could be built), of the main beat period, and of the middle one of the
    spacings over eight beats. The last can lie between the two rates of beats that have two; very close beats need it."""
    b = np.asarray(beats, float)
    rates = [*rates]
    try:
        rates.append(60 / robust_segments(b, np.asarray(downbeats, float), 4, wide=True)[1])
    except GridError:
        pass
    rates.append(420 / max(float(np.median(b[7:] - b[:-7])), 7e-3))
    out = []
    for rate in rates:
        slower = (1 / 6, 1 / 4) if rate > MIDI_TEMPO_RANGE[1] else ()       # the beats are eighths or less
        out += [int(round(rate * u)) for u in (1, 1 / 2, 2, 1 / 3, 3, 3 / 2, 3 / 4, 9 / 2, *slower) if _midi_holds(rate * u)]
    return list(dict.fromkeys(out))


def _build(beats, downbeats, drum_onsets, duration: float, *, fold_overrides=(), **kw) -> Grid:
    """build_grid without the splice; fold_overrides are already snapped. What the manifest says of the whole song (meter,
    tempo, beat level) counts before what the automatic reading takes for possible."""
    beats = np.asarray(beats, float)
    downbeats = np.asarray(downbeats, float)
    if len(beats) < MIN_BEATS or float(beats[-1] - beats[0]) < 4.0:
        raise NoBeatError(f"박을 거의 찾지 못했습니다(박 {len(beats)}개). 박이 분명한 음악인지 확인하세요. 박이 있는데도 "
                          "이렇다면 매니페스트 grid.tempo_bpm과 grid.meter를 주어도 격자를 만들 수 없습니다.")
    forced = []
    for t0, t1, f in fold_overrides:
        if abs(f - 1) > 0.01:
            beats = np.asarray(transform_beats(beats, downbeats, f, t0, t1), float)
        forced.append((max(t0, -1e9), min(t1, 1e9)))
    song, tempo, ts = (beats, downbeats, drum_onsets, duration), kw.get("tempo_bpm"), kw.get("forced_ts")
    told = tempo or ts or forced
    for wide in (False, True):
        try:
            return _build_on(*song, forced=forced, wide=wide, **kw)
        except (GridError, GridManifestProblem) as e:
            why = e
        inside = BEAT_SEC[0] <= float(np.median(np.diff(beats))) <= BEAT_SEC[1]
        if not told or inside and not isinstance(why, BeatPeriodError):
            break
    if not isinstance(why, TempoProblem) or ts or kw.get("_level_from") is not None:
        raise why
    for ts in _meters_at(float(tempo), beats, downbeats):
        try:
            g = _build(*song, fold_overrides=[(a, b, 1.0) for a, b in forced], **{**kw, "forced_ts": ts})
        except (GridError, GridManifestProblem):
            continue
        if _midi_holds(why.found):
            raise TempoProblem(why.fact, why.found, float(tempo), ts)
        g.events.insert(0, {"type": "manifest_tempo_meter", "bar": 1, "bar_end": len(g.bars), "given_bpm": float(tempo),
                            "found_bpm": round(why.found, 1), "ts": g.meter.ts,
                            "detail": f"the detected meter gives quarter tempo {why.found:.0f}, outside the game's tempo range "
                                      f"({MIDI_TEMPO_RANGE[0]}-{MIDI_TEMPO_RANGE[1]}); read in {g.meter.ts}, which fits the "
                                      f"manifest's {float(tempo):g}"})
        return g
    raise why


def _build_on(beats, downbeats, drum_onsets, duration: float, *, fold=True, auto_rephase=True,
              forced_ts: str | None = None, downbeat_shift_beats: int = 0, meter_changes=(),
              tempo_bpm: float | None = None, forced=(), meter_holds=(), wide=False,
              _level_from: float | None = None, _again=False) -> Grid:
    """The grid on these beats. forced: the time ranges of the manifest's tempo_fold, whose beats are re-levelled already;
    wide: see robust_segments; _level_from: the quarter tempo before the beats were re-levelled for tempo_bpm; _again:
    they were re-levelled twice."""
    triple, ev = subdivision(beats, drum_onsets)
    cnt = [int(np.sum((beats >= a - 0.03) & (beats < b - 0.03))) for a, b in zip(downbeats[:-1], downbeats[1:])]
    vals, cts = np.unique(cnt, return_counts=True) if cnt else (np.array([4]), np.array([1]))
    bpb_auto = int(vals[np.argmax(cts)]) if len(vals) else 4
    bpb_auto = bpb_auto if bpb_auto >= 2 else 4
    # provisional main period for the metrical-level rule
    segs0, P0 = robust_segments(beats, downbeats, bpb_auto, fold=fold, forced=forced, wide=wide)
    meter = forced_meter(P0, forced_ts) if forced_ts else auto_meter(P0, triple, bpb_auto)
    segs, P = (robust_segments(beats, downbeats, meter.bpb, fold=fold, forced=forced, wide=wide) if meter.bpb != bpb_auto
               else (segs0, P0))
    quarter_bpm = 60.0 / segs[_main(segs, duration)]["beat_sec"] * meter.qfac
    r = float(tempo_bpm) / quarter_bpm if tempo_bpm else 1.0
    if abs(r - 1) >= TEMPO_LEVEL_TOL:
        # a meter can read the re-levelled beats at another level again (3/4 at 240 from beats at 120: twice as many beats
        # are eighths of 3/4 at 120), so this is done twice at most
        for f in LEVELS if not _again else ():
            if abs(r / f - 1) < TEMPO_LEVEL_TOL:
                g = _build(transform_beats(beats, downbeats, f), downbeats, drum_onsets, duration, fold=fold,
                           auto_rephase=auto_rephase, forced_ts=forced_ts,
                           downbeat_shift_beats=downbeat_shift_beats, meter_changes=meter_changes,
                           tempo_bpm=tempo_bpm, fold_overrides=[(a, b, 1.0) for a, b in forced],
                           meter_holds=meter_holds,
                           _level_from=_level_from or quarter_bpm, _again=_level_from is not None)
                if _level_from is None:
                    g.events.insert(0, {"type": "manifest_tempo_level", "bar": 1, "bar_end": len(g.bars), "factor": f,
                                        "given_bpm": float(tempo_bpm),
                                        "measured_bpm": float(enough_digits(g.quarter_bpm, g.tempo_bpm, 2)),
                                        "detail": f"detected quarter tempo {quarter_bpm:.1f}; the manifest says "
                                                  f"{float(tempo_bpm):g}: beat level x{f:.3g}; the MIDI tempo is the "
                                                  f"measured one, rounded: {g.tempo_bpm}"})
                return g
        # also when re-levelled beats are read in another meter (e.g. 4/4 at 194 became 2/4 at 64.7 instead of 97): the
        # manifest's tempo still does not fit, so the meter must be given
        raise TempoProblem(_tempo_problem(float(tempo_bpm), quarter_bpm, meter, bool(forced_ts)), _level_from or quarter_bpm)
    segs = _follow(segs, beats, downbeats, meter, duration, meter_holds, downbeat_shift_beats)
    main_i = _main(segs, duration)
    quarter_bpm = 60.0 / segs[main_i]["beat_sec"] * meter.qfac
    tempo_note = (float(tempo_bpm) if tempo_bpm and _level_from is None and abs(float(tempo_bpm) - quarter_bpm) >= 1.0
                  else None)
    for s in segs:
        s["first_downbeat"] += downbeat_shift_beats * s["beat_sec"]
        if "_rp" in s:
            s["_rp"] = [(t + downbeat_shift_beats * s["beat_sec"], n) for t, n in s["_rp"]]
        s["bpm_quarter"] = round(60.0 / s["beat_sec"] * meter.qfac, 3)
        s["ts"] = meter.ts
    mc = [(t0, spec if isinstance(spec, int) else _cells_of_ts(spec, meter), int(nb))
          for t0, spec, nb in sorted(meter_changes, key=lambda x: x[0])]
    bars, events = _draw(segs, beats, downbeats, meter, duration, mc, auto_rephase)
    for s in segs:
        if "_off" in s:
            off, end = s["_off"]
            end += downbeat_shift_beats * s["beat_sec"]
            events.append({"type": "manifest_hold", "start_sec": round(max(s["first_downbeat"], 0.0), 2),
                           "end_sec": round(min(end, duration), 2), "bar_start": round(max(s["first_downbeat"], 0.0), 3),
                           "downbeats_off": off,
                           "detail": f"{off} Beat This downbeats in a row lie beside the barlines of this meter_holds range: "
                                     "it may hold a bar too many or too few; check by ear"})
    # drop bars that start after the end of the audio (and what was said about them); number the rest; MIDI ticks
    gone = {id(x) for x in bars if x.start >= duration}
    events = [e for e in events if id(e.get("_bar")) not in gone]
    bars = [x for x in bars if x.start < duration]
    tick = 0
    for n, x in enumerate(bars, start=1):
        x.n, x.tick = n, tick
        tick += x.ticks
    segs, main_i = _in_the_recording(segs, bars, main_i, duration)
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
        d = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in s.items() if not k.startswith("_")}
        d["start"], d["end"] = _written(s, duration)
        segs_out.append(d)
    written = midi_tempo(quarter_bpm)
    if tempo_note is not None:
        events.insert(0, {"type": "manifest_tempo", "bar": 1, "bar_end": len(bars), "given_bpm": tempo_note,
                          "measured_bpm": float(enough_digits(quarter_bpm, written, 2)),
                          "detail": f"the manifest says {tempo_note:g}; the recording's beats give "
                                    f"{enough_digits(quarter_bpm, written)}: the MIDI tempo is {written} so the bars keep the recording's length"})
    g = Grid(bars=bars, meter=meter, quarter_bpm=quarter_bpm, tempo_bpm=written, segments=segs_out,
             events=events,
             evidence={"subdivision": ev, "triple": triple, "bar_beat_counts": {int(v): int(c) for v, c in zip(vals, cts)},
                       "main_segment": main_i})
    g.beats_used = beats
    g.evidence.update(downbeat_agreement(g, downbeats))
    g.evidence["beat_residual_ms"] = beat_residuals(g, beats)
    g.events += structural_events(g, beats, downbeats)
    return g


def _main(segs, duration: float) -> int:
    """The main segment: the one that lasts longest inside the recording."""
    return max(range(len(segs)), key=lambda i: min(segs[i]["end"], duration) - max(segs[i]["start"], 0.0))


def _draw(segs, beats, downbeats, meter: Meter, duration: float, mc=(), auto_rephase=True) -> tuple[list, list]:
    """The bars of the tempo segments `segs` with the manifest's meter changes mc = [(time, cells, bars)], and the events
    they leave (_bar = the bar an event is about). The bars are numbered later."""
    events = []
    main_i = _main(segs, duration)
    main = segs[main_i]
    quarter_bpm = 60.0 / main["beat_sec"] * meter.qfac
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
        bpm = round(60.0 / p * meter.qfac, 3)
        if s["folded_from"] and not s.get("_cont"):
            z = si                                          # the pieces of one run are one folded stretch
            while z + 1 < len(segs) and segs[z + 1].get("_cont"):
                z += 1
            events.append({"type": "tempo_fold", "factor": s["folded_from"], "start_sec": round(max(a, 0), 2),
                           "end_sec": round(min(segs[z]["end"], duration), 2),
                           "detail": f"Beat This tracked x{s['folded_from']:.3g} of the main beat here; refolded"})
        if si != main_i and abs(s["beat_sec"] / main["beat_sec"] - 1) > 0.01:
            events.append({"type": "tempo_segment", "bpm_quarter": bpm, "start_sec": round(max(a, 0), 2),
                           "end_sec": round(min(b, duration), 2),
                           "detail": f"sustained tempo {bpm:.1f} vs main {quarter_bpm:.1f}; the MIDI keeps "
                                     "the main tempo, bars follow the recording"})
        # barline anchors for this segment
        if not bars:
            # bar 1 is the bar that holds 0 s: it starts at 0 or before and ends after 0
            t, zero = fd, NOISE if s.get("_run") else 0.0
            while t > zero:
                t -= bar_len
            while s.get("_run") and t + bar_len <= zero:             # a run may start a bar before the recording
                t += bar_len
            start_bl = min(t, 0.0)
        elif s.get("_cont"):
            start_bl = bars[-1].end          # the next piece of a run: the beats go on without a joint
        elif s.get("_join"):
            # the edge of a run: its barlines are known, so the bars before it end there. Less than a bar is left to
            # fill (see `here`), in whole beats; one beat makes the bar before it longer, as a re-phasing does
            last, start_bl = bars[-1].end, s["first_downbeat"]
            n = int(round(_beats_between(last, start_bl, segs, edges)))
            if last - start_bl > 0.5 * max(p, segs[si - 1]["beat_sec"]) + 1e-6:
                n = -1
            if n == 1 and bars[-1].cells == bar_cells and not any(e.get("_bar") is bars[-1] for e in events):
                prev = bars.pop()
                last, n = prev.start, n + meter.bpb
            elif n == 1:
                start_bl, n = start_bl + bar_len, n + meter.bpb
            if n < 0:
                start_bl = last                 # a bar the manifest names reaches over the edge: the barlines follow it
            elif n == 0 and len(bars) == 1 and start_bl <= NOISE:
                bars.pop()                      # nothing of it is left inside the recording: the run starts the song
                start_bl = min(start_bl, 0.0)
            elif n == 0:
                bars[-1].end = start_bl

            def end_of(c, last=last, end=start_bl, own=n * meter.k):
                return end if c in (None, own) else _count_beats(last, c / meter.k, segs, edges)
            want = asked(last, p, end_of) if n >= 1 else None
            if want is not None:
                start_bl = end_of(want)
                manifest_bar(last, start_bl, want, si)
            elif n >= 1:
                cells = n * meter.k
                add_bar(last, start_bl, cells, si, None if cells == bar_cells else {
                    "type": "odd_bar", "cause": "segment_boundary", "cells": cells,
                    "cells_in_audio": round(_beats_between(last, start_bl, segs, edges) * meter.k, 2),
                    "detail": f"the downbeats are evenly spaced before and after this bar, which holds {n} beats: "
                              "suspected meter change"})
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
            # a run starts on its own downbeat, not where the last bar of the old tempo ends
            whole = int(round(raw_cells)) == bar_cells and not s.get("_run")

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
        nxt = segs[si + 1] if si + 1 < len(segs) else {}
        join = nxt["first_downbeat"] if nxt.get("_join") else None
        # re-phasing inside the segment
        seg_end = b
        rp, exc = [], []
        if auto_rephase and "_rp" in s:     # beside a range of the manifest: the ones found without it
            rp, exc = list(s["_rp"]), s["_exc"]
        elif auto_rephase and (not s.get("_run") or "_tail" in s):
            db, bl = downbeats, start_bl
            if s.get("_run"):               # only what goes on after the run; the bars of the run stand before it
                bl = s["_tail"]
                db = np.concatenate([bl - bar_len * np.arange(8, 0, -1), downbeats[downbeats >= bl - 0.3 * p]])
            rp = _rephase_points(db, bl, p, meter.bpb, bl - 8.5 * bar_len if s.get("_run") else max(a, start_bl),
                                 min(s["end"], duration), protect=protect, beats=beats)
            rp, exc = _drop_excursions(rp, meter.bpb, bar_len)
            if rp and join is not None:     # the downbeats of the next run are back on these barlines
                ahead = join - start_bl
                if round(ahead / p) % meter.bpb == 0 and start_bl + ahead - rp[-1][0] <= 16 * bar_len:
                    exc.append((rp.pop()[0], start_bl + ahead))
        for t_a, t_b in exc:
            events.append({"type": "downbeat_excursion", "start_sec": round(t_a, 2), "end_sec": round(t_b, 2),
                           "bar_start": round(t_a, 3),
                           "detail": "Beat This downbeats moved and came back to the same barlines within a few "
                                     "bars: kept the barlines (downbeat slip, or a short and a long bar that "
                                     "cancel out); check by ear"})
        t = start_bl
        while True:
            def end_of(c, t=t):
                if s.get("_run") and (nxt.get("_cont") or nxt.get("_join")):
                    return _count_beats(t, (c or bar_cells) / meter.k, segs, edges)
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
            # does this segment make the bar that starts at t? If not, the next one does, in its own tempo
            if nxt.get("_cont"):
                here = t < s["end"] - 1e-6
            elif join is not None:
                here = end_of(None) <= join + 0.5 * (nxt if s.get("_run") else s)["beat_sec"]
            else:
                here = t < seg_end - 1e-9 and (si == len(segs) - 1 and t < duration
                                               or t + bar_len <= s["end"] + 0.75 * bar_len)
            want = asked(t, p, end_of) if here else None
            if want is not None:
                manifest_bar(t, end_of(want), want, si)
                t = bars[-1].end
                rp = [x for x in rp if x[0] >= t - 0.5 * p]
            elif rp and t + bar_len > rp[0][0] + 0.5 * p:
                shift = int(rp.pop(0)[1])
                L = shift if shift >= 2 else shift + meter.bpb
                absorb = L > meter.bpb and bars and bars[-1].seg == si      # long bar: absorb the previous regular bar
                if join is not None and (bars[-1].start if absorb else t) + L * p > join + 0.5 * p:
                    rp = []                  # the next run stands on its own barlines: the odd bar comes at its edge
                    continue
                if absorb:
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
                add_bar(t, end_of(None), bar_cells, si)
                t = bars[-1].end
            else:
                break
    return bars, events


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


class _NoEffect(Exception):
    """Ranges given to splice in which no barline comes or goes. spans: {index in `named`: (start, end)}."""

    def __init__(self, spans: dict):
        super().__init__(str(spans))
        self.spans = spans


def _same_bars(a: list, b: list, k: int) -> bool:
    """Are these the same bars: as many, as long in cells, each barline less than a quarter of a beat from the other? At any
    factor a barline on another beat, or on a new one between two, is further away than that."""
    return len(a) == len(b) and all(x.cells == y.cells and abs(x.start - y.start) < 0.25 * k * (x.end - x.start) / x.cells
                                    for x, y in zip(a, b))


def splice(no: Grid, yes: Grid, named, downbeats, duration: float) -> Grid:
    """The fold-override grid `yes` inside the named ranges, the grid without overrides `no` everywhere else.

    named: [(t0, t1, factor)] with t0/t1 the edges of the named bars (automatic grid). Each range is snapped to the
    nearest barlines of `no`, S and E. Outside [S, E) every bar of `no` is kept as it is (same start, end, cells,
    meter), so automatic re-phasings and segment edges elsewhere never change. Inside, the bars of `yes` that lie in
    [S, E); a remainder at either edge becomes one bar of whole beats (reported as an odd bar when it is not a full
    bar) or widens the edge bar when it is under half a beat. A named bar at E keeps its length:
    when a named fraction (9/8) puts its end off the beats of E, the remainder is what is left of the beat. Raises _NoEffect
    when there are ranges that change no bar."""
    m, my = no.meter, yes.meter
    if named[0][0] <= -1e8 and named[0][1] >= 1e8:       # the whole song may get another meter and another tempo
        if (m.ts, no.tempo_bpm) == (my.ts, yes.tempo_bpm) and _same_bars(no.bars, yes.bars, m.k):
            raise _NoEffect({0: (-1e9, 1e9)})
        return yes
    if (m.ts, m.k, m.cell_ticks, m.bpb) != (my.ts, my.k, my.cell_ticks, my.bpb):
        raise GridManifestProblem(f"grid.tempo_fold를 적용하면 박자 판단이 {m.ts}에서 {my.ts} 박자로 바뀝니다.")
    nb = no.bars
    starts = np.array([b.start for b in nb])
    ends = np.array([b.end for b in nb])
    spans, idle = [], {}
    for a, b, f, j in sorted((*x, j) for j, x in enumerate(named)):
        i0 = int(np.argmin(np.abs(starts - a)))
        i1 = int(np.argmin(np.abs(ends - b)))
        if i1 >= i0:
            spans.append([i0, i1, f, j])
        else:
            idle[j] = (a, b)
    if len(spans) == 1 and spans[0][0] == 0 and spans[0][1] == len(nb) - 1:          # the range is the whole song
        if no.tempo_bpm == yes.tempo_bpm and _same_bars(nb, yes.bars, m.k):
            idle[spans[0][3]] = (nb[0].start, nb[-1].end)
        if idle:
            raise _NoEffect(idle)
        return yes
    full = m.bpb * m.k
    bars, events, changed = [], [], []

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
    for i0, i1, f, j in spans:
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
        cur = i1 + 1
        if not mid:                                              # nothing of `yes` fits
            idle[j] = (S, E)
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
                raise NoRoomError(len(bars) + len(mid), E, rest, fraction=2 * left < m.k)
            mid.append(new_bar(mid[-1].end, E, left, "end"))
        else:
            mid[-1].end = E
        if _same_bars(nb[i0:i1 + 1], mid, m.k):
            idle[j] = (S, E)
            continue
        bars += mid
        taken.update({was[id(x)]: round(x.start, 3) for x in mid if id(x) in was})
        events.append({"type": "manifest_tempo_fold", "factor": f, "start_sec": round(S, 3), "end_sec": round(E, 3),
                       "bar_start": round(S, 3),
                       "detail": f"manifest tempo_fold x{f:.3g} applied in this range"})
        changed.append((events[-1], len(bars) - len(mid) + 1, len(bars)))
    if idle:
        raise _NoEffect(idle)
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
        segs += [dict(s, start=round(x0, 4), end=round(x1, 4)) for x0, x1 in pieces if round(x1, 4) > round(x0, 4)]
    for s in yes.segments:
        for S, E in T:
            x0, x1 = max(s["start"], S), min(s["end"], E)
            if round(x1, 4) > round(x0, 4):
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
    for e, first, last in changed:                       # exactly the bars of the range: its rounded end may lie in the next one
        e["bar"], e["bar_end"] = first, last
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


def enough_digits(bpm: float, written: int, least: int = 1) -> str:
    """The measured tempo `bpm` with as many places, `least` or more, as it takes to see that it rounds to `written`:
    57.496 and not 57.5 beside a MIDI tempo of 57."""
    shown = [f"{bpm:.{d}f}" for d in range(least, 10)]
    return next((s for s in shown if abs(float(s) - written) < 0.5), shown[0])          # the first: halfway to the last place


def _midi_holds(quarter_bpm: float) -> bool:
    return MIDI_TEMPO_RANGE[0] <= int(round(quarter_bpm)) <= MIDI_TEMPO_RANGE[1]


def midi_tempo(quarter_bpm: float) -> int:
    """The integer tempo written to roles.mid: the grid's own quarter tempo, rounded. A tempo roles.mid cannot hold
    is refused (the beat level is then almost surely wrong)."""
    t = int(round(quarter_bpm))
    lo, hi = MIDI_TEMPO_RANGE
    if not _midi_holds(quarter_bpm):
        raise GridError(f"찾은 템포(4분음표 기준 {quarter_bpm:.0f} BPM)가 게임의 템포 범위({lo}–{hi} BPM) 밖입니다. "
                        "박을 두 배나 절반으로 셌을 수 있습니다. 곡의 템포를 매니페스트 grid.tempo_bpm(4분음표 BPM)으로 "
                        "알려 주세요.")
    return t


def _tempo_problem(given: float, quarter: float, meter: Meter, meter_given: bool) -> str:
    r = given / quarter
    lv = "x1, x2, x3, x1/2, x1/3"
    if meter_given:
        return (f"grid.tempo_bpm {given:g} BPM(4분음표 기준)이 grid.meter {meter.ts} 박자로 읽은 박(4분음표 {quarter:.1f})의 어느 "
                f"단위({lv})와도 맞지 않습니다. 템포는 4분음표 기준입니다(6/8이면 점4분음표 박의 1.5배).")
    hint = ""
    if abs(r / 1.5 - 1) < TEMPO_LEVEL_TOL or abs(r / 0.75 - 1) < TEMPO_LEVEL_TOL or abs(r / 3.0 - 1) < TEMPO_LEVEL_TOL:
        hint = " 박이 점4분음표인 겹박자(6/8, 12/8 등)로 보입니다."
    elif abs(r / (2 / 3) - 1) < TEMPO_LEVEL_TOL or abs(r / (4 / 3) - 1) < TEMPO_LEVEL_TOL:
        hint = " 박이 4분음표인 홑박자(2/4, 3/4, 4/4)로 보입니다."
    return (f"grid.tempo_bpm {given:g} BPM(4분음표 기준)이 찾은 박자 {meter.ts}(4분음표 {quarter:.1f})의 어느 박 단위({lv})와도 "
            f"맞지 않습니다.{hint}")


def _written(s, duration: float) -> tuple[float, float]:
    """Start and end of segment `s` as the report has them: rounded, and inside the recording."""
    return max(round(s["start"], 4), 0.0), min(round(s["end"], 4), round(duration, 3))


def _in_the_recording(segs, bars, main_i: int, duration: float) -> tuple[list, int]:
    """The segments (and the index of the main one) without those that lie wholly before or after the recording, such as
    what is left behind a manifest range that reaches the last bar. A bar of one of them goes to the nearest one left."""
    kept = [i for i, s in enumerate(segs) if round(s["end"], 4) > 0 and round(s["start"], 4) < round(duration, 3)]
    if len(kept) == len(segs) or main_i not in kept:
        return segs, main_i
    for x in bars:
        x.seg = min(range(len(kept)), key=lambda j: abs(kept[j] - x.seg))
    return [segs[i] for i in kept], kept.index(main_i)


def sanity(bars, segs, meter, duration: float, named=False) -> None:
    """Hard bounds: fail loudly instead of writing a grid that cannot be right. named: the bars hold meters from
    grid.meter_changes. The grid was sane before the last of them (corrected_grid), so the text says what to give there."""
    if not bars:
        raise GridError("마디를 하나도 만들지 못했습니다. 박이 분명한 음악인지 확인하세요.")
    for s in segs:
        q = 60.0 / s["beat_sec"] * meter.qfac
        if not 25.0 <= q <= 400.0 and min(s["end"], duration) - max(s["start"], 0.0) > 2.0:
            raise GridError(f"4분음표 기준 {q:.0f} BPM은 음악의 박으로 볼 수 없는 템포입니다. 박이 분명한 음악인지 확인하세요.")
    if any(a >= b for a, b in (_written(s, duration) for s in segs)):
        raise GridError("길이가 없는 템포 구간이 생겼습니다(내부 오류). --debug로 다시 실행해 알려 주세요.")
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
    # every moment of the recording lies in a bar
    if len(gaps) and float(gaps.max()) > 1e-6 or bars[0].start > 0 or bars[-1].end < duration - 1e-6:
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
