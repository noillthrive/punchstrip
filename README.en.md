![punchstrip banner — Mabinogi knot emblem and 16-track score](docs/images/banner.png)

# punchstrip — Mabinogi ensemble scores written with AI

한국어: [README.md](README.md)

punchstrip lets an AI agent operate MabiIcco, the MML score editor for Mabinogi, without opening its window so you can create and refine `.mmi` scores through conversation. You can start with nothing but a recording or a media URL to draft a sketch, or bring sheet music or a MIDI file to build a precise piece for 1–16 players.

**punchstrip contains no MabiIcco code and only works on a PC where MabiIcco is installed.**

Working alongside an AI agent equipped with specialist music tools takes on what is genuinely difficult to do alone: reshaping player count and instrumentation freely from solo up to 16 players, taking down a draft by ear from a recording, comparing your arrangement with the original note by note and part by part in loudness, reading sheet music, and catching playback issues that only appear inside the game.

![punchstrip programme — from audio alone, with score or MIDI, in conversation with an agent, for 1–16 players](docs/images/features_en.png)

## Get started

You do not need to type commands yourself. Open an AI agent app that runs on your PC (such as Claude, Gemini, or ChatGPT) and paste this request as written to be guided through setup:

```text
Read INSTALL.md in https://github.com/noillthrive/punchstrip and install punchstrip on this PC. Ask me only for what you cannot find yourself.
```

- OS: Windows 10/11 64-bit PC
- MabiIcco: install it first from its author at <https://github.com/fourthline/mmlTools>.
- Mabinogi: its instrument sound files are used for offline WAV rendering. Score editing and saving work without them.
- AI agent app: an app that can run commands on your PC and connect to external tools over MCP, tested with Claude Code and Antigravity.
- Required runtimes: Java 17+ and Python 3.11 are installed for you during setup once you approve.

Choose an install folder path using ASCII letters and digits, and restart your agent app after setup so the tools appear. Full installation and removal steps are in [`INSTALL.md`](INSTALL.md); tool lists and technical details for agents are in [`AGENTS.md`](AGENTS.md).

## Example requests

Once installed, talk to your agent in plain language:

- "Turn this MIDI and original recording into a 4-player ensemble that fits on one Rank 1 sheet without a multi-sheet scorebook."
- "Read this sheet-music PDF and show me bars with suspect clefs or meter first."
- "Build a punchstrip-draft starting point from this recording and show me the report questions."
- "Render bars 27–34 to WAV, compare with the original, and bundle our edits into one before-and-after file."

## Features

### Core capabilities

#### Arranging 1–16 player ensembles
With a reference MIDI, a MusicXML file exported from notation software, or existing MML, the agent arranges anything from a solo score to a 16-player ensemble. Tell it the player count, instrumentation, and whether to split across a multi-sheet scorebook, and it writes the `.mmi` score. It also aligns unsteady MIDI to a steady beat grid, merges same-instrument tracks into melody and chord parts, and copies repeated sections.

#### Comparing with the original and checking in-game playback
Offline WAV rendering plays the whole piece or chosen bars and tracks through Mabinogi's instrument sounds. You can export side-by-side clips against the original for easy listening, or ask for a single before-and-after file covering every edit along with each section's start time.

The agent compares your score against a reference MIDI or the original recording note by note, reporting missing notes, wrong lead pitches, buried parts, and muddy low end, and separately lists sections where a part's loudness inside the mix differs widely from the original. Separated stems for vocals, bass, and drums sharpen the check and let you pull notes or hits per part; against a vocal stem, it also flags notes that are on pitch yet enter late or hold too long.

It also catches problems that sound clean in the editor or a render yet break in-game: two parts in one track cutting each other off on the same pitch, microphone notes held past 3 seconds, percussion too quiet to hear in game, and tempo changes falling inside a sustaining note. Notes outside an instrument's audible range, which make no sound at all, are flagged too. When a track runs over a composition rank's character limit, it offers note-preserving fixes such as swapping part slots and closing tiny rests before trimming dynamics, durations, or splitting across sheets.

### Optional extensions

#### Reading sheet-music PDFs and images — Audiveris integration
When you want to arrange from sheet-music PDFs or images, tell your agent and it will ask your permission to install and connect the free open-source music recognition program Audiveris. After reading the pages, it highlights bars with suspect meter, clefs, or octave marks so you can write a short correction list together and re-read before arranging just as with a reference MIDI.

#### Starting from a recording or media URL — `punchstrip-draft`
When no human-made MIDI or sheet music exists, the optional `punchstrip-draft` extension in `draft/` can be installed whenever you need it. From a single audio file, it builds a role-split reference MIDI for lead, bass, drums, and chord hints along with a section-by-section check report as a starting sketch.

