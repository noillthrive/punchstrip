"""When the singer reaches and leaves each lead note (the time side of ``lead_check``).

``leadcheck`` judges the pitch class near the middle of a note with 186 ms frames, so a note that is right in pitch but
late, early, held too long, slid into or attacked again where the singer holds one sound still agrees. This module
measures the edges on the same recording with short frames and raises **flags**: doubts for a listener, never corrections.

1. Pitch track (``track``): normalised difference function (McLeod / YIN family), window 23 ms or two periods of the
   lowest pitch, hop 128 samples (5.8 ms). The channels are correlated one by one and the sums added, so a voice in
   opposite phase between the channels does not cancel. Pitches are compared as classes (octave-free), as in
   ``leadcheck``.
2. The voice's own tuning (``fine_tuning``) and its constant offset (``constant_offset``): one number for the whole song,
   the shift under which the voice is on the written pitches the longest, then the median of the arrivals that remain. A
   part written early on purpose, or an alignment that is off by tens of ms, is removed before any note is called late or
   early. The constant holds when at least twice as many starts agree with it (within ``half``, see 4) as do not; slides
   are left out of that count. Otherwise (half the song 150 ms late, half exact) there is no constant: nothing is taken
   out, the raw numbers and the groups they form (``offset_groups``) are given, no note is called late or early, and
   another flag stays only when neither of the two largest groups' offsets explains it away.
3. Per note (``measure``), all in ms against the note's start and end moved by that constant:
   ``arrival_ms`` the voice reaches the pitch this long after the note starts (negative: before it), ``overhang_ms`` the
   note sounds on this long after the voice left the pitch, ``start_other_ms`` how long the voice is on another pitch at
   the start of the note, ``dip_db`` / ``timbre_db`` how much the voice dips / changes its sound at a repeated note.
   ``clipped`` (start, end, both): the recording begins or stops inside the note; an edge beyond it is not known.
4. Flags. ``cell`` = a 16th at the note's tempo, the finest step a lead is normally written in; ``half`` = half a cell, at
   least 60 ms: beyond it the neighbouring grid step would have been nearer, and below 60 ms the measurement and the
   alignment are no better than the difference.
   - ``late``: arrival > half, the voice silent or still on the note before it.
   - ``early``: arrival < -half.
   - ``start_pitch``: arrival > half and the voice is on a third pitch meanwhile (a slide, or a sung neighbour note).
   - ``overhang``: the voice moved to another pitch more than half before the note's end, or fell silent more than a
     whole cell before it (a fading end is less exact than a start, and only a whole cell can be cut off the note).
   - ``extra_attack``: same pitch class as the note before it, and the voice sounds through the attack without a dip of
     3 dB and without a change of its sound (a new vowel or a voiced consonant is a new syllable).
   A stay on the pitch 20 dB below the strongest one in the note is an echo or a residue, not the voice.
"""
from __future__ import annotations

from . import io
from .io import r

SR = 22050
HOP = 128
# in the order a reader sees them: a wrong time first; a slide into the note is often only the singer's manner
FLAGS = ("late", "early", "overhang", "extra_attack", "start_pitch")
FLAG_NAMES = {"late": "늦게 닿음", "early": "먼저 닿음", "start_pitch": "첫머리 다른 음", "overhang": "길게 남음",
              "extra_attack": "이어진 소리에 다시 침"}

MIN_HALF_SEC = 0.06         # no start is called late or early below this
ON_TOL = 0.6                # semitones around the written pitch that count as on it (vibrato, half a step to the neighbour)
CLARITY = 0.7               # normalised autocorrelation from which a frame has a pitch
SILENT_DB = 20.0            # this far below the voice's own level in the note it is over (a reverb tail is not the voice)
FLOOR_DB = 35.0             # below the loud voice (95th percentile): the residue of the separation, not the voice
MIN_RUN_SEC = 0.05          # shorter stays on a pitch are passing through it
GLITCH_SEC = 0.03           # holes in a run up to this long are tracking errors
WAVER_SEC = 0.08            # the voice may swing past ON_TOL (vibrato) this long, at most WAVER_ST away
WAVER_ST = 1.5
DIP_DB = 3.0                # a level dip from which a repeated note is sung again
TIMBRE_DB = 6.0             # change of the spectral shape from which a repeated note is a new syllable
OFFSET_SEARCH_SEC = 0.3
MIN_ARRIVALS = 5            # fewer measured starts than this: no constant is taken out (one late note would hide itself)
ONE_CONSTANT = 2 / 3        # share of the starts that must agree with the constant: twice as many as do not
GROUPS = 3                  # offsets named when there is no constant
LOOK_BACK_SEC = 2.0         # a repeated note looks this far back for the sound that is still going on
BANDS = 20
BAND_HZ = (150.0, 6000.0)


