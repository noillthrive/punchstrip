"""Drums: mabi-ear stem_drum_hits -> bar grid, with per-class confidence and "check" labels.

Measured (audio-only benchmark): onsets are found (recall 0.94-1.00 for kick/snare), but class labels suffer from
bleed: distorted guitars in the drum stem read as snares, dense mixes over-fire hats. Labels here are truth-free:
- DRUMS_BLEED   the drum stem has a high harmonic share in this section (pitched bleed): snare and hat labels "check"
- SNARE_DENSE   more snares than a backbeat can hold (> 1 per beat)
- HAT_DENSE     more hats than 16ths can hold (> 4 per beat)
- LOW_CONF      the class's mean confidence in the section is below 0.5
Ghost notes (quiet snare strokes as stem_drum_hits labels them) are kept out of the drums track by default: on
the songs measured, writing them on the snare key costs up to 0.15 of snare F and gains at most 0.02.
`--drums-ghosts` writes them (key 38, velocity 35). Low-confidence hits get a lower velocity.
Side-stick hits passing the filter are written on their own GM key (37).
`normalise_patterns` (separate option, writes its own track) replaces each bar by the song's most common bar pattern
it is close to.

Snare and side-stick filter (`filter_hits`, before `build`; 0.8.0). On the songs measured, the stem's low-confidence
snares that sit on a kick are mostly the kick's click, and the side-stick label is usually false; but real sticks
exist, also outside the groove slots.
Truth-free, per song:
- snare "prior" (default):
  1. a low-confidence snare (< 0.5) within 30 ms of a kick is dropped (kick click in the snare band);
  2. per block of 8 bars, the snare slots are LEARNED from the snares left after step 1: slots that hold >= 20 % of
     the block's snares and appear in >= half the bars that have a snare; the block has a backbeat only when those
     slots hold >= 60 % of its snares and >= half of its bars have a snare. Evidence is counted in distinct bars, and
     a slot and a block both need at least 2 bars: a roll in one bar or one stray hit is never a slot. A short last
     block (the song's tail) learns from its own bars like any other, so a 1-bar tail is left as it is. It does
     not borrow the slots of the block before it (TAIL_MERGE, off): that would drop an ending that leaves the groove
     (a final hit on 1, a closing fill) on no evidence of its own.
     Any slot can be learned (2 and 4, 3 in a half-time feel, 4 in 6/8), so nothing about pop is assumed; a block
     without such evidence is left as it is;
  3. in a block with a backbeat, a snare off the learned slots is dropped (one snare on the backbeat, the
     arranger's rule, earned from the block's own hits).
  The pickup (everything before the first barline the recording holds) stands outside steps 2 and 3: it is the end of
  a bar whose start was not recorded, usually a fill, so it teaches no slot and is not measured against the slots of
  the bars after it. Step 1 applies to it.
  On most of the songs measured this raises snare F by 0.07 to 0.22; the cost is the off-slot snares of a fill. Where no
  block earns a backbeat it changes next to nothing. Kick and hat are not touched. "all" writes every snare heard.
- side stick "confident" (default): written as part of a groove: on a block's learned snare slot (a cross-stick
  that replaces the snare), or, in a block without a snare backbeat, on a slot that the block's side sticks learn by
  the same rule and that is on a beat other than the first. Also allow a loud, recurring stick sound across bars
  (see _repeated_sticks), even in a fill or on offbeats. Never double a written snare within 30 ms. The snare
  backbeat is learned for this test whatever the snare switch says (steps 1-2). "all" writes every side-stick hit,
  "none" writes none.
Hi-hats are not filtered: neither level, jump nor slot regularity tells a false hat from a true one on every song.
"""
from __future__ import annotations

import warnings
from collections import Counter, defaultdict

import numpy as np

from .detectors import CAP_CLASSES, hit_velocity, sign
from .grid import Grid
from .notes import Note, place

SNARE_LOW_CONF = 0.5        # below: the stem's "low" snare label (noise burst without body)
KICK_NEAR_SEC = 0.030       # a hit this close to a kick sits on the kick's click
BLOCK_BARS = 8              # bars per block for the learned slots
SLOT_SHARE = 0.2            # a learned slot holds >= this share of the block's hits ...
SLOT_BARS = 0.5             # ... and appears in >= this share of the bars that have one
BACKBEAT_SHARE = 0.6        # the learned slots hold >= this share of the block's hits
BLOCK_BARS_WITH = 0.5       # and >= this share of the block's bars have one
MIN_BARS = 2                # a slot, and a block's evidence, needs hits in at least this many distinct bars
TAIL_MERGE = False          # True: a short last block joins the block before it (see block_of; off)
TAIL_MIN_BARS = BLOCK_BARS // 2
SNARE_MODES = ("prior", "all")
SIDE_STICK_MODES = ("confident", "all", "none")


