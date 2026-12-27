# Command line, exit codes and output files

Part of the punchstrip-draft agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File and folder names are
relative to the `draft` folder unless stated otherwise; `<punchstrip>` is the folder punchstrip was unpacked to.

## Command line

**Agents call the interpreter directly, always by its full path** (`<punchstrip>` is the folder punchstrip was
unpacked to, for example `C:\mabi-mcp`; a relative `draft\.venv\...` would start whatever lies under the folder you
are in): `<punchstrip>\draft\.venv\Scripts\python.exe -P -X utf8 -m punchstrip_draft ...` (written
`<python> -P -m punchstrip_draft` below), for every command that carries a file name, a URL, a manifest or any other path.
Keep `-P`: without it Python puts the current folder first on the import path, so a `json.py` or `punchstrip_draft\`
lying in the folder an agent happens to work in would run (0.7.x and earlier documented the line without it). After
starting, the tool records the starting folder and moves to its own install folder before loading any library (numba,
for one, reads `.numba_config.yaml` from the current folder); relative paths on the command line and in environment
variables stay relative to the starting folder.
Reason: Windows runs a `.cmd` file through cmd.exe, which re-reads its command line, so `&`, `|`, `<`, `>`, `^` or `%`
in a file name or URL can start another command or change the arguments before the tool even sees them; the
interpreter receives each argument as it is. `run-draft.cmd` (the same command for people at a prompt),
`fetch-models.cmd` and `setup-draft.cmd` stay as conveniences. They pass `%*` on once with delayed expansion off and
never re-read it, but no batch file can protect against what cmd.exe does to its own command line: use them only with
arguments you typed yourself. `--help` prints the options, subcommands and exit codes.

```text
<python> -P -m punchstrip_draft <audio> --out <folder> [options]
<python> -P -m punchstrip_draft --url <URL> --out <folder> [--yt-dlp <path to yt-dlp.exe>] [options]
<python> -P -m punchstrip_draft fetch-models [--models-dir <dir>] [--cache-dir <dir>]
<python> -P -m punchstrip_draft check-game [--game-dir <dir>] [--game-model <file>] [--models-dir <dir>] [--cache-dir <dir>]
<python> -P -m punchstrip_draft drop-stems <audio> [--cache-dir <dir>] [--models-dir <dir>]
```

`<python>` is `<punchstrip>\draft\.venv\Scripts\python.exe`, always written in full (add `-X utf8` as above).

(`drop-stems` accepts `--models-dir` like every subcommand but does not use it.)

Input: one audio file (wav, flac, ogg and mp3 through soundfile; m4a and other containers through PyAV, installed by
setup, which carries FFmpeg's decoders inside the process; no external `ffmpeg` program is ever started) **or**
`--url`, never both. Any sample rate and channel count;
the input is decoded to 44.1 kHz stereo once and every stage reads that decode. A playlist or any other file that
names other files (`.m3u`/`.m3u8`, `.pls`, `.cue`, `.mpd`, an `ffconcat` list, also when renamed to `.mp3`) is refused
before a decoder opens it (`입력 문제: ... 입력으로 받지 않습니다`, exit 2): FFmpeg would follow it to other files on
this PC or to a network path. Give the audio file itself.

| Option | Meaning |
|---|---|
| `--out <folder>` | required. Output folder; checked for writing before any work (a file in its place, a missing drive or a read-only folder stops the run with exit 2). |
| `--manifest <file>` | corrections manifest (JSON). Read and fully validated before any work. |
| `--url <URL>` | off by default; see [Audio from a URL](cache-and-security.md#audio-from-a-url-optional-off-by-default). The URL is checked before anything runs. |
| `--yt-dlp <path>` | the user's own `yt-dlp.exe` for `--url` (a real program; scripts are refused). A path with a folder part is used as given (a relative one is relative to the current folder); a bare name such as `yt-dlp.exe` is looked up in the PATH folders only, never in the current folder. |
| `--cpu` | never use the GPU. |
| `--shifts 1..5` | Demucs random shifts averaged (default 2 on GPU, 1 on CPU). With `--cpu`, 3 or more prints a warning (tens of minutes). |
| `--game-dir`, `--game-model` | see [GAME setup](install.md#game-setup). |
| `--lang <code>` | the language that is **sung**: `ja` (default), `en`, `zh` or `yue`. GAME uses it to find where the sung notes begin and end. For a language not in the list (Korean, for example) give the most similar one. It is not the language of the report, which is always Korean. Changing it runs GAME again; the stems are kept. Any other value is a usage error (exit 2) before any work. |
| `--lead-tracker game\|ear` | `game` (default) or `ear` = mabi-ear `stem_melody_notes` on the vocal stem. |
| `--ear-python`, `--ear-pkg` | mabi-ear's python and package folder (defaults: [Where things are found](install.md#where-things-are-found)). |
| `--salience` | experimental: lets the two-pitch salience test flag harmony bars and writes `lead_alt_experimental`. Measured: it did not find harmony bars on the duet benchmark. |
| `--bass-merge split\|merge\|none` | same-pitch repeats: `split` (default: keep those struck again and octave leaps read as one pitch), `merge` (mabi-ear's merge), `none` (notes as tracked). |
| `--drums-normalise` | also write `drums_norm`: each bar's kick/snare/hat pattern replaced by the song's most common bar pattern it is close to. What sounds before the first full bar stays as heard. |
| `--drums-ghosts` | also write ghost notes on the snare key (38, velocity 35). Off by default: measured to cost snare accuracy. |
| `--drums-snare prior\|all` | `prior` (default): drop low-confidence snares on a kick and, in blocks whose snares keep a steady pattern, the snares off it; `all` = every snare as heard (0.7.x behaviour). See [Drum filter](how-it-works.md#drum-filter-and-lead-snap). |
| `--drums-side-stick confident\|all\|none` | `confident` (default): groove slots or a recurring strong stick sound; `all` = every side-stick hit (0.7.x); `none` = no side stick. |
| `--no-try <names>` | Switch detectors off. All six are on by default: `hats`, `crash`, `bass`, `bass-octave`, `lead-low`, `lead-alternatives`; give a comma-separated list of them or `all`. Applied after `--try`, regardless of argument order. See [Detectors](detectors.md). |
| `--try <names>` | Add detectors (same names or `all`). All six are already on by default, so it changes nothing; naming one that is on is not an error. Both options are repeatable, accept the same names and list them on an unknown name (exit 2). |
| `--lead-snap off\|key\|key+chord` | lead notes sung between two semitones: `off` (default, written as sung, nearest semitone), `key` = the semitone in the song's key, `key+chord` = also the chord tone when both are in the key. Only with the GAME lead. |
| `--section-bars 1..32` | bars per report section (default 4, or 8 when the median bar is shorter than 2 s). |
| `--excerpts 0..12` | number of excerpts (default 4). |
| `--quiet` | no progress lines. |
| `--debug` | show tracebacks and a failed worker's own output. |
| `--models-dir`, `--cache-dir` | see [Where things are found](install.md#where-things-are-found). |
| `--version` | print `punchstrip-draft <version>`. |

Subcommands:

- `fetch-models`: see [Model download](install.md#model-download).
- `check-game`: see [GAME setup](install.md#game-setup). Exit 0 ready, 2 not ready.
- `drop-stems <audio>`: deletes the separated stems (large WAVs) of that recording from the cache and prints the MB
  freed. The next run of that recording separates again.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | done |
| 1 | unexpected internal error (re-run with `--debug` for the traceback) |
| 2 | setup or input problem: a tool, model or folder is missing; `draft\local.json` is unreadable; the file is missing, a folder, not audio, shorter than 1 s, has almost no sound (under 3 s above -50 dBFS, or peak under -60 dBFS, both read from the two channels without mixing them; a constant offset is no sound) or no usable beat; the `--url` is refused or yt-dlp is not a real program; `--out` cannot be written, a result file in it is held open, or one of its result names is a folder or a link; GAME or yt-dlp failed; also command-line usage errors |
| 3 | manifest problem: one line per problem (at most 50 shown), nothing is written. Includes a `grid` entry that cannot be built on the song's grid (`meter_changes`, `tempo_fold`, `meter` and the others); the line names it and says what to give instead |
| 130 | interrupted (Ctrl+C); a re-run continues from the cache |

User errors print one plain Korean line prefixed `설정 문제:`, `입력 문제:`, `출력 문제:`, `작업 실패:` or
`매니페스트 오류`, without a traceback. A failed external worker's own output is saved in the cache (the message names
the file relative to the cache folder) and shown with `--debug`.

## What it writes

`--out` receives three things. They are swapped in together only when the whole run succeeded; a failed run leaves
the previous results untouched. If another program holds a result file open (for example `roles.mid` in a DAW), the
run names that file and stops with exit code 2, and `--out` stays the previous set. Staging folders left next to
`--out` by a killed run (`.<out>.partial-<pid>`) and a half-finished swap inside `--out` (`.publish-old-<pid>`) are
cleaned up or rolled back by the next run.

Whatever already sits in `--out` is treated as untrusted. The tool writes, moves and deletes only its own output names
(`roles.mid`, `draft_report.json`, `draft_report.md`, `excerpts\ex<i>_bars_<a>-<b>.wav`), only inside `--out`, and never
through a link or junction: a `roles.mid` that is a folder, or an `excerpts` that is a link, stops the run with exit 2
(`출력 문제:`) before anything is changed, and other files in `excerpts\` are left as they are. A half-finished swap is
rolled back only when its journal names nothing but those output names and its folder holds nothing else; otherwise
the run says in one `알림:` line that it left that folder alone, and goes on. A swap folder of a run killed in its very
first step (the journal was being written, nothing was moved yet) is removed without a message when it is provably
this tool's leftover: the run that made it is gone, and it holds only `journal.json.<random>.tmp` files and an
empty `files` folder, with no link or junction and no file with a second name. Anything more in it is left alone
with the `알림:` line above.

- **`roles.mid`**: MIDI type 1, 480 ticks per quarter note, **one constant tempo** (the measured quarter-note tempo,
  rounded) and a time-signature event wherever the bar length changes. Every bar is exactly as long as its time
  signature says. Notes sit on grid cells: 16ths, or 8ths when a 16th would be shorter than 80 ms (fast compound
  meters). Tracks:
  - `lead` (channel 1, program 73 flute): the sung line, octave as sung.
  - `bass` (channel 3, program 33 finger bass), octave as heard, down to B0. The game's bass plays nothing below D1;
    the report names the bars with lower notes (see [Continuing in punchstrip](continuing.md)).
  - `drums` (channel 10, General MIDI keys). Ghost notes are left out unless `--drums-ghosts`; side stick uses key 37.
    Snares and side sticks pass the drum filter first (see [Drum filter](how-it-works.md#drum-filter-and-lead-snap)).
  - `chord_hint` (channel 4, program 0 piano): one root-position chord per beat, roots C3–B3: a triad, or four notes
    for the seventh chords `7`, `maj7` and `m7`; velocity from the confidence. A hint, never a transcription.
  - `lead_alt_experimental` (channel 2) only with `--salience`; `drums_norm` only with `--drums-normalise`.
- **`draft_report.md`** (Korean) and **`draft_report.json`** (stable English codes): headline label, per-section grid
  traffic light and unverified hints, grid events, questions, excerpts, limits, per-stage timing. See
  [The report](report.md).
- **`excerpts\`**: up to `--excerpts` (default 4) cuts of the original, 22.05 kHz 16-bit WAV, named
  `ex<i>_bars_<a>-<b>.wav`: whole bars plus 0.3 s on each side, at most 14 s. First the first range of every question that
  names bars, then the least certain sections ([order](report.md#excerpt-order)); a clean song can have fewer excerpts or none.
  Mono, but a cut with a bar where left and right cancel keeps both channels: do not mix it down, the sound asked about
  would cancel again.
