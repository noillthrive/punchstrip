"""Chord hint: mabi-ear stem_chords per beat (root + quality as a hint, with confidence) -> chord_hint track.

Measured root accuracy 55-79 % (quality 35-57 %) on three songs: a hint for the arranger, never a transcription.
The track holds one root-position chord per beat (C3-B3 roots): a triad, or four notes for the seventh chords 7, maj7
and m7; velocity from the confidence.
"""
from __future__ import annotations

import numpy as np

from .grid import Grid
from .notes import Note, place

PC = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11,
      "Db": 1, "Eb": 3, "Gb": 6, "Ab": 8, "Bb": 10}
IV = {"maj": (0, 4, 7), "min": (0, 3, 7), "dim": (0, 3, 6), "aug": (0, 4, 8), "sus2": (0, 2, 7), "sus4": (0, 5, 7),
      "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "m7": (0, 3, 7, 10)}
LOW_CONF = 0.3


def build(grid: Grid, chords) -> list[Note]:
    out = []
    for t0, t1, root, q, conf in chords:
        if not root or not q or root not in PC:
            continue
        c = 0.0 if conf is None else float(conf)
        vel = int(np.clip(round(30 + 50 * c), 25, 80))
        for iv in IV.get(q, (0, 4, 7)):
            out.append(place(grid, t0, t1, 48 + PC[root] + iv, vel=vel, conf=c, tags=[f"{root}{'' if q == 'maj' else q}"]))
    return out


def section_labels(chords, t0: float, t1: float) -> dict:
    sel = [c for c in chords if t0 <= c[0] < t1]
    if not sel:
        return {"beats": 0, "conf": None, "no_chord_share": None, "codes": []}
    conf = [float(c[4] or 0) for c in sel if c[2]]
    nshare = sum(1 for c in sel if not c[2]) / len(sel)
    mc = round(float(np.mean(conf)), 2) if conf else 0.0
    codes = []
    if mc < LOW_CONF:
        codes.append("CHORDS_LOW_CONF")
    if nshare > 0.5:
        codes.append("CHORDS_MOSTLY_NONE")
    return {"beats": len(sel), "conf": mc, "no_chord_share": round(nshare, 2), "codes": codes}
