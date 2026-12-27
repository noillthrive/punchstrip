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
    "tempo_fold": [{"bars": [17, 32], "factor": 2}],
    "meter_holds": [{"bars": [41, 52]}],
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
- `grid.tempo_fold` and `grid.meter_holds` use the **automatic grid** (the report of a run without a manifest;
  with a grid-changing manifest each section's `base_bars` shows them). `grid.bar1_shift_beats` is a number of beats and
  counts no bars.
- Where the recording has no automatic grid (the run without a manifest stops with exit 2 at the tempo or the bars), the
  grid of the entries that name no bars and say what the beat is (`meter`, `tempo_bpm`, a `tempo_fold` without `bars`)
  stands in for it: run once with these alone, and use the bar numbers of that report. The report names the entries under
  `매니페스트 적용`, and a range error names them too (`grid.meter 3/4 박자만으로 만든 격자 120마디`).
- `grid.meter_changes`, all `lead` / `bass` edits and `reviewed` use the **corrected grid** (the report of the run with
  this manifest's grid part). Without grid edits the two are the same.
- `bar1_shift_beats` that puts a barline before the old bar 1 adds a new bar 1: every later bar number grows by one.
  Write note edits from the new report.

**`grid`**
- `meter`: base meter instead of the detected one, `"n/d"` with n 1–32 and d 2, 4 or 8. Sixteenths (d 16) cannot be the meter
  of the whole song (exit 3); a few such bars go into `meter_changes`.
- `tempo_bpm`: the song's **quarter-note** tempo, 32–255 (in 6/8 that is 1.5x the dotted-quarter beat). It only picks
  the beat level: it must match 1x, 2x, 3x, 1/2 or 1/3 of the detected quarter tempo (read with the detected meter or
  `grid.meter`) within 6 %, else exit 3. The line then gives a `grid.meter` that fits the tempo, or the tempos of the
  recording itself, and says so when none was found; each value was tried in the whole manifest, with its ranges and
  edits, and where one works only without the ranges, the line names the entries to take out. Beside a `tempo_fold` range
  these trials can take several seconds. Where the recording was refused because its automatic tempo lies outside 32–255
  (the game's tempo range), a tempo that fits another meter is taken with that meter, and the report says so and asks for
  the meter. The MIDI tempo is always the measured one (rounded), so bar lengths match the recording; a difference of
  1 BPM or more is reported as an event.
- `tempo_fold`: `[{"bars": [a, b], "factor": f}]`, f one of 2, 3, 0.5, 0.333, or 1 (keep the detected beat, no
  automatic folding there). Inside the range the manifest wins over the automatic folding; outside it this entry changes
  nothing. A range in which no barline comes or goes (one bar at `factor` 0.5; `factor` 1 where nothing was folded; a fold
  the automatic grid has made already) changes nothing: the run is the one without the entry, and the report says so.
  Ranges must not overlap; an entry without `bars` means the whole song and cannot be combined with others. If a fold changes the meter decision, give `grid.meter` too (exit 3 otherwise). The edges of
  the range stay where they are: when a named meter at its end does not fill it, the rest becomes one odd bar
  (`GRID_ODD_BAR`, down to 1/16).
- `meter_holds`: `[{"bars": [a, b]}]`: from the start of bar `a` to the end of bar `b` the song's meter holds, with no
  short or long bar. The barlines there follow the detected downbeats (each one within 0.3 beat of where the next bar
  should start), so a tempo that moves a little is followed. Outside the range the bars of the automatic grid stay as they
  are. Use it when a listener counts even bars where the report has an odd one, with a range a few bars wider than the odd
  bar on both sides. A range has two bars or more (one bar alone is refused, exit 3, like a range that goes past the last
  bar); ranges side by side count as one. Ranges must not overlap each other or a `tempo_fold` range. A `meter_changes`
  entry inside a range still has the bar it names; another meter over a range is a `meter_changes` entry. When a range
  does not hold a whole number of bars, the rest becomes an odd bar at its edge, and barlines the downbeats disagree with
  are still reported (`GRID_DOWNBEAT_MISMATCH`). Known limits:
  - *Start the range on a bar whose first beat is right.* The bars are counted from the barline the range starts at. When
    that barline is already wrong and the detected downbeats lie a beat late for most of the range, the range follows the
    late downbeats: the bars are even, but one beat off. Move its start to a bar where the first beat is right, by ear,
    and run again; a longer range from the same wrong bar does not help.
  - *Count the bars of the range once against the recording.* The report names a range (event `manifest_hold`) when three
    or more detected downbeats in a row lie beside its barlines. Where the count goes wrong over fewer downbeats (a few
    bars played freely, a stretch without drums), nothing is said.
  - *A right range can be named.* When the tracker hears the first beat a beat late for three bars or more, the range's
    barlines are right and the downbeats are not. If the bars are even by ear, leave the manifest as it is.
  - Where the downbeats at the end of a range are uneven, its last barline can lie up to about 0.3 s off; the bar at that
    edge may then be an odd bar, which the report shows (`GRID_ODD_BAR`).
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
    recording's downbeats. A bar you do not name is drawn in the old tempo to its end. This is for a tempo that jumps.
    For a tempo that drifts the automatic grid needs no entry; where it still has an odd bar, use `meter_holds`: naming
    one bar in `meter_changes` can move the odd bar a few bars on.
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
or 3/4 bar inside 4/4, a list of time signatures, or an odd bar at a tempo change -> `grid.meter_changes`; the bars are
even but the report has a short or long one -> `grid.meter_holds` with a range well around it; a stretch tracked at the wrong beat level -> `grid.tempo_fold`;
repeated vs held bass -> `bass.repeats`; the user has gone through every question for the whole song ->
`reviewed` covering bar 1 to the last bar.
