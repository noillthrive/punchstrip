"""파일 입출력, 경로 보호, 오류 형식, 메타 JSON 읽기, 오디오 읽기.

이 모듈은 numpy/soundfile/librosa 를 함수 안에서만 부른다(서버 시작을 가볍게).
"""
from __future__ import annotations

import contextlib
import contextvars
import functools
import hashlib
import json
import logging
import math
import os
import re
from pathlib import Path
from typing import Any, Iterable

from . import ANALYSIS_DIR
from .keep import KEPT

log = logging.getLogger("mabiear.io")

META_SCHEMA = "mabibridge.render/1"
ANALYSIS_SR = 22050  # 분석용 샘플레이트(모노로 합친 뒤 리샘플)
PITCH_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# analysis/ -> the repository or unpacked install folder
REPO_ROOT = ANALYSIS_DIR.parent

OUT_ENV = "MABIBRIDGE_OUT"

# Optional project file, the same file and the same lookup as the bridge (mabibridge.engine.ProjectConfig):
# env MABIBRIDGE_PROJECT (a file path, or "none"), else the nearest mabibridge-project.properties above this package.
# The working directory is never searched (0.8.0: an MCP client starts the server in whatever folder the user opened,
# which may be a downloaded repository). "key = value" lines, UTF-8, # or ! comments, no escapes (backslashes
# are literal); paths absolute or relative to the file's folder. Keys: render.dir (bridge), analysis.dir (this server),
# protect (several paths separated by ";") and protect.<anything> (one path each).
PROJECT_FILE = "mabibridge-project.properties"
PROJECT_ENV = "MABIBRIDGE_PROJECT"

# The package folder as the launcher named it: run_ear.py puts its own folder, spelled as run-ear.cmd started it, on
# sys.path. Deliberately not resolved, so a subst drive or a junction is not followed to its target: "above the install
# folder" means the folders above the path the server was started from, the same rule as the bridge's jar folder
# (ProjectConfig.codeDir). Used for the project-file lookup only.
CODE_DIR = Path(os.path.abspath(os.path.dirname(__file__)))


class Project:
    """A loaded project file. `errors`: protect entries that name no usable folder; any error stops the start
    (server.configure), because a protection that silently protects nothing must never happen."""

    def __init__(self, file: Path, render_dir: Path | None, analysis_dir: Path | None, protect: list[Path],
                 warnings: list[str], errors: list[str] | None = None):
        self.file, self.render_dir, self.analysis_dir = file, render_dir, analysis_dir
        self.protect, self.warnings, self.errors = protect, warnings, list(errors or [])


def _unquote(v: str) -> str:
    return v[1:-1] if len(v) >= 2 and v.startswith('"') and v.endswith('"') else v


class BadSetting(ValueError):
    """A path setting that names no usable path. `relative` is True when that is the only problem."""

    def __init__(self, message: str, relative: bool = False):
        super().__init__(message)
        self.relative = relative


_SETTING_BAD_CHARS = set('<>|?*')


def path_setting(name: str, raw: str, base: Path | None = None, example: str = "") -> Path:
    r"""The one normalisation of every path-valued setting: command-line options (--out-dir,
    --protect, --log), environment variables (MABIBRIDGE_OUT, MABIBRIDGE_PROJECT) and project-file keys. The value it
    returns is the one used for the start-up checks and for the effect alike. Same rule as the bridge
    (mabibridge.engine.PathSetting):

    1. spaces around the value are dropped, then one pair of surrounding double quotes, then spaces again;
    2. a quote left inside, an empty value, a control character or one of < > | ? * is refused;
    3. Windows: / becomes \, trailing dots and spaces are dropped from every name as Windows does when it opens the
       path (C:\Songs. is C:\Songs); a name that is only dots and spaces (other than . and ..) is refused;
    4. a relative value is refused (BadSetting.relative) or, with `base`, resolved against it (project-file keys);
       the result is absolute and normalised (.. and a trailing backslash gone)."""
    if raw is None:
        raise BadSetting(f"{name} has no value")
    v = raw.strip()
    if len(v) >= 2 and v.startswith('"') and v.endswith('"'):
        v = v[1:-1].strip()
    if not v:
        raise BadSetting(f"{name} is empty, got: [{raw}]")
    if '"' in v:
        raise BadSetting(f"{name} has a quote character inside the path, got: {raw}")
    bad = sorted({ch for ch in v if ord(ch) < 32 or (os.name == "nt" and ch in _SETTING_BAD_CHARS)})
    if os.name == "nt" and ":" in (v[2:] if len(v) >= 2 and v[1] == ":" else v):
        bad.append(":")
    if bad:
        raise BadSetting(f"{name} is not a usable path (character {' '.join(repr(c) for c in bad)}), got: {raw}")
    if os.name == "nt":
        parts = v.replace("/", "\\").split("\\")
        for i, s in enumerate(parts):
            if not s or s in (".", "..") or (i == 0 and len(s) == 2 and s[1] == ":"):
                continue
            t = s.rstrip(" .")
            if not t:
                raise BadSetting(f"{name} has a name that is only dots or spaces ({s}), got: {raw}")
            parts[i] = t
        v = "\\".join(parts)
    p = Path(v)
    if not p.is_absolute():
        if base is None:
            raise BadSetting(f"{name} must be a full path such as {example} (a relative path would depend on the folder "
                             f"the server was started in), got: {raw}", relative=True)
        p = Path(base) / p
    return Path(os.path.normpath(str(p)))


def locate_project(env: str | None, code_dir: Path | None) -> Path | None:
    """The project file to use, or None. An explicit path is returned even if it does not exist (load warns). Only the
    folders above the package are searched, never the working directory."""
    if env is not None and env.strip():
        if _is_none(env):
            return None
        problem = project_env_problem(env)
        if problem:
            raise ValueError(problem)
        return path_setting(PROJECT_ENV, env)
    if code_dir is None:
        return None
    p = Path(os.path.abspath(code_dir))
    for d in [p, *p.parents]:
        f = d / PROJECT_FILE
        if _is_file_quiet(f):
            return f
    return None


def project_env_problem(env: str | None) -> str | None:
    """Why MABIBRIDGE_PROJECT cannot be used, or None. It must be "none" or a full path: a relative value used to mean
    "relative to the folder the server was started in", which is whatever folder an agent app opened, so it is refused
    at start-up (same rule as the bridge, mabibridge.engine.ProjectConfig.explicitProblem)."""
    if env is None or not env.strip() or _is_none(env):
        return None
    try:
        path_setting(PROJECT_ENV, env)
        return None
    except BadSetting as e:
        if not e.relative:
            return str(e)
    t = _unquote(env.strip()).strip()
    return f"{PROJECT_ENV} must be a full path such as C:\\Songs\\{PROJECT_FILE} (or none), got: {t}"


def _is_none(env: str) -> bool:
    return _unquote(env.strip()).strip().lower() == "none"


