"""roles.mid: one constant tempo, bar-aligned, one track per role.

Track 0 (conductor): tempo (integer, what a Mabinogi score would use) and a time signature at every bar whose meter
differs from the one before (re-phased or manifest bars). Then one track per role, named exactly
lead / bass / drums / chord_hint (plus lead_alt_experimental with --salience, drums_norm with --drums-normalise). TPQ 480: a 16th is 120 ticks,
which the bridge's reference_load turns into 24 ticks at 96 per quarter without rounding.
"""
from __future__ import annotations

from pathlib import Path

import mido

from .grid import Grid, TPQ
from .notes import Note

CHANNEL = {"lead": 0, "lead_alt_experimental": 1, "bass": 2, "chord_hint": 3, "drums": 9, "drums_norm": 9}
PROGRAM = {"lead": 73, "lead_alt_experimental": 71, "bass": 33, "chord_hint": 0}   # flute, clarinet, finger bass, piano


def _kept(notes: list[Note]) -> list[list]:
    """[tick, end, note] of every note that gets into the file, by pitch: see clean_notes."""
    by: dict[int, list] = {}
    for n in notes:
        if n.end > n.tick and 0 <= n.pitch <= 127:                 # a MIDI file holds no other pitch
            by.setdefault(int(n.pitch), []).append([int(n.tick), int(n.end), n])
    out = []
    for xs in by.values():
        xs.sort(key=lambda x: (x[0], -x[1]))
        keep = []
        for x in xs:
            if keep and x[0] == keep[-1][0]:
                continue                       # same onset, shorter duplicate
            if keep and keep[-1][1] > x[0]:
                keep[-1][1] = x[0]             # cut the earlier note where the next one starts
            keep.append(x)
        out += [x for x in keep if x[1] > x[0]]
    return out


def clean_notes(notes: list[Note]) -> list[tuple[int, int, int, int]]:
    """(tick, end, pitch, velocity) with no two notes of one pitch overlapping: a note that would still sound when
    the next note of the same pitch starts ends there; of two notes on the same tick and pitch the longer stays.
    So every note-on has its own note-off and nothing is re-triggered while sounding."""
    return sorted((t, e, int(n.pitch), max(1, min(127, int(n.vel)))) for t, e, n in _kept(notes))


def written(notes: list[Note]) -> list[Note]:
    """Those of `notes` that get into the file, as they are and in their order: what a report on the file counts."""
    ids = {id(n) for *_, n in _kept(notes)}
    return [n for n in notes if id(n) in ids]


def _track(name: str, notes: list[Note]) -> mido.MidiTrack:
    tr = mido.MidiTrack()
    tr.append(mido.MetaMessage("track_name", name=name, time=0))
    ch = CHANNEL.get(name, 4)
    if name in PROGRAM:
        tr.append(mido.Message("program_change", channel=ch, program=PROGRAM[name], time=0))
    ev = []
    for tick, end, pitch, vel in clean_notes(notes):
        ev.append((end, 0, pitch, 0))
        ev.append((tick, 1, pitch, vel))
    ev.sort()
    now = 0
    for t, on, p, v in ev:
        tr.append(mido.Message("note_on" if on else "note_off", channel=ch, note=p, velocity=v if on else 0,
                               time=t - now))
        now = t
    tr.append(mido.MetaMessage("end_of_track", time=0))
    return tr


def write(path: Path, grid: Grid, tracks: dict[str, list[Note]]) -> dict:
    """Write roles.mid. Before anything is written, the grid's tempo invariant is checked: the MIDI tempo and meter
    must give the bars the length they have in the recording (Grid.check_tempo raises otherwise)."""
    tempo_check = grid.check_tempo()
    mid = mido.MidiFile(ticks_per_beat=TPQ, type=1)
    cond = mido.MidiTrack()
    cond.append(mido.MetaMessage("track_name", name="punchstrip-draft", time=0))
    cond.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(grid.tempo_bpm), time=0))
    now, last_ts, changes = 0, None, []
    for b in grid.bars:
        if b.ts != last_ts:
            num, den = (int(x) for x in b.ts.split("/"))
            cond.append(mido.MetaMessage("time_signature", numerator=num, denominator=den, clocks_per_click=24,
                                         notated_32nd_notes_per_beat=8, time=b.tick - now))
            now = b.tick
            changes.append({"bar": b.n, "ts": b.ts, "tick": b.tick})
            last_ts = b.ts
    end = grid.bars[-1].tick + grid.bars[-1].ticks
    cond.append(mido.MetaMessage("end_of_track", time=end - now))
    mid.tracks.append(cond)
    counts = {}
    for name, notes in tracks.items():
        if notes is None:
            continue
        mid.tracks.append(_track(name, notes))
        counts[name] = len(written(notes))
    path.parent.mkdir(parents=True, exist_ok=True)
    mid.save(str(path))
    return {"tempo_bpm": grid.tempo_bpm, "tpq": TPQ, "time_signatures": changes, "tracks": counts,
            "bars": len(grid.bars), "tempo_check": tempo_check}