The report's questions count every place they are about and give the bars and the time in the recording. It also says where left and right cancel, so that a note may be missing there; those places are worth checking on earphones. Notes far below the melody, usually speech, are left out and named, and places where the melody was heard two ways are listed rather than guessed.

If you prefer, **you can pass a video or audio URL instead of a local recording.** This feature is off by default, relies on a downloader you install yourself, and requires that you have the right to download the audio. See [`draft/README.md`](draft/README.md) and [`draft/AGENTS.md`](draft/AGENTS.md).

## Things to know

Anything drawn from a recording alone is a starting draft, and similarity scores measure how closely the score resembles the original rather than whether it sounds good. Character-limit reductions follow character rules only, so always listen to a render and check in-game after making changes.

- Automated tests cover editing, comparison, rendering, and analysis, and the author confirmed two ensemble behaviours in game. Confirm other in-game behaviour by playing in game. Offline WAV renders may differ slightly from MabiIcco's WAV export, and the audible pitch table was checked against offline renders.
- Checking the lead against a full mix can mark correct notes as wrong where the accompaniment is louder than the voice. Stem-based analysis requires stems you separate yourself, and audio analysis supports WAV, FLAC, MP3, and OGG directly; other formats currently need to be converted by the agent first.
- Microphones and vocal instruments have a narrow audible range; notes outside it are silent and flagged during checks.
- Sheet-music recognition cannot read guitar TAB, drum staves, or handwriting, and accuracy on scanned paper scores has not been verified. Even clean PDFs need a visual check of clefs and octave marks.

## Security update in 0.8.0

**If you use 0.7.x or earlier, update to the latest version.** punchstrip now checks protected folders by file identity rather than path spelling, refuses network paths by default, and blocks sheet-music recognition options that could expose local environment information. Its launchers and Python programs also no longer load or run anything from the folder they are started in: an agent app may start them inside any project you open, and in 0.7.x a file planted there (for example a fake `java.bat` or `json.py`) could run. Unknown-source PDFs and images are opened directly by Audiveris, so treat them with the same caution as any untrusted file.

If you are installing the latest version fresh, nothing extra is needed. A project file (`mabibridge-project.properties`) that 0.7.x found in or above your work folder is no longer read automatically: if one is there, the servers say so and stop writing files until you set `MABIBRIDGE_PROJECT` to that file's full path (to keep it) or to `none` (to ignore it).

## Signature sound

When you ask the agent to finish a score, it adds a short "B–D–G–E" lead-in cue played by every track (1 bar, or 2 in fast songs or short meters, shifting bar numbers accordingly) and silent end notes so all players finish together. Ask the agent to skip them, preview first, or undo them if you prefer. Removing the lead-in bar in MabiIcco keeps the starting tempo on the original first beat unless character space was too tight to copy the 3–7 tempo characters, in which case the agent warns you and gives you the tempo to re-enter.

The signature is there so that scores made with this tool can be recognised. **Using this tool to modify and distribute someone else's arrangement without permission is prohibited.**

## What we ask of you

**The final judgement and responsibility belong to the player, and we ask that you respect the work of existing Mabinogi arrangers.**

## License

punchstrip allows noncommercial use, modification, and distribution — including personal hobbies, study, and sharing — under the PolyForm Noncommercial License 1.0.0 (full text in [`LICENSE`](LICENSE)). Keep the licence and this line on copies:

```text
Required Notice: Copyright noillthrive (https://github.com/noillthrive/punchstrip)
```

See [`NOTICE`](NOTICE) for attribution notes on the three files that match MabiIcco's behaviour without its GUI and on Gson (Apache 2.0), the only bundled third-party library. MabiIcco, its binaries, and Mabinogi's sound files are not part of this repository. Optional extensions are downloaded separately on your PC under their own licences: Audiveris (GNU AGPL v3) and the AI models for `punchstrip-draft` (Beat This! is MIT, GAME weights are CC BY-NC-SA 4.0, and Demucs weights state no licence and are used noncommercially), making `punchstrip-draft` noncommercial as a whole.

## Credits
- LT 크라우리제
- Anthropic Claude
- Google Gemini

## Special thanks
- たんらる, creator of MabiIcco (https://github.com/fourthline/mmlTools)
- MD 리세드리카 (https://www.mabicompose.com/)

- LT Cooper
- LT 베어섭난민
- LT 남븝
- The composers of the Madoka composition board

## Notice

punchstrip is an unofficial fan-made tool and is not an official product of Nexon or devCAT. The knot emblem in the banner is the Mabinogi symbol from the official fan site kit, used in accordance with the kit's terms. The lettering uses Cormorant Garamond (Christian Thalmann) and Noto Serif KR, both under the SIL Open Font License.