def _near(arr: np.ndarray, t: float, w: float = KICK_NEAR_SEC) -> bool:
    return bool(len(arr)) and float(np.min(np.abs(arr - t))) <= w


def _slot(grid: Grid, sec: float) -> tuple[int, int, int]:
    """(bar index, cell in the bar, cells in the bar) of the nearest grid cell."""
    i, c = grid.snap(sec)
    return i, c, grid.bars[i].cells


def block_of(i: int, n_bars: int, nb: int = BLOCK_BARS, tail: bool = TAIL_MERGE) -> int:
    """Block of grid bar i: bar // nb. With `tail` (TAIL_MERGE, off) a last block shorter than TAIL_MIN_BARS would join
    the block before it and be filtered by that block's slots. Off: a short tail learns from its own bars only (two
    repeating bars are enough), so a 1-bar tail is left as it is, like any block without evidence (module text)."""
    b = i // nb
    last = (n_bars - 1) // nb
    if tail and b == last and b > 0 and n_bars - last * nb < TAIL_MIN_BARS:
        return b - 1
    return b


def first_full_bar(grid: Grid) -> int:
    """Index of the first bar whose barline the recording holds (to within half a cell). The bars before it, the first
    bar of most songs, begin before the recording does: what sounds in them is the pickup."""
    return next((i for i, b in enumerate(grid.bars) if b.start >= -0.5 * (b.end - b.start) / b.cells), 0)


def learned_slots(grid: Grid, hits, nb: int = BLOCK_BARS) -> dict[int, set[int]]:
    """hits: [sec, ...] of one class -> {block: learned cells} for the blocks whose hits form a repeating pattern
    (see the module text). Blocks are counted in grid bars from the first bar (`block_of`). Evidence is counted in
    distinct bars, never in hits: a cell is learned only when it repeats in at least MIN_BARS bars, so one busy bar
    (a fill, a roll) or one stray hit in a short tail never becomes a slot. Hits of the pickup are no evidence."""
    n_all, full = len(grid.bars), first_full_bar(grid)
    by: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for h in hits:
        i, c, _ = _slot(grid, float(h[0]))
        if i >= full:
            by[block_of(i, n_all, nb)].append((i, c))
    size = Counter(block_of(i, n_all, nb) for i in range(n_all))
    out = {}
    for blk, xs in by.items():
        bars_with = len({i for i, _ in xs})
        cnt = Counter(c for _, c in xs)                      # hits per cell (the share of the block's hits)
        bars_of = Counter(c for _, c in set(xs))             # distinct bars per cell (the repeat evidence)
        sl = {c for c, n in cnt.items()
              if n >= SLOT_SHARE * len(xs) and bars_of[c] >= max(MIN_BARS, SLOT_BARS * bars_with)}
        if (sl and sum(cnt[c] for c in sl) >= BACKBEAT_SHARE * len(xs)
                and bars_with >= max(MIN_BARS, BLOCK_BARS_WITH * size[blk])):
            out[blk] = sl
    return out


