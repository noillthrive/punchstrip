# mabi-ear: comparing with the recording

Part of the agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File names such as
`bridge/README.md` are relative to the install folder.


- Similarity measures closeness to the original, not quality.
- Every tool that takes `align_json` returns `alignment` (confidence, mapping used, repaired beats, doubtful segments,
  `warnings`). Pass its warnings on to the user. With confidence 낮음, listen first whether the measures are the same
  passage of the recording. `align` with `mapping: "auto"` uses the straight line when the path it would pick has low
  confidence (`mapping_decision.path_refused`); if the recording's tempo really changes, align again with
  `mapping: "path"`.
- **The signature bars.** `align` places no measure that holds the signature only (`lead_in`) and names the first measure of the
  song. `chroma_compare`, `onset_compare`, `richness_compare` and `loudness_compare` do not leave the signature out by
  themselves: pass the `from_measure` that the reply names. `lead_check` and `vocal_agreement` do: they skip the signature and
  tuning notes at the start that `score_notes` marked (`role`), and `marked` in the reply says which. A first measure of the song
  with exactly the signature's pitches and lengths is taken for it: align again with `keep_lead_in: true`, and give `lead_check`
  and `vocal_agreement` `keep_marked: true`. When the reply says that it judged by sound (the render's meta JSON has no
  `lead_in_measures`), render the score again first. `not_placed` lists silent measures before and after the music,
  `extrapolated` measures after it that still sound: listen whether the recording has them.
- **Where the song starts behind a signature.** With `auto` and `path`, `align` runs once with the signature and once without it,
  and keeps the result that lies nearer to where the first measures of the song (up to eight) are heard in the recording. This can
  be wrong: listen to the first measure, with drums that repeat one measure to the first repeat, and to the measures after a change
  of tempo. If the start is known, give it as `first_downbeat_sec` with `measure_offset` = the first measure of the song
  (without `measure_offset` it is taken as the start of the signature). Measured cases: `analysis/README.md`, section 6.
- `excerpt_ab` with `grid`: also pass `render_meta`, so B follows the score's own bars, and `grid.measure_offset: 2` when
  the score has one lead-in measure that the recording has not. `windows[].heard.result` `elsewhere` (with `shift_sec`)
  or `unclear` means that B may start on another beat. An excerpt across a cut of a segmented alignment is refused;
  `details.measures` gives the split to use.
- **Left and right that cancel.** The tools below listen to the average of left and right. Where that loses more than 6 dB, the
  reply has a line `경고: 좌우 상쇄: ...` and the result a `stereo` block. Do not correct the score from that result in those
  places; run the tool on the left and on the right channel as two files, or listen.
  - `stem_melody_notes`, `stem_bass_notes`, `stem_chords`, `lead_check` (default mode), `chroma_compare` and
    `structure_repeats` give measures and note names: a note may be missing or weak there.
  - `align`, `onset_compare`, `richness_compare`, `compare_renders`, `stem_drum_hits` and `downbeat_check` give measures
    (`downbeat_check` seconds) without note names: times, missing attacks, levels and silence there may be the average's and not
    the recording's.
  - `phone_version` (seconds) and `excerpt_ab` (measures) name what their mono file loses: play the original in stereo there
    (`phone: false`).
  - "재지 않았다" (`not_measured`: more than two channels, or damaged samples) means unknown. No warning is no proof: the blind
    spots are in `analysis/README.md`.
- **Damaged samples.** A line `경고: 파일 전체에서 손상된 샘플을 찾았습니다` names the seconds where the file holds values that are no
  sound. They were read as silence, so a note missing there proves nothing. Tell the user.
- **Several calls on one file.** The first call on a recording reads all of it, even for a few measures. Repeated analyses can
  reuse what the server remembers of it and avoid some complete reads (up to 256 MiB kept while it runs, nothing on disk). A tool that
  listens to another pitch range reads it all once more, and `phone_version` reads the whole file on every call. An MP3 or OGG can
  take a little longer than a WAV: its samples are exact only when it is decoded from its beginning, and a call about a later part
  can start there again.
  A file that changed is read anew. Only a change that leaves its size, times and file number as they were is missed: if a reply still
  describes the old content, save the file under a new name or have the user restart the server.
