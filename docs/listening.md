# mabi-ear: comparing with the recording

Part of the agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File names such as
`bridge/README.md` are relative to the install folder.


- Similarity measures closeness to the original, not quality.
- Every tool that takes `align_json` returns `alignment` (confidence, mapping used, repaired beats, doubtful segments,
  `warnings`). Pass its warnings on to the user. With confidence 낮음, listen first whether the measures are the same
  passage of the recording. `align` with `mapping: "auto"` uses the straight line when the path it would pick has low
  confidence (`mapping_decision.path_refused`); if the recording's tempo really changes, align again with
  `mapping: "path"`.
- `excerpt_ab` with `grid`: also pass `render_meta`, so B follows the score's own bars, and `grid.measure_offset: 2` when
  the score has one lead-in measure that the recording has not. `windows[].heard.result` `elsewhere` (with `shift_sec`)
  or `unclear` means that B may start on another beat. An excerpt across a cut of a segmented alignment is refused;
  `details.measures` gives the split to use.
- **Left and right that cancel.** `stem_melody_notes`, `stem_bass_notes`, `stem_chords`, `lead_check`, `chroma_compare` and
  `structure_repeats` listen to the average of left and right. Where that loses more than 6 dB, the reply has a line `경고:
  좌우 상쇄: ...` with measures and note names, and the result a `stereo` block. A note may be missing or weak there: do
  not correct the score from that result in those measures; run the tool on the left and on the right channel as two
  files, or listen. "재지 않았다" (`not_measured`) means unknown. No warning is no proof: blind spots, and the averaging
  tools that do not check, are in `analysis/README.md`.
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
- **"agree" in `lead_check` means that the pitch agrees**, near the middle of the note and in any octave. With
  `source: "stem"` the time is measured too: `doubtful` lists agreeing notes that may be late, early, held too long, struck
  again or begun on another pitch. The reply names up to five places: begin there. Slides (`start_pitch`, the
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
