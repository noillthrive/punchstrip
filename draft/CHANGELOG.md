# punchstrip-draft — changes, and the reasons for the rules

For people who change the code. No run needs this file: what the tool does now is in [`AGENTS.md`](AGENTS.md) and
[`docs/`](docs/), and every threshold is in the module texts (`analysis/mabiear/detect.py`, `punchstrip_draft/lead.py`,
`punchstrip_draft/drums.py`). "Six songs" are the six recordings with a human transcription that the rules were
measured on.

## 0.8.2

- The question about left and right that cancel says in words what is lost ("일부 음역에서 소리가 서로 크게 지워진"). Its limit did
  not change: 12 dB stands in the `에이전트용:` line and in `draft_report.json` (`roles.<role>.stereo.ask.loss_db`). A listener
  does not need the number to answer; the agent and a program read it there.
- Corrected below, under 0.8.1: the sentence about the invented 5/8 or 3/4 bar claimed more than the rule does.

## 0.8.1

### Tempo and bars

- Where a band speeds up or slows down a little and the detected downbeats stay evenly spaced for 8 bars or more, an invented
  5/8 or 3/4 bar inside that stretch is taken out: the tempo segments follow those downbeats. Where one is still left,
  `grid.meter_holds` takes it out. The grid changes only where it contradicts such a stretch. Following every downbeat
  would be simpler, but would carry each slip of the tracker into the barlines and hide the real short bars.
- New manifest entry `grid.meter_holds`: "the meter holds from bar a to bar b". Naming one bar in `meter_changes` could move
  the odd bar a few bars on. A range whose bars may be miscounted is named in the report (`manifest_hold`) and not refused:
  the same evidence comes from downbeats that the tracker hears late, the case the entry is made for.
- A recording whose automatic tempo was refused ("찾은 템포 ... 밖입니다") stayed refused with the manifest the message asked
  for. The manifest's tempo, meter and whole-song `tempo_fold` now count before the automatic reading is judged, and the
  message lists values that work, also for a recording whose detected beats run at two rates.
- Every edit a refusal offers is tried in the whole manifest first: tried alone, a tempo could be refused again beside a
  `tempo_fold` range that stayed. The price is time: such a refusal can take several seconds.
- `grid.tempo_bpm` of twice the detected tempo works for fast songs too, where the doubled beats lie closer than the
  automatic reading takes for music. A `tempo_fold` without `bars` no longer takes minutes.
- Where the recording has no automatic grid, ranges count their bars on the grid of the entries that say what the beat is,
  and the report names these (`manifest.base_grid`). It also lists the grid entries of the manifest and tells the given,
  the measured and the written tempo apart.
- A `tempo_fold` range that changes no bar no longer changes the MIDI file; the report says that it had no effect. The event
  of a fold no longer names the bar after its range.
- A `tempo_fold` over the whole song with factor 1 no longer reports a tempo segment that starts after the recording ends
  (`segments` in `draft_report.json`; the bars were right).

### Bass

- mabi-ear reads loud, steady notes that its pitch tracker does not call voiced in a second look, so the draft can hold more
  bass notes than before. A note has to have a partial of its own: the falling tone of a clean kick has none.
- `bass-octave` also moves low notes read an octave too low up, in any bar: the test reads the note's partials and needs no
  share of voiced frames. The first partial must not be the stronger one, or a true low note with a missing third partial
  would be raised.
- Octave leaps that the tracker read as one pitch are no longer merged into one held note. They are read from the odd
  partials, not from the level, because a held note also changes its level and its brightness. A smaller difference counts
  only where other pairs near it show it too; a pair is no evidence for itself.
- A note that `bass-octave` moved raises no octave warning by itself (`OCTAVE_MOVED_ONLY`): the warning is for what is open.
- What this is worth on recordings nobody had tuned on, and what it can still get wrong, is in
  [`docs/accuracy-and-limits.md`](docs/accuracy-and-limits.md).

### Left and right that cancel

- The question is asked only where a band loses more than 12 dB, no longer 6 dB, and gives the share of the role's sound that
  lies there. On ordinary stereo recordings the old limit named most of the song. The 6 dB findings stay in
  `draft_report.json`; the new ones are in `roles.<role>.stereo.ask`. The notes in `roles.mid` do not change by this. The
  excerpts follow the questions: the default maximum stays at four, but the number and positions of cuts can change.
