# Paths, protected folders and security

Part of the agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File names such as
`bridge/README.md` are relative to the install folder.


## Paths, protected folders and network paths

- Every path in a tool argument must be a local drive path (`C:\...`); absolute paths are safest (a relative path is
  relative to the folder the server was started in, whatever characters its name has; the processes themselves run
  in their install folders, see the security notes). If the bridge cannot tell that folder, it refuses relative
  paths with `BAD_PATH` instead of guessing; mabi-ear takes absolute paths only.
- A network path (`\\server\share\...`, also `\\localhost\C$\...`) is refused with `NETWORK_PATH` before any file
  is touched, for reading and writing: merely opening one makes Windows try to log in to that computer with the
  user's account. The user can allow them with `MABIBRIDGE_ALLOW_NETWORK_PATHS=1`; protected-folder rules still apply.
- Device names (`NUL`, `CON`, `COM1`) are refused (`BAD_PATH` in the bridge, `BAD_ARGUMENT` in mabi-ear).
- Protected folders (`--protect`, the project file's `protect`) are never written by any tool (`PROTECTED_PATH`);
  reading them is fine. They are compared by identity (volume and file number of the nearest existing folder and its
  parents), so case, `..`, trailing dots, 8.3 names, junctions, symbolic links, `subst` drives and
  `\\localhost\C$\...` spellings cannot reach inside. Not covered: a file hard link made by hand, and another program
  swapping a folder between the check and the write.
- Saving always makes a new file: `project_save_as` refuses an existing file; other writers answer `FILE_EXISTS`
  (mabi-ear: `EXISTS`) unless `overwrite: true`.
- When the client closes stdin, both servers first answer every call they had already received, then exit (an
  `omr_pdf` still waiting for its turn answers `CANCELLED` without starting Audiveris).
- `phone_version` and `excerpt_ab` write next to their input when no output is given (`폰용\`, `변형\폰용\`), whatever
  `MABIBRIDGE_OUT` says.

## Security notes (0.8.0)

- **Fixed in 0.8.0 (affects 0.7.x and earlier, both servers)**: protected folders were compared by path spelling, so
  `\\localhost\C$\...`, `\\127.0.0.1\C$\...` or `\\<computer name>\C$\...` let writing tools write inside them. Now
  they are compared by identity and network paths are refused by default. Users on 0.7.x should update.
- **Fixed in 0.8.0 (affects 0.7.x and earlier)**: the launchers and interpreters no longer load or run anything from
  the folder they are started in, which an agent app sets to whatever project is open (it may be a repository
  downloaded from anywhere). Before, a `java.bat`/`where.bat` there could replace Java in `run-bridge.cmd`, and a
  `json.py` there was imported by the documented interpreter command line of punchstrip-draft. Now programs are called by full path
  or looked up in the PATH folders only, every Python call is isolated (`-I`, or `-P` for punchstrip-draft), the Java
  and Python processes move to their install folders before loading anything (`bridge\runtime`, `analysis`,
  `draft`), and the project file is no longer searched above the start folder (see "Upgrading from 0.7.x" in [`setup.md`](setup.md#environment-variables-server-side)).
  Relative path arguments still mean "relative to the start folder": the launchers hand it over in the environment
  (`PUNCHSTRIP_START_DIR`), which keeps every folder name intact. All six launchers share one prelude for this
  (`NoDefaultCurrentDirectoryInExePath`, the start folder), and a release test fails on a bare program name in a
  launcher or a documented command line.
- **Folders named by tool arguments are data, never code**: `omr_pdf` runs Audiveris in a new `_audiveris_home-<random>` made
  for each call and removed afterwards (others already in `out_dir` are neither read nor deleted, only listed in
  `leftover_homes`, so a run that was cut off never blocks the next one). A timeout, a cancelled call
  (`notifications/cancelled`), the client closing stdin (the MCP shutdown; an `omr_pdf` whose turn comes later does not start Audiveris) or the
  server's end stops Audiveris's whole process tree; if the server is killed, a small
  watcher process started with each run does it and removes that run's folder; punchstrip-draft
  runs yt-dlp in a new empty folder with its configuration files, plugins and cache switched off.
- **Program selection**: `omr_pdf` runs only the `Audiveris.exe` named by `AUDIVERIS_APP` (or the default install
  folder), checked to be a real path (no link, junction, short name, trailing dot), outside the Windows folder, with
  the jpackage layout next to it (`app\Audiveris.cfg`, `app\audiveris.jar`, `runtime\release`). The old `audiveris`
  argument is gone (`BAD_ARGUMENT`). The command is an argument list without a shell, the PDF after `--`.
- **`omr_pdf` `options`** accept only Audiveris constants (`org.audiveris.` + letters, digits, `. _ $`; plain values)
  and refuse those that print the server environment or change how or where Audiveris runs
  (`org.audiveris.omr.Main.*` such as `showEnvironment`, anything with `environment` in its name, `BookManager.*`,
  `plugin.*`, `.ui.` packages).
- Audiveris's settings, logs, temporary files and the JavaCPP native libraries go to `_audiveris_home` inside the
  output folder, made new for each call and removed at its end (before 0.8.0 the first run created `.javacpp\cache`
  in the user profile; it may be deleted).
- PDFs and images from unknown sources are parsed by Audiveris's libraries (PDFBox, ImageIO, JBIG2, Tesseract): the
  same risk as opening them in any program.
- Tool arguments are treated as untrusted (they can come from a web page or a file name); the server environment and
  installed programs are trusted. The same model applies to punchstrip-draft (`draft/docs/cache-and-security.md`).
