"""Lead (GAME on the vocal stem, octave as sung) and the harmony-section flags.

Harmony flags (experimental). Signals per bar, all truth-free:
- seed_disagree   1 - note F between GAME seed 0 and seed 1 (GAME's random boundary sampling wavers where the
                  line is ambiguous)
- tracker_disagree 1 - note F between GAME and mabi-ear stem_melody_notes
- offpitch        mean distance of GAME's float pitch from the nearest semitone (cents)
- two_pitch       duration-weighted share of lead notes whose two-pitch salience ratio >= TWO_PITCH_RATIO (a second,
                  different pitch nearly as strong as the sung one)
With --salience only, a bar is flagged LEAD_TWO_VOICES_EXPERIMENTAL when GAME wavers between its two seeds AND the second tracker disagrees
(seed_disagree >= SEED_DISAGREE and tracker_disagree >= DISAGREE). The two-pitch test joins the rule only with
--salience: it separates harmony bars from the others hardly better than chance, so it is
kept as a reported signal and as the source of lead_alt, not as evidence.
No flag finds harmony bars reliably, so the report never claims they are found
and asks a standing question instead. With --salience, lead_alt_experimental holds, for the flagged bars, the second
pitch found on each lead note (same rhythm). Without it, that second pitch is used only in the bars a reviewer names
in the manifest ("use upper/lower voice").
"""
from __future__ import annotations

import numpy as np

from .chords import IV, PC
from .grid import Grid
from .notes import Note, monophonic, place, pname, resolve_collisions

MIN_LEN = 0.10              # GAME notes shorter than this are slides/scoops
TWO_PITCH_RATIO = 0.5
TWO_PITCH_SHARE = 0.4
DISAGREE = 0.6
SEED_DISAGREE = 0.4


def clean(rows, min_len=MIN_LEN):
    return [[a, b, p] for a, b, p in rows if b - a >= min_len]


# Ambiguous pitches (0.8.0, `--lead-snap`, off by default). GAME gives each note a float pitch. Most of
# its semitone errors against a human MIDI are notes whose float pitch lies 0.3-0.5 of a semitone from the nearest
# semitone, and pYIN on the vocal stem agrees with GAME there: the singer holds the note between two semitones, it is
# not the start of a slide, so where the pitch contour ends does not decide it. What decides is musical context:
#   key        between an in-key and an out-of-key semitone: the in-key one
#   key+chord  also, when both are in the key, the one that is a tone of the chord sounding then (chord_hint's
#              chord at the note's middle or end)
# On the songs measured the exact-pitch lead F changes by -0.01 to +0.04. Off by default: on songs whose melody is
# chromatic by design a key cannot tell what the singer meant.
# Only notes at least AMBIGUOUS from a semitone are touched: a clearly sung chromatic note stays as sung.
AMBIGUOUS = 0.3
SNAP_MODES = ("off", "key", "key+chord")
_SCALE = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}


def key_pcs(key) -> set[int] | None:
    """Pitch classes of the key mabi-ear's stem_chords used ({"used": "G# major"} or "G# major"), or None."""
    k = key.get("used") if isinstance(key, dict) else key
    parts = str(k or "").split()
    if len(parts) != 2 or parts[0] not in PC or parts[1].lower() not in _SCALE:
        return None
    return {(PC[parts[0]] + i) % 12 for i in _SCALE[parts[1].lower()]}


def _chord_tones(chords, t: float) -> set[int]:
    for t0, t1, root, q, *_ in chords or []:
        if t0 <= t < t1 and root in PC:
            return {(PC[root] + i) % 12 for i in IV.get(q, (0, 4, 7))}
    return set()