# The folder the server was started in, handed over by run-ear.cmd (PUNCHSTRIP_START_DIR via run_ear.py). Used only to
# name a project file that 0.7 would have read there (legacy_candidate); mabi-ear takes absolute paths only.
START_DIR: Path | None = None


def legacy_candidate(env: str | None, code_dir: Path | None, start_dir: Path | None) -> Path | None:
    """The project file that 0.7.x would have used and 0.8.0 does not, or None (same rule as the bridge,
    ProjectConfig.legacyCandidate): nothing set explicitly, nothing above the install, and a file in the starting
    folder or above it. Local drive paths only; nothing in the file is read."""
    if env is not None and env.strip():
        return None
    if start_dir is None or locate_project(None, code_dir) is not None:
        return None
    d = Path(os.path.abspath(start_dir))
    if not re.match(r"^[A-Za-z]:\\", str(d)):
        return None
    for x in [d, *d.parents]:
        f = x / PROJECT_FILE
        if _is_file_quiet(f):
            return f
    return None


def legacy_log_line(f: Path) -> str:
    return (f"project file NOT used: {f} - 0.7.x read a project file in the starting folder or above it; 0.8.0 reads "
            f"one only from {PROJECT_ENV} or above the install folder. Its protected folders are not protected now, so "
            f"the tools that write files refuse until the user chooses: {PROJECT_ENV}={f} to use it, or "
            f"{PROJECT_ENV}=none to ignore it (set it where the MCP client starts the server, then restart)")


def legacy_reply(f: Path) -> str:
    return (f"프로젝트 파일을 읽지 않음: {f} — 0.8.0부터 서버를 띄운 폴더와 그 위의 {PROJECT_FILE}은 읽지 않는다(0.7은 읽었다). "
            f"그 파일의 보호 폴더가 지금은 보호되지 않으므로 파일을 쓰는 도구를 멈춘다. 사용자에게 알리고, 그 파일을 쓰려면 "
            f"{PROJECT_ENV}={f}, 무시하려면 {PROJECT_ENV}=none으로 서버 등록을 고친 뒤 다시 시작하게 할 것")


def load_project(f: Path) -> Project:
    warn: list[str] = []
    errors: list[str] = []
    protect: list[Path] = []
    render = analysis = None
    base = Path(os.path.abspath(f)).parent
    try:
        text = f.read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as e:
        return Project(f, None, None, [], [f"project file not readable: {f}: {e}"])

    def res(where: str, v: str) -> Path | None:
        if not _unquote(v.strip()).strip():
            return None
        return path_setting(where, v, base)

    for n, line in enumerate(text.splitlines(), 1):
        t = line.strip()
        if not t or t.startswith(("#", "!")):
            continue
        if "=" not in t or t.index("=") == 0:
            warn.append(f"{PROJECT_FILE}:{n}: no key = value, ignored")
            continue
        key, value = t.split("=", 1)
        key, value = key.strip().lower(), value.strip()
        where = f"{PROJECT_FILE}:{n}: {key}"
        if key in ("render.dir", "analysis.dir"):
            try:
                if key == "render.dir":
                    render = res(where, value)
                else:
                    analysis = res(where, value)
            except BadSetting as e:
                warn.append(f"{e} - ignored")
        elif key == "protect" or key.startswith("protect."):
            # a blank entry names nothing and is skipped; an entry that names no usable folder stops the start
            parts = value.split(";") if key == "protect" else [value]
            for part in parts:
                try:
                    q = res(where, part)
                except BadSetting as e:
                    errors.append(f"{e} - that folder would not be protected: fix or remove the entry")
                    continue
                if q is not None and q not in protect:
                    protect.append(q)
        else:
            warn.append(f"{PROJECT_FILE}:{n}: unknown key {key}, ignored")
    return Project(f, render, analysis, protect, warn, errors)


def project_found_via(p: "Project | None") -> str:
    """How the project file was found (same wording as the bridge)."""
    if p is None:
        return "none"
    if os.environ.get(PROJECT_ENV, "").strip():
        return "MABIBRIDGE_PROJECT"
    return "above the install folder"


def explicit_file_problem(f: Path) -> str | None:
    """Why a project file named by MABIBRIDGE_PROJECT cannot be used, or None: it does not exist, is not a regular file
    or cannot be read as UTF-8 text (the same read as load_project). Its protected folders would silently protect
    nothing, so the start is refused (0.8.0; it used to warn and run). Same rule as the bridge
    (ProjectConfig.explicitFileProblem)."""
    fix = f": fix the path, or set {PROJECT_ENV}=none to run without a project file"
    # every look at the file is inside the try: on Windows stat() itself can fail (access denied, an unreachable
    # share), and Path.exists() / is_file() re-raise those; the bridge's Files.exists() answers false instead
    try:
        if not f.exists():
            return f"{PROJECT_ENV} names a project file that does not exist: {f}{fix}"
        if not f.is_file():
            return f"{PROJECT_ENV} names something that is not a file: {f}{fix}"
        f.read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as e:
        return f"{PROJECT_ENV} names a project file that cannot be read: {f} ({type(e).__name__}){fix}"
    return None


def _is_file_quiet(f: Path) -> bool:
    """Path.is_file() that answers False when the file cannot even be looked at (stat fails: access denied, an
    unreachable share), as the bridge's Files.isRegularFile() does. Used by the searches above the install folder and
    the starting folder, which must never stop the start with a traceback."""
    try:
        return f.is_file()
    except (OSError, ValueError):
        return False


def find_project() -> Project | None:
    env = os.environ.get(PROJECT_ENV)
    f = locate_project(env, CODE_DIR)
    if f is None:
        return None
    p = load_project(f)
    if env is not None and env.strip():           # named explicitly ("none" was answered by locate_project)
        problem = explicit_file_problem(f)
        if problem:
            p.errors.insert(0, problem)           # server.main / configure stop at start with this line
    return p


# Bad argument code shared with the bridge. mabi-ear 0.2.0 and older returned "INVALID_ARGS"; error bodies now
# carry error = "BAD_ARGUMENT" and error_alias = "INVALID_ARGS" so old callers that test either name still work.
BAD_ARGUMENT = "BAD_ARGUMENT"
LEGACY_BAD_ARGUMENT = "INVALID_ARGS"


class EarError(Exception):
    """도구 실패. server 가 MCP isError 응답 {ok:false, error, message, details} 로 바꾼다."""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict:
        d = {"ok": False, "error": self.code, "message": self.message, "details": self.details}
        if self.code == BAD_ARGUMENT:
            d["error_alias"] = LEGACY_BAD_ARGUMENT  # mabi-ear <= 0.2.0 called this INVALID_ARGS
        return d


# ---------------------------------------------------------------- 설정(서버 실행 인자)

