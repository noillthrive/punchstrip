"""Bass: mabi-ear's pYIN bass notes (taken before its same-pitch merge) -> bar grid, with the repeated-note split.

mabi-ear's `stem_bass_notes` joins same-pitch notes that touch. That is right for a held note that pYIN broke up, and
wrong for an eighth-note bass line on one pitch, where the merge loses a large part of the notes.
Rule here (split_repeats): two touching same-pitch notes stay two notes when the passage around them is re-struck
(most touching same-pitch pairs there show a level rise at the later note), or when the odd partials of the lower octave
come or go there, on the grid (an octave leap that the tracker read as one pitch); otherwise they are one held note, exactly
as mabi-ear merges them. On the songs it was measured on, the rule is never worse than merging everything and far better
where the bass repeats one pitch in eighths. It does not always decide right, so the report asks about long
runs of one bass pitch, and the manifest's bass.repeats sets split / merge / none per bar range.

Flags (per note and per bar, for the report):
- LOW_NOTE: written pitch <= B1 (MIDI 35): pYIN is unreliable this low (octave errors, 5-string low B).
- OCTAVE_AMBIGUOUS: mabi-ear's spectral octave check, or a note the octave detector listed or moved. OCTAVE_MOVED_ONLY
  beside it: moved, and nothing else in doubt; the report's warning leaves those out.
- BASS_UNTRACKED: the bass stem is loud in a bar but few frames carry a pitch (very low or distorted bass).
"""
from __future__ import annotations

import numpy as np

from .grid import Grid
from .notes import PITCH_GIVEN, Note, monophonic, place, pname

LOW_NOTE = 35          # B1
GAME_LOWEST = 26       # D1: the Mabinogi bass sounds nothing lower. A five-string bass goes down to B0 (mabi-ear's lower
                       # limit); those notes stay in roles.mid as heard and the report names their bars (below_game)
GAP_SEC = 0.06         # "touching": the next note starts within this gap after the previous end (set per song to a
                       # 32nd note, as mabi-ear's 12-tick merge gap)