- `roles.<role>.stereo` tells the bars left open (`unresolved_bars`) and what the role's tool did there (`handled`).
- A mono recording is not measured: what its stems differ left and right comes from the separation, and 0.8.0 could say that
  its chords cancel.
- A recording that cancels as a whole is named under "입력" with what to do, and has `input.mean_loss_db`.

### The run

- A run that found its stems in the cache could stop while torch was imported. Two threads asked Python for its build settings
  at once, and the second got nothing; they are now read once before the threads start.

## 0.8.0

The first version that is part of punchstrip, under punchstrip's version number. What each rule does and why it is not
simpler:

### Which detectors are on

- All six are on from the start: `hats`, `crash`, `bass`, `bass-octave`, `lead-low` and `lead-alternatives`. `--no-try
  <name>` switches one off; `--no-try hats,crash,bass-octave,lead-low,lead-alternatives` leaves only `bass` on. What
  each one gains and costs is measured in [`docs/detectors.md`](docs/detectors.md).

### `hats`

- Real closing ticks inside an open hat's ring stay. In the game an open hat followed by a closed tick is heard as a
  short open hat, so a distinct second attack in the stereo high band is kept.
- Bars that lose at least 3 hats as a cymbal's ring and have none left are named in the report. Nothing is put back: in
  the one bar judged by ear the removed off-beat hits were wrong and open hats on the beats were right.

### `crash`

- Every promoted crash's velocity follows its own level, not the hat's confidence, and on the tick of a crash the
  default found, the louder velocity is kept.
- The reference level comes from the default crashes only and never sits under -4 dB. With the candidates in it, a lone
  weak hit would be its own reference and weak candidates would sink it.
- The cut-off against the song's clear crashes is 12 dB, so a quiet real crash is written as a quiet crash (real ones
  lie 6.2-7.8 dB under). On the six songs the candidates lie within 9.3 dB of the reference or 14.8 dB and more under
  it.
- The crash goes where the wash begins: a hit whose wash starts later stays what it is, and the crash goes on the later
  hit (`crash_at`, `late_wash->crash`).
- The hit's own level is read before the rise of a later wash: with a wash beginning 60-85 ms after the hit, its 20-150
  ms level is mostly that wash. A hit is promoted on its own tick only when it carries a wash of its own (its level at
  most 6 dB under its own floor).
- A moved crash is as strong as the weaker of its wash's first 150 ms and its 40-430 ms floor, against those of the
  clear crashes, and never louder than the quietest snare or kick on that tick, in whatever order the washes come. On
  any other tick (a ghost note, a side stick, a dropped hat) it keeps the wash's velocity.
- One crash per tick: a late wash on a crash already there is counted as `late_wash_on_crash` and adds no second hit.
- `crash_at` is matched within 1 ms, else to the nearest hit within 35 ms.

### `bass-octave`

- A note of a lowered phrase that misses the 0.03 margin but leans that way follows its lowered neighbour. The peaks
  are refined between lags and must differ by more than 0.01: on integer lags a true high note near a half-integer lag
  leans too (5 of 13 pitches).
- A note is matched to its test row by onset and pitch: two raw notes can start together.
- The window at the onset can hold only the note's attack (a 300 ms note read 0.82 / 0.68 there). A note that fails
  both tests repeats the lean test 60 ms later when that whole window lies inside the note (0.97 / 0.99 there), and
  then only follows a lowered neighbour, never moves alone.
- A note written 19 semitones high is no octave error: the tracker read the third partial of a very low note (B0). The
  same evidence also fits a note a fifth under the written one, double stops and bleed; a test at 1.5 times the period
  and the low note's 5th partial rule those out. A true note over a quiet bass note a twelfth below still passes on
  25-50 % of synthetic tones, so such notes are listed (`THIRD_HARMONIC_SUSPECT`) and stay as written.
- The test windows end at the note's end, and a note needs 66 ms to be tested. A raw note of the same pitch inside a
  note's own raw note does not end its window.

### The run and the report

- Of two runs that start together on one cache folder, one computes a step and the other waits for its result
  (`_locks`). A run that cannot take a lock uses finished results only and stops before it would write; a cache on a
  drive without file locks can no longer be filled.
- A `grid` correction that cannot be built on the recording is a manifest problem (exit 3), not a problem of the music:
  the line names the entry and proposes a range only after it was tried.
- What a manifest has settled leaves the questions and the lists of the next report.
- The bass lines of the report say what they count, give times, and name the notes the game's bass cannot sound.
