# How a run works

Part of the punchstrip-draft agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File and folder names are
relative to the `draft` folder unless stated otherwise; `<punchstrip>` is the folder punchstrip was unpacked to.

1. **Decode** to 44.1 kHz stereo. Stops (exit 2) when there is almost no sound. Then GAME (unless
   `--lead-tracker ear`) and mabi-ear are checked, before any heavy work.
2. **Separate** with Demucs `htdemucs_ft` into vocals, bass, drums and other (seeded, so a run is repeatable).
3. In parallel: **beats** (Beat This! `final0`, beats and downbeats), **GAME** on the vocal stem (seeds 0 and 1),
   **bass pitch** (mabi-ear `stems.bass_notes_sec`, in seconds before any merge: pYIN's notes, and those of a second look
   at loud, steady sound that pYIN does not call voiced, marked `second_look`), **stem features**
   (levels, vocal presence, drum harmonic share).
4. **Grid** (`grid.py`): comb-fitted beat period; runs at 2x, 3x, 1/2 or 1/3 of the main period are refolded; triple
   vs duple subdivision from drum-stem onsets; 16th cells unless a 16th would be under 80 ms (then the beat is read
   as an eighth, x/8 meter); when Beat This downbeats move persistently to another beat inside a constant-tempo
   segment, the barlines are re-anchored with one short or long bar (only when Beat This itself counted a bar with a
   different number of beats there; an offset that returns within a few bars is reported, not followed). The boundary
   bar of a tempo segment is written as a whole bar; the difference is reported as a grid event.
   Where the tempo moves a little (up to 4 % over 56 bars in tests on generated beats) the barlines follow the detected
   downbeats: a stretch of 8 bars or more whose downbeats each come within 60 ms or 4 % of the bar (never more than a
   quarter of a beat) of the spacing of the four before is taken as one meter. The grid changes only when it contradicts
   such a stretch: an odd bar inside it, or barlines that drift more than 70 ms away for three bars or more. A real short
   or long bar ends the stretch and is still written. The first two and the last two bars of a stretch are not corrected.
   The run stops (exit 2) when almost no beat is found, the beat period is outside 0.15–2 s, the tempo is outside 32–255
   quarter BPM (the game's tempo range), bar 1 is outside the file, bar lengths are implausible, or the bar count does not
   fit the length. For all of these but the first a manifest can help: `grid.meter`, `grid.tempo_bpm` and a `tempo_fold` without
   `bars` are read before the automatic reading is judged, and the refusal lists the values that give a grid, if it found any
   (it tries the meters 2/4, 3/4, 4/4 and 6/8).
5. In parallel, on the grid: **drums** (mabi-ear `stem_drum_hits`, the hits before the first downbeat included: a drum
   pickup is written in bar 1; a mabi-ear that cannot give them is refused and the stage is skipped), **chords** (mabi-ear `stem_chords`, once per
   constant-tempo segment), a **second melody tracker** (mabi-ear `stem_melody_notes` on the vocal stem; also on the
   `other` stem when the song is instrumental or with `--lead-tracker ear`), then GAME's finer cut (`game_fine`, for
   `lead-alternatives`), the **two-pitch salience** test, and the **channel check** (stage `stereo`, mabi-ear
   `stereo.cancelling`): bars where left and right cancel in the stem of the lead (`vocals`, or `other` for an
   instrumental), of the bass and of the chords (`other`), measured twice: at 6 dB (the detail in the JSON) and at 12 dB
   (what the report asks about; a signal 12 dB weaker has about a quarter of its amplitude left). If it fails, only this
   notice is lost: one `알림:` line, no `ROLE_SKIPPED`. A mono
   recording (both channels of the decode hold the same samples) is not measured, and what a tool says of its stems is not
   taken up, because what they differ left and right comes from the separation: no bars, question, two-channel excerpt or
   line, and no `stereo` stage in `timing`.
6. **Assembly**: lead (optional snap, `lead-low`), bass (with the repeat rule), drums (snare and side-stick filter), chord hint,
   manifest edits, MIDI, report, excerpts.