def _repeated_sticks(grid: Grid, stem, snares, sides) -> set[float]:
    """Find off-pattern sticks by their sound in the drum stem. Kick clicks and leaking hats repeat too.
    Compare snare-level attacks with little bass, some lower mids and a bright but not dominant high band.
    Use raw snare levels so the snare switch cannot change the reference."""
    if stem is None or len(snares) < 8 or len(sides) < 4:
        return set()
    import soundfile as sf

    try:
        with sf.SoundFile(stem) as audio:
            sr = audio.samplerate
            n = round(0.040 * sr)
            window = np.hanning(n)
            edges = np.searchsorted(np.fft.rfftfreq(n, 1 / sr), [35, 150, 400, 1500, 5000, 10000])

            def bands(t):
                # Hit times are noise peaks. Start 10 ms before each peak and read just the attack.
                audio.seek(min(len(audio), max(0, round((t - 0.010) * sr))))
                y = audio.read(n, always_2d=True, fill_value=0).mean(axis=1)
                power = np.abs(np.fft.rfft(y * window) / n) ** 2
                levels = 10 * np.log10([max(1e-14, power[a:b].sum()) for a, b in zip(edges, edges[1:])])
                return levels, np.mean(y * y)

            ref = np.percentile([bands(h[0])[0][3] for h in snares], 90)
            candidates = []
            for t, *_ in sides:
                levels, mean_square = bands(t)
                # Match mabi-ear's -60 dBFS RMS silence floor on the unwindowed attack.
                if mean_square < 1e-6:
                    continue
                low, _, mid, noise, high = levels
                if noise >= ref - 6 and low <= noise - 12 and mid >= noise - 12 and noise - 6 <= high <= noise:
                    candidates.append((t, grid.snap(t)[0], (noise, mid - noise, high - noise)))
    except (OSError, sf.LibsndfileError):
        warnings.warn("드럼 스템을 읽을 수 없어 사이드 스틱 소리 검사를 건너뛰고 그루브만 적용합니다.",
                      RuntimeWarning, stacklevel=2)
        return set()

    # Within 3 dB RMS across level and both band ratios, in four distinct bars including this one.
    # Compare one row at a time to keep memory linear even on long recordings.
    if len(candidates) < 4:
        return set()
    times, bars, features = zip(*candidates)
    bars, features = np.asarray(bars), np.asarray(features)
    return {t for t, f in zip(times, features)
            if len(set(bars[np.mean((features - f) ** 2, axis=1) <= 3 ** 2])) >= 4}


def filter_hits(grid: Grid, hits, snare: str = "prior", side_stick: str = "confident",
                nb: int = BLOCK_BARS, *, drum_stem=None) -> tuple[list, dict]:
    """The snare and side-stick filter (module text). hits: [[sec, cls, conf], ...] as stem_drum_hits gives them.
    Returns (kept hits, info for the report). Other classes pass unchanged."""
    if snare not in SNARE_MODES or side_stick not in SIDE_STICK_MODES:
        raise ValueError(f"drum filter: snare {snare!r}, side_stick {side_stick!r}")
    conf = lambda h: 0.5 if h[2] is None else float(h[2])          # noqa: E731
    kicks = np.array(sorted(float(h[0]) for h in hits if h[1] == "kick"))
    n_all, full = len(grid.bars), first_full_bar(grid)
    dropped = Counter()
    raw_snares = [h for h in hits if h[1] == "snare"]
    snares = raw_snares
    sides = [h for h in hits if h[1] == "side_stick"]
    backbeat: dict[int, set[int]] = {}
    if snare == "prior" or side_stick == "confident":
        # the backbeat is learned the same way whatever the snare switch says: the side-stick test needs it too
        clean = []
        for h in snares:
            if conf(h) < SNARE_LOW_CONF and _near(kicks, float(h[0])):
                if snare == "prior":
                    dropped["snare_on_kick_low_conf"] += 1
            else:
                clean.append(h)
        backbeat = learned_slots(grid, clean, nb)
        if snare == "prior":
            snares = []
            for h in clean:
                i, c, _ = _slot(grid, float(h[0]))
                blk = block_of(i, n_all, nb)
                if i >= full and blk in backbeat and c not in backbeat[blk]:
                    dropped["snare_off_learned_backbeat"] += 1
                else:
                    snares.append(h)
    if side_stick == "none":
        dropped["side_stick_not_written"] += len(sides)
        sides = []
    elif side_stick == "confident":
        sn_t = np.array(sorted(float(h[0]) for h in snares))      # the snares that will be written
        groove = learned_slots(grid, sides, nb)
        distinct = [h for h in sides if not _near(sn_t, float(h[0]))]
        repeated = _repeated_sticks(grid, drum_stem, raw_snares, distinct)
        keep = []
        for h in distinct:
            i, c, _ = _slot(grid, float(h[0]))
            blk = block_of(i, n_all, nb)
            on_beat = grid.meter.k > 0 and c % grid.meter.k == 0 and c != 0     # a beat, not the downbeat
            if blk in backbeat:
                ok = c in backbeat[blk]
            else:
                ok = blk in groove and c in groove[blk] and on_beat
            if ok or h[0] in repeated:
                keep.append(h)
        if len(sides) > len(keep):
            dropped["side_stick_not_confident"] = len(sides) - len(keep)
        sides = keep
    snare_ids, side_ids = {id(h) for h in snares}, {id(h) for h in sides}
    out = [h for h in hits if (h[1] != "snare" or id(h) in snare_ids) and (h[1] != "side_stick" or id(h) in side_ids)]
    suggestions = []
    for cls, label, flag, kept in (("snare", "스네어", "--drums-snare", snares),
                                   ("side_stick", "사이드 스틱", "--drums-side-stick", sides)):
        if cls == "side_stick" and side_stick == "none":
            continue  # the user explicitly asked to omit this class
        total = sum(h[1] == cls for h in hits)
        removed = total - len(kept)
        if sign(removed, total):
            suggestions.append(f"필터가 {label} {total}타 중 {removed}타를 뺐으니, 모두 살려 들으려면 {flag} all로 다시 돌려 보세요.")
    info = {"snare": snare, "side_stick": side_stick, "dropped": dict(sorted(dropped.items())),
            "suggestions_ko": suggestions,
            "backbeat_blocks": len(backbeat), "blocks": len({block_of(i, n_all, nb) for i in range(n_all)}),
            "block_bars": nb}
    return out, info

