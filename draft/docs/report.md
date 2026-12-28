# The report

Part of the punchstrip-draft agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File and folder names are
relative to the `draft` folder unless stated otherwise; `<punchstrip>` is the folder punchstrip was unpacked to.

## Headline label

Computed in `report.py` (`headline`). The reasons that make a run `draft` are:

| Code | When |
|---|---|
| `ROLE_SKIPPED` | a mabi-ear stage failed and its role was left out |
| `GRID_LOW_EVIDENCE` | minimum grid evidence is missing (see below) and the manifest does not give both `grid.tempo_bpm` and `grid.meter` |
| `GRID_RED` | at least one section's grid light is red |
| `TEMPO_SEGMENTS` | the grid has at least one sustained tempo segment besides the main tempo |
| `NO_LEAD` | the lead track is empty (none found, or all muted by the manifest) |
| `LEAD_FROM_INSTRUMENT` | no singing found; the lead was taken from the `other` stem |

- **`checked`**: none of these reasons applies **and** the manifest's `reviewed` ranges together cover **every bar**
  of the song (bar 1 to the last bar of the corrected grid). In other words: every `playable` condition plus a
  recorded review of the whole song.
- **`playable`**: none of these reasons applies, but `reviewed` does not cover every bar (if it covers some, a
  `REVIEWED_PART` reason says how many). The reason `GRID_STEADY` reminds that only the grid is validated.
- **`draft`**: at least one reason applies. A full `reviewed` range does not lift a `draft`.

The JSON keeps `headline.label`, `headline.reasons` (English), `headline.codes`, `headline.reasons_ko` and
`headline.rule` (the rule text from the module docstring).

**Minimum grid evidence** (`grid_evidence`): the grid is "uncertain" when any of these holds: input sample rate under
22.05 kHz; decoded bandwidth under 7 kHz in the mean power spectrum of the channels (a file upsampled from a low rate); duration under 60 s; fewer than 16 bars;
quarter tempo outside 50–200; a meter other than 4/4, 3/4, 2/4, 6/8, 12/8; the meter was chosen to fit the manifest's
tempo. Then every section gets the
`GRID_LOW_EVIDENCE` code (red when the input is under 30 s or has fewer than 8 bars, otherwise yellow), the headline is
`draft` and a question asks for tempo and meter. A manifest giving both `grid.tempo_bpm` and `grid.meter` settles it
(`minimum_evidence.settled_by_manifest`). `minimum_evidence.light` is the best light this check leaves a section: `green`
when it finds nothing or the manifest settled it.

## Traffic lights and hints

Only the **grid** has a traffic light. On five songs with truth, every green grid section had all its barlines right,
and yellow or red sections were never more accurate than green ones. For lead, bass, drums and chords no truth-free
signal ordered sections by measured accuracy on every song (leave-one-song-out), so those roles show **unverified
hints** only, never a light; a section without hints is not known to be right.

Grid codes per section (`grid_light`):

| Code | Light | Meaning |
|---|---|---|
| `GRID_REPHASED` | red | barlines re-anchored here (suspected meter change) |
| `GRID_ODD_BAR` | red | a short or long bar was written here (tempo-segment start, between two stretches of even downbeats, or at the edge of a manifest `tempo_fold` or `meter_holds` range) |
| `GRID_LOW_EVIDENCE` | red or yellow | see minimum grid evidence |
| `GRID_DOWNBEAT_MISMATCH` | yellow | Beat This downbeats do not fall on the barlines |
| `GRID_ODD_DETECTED_BAR` | yellow | Beat This counted a different number of beats in one bar nearby |
| `GRID_DOWNBEAT_EXCURSION` | yellow | downbeats moved for a few bars and came back |
| `GRID_FOLDED` | yellow | a 2x/3x/half/third run was refolded |
| `GRID_TEMPO_SEGMENT` | yellow | a sustained tempo different from the main one |
| `GRID_MANIFEST` | yellow | a manifest meter change |
| `GRID_BEAT_RESIDUAL` | yellow | detected beats sit on average more than 30 ms off the grid |
| `GRID_NO_EVIDENCE` | yellow | no detected beat in the section (grid extrapolated) |