class _Config:
    def __init__(self) -> None:
        self.out_dir_error: str | None = None
        try:
            self.project: Project | None = find_project()
        except ValueError as e:  # relative MABIBRIDGE_PROJECT: server.configure() stops with this message
            self.project = None
            self.out_dir_error = str(e)
        except OSError as e:     # last net: a look at the file system failed; stop at start with one line, no traceback
            self.project = None
            self.out_dir_error = f"{PROJECT_ENV}: the project file could not be looked up ({type(e).__name__}: {e})"
        # a project file 0.7 would have read near the starting folder (set by server.configure)
        self.unused_project: Path | None = None
        try:
            self.out_dir: Path = default_out_dir(project=self.project)
        except ValueError as e:  # relative MABIBRIDGE_OUT: server.configure() stops with this message
            self.out_dir_error = self.out_dir_error or str(e)
            self.out_dir = REPO_ROOT / "output" / "analysis"
        self.extra_protect: list[Path] = []
        # network (UNC) paths in tool arguments: only from the trusted side (environment or --allow-network-paths)
        self.allow_network: bool = env_allows_network()


# Same opt-in as the bridge (mabibridge.engine.PathGuard): a tool argument never sets it.
NETWORK_ENV = "MABIBRIDGE_ALLOW_NETWORK_PATHS"
NETWORK_FLAG = "--allow-network-paths"
NETWORK_PATH = "NETWORK_PATH"
_YES = {"1", "true", "yes", "on"}


def env_allows_network(env: dict | None = None) -> bool:
    v = (os.environ if env is None else env).get(NETWORK_ENV)
    return v is not None and v.strip().lower() in _YES


def default_out_dir(env: str | None = None, project: "Project | None | bool" = True, repo_root: Path | None = None) -> Path:
    """Default output folder: <MABIBRIDGE_OUT>/analysis (must be absolute, else ValueError); the project file's
    analysis.dir; else <install>/output/analysis (next to the bridge's output/render). project=True = look it up."""
    env = os.environ.get(OUT_ENV) if env is None else env
    if project is True:
        project = find_project()
    root = REPO_ROOT if repo_root is None else repo_root
    if env and env.strip():
        try:
            v = path_setting(OUT_ENV, env)
        except BadSetting as e:
            raise ValueError(f"{OUT_ENV} must be an absolute path (for example C:\\mabi-out), got: {env}"
                             if e.relative else str(e)) from None
        return v / "analysis"
    if project is not None and project is not False and project.analysis_dir is not None:
        return project.analysis_dir
    return root / "output" / "analysis"


CONFIG = _Config()


def protected_roots() -> list[Path]:
    roots: list[Path] = list(CONFIG.project.protect) if CONFIG.project else []
    roots += CONFIG.extra_protect
    return roots


# ---------------------------------------------------------------- 경로 도우미

_DRIVE = re.compile(r"[A-Za-z]:\Z")
_DEVICE = re.compile(r"(CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]|CONIN\$|CONOUT\$|CLOCK\$)\Z",
                     re.IGNORECASE)


def is_local_root(p: Path | str) -> bool:
    r"""Windows: the absolute path starts at a drive letter (C:\). UNC (\\host\share), \\?\ and \\.\ are not
    local. Elsewhere every absolute path is local. Pure string work, no file access."""
    if os.name != "nt":
        return True
    drive = os.path.splitdrive(os.path.abspath(str(p)))[0]
    return bool(_DRIVE.match(drive))


def _device_name(value: str) -> str | None:
    if os.name != "nt":
        return None
    for part in re.split(r"[\\/]+", value):
        base = part.split(".", 1)[0].rstrip(" .")
        if _DEVICE.match(base):
            return part
    return None


def require_local(value: str, arg: str) -> None:
    """Refuse a path whose root is not a local drive letter (NETWORK_PATH) unless the server opted in, and Windows
    device names (BAD_ARGUMENT). Called before any file access: opening a UNC path makes Windows sign in to that host
    over SMB."""
    dev = _device_name(value)
    if dev is not None:
        raise EarError("BAD_ARGUMENT", f"'{arg}': Windows 장치 이름({dev})은 파일 이름으로 쓸 수 없습니다.",
                       {"arg": arg, "path": value, "device_name": dev})
    if not CONFIG.allow_network and not is_local_root(value):
        raise EarError(NETWORK_PATH, f"'{arg}': 네트워크 경로(\\\\host\\share)는 쓰지 않습니다 — 로컬 드라이브 경로(C:\\…)를 "
                       f"쓰세요. 공유 폴더에서 일해야 하면 서버를 {NETWORK_FLAG} 또는 환경 변수 {NETWORK_ENV}=1로 띄웁니다.",
                       {"arg": arg, "path": value, "opt_in": f"{NETWORK_ENV}=1 or {NETWORK_FLAG}"})


def _norm(p: Path | str) -> str:
    """Real path (junctions and symlinks of the existing part resolved, like the bridge), case-folded. A network path
    while network paths are refused stays as written (no file access, so a path read from a file never reaches SMB)."""
    a = os.path.abspath(str(p))
    if not CONFIG.allow_network and not is_local_root(a):
        return os.path.normcase(a).rstrip("\\/")
    return os.path.normcase(os.path.realpath(a)).rstrip("\\/")


def _nearest_existing(a: str) -> str | None:
    x = a
    while not os.path.exists(x):
        up = os.path.dirname(x)
        if up == x:
            return None
        x = up
    return x