GM = {"kick": 36, "snare": 38, "ghost": 38, "side_stick": 37, "closed_hat": 42, "open_hat": 46, "crash": 49,
      "ride": 51, "low_tom": 45, "mid_tom": 47, "high_tom": 50}
CLASS_OF = {"kick": "kick", "snare": "snare", "ghost": "snare", "side_stick": "snare", "closed_hat": "hat",
            "open_hat": "hat", "ride": "hat", "crash": "cymbal", "low_tom": "tom", "mid_tom": "tom", "high_tom": "tom"}
BLEED_HARM = 0.45


def build(grid: Grid, hits, ghosts: bool = False) -> list[Note]:
    """hits: [[sec, cls, conf]] or [[sec, cls, conf, velocity]] (a detector that measured the hit's strength, e.g. a
    promoted crash, gives its velocity; otherwise it follows the confidence)."""
    out, measured = [], set()
    for sec, cls, conf, *given in hits:
        if cls not in GM or (cls == "ghost" and not ghosts):
            continue
        c = 0.5 if conf is None else float(conf)
        vel = hit_velocity(conf) if cls != "ghost" else 35
        if given and given[0] is not None:
            vel = int(np.clip(int(given[0]), 1, 127))
        n = place(grid, sec, sec + 0.05, GM[cls], vel=vel, conf=c, tags=[cls], min_cells=0.5)
        n.end = n.tick + grid.bars[grid.bar_at(n.sec + 1e-6)].cell_ticks // 2
        if given and given[0] is not None:
            measured.add(id(n))
        out.append(n)
    # one hit per (tick, pitch): the most confident one; when a measured velocity is involved (a promoted crash on
    # the tick of a crash the default already found), the louder of the two, so a detector never quietens a hit
    seen, res = {}, []
    for n in sorted(out, key=lambda n: (n.tick, -(n.conf or 0))):
        k = (n.tick, n.pitch)
        if k not in seen:
            seen[k] = n
            res.append(n)
        elif id(n) in measured or id(seen[k]) in measured:
            seen[k].vel = max(seen[k].vel, n.vel)
    return res


def not_written(hits, notes: list[Note], ghosts: bool = False) -> dict[str, int]:
    """How many of `hits` got no note of their own in `notes` (= build(grid, hits, ghosts)), by reason: "no_drum_key" (a
    class `build` has no key for), "ghost" (kept out unless asked for), "same_tick" (a surer hit has that tick and
    key). Together with the filter's and the detectors' counts it accounts for every hit heard."""
    out = {"no_drum_key": sum(h[1] not in GM for h in hits),
           "ghost": 0 if ghosts else sum(h[1] == "ghost" for h in hits)}
    out["same_tick"] = len(hits) - sum(out.values()) - len(notes)
    return {k: v for k, v in out.items() if v}


def written_hits(grid: Grid, hits, snare: str = "prior", ghosts: bool = False) -> list:
    """The kicks and snares among `hits` that end up in the drums track, [[sec, cls, conf], ...]: those the snare filter
    keeps and `build` does not give up for a surer hit on the same tick and key. The detectors change neither class, so
    this can be asked before they run: it is the velocity cap of a moved crash (detectors.apply_drums, cap_hits)."""
    kept, _ = filter_hits(grid, [h for h in hits if h[1] != "side_stick"], snare=snare, side_stick="none")
    return [[n.raw_sec, n.tags[0], n.conf] for n in build(grid, kept, ghosts=ghosts) if n.tags[0] in CAP_CLASSES]


