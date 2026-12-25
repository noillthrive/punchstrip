"""On-disk stage cache.

Layout (all under the cache folder, one folder per input recording):

    <cache>/<song-id>/source.json            input name, sha256, duration
    <cache>/<song-id>/mix.wav                canonical 44.1 kHz stereo decode (one timebase for every stage)
    <cache>/<song-id>/<stage>-<key>/         one folder per stage run; <key> hashes the stage's parameters and the
                                             keys of the stages it reads, so a changed manifest or option only
                                             invalidates what depends on it
        result.json                          the stage result (or files next to it)
        meta.json                            wall time, device, created, parameters
    <cache>/_locks/<name>.lock               empty; held while one run computes a stage (`one_at_a_time`)

<song-id> = the first 16 hex digits of the input file's SHA-256.

Everything below the cache root is data this tool made, but a cache folder can also be one somebody else prepared (a
copied or shared folder). So every folder below the root is opened with `safe_dir`: each step must be a real folder,
never a symbolic link, junction or other reparse point (a link stops the run with one SetupError line naming it; it is
never followed, written through or removed). A stage folder counts as "already cached" only when it is `ours`: no link
anywhere inside, no file with a second name (hard link), and a meta.json that names this stage and key. Anything else
is cleared without following links and computed again. The cache root itself is configuration (--cache-dir,
PUNCHSTRIP_DRAFT_CACHE, local.json or the default) and may be a link the user made on purpose.

Several runs may use one cache at the same time, the same recording included. What two of them could write at the same
place (a stage folder, the GAME check, a download) is done under `one_at_a_time`: the second run waits and then finds
the finished result. Without that it would take the folder of a stage still being computed for a leftover and clear it.
A run that cannot get the lock at all (a lock file or a cache folder it may not write to, a drive without locks) only
reads: a finished result is used, anything else stops the run (`Turn.to_write`).
"""
from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable

from .config import SetupError


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def key_of(*parts: Any) -> str:
    """Short stable hash of JSON-serialisable parts."""
    s = json.dumps(parts, sort_keys=True, ensure_ascii=True, default=str)
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:10]


def is_link(p) -> bool:
    """A symbolic link, a junction or any other reparse point (never followed by this tool's cleanup)."""
    try:
        st = os.lstat(p)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _lstat(p):
    try:
        return os.lstat(p)
    except OSError:
        return None


class CacheLinkError(SetupError):
    """A link, junction or non-folder below the cache root, where this tool expects its own folder (exit 2)."""


class CacheStageError(SetupError):
    """A stage folder of one recording that cannot be cleared or whose results do not fit together (exit 2). The
    message names only the recording's folder below the cache root and says to delete it."""


class CacheLockError(SetupError):
    """The lock of a place in the cache cannot be had, and something would have to be written there (exit 2)."""


def clear_hint(song_id: str) -> str:
    return (f"캐시 폴더 안의 {song_id} 폴더(이 녹음의 중간 결과)를 지우고 다시 실행하세요. 그 녹음의 단계만 다시 "
            "계산하고, 다른 곡의 캐시는 그대로 둡니다.")


def _refuse(root: Path, rel: str, what: str) -> CacheLinkError:
    return CacheLinkError(
        f"캐시 폴더 안의 {rel}이(가) {what}입니다. 이 도구가 만든 것이 아니어서 따라가거나 지우지 않고 멈췄습니다. "
        "그 링크(또는 파일)를 직접 확인하고 치운 뒤 다시 실행하세요(링크만 지우면 가리키던 곳은 그대로 남습니다). "
        "캐시 폴더 전체를 비워도 됩니다.")


