"""Where things are: models, cache, GAME, mabi-ear, yt-dlp.

Precedence for every setting: command-line option > environment variable > `local.json` next to this package's
folder (git-ignored, written by hand or by setup) > a default relative to the component folder. No absolute path is
hard-coded here.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

COMPONENT_DIR = Path(__file__).resolve().parents[1]

# The folder the tool was started in. __main__ records it and then moves to COMPONENT_DIR, so that no library reads a
# file from a folder somebody else chose (see __main__.py). Relative paths on the command line and in environment
# variables are resolved against it. None (in-process callers, tests): the current folder.
START_DIR: Path | None = None


# Folders whose full path an unexpected-error line should not show (registered by resolve; cli._guard applies it)
PRIVATE: dict[str, str] = {}


def scrub(text: str) -> str:
    """`text` with the registered folders replaced by their names in words (longest first)."""
    for path in sorted(PRIVATE, key=len, reverse=True):
        for form in {path, path.replace("\\", "\\\\"), path.replace("\\", "/")}:
            text = text.replace(form, PRIVATE[path])
    return text


def set_start_dir(d) -> None:
    global START_DIR
    START_DIR = Path(os.path.abspath(d))


def from_start(p) -> Path:
    """`p` as an absolute path; a relative one is relative to the folder the tool was started in."""
    p = Path(p)
    if p.is_absolute():
        return p
    return (START_DIR if START_DIR is not None else Path.cwd()) / p

ENV = {
    "models_dir": "PUNCHSTRIP_DRAFT_MODELS",
    "cache_dir": "PUNCHSTRIP_DRAFT_CACHE",
    "game_dir": "GAME_DIR",
    "game_model": "GAME_MODEL",
    "ear_python": "MABIEAR_PYTHON",
    "ear_pkg": "MABIEAR_PKG",
    "yt_dlp": "YT_DLP",
}


class SetupError(RuntimeError):
    """A missing tool, model or folder. The message says what to do."""


class InputError(RuntimeError):
    """The input cannot give a usable result (not audio, no music, no beat). The message says why; exit 2."""


class OutputError(SetupError):
    """--out cannot take the new results (a file in it is held open by another program). --out is unchanged; exit 2."""


class WorkerError(SetupError):
    """An external worker (mabi-ear, GAME, yt-dlp) failed. The message is one plain line without paths; the worker's
    own output is in `log` (a file in the cache) and is shown only with --debug. Exit 2 when the run cannot go on."""

    def __init__(self, message: str, log: Path | None = None, tail: str = ""):
        super().__init__(message)
        self.log = log
        self.tail = tail

    def hint(self) -> str:
        """Where the worker's log is, without the absolute PC path (cache folder + its last three parts)."""
        if self.log is None:
            return "--debug로 다시 실행하면 자세한 기록을 보여 줍니다."
        return (f"기록: 캐시 폴더의 {chr(92).join(Path(self.log).parts[-3:])} "
                "(--debug로 다시 실행하면 화면에도 보여 줍니다)")


def _local() -> dict:
    """draft\\local.json, or {} when there is none. A file that exists but cannot be used stops the run with one line
    (SetupError) instead of being ignored, so a typo there never turns into a confusing "GAME folder unknown"."""
    p = COMPONENT_DIR / "local.json"
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        where = f" (줄 {e.lineno})" if isinstance(e, json.JSONDecodeError) else ""
        raise SetupError(f"draft\\local.json을 읽지 못했습니다{where}: {type(e).__name__}. JSON 문법을 고치거나 파일을 "
                         "지우세요(설정은 명령줄 옵션이나 환경 변수로도 줄 수 있습니다).") from None
    if not isinstance(d, dict):
        raise SetupError("draft\\local.json은 {\"game_dir\": \"...\"} 같은 JSON 객체여야 합니다.")
    bad = sorted(k for k, v in d.items() if k in ENV and v is not None and not isinstance(v, str))
    if bad:
        raise SetupError(f"draft\\local.json의 {', '.join(bad)} 값은 경로 문자열이어야 합니다.")
    return d