def snap_ambiguous(rows, key, chords, mode: str = "key", frac: float = AMBIGUOUS) -> tuple[list, dict]:
    """rows [[on, off, pitch_float]] -> (rows with ambiguous pitches decided, info). See the text above."""
    if mode not in SNAP_MODES:
        raise ValueError(f"lead snap mode {mode!r}")
    info = {"mode": mode, "key": (key.get("used") if isinstance(key, dict) else key), "ambiguous": 0,
            "by_key": 0, "by_chord": 0}
    ks = key_pcs(key)
    if mode == "off" or ks is None:
        if mode != "off":
            info["skipped"] = "no usable key from the chord stage"
        return [list(r) for r in rows], info
    out = []
    for a, b, p, *rest in rows:
        p = float(p)
        if abs(p - round(p)) < frac:
            out.append([a, b, p, *rest])
            continue
        info["ambiguous"] += 1
        lo, hi = int(np.floor(p)), int(np.ceil(p))
        pick = None
        if (lo % 12 in ks) != (hi % 12 in ks):
            pick = lo if lo % 12 in ks else hi
            info["by_key"] += pick != int(round(p))
        elif mode == "key+chord" and lo % 12 in ks:
            ct = _chord_tones(chords, 0.5 * (a + b)) | _chord_tones(chords, b - 0.02)
            if (lo % 12 in ct) != (hi % 12 in ct):
                pick = lo if lo % 12 in ct else hi
                info["by_chord"] += pick != int(round(p))
        out.append([a, b, float(pick) if pick is not None else p, *rest])
    return out, info


def build(grid: Grid, rows, vel: int = 100) -> list[Note]:
    placed = [place(grid, a, b, int(round(p)), vel=vel, conf=None) for a, b, p in clean(rows)]
    return monophonic(resolve_collisions(placed, grid), keep="longer")


# Notes far below the song (detector lead-low, on by default; --no-try lead-low keeps them). Where a voice speaks,
# whispers or breathes, GAME sometimes writes notes far under everything that is sung, and the second tracker
# (mabi-ear stem_melody_notes) has nothing there. A note is dropped only when both hold:
#   - it lies more than LOW_SEMITONES under the median pitch of the song's lead, and
#   - the tracker's notes of its pitch class, in any octave, cover less than LOW_SUPPORT of it.
# On the songs with a human MIDI it was measured on, it drops few notes and none that the human wrote; a limit of
# 9 semitones would drop some of those.
LOW_SEMITONES = 12
LOW_SUPPORT = 0.3


def drop_low(notes: list[Note], tracker) -> tuple[list[Note], list[Note]]:
    """(notes kept, notes dropped) by the rule above. tracker: [[on, off, pitch, ...]] in seconds."""
    if not notes:
        return [], []
    limit = float(np.median([n.pitch for n in notes])) - LOW_SEMITONES
    kept, dropped = [], []
    for n in notes:
        low = n.pitch < limit
        if low:
            heard = sum(max(0.0, min(b, n.sec_end) - max(a, n.sec)) for a, b, p, *_ in tracker
                        if (int(round(p)) - n.pitch) % 12 == 0)
            low = heard < LOW_SUPPORT * (n.sec_end - n.sec) - 1e-6
        (dropped if low else kept).append(n)
    return kept, dropped


def put_back(grid: Grid, kept: list[Note], dropped: list[Note], replace) -> tuple[list[Note], list[Note]]:
    """The dropped notes that a manifest's lead.replace entries name come back, so that the entry finds its note as it
    would without the detector (the same search as manifest.apply_notes, which then writes the entry's pitch)."""
    from .manifest import _find
    both = sorted(kept + dropped, key=lambda n: n.tick)
    back = set()
    for d in replace or []:
        t = grid.time_of_pos(d["pos"])
        b = grid.bars[grid.bar_at(t)]
        k = _find(both, t, 0.5 * (b.end - b.start) / b.cells)
        if k is not None:
            back.add(id(both[k]))
    left = [n for n in dropped if id(n) not in back]
    out = {id(n) for n in left}
    return [n for n in both if id(n) not in out], left


def answered(grid: Grid, dropped: list[Note], drop, muted) -> set[int]:
    """id() of the notes lead-low took out that a reviewer took out as well: named by a lead.drop entry of the manifest,
    or in a bar it leaves without a lead (`muted`: manifest.muted_bars)."""
    from .manifest import _find
    out = {id(n) for n in dropped if n.bar in muted}
    for d in drop or []:
        t = grid.time_of_pos(d["pos"])
        b = grid.bars[grid.bar_at(t)]
        k = _find(dropped, t, 0.5 * (b.end - b.start) / b.cells, d.get("pitch"))
        if k is not None:
            out.add(id(dropped[k]))
    return out


