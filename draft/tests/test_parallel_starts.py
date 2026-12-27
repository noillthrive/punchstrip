"""Several runs that start together on one new cache folder: none stops, each stage is computed once, and a run that was
killed holds nobody up. A run that cannot get a lock reads what is finished and changes nothing."""
import errno
import hashlib
import json
import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from punchstrip_draft import cache as C
from punchstrip_draft import cli
from punchstrip_draft import config as CFG
from punchstrip_draft import features as FE
from punchstrip_draft import fetch_url
from punchstrip_draft import models
from punchstrip_draft import pipeline as PL
from test_pipeline import _paths, _write_mix, mocked  # noqa: F401  (fixture)

N = 4
DRAFT = Path(C.__file__).resolve().parents[1]

# one program: waits for the start signal, then runs a stage that writes its files slowly and reads them back
STAGE = r'''
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from punchstrip_draft.cache import SongCache
root, go, song = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
print("ready", flush=True)
while not go.exists():
    time.sleep(0.001)
def work(d):
    for i in range(20):
        (d / f"part{i}.txt").write_text("x")
        time.sleep(0.01)
    return {"parts": len(list(d.glob("part*.txt")))}
c = SongCache(root, song)
d, r = c.run("decode", "k", work)
assert r == {"parts": 20} and len(list(d.glob("part*.txt"))) == 20, r
print(c.log[0]["status"])
'''


def _together(fn, n=N):
    """fn(i) in n threads that start at one moment -> (results, errors)."""
    at, got, bad = threading.Barrier(n), [None] * n, []

    def one(i):
        try:
            at.wait()
            got[i] = fn(i)
        except BaseException as e:  # noqa: BLE001
            bad.append(e)
    ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return got, bad


