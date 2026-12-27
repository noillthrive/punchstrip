# punchstrip-draft — agent reference

punchstrip-draft turns one recording into a **role-split reference MIDI** (`roles.mid`: sung lead, bass, drums, a chord
hint per beat; barlines and tempo follow the recording) and a **Korean check report** (`draft_report.md`, with everything
in `draft_report.json`). It is a starting point: a listener answers the report's questions, you turn the answers into a
manifest and run again, and the result enters punchstrip's reference-MIDI route.

It is an **optional component** in the `draft` folder of the punchstrip tree. Nothing of it is installed until the user
runs its setup, and it never changes mabi-ear's environment. `README.md` is the Korean overview for people. File names
below are relative to `draft`; `<punchstrip>` is the folder punchstrip was unpacked to (for example `C:\mabi-mcp`).

This page is what every run needs. **Read the file of the task before you start it**:

| For | Read |
|---|---|
| installing in detail, GAME step by step, where models, cache and programs are looked for, `local.json`, model licences, removing it | [`docs/install.md`](docs/install.md) |
| every option and subcommand, exit codes, what lands in `--out` | [`docs/command-line.md`](docs/command-line.md) |
| an error or an `알림:` line | [`docs/troubleshooting.md`](docs/troubleshooting.md) |
| the label, a code in the report, the questions, excerpts, the JSON fields | [`docs/report.md`](docs/report.md) |
| writing a manifest: every key, bar numbers, meter changes, what is refused | [`docs/manifest.md`](docs/manifest.md) |
| a `켠 검출기` line, switching a detector off | [`docs/detectors.md`](docs/detectors.md) |
| taking `roles.mid` into a score, a correction round | [`docs/continuing.md`](docs/continuing.md) |
| how far to trust a role, run times, known limits | [`docs/accuracy-and-limits.md`](docs/accuracy-and-limits.md) |
| the stages, the grid, the drum filter, a role that was skipped, mabi-ear versions, the tests | [`docs/how-it-works.md`](docs/how-it-works.md) |
| `--url`, the cache and its links, which programs are started | [`docs/cache-and-security.md`](docs/cache-and-security.md) |

`CHANGELOG.md` holds the reasons for the rules; no task needs it.

## Install

Ask the user first: it needs 20 GB of free disk, and GAME about 8.5 GB more. **Three Pythons stay apart**: this tool's
(`draft\.venv`, made with Python **3.11** through the `py` launcher), mabi-ear's (`analysis\.venv`, found by itself) and
GAME's (**3.12**, in GAME's own folder). Never install the packages of one into another.

1. If `<punchstrip>\analysis\.venv` does not exist: `C:\Windows\System32\cmd.exe /c <punchstrip>\analysis\run-ear.cmd --help`.
2. `C:\Windows\System32\cmd.exe /c <punchstrip>\draft\setup-draft.cmd` (add `-Cpu` on a PC without an NVIDIA GPU).
3. `C:\Windows\System32\cmd.exe /c <punchstrip>\draft\fetch-models.cmd` prints each model's licence and downloads the
   Demucs and Beat This! weights. A run on a file downloads nothing.
4. GAME, next section. It is the default lead tracker.

## GAME setup

