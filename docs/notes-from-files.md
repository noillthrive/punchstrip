# Notes and MML from a file

Part of the agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File names such as
`bridge/README.md` are relative to the install folder.


More than a few notes go from file to file and never pass through the conversation.

| Tool | Argument | Instead of | Reads |
|---|---|---|---|
| `score_put_notes` | `in_json`, and `in_pick` when the file holds several parts | `notes` | one part |
| `score_replace_range` | `in_json` and `in_pick` (always) | `parts` | one part or more |
| `track_import_mml` | `in_mml`: a path, or a list of paths in sheet order | `mml`, `sheets` | UTF-8 text, one `MML@...;` per file |

A whole reference track in two calls:

```text
reference_voice_draft {"tracks": [4], "from_measure": 1, "to_measure": 80, "voices": 3, "out_json": "C:\\work\\piano.json"}
score_replace_range {"track": 2, "from_measure": 1, "to_measure": 80, "in_json": "C:\\work\\piano.json", "in_pick": {"melody": 1, "chord1": 2, "chord2": 3}, "pitch_mode": "sounding"}
```

A track with one note at a time can also go `reference_notes` with `out_json` -> `score_put_notes` with `in_json`. Notes
beyond the voices asked for are listed in `dropped`. A pitched note that rings past the last bar asked for is refused by
`score_replace_range` (`OUT_OF_RANGE`): widen the range.

- **Shapes of `in_json`**: a list of notes; `{"notes": [...]}`; `{"parts": {"melody": [...], "chord1": [...], ...}}`;
  `{"voices": [{"notes": [...]}, ...]}`. The `out_json` files of `reference_notes`, `score_notes` and
  `reference_voice_draft` are read as they are; other members of the object are skipped.
- **`in_pick`**: in `score_put_notes` one value: a reference track number, a voice number (1 = the first) or a part name.
  In `score_replace_range` an object: score part -> voice, track or part of the file; `{"melody": "notes"}` for a file with one list.
- **`pitch_mode`** works as for inline notes: `"sounding"` for anything that came from the reference. With a `score_notes`
  file it reads `sounding_pitch`, and silent notes are left out (`skipped_silent`). The marks of `score_notes` (`role`) are not
  read: a signature in the file is written as ordinary notes.
- **Reply**: counts, not notes. Per part `read`, `written`, `first`, `last`, `chars_before`, `chars`, `limit`, `over_by`.
  Check `written`: an empty list in the file is not an error, and `score_replace_range` then empties the part. A file
  that `max` cut short gives the warning `in_json_truncated`: write it again without `max`.
- **Limits**: 32 MB and 50,000 notes per JSON file; 1 MB and 50,000 notes, rests and tempo commands per `in_mml` call.
- **Refused, and nothing changed**: a malformed note, an unknown note key or a key given twice anywhere in the file (also
  in a part not picked); a file another program has locked (`IO_ERROR`, `locked: true`) or changed while it was read
  (`changed: true`). Errors name the place (`file_note`, `file_note_pos`) and a fixed reason, never the file's text. Grid,
  range, instrument range and overlaps are checked for the picked notes as for inline ones.
- **Triplets**: `reference_notes` shows ticks rounded to 6. Its file also has `exact_tick` / `exact_len` for triplet notes,
  and `in_json` uses them while `tick` and `len` are unedited. `reference_voice_draft` writes exact ticks itself.

## Drum tracks: drum mode of `reference_voice_draft`

When every track given is a drum track, the reply has `mode: "drum"`: General MIDI keys become the keys of the drum set
(27), and the hits are spread over the parts: melody = crash, else ride, else hat; chord1 = snare, rim or side stick,
else kick; what is left goes to chord2, then to a part still free. A hit lasts to the next one, at most a quarter note.
`home_pitches` and `use_pedal` are refused here.

| Set key | from General MIDI | Set key | from General MIDI |
|---|---|---|---|
| 41 kick | 35, 36 | 55 open hat | 46 |
| 43 low tom | 41, 43, 45 | 57 pedal hat | 44 |
| 45 snare | 38 | 59 closed hat | 42 |
| 47 rim | 40 | 60 crash | 49, 57 |
| 48 side stick | 37 | 62 crash choke | 52 |
| 52 mid tom | 47, 48 | 64 ride | 51, 59 |
| 53 high tom | 50 | 65 ride cup | 53 |

Read three counters before going on (by key, with the first place): `untranslated` (a General MIDI key the set does not
have, for example a clap), `overflow` (more than three hits at once: with crash, hat, snare and kick together the hat is
left out), `merged` (two hits that became one). `hits` adds up to `input_notes`. Velocities are carried over: raise hats
and rides to v15 afterwards. A track already written in the set's own keys goes through `reference_notes` instead; a
part holds one hit at a time (`OVERLAP`), so split hits that fall together over the parts. The warning
`drum_keys` (`score_put_notes`, `score_replace_range` with `in_json`) does not look at the key numbers. It comes when a
drum-mode draft goes into another instrument, and whenever drum notes of `reference_notes` go into a drum set: ignore it
for a track already in the set's keys. No General MIDI key gives the set's ghost snare (50).
