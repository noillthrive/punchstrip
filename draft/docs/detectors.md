# Detectors (`--no-try`)

Part of the punchstrip-draft agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File and folder names are
relative to the `draft` folder unless stated otherwise; `<punchstrip>` is the folder punchstrip was unpacked to.

**All six detectors are on by default in the draft.** A song where one of them hurts switches it off with
`--no-try <name>`. The drum and bass rules live in mabi-ear (`analysis/mabiear/detect.py`, whose module text gives every
threshold), the lead rules in `punchstrip_draft/lead.py`. mabi-ear's `stem_drum_hits` and `stem_bass_notes` tools keep
their own default: they run a detector only when their `detectors` argument names it.

| Name | Repairs | Changes | Needs |
|---|---|---|---|
| `hats` | open hats (the long "tss") written as closed: the default decay test stops at the next hat | closed hat -> open hat; drops a weak closed hat on an off-eighth 16th that is only the open hat's ring, but keeps a distinct second attack there (the hat closing, which the game needs to make the open hat short: the stereo high band rises >= 10 dB from its 40-10 ms valley to within 4 dB of the peak of the previous high-band hit (hat, ride or crash), no snare, kick, crash or ride on it); a bar that lost at least 3 hats this way and has no closed or open hat left is named in the report for listening, and nothing is put back | stereo drum stem |
| `crash` | crashes over a busy kit missed or written as hats / ride | hat or ride -> crash where the stereo 6-16 kHz level stays high for 40-430 ms after the hit, the hit carries a wash of its own (its own cymbal level, the median over 20-150 ms, at most 6 dB under its own 40-430 ms floor, whatever the song's default crashes) and that level is no more than 12 dB under the song's clear crashes (the 75th percentile of the default crashes' own level, never under -4 dB); the velocity follows that level (108 at full strength, 108 x 10^(dB/40) under it, so 54 at the cut-off); when the hit's wash clearly begins later at another hit (a rise of 6 dB or more 60-350 ms after it, to 4 dB or more over the hit's own level before the rise, another hit within 35 ms of the rise), the hit stays and a crash goes on that hit, as strong as the weaker of the wash's 20-150 ms level against the clear crashes and its 40-430 ms floor against theirs (never under -7 dB), so a short wash is a quiet crash, and never louder than a snare or kick written to `roles.mid` on that tick (the quietest of them, for every wash that adds a crash there, in any order; on any other tick it keeps the wash's velocity); one crash per tick: on a crash already there nothing is added and the louder velocity is kept (a crash the default found or promoted is raised to the wash's own velocity, uncapped); ties at one second go to a crash, then a snare or kick, then the rest | stereo drum stem |
| `bass` | very low re-struck notes left unvoiced by the pitch tracker (gaps, or one long note) | adds one-cell notes at B1 or lower on empty cells, only in bars where the tracker voiced under half the loud frames; the previous note stops there | — |
| `bass-octave` | low notes (B2 or lower) written an octave off | **up** (tag `OCTAVE_RAISED`), in any bar: a note whose third partial is missing between its second and fourth, unless its fifth or a strong first partial speaks for the written pitch; a tone without upper partials cannot be read and stays. **Down** (tag `OCTAVE_LOWERED`), only notes from B1 to B2 in the same poorly tracked bars: a note whose waveform repeats more clearly at twice the period, or one that reads as the second partial of a low note whose first is nearly gone; a note that only leans that way follows a lowered note of the same pitch right next to it. Never down: a note whose lower octave has no third partial while the written pitch's own third is there. Left as written and listed for review: a note that may have been read on the third partial of a note an octave and a fifth lower (tag `THIRD_HARMONIC_SUSPECT`, its bar and beat in the report), and one right after a lowered note of the same pitch that repeats at both periods (tag `OCTAVE_HIGH_SUSPECT`), because a true high note reads the same. A note shorter than 66 ms gets no test. The measures: the module text of `analysis/mabiear/detect.py`; where a note's test window ends in the draft: `punchstrip_draft/bass.py` | — |
| `lead-low` | lead notes far below the rest of the song, which GAME sometimes writes where a voice speaks, whispers or breathes | drops a lead note more than 12 semitones under the median pitch of the song's lead when the second tracker's notes of its pitch class (any octave) cover less than 30 % of it; every other note stays as it was; runs before the manifest edits | the GAME lead of a sung track and notes from the second tracker; otherwise it does not run and the report says nothing |
| `lead-alternatives` | nothing by itself: it lists where the sung line can be read another way | no note. GAME reads the vocal stem once more at a finer cut, and the places where that and the second tracker have something the written lead does not become the last question of the report | the same; otherwise there is no extra run and no list |

- **When to switch one off**: the user hears one of the losses in the README list "켜 두면 나빠질 수 있는 점" (a closed
  hat written as an open hat, a loud ride written as a crash, a short bass note where the bass rests, a correct low
  note moved an octave), or prefers the run with `--no-try <name>` after listening to both. Listen before deciding.
- **Suggestions**: a `제안:` line in the top summary of `draft_report.md` appears only for a detector that `--no-try`
  switched off and that would change at least 8 hits or notes and 5 % of its class (for `crash`: at least 4 crashes
  and more than the default found). It names the detector and says to run without the `--no-try` that switched it
  off (`--try` cannot switch a name back on while `--no-try` names it or `all`). One development song showed the
  `hats` sign while `hats` cost it 0.007 hat F. The two lead detectors have no suggestion: switched off, the report is
  silent about them.
- **How**: `--no-try hats` (or another name, or a comma list) switches those off and keeps the rest.
  `--no-try bass` leaves out only the notes this detector adds on empty cells; the weak notes of mabi-ear's second look
  ([bass pitch](how-it-works.md)) stay: take a wrong one out with `bass.drop`.
  `--no-try hats,crash,bass-octave,lead-low,lead-alternatives` leaves only `bass` on. `--no-try all` turns
  everything off, even with `--try all`. In Python, `Options().try_detectors` is the final selection (default
  `detectors.DEFAULT_ON`, all six). Pass `Options(try_detectors=())` to turn everything off.
- **Mono or narrow stereo**: `hats` and `crash` use the stereo difference of the drum stem. When it is missing or more
  than 20 dB under the mono high band, they change nothing, and since both are on by default every such song gets
  one plain line under `켠 검출기`: `hats, crash: 드럼이 모노로 녹음된 곡이라 좌우 차이를 들을 수 없어 그대로
  두었습니다` (narrow: `드럼 소리가 모노이거나 좌우 폭이 아주 좁은 곡이라 ...`; a one-channel recording lands here,
  its separated drum stem measured -39.9 dB). It is a note, not a failure, and needs no `--no-try`.
  A missing verdict list, missing stereo information or a failed drums stage still reads `검출을 건너뛰었습니다
  (<reason>)`.
- **Cost**: `lead-alternatives` costs one more GAME run (stage `game_fine`, see [Measured accuracy](accuracy-and-limits.md#measured-accuracy)),
  cached like the other two and independent of the grid and the manifest. The others cost nothing: the drum and bass
  verdicts are computed on every run (they feed the suggestion), and no stage's cache key depends on the selection. A second
  run with another `--no-try` reuses the cache.
- **When the report names emptied bars**: after the `hats` changes, `켠 검출기` can carry the line
  `hats: 심벌의 여운으로 읽은 하이햇을 빼고 나니 하이햇이 남지 않은 마디가 N곳 있습니다. 원곡의 그 마디를 들어 보고, 하이햇이 이어지면 들리는 대로 직접 넣어 주세요: 12마디(0:22), 47마디(1:32)`
  (at most 12 bars named, each with the time it starts, the rest as `외 N곳`). `hats` removed at least 3 hats from each
  of those bars as a cymbal's ring and no closed or open hat is left there; a ride or a crash left in the bar is not a
  hat left, so such a bar is named too. Play the original at those bars to the user and ask whether hats run on and
  where they fall, then write what they hear. Do not put the removed hits back and do not run `--no-try hats` to fill
  the bar: in the one bar judged by ear the removed off-beat hits were wrong and open hats on the beats were right.
  Leave the bar as it is when the user hears no hats. In `draft_report.json` the same list is
  `roles.drums.detectors.hats.emptied_bars`, entries `{"bar", "sec", "removed"}` (the bar number of the notes and its
  start; `removed` counts hits, as `changed.removed` does); it is `[]` when `hats` is off, the stem has no usable stereo
  or the verdicts are missing, and there is no `would_*` count for it. Measured on two songs: 0 of 102 and 4 of 176 bars
  named; of the four, a human transcription has open hats on the beats in three and only crashes in the fourth.
- **When the report lists bass notes to check** (`THIRD_HARMONIC_SUSPECT`, `OCTAVE_HIGH_SUSPECT`): play the original at
  the time given. If the bass is lower than written, give `bass.replace` the note's `pos` and its `if_lower` pitch; if it is
  right, give it the pitch it has: either way the note leaves the list. A
  third-partial suspect is usually wrong as written: 13 were listed on the six development songs, and the transcription
  has the pitch 19 semitones lower for 11 of them and a pitch a semitone from that for the other two. They are not moved
  because a true note over a quiet bass note a twelfth below it can pass the same test (25-50 % of such synthetic tones).
- **When the report names bars that lost lead notes**: `켠 검출기` can carry
  `lead-low: 멜로디의 다른 음보다 훨씬 낮은 음 3개를 뺐습니다. ... 알려 주세요: 5마디(0:09), 30마디(0:58)` (at most 12 bars;
  `lead-low: 뺀 음 0개` when none). Play the original there. If the singer really goes that low, put the note back with
  `lead.replace` at its `pos`; `--no-try lead-low` keeps them all. The notes are in `roles.lead.detectors` (only when it
  ran): `lead-low.removed_at` has `pos`, `bar`, `beat`, `sec`, `length_sec`, `pitch` and `name` of each, `put_back` counts
  those a manifest restored. A note also named by `lead.drop`, or in a muted bar, leaves `removed_at`; `removed` still counts it.
- **Another reading of the sung line** (`lead-alternatives`): the lead is GAME's reading; where the second tracker differs,
  GAME is right more often (131 times against 42, neither 103), so nothing is replaced and a person decides. Kinds:
  `step` (both other readings have the same other pitch, at most 4 semitones away, inside a written note), `reading`
  (GAME's pitch is 0.3 of a semitone or more off and the tracker has another pitch class over a quarter of the note),
  `rest` (both have the same note where the lead rests), `end` (the finer cut stops about four grid cells or more before
  the written end).
  - The `구간:` line names at most 12 places as `47마디(1:32) A4→A4·G4` (written → heard; `쉼표→D4` for a rest,
    `A4→더 짧은 A4` for an early end), those with only `reading` last, the rest as `외 N곳`.
  - **Change only what the listener confirms.** Where only the pitch of one note differs, `lead.replace` takes its `pos`
    and the pitch heard. A `step`, `rest` or `end` is corrected in the score after the import. A note settled by
    `lead.replace` or `lead.voice`, and a rest made by `lead.drop` or `mute`, is not asked about again.
  - `roles.lead.alternatives` = `{"entries": [...]}`, or `{"problem": "..."}` when the extra run failed; absent when it did
    not run. Entry: `kinds`, `pos`, `bar`, `beat`, `sec`, `written` (`pitch`, `name`, `length_sec`, `cells`; null for a
    rest), `heard` (the same fields, `sec`, and `source`: `tracker` or `fine_cut`).
- **Compare before and after**: run twice into two `--out` folders (same `--cache-dir`), the default and the default
  with `--no-try <name>`, listen to both `roles.mid` and read `draft_report.md`. When any detectors are enabled,
  `켠 검출기` lists their changes or explains why they were skipped; when they are default ones its label also says so
  once and names the switch (`- 켠 검출기 (처음부터 켜짐, 끄려면 --no-try 이름): hats: ...; crash: ...; bass: 더한 음 N개; bass-octave: ...`).
- **Detector fields in `draft_report.json`**: `try` gives `default_on`, the final selection `on`, `lines_ko` and
  `suggestions_ko`. Each drum and bass detector has `ran` and `sign`; its `would_*` counts describe candidate changes even
  when it is off, while `lowered`, `raised`, `followed_late`, `listed_19` and `listed_12` are 0 then.
  - `roles.drums.detectors`: `hats` has `changed`, `emptied_bars` and `would_change`; `crash` has `changed` and
    `would_add`. Under `changed`, `late_wash->crash` counts the crashes added where a later wash begins and
    `late_wash_on_crash` the later washes on a crash already there (no second hit, not in `would_add`).
  - `roles.bass.detectors`: `bass` has `added` and `would_add`; `bass-octave` has `lowered`, `would_lower`, `raised`, `would_raise`,
    `followed_late` / `would_follow_late` (of those, the notes that followed through the later test window), `listed_19` /
    `would_list_19` with `listed_19_at` (`pos`, `bar`, `beat`, `sec`, `pitch`, `if_lower`: the pitch 19 semitones lower) for the
    possible third-partial readings, and `listed_12` / `would_list_12` with `listed_12_at` (`if_lower`: an octave lower)
    for the notes left as written right after a lowered one.
  - In mabi-ear's results a drum hit's `would` has `crash_db` (the level of its wash against the song's clear crashes) and,
    when the wash begins at a later hit, `crash_at`, the second of that hit (the draft takes the hit within 1 ms, else the
    nearest within 35 ms). The octave rows of the `bass_detect` stage have `lean` and, from the test 60 ms later,
    `lean_late`, and from the partials `higher` (up), `low_body` (down) and `low_refuted` (never down); a note reads the row with its own onset and pitch.
- **Where the hat slot comes from**: mabi-ear reads "on / off the eighth" on its single-tempo grid, which drifts where
  the recording's tempo moves (on a 200 BPM rock song it put most on-beat hats off the eighths). Each hit carries
  the verdict for both slots and the draft picks by its own bars.

Measured on six development songs, each drum and bass detector alone against all detectors off (F of `roles.mid` against the truth;
kick, snare and lead never change):

| Detector | Gains | Losses (worst) |
|---|---|---|
| `hats` | hat F +0.006 to +0.110 on 5 songs; open-hat F 0.19 -> 0.71 and 0.06 -> 0.32 (the two songs with open-hat truth) | hat F -0.007 on one song |
| `crash` | crash F 0.17 -> 0.28 and 0.47 -> 0.64 (the two songs with crash truth) | hat F -0.004 |
| `bass` | bass F +0.12, +0.12, +0.06 on three songs (exact pitch, or pitch class where the truth has no octave) | bass F -0.009 |
| `bass-octave` | exact-pitch bass F +0.12 and +0.04 on two songs | exact bass F -0.003 |

No detector cost any development song more than 0.02 F on any role. The bass figures on this page were measured
without upward corrections and without mabi-ear's second look; what these change is in
[Measured accuracy](accuracy-and-limits.md#measured-accuracy).

The lead detectors were measured on seven songs with a human MIDI, all seven also used to choose the rules:

- `lead-low` drops 5 notes on three songs. Two lie in bars where the human wrote a melody and are not in it; three lie in
  bars without one, so nothing can be said about them. Pitch-class F 0.6832 -> 0.6839 and 0.7571 -> 0.7581, unchanged on
  five songs, no matched note lost. A limit of 9 semitones already dropped 2 notes the human wrote.
- `lead-alternatives` lists 308 places (`reading` 246, `step` 61, `rest` 8, `end` 5; a place can have two kinds). In bars
  where the human wrote a melody there are 288, and the human MIDI confirms 53 of them (18 %). `roles.mid` is
  byte-identical with the list on and off.
- On a song the tool had not seen: `lead-low` dropped 6 of 368 lead notes, all six wrong, and 25 places were listed. Of
  ten places an independent check corrected, 7 were on the list, one was mended by `lead-low` and two were missing.

The four drum and bass detectors together against `bass` alone, on the six development songs: hat F better on five (up to
+0.105) and 0.007 worse on one; open-hat F 0.19 -> 0.71 and 0.06 -> 0.32; crash F 0.17 -> 0.29 and 0.47 -> 0.64 (P / R
0.588 / 0.196 and 0.750 / 0.565: a written crash is more often right than wrong, and many are missed); exact bass F
between -0.003 and +0.115, octave errors 146 -> 60 and 44 -> 18 on two songs and within 2 of before on the other four
(211 are left on one song, whose transcription often has the bass in another octave than the stem).

- Crash candidates lie within 9.3 dB of the song's clear crashes or 14.8 dB and more under them; the cut-off is 12 dB.
- A later wash moves the crash to another hit on four of the six songs (14 candidates). Of ten checked, the truth has a
  crash for eight, seven of them at the later hit.
- `bass` alone against no detector on four further songs: pitch-class F 0.478 -> 0.512, 0.740 -> 0.780, 0.143 -> 0.159 and
  0.120 unchanged.

Two songs run for the first time after the rules were fixed, the four drum and bass detectors together against all detectors off
(truth: a full transcription, and a simplified arrangement covering 40 % of its song): bass F +0.03 and +0.04
(pitch class); crash F +0.05 on the first and -0.03 on the second (its truth has few cymbals); hat F -0.002 on the
first (its truth has almost no open hats, so `hats` could not be judged); kick, snare and lead unchanged.