def clean_setting(v) -> str:
    """A setting value as the tool uses it (the same first steps as the servers' path settings): spaces
    around it dropped, then one pair of surrounding double quotes, then spaces again. "" means not set."""
    s = "" if v is None else str(v).strip()
    if len(s) >= 2 and s.startswith('"') and s.endswith('"'):
        s = s[1:-1].strip()
    return s


def _pick(key: str, cli_value, default=None):
    """The one place every setting is read (option > environment > local.json > default), each value cleaned by
    clean_setting, so the value that is checked is the value that is used."""
    if clean_setting(cli_value):
        return clean_setting(cli_value)
    env = clean_setting(os.environ.get(ENV[key]))
    if env:
        return env
    loc = clean_setting(_local().get(key))
    if loc:
        p = Path(loc)
        return str(p if p.is_absolute() else (COMPONENT_DIR / p))
    return default


@dataclass
class Paths:
    models_dir: Path
    cache_dir: Path
    game_dir: Path | None
    game_model: Path | None
    ear_python: Path | None
    ear_pkg: Path | None
    yt_dlp: str | None
    notes: list = field(default_factory=list)

    def model_env(self) -> dict:
        """Environment for the model loaders: Demucs weights via the Hugging Face cache, Beat This via torch hub."""
        return {"TORCH_HOME": str(self.models_dir / "torch"), "HF_HOME": str(self.models_dir / "hf")}


def _ear_candidates() -> list[Path]:
    """Default mabi-ear package when no option, environment variable or local.json names one: this component is the
    `draft` folder of a punchstrip tree, so mabi-ear is the sibling `analysis` folder."""
    return [COMPONENT_DIR.parent / "analysis"]


def _on_path(name: str) -> str | None:
    """`name` in a PATH folder (never the current folder, unlike shutil.which on Windows). Only absolute PATH entries
    count: a relative entry such as "." would mean the current folder again."""
    for d in os.environ.get("PATH", "").split(os.pathsep):
        d = d.strip().strip('"')
        if d and Path(d).is_absolute():
            p = Path(d) / name
            if p.is_file():
                return str(p)
    return None


def _yt_dlp(given: str | None) -> str | None:
    """yt-dlp as an absolute path. A value with a folder part (relative or absolute) is made absolute, so a relative
    --yt-dlp works from any folder; a bare name ("yt-dlp.exe") is looked up in the PATH folders only, never in the
    current folder. Without a value: yt-dlp.exe on PATH (on Windows the .exe only: fetch_url refuses scripts anyway)."""
    if given:
        p = Path(given)
        if p.name == given:                                    # a bare name: PATH folders only
            return _on_path(given) or (_on_path(given + ".exe") if os.name == "nt" else None) or given
        return str(from_start(p))
    return _on_path("yt-dlp.exe" if os.name == "nt" else "yt-dlp")


def real_program(path, what: str, fix: str) -> Path:
    """Check that `path` is a program the operating system starts directly: on Windows a PE file (it starts with
    "MZ") named .exe, decided from the file it resolves to, not from the name typed. A .cmd/.bat/.ps1 or a file
    without an extension would be run through a shell that reads its arguments again, so it is refused. Returns the
    resolved file; SetupError (exit 2) with `fix` otherwise. Every program this tool starts passes this check."""
    exe = Path(path)
    try:
        real = exe.resolve(strict=True)                      # follows links: the file that would actually run
    except (OSError, RuntimeError):
        raise SetupError(f"{what}을(를) 찾지 못했습니다: {exe.name}. {fix}") from None
    if not real.is_file():
        raise SetupError(f"{what}이(가) 파일이 아닙니다: {exe.name}. {fix}")
    if sys.platform == "win32":
        ok = real.suffix.lower() == ".exe"
        if ok:
            try:
                with open(real, "rb") as f:
                    ok = f.read(2) == b"MZ"                   # a Windows program (PE), not a renamed script
            except OSError:
                ok = False
        if not ok:
            raise SetupError(f"{what}은(는) 실행 파일(.exe)이어야 합니다: {exe.name}. .cmd, .bat, .ps1 같은 스크립트는 "
                             f"인자를 명령으로 다시 읽을 수 있어서 쓰지 않습니다. {fix}")
    elif not os.access(real, os.X_OK):
        raise SetupError(f"{what}에 실행 권한이 없습니다: {exe.name}. {fix}")
    return real