def track(path, t0: float, t1: float, lo: float, hi: float, chunk: float = 30.0) -> dict:
    """Pitch, clarity, level and band levels of the voice between t0 and t1 (seconds), pitches lo..hi (MIDI)."""
    import numpy as np

    from .leadcheck import load_stereo, midi_hz

    dur = io.probe(path)["duration_sec"]
    t0, t1 = max(0.0, t0), min(dur, t1)
    tmin = max(8, int(SR / midi_hz(hi)))
    tmax = int(np.ceil(SR / midi_hz(lo))) + 2
    win = max(512, 2 * tmax)
    size = win + tmax
    nfft = 1 << int(np.ceil(np.log2(size + win)))
    freqs = np.fft.rfftfreq(nfft, 1 / SR)
    edges = np.geomspace(*BAND_HZ, BANDS + 1)
    sel = [(int(np.searchsorted(freqs, a)), max(int(np.searchsorted(freqs, a)) + 1, int(np.searchsorted(freqs, b))))
           for a, b in zip(edges[:-1], edges[1:])]
    hann = np.hanning(win).astype(np.float32)
    ts, ps, cs, ls, bs = [], [], [], [], []
    first = int(np.ceil(t0 * SR / HOP))
    last = max(first + 1, int(np.floor(t1 * SR / HOP)))   # frame k is centred at k * HOP / SR
    per = int(chunk * SR / HOP)
    for k0 in range(first, last, per):
        k = np.arange(k0, min(last, k0 + per))
        a = (k[0] * HOP - size) / SR
        x, start = load_stereo(path, max(0.0, a), min(dur, (k[-1] * HOP + size) / SR), silence=True)
        x = np.pad(x, ((size, size), (0, 0)))
        at = np.round((k * HOP / SR - start) * SR).astype(int) + size - size // 2
        rows = np.clip(at, 0, len(x) - size)[:, None] + np.arange(size)[None, :]
        cross = np.zeros((k.size, tmax + 1), np.float32)
        energy, power = np.zeros_like(cross), np.zeros((k.size, freqs.size), np.float32)
        for c in range(x.shape[1]):
            f = x[rows, c]
            full = np.fft.rfft(f, nfft, axis=1)
            head = np.fft.rfft(f[:, :win], nfft, axis=1)
            cross += np.fft.irfft(np.conj(head) * full, nfft, axis=1)[:, :tmax + 1].astype(np.float32)
            sq = np.concatenate([np.zeros((k.size, 1)), np.cumsum(f.astype(np.float64) ** 2, axis=1)], axis=1)
            e = sq[:, win:win + tmax + 1] - sq[:, :tmax + 1]
            energy += (e[:, :1] + e).astype(np.float32)
            mid = f[:, (size - win) // 2:(size - win) // 2 + win] * hann
            power += np.abs(np.fft.rfft(mid, nfft, axis=1)).astype(np.float32) ** 2
        n = 2 * cross / (energy + 1e-9)
        body = n[:, tmin:tmax]
        peak = (body >= n[:, tmin - 1:tmax - 1]) & (body >= n[:, tmin + 1:tmax + 1])
        top = np.where(peak, body, -1.0)
        best = top.max(axis=1)
        lag = np.argmax(top >= 0.9 * best[:, None], axis=1) + tmin       # the shortest period nearly as good as the best
        q = np.arange(k.size)
        l_, m_, h_ = n[q, lag - 1], n[q, lag], n[q, lag + 1]
        den = l_ - 2 * m_ + h_
        off = np.where(np.abs(den) > 1e-9, 0.5 * (l_ - h_) / np.where(den == 0, 1, den), 0.0)
        ps.append(69 + 12 * np.log2(SR / (lag + np.clip(off, -0.5, 0.5)) / 440.0))
        cs.append(np.where(best > 0, m_, 0.0))
        bands = np.stack([power[:, i:j].sum(axis=1) for i, j in sel], axis=1)
        bs.append(10 * np.log10(bands + 1e-9))
        ls.append(10 * np.log10(bands.sum(axis=1) + 1e-9))
        ts.append(k * HOP / SR)
    level = np.concatenate(ls)
    return {"t": np.concatenate(ts), "midi": np.concatenate(ps), "clarity": np.concatenate(cs), "level_db": level,
            "bands_db": np.concatenate(bs), "ref_db": float(np.percentile(level, 95)), "step": HOP / SR,
            "half_window": win / 2 / SR, "end_sec": t1}


def _runs(mask):
    """[(first, end)] of the True stretches."""
    import numpy as np

    d = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.nonzero(d == 1)[0].tolist(), np.nonzero(d == -1)[0].tolist()))