def apply_detectors(grid: Grid, notes: list[Note], tracker, on, replace=(), drop=(), muted=()) -> tuple[list[Note], list[Note], dict | None]:
    """The lead detectors that are switched on -> (notes, notes left out, info for the report). tracker: the second
    tracker's notes; None or empty = no second opinion (it was skipped, or the lead is not GAME's reading of a voice),
    and then nothing is dropped and info is None, as with the detector off. replace, drop: the manifest's lead.replace
    and lead.drop, muted: the bars it leaves without a lead. `removed` counts every note left out, `removed_at` lists
    those a person has still to hear (see answered)."""
    if "lead-low" not in on or not tracker:
        return notes, [], None
    from .bass import _beat
    kept, dropped = drop_low(notes, tracker)
    n_low = len(dropped)
    kept, dropped = put_back(grid, kept, dropped, replace)
    done = answered(grid, dropped, drop, muted)
    return kept, dropped, {"on": ["lead-low"], "lead-low": {
        "ran": True, "removed": len(dropped), "put_back": n_low - len(dropped),
        "removed_at": [{"pos": n.pos, "bar": n.bar, "beat": _beat(grid, n), "sec": round(n.sec, 2),
                        "length_sec": round(n.sec_end - n.sec, 2), "pitch": n.pitch, "name": pname(n.pitch)}
                       for n in dropped if id(n) not in done]}}


def without_dropped(grid: Grid, sig: list[dict], notes: list[Note], dropped: list[Note]) -> list[dict]:
    """bar_signals for octave_jumps once notes were left out or moved (`dropped`: those notes, by a detector or the
    manifest): in the bar one was heard in and the bar it was written in, the median pitch is that of the notes written
    there now (none left: no median), so the report asks about no octave jump that is not in the MIDI."""
    lost = {k for n in dropped for k in (grid.bars[grid.bar_at(n.raw_sec)].n, n.bar)}
    left: dict[int, list[int]] = {}
    for n in notes:
        left.setdefault(n.bar, []).append(n.pitch)
    out = []
    for d in sig:
        if d["bar"] in lost:
            d = {k: v for k, v in d.items() if k != "median_pitch"}
            if left.get(d["bar"]):
                d["median_pitch"] = float(np.median(left[d["bar"]]))
        out.append(d)
    return out


# Another reading of the sung line (lead-alternatives, on by default; it changes no note). Two more readings of the vocal
# stem exist beside the lead: the second tracker, and GAME's own finer cut (game.FINE_SEG_THRESHOLD). Neither may
# replace the lead: where the tracker and GAME differ, GAME is right about three times as often (measured against human
# MIDI files), in more than a third of the places neither is, and writing the steps on which both readings agree does
# not make the lead more accurate on the whole. So the places are listed for a person to
# hear. A written note is on the list when one of these holds:
#   step     the tracker has a piece of another pitch, at most STEP_SEMITONES away, at least PIECE_INSIDE of it inside
#            the note, and the finer cut has a note of that pitch, half of it (AGREE) under the part of the piece that is
#            inside the note; the note is longer than STEP_MIN_CELLS
#   reading  GAME's pitch is AMBIGUOUS (0.3) or more from a semitone, and a tracker piece over READING_COVER of the note
#            has another pitch class
#   end      the finer cut stops END_CELLS or more before the written end (half a cell of slack)
# and so is a rest where the finer cut has a note and the tracker the same pitch over half of it (kind rest).
# A finer-cut row under FINE_MIN_SEC is no note for any of them. The tracker's rows need no such limit: mabi-ear drops
# those shorter than one 16th cell.
STEP_SEMITONES = 4
STEP_MIN_CELLS = 1.5
PIECE_INSIDE = 0.6
AGREE = 0.5
READING_COVER = 0.25
END_CELLS = 4
FINE_MIN_SEC = 0.06
END_INSIDE = 0.3            # a finer-cut note counts for the end when more than this share of it is in the written note
REST_TOUCH = 0.3            # cells of a written note that a note heard in a rest may touch


def _over(m, a: float, b: float) -> float:
    return min(m[1], b) - max(m[0], a)


def reviewed_ids(grid: Grid, notes: list[Note], replace) -> set[int]:
    """id() of the lead notes whose pitch a reviewer has settled: named by a lead.replace entry of the manifest (also
    one that confirms the written pitch) or given the other voice. alternatives does not question their pitch again."""
    from .manifest import _find
    out = {id(n) for n in notes if "voice_swapped" in n.tags}
    for d in replace or []:
        t = grid.time_of_pos(d["pos"])
        b = grid.bars[grid.bar_at(t)]
        k = _find(notes, t, 0.5 * (b.end - b.start) / b.cells)
        if k is not None:
            out.add(id(notes[k]))
    return out


