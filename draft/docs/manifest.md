# Corrections manifest

Part of the punchstrip-draft agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File and folder names are
relative to the `draft` folder unless stated otherwise; `<punchstrip>` is the folder punchstrip was unpacked to.

A JSON file (UTF-8, a BOM is accepted, at most 1 MiB) passed with `--manifest`. The whole file is validated before
any work: shape and types first, then every bar number and position against the song once the grid is known. Every
problem is reported (one line each, at most 50 shown) with exit code 3, and nothing is written. A `grid` entry that cannot be
built on the song ends the same way: the line names the entry and, where a range works, the `bars` to write instead (tried
before it is proposed). The full reference
with comments is the docstring at the top of `punchstrip_draft/manifest.py`.

```json
{
  "schema": "punchstrip-draft/manifest-1",
  "note": "free text",
  "grid": {
    "meter": "6/8",
    "tempo_bpm": 97,
    "tempo_fold": [{"bars": [33, 48], "factor": 2}],
    "bar1_shift_beats": 1,
    "meter_changes": [{"bar": 107, "ts": "2/4", "bars": 1}],
    "auto_rephase": true
  },
  "lead": {
    "octave": [{"bars": [17, 24], "shift": -12}],
    "voice": [{"bars": [33, 36], "use": "lower"}],
    "drop": [{"pos": "33:2:0", "pitch": 64}],
    "replace": [{"pos": "33:2:0", "pitch": 66}]
  },
  "bass": {
    "octave": [{"bars": [1, 8], "shift": 12}],
    "drop": [{"pos": "12:1:48"}],
    "replace": [{"pos": "12:3:0", "pitch": 40}],
    "repeats": [{"bars": [9, 16], "mode": "split"}]
  },
  "reviewed": [{"bars": [1, 140], "by": "listening agent", "note": "all questions answered"}]
}
```

Allowed keys: top level `schema`, `note`, `grid`, `lead`, `bass`, `reviewed`; unknown keys are errors. `grid`,
`lead`, `bass` must be objects and every list must be a list (`null`, `[]` for an object, a string for a list are
errors). `schema`, if present, must be `punchstrip-draft/manifest-1`.

