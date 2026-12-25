# Requirements, settings, versions and licence

Part of the agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File names such as
`bridge/README.md` are relative to the install folder.


## Requirements (as tested)

- Windows 10/11 64-bit. Tested with Java 17.0.19, Python 3.11.9 and MabiIcco 1.5.12 (1.5.11 is reported to work by
  a user), with Claude Code and Antigravity as the MCP client.
- MabiIcco's `app` folder: `MabiIcco.jar`, `lib\flatlaf\`, `lib\commons-compress\`. MabiIcco's own `runtime\` has
  no `java.exe`, so a 64-bit Java 17+ is installed separately (`JAVA_HOME`, else `java` on PATH).
- Python 3.11 through the `py` launcher (mabi-ear's packages are pinned for 3.11; another `MABIEAR_PYTHON` can be
  given).
- Mabinogi's sound banks `mp3\MSXspirit01.dls`–`MSXspirit05.dls` for rendering, for 3MLE `.mml` reading and for the
  default `instruments` table. Without them scores can still be edited and saved (`instruments` with `dls: false`
  uses a built-in table).
- Install folder: writable, ASCII letters and digits (the Java launcher breaks on some non-ASCII command lines), no
  `%`. Default `C:\mabi-mcp`.
- Download and disk: mabi-ear's environment about 120 MB download and about 620 MB on disk (`analysis\.venv` about
  515 MB plus the pip cache about 120 MB, which may be deleted after install). Audiveris (optional) about 85 MB
  download and 160 MB unpacked. punchstrip-draft (optional): see `draft/AGENTS.md`.

Manual install in short (full steps in `INSTALL.md`): Java 17+ and Python 3.11; unzip the latest
`punchstrip-<version>-win.zip` from the Releases page to `C:\mabi-mcp`; set `MABIICCO_APP` (and `MABI_DLS` only if
the sound banks are not found); run `C:\Windows\System32\cmd.exe /c C:\mabi-mcp\smoke-test.cmd` (last line
`PASS`); run `C:\Windows\System32\cmd.exe /c C:\mabi-mcp\analysis\run-ear.cmd --help` once; register
`C:\Windows\System32\cmd.exe /c C:\mabi-mcp\bridge\run-bridge.cmd` and `... /c C:\mabi-mcp\analysis\run-ear.cmd` as
stdio servers. Every program in a registration or a command is named by its full path, never by a bare name or a path
relative to the folder you are in: an agent app runs commands in the user's project folder, which may hold look-alike
programs.

## Environment variables (server side)

Set where the MCP client starts the servers (for Claude Code: `--env` on `claude mcp add`, and/or `setx`). Tool
arguments can never change them. Every path in them must be a full path: a relative value stops the server with one
line (it would mean "whatever folder the agent app started it in"). The same holds for the path options on the
registered command line (bridge `--dls`, `--protect`, `--snapshots`, `--log`, `--render-dir`; mabi-ear `--out-dir`,
`--protect`, `--log`).

| Variable | Server | Meaning |
|---|---|---|
| `MABIICCO_APP` | bridge | **required**: MabiIcco's `app` folder |
| `MABI_DLS` | bridge | Mabinogi's `mp3` folder or a comma list of `.dls` files, only when the usual places are not found |
| `JAVA_HOME` | bridge | Java 17+ folder (else `java.exe` in a PATH folder; never the current folder) |
| `AUDIVERIS_APP` | bridge | Audiveris install folder (or its `Audiveris.exe`) for `omr_pdf`; default `%ProgramFiles%\Audiveris`. Must be a folder only the user can change |
| `MABIEAR_PYTHON` | mabi-ear | an existing Python 3.11 with `analysis\requirements.txt` installed, instead of `analysis\.venv` |
| `MABIBRIDGE_OUT` | both | absolute base output folder (`<it>\render`, `<it>\analysis`); a relative value stops both servers at start |
| `MABIBRIDGE_PROJECT` | both | full path of a `mabibridge-project.properties`, or `none`; a relative value, or a file that is missing or cannot be read, stops both servers at start |
| `MABIBRIDGE_ALLOW_NETWORK_PATHS` | both | `1` accepts `\\server\share\...` in tool arguments (also bridge option `--allow-network-paths`) |

The project file (output folders and protected folders) is described in `INSTALL.md`, appendix "선택 설정". Since
0.8.0 it is found only through `MABIBRIDGE_PROJECT` or above the install folder, never above the folder a server is
started in. A file named by `MABIBRIDGE_PROJECT` that does not exist, is a folder or is not UTF-8 text stops both
servers at start with one line (`MABIBRIDGE_PROJECT names ...`): its protected folders would protect nothing. Before
this they warned and ran. Unset or `none` behave as before. punchstrip-draft's own settings are in `draft/docs/install.md`.

**Upgrading from 0.7.x.** 0.7 also found a project file in the folder a server was started in or above it. When
that is the only file there is (nothing set, nothing above the install), both servers log
`NOTICE: project file NOT used: <file>` and refuse every tool that writes a file with `PROJECT_FILE_NOT_USED`, whose
one-line message names the file: its protected folders would otherwise be dropped without a word. Reading and editing
in memory still work, and so do snapshots (`snapshot` and the automatic ones): they go to `bridge\runtime\snapshots`
in the install folder, which the project file never controlled. For the same reason the servers keep appending to
their own logs (`bridge\runtime\log\bridge.log`, `analysis\.cache\ear.log`) and mabi-ear keeps its caches in
`analysis\.cache` while writing tools are refused; these are the only writes. Do not work around it: tell the user, who sets
`MABIBRIDGE_PROJECT=<that file>` (keep using it)
or `MABIBRIDGE_PROJECT=none` (ignore it) where the servers are registered and restarts them. A downloaded folder can
contain such a file too; `none` ends the check for good.

## Versions

punchstrip 0.8.0 = bridge 0.8.0 + mabi-ear 0.8.0 + punchstrip-draft 0.8.0: one version number for the bundle and
every component (a fix raises the last digit, a new feature the middle one). mabi-ear reported 0.5.0 up to the
0.8.0 release candidates and the draft tool 0.1.0; a mabi-ear that reports 0.5.0 may be the one from punchstrip
0.7.x, which lacks the path fix of 0.8.0 ([`paths-and-security.md`](paths-and-security.md)), so tell such an install apart by the punchstrip release.

## Not included

| Not included | Why | Instead |
|---|---|---|
| MabiIcco (code, `MabiIcco.jar`, its libraries) | its author's program | the user's MabiIcco (`MABIICCO_APP`), <https://github.com/fourthline/mmlTools> |
| Mabinogi DLS sound banks | the game company's assets | the user's Mabinogi `mp3` folder (`MABI_DLS`) |
| Songs, scores, renders, stems | other people's works | tests use synthetic data |
| Audiveris | a separate program (AGPL-3.0) | installed on request, `INSTALL.md` step 9 |
| punchstrip-draft's AI models | each model's licence: GAME weights noncommercial (CC BY-NC-SA 4.0), Demucs weights state no licence and are used noncommercially, Beat This! MIT | downloaded to the user's PC from their publishers during setup (`draft/AGENTS.md`) |

## Licence

PolyForm Noncommercial License 1.0.0 (`LICENSE`). Copies keep the licence and the line
`Required Notice: Copyright noillthrive (https://github.com/noillthrive/punchstrip)`. `NOTICE` covers the three files
that follow MabiIcco's behaviour and Gson, the only bundled third-party library.