def _same_file(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return _norm(a) == _norm(b)


def is_within(child: Path | str, parent: Path | str) -> bool:
    """child is parent or inside it. First the real-path strings, then file identity (os.path.samefile: volume serial
    and file index on Windows) of the child's nearest existing ancestor (and of its real path) and every folder above
    it, so UNC loopback (with the opt-in), subst drives, junctions, links, 8.3 names and case all match. Callers pass
    paths that went through require_local or came from the trusted side."""
    c, p = _norm(child), _norm(parent)
    if c == p or c.startswith(p + os.sep):
        return True
    pa = os.path.abspath(str(parent))
    if not os.path.exists(pa):
        return False
    near = _nearest_existing(os.path.abspath(str(child)))
    if near is None:
        return False
    starts = [near]
    try:
        real = os.path.realpath(near)
        if real != near:
            starts.append(real)
    except (OSError, ValueError):
        pass
    for s0 in starts:
        x = s0
        while True:
            if _same_file(x, pa):
                return True
            up = os.path.dirname(x)
            if up == x:
                break
            x = up
    return False


_WIN_BAD_CHARS = set('<>"|?*')
_WINERROR_INVALID_NAME = 123  # 파일 이름, 디렉터리 이름 또는 볼륨 레이블 구문이 잘못됨


def is_path_syntax_error(e: BaseException) -> bool:
    """경로 문법 때문에 난 OS 오류인가(Windows WinError 123, EINVAL, 경로 안 NUL 문자)."""
    import errno

    if isinstance(e, ValueError):
        return "null character" in str(e) or "null byte" in str(e)
    if isinstance(e, OSError):
        return getattr(e, "winerror", None) == _WINERROR_INVALID_NAME or e.errno == errno.EINVAL
    return False


def check_path_syntax(value: str, arg: str) -> None:
    """경로 문자열의 문법을 먼저 본다(분석을 돌리기 전에). 틀리면 BAD_ARGUMENT.

    제어문자(코드 0~31)는 어디서나, Windows에서는 < > " | ? * 와 드라이브 뒤가 아닌 ':'도 거절한다.
    마지막으로 os.path.abspath 가 OSError/ValueError 를 내도 BAD_ARGUMENT.
    """
    bad = sorted({f"U+{ord(ch):04X}" for ch in value if ord(ch) < 32})
    if os.name == "nt":
        body = value[4:] if value.startswith("\\\\?\\") else value
        bad += sorted({ch for ch in body if ch in _WIN_BAD_CHARS})
        rest = body[2:] if len(body) >= 2 and body[1] == ":" else body
        if ":" in rest:
            bad.append(":")
    if bad:
        raise EarError("BAD_ARGUMENT", f"'{arg}' 경로에 쓸 수 없는 문자가 있습니다: {' '.join(bad)}",
                       {"arg": arg, "path": value, "bad_chars": bad})
    try:
        os.path.abspath(value)
    except (OSError, ValueError) as e:
        raise EarError("BAD_ARGUMENT", f"'{arg}' 경로의 문법이 잘못됐습니다.",
                       {"arg": arg, "path": value, "reason": str(e)})
    require_local(value, arg)


def input_file(value: Any, arg: str) -> Path:
    """입력 파일 경로 인자를 확인한다. 없으면 FILE_NOT_FOUND."""
    if not isinstance(value, str) or not value.strip():
        raise EarError("BAD_ARGUMENT", f"'{arg}'에 파일 경로(문자열)가 필요합니다.", {"arg": arg})
    check_path_syntax(value.strip(), arg)
    p = Path(value.strip())
    if not p.is_absolute():
        raise EarError("BAD_ARGUMENT", f"'{arg}'는 절대 경로여야 합니다.", {"arg": arg, "path": value})
    if not p.is_file():
        raise EarError("FILE_NOT_FOUND", f"파일이 없습니다: {value}", {"arg": arg, "path": value})
    return p


def write_gate() -> None:
    """The one check every file this server writes passes: while a project file that 0.7 would have
    read is not in use (CONFIG.unused_project, set by server.configure), nothing is written. Called by every
    path check for an output (check_write_dir, hence check_out_dir / plan_output / listen.check_dir) so a tool stops
    before it analyses anything, and again by the write primitives (write_output, write_audio) so a writer that
    skipped the path check still writes nothing. tests/test_write_gate.py walks the registered tool list and keeps
    every write in this module."""
    if CONFIG.unused_project is not None:
        raise EarError("PROJECT_FILE_NOT_USED", legacy_reply(CONFIG.unused_project),
                       {"project_file": str(CONFIG.unused_project), "use": f"{PROJECT_ENV}={CONFIG.unused_project}",
                        "ignore": f"{PROJECT_ENV}=none"})


def check_write_dir(d: Path, arg: str, inputs: Iterable[Path] = ()) -> Path:
    """A folder this server is about to write into: the write gate, then outside every protected folder
    (PROTECTED_PATH, any spelling), then outside the folders of `inputs` (the JSON tools' rule). Both refusals carry the
    documented code PROTECTED_PATH; the second says which folder works (details.use)."""
    write_gate()
    inputs = list(inputs)
    for root in protected_roots():
        if is_within(d, root):
            raise EarError("PROTECTED_PATH", f"보호 폴더 안에는 쓸 수 없습니다: {d}", {arg: str(d), "protected": str(root)})
    for inp in inputs:
        if is_within(d, inp.parent):
            use = _folder_beside(inputs)
            raise EarError("PROTECTED_PATH", f"출력 폴더를 입력 파일이 있는 폴더({inp.parent})나 그 아래로 지정할 수 없습니다: {d}. "
                           + (f"바로 옆 폴더를 쓰세요. 예: {use}" if use else "입력 파일이 없는 다른 폴더를 지정하세요."),
                           {arg: str(d), "input": str(inp), **({"use": str(use)} if use else {})})
    return d


def _folder_beside(inputs: list[Path]) -> Path | None:
    """A folder next to an input's folder that check_write_dir would take, None when there is none to name."""
    for p in sorted({i.parent for i in inputs}, key=lambda x: (len(x.parts), str(x))):
        beside = p.with_name(p.name + "_out") if p.name else None
        if beside and not any(is_within(beside, x) for x in [*protected_roots(), *(i.parent for i in inputs)]):
            return beside
    return None


def check_out_dir(out_dir: str | None, inputs: Iterable[Path]) -> Path:
    write_gate()
    if out_dir is None or (isinstance(out_dir, str) and not out_dir.strip()):
        d = CONFIG.out_dir
    else:
        if not isinstance(out_dir, str):
            raise EarError("BAD_ARGUMENT", "'out_dir'는 문자열이어야 합니다.", {"arg": "out_dir"})
        check_path_syntax(out_dir.strip(), "out_dir")
        d = Path(out_dir.strip())
        if not d.is_absolute():
            raise EarError("BAD_ARGUMENT", "'out_dir'는 절대 경로여야 합니다.", {"out_dir": out_dir})
    return check_write_dir(d, "out_dir", inputs)


def check_name(name: Any, fallback_from: Path) -> str:
    if name is None or (isinstance(name, str) and not name.strip()):
        stem = fallback_from.name
        for suf in (".meta.json", ".json", ".wav", ".flac", ".mp3"):
            if stem.lower().endswith(suf):
                stem = stem[: -len(suf)]
                break
        else:
            stem = Path(stem).stem
        return stem
    if not isinstance(name, str):
        raise EarError("BAD_ARGUMENT", "'name'은 문자열이어야 합니다.", {"arg": "name"})
    n = name.strip()
    bad = set('\\/:*?"<>|')
    if any(ch in bad or ord(ch) < 32 for ch in n) or n in (".", "..") or len(n) > 120:
        raise EarError("BAD_ARGUMENT", "'name'에는 경로 구분자나 금지 문자를 쓸 수 없습니다(120자 안).", {"name": name})
    return n


def plan_output(out_dir: str | None, name: str, suffix: str, overwrite: bool, inputs: Iterable[Path],
                derived: Iterable[Path] = ()) -> Path:
    """출력 파일 경로를 정하고 보호·중복을 확인한다(파일은 아직 만들지 않는다).

    inputs: 원본 입력(렌더 WAV·메타·원곡). 출력 폴더가 이 파일들의 폴더 안이면 PROTECTED_PATH.
    derived: 이 서버가 만든 분석 JSON(align_json 등). 같은 출력 폴더에 있어도 되지만 덮어쓰지는 않는다.
    """
    inputs = list(inputs)
    derived = list(derived)
    d = check_out_dir(out_dir, inputs)
    target = d / f"{name}{suffix}"
    for inp in inputs + derived:
        if _norm(target) == _norm(inp):
            raise EarError("PROTECTED_PATH", "출력 파일이 입력 파일과 같습니다.", {"path": str(target)})
    if target.exists() and not overwrite:
        raise EarError("EXISTS", f"이미 파일이 있습니다(덮어쓰려면 overwrite: true): {target}",
                       {"path": str(target)})
    return target


def _prepare_write(target: Path) -> None:
    """Every write primitive starts here: the write gate and the protected folders once more (a caller that skipped
    check_write_dir still writes nothing it should not), then the target's folder is created."""
    check_write_dir(target.parent, "path")
    target.parent.mkdir(parents=True, exist_ok=True)


def write_output(target: Path, text: str, overwrite: bool) -> None:
    tmp = temp_name(target)
    try:
        _prepare_write(target)
        with open(tmp, "x", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except (OSError, ValueError) as e:
        if is_path_syntax_error(e):
            raise EarError("BAD_ARGUMENT", f"출력 경로의 문법이 잘못됐습니다: {target}",
                           {"path": str(target), "reason": str(e)})
        raise
    try:
        publish(tmp, target, overwrite)
    finally:
        if tmp.exists():
            tmp.unlink()
    log.info("wrote %s", target)


def write_audio(target: Path, y, sr: int, subtype: str, overwrite: bool) -> None:
    """Atomic WAV write (temp file + replace/link), same EXISTS semantics as write_output."""
    sf = _sf()
    tmp = temp_name(target, ".wav")
    try:
        _prepare_write(target)
        sf.write(str(tmp), y, sr, subtype=subtype, format="WAV")
    except (OSError, ValueError) as e:
        if tmp.exists():
            tmp.unlink()
        if is_path_syntax_error(e):
            raise EarError("BAD_ARGUMENT", f"출력 경로의 문법이 잘못됐습니다: {target}", {"path": str(target)})
        raise
    try:
        publish(tmp, target, overwrite)
    finally:
        if tmp.exists():
            tmp.unlink()
    log.info("wrote %s", target)


def temp_name(target: Path, suffix: str = "") -> Path:
    """A temp file name next to target, unique per process and call."""
    import uuid
    return target.with_name(f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:12]}.tmp{suffix}")


def publish(tmp: Path, target: Path, overwrite: bool) -> None:
    """Move a finished temp file to target. overwrite=False never replaces a file that appeared in the meantime:
    a hard link (atomic, fails if target exists), or where links are unavailable an exclusive create ("xb") + copy."""
    if overwrite:
        os.replace(tmp, target)
        return
    try:
        os.link(tmp, target)
        return
    except FileExistsError:
        raise EarError("EXISTS", f"이미 파일이 있습니다: {target}", {"path": str(target)})
    except OSError:
        pass
    import shutil
    try:
        with open(target, "xb") as dst, open(tmp, "rb") as src:
            shutil.copyfileobj(src, dst, 1 << 20)
    except FileExistsError:
        raise EarError("EXISTS", f"이미 파일이 있습니다: {target}", {"path": str(target)})


def _clean(obj: Any) -> Any:
    """JSON 으로 쓸 수 있게 numpy 값과 NaN 을 정리한다."""
    try:
        import numpy as np  # 이미 불렸을 때만 비용 없음
    except Exception:  # pragma: no cover
        np = None
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if np is not None:
        if isinstance(obj, np.ndarray):
            return _clean(obj.tolist())
        if isinstance(obj, np.generic):
            obj = obj.item()
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    return obj


def dumps(obj: Any) -> str:
    return json.dumps(_clean(obj), ensure_ascii=False, indent=1)


def write_json(target: Path, data: dict, overwrite: bool) -> None:
    write_output(target, dumps(data) + "\n", overwrite)


def r(x: float | None, nd: int = 3) -> float | None:
    if x is None:
        return None
    x = float(x)
    if math.isnan(x) or math.isinf(x):
        return None
    return round(x, nd)


# ---------------------------------------------------------------- JSON 입력

def read_json(path: Path, arg: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise EarError("BAD_ARGUMENT", f"JSON을 읽지 못했습니다: {path}", {"arg": arg, "reason": str(e)})
    if not isinstance(data, dict):
        raise EarError("BAD_ARGUMENT", f"JSON 최상위가 객체가 아닙니다: {path}", {"arg": arg})
    return data


def load_meta(path: Path, arg: str = "render_meta") -> dict:
    """mabibridge.render/1 메타 JSON 을 읽어 measures 표를 검사·정리한다."""
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            meta = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise EarError("META_INVALID", f"메타 JSON을 읽지 못했습니다: {path}", {"arg": arg, "reason": str(e)})
    if not isinstance(meta, dict) or meta.get("schema") != META_SCHEMA:
        got = meta.get("schema") if isinstance(meta, dict) else None
        raise EarError("META_INVALID", f"메타 스키마가 '{META_SCHEMA}'가 아닙니다.",
                       {"arg": arg, "path": str(path), "schema": got})
    ms = meta.get("measures")
    if not isinstance(ms, list) or not ms:
        raise EarError("META_INVALID", "메타에 'measures' 표가 없거나 비어 있습니다.", {"arg": arg, "path": str(path)})
    out = []
    for i, m in enumerate(ms):
        try:
            num = int(m["measure"])
            s = float(m["start_sec"])
            e = float(m["end_sec"])
        except (KeyError, TypeError, ValueError):
            raise EarError("META_INVALID", f"measures[{i}]에 measure/start_sec/end_sec가 없습니다.",
                           {"arg": arg, "index": i})
        if not (e > s) or s < 0:
            raise EarError("META_INVALID", f"measures[{i}]의 시간이 잘못됐습니다(start {s}, end {e}).",
                           {"arg": arg, "index": i})
        beats_raw = m.get("beats")
        beats: list[float]
        if isinstance(beats_raw, list) and beats_raw and all(isinstance(b, (int, float)) for b in beats_raw):
            beats = [float(b) for b in beats_raw]
            # 박이 마디 기준 상대 시각으로 적힌 경우(첫 박 0, 마디 시작 > 0) 절대 시각으로 바꾼다
            if s > 0.01 and abs(beats[0]) < 1e-6:
                beats = [b + s for b in beats]
            beats = [b for b in beats if s - 1e-3 <= b < e - 1e-3] or [s]
        else:
            beats = [s]
        tick, sig = m.get("tick"), m.get("sig")
        out.append({"measure": num, "start_sec": s, "end_sec": e, "beats": beats,
                    "tick": tick if isinstance(tick, int) and not isinstance(tick, bool) else None,
                    "sig": sig if isinstance(sig, str) else None})
    out.sort(key=lambda m: m["start_sec"])
    meta = dict(meta)
    meta["measures"] = out
    return meta


def select_measures(meta: dict, from_measure: Any, to_measure: Any) -> list[dict]:
    for arg, v in (("from_measure", from_measure), ("to_measure", to_measure)):
        if v is not None and (not isinstance(v, int) or isinstance(v, bool)):
            raise EarError("BAD_ARGUMENT", f"'{arg}'는 정수(마디 번호, 1부터)여야 합니다.", {arg: v})
    lo = from_measure if from_measure is not None else -10**9
    hi = to_measure if to_measure is not None else 10**9
    if lo > hi:
        raise EarError("BAD_ARGUMENT", "from_measure가 to_measure보다 큽니다.", {"from": lo, "to": hi})
    sel = [m for m in meta["measures"] if lo <= m["measure"] <= hi]
    if not sel:
        raise EarError("BAD_ARGUMENT", "고른 범위에 마디가 없습니다.",
                       {"from_measure": from_measure, "to_measure": to_measure,
                        "available": [meta["measures"][0]["measure"], meta["measures"][-1]["measure"]]})
    return sel


def beat_segments(m: dict) -> list[tuple[float, float]]:
    b = list(m["beats"]) + [m["end_sec"]]
    return [(b[i], b[i + 1]) for i in range(len(b) - 1) if b[i + 1] > b[i]]


# ---------------------------------------------------------------- 오디오

FLOAT_MAX = 3.4028234663852886e38       # the largest 32-bit float: infinity passes it, and NaN fails every comparison
BLOCK = 262144                          # frames of a file that is read piece by piece
# What a tool does about a damaged sample: only it is 0; it and the other channels at that moment; what holds it is not judged
VALUES, FRAMES, LEFT_OUT = "values", "frames", "left_out"
BACK_SEC = 60                           # kept of a file that is decoded from its beginning on
RUN_UP = 65536                          # frames decoded before the ones that are wanted when a decoder is told to seek
FAR = 4 * BLOCK                         # frames ahead from which seeking is quicker than decoding on
_files_read: contextvars.ContextVar[dict | None] = contextvars.ContextVar("files read", default=None)
_decoders: contextvars.ContextVar[dict | None] = contextvars.ContextVar("files decoded in parts", default=None)
_identities: contextvars.ContextVar[dict | None] = contextvars.ContextVar("files identified", default=None)


def _change_time(path: str) -> int:
    """When the file system last saw the file change, which a copy that keeps the time of its source does not carry over. 0 where it cannot
    be asked or, as on FAT and exFAT drives, does not exist."""
    if os.name != "nt":
        return os.stat(path).st_ctime_ns
    import ctypes

    k = _kernel32()
    h = k.CreateFileW(path, 0x80, 7, None, 3, 0, None)      # to read attributes only; everybody else may read, write and delete it
    if h in (None, ctypes.c_void_p(-1).value):
        return 0
    try:
        times = (ctypes.c_longlong * 5)()                   # created, read, written, changed; attributes
        return times[3] if k.GetFileInformationByHandleEx(h, 0, times, ctypes.sizeof(times)) else 0
    finally:
        k.CloseHandle(h)


@functools.lru_cache(maxsize=1)
def _kernel32():
    import ctypes
    from ctypes import wintypes as w

    k = ctypes.WinDLL("kernel32")
    k.CreateFileW.restype = w.HANDLE
    k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    k.GetFileInformationByHandleEx.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    k.CloseHandle.argtypes = [w.HANDLE]
    return k


def identity(path: Path) -> tuple:
    """What tells a file from the one that was there before: normalised path, size, time of its last writing, number in the file system and
    time of its last change. Asked once per file and call."""
    known, name = _identities.get(), str(path)
    if known is not None and name in known:
        return known[name]
    st = os.stat(name)
    got = _norm(path), st.st_size, st.st_mtime_ns, st.st_ino, _change_time(name)
    if known is not None:
        known[name] = got
    return got


def kept(paths: list[Path], what: tuple, make):
    """``make()``, worked out once for these files as they are (``identity``) and for ``what`` = its name and everything else it depends on.
    What it noted about them (``note_read``) is noted again whenever its value is used, under the paths of the caller. It may read no other
    file, and its value may hold nothing that can be changed in place (``keep.frozen``)."""
    try:
        key = (*what, *(identity(p) for p in paths))
    except OSError:                                         # not there: whoever reads it says so
        return make()
    found, got = KEPT.get(key)
    if not found:
        token = _files_read.set({})
        try:
            value, seen = make(), _files_read.get()
        finally:
            _files_read.reset(token)
        # A file may be there under two spellings, and a warning names it by the one it was first read under.
        said, files = [str(p) for p in paths], [k[0] for k in key[len(what):]]
        got = KEPT.put(key, (value, tuple((said.index(str(p)) if str(p) in said else files.index(k), tuple(sorted(treated)))
                                          for k, (p, treated) in seen.items())))
    for i, treated in got[1]:
        note_read(paths[i], *treated)
    return got[0]


def _sf():
    try:
        import soundfile as sf
    except Exception as e:  # pragma: no cover
        raise EarError("INTERNAL", "soundfile을 불러오지 못했습니다.", {"reason": str(e)})
    return sf


def probe(path: Path) -> dict:
    return dict(kept([path], ("probe",), lambda: tuple(_probe(path).items())))


def kept_block(path: Path, what: tuple, make) -> dict | None:
    """``kept`` for a part of a result (JSON) that names the file: every call is given one of its own."""
    return json.loads(kept([path], (*what, path.name), lambda: json.dumps(make())))


def _probe(path: Path) -> dict:
    sf = _sf()
    try:
        info = sf.info(str(path))
    except Exception as e:
        raise EarError("AUDIO_READ_FAILED", f"오디오를 읽지 못했습니다: {path}",
                       {"path": str(path), "reason": str(e)})
    return {"sample_rate": int(info.samplerate), "channels": int(info.channels), "frames": int(info.frames),
            "duration_sec": info.frames / float(info.samplerate), "format": info.format, "subtype": info.subtype}


def silence_damage(x, limit: float = FLOAT_MAX, treat: str = VALUES):
    """Sets the damaged samples of x (frames x channels), those that are no number or lie beyond ``limit``, to 0 in place: one would
    spoil, or stop, everything that is computed from the frames around it. Every other sample stays. FRAMES as ``treat``, for an
    analysis that needs all channels of a moment (mid and side): also the other channels of a frame that holds one. The numbers of
    these frames."""
    import numpy as np

    if not len(x) or (x.max() <= limit and x.min() >= -limit):
        return np.zeros(0, int)
    broken = ~(np.abs(x) <= limit)
    frames = np.nonzero(broken.any(axis=1))[0]
    x[frames if treat == FRAMES else broken] = 0
    return frames


def read_audio(path: Path, start: int = 0, stop: int | None = None, treat: str = VALUES):
    """(frames x channels float32, rate). ``treat`` = what is done about damaged samples (``silence_damage``); LEFT_OUT: nothing, for
    an analysis that leaves out what holds one."""
    note_read(path, treat)
    info = probe(path)
    if start > 0:
        x = read_part(path, start, info["frames"] if stop is None else stop)
    else:
        try:
            x, _ = _sf().read(str(path), dtype="float32", always_2d=True, stop=stop)
        except Exception as e:
            raise _unreadable(path, e)
        if not info["subtype"].startswith(ANY_FRAME):
            with contextlib.closing(_Prints(path, info["frames"])) as prints:
                for i in range(0, len(x), BLOCK):
                    prints.add(x[i:i + BLOCK])
    if treat != LEFT_OUT:
        silence_damage(x, treat=treat)
    return x, info["sample_rate"]


def _unreadable(path: Path, e: Exception) -> EarError:
    return EarError("AUDIO_READ_FAILED", f"오디오를 읽지 못했습니다: {path}", {"path": str(path), "reason": str(e)})


# Reading in parts. The samples of a part are those of one continuous decode of the file. soundfile seeks to where it already is after
# every read, and a decoder that is told to seek begins anew: the next samples of an MP3 are then others, up to a few thousand of them.
# So the first decode from the beginning leaves a fingerprint of every piece. Later a decoder may seek, with a run-up, and what it gives
# counts only where the fingerprints agree; where one does not, the file is decoded from its beginning, now and from then on.

ANY_FRAME = ("PCM_", "FLOAT", "DOUBLE")     # subtypes of which any frame can be read by itself, also in a FLAC file


class _Prints:
    """The fingerprints of a file's pieces of BLOCK frames, taken from the beginning on as they are decoded; kept when it is closed."""

    def __init__(self, path: Path, frames: int):
        self.path, self.frames, self.known, self.new, self.at = path, frames, _prints(path), [], 0

    def add(self, x) -> None:
        if self.at is None or not (len(x) == BLOCK or self.at + len(x) == self.frames):     # cut off, not a piece of the file
            self.at = None
            return
        if self.at // BLOCK >= len(self.known):
            self.new.append(_print(x))
        self.at += len(x)

    def go_on(self, f) -> None:
        """A file that was begun again because what was known of it did not reach far enough is decoded at least twice as far as that: asking
        for later and later parts then costs a few decodes and not one each, and none costs more than twice what it would alone."""
        with contextlib.suppress(Exception):                # nobody asked for these samples: whoever does is told that they cannot be read
            while self.new and self.at is not None and self.at < min(self.frames, 2 * len(self.known) * BLOCK):
                x = f.read(BLOCK, dtype="float32", always_2d=True)
                if not len(x):
                    return
                self.add(x)

    def close(self) -> None:
        if self.new and len(self.known) + len(self.new) > len(_prints(self.path)):
            with contextlib.suppress(OSError):
                KEPT.put(("prints", identity(self.path)), (*self.known, *self.new))


def _print(x) -> bytes:
    return hashlib.sha256(x).digest()


def _prints(path: Path) -> tuple[bytes, ...]:
    try:
        return KEPT.get(("prints", identity(path)))[1] or ()
    except OSError:
        return ()


class _NotTheSame(Exception):
    """What a decoder gave after a seek is not, or not known to be, what one continuous decode gives."""


def _pieces_from(path: Path, first: int):
    """The pieces of BLOCK frames from the one numbered ``first`` on, by seeking there."""
    prints = _prints(path)
    try:
        with _open(path) as f:
            f.seek(first * BLOCK - RUN_UP)
            f.read(RUN_UP, dtype="float32", always_2d=True)
            at = first * BLOCK
            for want in prints[first:]:
                x = f.read(BLOCK, dtype="float32", always_2d=True)
                if _print(x) != want:
                    KEPT.put(("no seeking", identity(path)), True)
                    raise _NotTheSame
                yield x
                at += len(x)
            if at == f.frames:
                return
    except _NotTheSame:
        raise
    except Exception as e:
        raise _NotTheSame from e
    raise _NotTheSame                                       # past what was decoded so far


def _jump(path: Path, start: int, stop: int):
    """(the pieces of a file from the one that holds the frame ``start`` on, the first frame of that one), None when it is not known that a seek
    gives them up to ``stop``."""
    first = start // BLOCK
    try:
        if first == 0 or stop > len(_prints(path)) * BLOCK or KEPT.get(("no seeking", identity(path)))[0]:
            return None
    except OSError:
        return None
    return _pieces_from(path, first), first * BLOCK


def _open(path: Path):
    """The file, without soundfile's own seeks."""
    sf = _sf()

    class Continuous(sf.SoundFile):
        def seekable(self):
            return False

    return Continuous(str(path))


def audio_pieces(path: Path, stop: int | None = None, size: int = BLOCK):
    """The file from its beginning (to the frame ``stop``), ``size`` frames at a time and as it is: (frames x channels float32, whether
    it is the last piece)."""
    held = None
    try:
        with _open(path) as f:
            left = f.frames if stop is None else min(stop, f.frames)
            whole = size == BLOCK and not f.subtype.startswith(ANY_FRAME)
            with contextlib.closing(_Prints(path, f.frames)) if whole else contextlib.nullcontext() as prints:
                try:
                    while left > 0 and len(x := f.read(min(size, left), dtype="float32", always_2d=True)):
                        if prints is not None:
                            prints.add(x)
                        if held is not None:
                            yield held, False
                        held, left = x, left - len(x)
                    if held is not None:
                        yield held, True
                finally:
                    if prints is not None:
                        prints.go_on(f)
    except Exception as e:
        raise _unreadable(path, e)


class Forward:
    """Parts of a sound that can only be made from its beginning on (``begin`` gives it piece by piece). It goes on where the last part
    ended and keeps ``back`` frames behind that, for a caller that walks through it in shorter parts; for anything earlier it begins anew.
    ``jump`` (start, stop) gives the pieces from a later place on and the frame at which that is, or None (``_jump``)."""

    def __init__(self, begin, back: int, jump=None):
        self.begin, self.back, self.jump, self.pieces = begin, back, jump, None

    def close(self) -> None:
        if self.pieces is not None:
            self.pieces.close()
        self.pieces = None

    def _go_to(self, start: int, stop: int, jump: bool) -> None:
        there = self.pieces is not None and start >= self.first
        if there and start <= self.end + FAR:
            return
        to = self.jump(start, stop) if jump and self.jump is not None else None
        if to is None and there:
            return
        self.close()
        self.pieces, self.first = to or (self.begin(), 0)
        self.kept, self.end = [], self.first

    def read(self, start: int, stop: int):
        """Frames start to stop, fewer when it ends before."""
        try:
            return self._read(start, stop, True)
        except _NotTheSame:
            self.close()
            return self._read(start, stop, False)

    def _read(self, start: int, stop: int, jump: bool):
        import numpy as np

        self._go_to(start, stop, jump)
        out, at, back = None, self.first, self.back if stop - start <= self.back else 0
        known = iter([*self.kept])
        while at < stop:
            x = next(known, None)
            if x is None:
                if (x := next(self.pieces, None)) is None:
                    break
                self.kept.append(x)
                self.end += len(x)
                while len(self.kept) > 1 and self.end - self.first - len(self.kept[0]) >= back:
                    self.first += len(self.kept.pop(0))
            if out is None:
                out = np.empty((stop - start, x.shape[1]), np.float32)
            a, b = max(at, start), min(at + len(x), stop)
            if b > a:
                out[a - start:b - start] = x[a - at:b - at]
            at += len(x)
        return np.zeros((0, 1), np.float32) if out is None else out[:max(0, min(at, stop) - start)]


@contextlib.contextmanager
def parts_kept():
    """While it is open, ``read_part`` goes on in a file where it stopped, instead of from the beginning. One inside another adds nothing."""
    if _decoders.get() is not None:
        yield
        return
    token, known = _decoders.set({}), _identities.set({})
    try:
        yield
    finally:
        for f in _decoders.get().values():
            f.close()
        _decoders.reset(token)
        _identities.reset(known)


def read_part(path: Path, start: int, stop: int):
    """The frames ``start`` to ``stop`` as they are (frames x channels float32), fewer when the file ends before."""
    files, key = _decoders.get(), _norm(path)
    if files is None or key not in files:
        try:
            with _open(path) as f:
                if f.subtype.startswith(ANY_FRAME):
                    f.seek(min(start, f.frames))
                    return f.read(max(0, min(stop, f.frames) - start), dtype="float32", always_2d=True)
                new = Forward(lambda: (x for x, _ in audio_pieces(path)), BACK_SEC * f.samplerate, lambda a, b: _jump(path, a, min(b, frames)))
                frames = f.frames
        except Exception as e:
            raise _unreadable(path, e)
        if files is None:
            with contextlib.closing(new):
                return new.read(start, stop)
        files[key] = new
    return files[key].read(start, stop)


def damaged_frames(path: Path, stop: int | None = None, limit: float = FLOAT_MAX):
    """The numbers of the frames that hold a damaged sample, an array for every piece of the file with one."""
    if probe(path)["subtype"] not in ("FLOAT", "DOUBLE"):   # whole numbers and the lossy formats hold numbers only
        return
    at = 0
    for x, _ in audio_pieces(path, stop):
        frames = silence_damage(x, limit)
        if len(frames):
            yield at + frames
        at += len(x)


@contextlib.contextmanager
def files_noted():
    """While it is open, ``note_read`` keeps the audio files that a tool reads, for ``damaged_files``; with ``parts_kept``."""
    token = _files_read.set({})
    try:
        with parts_kept():
            yield
    finally:
        _files_read.reset(token)


def note_read(path: Path, *treats: str | None) -> None:
    """``treats``: what the reader does about damaged samples (none: this reading decides nothing). ``kept`` notes it again for whoever is
    given what was made of such a reading."""
    files = _files_read.get()
    if files is not None:
        files.setdefault(_norm(path), (path, set()))[1].update(t for t in treats if t)


def names_apart(paths: list[Path]) -> list[str]:
    """What the reader is told each file is called: its name, with as many of its folders as tell it from another of ``paths`` with the
    same name. Never the whole path; where nothing but the drive differs, that is added."""
    rows = [(p.drive.lower(), p.parts[1 if p.anchor else 0:]) for p in paths]
    low = [(drive, tuple(x.lower() for x in parts)) for drive, parts in rows]
    out = []
    for (drive, parts), me in zip(rows, low):
        n = 1
        while any(x != me[1] and x[-n:] == me[1][-n:] for _, x in low):
            n += 1
        out.append("/".join(parts[-n:]) + (f" ({drive.upper()})" if any(d != drive and x == me[1] for d, x in low) else ""))
    return out


def damaged_files(paths: bool = False) -> list[dict]:
    """[{"file", "seconds_at": [[from, to]], "handled"}] of the files noted so far that hold a sample that is not a number: the whole
    seconds with one, of the whole file, whatever part of it the tool was asked for, and what was done about them (VALUES, FRAMES,
    LEFT_OUT). With ``paths`` also the "path", by which a report tells the files of several results apart."""
    files, out = [*(_files_read.get() or {}).values()], []
    for (p, treated), name in zip(files, names_apart([p for p, _ in files])):
        at: list[list[int]] = []
        for s in kept([p], ("damaged seconds",), lambda: _damaged_seconds(p)):
            if at and at[-1][1] == s:
                at[-1][1] = s + 1
            else:
                at.append([s, s + 1])
        if at:
            if probe(p)["channels"] == 1:                   # there is no other channel
                treated = {VALUES if x == FRAMES else x for x in treated}
            out.append({"file": name, **({"path": str(p)} if paths else {}), "seconds_at": at, "handled": sorted(treated)})
    return out


def _damaged_seconds(path: Path) -> tuple[int, ...]:
    rate = probe(path)["sample_rate"]
    return tuple(sorted({s for frames in damaged_frames(path) for s in (frames // rate).tolist()}))


def load_mono(path: Path, sr: int = ANALYSIS_SR, offset: float = 0.0, duration: float | None = None):
    """오디오를 모노(채널 평균)로 합치고 sr 로 리샘플한다. 반환 (y float32, sr)."""
    import numpy as np

    info = probe(path)
    native = info["sample_rate"]
    start = max(0, int(round(offset * native)))
    stop = None if duration is None else min(info["frames"], start + int(round(duration * native)))

    def make():
        data, native_sr = read_audio(path, start, stop)
        y = data.mean(axis=1).astype(np.float32)
        if native_sr != sr and y.size:
            import librosa
            y = librosa.resample(y, orig_sr=native_sr, target_sr=sr, res_type="soxr_hq").astype(np.float32)
        return y

    return kept([path], ("mono", sr, start, info["frames"] if stop is None else stop), make), sr


def db(x: float, floor: float = -120.0) -> float:
    if x <= 0:
        return floor
    return max(floor, 20.0 * math.log10(x))


def audio_stats(path: Path) -> dict:
    """원래 샘플레이트·채널 그대로 peak/RMS(dBFS). 블록 단위로 읽어 메모리를 아낀다."""
    return {k: list(v) if isinstance(v, tuple) else v for k, v in kept([path], ("stats",), lambda: tuple(
        (k, tuple(v) if isinstance(v, list) else v) for k, v in _audio_stats(path).items()))}


def _audio_stats(path: Path) -> dict:
    import numpy as np

    note_read(path, VALUES)
    info = probe(path)
    peak = 0.0
    sumsq = 0.0
    n = 0
    ch_peak = np.zeros(info["channels"])
    ch_sumsq = np.zeros(info["channels"])
    for block, _ in audio_pieces(path):
        silence_damage(block)
        a = np.abs(block)
        ch_peak = np.maximum(ch_peak, a.max(axis=0))
        ch_sumsq += (block.astype(np.float64) ** 2).sum(axis=0)
        n += block.shape[0]
    if n:
        peak = float(ch_peak.max())
        sumsq = float(ch_sumsq.sum())
    rms = math.sqrt(sumsq / max(1, n * info["channels"]))
    info.update({
        "peak_dbfs": r(db(peak), 2),
        "rms_dbfs": r(db(rms), 2),
        "channel_peak_dbfs": [r(db(float(v)), 2) for v in ch_peak],
        "channel_rms_dbfs": [r(db(math.sqrt(float(v) / max(1, n))), 2) for v in ch_sumsq],
    })
    return info
