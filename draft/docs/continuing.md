# Continuing in punchstrip

Part of the punchstrip-draft agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File and folder names are
relative to the `draft` folder unless stated otherwise; `<punchstrip>` is the folder punchstrip was unpacked to.

1. Bridge `reference_load` on `roles.mid`. Barlines and time signatures already match the recording, so
   `reference_regrid` is not needed. `reference_cleanup` as usual. Take the track numbers from the reply: track 1 of
   `roles.mid` holds only the tempo and the time signatures.
2. Give the score the tempo and the time signatures of `reference_info`: `project_new` with `tempo` (`roles.mid` has one) and
   `time_signatures` (`[{"measure": 1, "signature": "6/8"}, ...]`), or `project_set_tempos` and
   `project_set_time_signatures` on a score that is open. A new score is 4/4 at 120 BPM and loading the MIDI does not change
   that; at a wrong tempo the render does not line up with the recording. Add one track per role. Then two calls per role
   over the whole song; no note passes through the conversation and no script is needed:
   - `reference_voice_draft` with that one track, the first and last bar and `out_json`; `voices: 1` for `lead` and
     `bass`, 3 for `chord_hint` and `drums`;
   - `score_replace_range` with the same bars, `in_json` = that file, `in_pick` = `{"melody": 1}` or
     `{"melody": 1, "chord1": 2, "chord2": 3}`, and `pitch_mode: "sounding"`.

   Given the `drums` track alone, the draft is in drum mode: General MIDI keys become the keys of the drum set (27) and
   the hits are spread over the three parts. Read `untranslated`, `overflow` and `merged` in its reply for what was left
   out. A track with one note at a time (`lead`, `bass`) can also go `reference_notes` with `out_json` ->
   `score_put_notes` with `in_json`. **Never type the notes of a whole part into a call**: inline `notes` / `parts` are
   for a few notes. The file shapes and the drum table are in punchstrip's
   [`docs/notes-from-files.md`](../../docs/notes-from-files.md).

   The bass (29) sounds nothing below D1 (MIDI 26). The report says how many notes lie lower and in which bars: raise them by
   octaves to D1 or above first (`reference_cleanup` on the bass
   track with `fold_to_range: [26, 67]`), or the call is refused (`PITCH_NOT_PRODUCIBLE`).
3. After arranging, `render_wav`, then mabi-ear `align`, `lead_check` and `vocal_agreement` against the original. Before
   you call the lead checked, listen to the places the reply of `lead_check` names (slides come first), then to the first notes
   of each kind in the `doubtful` list of the `_leadcheck.json` it writes
   ("agree" is about pitch only), and correct nothing from bars its "좌우 상쇄" line names. For accompaniment notes in
   doubt give `lead_check` `mode: "accompaniment"`: it says whether a sound at each written pitch is in the recording, which
   is evidence, not proof, that the note is right.

Measured during development: 18 bars of a rock song copied straight from `roles.mid` (lead, bass, drums) rendered
to chroma similarity 0.89 and onset F 0.83 against the original; the `roles.mid` of all five benchmark songs load in
the bridge without warnings.

## A correction round

When the listener has named wrong places: change those notes with `score_edit_notes`, show with `score_diff` that nothing
else changed, and hand over **one file** that plays each place before and after. The steps and calls are in punchstrip's
[`docs/correcting-and-finishing.md`](../../docs/correcting-and-finishing.md#correcting-single-notes-bridge).