Hint codes: lead `LEAD_OCTAVE_JUMP` (a bar's median pitch, as written, 7+ semitones from the median of the up to four
bars on each side), `LEAD_OFFPITCH` (GAME pitch on average more than 22 cents off a semitone), `LEAD_SEED_UNSTABLE` (the two GAME seeds disagree, mean > 0.4),
`LEAD_TRACKERS_DISAGREE` (GAME vs mabi-ear tracker, mean > 0.7), `LEAD_FROM_INSTRUMENT`, and with `--salience` only
`LEAD_TWO_VOICES_EXPERIMENTAL`; bass `BASS_UNTRACKED` (2+ bars that sound but where most of the pitch
could not be read: the stem is loud in more than half of the bar and under 35 % of the loud frames carry a pitch; such a bar
can still hold notes), `BASS_REPEATS_SPLIT` (2+ kept repeats: two notes in a row tracked on one pitch, also when one is now written an
octave away), `BASS_ONE_PITCH_RUN`, `BASS_LOW_NOTES` (30 %+ of notes at or below B1),
`BASS_OCTAVE_AMBIGUOUS` (40 %+ of the notes are in doubt; one that is on the count only because `bass-octave` moved it, tag
`OCTAVE_MOVED_ONLY`, raises no warning: `amb_moved` of `amb` in `per_bar.bass[]`); drums `DRUMS_BLEED` (pitched bleed in the drum stem: check snare and hat),
`SNARE_DENSE` (more than one snare per beat), `HAT_DENSE` (more hats than cells), `KICK_LOW_CONF` / `SNARE_LOW_CONF` /
`HAT_LOW_CONF` (mean confidence under 0.5); chords `CHORDS_LOW_CONF` (mean confidence under 0.3),
`CHORDS_MOSTLY_NONE` (more than half the beats without a chord). `LEAD_STEREO_CANCEL`, `BASS_STEREO_CANCEL`,
`CHORDS_STEREO_CANCEL`: in a bar of the section the mean of left and right, which the trackers read, is more than **12 dB**
below the channels (about a quarter of the amplitude is left) in some semitone band for about 0.1 s or longer, so notes may
be missing or weak. Not set when more than half of the song's bars lose that much (see `roles.<role>.stereo.ask`).

## Questions

`questions` (md section "들어 볼 사람에게 묻기") always starts with the standing question `two_voices_standing` (is
there a passage where two people sing different notes? answer with `lead.voice`). Then `grid_evidence` when the grid
evidence is insufficient, then one question per claim, in this order: `grid` (first beat of the bar), `grid` (tempo),
`octave`, `bass_repeat`, `bass_low` (pitch not read), `bass_low` (notes at or below B1), `drums` (bleed), `drums` (snare
dense), `drums` (hat dense), `chords`, `stereo` (lead, bass, chords), and last `lead_alternatives` (see
[Detectors](detectors.md)). A `kind` can
come more than once; `codes` tells them apart. The codes that raise a question are `GRID_REPHASED`, `GRID_ODD_BAR`,
`GRID_DOWNBEAT_MISMATCH`, `GRID_ODD_DETECTED_BAR`, `GRID_TEMPO_SEGMENT`, `GRID_DOWNBEAT_EXCURSION`,
`LEAD_OCTAVE_JUMP`, `BASS_REPEATS_SPLIT`, `BASS_ONE_PITCH_RUN`, `BASS_UNTRACKED`, `BASS_LOW_NOTES`, `DRUMS_BLEED`,
`SNARE_DENSE`, `HAT_DENSE`, `CHORDS_LOW_CONF` and the three `..._STEREO_CANCEL`.

```text
3. 멜로디가 주변 몇 마디의 보통 음높이보다 훨씬 높거나 낮게 잡혔습니다. 원곡에서도 그만큼 높거나 낮게 들리나요?
   - 구간: 12마디(0:22부터 0:24), 30–31마디(0:58부터 1:02), 47마디(1:32부터 1:34) 외 2곳(전체 7마디)
   - 에이전트용: lead의 옥타브를 확인하는 질문입니다. 그렇지 않다는 답이면 매니페스트 lead.octave에 ...
```

- **The sentence** (JSON `text`) is for the listener: pass it on as it is. It says only what its code guarantees.
- **`구간:`** is where to listen: at most three bar ranges with their times in the recording (start rounded down, end
  up), the rest counted ("외 2곳(전체 7마디)": two more ranges, seven bars in all ranges together). The JSON holds every
  range: `bars`, and `times` = `[[start, end], ...]` in seconds, parallel to it. A question about the whole song has no
  such line. Grid, lead, bass and stereo questions name **every bar the sentence is true of** (a repeated bass note: the
  bars of both notes), also in sections without the code: a section's code only decides whether the question is asked.
  Drums questions, and the one on uncertain chords, name whole sections, because their codes are measured per section. A
  drums range whose own hits contradict the question is left out; its code stays in the section.
- **Bass places without a question**: when no section reaches a hint's limit, the bass summary names the bars after
  "아래에서 따로 묻지 않은 곳:" (JSON `roles.bass.not_asked`: `code`, `bars`, `times`).
- **Bass notes the game cannot sound**: when the draft holds notes below D1, a line under the bass counts them and names every
  bar with its time (JSON `roles.bass.below_game`: `lowest`, `notes`, `bars`, `times`; always present). The draft does not move them: when
  arranging raise them by octaves until they are at D1 or above ([Continuing](continuing.md)).