GAME (openvpi) turns the singing into notes. This tool does not download it. The commands are in
[`docs/install.md`](docs/install.md#game-setup), in this order: the v1.0.3 code in a folder of its own, a Python 3.12
`.venv` in it, PyTorch 2.8.0 (the PyTorch step, `cu128` or `cpu`), GAME's `requirements.txt`, then the weights
`GAME-1.0-large.zip` of release **v1.0.0** (not the ONNX files of v1.0.3) unpacked so that
`<GAME folder>\_models\GAME-1.0-large\model.pt` exists. Check, exit 0 = ready:
`<punchstrip>\draft\.venv\Scripts\python.exe -P -X utf8 -m punchstrip_draft check-game --game-dir <GAME folder>`.
Without GAME, run with `--lead-tracker ear`: a weaker lead.

## Command line

```text
<punchstrip>\draft\.venv\Scripts\python.exe -P -X utf8 -m punchstrip_draft <audio file> --out <output folder> --game-dir <GAME folder>
```

- **Always the full path of the interpreter, always `-P`.** A relative `draft\.venv\...` starts whatever lies under the
  folder you are in, and without `-P` Python imports a look-alike `json.py` from there. Do not pass file names or URLs
  through the `.cmd` launchers: cmd.exe re-reads `&`, `%` or `^` in them.
- `--lang` is the language that is sung: `ja` (default), `en`, `zh` or `yue`. **Set it when the song is not Japanese**; for
  another language, such as Korean, give the most similar one. It does not change the language of the report.
- `--game-dir` can be left out when `GAME_DIR` or `draft\local.json` gives it. `--cpu` never uses the GPU.
- `--url <URL>` instead of a file only when the user has the right to download that audio: ask first
  ([rules](docs/cache-and-security.md#audio-from-a-url-optional-off-by-default)).
- A song of 4–5 minutes takes a little over 2 minutes on a 16 GB NVIDIA GPU, about 15 on the CPU (an estimate).

| Exit | Meaning | What to do |
|---|---|---|
| 0 | done, **but read the `알림:` lines**: `... 없이 계속합니다` means a role is missing and the label is `draft` | [`docs/troubleshooting.md`](docs/troubleshooting.md) |
| 1 | internal error | run again with `--debug` |
| 2 | setup, input or output problem: `설정 문제:`, `입력 문제:`, `출력 문제:`, `작업 실패:`, or a wrong option | the line says what to fix; do that and run again |
| 3 | `매니페스트 오류`: one line per problem | fix every line; nothing was written |
| 130 | interrupted | run again; the cache keeps finished stages |

**After any exit but 0, `--out` still holds the files of the run before**: do not read them as the new result. Stops with
a cause you cannot see from the line: a tempo outside 32–255 or bars that cannot be right (the line lists the values of
`grid.tempo_bpm` and `grid.meter` that give a grid, if it found any: write the one that fits the song); almost no beat found (no
entry helps); left and right cancel each other (invert one channel or export one side, and run that file); a result file open in another
program (close it); a link or junction inside the cache (look at it before you remove the link; never go around it).

## A run, in order

1. **Run** the command above. Use one `--out` folder per song.
2. **Show the user** the headline label of `draft_report.md` with its reasons, any `켠 검출기` line that names bars to
   listen to, then the numbered questions of "들어 볼 사람에게 묻기": each sentence as it is, with its `구간:` line (bars and
   times in the recording). The `에이전트용:` lines are for you: they name the manifest key or option that takes the answer.
   The WAV files under "먼저 들을 구간" (`excerpts\`) are cuts of the original for the questions whose numbers they carry.
3. **Always ask the first, standing question** (do two people sing different notes anywhere?). The tool cannot find
   those passages, and the lead jumps between the voices there until the manifest settles it.
4. **Turn the answers into a manifest** and run again with `--manifest <file.json>` and the same `--out`. Only what it
   changes is computed again: seconds for lead and bass edits, longer for grid edits.
5. **Settle the grid first.** Grid edits renumber bars, so write note edits against the new report.
6. **Take it into punchstrip**: [Continuing in punchstrip](#continuing-in-punchstrip).

**Talking to the user**: their language, short plain sentences, a music term explained once. Number the questions and ask
a few at a time; the report prints at most three places per question: take more from the JSON only when the user wants
them. The listener answers in minutes and seconds; `grid.bars` in the JSON turns them into bars. Write ranges as `81–84마디` or `2:48부터 2:56`: a tilde
between numbers shows as strikethrough in several chat clients. Ask for **earphones** when a question is about left and
right cancelling: one speaker cancels the sound again.

## What the report tells you

- `draft`: at least one reason applies (a role skipped, weak or red grid evidence, a second tempo, no lead, a lead
  taken from an instrument). `playable`: none does, but nobody has confirmed every bar. `checked`: none does, and the
  manifest's `reviewed` covers every bar. Write `reviewed` only when a listener has really answered every question for
  those bars.
- **Only the grid has a traffic light.** Lead, bass, drums and chords have unverified hints: a section without hints is
  not known to be right. Never tell the user a part is correct because the report is silent.
- Suspects are listed, not repaired: other readings of the lead (about one in five was right), bass notes that may be
  too high. Change only what the listener confirms.

## From answers to the manifest

A JSON object, checked as a whole before any work; unknown keys are errors. Bars are `[first, last]`, positions
`"bar:beat:tick"` with 96 ticks per quarter note, pitches MIDI numbers.

| Answer | Manifest |
|---|---|
| bars 33–36 are a duet, use the lower voice (or `upper`, `mute`) | `{"lead": {"voice": [{"bars": [33, 36], "use": "lower"}]}}` |
| the lead is an octave too high in 17–24 (`bass.octave` alike) | `{"lead": {"octave": [{"bars": [17, 24], "shift": -12}]}}` |
| one wrong note (`lead.drop`, `bass.replace`, `bass.drop` alike) | `{"lead": {"replace": [{"pos": "33:2:0", "pitch": 66}]}}` |
| the bass in 9–16 repeats its notes (`merge` = held) | `{"bass": {"repeats": [{"bars": [9, 16], "mode": "split"}]}}` |
| the barlines are one beat late everywhere | `{"grid": {"bar1_shift_beats": -1}}` |
| it is 97 BPM in 6/8 | `{"grid": {"tempo_bpm": 97, "meter": "6/8"}}` |
| bar 107 is a 2/4 bar (`"bars": k` for k bars) | `{"grid": {"meter_changes": [{"bar": 107, "ts": "2/4"}]}}` |
| the bars are even, but the report has a 5/8 or 3/4 bar at bar 47 | `{"grid": {"meter_holds": [{"bars": [41, 52]}]}}` |
| every question is answered for every bar | `{"reviewed": [{"bars": [1, <last bar>], "by": "<who>"}]}` |

- `tempo_bpm` counts **quarter notes**, also in 6/8 (1.5 times the dotted-quarter beat), and only picks the beat level.
- `tempo_fold` and `meter_holds` use the bar numbers of the automatic grid: the report of a run **without** a manifest, or
  `base_bars` of each section in a later one. Where that run stops with exit 2, they count on the grid of the entries that
  name no bars and say what the beat is (`tempo_bpm`, `meter`, a `tempo_fold` without `bars`): the report of a run with only
  these; `manifest.base_grid` in the JSON names them. `meter_changes`, note edits and `reviewed` use the corrected grid.
  `bar1_shift_beats` is a number of beats: + moves every barline later, - earlier.
- There is no drum key: drum answers are options for the whole song (`--drums-snare all`, `--drums-ghosts`,
  `--drums-side-stick none`) or edits in the score. No entry adds, splits or stretches a note: do that in the score.
- A position with no note is skipped, not refused: read `manifest.log` in the JSON to see what each edit did.

## Detectors (`--no-try`)

Six repairs are on by default: `hats`, `crash`, `bass`, `bass-octave`, `lead-low`, `lead-alternatives`. Each can cost
something on some song. When the user hears a loss, run again with `--no-try <name>` into a second `--out`, let them
compare, and keep the better one. When a `켠 검출기` line names bars, play the original there and write what is heard; read
[`docs/detectors.md`](docs/detectors.md) first.

## Continuing in punchstrip

`reference_load` on `roles.mid` (track 1 holds only tempo and time signatures; no `reference_regrid`), then
`reference_cleanup`. **Give the score the `tempo` and `time_signatures` of `reference_info` in `project_new`**: a new score is
4/4 at 120 BPM, whatever was loaded. Then one track per role, and each part through a file: `reference_voice_draft` with `out_json` -> `score_replace_range` with `in_json` and
`pitch_mode: "sounding"`. **Never type the notes of a whole part into a call.** The game's bass sounds nothing below D1
(MIDI 26): fold lower notes up first, or the call is refused. `chord_hint` is a hint, never a transcription. The calls,
and the round after the user has named wrong places: [`docs/continuing.md`](docs/continuing.md).

## Limits to tell the user

No note-for-note accompaniment. Harmony passages are not found. Tempo changes and half-beat bars are reported, not always
followed. Low or distorted bass and drum classes (snare, hat) are the weakest. Short excerpts often get tempo and meter
wrong. Measured numbers: [`docs/accuracy-and-limits.md`](docs/accuracy-and-limits.md).

## Models and licences

**Noncommercial use only**, as punchstrip itself. No weights are part of punchstrip; never bundle or upload them.
GAME 1.0 large: weights **CC BY-NC-SA 4.0** (attribution, noncommercial, ShareAlike). Demucs `htdemucs_ft`: no licence
stated for the weights, treated as noncommercial. Beat This! `final0`: MIT. Sources and credits:
[`docs/install.md`](docs/install.md#models-and-licences).
