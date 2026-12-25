"""Placed notes: a note on the bar grid (bar index, cell, tick, length) that still remembers its audio seconds."""
from __future__ import annotations

from dataclasses import dataclass, field

from .grid import Grid

PITCH_GIVEN = "MANIFEST_PITCH"     # tag: a manifest entry gave this note its pitch, so the report does not ask about it

NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def pname(p: int) -> str:
    return f"{NAMES[int(p) % 12]}{int(p) // 12 - 1}"


@dataclass
class Note:
    tick: int           # MIDI tick (TPQ 480) of the snapped onset
    end: int            # MIDI tick of the snapped end (> tick)
    pitch: int
    sec: float          # snapped onset in audio seconds (bar grid)
    sec_end: float
    raw_sec: float      # detected onset in audio seconds
    vel: int = 90
    bar: int = 1        # bar number (from 1)
    pos: str = ""
    tags: list = field(default_factory=list)
    conf: float | None = None
    tracked: int | None = None      # bass: the pitch as tracked, before a detector or the manifest moved the note

    def as_list(self):
        return [round(self.sec, 4), round(self.sec_end, 4), self.pitch]


def place(grid: Grid, on: float, off: float, pitch: int, min_cells: float = 0.5, **kw) -> Note:
    """Snap one note (seconds) to the bar grid. The end snaps to the nearest cell too; a note never ends before
    min_cells cells after its start."""
    i, c = grid.snap(on)
    b = grid.bars[i]
    tick = b.tick + c * b.cell_ticks
    j, d = grid.snap(off)
    end = grid.bars[j].tick + d * grid.bars[j].cell_ticks
    end = max(end, tick + int(min_cells * b.cell_ticks))
    sec = grid.cell_time(i, c)
    sec_end = grid.time_of_tick(end)
    return Note(tick=tick, end=end, pitch=int(pitch), sec=sec, sec_end=sec_end, raw_sec=float(on), bar=b.n,
                pos=grid.pos_of_cell(i, c), **kw)


def resolve_collisions(notes: list[Note], grid: Grid) -> list[Note]:
    """Two detected notes that snap onto the same cell: the one detected later moves to the next cell when that cell
    is free and still before its own end (fast syllables on a 16th grid), instead of being dropped."""
    out: list[Note] = []
    taken = set()
    for n in sorted(notes, key=lambda n: (n.tick, n.raw_sec)):
        if n.tick in taken:
            i = grid.bar_at(n.sec + 1e-6)
            b = grid.bars[i]
            nt = n.tick + b.cell_ticks
            if nt not in taken and nt < n.end:
                c = (nt - b.tick) // b.cell_ticks
                j, cc = (i, c) if c < b.cells else (min(i + 1, len(grid.bars) - 1), 0)
                n.tick = nt
                n.sec = grid.cell_time(j, cc)
                n.bar = grid.bars[j].n
                n.pos = grid.pos_of_cell(j, cc)
                n.tags = n.tags + ["moved_one_cell"]
        taken.add(n.tick)
        out.append(n)
    return out


def monophonic(notes: list[Note], keep: str = "longer") -> list[Note]:
    """One note per onset tick (keep the longer, or the higher), then trim each note to the next onset."""
    by: dict[int, Note] = {}
    for n in notes:
        o = by.get(n.tick)
        if o is None:
            by[n.tick] = n
        elif keep == "higher" and n.pitch > o.pitch:
            by[n.tick] = n
        elif keep == "longer" and n.end - n.tick > o.end - o.tick:
            by[n.tick] = n
    out = sorted(by.values(), key=lambda n: n.tick)
    for a, b in zip(out[:-1], out[1:]):
        if a.end > b.tick:
            a.end = b.tick
            a.sec_end = b.sec
    return [n for n in out if n.end > n.tick]