def safe_dir(root, *parts: str) -> Path:
    """root/parts... as real folders, created when missing. The root is configuration and is used as it is; every
    step below it must be a real folder: a link, junction or reparse point, or a file in the way, raises
    CacheLinkError (nothing is followed, written or removed)."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    p, rel = root, []
    for part in parts:
        if not part or part in (".", "..") or any(c in part for c in "/\\:") or part != part.strip(" ."):
            raise ValueError(f"not a plain folder name: {part!r}")
        p = p / part
        rel.append(part)
        if is_link(p):
            raise _refuse(root, "\\".join(rel), "링크나 정션(다른 곳을 가리키는 폴더)")
        try:
            p.mkdir()
        except FileExistsError:
            pass
        if is_link(p):                                   # replaced between the check and the mkdir
            raise _refuse(root, "\\".join(rel), "링크나 정션(다른 곳을 가리키는 폴더)")
        if not p.is_dir():
            raise _refuse(root, "\\".join(rel), "폴더가 아닌 파일")
    return p


LOCKS = "_locks"
LOCK_NOTICE_SEC = 2.0       # a run that waits longer than this says what it is waiting for
LOCK_OPEN_SEC = 2.0         # a lock file that refuses to open for longer is not just being removed by another run


class Turn:
    """What one_at_a_time hands out. With `why` (the error) there is no lock: another run may be at work in the same
    place, so what is finished may be read and nothing may be written, cleared or made."""

    def __init__(self, name: str, why: OSError | None = None):
        self.name, self.why, self.held = name, why, why is None

    def to_write(self) -> None:
        """Call before the first change of any kind."""
        if not self.held:
            why = type(self.why).__name__ + (f": {self.why.strerror}" if self.why.strerror else "")
            raise CacheLockError(
                f"캐시 폴더 안의 {LOCKS}\\{self.name}.lock을(를) 잠글 수 없습니다({why}). 다른 실행이 같은 결과를 만들고 있을 수 "
                f"있어, 아무것도 지우거나 쓰지 않고 멈췄습니다. 다른 실행이 없는지 확인하고 {LOCKS} 폴더를 지운 뒤 다시 실행해 주세요. "
                "그래도 같으면 이 폴더에 쓸 수 있는지 확인하거나, --cache-dir로 다른 폴더를 정해 주세요.")


def _open_lock(root: Path, name: str) -> tuple[int | None, Path | None, OSError | None]:
    """(file, path, None), or (None, None, error) when it did not open within LOCK_OPEN_SEC."""
    root.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    while True:
        try:
            p = safe_dir(root, LOCKS) / f"{name}.lock"
            if is_link(p) or p.is_dir():
                raise _refuse(root, f"{LOCKS}\\{p.name}", "링크나 폴더")
            return os.open(p, os.O_RDWR | os.O_CREAT, 0o600), p, None
        except OSError as e:                         # another run is just removing the file, or this one may not write
            if time.monotonic() - t0 > LOCK_OPEN_SEC:
                return None, None, e
            time.sleep(0.05)


def _try_lock(fd: int) -> bool:
    """False while another run holds the lock. Any other error (a drive that knows no locks) is raised."""
    try:
        if sys.platform == "win32":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as e:
        if e.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            return False
        raise


@contextmanager
def one_at_a_time(root, name: str, what: str):
    """Only one run (or thread) at a time is inside for `name` in this cache; the others wait. The lock is the operating
    system's, on an empty file, so it ends with the process that holds it: a killed run leaves nothing to clean up. Not
    re-entrant: never ask for the same name again inside. `what`: what the waiting run says it is waiting for.
    Yields a Turn: the caller asks its `to_write` before it changes anything, which stops a run that has no lock."""
    t0, told = time.monotonic(), False
    fd, p, why = _open_lock(Path(root), name)
    if fd is None:
        yield Turn(name, why)
        return
    try:
        try:
            while not _try_lock(fd):
                if not told and time.monotonic() - t0 > LOCK_NOTICE_SEC:
                    told = True
                    print(f"알림: 다른 실행이 {what} 중이라 끝나기를 기다립니다. 끝나면 그 결과를 함께 씁니다.",
                          file=sys.stderr, flush=True)
                time.sleep(0.05)
        except OSError as e:
            why = e
        yield Turn(name, why)
    finally:
        os.close(fd)                                 # this also lets the lock go
        if sys.platform == "win32":                  # refused while another run has the file open; elsewhere it would
            try:                                     # not be, and two runs could hold two files of one name
                os.unlink(p)
            except OSError:
                pass


def plain_problem(d: Path) -> str | None:
    """None when `d` and everything inside are real folders and files with one name each; else a short reason. Never
    follows a link."""
    st = _lstat(d)
    if st is None:
        return "missing"
    if is_link(d) or not stat.S_ISDIR(st.st_mode):
        return "not a real folder"
    for top, dirs, files in os.walk(d, followlinks=False):
        for name in dirs + files:
            q = Path(top) / name
            s = _lstat(q)
            if s is None:
                return f"vanished {name}"
            if is_link(q):
                return f"link {q.relative_to(d).as_posix()}"
            if stat.S_ISREG(s.st_mode):
                if s.st_nlink > 1:
                    return f"hard link {q.relative_to(d).as_posix()}"
            elif not stat.S_ISDIR(s.st_mode):
                return f"special file {q.relative_to(d).as_posix()}"
    return None


def remove_tree(d: Path) -> None:
    """Delete `d` and what is inside without ever following a link: a link or junction inside is removed as a name
    (the place it points to is untouched), a hard-linked file loses only this name. `d` itself must not be a link."""
    d = Path(d)
    if is_link(d):
        raise ValueError("remove_tree refuses a link")
    st = _lstat(d)
    if st is None:
        return
    if not stat.S_ISDIR(st.st_mode):
        os.unlink(d)
        return
    for e in list(os.scandir(d)):
        q = Path(e.path)
        if is_link(q):
            s = _lstat(q)
            try:
                if s is not None and stat.S_ISDIR(s.st_mode):
                    os.rmdir(q)                          # a junction or directory symlink: the link only
                else:
                    os.unlink(q)
            except OSError:
                os.rmdir(q)
        elif e.is_dir(follow_symlinks=False):
            remove_tree(q)
        else:
            _unlink(q)
    os.rmdir(d)


def _unlink(q: Path) -> None:
    """Remove a file name. A read-only file with one name gets its read-only flag cleared first (Windows refuses to
    delete it otherwise); a file with a second name is never changed (the flag belongs to every name of it)."""
    try:
        os.unlink(q)
    except PermissionError:
        st = _lstat(q)
        if st is None or not stat.S_ISREG(st.st_mode) or st.st_nlink > 1 or is_link(q):
            raise
        os.chmod(q, stat.S_IWRITE | stat.S_IREAD)
        os.unlink(q)


def plain_result(d: Path, res) -> str | None:
    """Default check of a cached stage result: every stage of this tool stores a JSON object (or nothing)."""
    return None if res is None or isinstance(res, dict) else "result.json is not an object"


def finite_positive(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0


def jload(p: Path):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def write_text_new(p: Path, text: str) -> None:
    """Write `p` through a new temporary file and a rename: a link or junction already sitting at `p` (or at a
    temporary name) is replaced as a name, never written through."""
    import tempfile
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=p.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def jsave(p: Path, obj, indent: int | None = 1) -> None:
    write_text_new(p, json.dumps(obj, ensure_ascii=False, indent=indent))


def _version(p: Path) -> tuple | None:
    """Changes when `p` is written again (write_text_new puts a new file in its place)."""
    st = _lstat(p)
    return None if st is None else (st.st_mtime_ns, st.st_ino, st.st_size)


class SongCache:
    """Stage cache for one recording. `log` collects (stage, key, status, seconds) for the report."""

    def __init__(self, root: Path, song_id: str):
        self.root, self.song_id = Path(root), song_id
        self.dir = safe_dir(self.root, song_id)
        self.log: list[dict] = []
        self.rejected: list[dict] = []     # cached stages that did not pass their check and were computed again
        self._given: dict[str, tuple] = {}  # stage folder -> its meta.json when this run got the result

    def stage_dir(self, stage: str, key: str) -> Path:
        return self.dir / f"{stage}-{key}"

    def ours(self, stage: str, key: str) -> bool:
        """Is the stage folder a finished run of this stage and key, made by this tool (see the module notes)?"""
        d = self.stage_dir(stage, key)
        if plain_problem(d) is not None or not (d / "meta.json").is_file():
            return False
        try:
            meta = jload(d / "meta.json")
        except (OSError, ValueError):
            return False
        return isinstance(meta, dict) and meta.get("stage") == stage and meta.get("key") == key

    def done(self, stage: str, key: str) -> bool:
        return self.ours(stage, key)

    def run(self, stage: str, key: str, fn: Callable[[Path], Any], params: dict | None = None,
            force: bool = False, check: Callable[[Path, Any], str | None] = plain_result) -> tuple[Path, Any]:
        """Run fn(stage_folder) unless the stage already finished with this key. fn returns a JSON-serialisable
        result (saved as result.json) or None when it wrote its own files. Returns (folder, result).

        A cached result is used only when `check(folder, result)` returns None (the default only requires a JSON
        object). One that fails, or whose result.json cannot be read, is computed again: a forged or damaged cache
        entry then costs one recomputation, never a hang or the same internal error on every run.

        force: compute the stage again although it was cached. When another run did so since this run got its result,
        that new one is used: clearing it would take the files away from the other run.

        Runs of the same stage and key wait for each other (one_at_a_time); fn must not run the same stage again.
        Without the lock only a cached result that passes its check is given; computing (a miss, force, a damaged
        result) raises CacheLockError and leaves the folder as it is."""
        with one_at_a_time(self.root, f"{self.song_id}-{stage}-{key}", f"같은 녹음의 {stage} 단계를 계산하는") as turn:
            return self._run(turn, stage, key, fn, params, force, check)

    def _run(self, turn, stage, key, fn, params, force, check):
        d = self.stage_dir(stage, key)
        meta_p = d / "meta.json"
        if is_link(d):
            raise _refuse(self.root, f"{self.song_id}\\{d.name}", "링크나 정션(다른 곳을 가리키는 폴더)")
        given = self._given.get(d.name)
        if force and given is not None and given != _version(meta_p):
            force = False
        if not force and self.ours(stage, key):
            try:
                self._given[d.name] = _version(meta_p)
                meta = jload(meta_p)
                res = jload(d / "result.json") if (d / "result.json").is_file() else None
                bad = check(d, res) if check else None
            except (OSError, ValueError, TypeError, KeyError) as e:
                meta, res, bad = {}, None, f"unreadable ({type(e).__name__})"
            if bad is None:
                self.log.append({"stage": stage, "key": key, "status": "cached", "seconds": meta.get("seconds"),
                                 **({"device": meta["device"]} if meta.get("device") else {})})
                return d, res
            turn.to_write()
            self.rejected.append({"stage": stage, "key": key, "why": bad})
            print(f"알림: 캐시에 있던 {stage} 결과가 맞지 않아({bad}) 다시 계산합니다.", file=sys.stderr)
        turn.to_write()
        if os.path.lexists(d):
            self.clear_stage(d)                     # an interrupted earlier run, or a folder this tool did not make
        d = safe_dir(self.root, self.song_id, d.name)
        t0 = time.perf_counter()
        res = fn(d)
        sec = round(time.perf_counter() - t0, 2)
        extra = {}
        if isinstance(res, dict) and "_meta" in res:
            extra = res.pop("_meta")
        if res is not None:
            jsave(d / "result.json", res, indent=None)
        jsave(meta_p, {"stage": stage, "key": key, "seconds": sec, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "params": params or {}, **extra})
        self._given[d.name] = _version(meta_p)
        self.log.append({"stage": stage, "key": key, "status": "computed", "seconds": sec,
                         **({"device": extra["device"]} if extra.get("device") else {})})
        return d, res

    def clear_stage(self, d: Path) -> None:
        """remove_tree for a stage folder; a failure (a file held open by another program, a folder without write
        permission) becomes one CacheStageError line naming the folder below the cache root."""
        try:
            remove_tree(d)
        except OSError as e:
            why = type(e).__name__ + (f": {e.strerror}" if getattr(e, "strerror", None) else "")
            raise CacheStageError(f"캐시 폴더 안의 {self.song_id}\\{d.name}을(를) 지우지 못했습니다({why}). 다른 "
                                  "프로그램이 그 안의 파일을 열고 있지 않은지 확인한 뒤, " + clear_hint(self.song_id)) from None

    def drop_stems(self) -> int:
        """Delete separated stems (large WAVs) of this recording; returns bytes freed. Only the four stem files this
        tool writes, in real stage folders: a link or junction in the cache is never followed."""
        n = 0
        if is_link(self.dir):
            return 0
        for d in self.dir.glob("separate-*"):
            if is_link(d) or not d.is_dir():
                continue
            for name in STEM_FILES:
                w = d / name
                if is_link(w) or not w.is_file():
                    continue
                n += w.stat().st_size
                w.unlink()
            m = d / "meta.json"
            if m.is_file() and not is_link(m):
                m.unlink()   # the stage must run again next time
        return n


STEM_FILES = ("drums.wav", "bass.wav", "other.wav", "vocals.wav")
