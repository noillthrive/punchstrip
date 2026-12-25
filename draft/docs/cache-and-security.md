# Cache, started programs and audio from a URL

Part of the punchstrip-draft agent reference; the front page is [`AGENTS.md`](../AGENTS.md). File and folder names are
relative to the `draft` folder unless stated otherwise; `<punchstrip>` is the folder punchstrip was unpacked to.

## Cache

Every stage result is stored under `<cache>\<first 16 hex of the input's SHA-256>\<stage>-<key>\` with
`result.json` and `meta.json`; the key hashes the stage's parameters and the keys it reads. The keys of the mabi-ear
stages also hold a fingerprint of the mabi-ear code (every `mabiear\*.py`, so its version too, and `ear_worker.py`):
after mabi-ear changes, those stages run again instead of reusing a result of the old one. A failed stage is never
cached. A re-run recomputes only changed stages: lead/bass manifest edits re-run only the assembly; grid edits re-run
the grid, the grid-dependent mabi-ear stages (drums phase, chords, second tracker, channel check) and the assembly. Worker logs sit in the stage folders
(`worker_log.txt`, `game_log.txt`; `_url\<id>\yt-dlp_log.txt`). The stems are the large part; `drop-stems` frees them.
A recording whose channels cancel almost completely is separated again after an update from an older version, whose stems
could be empty; the others keep their stems.

**Runs at the same time** may share one cache, also on the same recording: the first one computes a step, the others wait and
take its result. A run that waits longer than 2 seconds says so once (`알림: 다른 실행이 ... 끝나기를 기다립니다`); let it wait. The
locks are empty files in `<cache>\_locks`; a killed run blocks nobody, and there is nothing to clean up. A run that
cannot get a lock only reads what is finished, and stops before it would compute, clear or download anything. So a cache on a
drive without file locks (some network drives) cannot be filled: choose a folder on a local drive. Do not delete the
cache or use `drop-stems` on a recording while a run on it is going.

**The cache is treated as untrusted data** (it can be a copied or shared folder). The cache root itself is
configuration (`--cache-dir`, `PUNCHSTRIP_DRAFT_CACHE`, `local.json` or the default) and may be a link the user made
on purpose. Below it:

- every folder the tool opens (`<song-id>`, `<stage>-<key>`, `_url`, `_url\<id>`, `_probe`, `_locks`) must be a real folder. A
  symbolic link, junction or other reparse point there, or a file where a folder belongs, stops the run before
  anything is read or written: `설정 문제: 캐시 폴더 안의 <name>이(가) 링크나 정션(다른 곳을 가리키는 폴더)입니다...`
  (exit 2). The link is never followed, written through or removed: look at it, remove the link (the place it
  points to stays as it is), or empty the cache folder, and run again;
- a stage folder counts as cached only when it holds no link or junction, no file with a second name (hard link), and
  a `meta.json` that names this stage and key, and its `result.json` passes the stage's check (a JSON object; for the
  decode, a duration that matches its `mix.wav`). Anything else is removed without following links (a link inside is
  removed as a name, a hard-linked file loses only this name; a read-only file with one name is made writable first)
  and computed again. A stage folder that cannot be removed (a file held open by another program) stops the run with
  one line naming `<song-id>\<stage folder>` and saying to delete that recording's folder; an unexpected error while
  cached results are in use is reported the same way (`캐시에서 읽은 중간 결과가 서로 맞지 않습니다`), never as a hang or
  the same internal error on every run;
- `_url\<id>` and `_probe` must hold only plain files with one name each (a link or second name stops the run with
  `설정 문제: 캐시 폴더의 ...에 이 도구가 만들지 않은 것이 있습니다(...)`, exit 2, before yt-dlp or the GAME probe runs);
  `_url\<id>` is reused only when it holds exactly the downloaded `audio.<ext>` and `yt-dlp_log.txt`, anything else in
  it is cleared;
- files are written through a new temporary name and a rename, so a link planted at a file name is replaced, never
  written through.

mabi-ear's numerical libraries keep their own caches (numba, librosa; they can hold pickled code) in
`<mabi-ear package>\.cache`, the same folder its MCP launcher uses, never in this tool's cache. When that folder is not
writable, the worker uses a new temporary folder for that run and removes it at exit. Caches of versions before
0.8.0 may still hold an `_ear_cache` folder; it is no longer used and can be deleted.

## Programs this tool starts

Every program is a real executable found in trusted places only, and untrusted text reaches it only as separate list
arguments (no shell, never `shell=True`):

| Program | Found from | Checks | Working folder | Untrusted text it receives |
|---|---|---|---|---|
| mabi-ear's python | `--ear-python` / `MABIEAR_PYTHON` / `local.json` / `<mabi-ear package>\.venv` | real `.exe` (Windows program header) | the new stage folder | none: paths go in a JSON job file; started with `-I` (isolated) |
| GAME's python | `<GAME folder>\.venv` | real `.exe` | the GAME folder (configuration: GAME imports its own code from there) | none (cache paths, a checked `--lang`) |
| yt-dlp | `--yt-dlp` / `YT_DLP` / `local.json` / PATH folders only | real `.exe` | a new, empty folder made for that run (below `<cache>\_url`), removed afterwards | the URL, after `--`; configuration files, plugins, its cache and remote components switched off; a small environment |

No `ffmpeg`, `ffprobe`, `nvidia-smi`, `git` or `where` is ever started: decoding uses soundfile and PyAV inside the
process, and every WAV in the cache is read with soundfile (librosa's own loader is not used because its fallback
starts an `ffmpeg` found by a search that includes the current folder). A `.cmd`, `.bat`, `.ps1`, a file without an
extension, or a script renamed `.exe` is refused with `설정 문제: <program>은(는) 실행 파일(.exe)이어야 합니다` (exit 2),
because cmd.exe would re-read the arguments as a command line.

A process monitor also shows cmd.exe running `ver`, once in this tool and once in every mabi-ear worker: Python's own
`platform` module starts it (through `numpy`) to read the Windows version. It is cmd.exe from `ComSpec` with the fixed
text `ver`, a built-in command, so nothing is looked up; it is harmless and not something this tool chooses.

Nothing is loaded from the folder the tool is started in (0.8.0): `-P` keeps it off the import path, and the tool
moves to its install folder before any library loads. The worker and GAME run in folders this tool made or the user
configured, yt-dlp in a new empty folder.

## Audio from a URL (optional, off by default)

`--url <URL>` runs a yt-dlp **the user installed** (found by `--yt-dlp <path>`, `YT_DLP`, or PATH; punchstrip-draft
never downloads yt-dlp) to fetch audio only into the cache, then processes it like a file. Conditions and behaviour:

- It is used only when `--url` is given; there is no other network access during a run.
- Before fetching, it prints a notice: the user must have the right to download that audio; video sites' terms
  usually forbid downloading without permission. Ask the user before using `--url`.
- The URL is untrusted text and is checked before anything is written or run: scheme `http` or `https` with a host,
  at most 2000 characters, no whitespace or control character, not starting with `-`, and none of
  ``" ' \ < > ^ | ` { }`` (quotes, the backslash, and characters a web address never holds unencoded). The host
  itself must be plain ASCII letters, digits, `-`, `_` and dots (or an IPv6 address in brackets) without `%`: yt-dlp
  turns fullwidth digits, ideographic full stops, circled digits and percent-encoding into an ordinary address before
  it connects, so such a host is refused whatever the user allowed (an international domain name works in its
  `xn--` form). A host that is not a public internet address is refused: `localhost`, `127.0.0.1` and its short
  forms such as `127.1`, `::1`, `10.x`, `172.16–31.x`, `192.168.x`, `169.254.x`, `100.64–127.x` (the shared range
  Tailscale uses), `0.0.0.0`, documentation and reserved ranges, and IPv6 forms that carry such an IPv4 address
  (`::ffff:`, 6to4 `2002:`, Teredo, NAT64). So a URL from a web page cannot make yt-dlp call a service on this PC, a
  router or a home server; the user (not the agent) can allow it by setting the environment variable
  `PUNCHSTRIP_ALLOW_LOCAL_URL=1`. Not caught by this rule: a host name that only resolves to such an address (for
  example a wildcard DNS service) and a redirect to one, because yt-dlp resolves and follows them itself. Everything
  else a real address holds is accepted, including `&`, `%` (percent-encoding in the path or query), `!`, `;`, `=`,
  `(`, `)` and non-ASCII letters in the path, so `...watch?v=<id>&list=...&t=42s` and signed download links work as copied. A refused URL stops with
  `입력 문제: --url을 쓸 수 없습니다: ...` (exit 2); copy the address again from the browser's address bar.
