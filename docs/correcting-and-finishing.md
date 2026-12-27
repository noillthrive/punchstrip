# Correcting, fitting, finishing and rendering

Part of the agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File names such as
`bridge/README.md` are relative to the install folder.


## Correcting single notes (bridge)

```text
score_edit_notes {"track": 1, "part": "melody", "tolerance": 6, "edits": [
  {"pos": "2:2:0", "set": {"pitch": "D#4", "vel": 14}},
  {"pos": "3:1:0", "split": [{"len": 96}, {"pitch": "A4", "len": 48}, {"pitch": "B4"}]}]}
-> "changed": ["0: 2:1:90 D4 96 v12 → 2:1:90 D#4 96 v14", "1: 3:1:0 G4 192 v12 → 3:1:0 G4 96 v12 + ..."],
   "snapshot": {"id": 1, "path": "..."}
score_diff {"first": "<that snapshot.path>"}
-> "counts": {"same": 11, "only_first": 0, "only_second": 2, "changed": 1, "length": 1, "velocity": 0, "pitch": 1},
   "only_second": ["트랙 1 melody 3:2:0 A4 48 v12", ...], ...
```

- **`score_edit_notes`**: one edit = one note, picked by `pos`, changed by `set`, `split` or `delete: true`. `tolerance`
  (0–48 ticks) also finds a note a little off `pos` (6 for an instrument written 6 ticks early). `set.shift` and `set.pos`
  move the start and keep the end; `keep_length: true` moves the whole note.
- **All notes of one drum key**: `score_transform` with `pitches`, `vel_min` or `vel_max`. Hats to v15 in bars 9–24:
  `{"track": 2, "op": "velocity_set", "params": {"v": 15}, "pitches": [57, 59], "from_measure": 9, "to_measure": 24}`.
  A low tom under every kick (`pitch_set`): recipe in `bridge/README.md`.
