# Replies, units and conventions

Part of the agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File names such as
`bridge/README.md` are relative to the install folder.


## Replies

- **Bridge, compact by default**: tools whose reply grows with the piece return counts, one line per track, the
  worst measures first and a human-readable `text`. What was left out is listed in `omitted` with how to get it
  (nothing is cut silently). `detail: true` returns the full structure; `out_json` (a local `.json` path, same path
  rules, `FILE_EXISTS` unless `overwrite: true`) writes it to a file and the reply adds `out_json` and
  `out_json_bytes`. `out_json` (and `overwrite`) is checked before the tool does anything, down to whether a file can
  be created in that folder, so a refused path changes nothing. If the write itself fails afterwards (disk full, a
  file locked by another program), the `IO_ERROR` says that the tool's change was applied and carries the reply in
  `details.reply`; the file is written whole or not at all. Applies to `reference_load` and `reference_info` (warning messages: one of every kind first, 20 in all;
  suspicious measures: the 20 with the rarest reasons, every measure number per reason in `suspicious_where`),
  `reference_notes` (200 notes), `reference_chords` (96 beats), `reference_voice_draft` (400 notes) — with
  `detail: true` and no limit argument these three give 400 notes, every beat and 2000 notes — `compare`
  (20 `problem_measures`; track lists of 4 or more written as ranges such as `"1-24"`), `compare_suggest_mapping`
  (2 candidates), `score_stats` and `score_mml` without `track`, `score_audit` (25 findings), `score_profile`,
  `score_finalize`, `score_copy_range`, `instruments` (one line per instrument; `program` for one). `score_notes` takes
  `max` (150) and `out_json`. Default replies of a 24-track, 162-measure piece stay under 25,000 characters;
  `compare` and `compare_suggest_mapping` stay under it for any score and mapping by leaving out whole fields, named
  in `omitted`.
- Errors: `isError: true` with `{"error": "<CODE>", "message": "...", "details": {...}}`. Unknown arguments are
  `BAD_ARGUMENT` in both servers. A bridge call that ends in an error changed nothing (score, mapping, snapshot list) and leaves no snapshot file;
  the one exception is an `IO_ERROR` with `applied: true` (the change was made, its `out_json` was not written).
- **Snapshots**: the reply of a call that took one names its file, `snapshot.path` or `snapshot_path`. The numbers for `restore`
  end with the server; the files stay and open with `project_open`.
- **mabi-ear**: analysis tools write JSON (and Markdown) files into the output folder (`out_dir`, `name`) and reply
  `{"ok": true, "out_path", "summary_text", "summary"}`; stem tools take an optional `out_json` instead (without it
  the full `result` is in the reply). An output folder at or below an input's folder is `PROTECTED_PATH`;
  `details.use` names one that works.

## Units and conventions (bridge)

- Ticks: quarter note = 96; positions and lengths on the 6-tick grid, or the 16-tick triplet grid from the measure
  start (`align: true` snaps to 6). Position `"measure:beat:tick"` from 1. Length in ticks or MML (`"4"`, `"8."`,
  `"4&16"`). Pitch: MIDI number (60 = C4) or name (`"F#4"`). Velocity 0–15 (default 8). Tracks from 1; parts
  `melody`, `chord1`, `chord2`, `song`.
- **Written vs. sounding pitch**: many instruments sound an octave or more away from the written note, and not always
  higher. +2 octaves: violin, cello, tuned violin/cello, xylophone, female voices 90–94, female chorus 110, female
  microphone 121. +1: lyre, piano, harp, festival whistle/flute, tuned flute/whistle, male voices 80–84, male chorus
  100, male microphone 120. As written: lute, ukulele, mandolin, whistle, roncadora, flute, chalumeau, tuba,
  festival lute/ukulele/mandolin. Split: electric guitar 20 and gayageum 28 sound +2 octaves up to written D#4 and
  −2 octaves from E4 (a different timbre set); bass 29 sounds +1 up to G3, is **silent** on G#3–C#4 and −3 from D4;
  its lowest sounding note is D1 (MIDI 26), so raise lower bass notes of a recording an octave.
  Bottles and handbells play fixed notes. **When copying pitches from a recording or MIDI, pass
  `pitch_mode: "sounding"`** (`score_put_notes`, `score_replace_range`); `instruments` shows each instrument's table.
  Written notes outside an instrument's audible window are `silent` (`silent_note` warning). The table was measured
  on renders, not in the game client.
- **Character limits**: rank 1 by default (`rank`). `song_included` = the rank table as is (rank 1: melody 1200,
  chord1 800, chord2 500, song 1200); `song_excluded` = each part's limit plus melody/3 (rank 1: 1600, 1200, 900) and
  no song part. The default rule of a track: its `track_set` `song_rule`; else `song_included` for voice,
  microphone and chorus instruments (types V and C, which play only the song part); else the project's rule
  (`project_new` `song_rule`, default `song_excluded`). An instrument track whose song part holds notes (through a
  chorus `song_program`) is therefore judged `song_excluded` and flagged until you set `song_rule` with `track_set`.
  `score_profile` alone picks the rule from whether the song part holds notes. `song_rule: "song_excluded"` on a
  voice/microphone/chorus track gives the warning `song_rule_voice`. `song_program` accepts chorus 100 and 110 only.
- In-game floors and limits (from the server instructions): hi-hat/ride at v9 or lower is inaudible in game (use
  v15); piano accompaniment v8–10, solo v12–15; female microphone lead about v12, harmony at least v9; a microphone
  note longer than 3 s is cut (keep 2.75 s or less); two parts of one track on the same pitch at the same time cut
  each other (`unison_clash`; a render cannot show it).
- **What to do with a `score_audit` finding**: `fix_tool` names the tool. `unison_clash`: when both notes start together
  (`same_start`), delete one; when the second is struck while the first still sounds (`retrigger`), keep both and
  shorten the earlier one (`score_edit_notes`, `set.len`); on percussion it can usually stay. `score_stats` lists up to 10 examples, at least one of each kind that occurs. `mic_note_too_long`: the
  same with a `len` of 2.75 s or less. `note_outlasts_sound`: the instrument falls silent (`sounds_sec`) before the note ends:
  split the note where the sound has to go on, else shorten it. `signature_misfit`, `tuning_note_misfit`: set the pitches in
  `expected` with `score_edit_notes` (`change_finalized: true` in a finished score). When `expected_part` is not the part of the
  notes, or `expected` is empty: [what to do](correcting-and-finishing.md#editing-a-finalized-score). `stray_note`: listen first, then
  delete only the ticks that are not needed. The short reply lists 3 places per finding, `detail: true` lists `examples`
  of them (10, up to 50).
