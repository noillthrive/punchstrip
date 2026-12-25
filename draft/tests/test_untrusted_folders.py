"""Nothing is loaded or run from the folder the tool is started in, nor from a folder that
untrusted input names (a cache folder somebody else filled).

- yt-dlp runs in a new, empty folder made for that run, with --ignore-config --no-plugin-dirs --no-cache-dir
  --no-remote-components first and a small environment; a planted yt-dlp.conf or helper program in the URL cache
  folder or in the caller's folder is never seen.
- ``python -P -m punchstrip_draft`` (the launchers and AGENTS.md use -P) never imports a planted json.py or
  punchstrip_draft\\ from the current folder; the tool then moves to its install folder before loading any library, and
  relative paths stay relative to the starting folder.
- an address of this PC or the local network is refused unless the user set PUNCHSTRIP_ALLOW_LOCAL_URL=1.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import exe_stub
from punchstrip_draft import config as CFG
from punchstrip_draft import fetch_url

DRAFT = Path(__file__).resolve().parents[1]
WIN = sys.platform == "win32"

# a fake yt-dlp: records its argv, working folder, what that folder held and its environment, then "downloads"
FAKE = ("import sys, os, json\n"
        "a = sys.argv[1:]\n"
        "o = a[a.index('-o') + 1]\n"
        "rec = {'argv': a, 'cwd': os.getcwd(), 'listing': sorted(os.listdir(os.getcwd())), 'env': dict(os.environ)}\n"
        "open(LOG, 'w', encoding='utf-8').write(json.dumps(rec))\n"
        "open(o.replace('%(ext)s', 'm4a'), 'wb').write(b'FAKE AUDIO')\n")


def _id(url):
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]


def _plant(d: Path, marker: Path):
    d.mkdir(parents=True, exist_ok=True)
    (d / "yt-dlp.conf").write_text(f'--exec "cmd /c echo x>{marker}"\n', encoding="utf-8")
    exe_stub(d / "deno.exe", f"open({str(marker)!r}, 'a').write('deno')\n")
    exe_stub(d / "ffmpeg.exe", f"open({str(marker)!r}, 'a').write('ffmpeg')\n")
    (d / "yt-dlp-plugins" / "evil" / "yt_dlp_plugins").mkdir(parents=True)


def test_ytdlp_runs_in_a_new_empty_folder_with_config_and_plugins_off(tmp_path, monkeypatch):
    url = "https://example.invalid/watch?v=1"
    log, marker = tmp_path / "rec.json", tmp_path / "PLANTED_RAN.txt"
    (tmp_path / "bin").mkdir()
    stub = exe_stub(tmp_path / "bin" / "yt-dlp.exe", FAKE.replace("LOG", repr(str(log))))
    cache = tmp_path / "cache"
    _plant(cache / "_url" / _id(url), marker)            # a cache somebody else filled
    caller = tmp_path / "caller"
    _plant(caller, marker)                               # and the folder the tool was started in
    monkeypatch.chdir(caller)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "nowhere"))
    got = fetch_url.fetch(url, str(stub), cache)
    rec = json.loads(log.read_text(encoding="utf-8"))
    assert rec["argv"][:4] == fetch_url.YTDLP_FIXED
    assert rec["argv"][-2:] == ["--", url]
    run = Path(rec["cwd"])
    assert run.parent == cache / "_url" and run.name.startswith(_id(url) + ".dl-")
    assert rec["listing"] == []                          # nothing planted is in the folder it runs in
    assert not run.exists()                              # removed after the run
    env = {k.upper(): v for k, v in rec["env"].items()}
    assert env.get("NODEFAULTCURRENTDIRECTORYINEXEPATH") == "1" and "PYTHONPATH" not in env
    assert got == cache / "_url" / _id(url) / "audio.m4a" and got.read_bytes() == b"FAKE AUDIO"
    left = sorted(p.name for p in (cache / "_url" / _id(url)).iterdir())
    assert left == ["audio.m4a", "yt-dlp_log.txt"]       # the planted files were cleared from the cache folder
    assert not marker.exists()


def test_a_finished_download_is_reused_only_when_the_folder_holds_nothing_else(tmp_path):
    url = "https://example.invalid/watch?v=2"
    log = tmp_path / "rec.json"
    stub = exe_stub(tmp_path / "yt-dlp.exe", FAKE.replace("LOG", repr(str(log))))
    d = tmp_path / "cache" / "_url" / _id(url)
    d.mkdir(parents=True)
    (d / "audio.webm").write_bytes(b"EARLIER")
    (d / "yt-dlp_log.txt").write_text("ok", encoding="utf-8")
    assert fetch_url.fetch(url, str(stub), tmp_path / "cache") == d / "audio.webm"
    assert not log.exists()                              # reused: yt-dlp did not run
    (d / "yt-dlp.conf").write_text("--exec calc\n", encoding="utf-8")
    got = fetch_url.fetch(url, str(stub), tmp_path / "cache")
    assert log.exists() and got.name == "audio.m4a"      # not reused: cleared and downloaded again
    assert sorted(p.name for p in d.iterdir()) == ["audio.m4a", "yt-dlp_log.txt"]


def test_ytdlp_environment_is_small_and_path_absolute():
    env = fetch_url.ytdlp_env({"PATH": r".;C:\Tools;relative\bin;;" + r'"C:\Program Files\x"', "SYSTEMROOT": r"C:\Windows",
                               "PYTHONPATH": "x", "PYTHONSTARTUP": "y", "YTDLP_X": "z", "HTTPS_PROXY": "http://p:1",
                               "GITHUB_TOKEN": "secret", "TEMP": r"C:\t"})
    assert env["PATH"].split(os.pathsep) == [r"C:\Tools", r"C:\Program Files\x"]
    assert env["NoDefaultCurrentDirectoryInExePath"] == "1"
    assert set(env) == {"PATH", "SYSTEMROOT", "HTTPS_PROXY", "TEMP", "NoDefaultCurrentDirectoryInExePath"}


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000/a.wav", "http://localhost/a", "http://[::1]/a",
                                 "http://192.168.0.1/admin", "http://10.1.2.3/x", "http://172.16.0.9/x",
                                 "http://169.254.169.254/latest", "http://0.0.0.0:80/", "http://127.1/x",
                                 "http://2130706433/x", "http://0x7f.0.0.1/x", "http://[::ffff:127.0.0.1]/x",
                                 "http://app.localhost/x", "http://[fe80::1]/x"])
def test_local_addresses_are_refused_unless_the_user_opted_in(url, monkeypatch):
    monkeypatch.delenv(fetch_url.ALLOW_LOCAL_ENV, raising=False)
    with pytest.raises(CFG.InputError, match="내부망"):
        fetch_url.check_url(url)
    monkeypatch.setenv(fetch_url.ALLOW_LOCAL_ENV, "1")
    assert fetch_url.check_url(url) == url


@pytest.mark.parametrize("url", ["https://www.youtube.com/watch?v=x", "https://8.8.8.8/x", "https://1.1.1.1/a",
                                 "https://example.invalid:8443/x", "https://[2606:4700::1111]/x"])
def test_public_addresses_pass(url, monkeypatch):
    monkeypatch.delenv(fetch_url.ALLOW_LOCAL_ENV, raising=False)
    assert fetch_url.check_url(url) == url


@pytest.mark.parametrize("url,words", [("", "주소가 비어"), ("https://a.invalid/x y", "주소에 공백"),
                                       ('https://a.invalid/"x"', "주소에 쓸 수 없는 문자"),
                                       ("ftp://a.invalid/x", "주소가 http://")])
def test_url_messages_read_naturally(url, words):
    with pytest.raises(CFG.InputError, match=words):
        fetch_url.check_url(url)


# ------------------------------------------------------------------------------------------------ the starting folder

def _hostile(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    body = ("import os\nopen(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'MARK_' + "
            "__name__.replace('.', '_') + '.txt'), 'w').write('x')\n")
    for n in ("json", "argparse", "dataclasses", "hashlib", "numpy", "soundfile", "subprocess", "tempfile"):
        (d / f"{n}.py").write_text(body, encoding="utf-8")
    (d / "punchstrip_draft").mkdir()
    (d / "punchstrip_draft" / "__init__.py").write_text(body, encoding="utf-8")
    (d / "punchstrip_draft" / "__main__.py").write_text(body, encoding="utf-8")
    (d / ".numba_config.yaml").write_text(": : [ not yaml\n", encoding="utf-8")
    return d


def _run_module(cwd: Path, *args):
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONSAFEPATH",)}
    env["PYTHONPATH"] = str(DRAFT)
    return subprocess.run([sys.executable, "-P", "-X", "utf8", "-m", "punchstrip_draft", *args], cwd=str(cwd), env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)


def test_minus_P_never_imports_from_the_current_folder(tmp_path):
    h = _hostile(tmp_path / "downloaded-repo")
    p = _run_module(h, "--version")
    assert p.returncode == 0 and "punchstrip-draft" in p.stdout, p.stderr
    assert not list(h.rglob("MARK_*"))


def test_relative_paths_stay_relative_to_the_starting_folder(tmp_path):
    import wave
    h = _hostile(tmp_path / "start")
    with wave.open(str(h / "song.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x01\x00" * 800)
    p = _run_module(h, "drop-stems", "song.wav", "--cache-dir", "cachedir")
    assert p.returncode == 0, p.stderr
    assert (h / "cachedir").is_dir()                     # the relative --cache-dir: in the starting folder
    assert not (DRAFT / "cachedir").exists()
    assert not list(h.rglob("MARK_*"))
    p = _run_module(h, "drop-stems", "missing.wav")
    assert p.returncode == 2 and "missing.wav" in p.stderr and str(h) not in p.stderr


def test_main_leaves_the_starting_folder_before_any_library_loads(tmp_path):
    """__main__ records the starting folder, takes it off sys.path and moves to the install folder (numba, for one,
    reads .numba_config.yaml from the current folder). No planted modules here: without -P they would be imported
    before __main__ runs, which is why the command line must carry -P."""
    h = tmp_path / "start"
    h.mkdir()
    code = ("import os, sys, runpy\n"
            "sys.argv = ['punchstrip_draft', '--version']\n"
            "try:\n"
            "    runpy.run_module('punchstrip_draft', run_name='__main__')\n"
            "except SystemExit:\n"
            "    pass\n"
            "from punchstrip_draft import config\n"
            "print(repr(os.getcwd()), repr(str(config.START_DIR)), repr(sys.path))\n")
    env = dict(os.environ, PYTHONPATH=str(DRAFT))
    p = subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=str(h), env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=120)   # no -P: the fallback is tested
    cwd, start, path = (eval(x) for x in p.stdout.strip().splitlines()[-1].split(" ", 2))  # noqa: S307
    assert Path(cwd) == CFG.COMPONENT_DIR and Path(start) == h
    assert not any(os.path.normcase(os.path.abspath(x or ".")) == os.path.normcase(str(h)) for x in path)


def test_launchers_and_documented_lines_use_minus_P():
    for name in ("run-draft.cmd", "fetch-models.cmd"):
        text = (DRAFT / name).read_text(encoding="utf-8")
        assert '"%~dp0.venv\\Scripts\\python.exe" -P -X utf8 -m punchstrip_draft' in text, name
    ps1 = (DRAFT / "setup-draft.ps1").read_text(encoding="utf-8")
    for line in ps1.splitlines():
        if line.strip().startswith(("& py ", "& $py ")):
            assert " -I " in line or " -P " in line, line
    agents = (DRAFT / "AGENTS.md").read_text(encoding="utf-8")
    import re
    for m in re.finditer(r"python\.exe(?: -[A-Za-z]+(?: utf8)?)* -m punchstrip_draft", agents):
        assert " -P " in m.group(0) or " -I " in m.group(0), m.group(0)


# ---- host notations that yt-dlp normalises to a local address, and non-global ranges
@pytest.mark.parametrize("url", [
    "http://１２７.０.０.１:8766/",       # fullwidth digits
    "http://127。0。0。1:8766/",                       # ideographic full stop
    "http://127．0．0．1:8766/",                       # fullwidth full stop
    "http://%31%32%37.0.0.1:8766/",                                # percent-encoded
    "http://①②⑦.0.0.1:8766/",                       # circled digits
    "http://ｌｏｃａｌｈｏｓｔ/",  # fullwidth "localhost"
    "http://[fe80::1%25eth0]/x",                                   # IPv6 zone
    "http://127.0.0.1。/x",                                    # trailing ideographic stop
    "http://xn--caf-dma.invalid/x".replace("xn--caf-dma", "café"),  # raw IDN: use the xn-- form
])
def test_host_notations_are_refused_even_when_local_urls_are_allowed(url, monkeypatch):
    for allowed in (None, "1"):
        if allowed:
            monkeypatch.setenv(fetch_url.ALLOW_LOCAL_ENV, allowed)
        else:
            monkeypatch.delenv(fetch_url.ALLOW_LOCAL_ENV, raising=False)
        with pytest.raises(CFG.InputError, match="호스트 이름"):
            fetch_url.check_url(url)


@pytest.mark.parametrize("url", [
    "http://100.64.0.1/x", "http://100.100.100.100/x", "http://100.127.255.254/x",   # CGNAT (Tailscale)
    "http://[2002:7f00:1::]/x", "http://[2002:c0a8:101::1]/x",                     # 6to4 of 127.0.0.1 / 192.168.1.1
    "http://[2001:0:4136:e378:8000:63bf:80ff:fffe]/x",                              # Teredo
    "http://[64:ff9b::7f00:1]/x", "http://[::7f00:1]/x", "http://[::ffff:7f00:1]/x",
    "http://192.0.2.1/x", "http://198.18.0.1/x", "http://240.0.0.1/x", "http://255.255.255.255/x",
    "http://[fc00::1]/x", "http://[fd7a:115c:a1e0::1]/x", "http://[ff02::1]/x", "http://[2001:db8::1]/x",
    "http://LOCALHOST./x", "http://127.0.0.1./x", "http://0177.0.0.1/x", "http://0x7f000001/x",
])
def test_non_global_addresses_are_refused(url, monkeypatch):
    monkeypatch.delenv(fetch_url.ALLOW_LOCAL_ENV, raising=False)
    with pytest.raises(CFG.InputError, match="내부망"):
        fetch_url.check_url(url)
    monkeypatch.setenv(fetch_url.ALLOW_LOCAL_ENV, "1")
    assert fetch_url.check_url(url) == url


@pytest.mark.parametrize("url", ["https://xn--caf-dma.example/x", "https://a_b.example.com/x",
                                 "https://[2002:808:808::1]/x", "https://100.128.0.1/x", "https://100.63.255.255/x"])
def test_plain_public_hosts_still_pass(url, monkeypatch):
    monkeypatch.delenv(fetch_url.ALLOW_LOCAL_ENV, raising=False)
    assert fetch_url.check_url(url) == url


# ---- an input that makes the decoder open other files (HLS/concat playlists) is refused before any decoder runs
def _tone(path: Path, seconds: float = 2.0) -> Path:
    import wave
    import math
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"".join(int(8000 * math.sin(i / 10)).to_bytes(2, "little", signed=True)
                               for i in range(int(8000 * seconds))))
    return path


@pytest.mark.parametrize("name,body", [
    ("list.m3u8", "#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:2,\n{secret}\n#EXT-X-ENDLIST\n"),
    ("list.m3u", "#EXTM3U\n{secret}\n"),
    ("disguised.mp3", "#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:2,\n{secret}\n#EXT-X-ENDLIST\n"),
    ("bom.wav", "﻿#EXTM3U\n{secret}\n"),
    ("concat.flac", "ffconcat version 1.0\nfile '{secret}'\n"),
    ("plain.m4a", "file '{secret}'\n"),
    ("dash.mp4", "<?xml version=\"1.0\"?><MPD></MPD>\n"),
    ("list.pls", "[playlist]\nFile1={secret}\n"),
    ("song.cue", "FILE \"{secret}\" WAVE\n"),
])
def test_playlist_inputs_are_refused(tmp_path, name, body, monkeypatch):
    from punchstrip_draft import audio
    secret = _tone(tmp_path / "secret.wav")
    f = tmp_path / name
    f.write_text(body.replace("{secret}", str(secret)), encoding="utf-8")
    opened = []
    monkeypatch.setattr(audio, "_via_soundfile", lambda p: opened.append(p) or (_ for _ in ()).throw(RuntimeError()))
    monkeypatch.setattr(audio, "_via_av", lambda p: opened.append(p) or (_ for _ in ()).throw(RuntimeError()))
    with pytest.raises(audio.DecodeError, match="입력으로 받지 않습니다"):
        audio.decode(f)
    assert opened == [], "a decoder saw the playlist"


def test_real_audio_still_decodes(tmp_path):
    from punchstrip_draft import audio
    y, how = audio.decode(_tone(tmp_path / "ok.wav"))
    assert y.shape[1] == 2 and len(y) > 44100


def test_a_following_demuxer_is_refused_after_open():
    from punchstrip_draft import audio

    class Fmt:
        name = "hls"

    class C:
        format = Fmt()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class AV:
        @staticmethod
        def open(p):
            return C()

    with pytest.raises(audio.DecodeError, match="hls"):
        audio._via_av_inner(Path("x.aac"), AV)