class Voice:
    """The track with the questions the notes ask of it."""

    def __init__(self, tr: dict, tuning: float):
        import numpy as np
        from scipy.ndimage import median_filter

        self.tr, self.t, self.step = tr, tr["t"], tr["step"]
        self.level = tr["level_db"]
        self.voiced = (tr["clarity"] >= CLARITY) & (self.level >= tr["ref_db"] - FLOOR_DB)
        m = np.where(self.voiced, tr["midi"] - tuning, np.nan)
        # the median of 5 frames removes single octave / fifth slips without moving an edge
        self.midi = np.where(self.voiced, median_filter(np.nan_to_num(m, nan=-1e3), 5, mode="nearest"), np.nan)
        self.midi[self.midi < 0] = np.nan
        self.n = lambda sec: max(1, int(round(sec / self.step)))

    def at(self, sec: float) -> int:
        import numpy as np

        return int(np.searchsorted(self.t, sec))

    def dev(self, a: int, b: int, pitch: int):
        """Distance to the nearest octave of ``pitch`` in semitones (-6..6), nan without a pitch."""
        return (self.midi[a:b] - pitch + 6.0) % 12.0 - 6.0

    def on_runs(self, a: int, b: int, pitch: int) -> list[tuple[int, int]]:
        """Stays on the pitch between frames a and b: holes from tracking and vibrato closed, passages dropped."""
        import numpy as np

        d = self.dev(a, b, pitch)
        on = np.abs(np.nan_to_num(d, nan=99.0)) <= ON_TOL
        for i, j in _runs(~on):
            if i == 0 or j == on.size:
                continue
            near = np.nanmax(np.abs(d[i:j])) <= WAVER_ST if np.isfinite(d[i:j]).all() else False
            if j - i <= self.n(GLITCH_SEC) or (near and j - i <= self.n(WAVER_SEC)):
                on[i:j] = True
        return [(a + i, a + j) for i, j in _runs(on) if j - i >= self.n(MIN_RUN_SEC)]


def fine_tuning(v: Voice, spans: list[tuple[float, float]], pitches: list[int]) -> float:
    """Semitones the voice lies above the written pitches: the median over the notes of the median in each middle. The
    0.1-semitone fit of ``leadcheck`` follows the turning points of a wide vibrato; this one follows its centre."""
    import numpy as np

    out = []
    for (s, e), p in zip(spans, pitches):
        d = v.dev(v.at(s + 0.3 * (e - s)), v.at(s + 0.8 * (e - s)), p)
        d = d[np.abs(np.nan_to_num(d, nan=99.0)) <= WAVER_ST]
        if d.size >= 3:
            out.append(float(np.median(d)))
    return float(np.clip(np.median(out), -0.5, 0.5)) if out else 0.0


def constant_offset(v: Voice, spans: list[tuple[float, float]], pitches: list[int], tol: float = ON_TOL) -> float:
    """Seconds the voice is behind (+) the written notes over the whole song: the shift with the most time on pitch."""
    import numpy as np

    n = v.n(OFFSET_SEARCH_SEC)
    tot = np.zeros(2 * n + 1)
    for (s, e), p in zip(spans, pitches):
        a, b = v.at(s), v.at(e)
        if a - n < 0 or b + n > v.t.size or b <= a:
            continue
        on = np.abs(np.nan_to_num(v.dev(a - n, b + n, p), nan=99.0)) <= tol
        c = np.concatenate([[0], np.cumsum(on)])
        k = np.arange(2 * n + 1)
        tot += (c[k + b - a] - c[k]) / (b - a)
    if tot.max() <= 0:
        return 0.0
    best = np.nonzero(tot >= tot.max() - 1e-9)[0]
    return float((best[np.argmin(np.abs(best - n))] - n) * v.step)


