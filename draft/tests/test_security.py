"""Untrusted input must never become a command, and data read back from --out or the cache must never make this tool
delete, move or overwrite anything outside its own output names inside --out.

Threat model: tool arguments, input names, URLs, manifests and whatever already sits in --out or in the cache are
untrusted (an agent can be steered, --out can be a downloaded folder, a cache can be copied). The environment,
local.json, the options that name programs and folders, and installed programs are trusted. The cache side and the
program rule are in test_cache_and_programs.py.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import exe_stub
from punchstrip_draft import cli
from punchstrip_draft import config as CFG
from punchstrip_draft import fetch_url
from punchstrip_draft import pipeline as PL
from punchstrip_draft.cache import SongCache, is_link
from punchstrip_draft.config import InputError, OutputError, SetupError

WIN = sys.platform == "win32"


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _junction(link: Path, target: Path):
    if not WIN:
        pytest.skip("junctions are a Windows feature")
    import _winapi
    _winapi.CreateJunction(str(target), str(link))
    assert is_link(link)


def _symlink(link: Path, target: Path, is_dir=False):
    try:
        os.symlink(target, link, target_is_directory=is_dir)
    except (OSError, NotImplementedError):
        pytest.skip("creating symbolic links needs a privilege this account does not have")


# ------------------------------------------------------------------------------------------------ yt-dlp and the URL

INJECTIONS = [
    "https://example.invalid/watch?v=1&echo.INJECTED>INJECTED_MARKER.txt",     # the first reported case
    "https://example.invalid/x|echo INJECTED>INJECTED_MARKER.txt",
    "https://example.invalid/x^&echo INJECTED>INJECTED_MARKER.txt",
    'https://example.invalid/x"&echo INJECTED>INJECTED_MARKER.txt&"',
    "https://example.invalid/x'&echo INJECTED>INJECTED_MARKER.txt&'",
    "https://example.invalid/x<INJECTED_MARKER.txt",
    "https://example.invalid/x{a}",
    "https://example.invalid/x`calc`",
    "https://example.invalid/a b",
    "https://example.invalid/a\tb",
    "https://example.invalid/a\nb",
    "https://example.invalid/a\rb",
    "https://example.invalid/a\x00b",
    "https://example.invalid/a\u3000b",                                        # ideographic space
    "-https://example.invalid/x",
    "--exec=calc",
    "file:///C:/Windows/win.ini",
    "ftp://example.invalid/x",
    "javascript:alert(1)",
    "https:///nohost",
    "C:\\Windows\\win.ini",
    "",
    "https://example.invalid/" + "a" * 3000,
]


@pytest.mark.parametrize("url", INJECTIONS, ids=range(len(INJECTIONS)))
def test_unsafe_urls_are_refused_before_anything_runs(tmp_path, monkeypatch, capsys, url):
    log = tmp_path / "ran.json"
    stub = exe_stub(tmp_path / "yt-dlp.exe", "import sys, json\n"
                    f"open({str(log)!r}, 'w').write(json.dumps(sys.argv[1:]))\n")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(InputError):
        fetch_url.check_url(url)
    if "\x00" not in url:                                       # a NUL cannot reach a real command line
        rc = cli.main(["--url", url, "--out", str(tmp_path / "o"), "--yt-dlp", str(stub),
                       "--cache-dir", str(tmp_path / "c")])
        assert rc == 2
        assert "--url" in capsys.readouterr().err
    assert not log.exists() and not (tmp_path / "INJECTED_MARKER.txt").exists()
    assert not (tmp_path / "c").exists() and not (tmp_path / "o").exists()


@pytest.mark.parametrize("url", ["https://example.invalid/watch?v=dQw4w9WgXcQ",
                                 "http://example.invalid:8080/a/b.m4a?x=1",
                                 "https://www.example.invalid/@channel/video/123-abc_def.~:+,;=",
                                 "https://xn--vv4b11d.example/노래?v=1"])
def test_plain_urls_pass_and_reach_ytdlp_as_one_argument_after_the_separator(tmp_path, url):
    log = tmp_path / "ran.json"
    stub = exe_stub(tmp_path / "yt-dlp.exe", "import sys, json\n"
                    f"open({str(log)!r}, 'w', encoding='utf-8').write(json.dumps(sys.argv[1:]))\nsys.exit(1)\n")
    assert fetch_url.check_url(url) == url
    with pytest.raises(Exception):
        fetch_url.fetch(url, str(stub), tmp_path / "c")
    argv = json.loads(log.read_text(encoding="utf-8"))
    assert argv[-2:] == ["--", url]


SCRIPTS = {
    "yt-dlp.cmd": "@echo off\r\necho INJECTED>\"{m}\"\r\n",
    "yt-dlp.bat": "@echo off\r\necho INJECTED>\"{m}\"\r\n",
    "yt-dlp.CMD": "@echo off\r\necho INJECTED>\"{m}\"\r\n",
    "yt-dlp.ps1": "Set-Content -Path '{m}' -Value INJECTED\r\n",
    "yt-dlp": "#!/bin/sh\necho INJECTED > '{m}'\n",
    "yt-dlp.exe": "@echo off\r\necho INJECTED>\"{m}\"\r\n",          # a batch file renamed to .exe (no PE header)
    "yt-dlp.com": "@echo off\r\necho INJECTED>\"{m}\"\r\n",
}


@pytest.mark.skipif(not WIN, reason="the Windows program rule (PE .exe only)")
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_ytdlp_must_be_a_real_program_not_a_script(tmp_path, capsys, name):
    marker = tmp_path / "INJECTED_MARKER.txt"
    stub = tmp_path / name
    stub.write_text(SCRIPTS[name].format(m=marker), encoding="utf-8")
    with pytest.raises(SetupError, match="실행 파일"):
        fetch_url.check_program(stub)
    rc = cli.main(["--url", "https://example.invalid/watch?v=1", "--out", str(tmp_path / "o"), "--yt-dlp", str(stub),
                   "--cache-dir", str(tmp_path / "c")])
    err = capsys.readouterr().err
    assert rc == 2 and "실행 파일" in err and len([x for x in err.splitlines() if x.strip()]) == 1
    assert not marker.exists()


def test_a_link_named_exe_that_points_to_a_batch_file_is_refused(tmp_path):
    bat = tmp_path / "real.cmd"
    bat.write_text("@echo off\r\necho INJECTED>INJECTED_MARKER.txt\r\n", encoding="utf-8")
    link = tmp_path / "yt-dlp.exe"
    _symlink(link, bat)
    with pytest.raises(SetupError, match="실행 파일"):
        fetch_url.check_program(link)


def test_ytdlp_lookup_uses_path_exe_only_never_the_current_folder(tmp_path, monkeypatch):
    on_path, here = tmp_path / "bin", tmp_path / "here"
    on_path.mkdir()
    here.mkdir()
    (on_path / "yt-dlp.cmd").write_text("@echo off\r\n", encoding="utf-8")
    (here / "yt-dlp.exe").write_bytes(b"MZ")
    monkeypatch.chdir(here)
    monkeypatch.setenv("PATH", str(on_path))
    monkeypatch.delenv("YT_DLP", raising=False)
    monkeypatch.setattr(CFG, "_local", lambda: {})
    expected = None if WIN else None
    assert CFG.resolve(cache_dir=tmp_path / "c").yt_dlp == expected        # a .cmd on PATH and an .exe in cwd: none
    (on_path / ("yt-dlp.exe" if WIN else "yt-dlp")).write_bytes(b"MZ")
    assert CFG.resolve(cache_dir=tmp_path / "c").yt_dlp == str(on_path / ("yt-dlp.exe" if WIN else "yt-dlp"))


def test_relative_ytdlp_path_works_from_any_folder(tmp_path, monkeypatch):
    """A relative --yt-dlp (or YT_DLP) is made absolute, so the worker finds it whatever the run's folder."""
    (tmp_path / "tools").mkdir()
    stub = exe_stub(tmp_path / "tools" / "yt-dlp.exe", "import sys\nsys.exit(1)\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(CFG, "_local", lambda: {})
    for given in ("tools/yt-dlp.exe", ".\\tools\\yt-dlp.exe", "./tools/yt-dlp.exe"):
        got = CFG.resolve(cache_dir=tmp_path / "c", yt_dlp=given).yt_dlp
        assert Path(got).is_absolute() and Path(got).samefile(stub), given
    monkeypatch.setenv("YT_DLP", "tools/yt-dlp.exe")
    assert Path(CFG.resolve(cache_dir=tmp_path / "c").yt_dlp).samefile(stub)
    monkeypatch.chdir(tmp_path / "tools")
    with pytest.raises(Exception) as e:                    # yt-dlp runs (exit 1): it was found by its absolute path
        fetch_url.fetch("https://example.invalid/x", CFG.resolve(cache_dir=tmp_path / "c",
                                                                 yt_dlp=str(stub)).yt_dlp, tmp_path / "c")
    assert "exit 1" in str(e.value)


# ------------------------------------------------------------------------------------------------ the publish journal

def _plant(out: Path, journal: dict, files: dict | None = None) -> Path:
    back = out / f".publish-old-{_dead_pid()}"
    (back / "files").mkdir(parents=True)
    for rel, data in (files or {}).items():
        p = back / "files" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    (back / "journal.json").write_text(json.dumps(journal), encoding="utf-8")
    return back


def _victims(tmp_path):
    v1 = tmp_path / "victim_rel.txt"
    v2 = tmp_path / "elsewhere" / "victim_abs.txt"
    v3 = tmp_path / "victim.wav"
    v2.parent.mkdir()
    for v in (v1, v2, v3):
        v.write_bytes(b"precious")
    return v1, v2, v3


def _intact(*vs):
    return all(v.exists() and v.read_bytes() == b"precious" for v in vs)


def test_planted_journal_deletes_nothing_outside_out(tmp_path, capsys):
    out = tmp_path / "out"
    out.mkdir()
    v1, v2, _ = _victims(tmp_path)
    back = _plant(out, {"tool": "punchstrip-draft", "phase": "place", "aside": [],
                        "new": ["../victim_rel.txt", str(v2)]})
    PL.clean_stale_staging(out)
    err = capsys.readouterr().err
    assert _intact(v1, v2)
    assert back.exists()                                    # left alone, not acted on
    assert "건드리지 않았습니다" in err and len([x for x in err.splitlines() if x.strip()]) == 1


BAD_ENTRIES = [
    "../victim_rel.txt", "..\\victim_rel.txt", "excerpts/../../victim_rel.txt", "excerpts/..\\..\\victim.wav",
    "excerpts/ex1_bars_1-4.wav/../../../victim.wav", "C:victim_rel.txt", "/victim_rel.txt", "\\victim_rel.txt",
    "//?/C:/victim.txt", "roles.mid:stream", "roles.mid/../../victim_rel.txt", "ROLES.MID", "roles.mid ",
    "roles.mid.", "excerpts/ex1_bars_1-4.wav ", "excerpts/ex١_bars_1-4.wav", "excerpts/x.wav", "other.txt", "",
    None, 5, ["roles.mid"], {"a": 1},
]


@pytest.mark.parametrize("entry", BAD_ENTRIES, ids=range(len(BAD_ENTRIES)))
@pytest.mark.parametrize("where", ["new", "aside"])
def test_journal_with_any_foreign_entry_is_ignored_whole(tmp_path, capsys, entry, where):
    out = tmp_path / "out"
    out.mkdir()
    v1, v2, v3 = _victims(tmp_path)
    (out / "roles.mid").write_bytes(b"CURRENT")
    j = {"tool": "punchstrip-draft", "phase": "place", "aside": [], "new": ["roles.mid"]}
    j[where] = j[where] + [entry]
    back = _plant(out, j)
    PL.clean_stale_staging(out)
    assert _intact(v1, v2, v3)
    assert (out / "roles.mid").read_bytes() == b"CURRENT"   # nothing done at all, not even to our own names
    assert back.exists() and "건드리지 않았습니다" in capsys.readouterr().err


@pytest.mark.parametrize("journal", [
    "not json", "[]", '{"tool": "other-tool", "phase": "place", "aside": [], "new": ["roles.mid"]}',
    '{"tool": "punchstrip-draft", "phase": "explode", "aside": [], "new": ["roles.mid"]}',
    '{"tool": "punchstrip-draft", "phase": "place", "aside": "roles.mid", "new": []}',
    '{"tool": "punchstrip-draft", "phase": "place", "aside": [], "new": ' + json.dumps(["roles.mid"] * 65) + "}",
])
def test_malformed_journals_are_reported_and_left(tmp_path, capsys, journal):
    out = tmp_path / "out"
    out.mkdir()
    (out / "roles.mid").write_bytes(b"CURRENT")
    back = out / f".publish-old-{_dead_pid()}"
    back.mkdir()
    (back / "journal.json").write_text(journal, encoding="utf-8")
    PL.clean_stale_staging(out)
    assert (out / "roles.mid").read_bytes() == b"CURRENT" and back.exists()
    assert len([x for x in capsys.readouterr().err.splitlines() if x.strip()]) == 1


def test_journal_through_a_junctioned_excerpts_folder_deletes_nothing(tmp_path):
    out, victim_dir = tmp_path / "out", tmp_path / "music"
    out.mkdir()
    victim_dir.mkdir()
    (victim_dir / "ex1_bars_1-4.wav").write_bytes(b"precious")
    _junction(out / "excerpts", victim_dir)
    back = _plant(out, {"tool": "punchstrip-draft", "phase": "place", "aside": [],
                        "new": ["excerpts/ex1_bars_1-4.wav"]})
    PL.clean_stale_staging(out)
    assert _intact(victim_dir / "ex1_bars_1-4.wav") and back.exists()


def test_junction_inside_the_aside_folder_cannot_pull_files_in(tmp_path):
    """A planted `files/excerpts` junction would make the restore MOVE someone else's files into --out."""
    out, victim_dir = tmp_path / "out", tmp_path / "music"
    out.mkdir()
    victim_dir.mkdir()
    (victim_dir / "ex1_bars_1-4.wav").write_bytes(b"precious")
    back = out / f".publish-old-{_dead_pid()}"
    (back / "files").mkdir(parents=True)
    _junction(back / "files" / "excerpts", victim_dir)
    (back / "journal.json").write_text(json.dumps({"tool": "punchstrip-draft", "phase": "aside",
                                                   "aside": ["excerpts/ex1_bars_1-4.wav"], "new": []}),
                                       encoding="utf-8")
    PL.clean_stale_staging(out)
    assert _intact(victim_dir / "ex1_bars_1-4.wav") and not (out / "excerpts").exists()


def test_a_junction_named_like_the_aside_folder_is_skipped(tmp_path):
    out, victim_dir = tmp_path / "out", tmp_path / "elsewhere"
    out.mkdir()
    (victim_dir / "files").mkdir(parents=True)
    (victim_dir / "files" / "roles.mid").write_bytes(b"precious")
    (victim_dir / "journal.json").write_text(json.dumps({"tool": "punchstrip-draft", "phase": "aside",
                                                         "aside": ["roles.mid"], "new": []}), encoding="utf-8")
    _junction(out / f".publish-old-{_dead_pid()}", victim_dir)
    PL.clean_stale_staging(out)
    assert _intact(victim_dir / "files" / "roles.mid") and not (out / "roles.mid").exists()


def test_extra_files_in_the_aside_folder_make_the_journal_ignored(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    back = _plant(out, {"tool": "punchstrip-draft", "phase": "aside", "aside": ["roles.mid"], "new": []},
                  {"roles.mid": b"OLD", "evil.dll": b"MZ"})
    PL.clean_stale_staging(out)
    assert not (out / "roles.mid").exists() and not (out / "evil.dll").exists() and back.exists()


def test_a_valid_journal_still_rolls_back(tmp_path):
    out = tmp_path / "out"
    (out / "excerpts").mkdir(parents=True)
    (out / "roles.mid").write_bytes(b"NEW")
    back = _plant(out, {"tool": "punchstrip-draft", "phase": "place",
                        "aside": ["roles.mid", "excerpts/ex2_bars_9-12.wav"], "new": ["roles.mid", "draft_report.md"]},
                  {"roles.mid": b"OLD", "excerpts/ex2_bars_9-12.wav": b"OLDEX"})
    PL.clean_stale_staging(out)
    assert (out / "roles.mid").read_bytes() == b"OLD" and (out / "excerpts" / "ex2_bars_9-12.wav").read_bytes() == b"OLDEX"
    assert not back.exists()


# ------------------------------------------------------------------------------------------------ publishing into --out

def _stage(tmp_path) -> Path:
    stage = tmp_path / ".out.partial-1"
    (stage / "excerpts").mkdir(parents=True)
    (stage / "roles.mid").write_bytes(b"NEWMID")
    (stage / "draft_report.json").write_bytes(b"{}")
    (stage / "excerpts" / "ex1_bars_1-4.wav").write_bytes(b"NEWEX")
    return stage


def test_publish_refuses_an_excerpts_junction_and_touches_nothing_behind_it(tmp_path):
    out, victim_dir = tmp_path / "out", tmp_path / "music"
    out.mkdir()
    victim_dir.mkdir()
    for n in ("ex1_bars_1-4.wav", "ex7_bars_20-24.wav", "song.wav"):
        (victim_dir / n).write_bytes(b"precious")
    _junction(out / "excerpts", victim_dir)
    with pytest.raises(OutputError, match="excerpts"):
        PL._publish(_stage(tmp_path), out)
    assert all(_intact(victim_dir / n) for n in ("ex1_bars_1-4.wav", "ex7_bars_20-24.wav", "song.wav"))
    assert not list(out.glob(".publish-old-*"))


def test_publish_moves_aside_only_our_excerpt_names(tmp_path):
    out = tmp_path / "out"
    (out / "excerpts").mkdir(parents=True)
    (out / "excerpts" / "my_take.wav").write_bytes(b"precious")
    (out / "excerpts" / "ex3_bars_5-8.wav").write_bytes(b"OLD")
    PL._publish(_stage(tmp_path), out)
    assert _intact(out / "excerpts" / "my_take.wav")
    assert not (out / "excerpts" / "ex3_bars_5-8.wav").exists()
    assert (out / "excerpts" / "ex1_bars_1-4.wav").read_bytes() == b"NEWEX"


def test_publish_refuses_a_folder_or_link_in_place_of_a_result_file(tmp_path):
    out = tmp_path / "out"
    (out / "roles.mid").mkdir(parents=True)
    (out / "roles.mid" / "keep.txt").write_bytes(b"precious")
    with pytest.raises(OutputError, match="roles.mid"):
        PL._publish(_stage(tmp_path), out)
    assert _intact(out / "roles.mid" / "keep.txt")


def test_planted_links_in_place_of_our_hidden_folders_stop_the_run(tmp_path):
    victim_dir = tmp_path / "elsewhere"
    victim_dir.mkdir()
    (victim_dir / "keep.txt").write_bytes(b"precious")
    link = tmp_path / f".out.partial-{os.getpid()}"
    _junction(link, victim_dir)
    with pytest.raises(OutputError):
        PL._fresh_dir(link, "준비 폴더")
    assert _intact(victim_dir / "keep.txt")


def test_stale_staging_with_a_junction_inside_is_left_alone(tmp_path):
    out, victim_dir = tmp_path / "out", tmp_path / "elsewhere"
    victim_dir.mkdir()
    (victim_dir / "roles.mid").write_bytes(b"precious")
    stale = tmp_path / f".out.partial-{_dead_pid()}"
    stale.mkdir()
    (stale / PL.STAGE_MARK).write_text("x", encoding="utf-8")
    _junction(stale / "excerpts", victim_dir)
    PL.clean_stale_staging(out)
    assert _intact(victim_dir / "roles.mid") and stale.exists()


def test_out_write_check_never_writes_through_a_planted_link(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"precious")
    _symlink(out / ".write_test", victim)
    cli._writable_dir(out)
    assert _intact(victim)


# ------------------------------------------------------------------------------------------------ the cache

def test_cache_logs_and_stamps_are_never_written_through_a_planted_link(tmp_path):
    from punchstrip_draft.cache import jsave, write_text_new
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"precious")
    d = tmp_path / "cache" / "_url" / "abc"
    d.mkdir(parents=True)
    _symlink(d / "yt-dlp_log.txt", victim)
    write_text_new(d / "yt-dlp_log.txt", "log")
    jsave(d / "x.json", {"a": 1})
    assert _intact(victim) and (d / "yt-dlp_log.txt").read_text(encoding="utf-8") == "log"
    assert not list(d.glob("*.tmp"))


def test_write_text_new_and_jsave_leave_no_temporary_file(tmp_path):
    from punchstrip_draft.cache import jload, jsave, write_text_new
    write_text_new(tmp_path / "a" / "log.txt", "x\ny")
    jsave(tmp_path / "a" / "r.json", {"k": [1, 2]})
    assert (tmp_path / "a" / "log.txt").read_bytes() == b"x\ny" and jload(tmp_path / "a" / "r.json") == {"k": [1, 2]}
    assert sorted(p.name for p in (tmp_path / "a").iterdir()) == ["log.txt", "r.json"]
    junction_target = tmp_path / "elsewhere"
    junction_target.mkdir()
    if WIN:
        _junction(tmp_path / "a" / "stamp.ok", junction_target)
        with pytest.raises(OSError):                       # a junction in the way: an error, never a write into it
            write_text_new(tmp_path / "a" / "stamp.ok", "ok")
        assert not any(junction_target.iterdir())


def test_drop_stems_does_not_follow_a_junction_in_the_cache(tmp_path):
    victim_dir = tmp_path / "music"
    victim_dir.mkdir()
    for n in ("vocals.wav", "song.wav"):
        (victim_dir / n).write_bytes(b"precious")
    c = SongCache(tmp_path / "cache", "0123456789abcdef")
    _junction(c.dir / "separate-aaaaaaaaaa", victim_dir)
    real = c.dir / "separate-bbbbbbbbbb"
    real.mkdir()
    (real / "vocals.wav").write_bytes(b"x" * 10)
    (real / "mine.wav").write_bytes(b"precious")
    assert c.drop_stems() == 10
    assert _intact(victim_dir / "vocals.wav", victim_dir / "song.wav", real / "mine.wav")
    assert not (real / "vocals.wav").exists()
