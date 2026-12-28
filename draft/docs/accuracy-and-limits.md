# Measured accuracy and known limits

Part of the punchstrip-draft agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File and folder names are
relative to the `draft` folder unless stated otherwise; `<punchstrip>` is the folder punchstrip was unpacked to.

## Measured accuracy

Five songs with truth (a human-made MIDI or score): only the recording went in, the truth was used for scoring only.
All numbers are measured on the `roles.mid` the tool writes. Some truths are piano arrangements or an earlier result of
our tools, so the numbers are agreement with that truth. The first three songs were seen while making the rules; the
last two were run for the first time after the rules were fixed.

| Role | Measure | 6/8 duet ballad | distorted-guitar rock | fast song with meter changes | band song 1 | band song 2 |
|---|---|---|---|---|---|---|
| lead | note F (±16th, exact pitch) | 0.75 | 0.47 | 0.37 | 0.57 | 0.78 |
| lead | note F (octave ignored) | 0.75 | 0.68 | 0.57 | 0.76 | 0.78 |
| grid | lead notes in the same 16th cell of the same bar | 0.99 | 0.98 | 0.90 | 0.87 | 0.97 |
| grid | barlines on true barlines | 1.00 | 0.99 | 0.90 | 1.00 | 1.00 |
| bass | note F (octave ignored) | 0.86 | 0.39 | 0.73 | — | 0.62 |
| drums | kick / snare / hat F (±50 ms) | 0.71 / 0.75 / 0.75 | 0.78 / 0.55 / 0.53 | 0.60 / 0.51 / 0.40 | — | 0.79 / 0.47 / 0.51 |
| chords | root per beat | 0.67 | 0.54 | 0.79 | — | — |

- Where one person sings, the lead is nearly right: on the duet, recall of the first voice was 95 % where one person
  sings, 94 % where both sing the same notes, 56 % where they sing in harmony.
- Drum numbers are after snapping to the grid; with wide cells (6/8) snapping costs kick and hat 0.04–0.05 (0.76 /
  0.79 before snapping on the duet).
- The rock song's one 2/4 bar was re-phased automatically, two bars early; with the exact bar in the manifest all
  barlines were right.
- Band song 1's lead cell agreement of 0.87 includes the difference between the sung rhythm and the piano
  arrangement's rhythm.
- Section-light test: per section accuracy was measured on the five songs, and truth-free signals (9 for the lead, 7
  for drums) were tested leave-one-song-out for ordering sections by accuracy. None gave green > yellow > red on
  every song; that is why only the grid has a light.
- Bass repeat rule: measured on the four songs with bass truth; no other rule was at least as good on every song
  leave-one-song-out; it is never below mabi-ear's merge (fast song 0.41 -> 0.73). On one band song it still merged
  most of 162 real repeats, so the bass question matters.
- The bass figures above were measured without the second look at weak notes, the upward octave corrections and the rule
  for octave leaps. The gain from these three was measured on the recordings the rules were made on, so it promises
  nothing for others. On recordings that nobody had tuned on, scored afterwards: on the one whose reference octave can
  be trusted the exact bass F1 moved by +0.002 to +0.003, on a second whose reference is an octave off for about 40 % of
  its notes by -0.013; with octaves folded between -0.004 and +0.064 on three recordings (the upper end is +0.032 or
  +0.064, depending on how the bars are placed), and by +0.016 on a fourth whose reference had to be moved by a semitone
  and was cut short.
- Run time for one song of about 4 min 45 s without `lead-alternatives`: about 2 minutes on a 16 GB VRAM class NVIDIA
  GPU, about 12 minutes on CPU only. Its extra GAME run took 11 to 14 s on that GPU and 104 s on the CPU for a song of
  3 min 29 s. A whole CPU run with it was not measured; 2 to 3 minutes more for the longer song is an estimate.
- Memory of the mabi-ear stages: no bound is known for a draft run. Up to four analysis processes run at once, and a stage
  that loads a whole stem needs more for a longer recording: 60 minutes of 44.1 kHz stereo are about 1.2 GiB of audio
  alone. Two observed examples, one process each, one late bar of a generated 60 minute WAV (44.1 kHz stereo) with
  mabi-ear's 256 MiB of kept values full: 364 MiB at the peak for a band check, 504 MiB for a voice check without the
  pitch tracker.

## Known limits

- **No note-for-note accompaniment.** `chord_hint` is a per-beat root and quality hint (root accuracy 54–79 %).
- **Harmony passages are not found.** Where two people sing different notes, the lead jumps between the voices and is
  much less accurate. Only the standing question and the manifest fix that.
- **The list of other readings of the lead is not complete and mostly wrong**: about one place in five was right, and a
  place that only one of the two other readings hears is not on it. It is for a listener, never for a script.
- **Meter changes mid-song** are followed automatically only when whole beats shift; half-beat bars (5/8) and tempo
  changes are reported as grid events and fixed with the manifest. One tempo is written; where the recording's tempo
  moves, the bars follow the recording. What `grid.meter_holds` can get wrong: [`manifest.md`](manifest.md).
- **A named bar with a part of a beat (9/8, 15/16) where the tempo changes** can end up to 0.13 s early or late when
  the recording's beats are unsteady there. Listen to that barline.
- **No per-section accuracy for lead, bass, drums, chords**: listen.
- Very low bass (a 5-string low B0) and distorted bass can still be missed or flagged. Drum class labels (snare,
  hat) suffer from bleed; hit positions are mostly right.
- **Bass, second look and octaves**: a distorted kick, or a drum's tail with a partial of its own, can be read as a weak
  note. A single tone whose third partial is missing and whose sixth is strong can be raised an octave although it was
  right; a note read an octave too low stays there when it sounds with one or two partials only. A soft leap of an octave
  (an upper note with few overtones) can be missed and written as one held note; a held low note under a filter sweep can
  be split as if it were a leap.
- Short excerpts often get tempo and meter wrong (see minimum grid evidence).
- **Beats, drum onsets and all trackers read the mean of left and right.** Where the channels cancel, notes are missed. The
  channel check names such bars for lead, bass and chords, not for drums (what its question can miss:
  [Questions](report.md#questions)). It does not see a sound that cancels under a
  louder centred one of the same semitone (below about 130 Hz also a semitone away), and does not report a sound in one
  channel only. A low note name can be rumble. A recording with one channel fully inverted passes the input checks and
  then usually stops for want of beats (exit 2).
- `--salience` and `lead_alt_experimental` are experimental and were not useful in measurement.