@pytest.mark.parametrize("songs", ["one", "each its own"])
def test_programs_that_start_together_on_a_new_cache_folder(tmp_path, songs):
    root, go = tmp_path / "new" / "cache", tmp_path / "go"
    ps = [subprocess.Popen([sys.executable, "-B", "-X", "utf8", "-c", STAGE, str(DRAFT), str(root), str(go),
                            "song" if songs == "one" else f"song{i}"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8") for i in range(N)]
    assert all(p.stdout.readline().strip() == "ready" for p in ps)
    go.write_text("")
    out = [p.communicate(timeout=60) for p in ps]
    assert [p.returncode for p in ps] == [0] * N, out
    status = sorted(o.strip() for o, _ in out)
    assert status == (["cached"] * (N - 1) + ["computed"] if songs == "one" else ["computed"] * N)
    assert not any((root / "_locks").iterdir())


def test_whole_runs_of_one_recording_that_start_together(mocked, tmp_path):  # noqa: F811
    """With different options: they share the stages, and each writes its own complete result."""
    mix = _write_mix(tmp_path / "song.wav")
    opts = [PL.Options(quiet=True), PL.Options(quiet=True, bass_mode="merge")]
    R, bad = _together(lambda i: PL.run(mix, tmp_path / f"o{i}", _paths(tmp_path), opts[i]), 2)
    assert not bad
    assert mocked["separate"] == mocked["beats"] == 1 and mocked["game"] == 3 and len(mocked["ear"]) == len(set(mocked["ear"]))
    notes = []
    for i in range(2):
        J = json.loads((tmp_path / f"o{i}" / "draft_report.json").read_text(encoding="utf-8"))
        notes.append(J["roles"]["bass"]["notes"])
        assert not J["skipped"] and (tmp_path / f"o{i}" / "roles.mid").is_file()
    assert notes[1] < notes[0]


def test_a_stage_that_fails_leaves_the_next_run_free_to_compute_it(tmp_path):
    def broken(d):
        raise RuntimeError("no")
    with pytest.raises(RuntimeError):
        C.SongCache(tmp_path, "song").run("decode", "k", broken)
    c = C.SongCache(tmp_path, "song")
    assert c.run("decode", "k", lambda d: {"n": 1})[1] == {"n": 1} and c.log[0]["status"] == "computed"


def test_a_killed_run_holds_nobody_up(tmp_path):
    code = ("import sys, time\nsys.path.insert(0, sys.argv[1])\nfrom punchstrip_draft.cache import one_at_a_time\n"
            "with one_at_a_time(sys.argv[2], 'song-decode-k', 'x'):\n    print('in', flush=True)\n    time.sleep(60)\n")
    p = subprocess.Popen([sys.executable, "-B", "-c", code, str(DRAFT), str(tmp_path)], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "in"
    done = threading.Event()
    t = threading.Thread(target=lambda: (C.SongCache(tmp_path, "song").run("decode", "k", lambda d: {"n": 1}), done.set()))
    t.start()
    assert not done.wait(0.5)                           # it waits while the other one lives
    p.kill()
    p.wait()
    t.join(20)
    assert done.is_set()


def test_a_long_wait_says_what_for(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(C, "LOCK_NOTICE_SEC", 0.05)
    _, bad = _together(lambda i: C.SongCache(tmp_path, "song").run("decode", "k", lambda d: time.sleep(0.4)), 2)
    err = capsys.readouterr().err
    assert not bad and err.count("알림: ") == 1 and "같은 녹음의 decode 단계" in err and "기다립니다" in err


def test_a_forced_stage_does_not_clear_what_another_run_has_just_made(tmp_path):
    """Both were given a cached result whose files are gone; the second one uses what the first one computed."""
    a, b = C.SongCache(tmp_path, "song"), C.SongCache(tmp_path, "song")

    def work(d):
        (d / "stem.wav").write_text("x")
        return {}
    d, _ = a.run("separate", "k", work)
    b.run("separate", "k", work)
    a.run("separate", "k", work)
    (d / "stem.wav").unlink()
    a.run("separate", "k", work, force=True)
    before = (d / "stem.wav").stat().st_mtime_ns
    b.run("separate", "k", work, force=True)
    assert [x["status"] for x in b.log] == ["cached", "cached"] and (d / "stem.wav").stat().st_mtime_ns == before
    a.run("separate", "k", work, force=True)            # its own result, asked for again: computed again
    assert [x["status"] for x in a.log] == ["computed", "cached", "computed", "computed"]


def test_the_game_check_runs_once_for_runs_that_start_together(tmp_path, monkeypatch):
    ran = []

    def slow(*a, **k):
        ran.append(1)
        time.sleep(0.2)
        return subprocess.CompletedProcess(a, 0, "OK\n", "")
    monkeypatch.setattr(subprocess, "run", slow)
    _, bad = _together(lambda i: CFG.probe_game(Path(sys.executable), tmp_path, cache_dir=tmp_path / "c"), 8)
    assert not bad and len(ran) == 1


def test_one_download_for_runs_that_start_together(tmp_path, monkeypatch):
    ran = []

    def slow(cmd, cwd=None, **k):
        ran.append(1)
        time.sleep(0.2)
        (Path(cwd) / "audio.m4a").write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(fetch_url, "check_program", lambda p: Path(p))
    monkeypatch.setattr(subprocess, "run", slow)
    got, bad = _together(lambda i: fetch_url.fetch("https://example.invalid/watch?v=a", "yt-dlp.exe", tmp_path / "c"))
    assert not bad and len(ran) == 1 and len(set(got)) == 1 and got[0].read_bytes() == b"x"


def test_a_link_in_place_of_a_lock_is_refused(tmp_path):
    (tmp_path / "_locks" / "song-decode-k.lock").mkdir(parents=True)
    with pytest.raises(C.CacheLinkError, match="_locks"):
        C.SongCache(tmp_path, "song").run("decode", "k", lambda d: {})


def test_a_cache_folder_that_can_only_be_read_still_serves_what_is_in_it(tmp_path, monkeypatch):
    C.SongCache(tmp_path, "song").run("decode", "k", lambda d: {"n": 1})
    monkeypatch.setattr(C, "LOCK_OPEN_SEC", 0.1)

    def no(*a, **k):
        raise PermissionError(13, "read only")
    monkeypatch.setattr(C.os, "open", no)
    assert C.SongCache(tmp_path, "song").run("decode", "k", lambda d: {"n": 2})[1] == {"n": 1}


# ------------------------------------------------------------- a lock that cannot be had is no permission to write

def _files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.fixture(params=["read-only lock file", "no lock file", "full drive", "drive without locks"])
def no_lock(request, monkeypatch, tmp_path):
    """-> call(name): from then on the lock `name` cannot be had, for one of the reasons there are."""
    monkeypatch.setattr(C, "LOCK_OPEN_SEC", 0.1)
    made = []

    def call(name):
        if request.param == "read-only lock file":
            p = C.safe_dir(tmp_path, "_locks") / f"{name}.lock"
            p.touch()
            p.chmod(stat.S_IREAD)
            made.append(p)
        elif request.param == "drive without locks":
            def refuse(*a):
                raise OSError(errno.ENOLCK, "no locks")
            if sys.platform == "win32":
                import msvcrt
                monkeypatch.setattr(msvcrt, "locking", refuse)
            else:
                import fcntl
                monkeypatch.setattr(fcntl, "flock", refuse)
        else:
            real, code = os.open, errno.EACCES if request.param == "no lock file" else errno.ENOSPC

            def refuse(p, *a, **k):
                if str(p).endswith(".lock"):
                    raise OSError(code, "no")
                return real(p, *a, **k)
            monkeypatch.setattr(C.os, "open", refuse)
    yield call
    for p in made:
        p.chmod(stat.S_IWRITE)


def _never(*a, **k):
    raise AssertionError("work was started without the lock")


@pytest.mark.parametrize("found", ["nothing", "a stage being computed", "a damaged result", "a finished one, forced"])
def test_without_the_lock_no_stage_is_cleared_or_computed(tmp_path, no_lock, found, capsys):
    """In the second case the folder belongs to a run that is still at work: clearing it stopped that run."""
    c = C.SongCache(tmp_path, "song")
    d = tmp_path / "song" / "decode-k"
    if found == "a stage being computed":
        d.mkdir()
        (d / "in_use.wav").write_bytes(b"x")
    elif found != "nothing":
        c.run("decode", "k", lambda d: {"n": 1})
        if found == "a damaged result":
            (d / "result.json").write_text("{", encoding="utf-8")
    before = _files(tmp_path / "song")
    no_lock("song-decode-k")
    assert cli._guard(lambda: c.run("decode", "k", _never, force="forced" in found), False) == 2
    said = capsys.readouterr().err
    assert said.startswith("설정 문제: ") and "_locks\\song-decode-k.lock" in said and "다시 계산합니다" not in said
    assert _files(tmp_path / "song") == before and d.exists() == (found != "nothing")


def test_without_the_lock_a_finished_stage_is_still_used(tmp_path, no_lock):
    C.SongCache(tmp_path, "song").run("decode", "k", lambda d: {"n": 1})
    no_lock("song-decode-k")
    c = C.SongCache(tmp_path, "song")
    assert c.run("decode", "k", _never)[1] == {"n": 1} and c.log[0]["status"] == "cached"


def test_without_the_lock_nothing_is_downloaded_over_another_run(tmp_path, no_lock, monkeypatch):
    url = "https://example.invalid/watch?v=a"
    monkeypatch.setattr(fetch_url, "check_program", lambda p: Path(p))
    monkeypatch.setattr(subprocess, "run", _never)
    key = hashlib.sha1(url.encode()).hexdigest()[:12]
    no_lock(f"url-{key}")
    with pytest.raises(C.CacheLockError):
        fetch_url.fetch(url, "yt-dlp.exe", tmp_path)
    assert not (tmp_path / "_url").exists()
    d = C.safe_dir(tmp_path, "_url", key)
    (d / "yt-dlp_log.txt").write_bytes(b"x")                    # the other run has written its log, not yet the sound
    with pytest.raises(C.CacheLockError):
        fetch_url.fetch(url, "yt-dlp.exe", tmp_path)
    assert _files(d) == {"yt-dlp_log.txt": b"x"}
    (d / "audio.m4a").write_bytes(b"x")
    assert fetch_url.fetch(url, "yt-dlp.exe", tmp_path) == d / "audio.m4a"


def test_without_the_lock_the_game_check_runs_and_remembers_nothing(tmp_path, no_lock, monkeypatch):
    ran = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: ran.append(1) or subprocess.CompletedProcess(a, 0, "OK\n", ""))
    no_lock("probe")
    for there in (False, True):
        if there:
            C.safe_dir(tmp_path, "_probe")
        CFG.probe_game(Path(sys.executable), tmp_path, cache_dir=tmp_path)
        assert (tmp_path / "_probe").exists() == there and not list(tmp_path.glob("_probe/*"))
    assert len(ran) == 2


def test_a_lock_that_cannot_be_had_stops_the_run_and_costs_no_role(mocked, tmp_path, monkeypatch):  # noqa: F811
    """A failed mabi-ear stage is skipped and the run goes on without its role; a refused lock is no such failure."""
    monkeypatch.setattr(C, "LOCK_OPEN_SEC", 0.1)
    real = os.open

    def refuse(p, *a, **k):
        if "-drums-" in str(p) and str(p).endswith(".lock"):
            raise PermissionError(errno.EACCES, "no")
        return real(p, *a, **k)
    monkeypatch.setattr(C.os, "open", refuse)
    with pytest.raises(C.CacheLockError, match="-drums-"):
        PL.run(_write_mix(tmp_path / "song.wav"), tmp_path / "o", _paths(tmp_path), PL.Options(quiet=True))
    assert not (tmp_path / "o" / "roles.mid").exists()


def test_python_s_build_settings_are_read_before_the_stages_run_side_by_side(mocked, tmp_path, monkeypatch):  # noqa: F811
    """Read for the first time by two threads at once (torch's import and librosa's), one of them can get None."""
    order, real, beats, feats = [], PL.sysconfig.get_config_vars, models.beats, FE.stem_feats

    def noted(name, f):
        def go(*a, **k):
            order.append((name, threading.current_thread() is threading.main_thread()))
            return f(*a, **k)
        return go
    monkeypatch.setattr(PL.sysconfig, "get_config_vars", noted("settings", real))
    monkeypatch.setattr(models, "beats", noted("beats", beats))
    monkeypatch.setattr(FE, "stem_feats", noted("feats", feats))
    PL.run(_write_mix(tmp_path / "s.wav"), tmp_path / "o", _paths(tmp_path), PL.Options(quiet=True, shifts=1))
    first = [n for n, _ in order].index("settings")
    assert order[first][1] and first < min(order.index(("beats", False)), order.index(("feats", False)))