def section_labels(grid: Grid, hits, feats: dict | None, bars: tuple[int, int], heard=None) -> dict:
    """Labels for one section (bar numbers inclusive), by detected onset. hits: what the detectors and the snare filter
    left; `kept_hits`, `conf` and the codes describe these. heard: the hits as mabi-ear gave them, before both;
    `raw_hits` counts these (without `heard` nothing was taken out: the same hits). Ghosts and side sticks count as
    snare, a ride as hat. The notes written are counted elsewhere (report.written_notes)."""
    t0, t1 = grid.bar_span(*bars)
    nb = bars[1] - bars[0] + 1
    beats = nb * grid.meter.bpb

    def by_class(rows):
        by = {"kick": [], "snare": [], "hat": []}
        for sec, cls, conf, *_ in rows:
            k = CLASS_OF.get(cls)
            if k in by and t0 <= sec < t1:
                by[k].append(0.5 if conf is None else float(conf))
        return by
    by = by_class(hits)
    lab = {"raw_hits": {k: len(v) for k, v in by_class(hits if heard is None else heard).items()},
           "kept_hits": {k: len(v) for k, v in by.items()},
           "conf": {k: (round(float(np.mean(v)), 2) if v else None) for k, v in by.items()}, "codes": []}
    harm = None
    if feats:
        hop = feats["hop_s"]
        a, b = int(max(0, t0) / hop), int(max(0, t1) / hop)
        h = np.asarray(feats["drum_harm"][a:b])
        lv = np.asarray(feats["drum_db"][a:b])
        if len(h) and len(lv):
            act = lv > np.percentile(np.asarray(feats["drum_db"]), 90) - 25
            if act.sum() >= 5:
                harm = round(float(np.median(h[act])), 3)
    lab["drum_harmonic_share"] = harm
    if harm is not None and harm >= BLEED_HARM and sum(lab["kept_hits"].values()) > 0:
        lab["codes"].append("DRUMS_BLEED")
    # the bridge grid cell is a 16th; compound songs: a beat holds 6 cells
    if len(by["snare"]) > 1.0 * beats:
        lab["codes"].append("SNARE_DENSE")
    if len(by["hat"]) > grid.meter.k * beats:
        lab["codes"].append("HAT_DENSE")
    for k in ("kick", "snare", "hat"):
        if by[k] and np.mean(by[k]) < 0.5:
            lab["codes"].append(f"{k.upper()}_LOW_CONF")
    # every class a code names is a class to check (the report's "classes to check"), the LOW_CONF codes included: a
    # section with only low-confidence kicks has KICK_LOW_CONF, so its kick is one
    lab["check"] = sorted(({"snare", "hat"} if "DRUMS_BLEED" in lab["codes"] else set())
                          | ({"snare"} if "SNARE_DENSE" in lab["codes"] else set())
                          | ({"hat"} if "HAT_DENSE" in lab["codes"] else set())
                          | {k for k in ("kick", "snare", "hat") if f"{k.upper()}_LOW_CONF" in lab["codes"]})
    return lab


def normalise_patterns(grid: Grid, notes: list[Note], min_count: int = 3, min_jaccard: float = 0.6) -> tuple[list[Note], dict]:
    """Optional: replace each bar's kick/snare/hat pattern by the most common bar pattern (same bar length) it is
    close to (Jaccard >= min_jaccard). Other hits (cymbals, toms) stay, and so does the pickup: a whole bar's pattern
    would put hits before the recording begins."""
    core = {36, 38, 42, 46}
    full = first_full_bar(grid)
    pat: dict[int, frozenset] = {}
    for n in notes:
        if n.pitch in core and n.bar > full:
            b = grid.bars[n.bar - 1]
            pat.setdefault(n.bar, set()).add((n.pitch, (n.tick - b.tick) // b.cell_ticks))
    pat = {k: frozenset(v) for k, v in pat.items()}
    common = [p for p, c in Counter(pat.values()).most_common(8) if c >= min_count]
    if not common:
        return notes, {"patterns": 0, "bars_changed": 0}
    out = [n for n in notes if n.pitch not in core or n.bar <= full]
    changed = 0
    for b in grid.bars:
        p = pat.get(b.n)
        if not p:
            continue
        best, bj = None, 0.0
        for c in common:
            j = len(p & c) / len(p | c)
            if j > bj:
                best, bj = c, j
        use = best if (best is not None and bj >= min_jaccard) else p
        changed += use != p
        for pitch, cell in sorted(use):
            if cell >= b.cells:
                continue
            t = b.start + cell * (b.end - b.start) / b.cells
            n = place(grid, t, t + 0.05, pitch, vel=90, tags=["normalised"])
            n.end = n.tick + b.cell_ticks // 2
            out.append(n)
    return sorted(out, key=lambda n: (n.tick, n.pitch)), {"patterns": len(common), "bars_changed": changed}