def alternatives(grid: Grid, notes: list[Note], rows, tracker, fine, before=None, settled=frozenset()) -> list[dict]:
    """The places where the other two readings have something the written lead does not (rules above), in time order.
    notes: the lead as written, manifest edits included; rows: GAME's rows it was built from; tracker, fine: the other
    readings, [[on, off, pitch, ...]] in seconds. before: [(note, pitch, on, off)] before the manifest edits: a rest is
    a place where GAME wrote nothing, not one a reviewer emptied, and what was heard moves with a note that the manifest
    moved by octaves. settled: see reviewed_ids. Reads only: no note is changed."""
    from .bass import _beat
    before = [(n, n.pitch, n.sec, n.sec_end) for n in notes] if before is None else before
    first = {id(n): p for n, p, _, _ in before}
    raw = {float(a): float(p) for a, _, p, *_ in rows}
    fine = [r for r in fine if r[1] - r[0] >= FINE_MIN_SEC]

    def cell(t):
        b = grid.bars[grid.bar_at(t)]
        return (b.end - b.start) / b.cells

    def item(n, kinds, written, heard, shift=0):
        c = cell(n.sec)

        def tone(p, a, b):
            return {"pitch": int(p), "name": pname(p), "length_sec": round(float(b - a), 2),
                    "cells": round(float(b - a) / c, 1)}
        return {"kinds": kinds, "pos": n.pos, "bar": n.bar, "beat": _beat(grid, n), "sec": round(float(n.sec), 2),
                "written": tone(n.pitch, n.sec, n.sec_end) if written else None,
                "heard": [{"source": s, "sec": round(float(m[0]), 2), **tone(int(round(m[2])) + shift, m[0], m[1])}
                          for s, m in heard]}
    out = []
    for n in notes:
        a, b, c = n.sec, n.sec_end, cell(n.sec)
        p = first.get(id(n), n.pitch)
        shift = 0 if (n.pitch - p) % 12 else n.pitch - p
        kinds = []
        if id(n) not in settled:
            if b - a > STEP_MIN_CELLS * c and any(
                    0 < abs(m[2] - p) <= STEP_SEMITONES and _over(m, a, b) >= PIECE_INSIDE * (m[1] - m[0])
                    and any(int(round(r[2])) == m[2]
                            and _over(r, max(m[0], a), min(m[1], b)) >= AGREE * (r[1] - r[0]) for r in fine)
                    for m in tracker):
                kinds.append("step")
            f = raw.get(float(n.raw_sec), float(p))
            if abs(f - round(f)) >= AMBIGUOUS and any(
                    (m[2] - p) % 12 and _over(m, a, b) >= READING_COVER * (b - a) for m in tracker):
                kinds.append("reading")
        ends = [r[1] for r in fine if _over(r, a, b) > END_INSIDE * (r[1] - r[0])]
        if ends and (b - max(ends)) / c >= END_CELLS - 0.5:
            kinds.append("end")
        if kinds:
            out.append(item(n, kinds, True, [
                (s, m) for s, ms in (("tracker", tracker), ("fine_cut", fine)) for m in ms
                if _over(m, a, b) >= min(PIECE_INSIDE * (m[1] - m[0]), READING_COVER * (b - a))], shift))
    last = grid.bars[-1].tick + grid.bars[-1].ticks
    for r in fine:
        p = int(round(r[2]))
        same = [m for m in tracker if m[2] == p and _over(m, r[0], r[1]) >= AGREE * (r[1] - r[0])]
        if r[1] - r[0] < MIN_LEN or not same or any(_over(r, a, b) > REST_TOUCH * cell(r[0]) for _, _, a, b in before):
            continue
        n = place(grid, r[0], r[1], p)
        if n.tick < last:
            out.append(item(n, ["rest"], False, [("tracker", m) for m in same] + [("fine_cut", r)]))
    return sorted(out, key=lambda x: x["sec"])


