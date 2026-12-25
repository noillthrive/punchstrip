"""The cache is data somebody else may have prepared, and every program this tool starts is a
real executable found in trusted places only.

- decoding never starts a program (the ffmpeg fallback is gone), whatever the file name and whatever sits in the
  current folder or on PATH.
- a link, junction or second file name planted anywhere below the cache root is never followed, written through
  or read as a finished stage (song folder, stage folders, _url, _probe; mabi-ear's library caches no longer live in
  the data cache).
- the URL rule lets through what real addresses hold (& % ! ; ...), and that is safe: yt-dlp is a real .exe
  started from an argument list, the URL after "--".
- a publish killed during its very first step leaves a folder the next run removes, provably ours.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import exe_stub
from punchstrip_draft import audio as A
from punchstrip_draft import cli
from punchstrip_draft import config as CFG
from punchstrip_draft import fetch_url
from punchstrip_draft import pipeline as PL
from punchstrip_draft.cache import (CacheLinkError, SongCache, is_link, key_of, plain_problem, remove_tree, safe_dir,
                                    sha256_file)
from punchstrip_draft.config import Paths, SetupError
from test_pipeline import _paths, _write_mix, mocked  # noqa: F401  (fixture)

WIN = sys.platform == "win32"


def _junction(link: Path, target: Path):
    if not WIN:
        pytest.skip("junctions are a Windows feature")
    import _winapi
    _winapi.CreateJunction(str(target), str(link))
    assert is_link(link)


def _hardlink(link: Path, target: Path):
    try:
        os.link(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("hard links are not available here")


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _victim(tmp_path, name="victim"):
    v = tmp_path / name
    v.mkdir()
    (v / "mix.wav").write_bytes(b"VICTIM MIX")
    (v / "result.json").write_text('{"duration": 99.0, "decoder": "x", "sr": 44100}', encoding="utf-8")
    (v / "keep.txt").write_bytes(b"precious")
    return v


def _snap(d: Path):
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


def _run(tmp_path, mix, out=None):
    return PL.run(mix, out or tmp_path / "out", _paths(tmp_path), PL.Options(quiet=True, n_excerpts=1))


# ------------------------------------------------------------------------------------------------ no ffmpeg

HOSTILE_NAMES = ["a&md,INJECTED_DIR&.wav", "b&&md,INJ2&.mp3", "%PATHEXT%&md,INJ3.flac", "c(1)^&md,INJ4.m4a",
                 "d;md,INJ5;.ogg", "e'&md,INJ6&'.wav", "-i x&md,INJ7.wav"]
FAKE_FFMPEG = {"ffmpeg.cmd": "@echo off\r\necho RAN>\"{m}\"\r\nexit /b 1\r\n",
               "ffmpeg.bat": "@echo off\r\necho RAN>\"{m}\"\r\nexit /b 1\r\n",
               "ffmpeg.exe": "@echo off\r\necho RAN>\"{m}\"\r\nexit /b 1\r\n"}     # a batch file named .exe


def test_decoding_never_starts_a_program(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError(f"a program was started: {a[:1]}")
    monkeypatch.setattr(subprocess, "Popen", boom)
    bad = tmp_path / "not audio&md,X&.wav"
    bad.write_bytes(b"RIFF\x00\x00\x00\x00WAVEjunk" * 50)
    with pytest.raises(A.DecodeError) as e:
        A.decode(bad)
    assert "ffmpeg" not in str(e.value)
    assert not hasattr(A, "_via_ffmpeg")


@pytest.mark.skipif(not WIN, reason="batch files are a Windows feature")
@pytest.mark.parametrize("name", HOSTILE_NAMES)
def test_hostile_input_names_run_no_planted_ffmpeg(tmp_path, monkeypatch, capsys, name):
    """A planted ffmpeg.cmd on PATH with the hostile name in the current folder, and variations: the
    fake ffmpeg in the current folder as .cmd, .bat and a batch named .exe, and '.' on PATH."""
    marker = tmp_path / "RAN.txt"
    on_path, work = tmp_path / "pathdir", tmp_path / "work"
    on_path.mkdir()
    work.mkdir()
    for fname, body in FAKE_FFMPEG.items():
        (on_path / fname).write_text(body.format(m=marker), encoding="utf-8")
        (work / fname).write_text(body.format(m=marker), encoding="utf-8")
    (work / name).write_bytes(b"this is not audio at all " * 100)
    monkeypatch.chdir(work)
    monkeypatch.setenv("PATH", os.pathsep.join([str(on_path), ".", os.environ.get("PATH", "")]))
    rc = cli.main([name, "--out", str(tmp_path / "o"), "--cache-dir", str(tmp_path / "c"), "--lead-tracker", "ear"])
    err = capsys.readouterr().err
    assert rc == 2 and "오디오로 읽지 못했습니다" in err and "ffmpeg" not in err
    assert not marker.exists()
    assert sorted(p.name for p in work.iterdir()) == sorted([name, *FAKE_FFMPEG])     # no INJ* folder appeared


def test_cache_wavs_are_read_without_audioread(tmp_path, monkeypatch):
    """librosa.load falls back to audioread, which starts `ffmpeg` found by a search that includes the current folder.
    The package reads every WAV with soundfile only (audio.read_mono), with the same result as librosa.load."""
    import numpy as np
    import soundfile as sf
    import librosa
    src = Path(A.__file__).parent
    for f in src.glob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert "librosa.load(" not in text.replace("librosa.load falls back", "") and "import audioread" not in text, f
    w = tmp_path / "x.wav"
    y = (0.2 * np.sin(2 * np.pi * 330 * np.arange(44100) / 44100)).astype(np.float32)
    sf.write(str(w), np.stack([y, 0.5 * y], 1), 44100, subtype="FLOAT")
    for sr in (None, 22050, 44100):
        got, s = A.read_mono(w, sr)
        ref, rs = librosa.load(str(w), sr=sr, mono=True)
        assert s == rs and got.dtype == np.float32 and np.allclose(got, ref, atol=1e-6)

    def boom(*a, **k):
        raise AssertionError(f"a program was started: {a[:1]}")
    monkeypatch.setattr(subprocess, "Popen", boom)
    bad = tmp_path / "broken.wav"
    bad.write_bytes(b"RIFF\x00\x00\x00\x00WAVEjunk" * 50)
    with pytest.raises(Exception) as e:
        A.read_mono(bad, 22050)
    assert "program was started" not in str(e.value)


# ------------------------------------------------------------------------------------------------ programs

@pytest.mark.skipif(not WIN, reason="the Windows program rule (PE .exe only)")
@pytest.mark.parametrize("name", ["python.cmd", "python.bat", "python.exe", "python"])
def test_mabi_ear_python_must_be_a_real_program(tmp_path, name):
    fake = tmp_path / name
    fake.write_text("@echo off\r\necho RAN>RAN.txt\r\n", encoding="utf-8")
    pkg = tmp_path / "analysis"
    (pkg / "mabiear").mkdir(parents=True)
    (pkg / "mabiear" / "server.py").write_text("", encoding="utf-8")
    paths = Paths(models_dir=tmp_path, cache_dir=tmp_path / "c", game_dir=None, game_model=None, ear_python=fake,
                  ear_pkg=pkg, yt_dlp=None)
    with pytest.raises(SetupError, match="실행 파일"):
        CFG.check_ear(paths)


@pytest.mark.skipif(not WIN, reason="the Windows program rule (PE .exe only)")
def test_game_python_must_be_a_real_program(tmp_path):
    g = tmp_path / "GAME"
    (g / ".venv" / "Scripts").mkdir(parents=True)
    (g / ".venv" / "Scripts" / "python.exe").write_text("@echo off\r\necho RAN>RAN.txt\r\n", encoding="utf-8")
    (g / "infer.py").write_text("", encoding="utf-8")
    model = g / "model.pt"
    model.write_bytes(b"x")
    paths = Paths(models_dir=tmp_path, cache_dir=tmp_path / "c", game_dir=g, game_model=model, ear_python=None,
                  ear_pkg=None, yt_dlp=None)
    with pytest.raises(SetupError, match="실행 파일"):
        CFG.check_game(paths)
    assert not (g / "RAN.txt").exists()


def test_launchers_start_programs_by_full_path_only():
    """cmd.exe looks for a bare command name in the current folder first: every program a draft .cmd starts is
    named by its full path (%~dp0... or %SystemRoot%...), and the lookup guard is set where a bare name could slip in."""
    import re
    builtin = re.compile(r"^(@echo|echo|rem|setlocal|endlocal|set|exit|if|goto|call :|:"
                         r"|for %%I in \(\"\.\"\) do set \"PUNCHSTRIP_START_DIR=%%~fI\"$)", re.I)
    folder = Path(A.__file__).parents[1]
    cmds = sorted(folder.glob("*.cmd"))
    assert {c.name for c in cmds} >= {"run-draft.cmd", "fetch-models.cmd", "setup-draft.cmd"}
    for c in cmds:
        for line in c.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or builtin.match(s):
                continue
            assert s.startswith(('"%~dp0', '"%SystemRoot%')), f"{c.name}: {s}"
    assert 'set "NoDefaultCurrentDirectoryInExePath=1"' in (folder / "setup-draft.cmd").read_text(encoding="utf-8")


def test_a_bare_ytdlp_name_is_never_taken_from_the_current_folder(tmp_path, monkeypatch):
    here, empty = tmp_path / "here", tmp_path / "empty"
    here.mkdir()
    empty.mkdir()
    stub = exe_stub(here / "yt-dlp.exe", f"open({str(tmp_path / 'RAN.txt')!r}, 'w').write('x')\n")
    monkeypatch.chdir(here)
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.delenv("YT_DLP", raising=False)
    monkeypatch.setattr(CFG, "_local", lambda: {})
    for given in ("yt-dlp.exe", "yt-dlp"):
        y = CFG.resolve(cache_dir=tmp_path / "c", yt_dlp=given).yt_dlp
        with pytest.raises(SetupError, match="찾지 못했습니다"):
            fetch_url.fetch("https://example.invalid/x", y, tmp_path / "c")
    assert not (tmp_path / "RAN.txt").exists() and stub.exists()


def test_the_mabi_ear_worker_is_isolated_and_runs_in_its_stage_folder(tmp_path, monkeypatch):
    """The worker: -I, its stage folder as working folder, library caches with the installed package (pickled code
    never comes from the data cache): a junction planted at the old <cache>/_ear_cache is never used."""
    seen = {}
    victim = tmp_path / "victim"
    victim.mkdir()
    croot = tmp_path / "cache"
    croot.mkdir()
    if WIN:
        _junction(croot / "_ear_cache", victim)

    def fake_run(cmd, **kw):
        seen["cmd"], seen["cwd"] = cmd, kw.get("cwd")
        seen["job"] = json.loads(Path(cmd[-2]).read_text(encoding="utf-8"))
        Path(cmd[-1]).write_text('{"ok": 1}', encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(PL.subprocess, "run", fake_run)
    pkg = tmp_path / "analysis"
    monkeypatch.setattr(PL, "check_ear", lambda paths: (Path(sys.executable), pkg))
    d = croot / "0123456789abcdef" / "drums-0123456789"
    d.mkdir(parents=True)
    assert PL.run_ear(None, croot, d, {"task": "drums"}) == {"ok": 1}
    assert seen["cmd"][1] == "-I" and Path(seen["cwd"]) == d
    assert Path(seen["job"]["cache"]) == pkg / ".cache"
    assert not any(victim.iterdir())


def test_the_worker_falls_back_to_a_private_folder_when_the_package_cache_is_not_writable(tmp_path, monkeypatch):
    from punchstrip_draft import ear_worker as W
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    for k in ("NUMBA_CACHE_DIR", "LIBROSA_CACHE_DIR", "LIBROSA_DATA_DIR", "MPLCONFIGDIR", "LIBROSA_CACHE_LEVEL"):
        monkeypatch.setenv(k, "placeholder")                   # restored after the test
    monkeypatch.setattr(sys, "path", list(sys.path))
    W._setup({"cache": str(blocker / "cache"), "pkg": str(tmp_path)})
    got = Path(os.environ["NUMBA_CACHE_DIR"])
    assert "mabiear-cache-" in got.parent.name and not str(got).startswith(str(blocker))


# ------------------------------------------------------------------------------------------------ the cache

def test_safe_dir_refuses_links_and_files_at_every_step(tmp_path):
    victim = _victim(tmp_path)
    root = tmp_path / "cache"
    safe_dir(root, "a", "b")
    _junction(root / "a" / "j", victim)
    (root / "a" / "f").write_text("x", encoding="utf-8")
    for parts in (("a", "j"), ("a", "j", "deeper"), ("a", "f"), ("a", "f", "x")):
        with pytest.raises(CacheLinkError):
            safe_dir(root, *parts)
    for bad in ("..", ".", "a/b", "a\\b", "C:", "x.", "x "):
        with pytest.raises(ValueError):
            safe_dir(root, bad)
    assert _snap(victim) == {"mix.wav": b"VICTIM MIX", "keep.txt": b"precious",
                             "result.json": (victim / "result.json").read_bytes()}


def test_the_cache_root_itself_may_be_a_link_the_user_made(tmp_path):
    real = tmp_path / "other_drive_cache"
    real.mkdir()
    _junction(tmp_path / "cache", real)
    assert safe_dir(tmp_path / "cache", "x").is_dir() and (real / "x").is_dir()


def test_c1_song_folder_junction_stops_the_run(mocked, tmp_path, capsys):
    mix = _write_mix(tmp_path / "song.wav")
    victim = _victim(tmp_path)
    before = _snap(victim)
    croot = tmp_path / "cache"
    croot.mkdir()
    _junction(croot / sha256_file(mix)[:16], victim)
    with pytest.raises(CacheLinkError, match="캐시 폴더"):
        _run(tmp_path, mix)
    assert _snap(victim) == before and not (tmp_path / "out").exists()
    assert mocked["separate"] == 0


@pytest.mark.parametrize("stage", ["decode", "separate"])
@pytest.mark.parametrize("with_meta", [False, True])
def test_a_stage_folder_junction_is_never_written_or_read(mocked, tmp_path, stage, with_meta):
    """The decode stage key is a constant, so anybody can plant a junction there. Followed, it would make the run
    overwrite the outside mix.wav, or with a meta.json read it and publish pieces of it as excerpts."""
    mix = _write_mix(tmp_path / "song.wav")
    victim = _victim(tmp_path)
    if with_meta:
        (victim / "meta.json").write_text(json.dumps({"stage": stage, "key": "x", "seconds": 1}), encoding="utf-8")
    before = _snap(victim)
    song = tmp_path / "cache" / sha256_file(mix)[:16]
    song.mkdir(parents=True)
    if stage == "decode":
        name = f"decode-{key_of('decode', 1)}"
    else:                                                      # a later stage: let decode run first
        _run(tmp_path, mix)
        name = next(p.name for p in song.iterdir() if p.name.startswith("separate-"))
        remove_tree(song / name)
    _junction(song / name, victim)
    with pytest.raises(CacheLinkError, match=name):
        _run(tmp_path, mix, tmp_path / "out2")
    assert _snap(victim) == before
    assert not (tmp_path / "out2").exists()


def test_a_hard_linked_cached_file_is_not_read_and_the_outside_file_is_kept(mocked, tmp_path):
    """Variation: a real stage folder with a forged meta.json whose mix.wav is a second name of an outside file."""
    import soundfile as sf
    import numpy as np
    mix = _write_mix(tmp_path / "song.wav")
    secret = tmp_path / "secret.wav"
    sf.write(str(secret), (0.3 * np.sin(2 * np.pi * 523 * np.arange(44100 * 70) / 44100)).astype(np.float32), 44100)
    before = secret.read_bytes()
    k = key_of("decode", 1)
    d = tmp_path / "cache" / sha256_file(mix)[:16] / f"decode-{k}"
    d.mkdir(parents=True)
    _hardlink(d / "mix.wav", secret)
    (d / "result.json").write_text(json.dumps({"duration": 70.0, "decoder": "soundfile", "sr": 44100}),
                                   encoding="utf-8")
    (d / "meta.json").write_text(json.dumps({"stage": "decode", "key": k, "seconds": 1}), encoding="utf-8")
    R = _run(tmp_path, mix)
    assert next(t for t in R["timing"] if t["stage"] == "decode")["status"] == "computed"
    assert secret.read_bytes() == before                      # its other name was removed, never written through
    assert os.stat(d / "mix.wav").st_nlink == 1 and R["input"]["duration_sec"] < 70


def test_a_junction_inside_a_stage_folder_makes_it_foreign_and_is_removed_as_a_link(mocked, tmp_path):
    mix = _write_mix(tmp_path / "song.wav")
    _run(tmp_path, mix)
    victim = _victim(tmp_path)
    before = _snap(victim)
    song = tmp_path / "cache" / sha256_file(mix)[:16]
    d = next(p for p in song.iterdir() if p.name.startswith("separate-"))
    _junction(d / "planted", victim)
    assert plain_problem(d) == "link planted"
    R = _run(tmp_path, mix)
    assert next(t for t in R["timing"] if t["stage"] == "separate")["status"] == "computed"
    assert _snap(victim) == before and not os.path.lexists(d / "planted")


def test_a_meta_for_another_stage_or_key_is_not_a_cached_result(mocked, tmp_path):
    mix = _write_mix(tmp_path / "song.wav")
    _run(tmp_path, mix)
    song = tmp_path / "cache" / sha256_file(mix)[:16]
    d = next(p for p in song.iterdir() if p.name.startswith("decode-"))
    (d / "meta.json").write_text(json.dumps({"stage": "beats", "key": "0000000000"}), encoding="utf-8")
    R = _run(tmp_path, mix)
    assert next(t for t in R["timing"] if t["stage"] == "decode")["status"] == "computed"


def test_a_file_in_place_of_the_song_folder_stops_the_run(mocked, tmp_path):
    mix = _write_mix(tmp_path / "song.wav")
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / sha256_file(mix)[:16]).write_bytes(b"x")
    with pytest.raises(CacheLinkError, match="파일"):
        _run(tmp_path, mix)


def test_a_file_in_place_of_a_stage_folder_is_replaced(mocked, tmp_path):
    mix = _write_mix(tmp_path / "song.wav")
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"precious")
    d = tmp_path / "cache" / sha256_file(mix)[:16] / f"decode-{key_of('decode', 1)}"
    d.parent.mkdir(parents=True)
    _hardlink(d, outside)
    _run(tmp_path, mix)
    assert d.is_dir() and outside.read_bytes() == b"precious"


def test_drop_stems_refuses_a_junctioned_song_folder(tmp_path, capsys):
    mix = tmp_path / "song.wav"
    mix.write_bytes(b"x" * 100)
    victim = tmp_path / "music"
    victim.mkdir()
    (victim / "separate-0123456789").mkdir()
    (victim / "separate-0123456789" / "vocals.wav").write_bytes(b"precious")
    (tmp_path / "cache").mkdir()
    _junction(tmp_path / "cache" / sha256_file(mix)[:16], victim)
    rc = cli.main(["drop-stems", str(mix), "--cache-dir", str(tmp_path / "cache")])
    assert rc == 2 and "캐시 폴더" in capsys.readouterr().err
    assert (victim / "separate-0123456789" / "vocals.wav").read_bytes() == b"precious"


# ------------------------------------------------------------------------------------------------ _url and _probe

def _url_dir(tmp_path, url):
    import hashlib
    return tmp_path / "cache" / "_url" / hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]


@pytest.mark.parametrize("where", ["id", "_url"])
def test_url_download_folder_junction_stops_before_ytdlp_runs(tmp_path, where):
    url = "https://example.invalid/watch?v=1&list=2"
    ran = tmp_path / "RAN.txt"
    stub = exe_stub(tmp_path / "yt-dlp.exe", f"open({str(ran)!r}, 'w').write('x')\n")
    victim = _victim(tmp_path)
    (victim / "audio.m4a").write_bytes(b"SECRET AUDIO")
    before = _snap(victim)
    d = _url_dir(tmp_path, url)
    if where == "id":
        d.parent.mkdir(parents=True)
        _junction(d, victim)
    else:
        (tmp_path / "cache").mkdir()
        _junction(d.parent, victim)
    with pytest.raises(CacheLinkError):
        fetch_url.fetch(url, str(stub), tmp_path / "cache")
    assert not ran.exists() and _snap(victim) == before


@pytest.mark.parametrize("name", ["audio.m4a", "audio.m4a.part", "yt-dlp_log.txt"])
def test_a_second_name_of_an_outside_file_in_the_download_folder_stops_the_run(tmp_path, name):
    url = "https://example.invalid/watch?v=1"
    ran = tmp_path / "RAN.txt"
    stub = exe_stub(tmp_path / "yt-dlp.exe", f"open({str(ran)!r}, 'w').write('x')\n")
    secret = tmp_path / "secret.bin"
    secret.write_bytes(b"precious")
    d = _url_dir(tmp_path, url)
    d.mkdir(parents=True)
    _hardlink(d / name, secret)
    with pytest.raises(SetupError, match="hard link"):
        fetch_url.fetch(url, str(stub), tmp_path / "cache")
    assert not ran.exists() and secret.read_bytes() == b"precious"


def test_probe_stamp_folder_junction_stops_and_writes_nothing_outside(tmp_path):
    victim = tmp_path / "victim"
    victim.mkdir()
    croot = tmp_path / "cache"
    croot.mkdir()
    _junction(croot / "_probe", victim)
    with pytest.raises(CacheLinkError, match="_probe"):
        CFG.probe_game(Path(sys.executable), tmp_path, modules=("json",), cache_dir=croot)
    assert not any(victim.iterdir())


def test_a_link_inside_the_probe_folder_stops_the_run(tmp_path):
    victim = tmp_path / "victim"
    victim.mkdir()
    croot = tmp_path / "cache"
    (croot / "_probe").mkdir(parents=True)
    _junction(croot / "_probe" / "game-000000000000.ok", victim)
    with pytest.raises(SetupError, match="_probe"):
        CFG.probe_game(Path(sys.executable), tmp_path, modules=("json",), cache_dir=croot)
    assert not any(victim.iterdir())


def test_probe_stamp_is_written_when_the_folder_is_ours(tmp_path):
    CFG.probe_game(Path(sys.executable), tmp_path, modules=("json",), cache_dir=tmp_path / "c")
    assert len(list((tmp_path / "c" / "_probe").glob("game-*.ok"))) == 1


# ------------------------------------------------------------------------------------------------ the URL rule

ALLOWED = ["https://www.youtube.com/watch?v=abc123&list=PLx&index=2",
           "https://www.youtube.com/watch?v=abc123&t=42s",
           "https://music.youtube.com/watch?v=abc&feature=share&si=xyz",
           "https://cdn.example.invalid/My%20Song%20(live).m4a?X-Amz-Credential=a%2Fb&X-Amz-Signature=0f",
           "https://example.invalid/%ED%95%9C%EA%B8%80.flac",
           "https://example.invalid/a?x=%PATHEXT%&y=!PATH!",
           "https://example.invalid/a;b=c,d(e)*f+g$h@i~j"]


@pytest.mark.parametrize("url", ALLOWED)
def test_ordinary_links_pass_and_reach_ytdlp_verbatim(tmp_path, url):
    log = tmp_path / "ran.json"
    stub = exe_stub(tmp_path / "yt-dlp.exe", "import sys, json, os\n"
                    f"open({str(log)!r}, 'w', encoding='utf-8').write(json.dumps([sys.argv[1:], os.getcwd()]))\n"
                    "sys.exit(1)\n")
    assert fetch_url.check_url(url) == url
    with pytest.raises(Exception):
        fetch_url.fetch(url, str(stub), tmp_path / "c")
    argv, cwd = json.loads(log.read_text(encoding="utf-8"))
    # its own new folder below _url (removed afterwards), never the caller's or the reused cache folder (0.8.0)
    run = Path(cwd)
    assert argv[-2:] == ["--", url] and run.parent == tmp_path / "c" / "_url"
    assert run.name.startswith(_url_dir(tmp_path, url).name + ".dl-") and not run.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["c", "ran.json", "yt-dlp.exe"]


@pytest.mark.parametrize("url", ['https://example.invalid/a"b', "https://example.invalid/a'b",
                                 "https://example.invalid/a\\b", "https://example.invalid/a<b",
                                 "https://example.invalid/a>b", "https://example.invalid/a^b",
                                 "https://example.invalid/a|b", "https://example.invalid/a`b`",
                                 "https://example.invalid/a{b}", "https://example.invalid/a b",
                                 "-https://example.invalid/", "file:///C:/x", "https:///x"])
def test_still_refused(url):
    with pytest.raises(CFG.InputError):
        fetch_url.check_url(url)


# ------------------------------------------------------------------------------------------------ L-new1

def _back(tmp_path, pid=None):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    b = out / f".publish-old-{pid or _dead_pid()}"
    b.mkdir()
    return out, b


@pytest.mark.parametrize("files_dir", [False, True])
@pytest.mark.parametrize("tmp_names", [[], ["journal.json.k3x_9q1a.tmp"], ["journal.json.a.tmp", "journal.json.b1.tmp"]])
def test_a_publish_killed_in_its_first_step_is_cleaned_up_silently(tmp_path, capsys, files_dir, tmp_names):
    out, b = _back(tmp_path)
    if files_dir:
        (b / "files").mkdir()
    for n in tmp_names:
        (b / n).write_text('{"tool": "punchstrip-draft", "pha', encoding="utf-8")
    (out / "roles.mid").write_bytes(b"CURRENT")
    log = PL.clean_stale_staging(out)
    assert not b.exists() and (out / "roles.mid").read_bytes() == b"CURRENT"
    assert capsys.readouterr().err == "" and any("no journal yet" in x for x in log)


@pytest.mark.parametrize("plant", ["extra_file", "file_in_files", "junction", "hardlink_tmp", "other_tmp_name",
                                   "tmp_folder"])
def test_anything_more_than_the_first_step_leftover_is_kept_and_warned(tmp_path, capsys, plant):
    out, b = _back(tmp_path)
    (b / "files").mkdir()
    (b / "journal.json.k3x9.tmp").write_text("x", encoding="utf-8")
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_bytes(b"precious")
    if plant == "extra_file":
        (b / "notes.txt").write_text("mine", encoding="utf-8")
    elif plant == "file_in_files":
        (b / "files" / "roles.mid").write_bytes(b"OLD")
    elif plant == "junction":
        _junction(b / "files" / "excerpts", victim)
    elif plant == "hardlink_tmp":
        _hardlink(b / "journal.json.zz.tmp", victim / "keep.txt")
    elif plant == "other_tmp_name":
        (b / "journal.json.k3x9.tmp.exe").write_bytes(b"MZ")
    elif plant == "tmp_folder":
        (b / "journal.json.dir.tmp").mkdir()
    PL.clean_stale_staging(out)
    assert b.exists() and (victim / "keep.txt").read_bytes() == b"precious"
    assert "건드리지 않았습니다" in capsys.readouterr().err


def test_a_live_runs_first_step_folder_is_left_alone(tmp_path, capsys):
    out, b = _back(tmp_path, pid=os.getpid())
    (b / "journal.json.k3x9.tmp").write_text("x", encoding="utf-8")
    PL.clean_stale_staging(out)
    assert b.exists() and capsys.readouterr().err == ""


def test_publish_writes_its_journal_before_the_files_folder(tmp_path, monkeypatch):
    """The order that makes a kill in the first step leave only the folder above."""
    order = []
    real_jsave, real_mkdir = PL.jsave, Path.mkdir

    def jsave(p, obj, indent=1):
        order.append(("journal", Path(p).parent.name))
        return real_jsave(p, obj, indent)

    def mkdir(self, *a, **k):
        if self.name == "files":
            order.append(("files", self.parent.name))
        return real_mkdir(self, *a, **k)
    monkeypatch.setattr(PL, "jsave", jsave)
    monkeypatch.setattr(Path, "mkdir", mkdir)
    stage = tmp_path / ".out.partial-1"
    stage.mkdir()
    (stage / "roles.mid").write_bytes(b"NEW")
    PL._publish(stage, tmp_path / "out")
    firsts = [k for k, parent in order if parent.startswith(".publish-old-")][:2]
    assert firsts == ["journal", "files"]