**Which bar numbers.**
- `grid.tempo_fold` and `grid.bar1_shift_beats` use the **automatic grid** (the report of a run without a manifest;
  with a grid-changing manifest each section's `base_bars` shows them).
- `grid.meter_changes`, all `lead` / `bass` edits and `reviewed` use the **corrected grid** (the report of the run with
  this manifest's grid part). Without grid edits the two are the same.
- `bar1_shift_beats` that puts a barline before the old bar 1 adds a new bar 1: every later bar number grows by one.
  Write note edits from the new report.

**`grid`**
- `meter`: base meter instead of the detected one, `"n/d"` with n 1–32 and d 2, 4 or 8. Sixteenths (d 16) cannot be the meter
  of the whole song (exit 3); a few such bars go into `meter_changes`.
- `tempo_bpm`: the song's **quarter-note** tempo, 32–255 (in 6/8 that is 1.5x the dotted-quarter beat). It only picks
  the beat level: it must match 1x, 2x, 3x, 1/2 or 1/3 of the detected quarter tempo (read with the detected meter or
  `grid.meter`) within 6 %, else exit 3 with a hint to give `grid.meter` too. The MIDI tempo is always the measured
  one (rounded), so bar lengths match the recording; a difference of 1 BPM or more is reported as an event.
- `tempo_fold`: `[{"bars": [a, b], "factor": f}]`, f one of 2, 3, 0.5, 0.333, or 1 (keep the detected beat, no
  automatic folding there). Inside the range the manifest wins over the automatic folding; outside it the grid is
  exactly the automatic one. Ranges must not overlap; an entry without `bars` means the whole song and cannot be
  combined with others. If a fold changes the meter decision, give `grid.meter` too (exit 3 otherwise). The edges of
  the range stay where they are: when a named meter at its end does not fill it, the rest becomes one odd bar
  (`GRID_ODD_BAR`, down to 1/16).
- `bar1_shift_beats`: integer -16..16, moves every barline by N beats (+ later, - earlier).
- `meter_changes`: `[{"bar": n, "ts": "2/4", "bars": k}]`: `k` bars from bar `n` on are in `ts`; `bars` 1–64 (default
  1), `ts` as for `meter` but d 16 is allowed too, one entry per bar number. After them the base meter goes on by itself. Entries are applied
  in ascending bar order, each counted on the grid with the earlier changes already applied; where two entries
  overlap, the later one has the bars it names. With `meter_changes` the automatic re-phasing is off unless
  `"auto_rephase": true`, which leaves the named bars alone.
  - **From a time-signature list** ("4/4, from bar 9 3/4, from bar 21 4/4 again"): put the main meter in `meter` and
    give one entry per stretch in another meter, with its length in `bars`:
    `{"grid": {"meter": "4/4", "meter_changes": [{"bar": 9, "ts": "3/4", "bars": 12}]}}`. The return to the main meter
    gets no entry. Two other meters in a row are two entries (`{"bar": 9, "ts": "3/4", "bars": 2}` and
    `{"bar": 11, "ts": "2/4"}`); a stretch over 64 bars is split (`"bars": 64` at bar 5, the rest at bar 69).
  - **At a tempo change** a named bar lasts as long as its beats last in the recording. A bar reported as 3/4 or 5/4
    where the tempo changes in a 4/4 song is corrected by naming it `"4/4"`: the barlines after it are then on the
    recording's downbeats. A bar you do not name is drawn in the old tempo to its end.
  - **Refused** (exit 3, nothing written): two entries for the same `bar`; a bar past the end of the song; `bars`
    outside 1–64; any other shape or key (`"9:3/4"`, `"measure"`); a meter finer than the song's grid (15/16 in a
    fast 6/8 song written in eighths); a bar of 0.1 s or less or more than 16 s; a bar 1 that ends before the
    recording starts; so many short bars that the bar count no longer fits the song; and, at the end of a
    `tempo_fold` range, a bar that leaves too little of the range for another bar. The line names the entry and says
    what to give instead.
- `auto_rephase`: true or false (default: true, or false when `meter_changes` is given).

**`lead`** (`octave`, `voice`, `drop`, `replace`) and **`bass`** (`octave`, `drop`, `replace`, `repeats`), applied in
this order: voice, octave, drop, replace.
- `octave`: `{"bars": [a, b], "shift": s}`, s = ±12, ±24 or ±36. Moves every note starting in those bars. A note moved
  outside MIDI 0–127 is not in `roles.mid` and not in the report's counts.
- `voice` (lead only): `{"bars": [a, b], "use": "upper" | "lower" | "mute"}`. `mute` removes the lead notes there.
  `upper` / `lower` replace a lead note by the second pitch of the two-pitch salience test when that pitch is above /
  below it. Those candidates exist only when the lead comes from GAME on a sung track; with `--lead-tracker ear` or an
  instrumental lead the log says "0 notes changed".
- `drop`: `{"pos": "bar:beat:tick", "pitch": p?}` removes the nearest note within half a grid cell (of that pitch,
  if given). `replace`: `{"pos": ..., "pitch": p}` sets the nearest note's pitch. `lead.replace` also finds a note that
  `lead-low` left out and brings it back at the pitch given (`octave`, `voice` and `drop` do not). No entry splits,
  adds, shortens or lengthens a note: do that in the score. A position with no note is logged
  as skipped, not an error. Positions: beat 1..numerator of that bar, tick 0..(ticks per beat - 1) with 96 ticks per
  quarter note (so 0–95 in x/4, 0–47 in x/8). Pitches are MIDI numbers 0–127.
- `repeats` (bass only): `{"bars": [a, b], "mode": "split" | "merge" | "none"}` overrides the repeat rule there.
- Within one role, the ranges of one kind (`octave`, `voice`, `repeats`) must not overlap.

**`reviewed`**: `[{"bars": [a, b], "by": "...", "note": "..."}]`, the bar ranges where a reviewer answered every
question. Together they must cover every bar for `checked` (see [Headline label](report.md#headline-label)).

Every bar range is `[start, end]`, integers, start >= 1, end >= start, and must lie inside the song. The report's
`manifest.log` lists what each edit did.

What the manifest settles leaves the lists and questions of the next report.

**From answers to manifest.** Typical mapping: harmony passage -> `lead.voice` (`upper`, `lower` or `mute`); lead an
octave off -> `lead.octave`; one wrong note -> `lead.replace` / `lead.drop` at `bar:beat:tick`; a low note that was
left out but is sung -> `lead.replace` at its `pos`; tempo doubled or
halved, or an uncertain grid -> `grid.tempo_bpm` + `grid.meter`; barlines shifted -> `grid.bar1_shift_beats`; a 2/4
or 3/4 bar inside 4/4, a list of time signatures, or an odd bar at a tempo change -> `grid.meter_changes`; a stretch tracked at the wrong beat level -> `grid.tempo_fold`;
repeated vs held bass -> `bass.repeats`; the user has gone through every question for the whole song ->
`reviewed` covering bar 1 to the last bar.