- **After a manifest** the questions and the lists leave out what it settled: bass notes given a pitch or dropped, bars in
  `bass.repeats`, the lead notes and muted bars it names. The counts of the bass line still describe the notes as written.
- **`에이전트용:`** (JSON `agent`) stands under every question and says what takes the answer. Act on it, do not read it
  out. The manifest has no drum key: drum answers go to `--drums-snare all`, `--drums-ghosts` or `--drums-side-stick none`
  (each for the whole song), or into the score.
- **Left and right that cancel**: no error, a place to listen to. Ask with **earphones**; one speaker cancels the sound
  again. Missing notes are written in the score later. If the ear cannot decide, save each channel of the original as a
  mono file, run the tool on both and compare those bars. More than half of the song's bars: no question, but a "곡 전체:"
  sentence under that role's line. "확인하지 못했습니다" means not measured at 12 dB, not that there is no such place.
  - The report asks about bars that lose more than 12 dB. The sentence for the listener says so in words ("서로 크게
    지워진"); the `에이전트용:` line under it and the JSON (`roles.<role>.stereo.ask.loss_db`) carry the number.
  - The question, or that sentence, also gives a share: of all the energy measured for this role before left and right are
    averaged, how much lies in the moments and bands that cancel. It is not the energy lost, and it is a share of that
    role's sound, not of the song. It is given even when it is tiny ("0.1% 미만"). Where only the reading of the whole stem
    in seconds names a bar (a short sound that sits on a barline), the share is that of the whole stem and the sentence says
    so.
  - *It can miss a note.* A loss of about 11 dB can weaken a note without raising this question. Bars that lose 6 to 12 dB
    are not asked about: where a note seems to be missing, look at them in `roles.<role>.stereo.bars`.
  - *It can name a place where nothing is lost to the ear.* The measure looks at one separated stem, which can be so quiet
    there (more than 40 dB under the whole recording) that its loss is inaudible in the song. "I hear nothing missing" is a
    good answer.
  - 12 dB is a limit on the size of the loss, chosen to keep the question short enough to answer. That the bars it names are
    the ones where a note is really missing has not been checked by listening.
  - A recording that cancels as a whole (`input.mean_loss_db`) has one line "좌우 상쇄: ..." under "입력": how much is left,
    and the advice to save one side alone as a mono file, or to invert the phase of one channel, and run again with that file.

## Excerpt order

1. The first range of each question that names bars. One cut may serve several questions. With too few cuts, the choice
   leaves the fewest questions without one, earlier questions first. A range longer than 14 s is cut from its start
   ("앞부분만"); the other ranges are heard in the original at the times given.
2. What is left of `--excerpts` goes to sections whose grid light is not green or that carry a question code: by grid
   light (red first), the strongest grid code's tier (re-phase / odd bar, then tempo segment / refold / manifest meter,
   then downbeat alarms, then residual / missing evidence), barline confidence (lower first), then the number of grid
   codes and of question hints.

The md gives each excerpt its question numbers and ends with "발췌가 없는 질문: 3, 4. ..." for those without one: raise
`--excerpts` (at most 12), or play the original at those times. The cuts follow the questions: another set of questions
changes how many cuts there are and where they lie; the default maximum is four.

## `draft_report.json`

Top-level keys: `schema` (`punchstrip-draft/report-1`), `tool`, `created`, `input` (`name`, `sha256_16`,
`duration_sec`, `decoder`, `sample_rate`, `bandwidth_hz`, and `mean_loss_db` only when it is -6 or lower: power of the channel
mean over the mean power of the channels, whole recording, in dB: 0 = the same sound in both, -3 = unrelated or one side
only, -60 = inverted), `outputs` (`midi`, `tempo_bpm`, `tpq`, `time_signatures`,
`tracks` with note counts, `bars`, `tempo_check`), `grid` (tempo, measured `quarter_bpm`, meter, `bar1_sec`,
`n_bars`, `cell_ticks`, `segments` (`follows_downbeats: true` = this piece of tempo was laid on the detected downbeats), `events`, `downbeat_agreement`, `subdivision`, `minimum_evidence`, `bars` with
start/end seconds, cells, ticks and time signature), `roles` (`lead`, `lead_alt`, `bass`, `drums`, `chords` summaries),
`skipped`, `headline`, `sections`, `questions` (`kind`, `bars`, `times`, `codes`, `text`, `agent`;
`lead_alternatives` also `where`, its line of places as printed), `excerpts` (`file`, `bars`, `start_sec`,
`end_sec`, `channels` 1 or 2, `codes`, `questions` = numbers as printed whose first range is all in the cut,
`questions_in_part` = it is longer than the cut), `manifest`, `limits`, `timing`, `per_bar`.