- **Refused, and nothing changed**: `NO_NOTE` (the message names what is there), `AMBIGUOUS_NOTE` (add the `pitch`),
  `OVER_LIMIT` (a part would go over its limit, or further over), `FINALIZED` ([below](#editing-a-finalized-score)).
  The limits are those of `rank` (default 1) and `song_rule`, in `score_transform` too.
- **`score_diff`** pairs notes by part and start: a moved note is in `only_first` and in `only_second`. Nothing is shifted
  to fit: compare a finished score with a finished one.

**A correction round**:

1. `score_edit_notes` and `score_transform` for what the listener named; `project_save_as` under a new name.
2. `score_diff` with `first` = the file they heard: every line must be something they asked for.
3. `render_wav` under a new name, then one file that plays each place before and after:
   `excerpt_ab {"render_wav": "<before>.wav", "render_meta": "<before>.json", "b_wav": "<after>.wav", "b_meta": "<after>.json", "measures": [[12, 13], [47, 48]], "join": "only", "label": "before_after"}`
4. Give it with a table from `summary.joined.pairs`: the bars, `A.at` (before), `B.at` (after). Name a change of volume
   alone: it is not audible there.

## Fitting a track and exporting a review copy

- Use the same key number for drum kit 27 in written and sounding mode. Check the sounding note names in `track_list`.
- For a full part, try a whole-part swap, then `score_pack_parts` with `reserve_melody: 30` for finishing.
  Preview first (default). Check `rank_after` and `target_over_by` including the reserve. Apply with `dry_run: false`
  and keep `snapshot_id` for undo. Packing never increases any part’s overflow. It tries the reserve once the
  track fits. Song, tuning, signature and velocity-zero notes stay in place. Check `tempo_boundary` warnings
  on swaps. Tempo changes can silence note tails in the game even when the editor shows the full note.
  On pitched tracks `score_fit_suggest` tries swaps and packing first. If still over, it tries
  `score_close_gaps` (lengthens notes), then packing again. Drums use swaps and `drum_fill` (can shorten or
  lengthen hits). Review later `score_transform` calls for velocity changes, length edits and deletions.
- For both finished files, start from the unsigned score. Call `snapshot` and keep its `id`. Run
  `score_finalize` with `signature: false` to keep silent end padding. Use `project_save_as` with
  `blind: true` and a neutral filename. Then `restore` that snapshot, run normal `score_finalize` and
  use normal `project_save_as` with a different filename. Finishing skips additions that increase an overrun.
  The blind copy has blank title and author, instrument names alone, no markers or imported source data.
  A matching opening signature blocks export. Check the reported measure and restore the unsigned version.

## Signature and end padding (`score_finalize`)

Call it **once**, when the score is done. It inserts n lead-in measures (n ≥ 1, the smallest that fits the
passage; 2 in fast songs or short meters) in which every track plays the fixed "bridge" cue: B, D, G short and E
long, half a measure in 4/4 at a moderate tempo, units of 32nd/16th/8th notes by tempo, pitch chosen by instrument
only. All measure numbers grow by `signature.measures_inserted`. It also puts one velocity-0 note at the end of each
track that ends early, so all players finish together. Existing notes are never changed.

- The user does not want it: `signature: false` and/or `end_padding: false`; preview with `dry_run: true`.
- Undo: `restore` with the reply's `snapshot_id`; after saving, delete `measures_inserted` measures at the start in
  MabiIcco. The start tempo is also written at the old first tick (3–7 characters per track) so it survives; if a
  track has no room, only that copy is left out with the warning `tempo_copy_omitted` and the user re-enters the
  tempo. End padding is removed by deleting that track's last velocity-0 note (`score_delete_notes` with
  `change_finalized: true`).
- An existing MabiIcco tuning passage at tick 0: `on_existing_tuning` `skip` (default) or `prepend`.
- Why: scores made with this tool can be recognised. Using it to modify and distribute someone else's arrangement
  without permission is prohibited.

### Editing a finalized score

- Edit the body directly; measure numbers are those after the lead-in. `restore` undoes an edit, and `score_finalize` too.
- **Every tool that writes notes keeps what `score_finalize` made**: `score_put_notes`, `score_delete_notes`,
  `score_replace_range`, `score_copy_range`, `score_edit_notes`, `score_transform`, `score_merge_tracks` and
  `track_import_mml` answer `FINALIZED`, and change nothing, when a call would touch the signature or a silent end note, put
  a note into the signature, move the common end or take a track off it. `track_set` answers `FINALIZED` when it changes the
  instrument that plays the signature or a tuning note, or leaves a part with notes unplayed. `track_import_mml` also refuses a
  signature or a tuning note written for another instrument, in an unfinished score too.
- **What they go by**: nothing in a score says that `score_finalize` ran. A silent end note is any note of velocity 0 and
  6–11 ticks that is the last of its track. It is protected **in a score that was never finalized too**, also when you wrote
  it yourself: changing it needs `change_finalized: true`. The end is common when two tracks end there and the score has the
  signature or a silent end note at its end.
- `score_transform` over a whole track reaches the signature: give `from_measure` = the first measure after the lead-in (the
  message names it).
- **To change the signature or the end on purpose**, for example to shorten the longest track: the same call with
  `change_finalized: true`, then `score_finalize` again. A signature that is still there is not put in twice; only the ends
  are matched.
- **An instrument change never changes a note.** With `change_finalized: true` the warning names the signature or tuning notes,
  where they are and the written pitches the new instrument needs. Set them with `score_edit_notes` (`change_finalized: true`),
  or change the instrument in the score from before `score_finalize` and finish that one. Do not call `score_finalize` first: it
  repairs nothing. Where it still takes the old notes for a signature it answers `already_present` and the misfit stays; where
  it takes none of them for one, it puts in a second signature and leaves the old notes behind it. Two cases need more than new
  pitches; every call takes `change_finalized: true`:
  - The notes are in a part the new instrument does not play (`이제 아무도 연주하지 않는 파트에 있음`; in `score_audit`,
    `expected_part` is another part), as after a change to a voice or microphone. `score_edit_notes` moves no note to another
    part: write them in `expected_part` with the pitches in `expected` (`score_put_notes`), then delete the old ones
    (`score_edit_notes`, `delete: true`). The warning `part_unplayed` counts all the notes left in the old part: the song's
    notes there have to move too.
  - The new instrument has no pitch for them (`이 트랙에서는 낼 수 없음`; `expected` is empty): delete them, or choose another
    instrument.
- The calls `score_fit_suggest` recommends for a finished score can be made as returned, in their order: they carry that
  `from_measure`, and a `to_measure` where the end has to stay. A step that would lengthen a part is left out
  (`plan.skipped`).
- A call that takes a part past its limit, or further past it, is `OVER_LIMIT` on a finished score, whichever tool it is, also
  with `change_finalized: true`; a tempo change (`project_set_tempos`) is checked against every track. On an
  unfinished one `score_edit_notes` refuses it too, and `score_transform` when it picks notes (`pitches`, `vel_min`, `vel_max`)
  or uses `velocity_set`, `pitch_set` or `delete`; every other call writes and warns `rank_over`.
  A wrong `rank` or `song_rule` is `BAD_ARGUMENT` before anything changes. The warning `fewer_ranks` says that a track no
  longer fits a lower rank it fitted before: pass `rank` when the score is for that rank.
- **When a call passes that you expected to be refused**: two cases the score itself does not show.
  - A score finished without the signature: `score_merge_tracks` can drop its only silent end note when no part of the merged
    track is free there (`dropped` lists it with `vel` 0). Then nothing marks the score as finished: its end can be moved, and
    a growing overflow only warns. Call `score_finalize` again after such a merge.
  - The end was moved on purpose (`change_finalized: true`): the old silent end notes of the other tracks now lie before the
    end. A later note on such a track makes the old one an ordinary silent note, which stays and is no longer protected.
    `score_finalize` then matches the ends anew; delete the old note if you do not want it.

## Rendering

- An instrument that is not in the sound files read makes no sound in the render: `warnings` names the track, the
  instrument, how many notes are lost and which sound files were not read. Read it before you give the file to a listener.
- `render_wav` uses the JDK's built-in synthesizer with Mabinogi's DLS banks. It differs from MabiIcco's own WAV
  export at sample level (automatic gain, notes shorter than 6.8 ms, randomised mobile percussion; details in
  `BUILD.md`).
- After rebuilding the jar, restart the running server (a running one can fail with `NoClassDefFoundError`).