def _dip(level_db: np.ndarray, hop: float, t_prev_on: float, t_next_on: float) -> float:
    """Largest level drop (dB) between the previous note's body and the start of the next note."""
    if level_db is None or len(level_db) == 0:
        return 0.0
    a = int(max(0, t_prev_on) / hop)
    b = int(max(0, t_next_on) / hop)
    if b - a < 3:
        return 0.0
    seg = level_db[a:b + 2]
    if len(seg) < 3:
        return 0.0
    body = float(np.max(seg[: max(2, len(seg) // 2)]))
    low = float(np.min(seg[len(seg) // 3:]))
    return body - low


def _rise(level_db: np.ndarray, hop: float, t_next: float, pre: float = 0.08, post: float = 0.06) -> float:
    """Re-attack strength (dB) at t_next: the level just after the onset minus the lowest level just before it.
    A held note only decays (no rise); a re-plucked or re-struck note rises again."""
    if level_db is None or len(level_db) == 0:
        return 0.0
    a = int(max(0.0, t_next - pre) / hop)
    m = int(max(0.0, t_next + 0.02) / hop)
    b = int(max(0.0, t_next + post) / hop)
    if m <= a or b <= int(t_next / hop) or b >= len(level_db):
        return 0.0
    lo = float(np.min(level_db[a:m]))
    hi = float(np.max(level_db[int(t_next / hop): b + 1]))
    return hi - lo


STYLE_RISE = 1.5       # dB: a pair "re-attacks" when the level rises this much at the later note
STYLE_SHARE = 0.4      # share of re-attacking pairs that marks a passage as re-struck (eighth-note style)
STYLE_WIN = 5.0        # seconds each side: the passage the style is judged on
STRICT_RISE = None     # None: in a held passage every repeat merges; a number (dB) would keep those with a detected onset
                       # that rises this much, which is no better on any song measured
LEAP_DB = 14.0         # dB: the odd partials stand this much higher on one side of the later note's start than on the other
                       # (features.tone_changes): a leap of an octave, where other such leaps are near
LEAP_FULL_DB = -2.0    # ... and one that needs no other: they are all there on one side (this or more over the weaker of
LEAP_BARE_DB = -18.0   # their neighbours) and gone on the other (this or less)
ON_GRID = 0.35         # cells: a leap further than this from the nearest grid cell is none


def split_repeats(raw: list[dict], level_db=None, hop: float = 0.05, mode: str = "split",
                  gap: float = GAP_SEC, overrides=()) -> tuple[list[dict], int, int]:
    """raw: [{t0, t1, pitch, onset, ...}] sorted by t0. mode: 'split' (rule below), 'merge' (mabi-ear's behaviour),
    'none' (never merge). Returns (notes, merged_count, kept_repeats).

    Split rule: for every touching same-pitch pair, the re-attack strength is the level rise at the later note
    (_rise, 11.6 ms envelope). The passage around it (+-5 s) is 're-struck' when >= 40 % of its touching pairs rise
    >= 1.5 dB (in an eighth-note bass line about three pairs in four do, among held notes about one in ten). In a
    re-struck passage every repeat stays; in a held passage the repeats merge (STRICT_RISE).
    A leap of an octave that pYIN read as one pitch is a touching same-pitch pair too, often at an even level. So a pair
    also stays when the odd partials of the lower octave come or go at the later note (its `tone_change`): when they are
    plainly there on one side and gone on the other (LEAP_FULL_DB, LEAP_BARE_DB), or when they differ by LEAP_DB and the
    passage is one of such leaps: the same share of its other measured pairs, in the same window. A pair is no evidence
    for itself. A held note whose tone changes without that merges, and so does a change off the grid (`off_grid`, the
    later note's distance to the nearest cell, in cells: ON_GRID)."""
    raw = sorted(raw, key=lambda x: x["t0"])
    pairs = []
    for a, b in zip(raw[:-1], raw[1:]):
        if a["pitch"] == b["pitch"] and b["t0"] - a["t1"] <= gap:
            pairs.append((b["t0"], _rise(level_db, hop, b["t0"]), b.get("tone_change")))

    def style(rows, limit):
        """Is the passage around t one where the pairs [(t, value)] often reach the limit?"""
        pt, pv = np.array([t for t, _ in rows]), np.array([v for _, v in rows])

        def at(t, itself=True):
            """itself: the pair at t counts too"""
            use = np.full(len(pt), True) if itself else pt != t
            m = use & (np.abs(pt - t) <= STYLE_WIN)
            m = m if m.sum() >= 5 else use                 # too few near it: the whole song's
            return bool(m.any()) and float(np.mean(pv[m] >= limit)) >= STYLE_SHARE
        return at
    restruck = style([(t, r) for t, r, _ in pairs], STYLE_RISE)
    leaps_near = style([(t, c[0] - c[1]) for t, _, c in pairs if c is not None], LEAP_DB)

    def leap(x):
        if not x.get("tone_change") or x.get("off_grid", 0.0) > ON_GRID:
            return False
        full, bare = x["tone_change"]
        return (full >= LEAP_FULL_DB and bare <= LEAP_BARE_DB
                or full - bare >= LEAP_DB and leaps_near(x["t0"], itself=False))

    out: list[dict] = []
    merged = kept = 0
    for x in raw:
        x = dict(x)
        if out and out[-1]["pitch"] == x["pitch"] and x["t0"] - out[-1]["t1"] <= gap:
            r = _rise(level_db, hop, x["t0"])
            md = next((m for a, b, m in overrides if a <= x["t0"] < b), mode)
            if restruck(x["t0"]) or leap(x):
                attack = True
            else:
                attack = STRICT_RISE is not None and bool(x.get("onset")) and r >= STRICT_RISE
            if md == "merge" or (md == "split" and not attack):
                p = out[-1]
                p["t1"] = max(p["t1"], x["t1"])
                p["confidence"] = max(p.get("confidence") or 0, x.get("confidence") or 0)
                p["octave_ambiguous"] = bool(p.get("octave_ambiguous")) or bool(x.get("octave_ambiguous"))
                p["merged"] = p.get("merged", 0) + 1
                merged += 1
                continue
            x["repeat_kept"] = True
            kept += 1
        out.append(x)
    return out, merged, kept


def _off_grid(grid: Grid, t: float) -> float:
    """Distance from t to the nearest grid cell, in cells."""
    i, c = grid.snap(t)
    b = grid.bars[i]
    return abs(t - grid.cell_time(i, c)) * b.cells / (b.end - b.start)


def build(grid: Grid, raw: dict, level_db=None, hop: float = 0.05, mode: str = "split",
          overrides=()) -> tuple[list[Note], dict]:
    """overrides: [(t0, t1, 'split' | 'merge' | 'none')] (manifest bass.repeats, in seconds)."""
    gap = 60.0 / grid.quarter_bpm / 8          # a 32nd note
    timed = [{**n, "off_grid": _off_grid(grid, n["t0"])} for n in raw.get("notes", [])]
    notes_raw, merged, kept = split_repeats(timed, level_db, hop, mode, gap, overrides)
    placed = []
    for x in notes_raw:
        tags = []
        if x["pitch"] <= LOW_NOTE:
            tags.append("LOW_NOTE")
        if x.get("octave_ambiguous"):
            tags.append("OCTAVE_AMBIGUOUS")
        if x.get("repeat_kept"):
            tags.append("REPEAT_SPLIT")
        conf = x.get("confidence")
        vel = int(np.clip(round(50 + 60 * (conf if conf is not None else 0.5)), 40, 110))
        placed.append(place(grid, x["t0"], x["t1"], x["pitch"], conf=conf, vel=vel, tags=tags, tracked=x["pitch"]))
    notes = monophonic(placed, keep="longer")
    return notes, {"raw_notes": len(raw.get("notes", [])), "merged_same_pitch": merged, "repeats_kept": kept,
                   "notes": len(notes), "mode": mode}


def one_pitch_runs(grid: Grid, notes: list[Note], min_bars: int = 2) -> list[tuple[int, int]]:
    """Bar ranges where the bass stays on one pitch for at least `min_bars` whole bars, as repeated notes or as one
    held note. There the split rule decides between 'repeated notes' and 'one held note', which it does not always
    get right, so the report asks."""
    ns = sorted((n for n in notes if n.end > n.tick), key=lambda n: n.tick)
    runs, i = [], 0
    while i < len(ns):
        j = i
        while (j + 1 < len(ns) and ns[j + 1].pitch == ns[i].pitch
               and ns[j + 1].tick - ns[j].end <= 2 * grid.bars[0].cell_ticks):
            j += 1
        t0, t1 = ns[i].tick, ns[j].end
        first = next((b for b in grid.bars if b.tick >= t0), None)
        last = next((b for b in reversed(grid.bars) if b.tick + b.ticks <= t1), None)
        if first is not None and last is not None and last.n - first.n + 1 >= min_bars:
            runs.append((first.n, last.n))
        i = j + 1
    return runs


MOVED_ONLY = "OCTAVE_MOVED_ONLY"      # beside OCTAVE_AMBIGUOUS: the note is on that count because it was moved, nothing else
                                      # puts its octave in doubt
DOUBTS = {"listed_19": "THIRD_HARMONIC_SUSPECT", "listed_12": "OCTAVE_HIGH_SUSPECT"}      # list of apply_detectors -> tag


def after_manifest(notes: list[Note], det: dict) -> None:
    """The tags and the lists of apply_detectors once the manifest has edited `notes`: a note that was given its pitch
    (the written one confirmed included) is in doubt no more, and one that is in doubt no more or was dropped leaves the
    list it was on. The lists of the report and of its JSON are these."""
    for n in notes:
        update_low_tag(n)
        if PITCH_GIVEN in n.tags:
            n.tags = [t for t in n.tags if t != "OCTAVE_AMBIGUOUS" and t not in DOUBTS.values()]
    x = det["bass-octave"]
    for key, tag in DOUBTS.items():
        left = {n.pos for n in notes if tag in n.tags}
        x[f"{key}_at"] = [a for a in x[f"{key}_at"] if a["pos"] in left]
        x[key] = len(x[f"{key}_at"])


def update_low_tag(n: Note) -> None:
    """Keep the low-note flag tied to the written pitch after a detector or manifest edit."""
    if n.pitch <= LOW_NOTE and "LOW_NOTE" not in n.tags:
        n.tags.append("LOW_NOTE")
    elif n.pitch > LOW_NOTE and "LOW_NOTE" in n.tags:
        n.tags.remove("LOW_NOTE")


def below_game(notes: list[Note]) -> list[Note]:
    """The notes as written that the game's bass cannot sound: an arrangement raises them by octaves up to D1 or above."""
    return [n for n in notes if n.pitch < GAME_LOWEST]


def bar_flags(grid: Grid, notes: list[Note], raw: dict, feats: dict | None, answered=None) -> list[dict]:
    """Per bar: n notes, low-note share, octave-ambiguous notes (`amb`; `amb_moved` = those among them that are there only
    because the octave detector moved them: they are counted, and raise no warning), repeats kept (counted at the later note of a pair) and
    'repeat_pair' (either note of such a pair is in the bar, or the earlier one lasts through it), and 'untracked'
    (loud bass stem, few pitched frames). A kept repeat whose earlier note is not on the line any more (two notes on one
    tick, a detector or the manifest) is no repeat, whatever pitch the note now before it was moved to: the two were
    never tracked together, so bass.repeats cannot merge them. A pair tracked on one pitch stays a pair when one note was
    moved by octaves since: the split rule kept it, and bass.repeats still merges it. `repeats_octave_apart` counts those
    among `repeats`, and the question says so. An attack the bass detector added on the later note's pitch only cuts the
    earlier one: the pair is read across it.

    answered: the time ranges of the manifest's bass.repeats entries (an empty list is one too). Then the flags are those
    the hints and questions read, without what the manifest has answered: the repeats and the one-pitch bars inside
    those ranges, and as low notes those whose pitch an entry gave. Without it the flags describe the line as written."""
    asked = answered is not None
    told = lambda a, b: asked and any(x <= a + 1e-6 and b <= y + 1e-6 for x, y in answered)        # noqa: E731
    out = [{"bar": b.n, "notes": 0, "low": 0, "amb": 0, "amb_moved": 0, "repeats": 0, "repeats_octave_apart": 0,
            "repeat_pair": False, "level_db": None,
            "voiced_share": None, "sub_share": None, "untracked": False, "one_pitch": False} for b in grid.bars]
    for a, b in one_pitch_runs(grid, notes):
        for k in range(a - 1, b):
            out[k]["one_pitch"] = not told(grid.bars[k].start, grid.bars[k].end)
    for n in notes:
        k = n.bar - 1
        if 0 <= k < len(out):
            out[k]["notes"] += 1
            out[k]["low"] += "LOW_NOTE" in n.tags and not (asked and PITCH_GIVEN in n.tags)
            out[k]["amb"] += "OCTAVE_AMBIGUOUS" in n.tags
            out[k]["amb_moved"] += "OCTAVE_AMBIGUOUS" in n.tags and MOVED_ONLY in n.tags
    seq = sorted(notes, key=lambda n: n.tick)
    near = lambda p, n: n.tick - p.end <= 2 * grid.bars[0].cell_ticks  # noqa: E731
    for i, n in enumerate(seq):
        if "REPEAT_SPLIT" not in n.tags or told(n.raw_sec, n.raw_sec):
            continue
        # the repeat is heard only with the note before it, which may start before the barline
        k = i - 1
        while k > 0 and "ATTACK_ADDED" in seq[k].tags and seq[k].pitch == n.pitch and near(seq[k], seq[k + 1]):
            k -= 1
        if k < 0 or not near(seq[k], seq[k + 1]):
            continue
        p = seq[k]
        if p.tracked != n.tracked or (p.pitch - n.pitch) % 12:
            continue
        apart = p.pitch != n.pitch
        for d in out[p.bar - 1:n.bar]:
            d["repeat_pair"] = True
        out[n.bar - 1]["repeats"] += 1
        out[n.bar - 1]["repeats_octave_apart"] += apart
    if not feats:
        return out
    hop = feats["hop_s"]
    lvl = np.asarray(feats["bass_db"], float)
    sub = np.asarray(feats["bass_sub_db"], float)
    fr = raw.get("frames") or {}
    vo = np.asarray(fr.get("voiced", []), float)
    vhop = fr.get("hop_s", hop)
    loud_ref = float(np.percentile(lvl, 90)) if len(lvl) else 0.0
    for k, b in enumerate(grid.bars):
        a, e = int(max(0, b.start) / hop), int(max(0, b.end) / hop)
        if e <= a or a >= len(lvl):
            continue
        seg = lvl[a:e]
        loud = seg > loud_ref - 15
        out[k]["level_db"] = round(float(np.median(seg)) - loud_ref, 1)
        if len(sub) and loud.any():
            lin = 10 ** (seg[loud] / 10)
            sl = 10 ** (sub[a:e][loud] / 10)
            out[k]["sub_share"] = round(float(sl.sum() / (lin.sum() + 1e-12)), 2)
        if len(vo):
            va, ve = int(max(0, b.start) / vhop), int(max(0, b.end) / vhop)
            vv = vo[va:ve]
            # voiced share among loud frames (map loud mask onto the pYIN frame rate)
            if len(vv) and loud.any():
                idx = (np.arange(len(vv)) * vhop / hop).astype(int)
                idx = idx[idx < len(loud)]
                lm = loud[idx]
                if lm.sum() >= 4:
                    out[k]["voiced_share"] = round(float(vv[: len(lm)][lm].mean()), 2)
        out[k]["untracked"] = bool(loud.mean() > 0.5 and (out[k]["voiced_share"] is not None
                                                         and out[k]["voiced_share"] < 0.35))
    return out


def cells_of(grid: Grid) -> list[list[float]]:
    """[[t, cell_sec]] for every grid cell (the cells mabi-ear's bass_detect tests for a missing attack)."""
    out = []
    for i, b in enumerate(grid.bars):
        cs = (b.end - b.start) / b.cells
        out += [[round(grid.cell_time(i, c), 4), round(cs, 4)] for c in range(b.cells)]
    return out


NEIGHBOUR_GAP_SEC = 0.5    # same as mabi-ear detect.NEIGHBOUR_GAP_SEC
THIRD_SEMITONES = 19       # same as mabi-ear detect.THIRD_SEMITONES (a note read on the third partial)
WINDOW_END_SEC = 0.128     # where a stage row's windows end after the onset when the row does not say (win_end /
LATE_END_SEC = 0.188       # late_end): mabi-ear detect.OCTAVE_WINDOW_SEC[1] and LATE_LEAN_SEC + that


def follow_lowered(notes, lower, lean, eligible) -> list[bool]:
    """The same rule as mabi-ear's detect.follow_lowered (this package does not import mabi-ear). notes:
    [(t0, t1, pitch)] in time order; lower / lean / eligible per note -> per note: lower it an octave. An eligible note
    whose octave test says lower is lowered; an eligible note whose test only leans lower (the margin missed) and that
    sits next to a lowered note of the same pitch (gap <= NEIGHBOUR_GAP_SEC) follows it, along the whole run."""
    out = [bool(lw and el) for lw, el in zip(lower, eligible)]
    changed = True
    while changed:
        changed = False
        for i, (t0, t1, p) in enumerate(notes):
            if out[i] or not (lean[i] and eligible[i]):
                continue
            for j in (i - 1, i + 1):
                if 0 <= j < len(notes) and out[j] and notes[j][2] == p:
                    a, b = (j, i) if j < i else (i, j)
                    if notes[b][0] - notes[a][1] <= NEIGHBOUR_GAP_SEC:
                        out[i] = changed = True
                        break
    return out


def beside_lowered(notes, lowered, both, room) -> list[bool]:
    """The same rule as mabi-ear's detect.beside_lowered. notes: [(start, end, written pitch)], the finished line in time
    order (an added attack has no written pitch: None); lowered / both / room (one grid cell) per note -> per note: list
    it for review: left as written, repeating at both periods, right after a note lowered from the same written pitch
    (at most one cell before it). A listed note does not pass the mark on."""
    out = [False] * len(notes)
    for i in range(1, len(notes)):
        (_, end, before), (start, _, pitch) = notes[i - 1], notes[i]
        out[i] = bool(both[i] and not lowered[i] and lowered[i - 1] and pitch == before and start - end <= room[i])
    return out


def apply_detectors(grid: Grid, notes: list[Note], raw: dict, det: dict | None, voiced: list, on) -> tuple[list[Note], dict]:
    """Bass detectors (both on by default; `--no-try bass` omits the added attacks, `--no-try bass-octave` the octave
    correction).
    voiced: per bar the pYIN voiced share among loud frames (bar_flags), None when the bar is quiet. Notes are added
    and moved down only in bars with a share under 0.5 (pYIN lost the bass there); bass-octave moves notes up in any bar.
    det: the bass_detect stage result (None: skipped).
    - bass: a cell with no note start whose signal tests found a low re-struck note gets a one-cell note (velocity 85,
      tag ATTACK_ADDED); the note before it is cut there.
    - bass-octave: a note whose waveform repeats more clearly at twice its period moves down an octave (tag
      OCTAVE_LOWERED), and so does a note whose test only leans that way when it sits next to a lowered note of the
      same pitch (follow_lowered); and OCTAVE_AMBIGUOUS is re-read with the interpolated octave check (B0 band).
      A note that failed both tests at its onset counts as leaning when the same test 60 ms later leans (the stage's
      `lean_late`: the attack had taken the first window); `followed_late` counts the notes lowered that way. Each
      note reads the test row of its own raw note, matched by onset and pitch (raw_rows).
      A note the stage marks `third` (its pitch may have been read on the third partial of a note an octave and a
      fifth lower) stays as written and is listed for review (tag THIRD_HARMONIC_SUSPECT, counted as `listed_19`, its
      bar, beat and the pitch 19 semitones lower in `listed_19_at`), in the same bars and range; it is never lowered
      an octave. It is not moved: a true note with a quiet bass note a twelfth under it gives the same evidence.
      A note that stays as written right after a lowered note of the same pitch (beside_lowered: at most one grid cell
      later, its test `both` = the waveform repeats at both periods) is listed the same way (tag OCTAVE_HIGH_SUSPECT,
      `listed_12`, `listed_12_at` with the pitch an octave lower). It is not moved either: a true high note reads the
      same.
      A note whose partials refute the written octave (the stage's `higher`: only its even partials sound) moves an
      octave up (tag OCTAVE_RAISED, counted as `raised`), in any bar: the test needs no voiced share. A note whose
      partials show a low note with its first partial lost (`low_body`) is lowered as one its period lowers.
    The would-be counts are reported also when a detector is off (the report's suggestion)."""
    on = [d for d in on if d in ("bass", "bass-octave")]
    info = {"on": on, "bass": {"ran": False, "added": 0, "would_add": 0, "sign": False},
            "bass-octave": {"ran": False, "lowered": 0, "would_lower": 0, "raised": 0, "would_raise": 0,
                            "followed_late": 0, "would_follow_late": 0,
                            "listed_19": 0, "would_list_19": 0, "listed_19_at": [],
                            "listed_12": 0, "would_list_12": 0, "listed_12_at": [], "sign": False}}
    if not det:
        info["skipped"] = True
        return notes, info
    poor = lambda bar: 0 < bar <= len(voiced) and voiced[bar - 1] is not None and voiced[bar - 1] < 0.5  # noqa: E731
    raws = raw.get("notes", [])
    octs = det.get("octave") or []
    interp = det.get("octave_reasons_interp") or []
    row_of = raw_rows(raws, notes, grid)
    seq = sorted(notes, key=lambda n: n.tick)
    starts = {n.tick for n in notes}
    adds = []
    cells = [(i, c) for i, b in enumerate(grid.bars) for c in range(b.cells)]
    for (i, c), a in zip(cells, det.get("attacks") or []):
        b = grid.bars[i]
        tick = b.tick + c * b.cell_ticks
        if a.get("pitch") is not None and tick not in starts and poor(b.n):
            adds.append((i, c, int(a["pitch"])))
    # where each note's sound ends in this draft: the next onset (another note, or an attack the bass detector adds,
    # which cuts the note there); a test whose window runs past it read the next note and is not used. A note of the
    # same pitch whose raw onset lies inside this note's raw row is the same sound found twice (stage_spans)
    onsets = sorted({float(n.raw_sec) for n in notes} | ({grid.cell_time(i, c) for i, c, _ in adds}
                                                          if "bass" in on else set()))

    def next_of(n):
        k = row_of[id(n)]
        t1 = float(raws[k]["t1"]) if k is not None else float(n.raw_sec)
        same = {float(m.raw_sec) for m in notes if m.pitch == n.pitch and float(n.raw_sec) < float(m.raw_sec) < t1}
        return next_onset([t for t in onsets if t not in same], n.raw_sec)
    rows = [usable_row(_row(octs, row_of[id(n)]), n.raw_sec, next_of(n)) for n in seq]
    test = [(bool(o.get("lower") or o.get("low_body")), bool(o.get("lean") or o.get("lean_late")),
             bool(o) and poor(n.bar) and 35 <= n.pitch <= 47) for n, o in zip(seq, rows)]
    low = follow_lowered([(n.sec, n.sec_end, n.pitch) for n in seq], *zip(*test)) if seq else []
    lows = [n for n, x in zip(seq, low) if x]
    highs = [n for n, o, x in zip(seq, rows, low) if o.get("higher") and not x]
    late = sum(1 for o, x in zip(rows, low) if x and o.get("lean_late"))
    thirds = [n for n, x, (_, _, el), o in zip(seq, low, test, rows) if not x and el and o.get("third")]
    line = {id(n): (n.pitch, x, el and bool(o.get("both"))) for n, x, (_, _, el), o in zip(seq, low, test, rows)}
    if "bass-octave" in on:
        for n in lows:
            n.pitch -= 12
            n.tags = n.tags + ["OCTAVE_LOWERED"]
            update_low_tag(n)
        for n in highs:
            n.pitch += 12
            n.tags = n.tags + ["OCTAVE_RAISED"]
            update_low_tag(n)
        for n in thirds:                 # listed, left as written
            n.tags = n.tags + ["THIRD_HARMONIC_SUSPECT"]
        for n in notes:
            k = row_of.get(id(n))
            if k is None or k >= len(interp):
                continue
            amb = bool(interp[k]) or "pyin_octave_jumps" in (raws[k].get("octave_reasons") or [])
            tags = [t for t in n.tags if t != "OCTAVE_AMBIGUOUS"]
            doubt = amb or "THIRD_HARMONIC_SUSPECT" in tags
            moved = "OCTAVE_LOWERED" in tags or "OCTAVE_RAISED" in tags
            n.tags = tags + (["OCTAVE_AMBIGUOUS"] if doubt or moved else []) + ([MOVED_ONLY] if moved and not doubt else [])
    if "bass" in on and adds:
        for i, c, p in adds:
            t = grid.cell_time(i, c)
            b = grid.bars[i]
            notes.append(place(grid, t, t + (b.end - b.start) / b.cells, p, vel=85, conf=None,
                               tags=["ATTACK_ADDED"] + (["LOW_NOTE"] if p <= LOW_NOTE else [])))
        notes = monophonic(notes, keep="longer")
    # read on the finished line: an added attack between two notes parts them
    done = sorted(notes, key=lambda n: n.tick)
    was = [line.get(id(n), (None, False, False)) for n in done]
    beside = [n for n, x in zip(done, beside_lowered(
        [(n.tick, n.end, p) for n, (p, _, _) in zip(done, was)], [x for _, x, _ in was], [y for _, _, y in was],
        [grid.bars[n.bar - 1].cell_ticks for n in done])) if x]
    if "bass-octave" in on:
        for n in beside:                 # listed, left as written
            n.tags = [t for t in n.tags if t != "OCTAVE_AMBIGUOUS"] + ["OCTAVE_HIGH_SUSPECT", "OCTAVE_AMBIGUOUS"]

    def listing(ns, down):
        return [{"pos": n.pos, "bar": n.bar, "beat": _beat(grid, n), "sec": round(n.sec, 2), "pitch": pname(n.pitch),
                 "if_lower": pname(n.pitch - down)} for n in ns]
    total = len(notes)
    info["bass"] = {"ran": "bass" in on, "added": len(adds) if "bass" in on else 0, "would_add": len(adds),
                    "sign": "bass" not in on and _sign(len(adds), total)}
    info["bass-octave"] = {"ran": "bass-octave" in on, "lowered": len(lows) if "bass-octave" in on else 0,
                           "would_lower": len(lows), "raised": len(highs) if "bass-octave" in on else 0,
                           "would_raise": len(highs), "followed_late": late if "bass-octave" in on else 0,
                           "would_follow_late": late,
                           "listed_19": len(thirds) if "bass-octave" in on else 0, "would_list_19": len(thirds),
                           "listed_19_at": listing(thirds, THIRD_SEMITONES) if "bass-octave" in on else [],
                           "listed_12": len(beside) if "bass-octave" in on else 0, "would_list_12": len(beside),
                           "listed_12_at": listing(beside, 12) if "bass-octave" in on else [],
                           "sign": "bass-octave" not in on and _sign(len(lows) + len(highs), total)}
    return notes, info


def raw_rows(raws: list[dict], notes, grid: Grid | None = None) -> dict:
    """id(note) -> index of its raw row (the bass_detect stage tests one row per raw note) or None. A note is matched
    by its detected onset AND its pitch: two raw rows can share an onset (pYIN's note and a short note of another
    pitch), and the onset alone could take the other pitch's test (and leave a note high that its own test lowers).
    Two rows with the same onset and pitch: the one build kept, i.e. the longer once placed on `grid` (the earlier
    row on a tie: monophonic(keep="longer")); without a grid the longer in seconds."""
    idx: dict = {}
    size: dict = {}
    for k, x in enumerate(raws):
        key = (round(float(x["t0"]), 3), int(x["pitch"]))
        if grid is not None:
            q = place(grid, float(x["t0"]), float(x["t1"]), int(x["pitch"]))
            length = q.end - q.tick
        else:
            length = float(x["t1"]) - float(x["t0"])
        if key not in idx or length > size[key]:
            idx[key], size[key] = k, length
    return {id(n): idx.get((round(float(n.raw_sec), 3), int(n.pitch))) for n in notes}


def stage_spans(raws: list[dict]) -> list[list]:
    """[[t0, end, pitch]] per raw note for the bass_detect stage: end is the raw note's end, or the next later raw
    onset when that comes first (raw notes can overlap: an onset is walked back), so no test window runs into the
    next note. A raw note of the same pitch that begins inside this one (before its end) does not end it: pYIN still
    tracks this pitch there, so it is the same sound found twice, not the next note."""
    out = []
    for x in raws:
        t0, t1, p = float(x["t0"]), float(x["t1"]), int(x["pitch"])
        starts = sorted({float(y["t0"]) for y in raws if not (int(y["pitch"]) == p and t0 < float(y["t0"]) < t1)})
        out.append([x["t0"], min(t1, next_onset(starts, t0)), x["pitch"]])
    return out


def next_onset(onsets: list[float], t: float) -> float:
    """The first of the sorted onsets after t (inf when none)."""
    import bisect
    k = bisect.bisect_right(onsets, float(t) + 1e-6)
    return onsets[k] if k < len(onsets) else float("inf")


def usable_row(o: dict, t0: float, end: float) -> dict:
    """The stage's test row of a note detected at t0 without the results whose window runs past `end` (where the
    note's sound ends in the draft): the onset window (lower, lean, third, both) ends at win_end, the later window
    (lean_late) at late_end, the body (higher, low_body) at body_end."""
    if not o:
        return o
    o = dict(o)
    t0 = float(t0)
    if float(o.get("win_end") or t0 + WINDOW_END_SEC) > end + 5e-4:
        o.update(lower=False, lean=False, third=False, both=False)
    if o.get("lean_late") and float(o.get("late_end") or t0 + LATE_END_SEC) > end + 5e-4:
        o["lean_late"] = False
    if float(o.get("body_end") or t0) > end + 5e-4:
        o.update(higher=False, low_body=False)
    return o


def _beat(grid: Grid, n: Note) -> float:
    """The note's beat in its bar, from 1 (2.5 = halfway through beat 2), as its pos counts beats."""
    bar, beat, t96 = (int(x) for x in n.pos.split(":"))
    den = int(grid.bars[grid.bar_at(n.sec + 1e-6)].ts.split("/")[1])
    return round(beat + t96 / (96 * 4 // den), 3)


def _row(rows, k) -> dict:
    return rows[k] if k is not None and k < len(rows) else {}


def _sign(changed: int, total: int) -> bool:
    from .detectors import sign
    return sign(changed, total)