`manifest` has `applied`, `grid_changed`, `bar_numbers` and:
- `log`: what was applied: every `grid` entry, the `reviewed` ranges, then the edits of notes.
- `no_effect` (only when there are any): the `tempo_fold` entries that change no bar, each with `entry`, `bars`, `factor`,
  `detail`, `ko`. They are not in `log` and do not count for `grid_changed`.
- `tempo` (only with `grid.tempo_bpm`): `given_bpm` from the manifest, `measured_bpm` in the recording (the full value; texts
  show as many places as it takes to round to `midi_bpm`), `midi_bpm` written to `roles.mid` (the measured one, rounded).
- `base_grid` (only where the recording has no automatic grid): the `entries` whose grid `tempo_fold` and `meter_holds` count
  their bars on, its number of `bars`, and `name_ko`. A run with these entries alone gives the same bar numbers.

Each section has `bars`, `start_sec`, `end_sec`, `lights.grid`, `sounding` (per role: does a note of `roles.mid` sound
here, one held over from the section before included), `notes_written` (per role: the notes that start here),
`hints` (codes per role), `codes` (all), `grid_evidence` (`downbeat_share` = share of bars whose barline has a
Beat This downbeat within 70 ms, `bars_with_downbeat`, `beat_residual_ms`), per-role measures (`drums.raw_hits` = hits
as heard, `drums.kept_hits` = hits left after the detectors and the snare filter, on which the drum codes and questions
rest; ghosts and side sticks count as snare, ride as hat), and `base_bars` (the bar numbers of this section on the automatic grid, or on `manifest.base_grid` where there is none)
when the manifest changed the grid. In
`per_bar.lead[]`, `raw_onsets` counts the notes heard in the bar and `notes` the notes written there; in
`per_bar.bass[]`, `repeats` counts the later notes of kept same-pitch pairs (their sum is `roles.bass.repeats_kept`;
`repeats_octave_apart` = those now written octaves apart) and `repeat_pair` is true in every bar that belongs to one.
`per_bar.lead[].median_pitch` is the value the octave check judged: in a bar a detector or the manifest edited, that of
the notes written there now, missing when none is left. **Readers of older reports**: `drums.raw_hits` used to hold what
`kept_hits` holds now.

`roles.lead`, `roles.bass` and `roles.chords` have `stereo`: `measured` (`false` with a `reason` = not known), `stem`,
`role_left_out`; when measured `bars` (empty = nothing cancels), `bars_total`, `whole_song` (more than half of the song's bars
are left open; when none is open, more than half cancel), and with bars `code`, `times`, `affected_pct`, `strongest` (note
names), `per_bar`, `unresolved_bars` (those of `bars` in which the role was read from the mean of left and right only; absent
when there are none) and, when the role's tool says what it did there, `handled`: `warned` (it read the mean), `per_channel` or
`pooled` (it read both channels; such a role gets a line and no question). The lead of GAME has no `handled`: GAME reads the
mean.
- All these are what loses more than 6 dB: detail, never asked about. `ask` holds the same fields (without `code`) at the
  limit the report asks from, `loss_db` -12.0; it is always present, with its own `measured` and `reason`. The question
  names `ask.unresolved_bars`, unless `ask.whole_song`.
- `affected_pct` = the energy that the affected bands and moments hold before the channels are averaged, in percent of all
  energy measured for the role: rounded to 0.1 here (null when only the bass tool's seconds name the bars), in full in
  `ask`. `ask.affected_pct_of` = what it is a share of: `bars` (the song's bars) or `stem` (the whole stem: the reading in
  seconds named a bar that the reading of the bars did not).
- Only `ask` decides the question. `per_bar` lists up to 40 grid detections ranked by affected energy, with up to four bands
  per bar. Start from `bars` (every bar over 6 dB) and `ask.unresolved_bars` (every bar the question means).
- **Readers of older reports**: the question used to follow `bars` and `whole_song`; it follows `ask.unresolved_bars` and
  `ask.whole_song` now.

In the md table
`·` marks a section where `roles.mid` has no sound of that role (hints can follow it) and `–` means no hints.

Grid event `type`s: `rephase`, `odd_bar`, `downbeat_mismatch`, `odd_detected_bar`, `downbeat_excursion`, `tempo_fold`,
`tempo_segment`, `segment_boundary`, `manifest_meter`, `manifest_tempo_level`, `manifest_tempo`,
`manifest_tempo_meter` (the meter was chosen to fit `grid.tempo_bpm`), `manifest_tempo_fold` (`bar` to `bar_end` are exactly
the bars of the range in the new grid), `manifest_hold` (`downbeats_off`, 3 or more, downbeats in a row lie 0.3 beat or more
beside the barlines of a `meter_holds` range, so it may hold a bar too many or too few; no code and no question of its own:
`GRID_DOWNBEAT_MISMATCH` asks about those bars). The md renders each one as a Korean sentence.