def resolve(models_dir=None, cache_dir=None, game_dir=None, game_model=None, ear_python=None, ear_pkg=None,
            yt_dlp=None) -> Paths:
    m = Path(_pick("models_dir", models_dir, str(COMPONENT_DIR / "models")))
    c = Path(_pick("cache_dir", cache_dir, str(COMPONENT_DIR / ".cache")))
    gd = _pick("game_dir", game_dir)
    gm = _pick("game_model", game_model)
    gd_p = Path(gd) if gd else None
    gm_p = Path(gm) if gm else (gd_p / "_models" / "GAME-1.0-large" / "model.pt" if gd_p else None)
    pkg = _pick("ear_pkg", ear_pkg)
    pkg_p = Path(pkg) if pkg else next((p for p in _ear_candidates() if (p / "mabiear" / "server.py").exists()), None)
    epy = _pick("ear_python", ear_python)
    epy_p = Path(epy) if epy else None
    if epy_p is None and pkg_p is not None:
        cand = pkg_p / ".venv" / "Scripts" / "python.exe"
        epy_p = cand if cand.exists() else None
    y = _yt_dlp(_pick("yt_dlp", yt_dlp))
    # absolute paths: GAME runs with its own folder as the working directory, so a relative --game-dir/--game-model
    # (or any other relative setting) would point somewhere else inside the worker
    ab = lambda x: None if x is None else from_start(x)  # noqa: E731
    PRIVATE[str(ab(c))] = "<캐시 폴더>"
    PRIVATE[str(ab(m))] = "<모델 폴더>"
    return Paths(models_dir=ab(m), cache_dir=ab(c), game_dir=ab(gd_p), game_model=ab(gm_p), ear_python=ab(epy_p),
                 ear_pkg=ab(pkg_p), yt_dlp=y)


def game_python(game_dir: Path) -> Path:
    for p in (game_dir / ".venv" / "Scripts" / "python.exe", game_dir / ".venv" / "bin" / "python"):
        if p.exists():
            return p
    return game_dir / ".venv" / "Scripts" / "python.exe"


NO_GAME_HINT = ("설치 방법은 draft/AGENTS.md의 'GAME setup' 절에 있습니다. GAME 없이 돌리려면 --lead-tracker ear "
                "(mabi-ear 선율 추적기를 리드로 씁니다. 정확도는 낮습니다).")

# What GAME's infer.py `extract` imports (v1.0.3): torch and lightning from the venv, the rest from GAME's own folder.
GAME_MODULES = ("torch", "click", "lightning", "lib.config.schema", "inference.api", "inference.slicer2",
                "inference.data", "inference.callbacks")
_PROBE = ("import sys, importlib\n"
          "sys.path.insert(0, '.')\n"
          "for m in sys.argv[1:]:\n"
          "    try:\n"
          "        importlib.import_module(m)\n"
          "    except BaseException as e:\n"
          "        print('MISSING', m, type(e).__name__, str(e)[:300].replace(chr(10), ' '))\n"
          "        sys.exit(3)\n"
          "print('OK')\n")