- Why `&` and `%` are safe here: yt-dlp must be a real program (below), it is started from an argument list without a
  shell, and the URL comes after `--`. Neither character means anything to Windows when no cmd.exe is involved.
- yt-dlp must be a real program: on Windows a `.exe` with a Windows program header, decided from the file the path
  resolves to (a link is followed first). `.cmd`, `.bat`, `.ps1` and files without an extension are refused (exit 2,
  `설정 문제: yt-dlp은(는) 실행 파일(.exe)이어야 합니다`), because cmd.exe would re-read the URL as part of a
  command line. Without `--yt-dlp` / `YT_DLP` / `local.json`, `yt-dlp.exe` is looked up in the PATH folders only,
  never in the current folder; a bare name given to `--yt-dlp` is looked up the same way.
- The command is `yt-dlp --ignore-config --no-plugin-dirs --no-cache-dir --no-remote-components -f
  "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio/best" --no-playlist --no-progress --no-warnings -o
  <run folder>\audio.%(ext)s -- <URL>`, started directly (no shell), each argument passed as it is. The `--` means a
  URL is never read as an option. Timeout 600 s. Needs a yt-dlp from late 2025 or newer (tested with 2026.12.12); an
  older one stops with "no such option".
- What yt-dlp could read besides its command line, and what this tool does about each (0.8.0):
  - configuration files: `yt-dlp.conf` in its working folder ("home" configuration), next to the program
    ("portable"), in `%APPDATA%` and the user's profile ("user"), and `--config-locations`: all off
    (`--ignore-config` first on the line, no `--config-locations`).
  - plugins (`yt-dlp-plugins` folders next to the configuration folders and on the import path): off
    (`--no-plugin-dirs`).
  - its cache of downloaded player code and signatures (`%LOCALAPPDATA%` / `XDG_CACHE_HOME`): off (`--no-cache-dir`).
  - remote components (code it could fetch for JavaScript challenges): off (`--no-remote-components`; the official
    `.exe` carries what it needs).
  - helper programs (`ffmpeg`, `ffprobe`, a JavaScript runtime such as `deno`): looked up by yt-dlp itself, in its own
    folder and the PATH folders. It runs in a new, empty folder made for this run (`<cache>\_url\<id>.dl-<random>`,
    removed afterwards) with `NoDefaultCurrentDirectoryInExePath=1`, so a planted `deno.exe` or `ffmpeg.exe` in the
    caller's folder or in the cache is never found. yt-dlp's own folder and PATH are the user's configuration.
  - environment variables: only the system folders, TEMP/TMP, the user profile folders, proxy and certificate
    settings, and PATH with its absolute entries; no `PYTHON*` or other variables.
  Only the audio file it wrote is moved to `<cache>\_url\<id>\audio.<ext>`. That folder is reused for the same URL
  only when it holds exactly that file and `yt-dlp_log.txt`; anything else in it is cleared first. A link, junction
  or second file name in `_url` stops the run (see the rules under [Cache](#cache)).
- Missing yt-dlp: exit 2 with the fix. yt-dlp failure: exit 2, log in `<cache>\_url\<id>\yt-dlp_log.txt`.
- m4a needs no ffmpeg (PyAV decodes it).
