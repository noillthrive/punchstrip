"""Optional URL input (off by default): run a yt-dlp the USER installed to fetch audio only into the cache.

Nothing is downloaded automatically: yt-dlp is found via --yt-dlp, env YT_DLP, or PATH, and never fetched here.
Audio-only m4a needs no ffmpeg (PyAV decodes it).

The URL is untrusted text. These rules keep it from ever becoming a command:
- yt-dlp must be a real program (on Windows a PE ``.exe``, decided from the resolved file, not from the name typed;
  ``config.real_program``). A ``.cmd``/``.bat`` file would be run through cmd.exe, which re-parses the arguments:
  ``&`` in a URL would start a second command. Scripts (``.cmd``, ``.bat``, ``.ps1``, files without an extension) are
  refused. A bare name is looked up in the PATH folders only, never in the current folder.
- it is started from an argument list (CreateProcess, no shell), and the URL comes after ``--``, so it is never an
  option. Under these two rules ``&``, ``%``, ``!``, ``;`` and the other characters a URL may hold mean nothing.
- the URL itself is checked (``check_url``): http or https with a host, at most MAX_URL characters, no whitespace or
  control characters, no quotes, no backslash and none of the characters a URL can never hold unencoded
  (``< > ^ | ` { }``), not starting with ``-``. The host must be plain ASCII letters, digits, ``-``, ``_`` and dots
  (or an IPv6 literal), without ``%``: yt-dlp normalises fullwidth digits, ideographic full stops and percent-encoding
  before it connects. A host that is not a public internet address (this PC, the local network, CGNAT 100.64/10,
  reserved ranges, IPv6 forms that carry such an IPv4 address; localhost) is refused unless the user set
  PUNCHSTRIP_ALLOW_LOCAL_URL=1. Not seen: a DNS name that resolves to such an address, and a redirect to one.

yt-dlp itself reads more than its command line: configuration files (``yt-dlp.conf`` in its working folder, next to
the program, in the user's profile), plugin folders, a cache of downloaded player code, helper programs (ffmpeg, a
JavaScript runtime) looked up by name. Nothing of that may come from a folder somebody else could fill, so (0.8.0):
- ``--ignore-config`` (no configuration file at all, not even the portable one next to the program),
  ``--no-plugin-dirs``, ``--no-cache-dir`` and ``--no-remote-components`` come first on its command line;
- it runs in a new, empty folder made for this run only (below ``<cache>\\_url``), never in the caller's folder or a
  cache folder that already holds something: a planted ``yt-dlp.conf`` or ``deno.exe`` there is never seen. Only the
  audio file it wrote is moved into ``_url\\<id>``; the run folder is then removed;
- its environment is the few variables a download needs (system folders, PATH with absolute entries only, TEMP,
  proxy and certificate settings) plus NoDefaultCurrentDirectoryInExePath=1, so a helper program is looked up in the
  PATH folders and yt-dlp's own folder only.
- ``_url\\<id>`` is reused only when it holds exactly one ``audio.<ext>`` and the log, as real files with one name
  each; anything else in it is cleared (links and second names stop the run, as everywhere in the cache).
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from .cache import is_link, one_at_a_time, plain_problem, remove_tree, safe_dir, write_text_new
from .config import InputError, SetupError, WorkerError, real_program

NOTICE = ("알림: 이 주소의 오디오를 받을 권리는 사용자에게 있어야 합니다. "
          "동영상 사이트 약관은 보통 허락 없는 내려받기를 금지합니다.")

# Never in a URL given to this tool: quotes and the backslash, and the characters RFC 3986 does not allow unencoded
# (< > ^ | ` { }). Everything a real address holds passes (& % ! ; = ? # ( ) and non-ASCII letters in the path
# included; the host has its own, stricter rule, host_notation_problem): the
# program is a real .exe started from an argument list without a shell, and the URL follows "--".
BAD_CHARS = set('"' + "'" + chr(92) + '<>^|`{}')
MAX_URL = 2000
ALLOW_LOCAL_ENV = "PUNCHSTRIP_ALLOW_LOCAL_URL"

# First on yt-dlp's command line: no configuration file, plugin folder, cache or remote component is ever read.
YTDLP_FIXED = ["--ignore-config", "--no-plugin-dirs", "--no-cache-dir", "--no-remote-components"]
# The only environment variables yt-dlp gets (compared without case, as Windows does).
ENV_KEEP = {k.upper() for k in (
    "SystemRoot", "windir", "ComSpec", "PATHEXT", "SystemDrive", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
    "LOCALAPPDATA", "ProgramData", "ProgramFiles", "ProgramFiles(x86)", "CommonProgramFiles",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "LANG", "LC_ALL",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE")}
NOT_AUDIO = (".part", ".ytdl", ".json", ".tmp", ".temp", ".conf", ".exe", ".dll", ".py", ".txt")
STALE_RUN_SECONDS = 6 * 3600


def _yes(v) -> bool:
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


# A host as yt-dlp would use it: ASCII letters, digits, "-", "_" and dots, or an IPv6 literal (urlsplit drops the
# brackets). Anything else is refused before the address check: yt-dlp NFKC/IDNA-normalises and percent-decodes
# the host before it connects, so "１２７.０.０.１", "127。0。0。1", "①②⑦.0.0.1" or "%31%32%37.0.0.1" would reach
# 127.0.0.1 although they are no address here. An international domain name still works in its xn-- form.
_NAME_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789-_.")
_V6_CHARS = set("0123456789abcdef:.")
# IPv6 ranges that carry an IPv4 address: the IPv4 address is what is reached, so it is checked too
_NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))
_COMPAT = ipaddress.ip_network("::/96")


def host_notation_problem(host: str) -> str | None:
    """Why `host` is not plain enough to check, or None. Refused whatever the user allowed: non-ASCII characters,
    "%" (percent-encoding or an IPv6 zone), and anything but letters, digits, "-", "_" and dots (or an IPv6 literal)."""
    h = host or ""
    if not h.isascii():
        return ("호스트 이름에 영문·숫자 아닌 글자가 있습니다(전각 숫자·마침표, 원 문자 같은 표기는 다른 주소로 바뀔 수 "
                "있어 받지 않습니다). 국제 도메인이면 xn--로 시작하는 표기로 주세요")
    if "%" in h:
        return "호스트 이름에 %가 있습니다(퍼센트 인코딩된 호스트는 받지 않습니다)"
    hl = h.lower()
    if ":" in hl:
        if not set(hl) <= _V6_CHARS:
            return "호스트 이름에 쓸 수 없는 글자가 있습니다"
    elif not set(hl) <= _NAME_CHARS:
        return "호스트 이름에 쓸 수 없는 글자가 있습니다"
    return None


def _embedded_v4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip.sixtofour is not None:
        return ip.sixtofour
    if ip.teredo is not None:
        return ip.teredo[1]
    if any(ip in n for n in _NAT64) or ip in _COMPAT:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return None


def _not_global(ip) -> bool:
    """True for every address that is not a public internet address (ipaddress' is_global, plus the classic flags)."""
    if not ip.is_global:
        return True
    return bool(ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_unspecified or ip.is_reserved
                or ip.is_multicast or getattr(ip, "is_site_local", False))


def local_host(host: str) -> str | None:
    """The address when `host` is not a public internet address (this PC, the local network, CGNAT 100.64/10 as used
    by Tailscale, documentation and reserved ranges, IPv6 transition forms that carry such an IPv4 address), or is
    "localhost"; else None. The host is lower-cased and loses trailing dots first; numeric forms a resolver would also
    accept (127.1, 2130706433, 0x7f.1) count too. Call host_notation_problem first: this check assumes a plain ASCII
    host. A name that only resolves to such an address, and a redirect to one, are not seen here (yt-dlp follows them)."""
    h = (host or "").strip().rstrip(".").lower()
    if not h:
        return None
    if h == "localhost" or h.endswith(".localhost"):
        return h
    ip = None
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        try:
            ip = ipaddress.ip_address(socket.inet_aton(h))     # shorthand IPv4 forms: 127.1, 2130706433, 0x7f.0.0.1
        except (OSError, ValueError):
            return None
    if isinstance(ip, ipaddress.IPv6Address):
        v4 = _embedded_v4(ip)
        if v4 is not None and _not_global(v4):
            return f"{ip} ({v4})"
    if _not_global(ip):
        return str(ip)
    return None


def check_url(url: str) -> str:
    """Return the URL if it is a plain http(s) address safe to hand to a program as one argument, else InputError."""
    bad = None
    if not isinstance(url, str) or not url:
        bad = "주소가 비어 있습니다"
    elif len(url) > MAX_URL:
        bad = f"주소가 {MAX_URL}자보다 깁니다"
    elif url.startswith("-"):
        bad = "주소가 '-'로 시작합니다"
    elif any(ord(c) < 0x20 or ord(c) == 0x7f or c.isspace() for c in url):
        bad = "주소에 공백이나 제어 문자가 있습니다"
    elif any(c in BAD_CHARS for c in url):
        found = " ".join(sorted({c for c in url if c in BAD_CHARS}))
        bad = (f"주소에 쓸 수 없는 문자({found})가 들어 있습니다. 브라우저 주소 창에서 주소를 다시 복사해 주세요"
               "(따옴표나 앞뒤에 붙은 글자가 섞이지 않게)")
    else:
        try:
            u = urlsplit(url)
            host = u.hostname
        except ValueError:
            u, host = None, None
        notation = host_notation_problem(host) if u is not None and host else None
        if u is None or u.scheme.lower() not in ("http", "https") or not host:
            bad = "주소가 http:// 또는 https://로 시작하는 웹 주소가 아닙니다"
        elif notation:
            bad = notation
        else:
            here = local_host(host)
            if here and not _yes(os.environ.get(ALLOW_LOCAL_ENV)):
                bad = (f"주소가 이 PC나 내부망을 가리킵니다({here}). 이 PC나 집 안 기기의 서버에서 받아야 한다면 사용자가 "
                       f"환경 변수를 직접 설정해야 합니다({ALLOW_LOCAL_ENV}=1)")
    if bad:
        raise InputError(f"--url을 쓸 수 없습니다: {bad}. 아무것도 받지 않았습니다.")
    return url


def check_program(yt_dlp: str | os.PathLike) -> Path:
    """Return the resolved yt-dlp program, or SetupError (exit 2) when it is missing or not a real executable. A bare
    name here is one that config found in no PATH folder: it is never looked for in the current folder."""
    if Path(yt_dlp).name == str(yt_dlp):
        raise SetupError(f"yt-dlp를 찾지 못했습니다: PATH 폴더에 {yt_dlp}이(가) 없습니다(지금 폴더는 찾지 않습니다). "
                         "yt-dlp 공식 릴리스의 yt-dlp.exe 경로를 --yt-dlp로 알려 주세요.")
    return real_program(yt_dlp, "yt-dlp", "yt-dlp 공식 릴리스의 yt-dlp.exe 경로를 --yt-dlp로 알려 주세요.")


def ytdlp_env(environ=None) -> dict:
    """The environment yt-dlp runs with: the ENV_KEEP variables, PATH with absolute entries only, and
    NoDefaultCurrentDirectoryInExePath=1 (a helper program is never taken from the working folder)."""
    environ = os.environ if environ is None else environ
    env = {k: v for k, v in environ.items() if k.upper() in ENV_KEEP}
    parts = []
    for d in environ.get("PATH", "").split(os.pathsep):
        d = d.strip().strip('"')
        if d and Path(d).is_absolute():
            parts.append(d)
    env["PATH"] = os.pathsep.join(parts)
    env["NoDefaultCurrentDirectoryInExePath"] = "1"
    return env


def _audio_files(d: Path) -> list[Path]:
    return sorted(p for p in d.iterdir() if p.name.startswith("audio.") and p.suffix.lower() not in NOT_AUDIO
                  and p.is_file() and not is_link(p))


def _cached(d: Path) -> Path | None:
    """The audio of an earlier finished download: `d` holds exactly one audio.<ext> and at most the log."""
    names = {p.name for p in d.iterdir()}
    audio = _audio_files(d)
    if len(audio) == 1 and names <= {audio[0].name, "yt-dlp_log.txt"}:
        return audio[0]
    return None


def _clear(d: Path) -> None:
    """Remove everything inside `d` (links and second names were refused before; remove_tree never follows one)."""
    for p in list(d.iterdir()):
        remove_tree(p)


def _remove_stale_runs(base: Path, key: str) -> None:
    """Run folders of this URL left by a killed run, older than STALE_RUN_SECONDS (a run still going is younger)."""
    now = time.time()
    for p in base.glob(f"{key}.dl-*"):
        try:
            if not is_link(p) and p.is_dir() and now - p.stat().st_mtime > STALE_RUN_SECONDS:
                remove_tree(p)
        except OSError:
            pass


def fetch(url: str, yt_dlp: str | None, cache_root: Path, timeout: int = 600) -> Path:
    check_url(url)
    if not yt_dlp:
        raise SetupError("--url을 쓰려면 직접 설치한 yt-dlp가 필요합니다. --yt-dlp <yt-dlp.exe 경로>, 환경 변수 YT_DLP, "
                         "또는 PATH로 알려 주세요. 이 도구는 yt-dlp를 내려받지 않습니다.")
    exe = check_program(yt_dlp)
    key = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
    with one_at_a_time(cache_root, f"url-{key}", "같은 주소의 소리를 내려받는") as turn:
        return _fetch(turn, url, exe, key, cache_root, timeout)


def _fetch(turn, url: str, exe, key: str, cache_root: Path, timeout: int) -> Path:
    if not os.path.lexists(Path(cache_root) / "_url" / key):
        turn.to_write()
    d = safe_dir(cache_root, "_url", key)
    why = plain_problem(d)
    if why is not None:
        raise SetupError(f"캐시 폴더의 _url\\{d.name}에 이 도구가 만들지 않은 것이 있습니다({why}). 따라가거나 지우지 "
                         "않고 멈췄습니다. 그 폴더를 직접 확인하고 지운 뒤 다시 실행하세요.")
    have = _cached(d)
    if have is not None:
        return have
    turn.to_write()
    _clear(d)                                  # an unfinished download, or files this tool did not put there
    base = d.parent
    _remove_stale_runs(base, key)
    work = Path(tempfile.mkdtemp(prefix=f"{key}.dl-", dir=base))   # new and empty, for this run only
    cmd = [str(exe), *YTDLP_FIXED, "-f", "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio/best", "--no-playlist",
           "--no-progress", "--no-warnings", "-o", str(work / "audio.%(ext)s"), "--", url]   # '--': never an option
    log = d / "yt-dlp_log.txt"
    try:
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=timeout, stdin=subprocess.DEVNULL, cwd=str(work), env=ytdlp_env())
            rc, out, err = p.returncode, p.stdout or "", p.stderr or ""
        except (OSError, subprocess.TimeoutExpired) as e:
            rc, out, err = -1, "", f"{type(e).__name__}: {e}"
        write_text_new(log, out + "\n---\n" + err)        # never through a link planted in the cache
        got = _audio_files(work)
        if rc != 0 or not got:
            raise WorkerError(f"yt-dlp가 오디오를 받지 못했습니다(exit {rc})", log=log, tail=err.strip()[-3000:])
        target = d / got[0].name
        os.replace(got[0], target)
        return target
    finally:
        try:
            remove_tree(work)
        except OSError:
            pass