def _probe_message(module: str, detail: str) -> str:
    if module == "torch":
        return (f"GAME 가상환경에 PyTorch가 없습니다({detail}). draft/AGENTS.md 'GAME setup' 절의 PyTorch 설치 단계를 실행하세요.")
    if module in ("click", "lightning"):
        return (f"GAME 가상환경에 '{module}'이(가) 없습니다({detail}). GAME 폴더에서 "
                ".venv\\Scripts\\python.exe -m pip install -r requirements.txt를 실행하세요.")
    return (f"GAME 코드의 '{module}'을(를) 불러오지 못했습니다({detail}). --game-dir가 GAME v1.0.3 폴더(infer.py, lib, "
            "inference가 있는 곳)인지, requirements.txt를 설치했는지 확인하세요.")


def probe_game(py: Path, game_dir: Path, modules=GAME_MODULES, cache_dir: Path | None = None,
               timeout: int = 300) -> None:
    """Run GAME's python with an import probe (what infer.py extract needs). Raises SetupError naming the missing
    piece. A passing probe is remembered in the cache (keyed by the python and infer.py files) for later runs."""
    if cache_dir is None:
        return _probe_game(py, game_dir, modules, None, timeout, False)
    from .cache import one_at_a_time
    with one_at_a_time(cache_dir, "probe", "GAME 설치를 확인하는") as turn:      # one check for runs that start together
        # without the lock the check runs and is not remembered: the cache is only read
        there = turn.held or os.path.lexists(Path(cache_dir) / "_probe")
        return _probe_game(py, game_dir, modules, cache_dir if there else None, timeout, turn.held)


