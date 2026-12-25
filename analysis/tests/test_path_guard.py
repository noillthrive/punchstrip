"""Protected folders by file identity and network roots refused (same rule as the bridge's PathGuard).

Every writing tool, every spelling of a protected temp folder: direct, UNC loopback (\\\\localhost\\C$\\..., \\\\127.0.0.1,
\\\\<computer name>) with and without the opt-in, a junction, a subst drive, the 8.3 short name, case, '..' and a
trailing dot. Mechanisms this machine does not offer are replaced by what it does offer; nothing is skipped.
"""
from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest

import synth
from mabiear import io, server
from mabiear.io import EarError

WINDOWS = os.name == "nt"


def unc(host: str, local: Path) -> str:
    s = str(local.resolve())
    return "\\\\" + host + "\\" + s[0] + "$" + s[2:]


def admin_share(local: Path) -> bool:
    return WINDOWS and os.path.isdir(unc("localhost", local))


def hosts() -> list[str]:
    return ["localhost", "127.0.0.1", os.environ.get("COMPUTERNAME", "localhost")]


def listing(d: Path) -> list[str]:
    return sorted(str(p.relative_to(d)) for p in d.rglob("*"))


# writing tools: name -> function(base folder spelled as a string, input wav) -> call
WRITERS = {
    "audio_info": lambda base, wav: server.tool_audio_info(str(wav), save=True, out_dir=base + "\\info"),
    "phone_version": lambda base, wav: server.tool_phone_version(str(wav), out=base + "\\p.wav"),
    "excerpt_ab": lambda base, wav: server.tool_excerpt_ab(str(wav), str(wav), [1, 1], grid={"bpm": 240, "measure1_sec": 0.0},
                                                           join="only", out_dir=base + "\\joined"),
    "stem_drum_hits": lambda base, wav: server.tool_stem_drum_hits(str(wav), 120, 0.0, out_json=base + "\\d.json"),
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    prot = tmp_path / "prot dir"
    prot.mkdir()
    (prot / "keep.txt").write_text("x", encoding="utf-8")
    free = tmp_path / "free"
    free.mkdir()
    src = tmp_path / "in"
    wav = synth.write_wav(src / "tone.wav", (0.3 * np.sin(np.arange(22050) / 5)).astype(np.float32))
    monkeypatch.setattr(io.CONFIG, "project", None)
    monkeypatch.setattr(io.CONFIG, "extra_protect", [prot])
    monkeypatch.setattr(io.CONFIG, "allow_network", False)
    cleanup = []
    yield {"tmp": tmp_path, "prot": prot, "free": free, "wav": wav, "cleanup": cleanup}
    for f in reversed(cleanup):
        f()


def refused(writer: str, e: dict, base: str, code: str | None) -> None:
    before = listing(e["prot"])
    with pytest.raises(EarError) as x:
        WRITERS[writer](base, e["wav"])
    if code is not None:
        assert x.value.code == code, (writer, base, x.value.code, x.value.message)
    assert listing(e["prot"]) == before, f"{writer} wrote into the protected folder through {base}"


def junction(link: Path, target: Path, cleanup) -> Path | None:
    if not WINDOWS:
        return None
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
    if r.returncode == 0 and link.is_dir():
        cleanup.append(lambda: subprocess.run(["cmd", "/c", "rmdir", str(link)], capture_output=True))
        return link
    return None


def subst(folder: Path, cleanup) -> str | None:
    if not WINDOWS:
        return None
    for c in "ZYXWVUTSRQPONM":
        d = c + ":"
        if os.path.exists(d + "\\"):
            continue
        r = subprocess.run(["subst", d, str(folder)], capture_output=True)
        if r.returncode == 0 and os.path.isdir(d + "\\"):
            cleanup.append(lambda: subprocess.run(["subst", d, "/D"], capture_output=True))
            return d
        return None
    return None


def short_name(folder: Path) -> str | None:
    if not WINDOWS:
        return None
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(str(folder), buf, 1024)
    s = buf.value if 0 < n < 1024 else ""
    return s if s and s.lower() != str(folder).lower() and os.path.isdir(s) else None


@pytest.mark.parametrize("writer", sorted(WRITERS))
def test_direct_and_lexical_aliases(writer, env):
    p = env["prot"]
    refused(writer, env, str(p), "PROTECTED_PATH")
    refused(writer, env, str(p).upper(), "PROTECTED_PATH")
    refused(writer, env, str(env["free"] / ".." / "prot dir"), "PROTECTED_PATH")
    if WINDOWS:
        refused(writer, env, str(p) + ".", "PROTECTED_PATH")


@pytest.mark.parametrize("writer", sorted(WRITERS))
def test_folder_aliases(writer, env):
    made = 0
    j = junction(env["tmp"] / "jn", env["prot"], env["cleanup"])
    if j is not None:
        refused(writer, env, str(j), "PROTECTED_PATH")
        refused(writer, env, str(j / "deeper"), "PROTECTED_PATH")
        made += 1
    d = subst(env["tmp"], env["cleanup"])
    if d is not None:
        refused(writer, env, d + "\\prot dir", "PROTECTED_PATH")
        made += 1
    s = short_name(env["prot"])
    if s is not None:
        refused(writer, env, s, "PROTECTED_PATH")
    print(f"[guard] {writer}: junction={j is not None} subst={d} short={s is not None} "
          f"admin_share={admin_share(env['prot'])}")
    if WINDOWS:
        assert made > 0, "no folder alias could be made here (junction, subst)"


@pytest.mark.parametrize("writer", sorted(WRITERS))
def test_unc_refused_by_default(writer, env):
    if not WINDOWS:
        return
    for h in hosts():
        refused(writer, env, unc(h, env["prot"]), io.NETWORK_PATH)
        refused(writer, env, unc(h, env["free"]), io.NETWORK_PATH)


@pytest.mark.parametrize("writer", sorted(WRITERS))
def test_unc_with_opt_in_still_protected(writer, env, monkeypatch):
    if not WINDOWS:
        return
    monkeypatch.setattr(io.CONFIG, "allow_network", True)
    share = admin_share(env["prot"])
    for h in hosts():
        # with the admin share the identity check names the folder; without it nothing can be written there at all
        refused(writer, env, unc(h, env["prot"]), "PROTECTED_PATH" if share else None)
        refused(writer, env, unc(h, env["prot"]).upper(), "PROTECTED_PATH" if share else None)


def _passes_guard(writer, base, wav):
    try:
        WRITERS[writer](base, wav)
    except EarError as x:
        assert x.code not in ("PROTECTED_PATH", io.NETWORK_PATH, "BAD_ARGUMENT"), (writer, base, x.message)


@pytest.mark.parametrize("writer", sorted(WRITERS))
def test_free_folders_still_work(writer, env, monkeypatch):
    ok = env["tmp"] / "자유 폴더 a"
    _passes_guard(writer, str(ok), env["wav"])
    if writer != "stem_drum_hits":
        assert any(ok.rglob("*.*")), "nothing written to an ordinary folder with spaces and Hangul"
    if WINDOWS:
        monkeypatch.setattr(io.CONFIG, "allow_network", True)
        u = env["tmp"] / "unc ok"
        u.mkdir()
        if admin_share(u):
            _passes_guard(writer, unc("localhost", u), env["wav"])
            if writer != "stem_drum_hits":
                assert any(u.rglob("*.*")), "UNC write (opt-in) did not land in the local folder"


def test_relative_paths_still_refused(env):
    # mabi-ear has always wanted absolute paths; that stays
    with pytest.raises(EarError) as x:
        io.check_out_dir("rel\\out", [])
    assert x.value.code == "BAD_ARGUMENT"


def test_read_paths_refuse_network_roots(env):
    if not WINDOWS:
        return
    for h in hosts() + ["attacker.invalid"]:
        with pytest.raises(EarError) as x:
            io.input_file(unc(h, env["wav"]), "wav")
        assert x.value.code == io.NETWORK_PATH
        with pytest.raises(EarError) as x:
            server.tool_audio_info(unc(h, env["wav"]))
        assert x.value.code == io.NETWORK_PATH
    for bad in ("\\\\?\\" + str(env["wav"]), "\\\\.\\" + str(env["wav"])):
        with pytest.raises(EarError) as x:
            io.input_file(bad, "wav")
        assert x.value.code in (io.NETWORK_PATH, "BAD_ARGUMENT")


def test_device_names_refused(env):
    if not WINDOWS:
        return
    for name in ("NUL", "nul.json", "COM1.wav", "con .txt"):
        with pytest.raises(EarError) as x:
            io.check_out_dir(str(env["tmp"] / name), [])
        assert x.value.code == "BAD_ARGUMENT"


def test_paths_read_from_files_never_reach_smb(env, monkeypatch):
    if not WINDOWS:
        return
    touched = []
    real_realpath, real_isfile = os.path.realpath, Path.is_file

    def spy_realpath(p, *a, **k):
        if str(p).startswith("\\\\"):
            touched.append(str(p))
        return real_realpath(p, *a, **k)

    monkeypatch.setattr(os.path, "realpath", spy_realpath)
    assert io._norm("\\\\attacker.invalid\\share\\x.wav") == "\\\\attacker.invalid\\share\\x.wav"
    assert touched == []
    # balance: a part file path inside the render meta
    meta = synth.meta_for(120, 2, files=[{"path": "\\\\attacker.invalid\\share\\t1.wav", "tracks": [1]}], split="track")
    mp = synth.write_json(env["tmp"] / "in" / "r.json", meta)
    from mabiear.balance import resolve_files

    def spy_isfile(self):
        if str(self).startswith("\\\\"):
            touched.append(str(self))
        return real_isfile(self)

    monkeypatch.setattr(Path, "is_file", spy_isfile)
    with pytest.raises(EarError) as x:
        resolve_files(io.load_meta(mp), mp)
    assert x.value.code == io.NETWORK_PATH
    assert touched == []


def test_opt_in_sources(monkeypatch, tmp_path):
    assert io.env_allows_network({io.NETWORK_ENV: "1"})
    assert io.env_allows_network({io.NETWORK_ENV: " Yes "})
    assert not io.env_allows_network({io.NETWORK_ENV: "0"})
    assert not io.env_allows_network({})
    monkeypatch.setattr(io.CONFIG, "allow_network", False)
    monkeypatch.setattr(io.CONFIG, "project", None)
    monkeypatch.setattr(io.CONFIG, "extra_protect", [])
    monkeypatch.setattr(io.CONFIG, "out_dir", tmp_path / "o")
    args = server.parse_args(["--allow-network-paths"])
    server.configure(args)
    assert io.CONFIG.allow_network is True
    args = argparse.Namespace(out_dir=None, protect=[], log=None)  # older callers without the flag
    monkeypatch.setattr(io.CONFIG, "allow_network", False)
    server.configure(args)
    assert io.CONFIG.allow_network is False


def _aliases(folder: Path, env) -> list[str]:
    """Every spelling of a folder, and of folders below it, that this machine offers."""
    out = [str(folder), str(folder).upper(), str(folder / "sub" / "deeper"), str(env["free"] / ".." / folder.name)]
    if WINDOWS:
        out += [str(folder) + ".", str(folder).replace("\\", "/")]
    j = junction(env["tmp"] / f"to {folder.name}", folder, env["cleanup"])
    d = subst(env["tmp"], env["cleanup"])
    s = short_name(folder)
    out += [x for x in (j and str(j), j and str(j / "below"), d and d + "\\" + folder.name, s) if x]
    assert not WINDOWS or len(out) > 6, "no folder alias could be made here"
    return out


def _refusal(fn) -> EarError:
    with pytest.raises(EarError) as x:
        fn()
    return x.value


def test_what_was_refused_is_still_refused(env):
    """The wording of the refusal beside an input changed; what is refused, and the code, did not. Written before that change."""
    src, wav = env["wav"].parent, env["wav"]
    other = synth.write_wav(env["tmp"] / "in 2" / "b.wav", np.zeros(10, np.float32))
    for folder, inputs in ((src, [wav]), (src, [other, wav]), (env["prot"], []), (env["prot"], [wav])):
        for spelled in _aliases(folder, env):
            for call in (lambda: io.check_write_dir(Path(spelled), "out_dir", inputs), lambda: io.check_out_dir(spelled, inputs),
                         lambda: io.check_out_dir(spelled, iter(inputs)), lambda: io.plan_output(spelled, "x", ".json", True, inputs)):
                e = _refusal(call)
                assert e.code == "PROTECTED_PATH", (spelled, e.code, e.message)
                assert set(e.details) >= ({"out_dir", "protected"} if folder == env["prot"] else {"out_dir", "input"}), (spelled, e.details)
    for writer in ("audio_info", "stem_drum_hits"):
        for spelled in (str(src), str(src / "sub")):
            refused(writer, env, spelled, "PROTECTED_PATH")
    assert listing(src) == ["tone.wav"]
    for fine in (env["tmp"], env["free"], env["tmp"] / "in_out", env["tmp"] / "in 2"):  # and nothing more than before
        assert io.check_write_dir(fine, "out_dir", [wav]) == fine


@pytest.mark.parametrize("writer", ["audio_info", "stem_drum_hits"])
def test_the_refusal_beside_an_input_says_what_works(writer, env):
    e = _refusal(lambda: WRITERS[writer](str(env["wav"].parent), env["wav"]))
    use = env["tmp"] / "in_out"
    assert e.code == "PROTECTED_PATH" and "입력 파일이 있는 폴더" in e.message and str(use) in e.message and e.details["use"] == str(use)
    assert "보호 폴더" not in e.message and not use.exists()
    _passes_guard(writer, str(use), env["wav"])  # and it does work
    protected = _refusal(lambda: WRITERS[writer](str(env["prot"]), env["wav"]))
    assert "보호 폴더" in protected.message and "use" not in protected.details


def test_the_folder_it_names_would_pass(env, monkeypatch):
    """Inputs in one folder and in a folder below it: a folder beside the lower one is refused as well. Beside a protected
    folder's own content, or an input at the root of a drive, there is none to name."""
    low = synth.write_wav(env["wav"].parent / "stems" / "b.wav", np.zeros(10, np.float32))
    for inputs in ([low, env["wav"]], [env["wav"], low]):
        for d in (low.parent, env["wav"].parent):
            e = _refusal(lambda: io.check_write_dir(d, "out_dir", inputs))
            assert e.details["use"] == str(env["tmp"] / "in_out")
            io.check_write_dir(Path(e.details["use"]), "out_dir", inputs)
    e = _refusal(lambda: io.check_write_dir(low.parent, "out_dir", [low]))
    assert e.details["use"] == str(env["wav"].parent / "stems_out")
    top = Path(env["tmp"].anchor)
    for inputs, protect in (([top / "x.wav"], []), ([env["wav"]], [env["tmp"] / "in_out"])):
        monkeypatch.setattr(io.CONFIG, "extra_protect", protect)
        e = _refusal(lambda: io.check_write_dir(inputs[0].parent, "out_dir", inputs))
        assert e.code == "PROTECTED_PATH" and "use" not in e.details and "입력 파일이 없는 다른 폴더" in e.message, e.message


def test_protected_folder_that_does_not_exist_yet(env, monkeypatch):
    later = env["tmp"] / "later"
    monkeypatch.setattr(io.CONFIG, "extra_protect", [later])
    with pytest.raises(EarError) as x:
        io.check_out_dir(str(later / "a"), [])
    assert x.value.code == "PROTECTED_PATH"