def _f(a, b, tol):
    """Note F between two lists [[on, off, pitch]] (greedy onset match within tol, exact pitch)."""
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    used = set()
    m = 0
    for on, _, p in a:
        best = None
        for j, (on2, _, p2) in enumerate(b):
            if j in used or p2 != p:
                continue
            d = abs(on2 - on)
            if d <= tol and (best is None or d < best[0]):
                best = (d, j)
        if best:
            used.add(best[1])
            m += 1
    return 2 * m / (len(a) + len(b))


def bar_signals(grid: Grid, game0, game1, ear_mel, sal) -> list[dict]:
    """game0/game1: GAME rows [[on, off, pitch_float]] (cleaned), ear_mel: [[on, off, pitch]], sal: per game0 row
    [ratio, alt_pitch] (or None). `raw_onsets` counts the notes as heard, by their detected onset: on a barline it can
    differ from the notes written in the bar, which start on the grid."""
    g0 = [[a, b, int(round(p))] for a, b, p in game0]
    g1 = [[a, b, int(round(p))] for a, b, p in game1] if game1 is not None else None
    em = [[a, b, int(p)] for a, b, p, *_ in ear_mel] if ear_mel is not None else None
    out = []
    for b in grid.bars:
        tol = (b.end - b.start) / b.cells / 2
        A = [x for x in g0 if b.start <= x[0] < b.end]
        rows = [x for x in game0 if b.start <= x[0] < b.end]
        d = {"bar": b.n, "raw_onsets": len(A)}
        if not A:
            out.append(d)
            continue
        if g1 is not None:
            d["seed_disagree"] = round(1 - _f(A, [x for x in g1 if b.start <= x[0] < b.end], tol), 3)
        if em is not None:
            d["tracker_disagree"] = round(1 - _f(A, [x for x in em if b.start <= x[0] < b.end], tol), 3)
        d["offpitch"] = round(float(np.mean([abs(p - round(p)) * 100 for _, _, p in rows])), 1)
        if sal is not None:
            idx = [i for i, x in enumerate(game0) if b.start <= x[0] < b.end]
            w = np.array([game0[i][1] - game0[i][0] for i in idx])
            r = np.array([sal[i][0] for i in idx])
            d["two_pitch_ratio"] = round(float(np.sum(w * r) / w.sum()), 3)
            d["two_pitch"] = round(float(np.sum(w * (r >= TWO_PITCH_RATIO)) / w.sum()), 3)
        d["median_pitch"] = float(np.median([p for _, _, p in A]))
        out.append(d)
    return out


def harmony_flags(sig: list[dict], use_salience: bool = False) -> list[bool]:
    flags = []
    for d in sig:
        if not d.get("raw_onsets"):
            flags.append(False)
            continue
        f = False
        if use_salience and d.get("two_pitch", 0) >= TWO_PITCH_SHARE:
            f = True
        if d.get("seed_disagree", 0) >= SEED_DISAGREE and d.get("tracker_disagree", 0) >= DISAGREE:
            f = True
        flags.append(f)
    return flags


def alt_notes(grid: Grid, game0, sal, flags) -> list[Note]:
    """Second-voice candidates: for lead notes in flagged bars whose two-pitch ratio passes, the other pitch, same
    rhythm."""
    out = []
    for (a, b, p), s in zip(game0, sal or []):
        if s is None or s[1] is None or s[0] < TWO_PITCH_RATIO:
            continue
        i = grid.bar_at(a + 1e-6)
        k = grid.bars[min(i, len(grid.bars) - 1)].n - 1
        if 0 <= k < len(flags) and flags[k]:
            out.append(place(grid, a, b, int(s[1]), vel=80, tags=["ALT_VOICE"], conf=s[0]))
    return monophonic(out, keep="longer")


def octave_jumps(sig: list[dict], window: int = 4, semis: float = 7.0) -> list[int]:
    """Bars where the lead's median pitch sits >= `semis` away from the median of the bars around it, up to `window` on
    each side (another singer or an octave slip). It need not stand apart from the bar right before or after: a slip
    that lasts two bars would then be missed. The report's question states this comparison, not a jump."""
    med = [d.get("median_pitch") for d in sig]
    out = []
    for i, m in enumerate(med):
        if m is None:
            continue
        around = [x for x in med[max(0, i - window): i] + med[i + 1: i + 1 + window] if x is not None]
        if len(around) >= 3 and abs(m - float(np.median(around))) >= semis:
            out.append(sig[i]["bar"])
    return out