def _probe_game(py: Path, game_dir: Path, modules, cache_dir: Path | None, timeout: int, remember: bool) -> None:
    import hashlib
    import subprocess
    stamp = None
    if cache_dir is not None:
        parts = [str(py), str(game_dir), ",".join(modules)]
        for p in (Path(py), Path(game_dir) / "infer.py"):
            st = p.stat() if p.exists() else None
            parts.append(f"{st.st_size}:{st.st_mtime_ns}" if st else "-")
        from .cache import is_link, plain_problem, safe_dir    # a link at or in _probe stops the run, never followed
        sd = safe_dir(cache_dir, "_probe")
        why = plain_problem(sd)
        if why is not None:
            raise SetupError(f"캐시 폴더의 _probe에 이 도구가 만들지 않은 것이 있습니다({why}). 따라가거나 지우지 않고 "
                             "멈췄습니다. 그 폴더를 직접 확인하고 지운 뒤 다시 실행하세요.")
        stamp = sd / ("game-" + hashlib.sha1("|".join(parts).encode()).hexdigest()[:12] + ".ok")
        if stamp.is_file() and not is_link(stamp):
            return
    try:
        p = subprocess.run([str(py), "-X", "utf8", "-c", _PROBE, *modules], cwd=str(game_dir), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SetupError(f"GAME 가상환경의 python을 실행하지 못했습니다({type(e).__name__}: {e}). " + NO_GAME_HINT) from e
    out = (p.stdout or "").strip().splitlines()
    last = out[-1] if out else ""
    if p.returncode == 0 and last == "OK":
        if remember:
            from .cache import write_text_new                   # never through a link planted in the cache
            write_text_new(stamp, "ok\n")
        return
    if last.startswith("MISSING "):
        _, mod, detail = (last.split(" ", 2) + ["", ""])[:3]
        raise SetupError(_probe_message(mod, detail) + " " + NO_GAME_HINT)
    raise SetupError(f"GAME 가상환경 검사가 실패했습니다(exit {p.returncode}): {(p.stderr or '').strip()[-300:]} "
                     + NO_GAME_HINT)


def check_game(paths: Paths, probe: bool = True, modules=GAME_MODULES) -> tuple[Path, Path, Path]:
    """Return (python, infer.py, model) or raise SetupError with the fix. `probe` also runs the import check."""
    if paths.game_dir is None:
        raise SetupError(
            "GAME(노래 -> 음표 모델) 폴더를 모릅니다. --game-dir <GAME 폴더> 또는 환경 변수 GAME_DIR로 알려 주세요. "
            + NO_GAME_HINT)
    py = game_python(paths.game_dir)
    infer = paths.game_dir / "infer.py"
    model = paths.game_model
    for p, what in ((paths.game_dir, "GAME 폴더"), (infer, "GAME의 infer.py"), (py, "GAME 가상환경의 python(.venv)"),
                    (model, "GAME 모델 파일(model.pt)")):
        if p is None or not Path(p).exists():
            raise SetupError(f"{what}이(가) 없습니다: {p}. --game-dir / --game-model(또는 GAME_DIR / GAME_MODEL)을 "
                             "확인하세요. " + NO_GAME_HINT)
    real_program(py, "GAME 가상환경의 python", "GAME 폴더의 .venv를 draft/AGENTS.md 'GAME setup' 절에 따라 다시 "
                 "만드세요. " + NO_GAME_HINT)
    check_checkpoint(Path(model))
    if probe:
        probe_game(py, paths.game_dir, modules, cache_dir=paths.cache_dir)
    return py, infer, Path(model)


MIN_CHECKPOINT_BYTES = 5 * 2**20     # GAME 1.0 large is about 380 MB; anything under 5 MB is not a GAME model


def check_checkpoint(model: Path) -> None:
    """Is model.pt plausibly a GAME checkpoint? Only its size and container are read: a PyTorch checkpoint is a zip
    archive holding <name>/data.pkl and its tensors under <name>/data/. Nothing in it is unpickled or executed (no
    torch.load on a file this tool did not make). Raises SetupError with the fix."""
    import zipfile
    fix = ("draft/AGENTS.md의 'GAME setup' 절에 따라 GAME v1.0.0 large 가중치를 받아 <GAME 폴더>\\_models\\GAME-1.0-large\\model.pt에 두거나 "
           "--game-model로 알려 주세요. " + NO_GAME_HINT)
    size = model.stat().st_size
    if size < MIN_CHECKPOINT_BYTES:
        raise SetupError(f"GAME 모델 파일이 너무 작습니다({size:,}바이트, GAME 모델은 수백 MB): {model.name}. " + fix)
    try:
        with zipfile.ZipFile(model) as z:
            names = z.namelist()
    except (zipfile.BadZipFile, OSError) as e:
        raise SetupError(f"GAME 모델 파일이 PyTorch 체크포인트(zip) 형식이 아닙니다({type(e).__name__}): {model.name}. "
                         + fix) from None
    if not any(n.endswith("/data.pkl") for n in names) or not any("/data/" in n for n in names):
        raise SetupError(f"GAME 모델 파일에 PyTorch 체크포인트의 data.pkl과 텐서가 없습니다: {model.name}. " + fix)


def check_ear(paths: Paths) -> tuple[Path, Path]:
    if paths.ear_pkg is None or not (paths.ear_pkg / "mabiear" / "server.py").exists():
        raise SetupError("mabi-ear 패키지(punchstrip의 analysis 폴더)를 찾지 못했습니다. 이 폴더가 punchstrip 안의 draft "
                         "폴더이면 옆의 analysis를 씁니다. 다른 곳이면 --ear-pkg <analysis 폴더> 또는 환경 변수 "
                         "MABIEAR_PKG로 알려 주세요.")
    if paths.ear_python is None or not paths.ear_python.exists():
        raise SetupError("mabi-ear의 python.exe를 찾지 못했습니다. punchstrip의 analysis\\run-ear.cmd --help를 한 번 실행해 "
                         "analysis\\.venv를 만들거나, --ear-python / MABIEAR_PYTHON으로 알려 주세요.")
    real_program(paths.ear_python, "mabi-ear의 python", "--ear-python / MABIEAR_PYTHON에 가상환경의 python.exe를 "
                 "알려 주세요.")
    return paths.ear_python, paths.ear_pkg