- `excerpt_ab` with `join` is the file for a listener: `join: "only"` writes one file with every pair one after the other,
  `"also"` the separate files too. `summary.joined.pairs` has the start of each side (`A.at`, `B.at`, as `1:05.2`) and of
  every measure (`A.bars`): give the user these times. In every pair B is brought to A's loudness (`b_gain_db`).
  Two versions ([a correction round](correcting-and-finishing.md#correcting-single-notes-bridge)) need the same measure numbers, and no `grid` or
  `align_json`; name two alternatives, such as two instruments, with `a_label` and `b_label`. The file name holds the
  `label`, not the measures: give each round its own (ASCII).
- Compare `onset_compare` F values only between runs of the same version. Its mean leaves out
  measures without an onset in the original.
- Stem tools need stems the user separated (punchstrip separates nothing; punchstrip-draft can).
- `lead_check` on a full mix marks correct notes as wrong where the accompaniment's chord tones are louder than the
  voice: close to 10% of the correct notes in one measured song, about 1% with a vocal stem. Treat mix results as a
  list of suspects; confirm with a vocal stem and a singing transcription (`vocal_agreement`).
- **A chord or accompaniment note**: `lead_check` with `mode: "accompaniment"`, never the default verdict. Per written note it
  says whether the recording has that pitch where the note starts: `supported`, `inconclusive` or `not_measured`. It reads both
  channels and marks a note that the average would lose (`cancellation`). `supported` does not prove the score right: a wrong
  or shifted note often falls on a note or an overtone of another part. The other two do not say that the note was not played.
  With many `inconclusive`, check the time map first. This mode writes `_support.json` and `_support.md`; `detail: true` and the
  arguments for a sung line are `BAD_ARGUMENT` (`details.not_used_in_this_mode`).
- **"agree" in `lead_check` means that the pitch agrees**, near the middle of the note and in any octave. With
  `source: "stem"` the time is measured too: `doubtful` (in `_leadcheck.json`, not in the reply) lists agreeing notes that may be
  late, early, held too long, struck again or begun on another pitch. The reply names up to five places: begin there. Slides (`start_pitch`, the
  voice glides into the note) come first, at most two of them, and the md then opens with the same list, because a slide written as two notes gives a microphone one
  syllable too many: join the two into the note the voice arrives on. "0 wrong" does not close the check: listen to the first
  rows of each kind as well and change only what is heard. No flag is no proof. When `constant_offset_ms` is null, check the time map first. Each flag,
  its limit and what to try: `analysis/README.md`.
- `loudness_compare` after a finished score, when the original has separated stems: render with `split: "track"`,
  then pair tracks and stems (`ours` takes file paths or track numbers from the render meta; several files on one
  side are summed, e.g. guitar + harp against `other.wav`). Level = part LUFS - LUFS of the mix of its own side, so
  render gain and mastering cancel. Without `sections` it reports the whole song and 8-measure windows from
  `from_measure` (pass the first measure after a lead-in bar so windows follow the phrases), merging neighbouring
  windows flagged the same way (when the merged span would read differently, each window is listed on its own).
  Runs are cut on each side where a segmented align file skips or reorders the original, and a mix file that ends
  more than one 400 ms block before the measured span is refused (`BAD_ARGUMENT`). Items of the compact
  `summary.flagged` carry `ranges`. A difference over `threshold_lu` (6) means "listen and decide", never "fix": stems
  are separated by a model and bleed into each other, and the user's ear decides. A side whose part is under the
  gate or `silent_below_lu` (-30) LU under its mix is reported as one-sided silence instead of a number, a part silent on
  both sides in `both_silent`. An empty `flagged` is no all-clear: only `compared_places` of `places` were compared.