**Lead source.** When the vocal stem is active in less than 15 % of the song (no singing found), the lead is the most
salient non-vocal line: mabi-ear `stem_melody_notes` on the `other` stem, and the headline is `draft`
(`LEAD_FROM_INSTRUMENT`). Otherwise the lead is GAME seed 0, octave as sung (or mabi-ear's tracker with
`--lead-tracker ear`).

## Drum filter and lead snap

Low-confidence snares that sit on a kick are mostly the kick's click, and most side-stick labels are false, so both
classes are filtered. The reasons for each rule are in the module text of `drums.py` and `lead.py`.

- **Snare** (`--drums-snare prior`, default). (1) A snare with confidence below 0.5 within 30 ms of a kick is dropped
  (the kick's click in the snare band). (2) Per block of 8 grid bars, the snare slots are learned from the snares left:
  cells that hold at least 20 % of the block's snares and appear in at least half of the bars that have a snare. The
  block has a backbeat only when those cells hold at least 60 % of its snares and at least half of its bars have one.
  Bars are counted, not hits, and a cell and a block both need at least two bars (a roll in one bar or a stray hit is
  never learned). The song's short last block learns from its own bars too: a 1-bar tail is left as it is.
  (3) In such a block, a snare off the learned cells is dropped. Any cell can be learned (2 and 4, 3 in half time,
  2 and 3 in 3/4), and a block without such evidence keeps every snare, so songs without a backbeat lose nothing. The
  cost: a fill inside a backbeat block loses its off-slot snares (a little recall for much
  precision). The pickup (what sounds before the first barline the recording holds) is outside (2) and (3): it
  teaches no cell and only (1) can drop a snare there, so an opening fill stays. `all` writes every snare as before.
- **Side stick** (`--drums-side-stick confident`, default). A side stick is written on a learned snare cell (a
  cross-stick in place of the snare), or, in a block without a snare backbeat, on a cell the block's side sticks learn
  by the same rule that is a beat other than the downbeat (a cross-stick verse). Off-pattern hits also pass
  when a similar stick sound repeats in at least four bars, with little bass, a clear midrange and an attack
  within 6 dB of the louder snares or stronger. This needs at least eight detected snares for comparison.
  Both paths avoid doubling a written snare within 30 ms, even with `--drums-snare all`.
  `all` writes every side-stick hit, `none` none.
- Hi-hats are not filtered: no truth-free rule helped one song without costing another.
- The report's `roles.drums.filter` gives the modes, the dropped counts by reason and the blocks with a backbeat;
    `roles.drums.counts` counts the hits as heard and `roles.drums.written` the notes in the MIDI drums track per class
    (it adds up to `notes_in_midi`). `ear_dropped` is what mabi-ear left out before that, by reason; `not_written` is
    what got no note of its own (`no_drum_key`, `ghost`, `same_tick`). The md line `- drums:` gives the notes written,
    then `들은 수→쓴 수` for the classes where the two differ.
    When the filter removes at least 8 hits and 5% of a class, read its Korean note in the report or
    `roles.drums.filter.suggestions_ko`. Listen where that part sounds thin. Rerun with the named switch
    (`--drums-snare all` or `--drums-side-stick all`) in a separate output folder and compare the same passage
    with the recording. Keep the extra hits only if you hear the strokes. An explicit `none` gets no suggestion.
- **Lead snap** (`--lead-snap`, off by default). GAME gives a float pitch; a note 0.3 to 0.5 of a semitone from the
  nearest semitone is ambiguous (the singer holds it between two). `key`: if exactly one of the two neighbours is in
  the key mabi-ear's `stem_chords` used, that one is written. `key+chord`: when both are in the key, the one that is a
  tone of the chord sounding at the note's middle or end. Clear notes (less than 0.3 off) are never moved, so a sung
  chromatic note stays. Without a usable key the snap is skipped. The report's `roles.lead.snap` gives the mode, the
  key, the ambiguous count and how many notes each rule changed. It is off by default because it is a musical
  judgement (what it gains and costs is in `lead.py`).

**Bass repeat rule** (`--bass-merge split`, default): two touching same-pitch notes stay two notes when the passage
around them is re-struck (at least 40 % of the touching same-pitch pairs there show a level rise at the later note), or
when the later one is an octave leap that the tracker read as one pitch; otherwise they are one held note, exactly as
mabi-ear merges them. A leap is read from the odd partials (third and fifth over the weaker of their neighbours, before
and after, on the written pitch and the octave under it), so a change of level or of brightness is none. A plain one (all
there on one side, -2 dB or more; gone on the other, -18 dB or less) stands alone. A difference of 14 dB or more needs at
least 40 % of the *other* measured pairs within 5 s to show it too (of the song's others when fewer than 5 are near). Both
count only within 0.35 of a grid cell of a cell, and the notes keep the pitch the tracker gave them. The report asks about runs of one pitch longer than two bars, and the
manifest's `bass.repeats` overrides the rule per bar range. Notes at or below B1 (MIDI 35) are flagged `LOW_NOTE`.

**Soft failures.** When a mabi-ear stage fails (bass pitch, drums, chords, the second tracker, or the instrumental
lead), the run continues without that role, the headline becomes `draft` with a `ROLE_SKIPPED` reason, and the JSON
lists it under `skipped`. The run prints one `알림: mabi-ear 작업 '<stage>'이(가) 실패했습니다(<error>). <role> 없이
계속합니다.` line and ends with exit code 0. This includes a mabi-ear older than this component (bass stage,
`MabiEarTooOld`, see [Coupling with mabi-ear](#coupling-with-mabi-ear)). GAME and yt-dlp failures stop the run (exit 2),
except GAME's finer cut: one `알림:` line, and the report has no list.
When the chord analysis fails on some tempo segments only, the rest is kept and no role is skipped: the md's
`- chord_hint:` line names the empty bars (`화음 분석이 실패해 비어 있는 곳: ...`) and `roles.chords.errors` lists them as
`{bars, start_sec, end_sec, error}`. Fill those bars by ear.

## Coupling with mabi-ear

punchstrip-draft runs `punchstrip_draft/ear_worker.py` in mabi-ear's own Python with mabi-ear's package folder on
`sys.path` and uses only public entry points: `server.tool_stem_drum_hits`, `server.tool_stem_chords`,
`server.tool_stem_melody_notes` (the functions behind the MCP tools), `stems.bass_notes_sec` and `stems.bass_detect`
(the signal tests of the bass detectors), and `stereo.cancelling` and `stereo.open_block` (the channel check; both are given
the limit of the second measure, `loss_db`, and asked for the unrounded share, `exact`; without either the report says "not
measured"). `stems.bass_notes_sec` may also give a `stereo` block (`unresolved_sec`, `read_sec`), whose seconds become bars of
the final grid. A mabi-ear without `stems.bass_detect` fails that stage with `MabiEarTooOld`, which
affects the `bass` and `bass-octave` detectors, both on by default. With a mabi-ear
that has no `stems.bass_notes_sec` (older than this component) the bass stage fails with `MabiEarTooOld` and is
skipped like any failed mabi-ear stage: one `알림:` line, the run goes on, exit code 0, the `bass` track is empty and
the headline is `draft` (`ROLE_SKIPPED`). This keeps the other roles usable; use the `analysis` folder of the same
punchstrip tree to get the bass. Because the mabi-ear code is part of the stage cache keys, the next run with the right
mabi-ear computes the bass instead of reusing anything. The worker also works around an older mabi-ear crash on a
stem that ends mid-note (it retries with one second of silence appended).

## Tests

```text
<punchstrip>\draft\.venv\Scripts\python.exe -m pytest -q
```

The tests are in the punchstrip repository only; the release zip does not ship them (like the bridge and mabi-ear
parts of the zip). Run in the `draft` folder of a repository checkout (install with `setup-draft.cmd -Dev`). Synthetic sounds and beat lists (clicks, sine and saw
melodies, two voices, eighth-note vs held bass, meter changes, double-time stretches, silence, non-audio files) check
the grid rules and fold overrides, the bass repeat rule, manifest validation and application, MIDI writing, report
format and labels, exit codes and messages, URL input with a fake yt-dlp (a small `.exe` built from pip's launcher),
refused and allowed URLs, scripts in place of each program, hostile input names with a planted `ffmpeg`, planted
journals, links, junctions and second file names in `--out` and in every cache folder, the setup hints when
models or GAME are missing, and the default mabi-ear lookup. No model or GPU is needed. A real end-to-end run with the big models is
marked `e2e` and runs only with `-m e2e`.