def _smooth(x, n: int):
    import numpy as np

    return np.convolve(np.pad(x, (n // 2, n - 1 - n // 2), mode="edge"), np.ones(n) / n, mode="valid")


def repeated_note(v: Voice, start: float, cell: float, run: tuple[int, int]) -> tuple[float, float, float]:
    """How much the voice marks an attack within half a cell around ``start``, inside the one sound ``run`` (frames):
    (deepest dip in dB, its time, largest change of the spectral shape in dB). A dip counts against the louder sound
    within a cell on both sides. The two stretches whose shape is compared are 60 ms long, or as long as the sound allows
    on its shorter side: the silence beyond a short pair is not another syllable."""
    import numpy as np

    a, b = v.at(start - cell), v.at(start + cell)
    i0 = max(v.at(start - cell / 2), run[0])
    i1 = max(i0 + 1, min(v.at(start + cell / 2), run[1]))
    lev = _smooth(v.level[a:b], 3)
    before, after = np.maximum.accumulate(lev), np.maximum.accumulate(lev[::-1])[::-1]
    depth = np.minimum(before, after) - lev
    k = int(np.argmax(depth[i0 - a:i1 - a]))
    shape = np.maximum(v.tr["bands_db"], v.tr["ref_db"] - 50.0)
    shape = shape - shape.mean(axis=1, keepdims=True)
    longest, least, gap = v.n(0.06), v.n(0.02), v.n(0.015)
    edge = int(np.ceil(v.tr["half_window"] / v.step))               # frames there reach beyond the sound
    change = 0.0
    for j in range(i0, i1, 2):
        n = min(longest, j - gap - run[0] - edge, run[1] - edge - j - gap)
        if n >= least:
            d = shape[j - gap - n:j - gap].mean(axis=0) - shape[j + gap:j + gap + n].mean(axis=0)
            change = max(change, float(np.sqrt(np.mean(d ** 2))))
    return float(depth[i0 - a + k]), float(v.t[i0 + k]), change


def note_edges(v: Voice, s: float, e: float, cell: float, pitch: int, prev: tuple[int, float] | None) -> dict:
    """Measurements and flags of one note between s and e (constant offset applied). prev = (pitch, end in seconds) of
    the note before it in unbroken music, or None."""
    import numpy as np

    half = max(MIN_HALF_SEC, cell / 2)
    out = {"arrival_ms": None, "overhang_ms": None, "start_other_ms": None, "start_other_semitones": None,
           "start_other_note": None, "dip_db": None, "timbre_db": None, "flags": [], "numbers": {}, "severity": 0.0,
           "severity_by_flag": {}}
    a, b = v.at(s), v.at(e)
    if b - a < 3:                                                   # nothing of it, or next to nothing, was recorded
        return {**out, "unmeasured": "outside"}
    # the first or last note of a recording may reach beyond it: the edge that was recorded is still measured
    no_start, no_end = s < v.t[0] - v.step, e > v.tr["end_sec"] + v.step
    if no_start or no_end:
        out["clipped"] = "both" if no_start and no_end else "start" if no_start else "end"
    ms = lambda x: int(round(1000 * x))  # noqa: E731
    need = min(v.n(MIN_RUN_SEC), (b - a) // 2)
    same = prev is not None and (prev[0] - pitch) % 12 == 0
    back = s - 2 * cell if not same else min(s - 2 * cell, max(prev[1] - 2 * MIN_RUN_SEC, s - LOOK_BACK_SEC))
    lo, hi = max(0, v.at(back)), min(v.t.size, v.at(e + cell))
    runs = [(i, j) for i, j in v.on_runs(lo, hi, pitch) if min(j, b) - max(i, a) >= need]
    if not runs:
        return {**out, "unmeasured": "voice_not_on_pitch"}
    # the voice is the strongest stay in the note; one far below it is an echo or a residue on the same pitch
    level = [float(np.percentile(v.level[max(i, a):min(j, b)], 90)) for i, j in runs]
    own = max(level)
    runs = [x for x, z in zip(runs, level) if z >= own - SILENT_DB]
    found = []                                                      # (flag, number, limit)
    # ---- the start
    arrival = None
    first = runs[0][0]
    if same:
        # one sound from the note before through this attack
        around = [(i, j) for i, j in runs if v.t[i] <= min(s - half, prev[1]) and j >= min(b, v.at(s + half))]
        if around:
            dip, at, change = repeated_note(v, s, cell, around[0])
            out["dip_db"], out["timbre_db"] = r(dip, 1), r(change, 1)
            if dip >= DIP_DB:
                arrival = at - s
            elif change < TIMBRE_DB:
                found.append(("extra_attack", r(dip, 1), DIP_DB))
        else:
            starts = [i for i, _ in runs if i > lo]
            if starts:
                first = min(starts, key=lambda i: abs(v.t[i] - s))
                arrival = v.t[first] - s
    else:
        arrival = v.t[first] - s
    if no_start:
        arrival, found = None, []
    if arrival is not None:
        out["arrival_ms"] = ms(arrival)
        if arrival > half:
            d = v.dev(a, first, pitch)
            other = np.isfinite(d) & (np.abs(np.nan_to_num(d)) > ON_TOL)
            stay = np.zeros_like(other) if prev is None or same else \
                np.abs(np.nan_to_num(v.dev(a, first, prev[0]), nan=99.0)) <= ON_TOL
            third = other & ~stay
            out["start_other_ms"] = ms(other.sum() * v.step)
            if other.sum() * v.step > half and 2 * third.sum() > other.sum():
                st = float(np.median(d[third]))
                heard = pitch + int(round(st))
                out["start_other_semitones"] = r(st, 1)
                out["start_other_note"] = io.PITCH_NAMES[heard % 12] + str(heard // 12 - 1)
                found.append(("start_pitch", ms(other.sum() * v.step), ms(half)))
            else:
                found.append(("late", ms(arrival), ms(half)))
        elif arrival < -half:
            found.append(("early", ms(arrival), ms(half)))
    # ---- the end
    i, j = runs[-1]
    loud = np.nonzero(v.level[i:j] >= own - SILENT_DB)[0]
    left = v.t[min(i + int(loud[-1]) + 1, v.t.size - 1)]
    if no_end:
        # what the voice did after the recording stopped is unknown
        e = v.tr["end_sec"] if left < v.tr["end_sec"] - 2 * v.step else left
        out["overhang_ms"] = ms(e - left) or None
    else:
        out["overhang_ms"] = ms(e - left)
    if e - left > half:
        k = v.at(left)
        d = v.dev(k, b, pitch)
        away = np.isfinite(d) & (np.abs(np.nan_to_num(d)) > ON_TOL) & (v.level[k:b] >= own - SILENT_DB)
        n = v.n(MIN_RUN_SEC)
        moved = [p for p, q in _runs(away) if q - p >= n and np.ptp(v.midi[k + p:k + p + n]) <= 2 * ON_TOL]
        gone = e - v.t[k + moved[0]] if moved else 0.0
        if gone > half:
            found.append(("overhang", ms(e - left), ms(half)))
        elif e - left > cell:
            found.append(("overhang", ms(e - left), ms(cell)))
    out["flags"] = [f for f, _, _ in found]
    # times: how many times the limit; a repeated note: 1 at the limit, 2 without any dip
    out["severity_by_flag"] = {f: r(2.0 - x / lim if f == "extra_attack" else abs(x) / lim, 2) for f, x, lim in found}
    out["severity"] = max(out["severity_by_flag"].values(), default=0.0)
    out["numbers"] = {f: x for f, x, _ in found}
    return out


def offset_groups(raw, half) -> list[dict]:
    """The offsets most starts share, largest group first: [{offset_ms, notes: [index into raw]}]. raw = arrivals in ms
    against the time map as given, half = each note's limit in ms."""
    import numpy as np

    left, out = np.arange(raw.size), []
    while left.size and len(out) < GROUPS:
        near = np.abs(raw[left][:, None] - raw[left][None, :]) <= half[left][:, None]
        got = near[int(np.argmax(near.sum(axis=1)))]
        out.append({"offset_ms": int(round(float(np.median(raw[left[got]])))), "notes": left[got].tolist()})
        left = left[~got]
    return out


def measure(path, notes: list[dict], tmap, shift: int) -> tuple[list[dict], dict]:
    """Timing row per note (same order) and the song's facts. notes: tick, len, pitch; shift = octave relation."""
    import numpy as np

    spans = [tmap.span(n["tick"], n["len"]) for n in notes]
    cells = np.array([24.0 * (b - a) for a, b in (tmap.span(n["tick"], 1) for n in notes)])
    cells = np.where(cells > 0, cells, np.median(cells[cells > 0]) if (cells > 0).any() else 0.125)
    low, high = min(n["pitch"] for n in notes) + shift, max(n["pitch"] for n in notes) + shift
    tr = track(path, min(s for s, _ in spans) - 1.0, max(e for _, e in spans) + 1.0, low - 8, high + 8)
    pitches = [n["pitch"] for n in notes]
    v = Voice(tr, 0.0)
    near = constant_offset(v, spans, pitches, tol=1.0)
    tuning = fine_tuning(v, [(s + near, e + near) for s, e in spans], pitches)
    v = Voice(tr, tuning)
    before = []                                                     # the note before, unless a cut lies between
    for i, n in enumerate(notes):
        k = next((j for j in range(i - 1, -1, -1) if notes[j]["tick"] < n["tick"]), None)
        before.append((notes[k]["pitch"], spans[k][1]) if k is not None and tmap.part(notes[k]["tick"]) == tmap.part(n["tick"])
                      else None)

    def rows(d: float) -> list[dict]:
        return [note_edges(v, s + d, e + d, float(c), n["pitch"], None if p is None else (p[0], p[1] + d))
                for (s, e), c, n, p in zip(spans, cells, notes, before)]

    coarse = constant_offset(v, spans, pitches)
    arr = np.array([x["arrival_ms"] for x in rows(coarse) if x["arrival_ms"] is not None], float)
    few = arr.size < MIN_ARRIVALS
    offset = 0.0 if few else coarse + float(np.median(arr)) / 1000
    out = rows(offset)
    # does the song have one constant? A slide says nothing about it.
    at = [i for i, x in enumerate(out) if x["arrival_ms"] is not None and "start_pitch" not in x["flags"]]
    half = 1000 * np.maximum(MIN_HALF_SEC, cells[at] / 2)
    arr = np.array([out[i]["arrival_ms"] for i in at], float)
    share = float(np.mean(np.abs(arr) <= half)) if at else 0.0
    groups = []
    if not few and at and share < ONE_CONSTANT:
        groups = offset_groups(arr + 1000 * offset, half)
        others = [rows(g["offset_ms"] / 1000) for g in groups[:2]]
        out = rows(0.0)
        for i, x in enumerate(out):
            keep = [f for f in x["flags"] if f not in ("late", "early")
                    and all(f in o[i]["flags"] or "unmeasured" in o[i] for o in others)]
            x.update(flags=keep, **{k: {f: x[k][f] for f in keep} for k in ("numbers", "severity_by_flag")})
            x["severity"] = max(x["severity_by_flag"].values(), default=0.0)
        groups = [{"offset_ms": g["offset_ms"], "notes": [at[k] + 1 for k in g["notes"]]} for g in groups]
    arr = np.array([x["arrival_ms"] for x in out if x["arrival_ms"] is not None], float)
    info = {"constant_offset_ms": None if groups else int(round(1000 * offset)),
            "offset_from_notes": 0 if few else int(arr.size),
            "constant_share_pct": None if few else int(round(100 * share)), "offset_groups": groups,
            "at_search_edge": bool(abs(coarse) >= OFFSET_SEARCH_SEC - 2 * v.step),
            "arrival_quartiles_ms": [int(round(x)) for x in np.percentile(arr, [25, 50, 75])] if arr.size else None,
            "tuning_cents": int(round(100 * tuning)), "cell_ms": int(round(1000 * float(np.median(cells)))),
            "limit_ms": {"start": int(round(1000 * max(MIN_HALF_SEC, float(np.median(cells)) / 2))),
                         "end_to_other_pitch": int(round(1000 * max(MIN_HALF_SEC, float(np.median(cells)) / 2))),
                         "end_to_silence": int(round(1000 * float(np.median(cells))))},
            "limit_repeat": {"dip_db": DIP_DB, "timbre_db": TIMBRE_DB},
            "meaning": "constant_offset_ms: the voice is this far behind the written notes over the whole song (+ = later); "
                       "it is taken out before arrival_ms and overhang_ms are measured. null: the starts share no constant "
                       "(constant_share_pct under 67), the numbers are raw against the time map and offset_groups lists "
                       "the offsets found with the index of their notes"}
    return out, info
