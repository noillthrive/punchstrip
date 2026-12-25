"""Defaults that must work on another PC (no project file, any install path) and the shared project file (0.4.2)."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mabiear import io, server
from mabiear.io import EarError

ANALYSIS = Path(__file__).resolve().parents[1]


def write_project(folder: Path, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / io.PROJECT_FILE
    f.write_text(text, encoding="utf-8")
    return f


def test_default_out_dir_standalone(tmp_path):
    install = tmp_path / "mabi-mcp"
    assert io.default_out_dir("", None, install) == install / "output" / "analysis"


def test_default_out_dir_env_wins(tmp_path):
    proj = io.Project(tmp_path / "p", None, tmp_path / "pa", [], [])
    assert io.default_out_dir(str(tmp_path / "o u t"), proj, tmp_path) == tmp_path / "o u t" / "analysis"
    assert io.default_out_dir("", proj, tmp_path) == tmp_path / "pa"


def test_relative_out_env_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="MABIBRIDGE_OUT"):
        io.default_out_dir("relative\\out", None, tmp_path)


def test_relative_out_env_stops_the_server(tmp_path):
    env = dict(os.environ, MABIBRIDGE_OUT="relative-out", MABIBRIDGE_PROJECT="none")
    env.pop("PYTHONPATH", None)
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(ANALYSIS / "run_ear.py"), "--log",
                        str(tmp_path / "ear.log")], capture_output=True, env=env, timeout=120, stdin=subprocess.DEVNULL)
    assert r.returncode != 0
    assert b"MABIBRIDGE_OUT must be an absolute path" in r.stderr
    assert r.stdout == b""  # stdout stays clean (MCP channel)


def test_project_file_parsing(tmp_path):
    other = tmp_path.parent / (tmp_path.name + "-abs")
    f = write_project(tmp_path, "\ufeff# comment\nprotect = app ; songs\n\nprotect.2 =   refs\\a b  \n"
                                f"! also a comment\nprotect.4 = {other}\nrender.dir = out/render\n"
                                f"analysis.dir = {other / 'ana'}\ncolour = red\nnot a pair\n")
    p = io.load_project(f)
    assert p.protect == [tmp_path / "app", tmp_path / "songs", tmp_path / "refs" / "a b", other]
    assert p.render_dir == tmp_path / "out" / "render"
    assert p.analysis_dir == other / "ana"
    assert len(p.warnings) == 2


def test_project_lookup_order(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    code = a / "x" / "y"
    code.mkdir(parents=True)
    b.mkdir()
    code_outer = io.locate_project(None, code)  # a file further up, e.g. when the tree sits inside a project
    write_project(b, "protect = q\n")              # another folder (where a client may start the server): never read
    assert io.locate_project(None, code) == code_outer
    write_project(a, "protect = p\n")
    assert io.locate_project(None, code) == a / io.PROJECT_FILE
    assert io.locate_project("none", code) is None
    assert io.locate_project(str(tmp_path / "f.properties"), code) == tmp_path / "f.properties"


def test_lookup_does_not_depend_on_the_working_directory(tmp_path):
    """A file above the install (package) folder is found from any working directory (no real project file needed)."""
    install = tmp_path / "proj" / "tools" / "mabi-mcp" / "analysis" / "mabiear"
    install.mkdir(parents=True)
    f = write_project(tmp_path / "proj", "protect = keep\n")
    elsewhere = tmp_path / "other" / "cwd"
    elsewhere.mkdir(parents=True)
    write_project(tmp_path / "other", "protect = wrong\n")  # a file above the cwd must not win
    assert io.locate_project(None, install) == f


def test_project_file_in_the_working_directory_is_never_read(tmp_path, monkeypatch):
    """0.8.0: a mabibridge-project.properties in the folder the server is started in (an MCP client chooses it) is not
    read, so it can move no output folder."""
    hostile = tmp_path / "downloaded-repo"
    hostile.mkdir()
    write_project(hostile, "analysis.dir = elsewhere\nprotect = C:\\\n")
    monkeypatch.chdir(hostile)
    monkeypatch.delenv(io.PROJECT_ENV, raising=False)
    f = io.find_project()
    assert f is None or not str(f.file).startswith(str(hostile))


def test_protected_roots_come_from_project_only(monkeypatch, tmp_path):
    monkeypatch.setattr(io.CONFIG, "project", None)
    monkeypatch.setattr(io.CONFIG, "extra_protect", [tmp_path / "x"])
    assert io.protected_roots() == [tmp_path / "x"]


def test_protected_check_follows_junctions(monkeypatch, tmp_path):
    guarded = tmp_path / "guarded"
    guarded.mkdir()
    link = tmp_path / "link"
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(guarded)], capture_output=True)
    if r.returncode != 0 or not link.exists():
        pytest.skip("cannot create a junction here")
    monkeypatch.setattr(io.CONFIG, "project", io.Project(tmp_path / "p", None, None, [guarded], []))
    monkeypatch.setattr(io.CONFIG, "extra_protect", [])
    assert io.is_within(link / "sub" / "out", guarded)
    with pytest.raises(EarError) as e:
        io.check_out_dir(str(link / "sub"), [])
    assert e.value.code == "PROTECTED_PATH"


def test_publish_without_overwrite_never_replaces(monkeypatch, tmp_path):
    target = tmp_path / "t.json"
    tmp = io.temp_name(target)
    tmp.write_text("new", encoding="utf-8")
    target.write_text("someone else's", encoding="utf-8")  # appeared in between

    def no_link(a, b):
        raise OSError("hard links not supported here")

    monkeypatch.setattr(os, "link", no_link)
    with pytest.raises(EarError) as e:
        io.publish(tmp, target, overwrite=False)
    assert e.value.code == "EXISTS"
    assert target.read_text(encoding="utf-8") == "someone else's"
    target.unlink()
    io.publish(tmp, target, overwrite=False)  # exclusive create + copy
    assert target.read_text(encoding="utf-8") == "new"


def test_temp_names_are_unique(tmp_path):
    t = tmp_path / "x.wav"
    assert io.temp_name(t) != io.temp_name(t)


def test_protected_default_out_dir_only_warns(monkeypatch, tmp_path, caplog):
    guarded = tmp_path / "guarded"
    monkeypatch.setattr(io.CONFIG, "project", io.Project(tmp_path / "p", None, guarded / "ana", [guarded], []))
    monkeypatch.setattr(io.CONFIG, "out_dir", guarded / "ana")
    monkeypatch.setattr(io.CONFIG, "out_dir_error", None)
    args = argparse.Namespace(out_dir=None, protect=[], log=None)
    server.configure(args)  # no SystemExit (same as the bridge)
    assert any("inside the protected folder" in r.getMessage() for r in caplog.records)


def test_log_inside_protected_folder_is_refused(tmp_path):
    guarded = tmp_path / "guarded"
    guarded.mkdir()
    env = dict(os.environ, MABIBRIDGE_PROJECT=str(write_project(tmp_path / "proj", f"protect = {guarded}\n")))
    env.pop("PYTHONPATH", None)
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(ANALYSIS / "run_ear.py"), "--out-dir",
                        str(tmp_path / "out"), "--log", str(guarded / "ear.log")], capture_output=True, env=env,
                       timeout=120, stdin=subprocess.DEVNULL)
    assert r.returncode != 0 and b"--log is inside a protected folder" in r.stderr
    assert not (guarded / "ear.log").exists()


def test_no_private_layout_names_in_code():
    for f in (ANALYSIS / "mabiear").glob("*.py"):
        src = f.read_text(encoding="utf-8")
        for word in ("F:\\", "F:/"):
            assert word not in src, (f.name, word)


def test_run_ear_help_isolated():
    """run_ear.py works in isolated mode (-I: no PYTHONPATH, no cwd on sys.path) and prints the argparse help."""
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(ANALYSIS / "run_ear.py"), "--help"],
                       capture_output=True, cwd=str(Path(sys.executable).parent), env=env, timeout=120)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    assert b"--out-dir" in r.stdout


# ---- relative MABIBRIDGE_PROJECT refused, unused 0.7 project file named and writes held

NAMES = ["한글 폴더", "a \u2013 b", "caf\u00e9", "emoji \U0001F3B5", "with space"]


@pytest.mark.parametrize("value", ["..\\" + io.PROJECT_FILE, "proj\\" + io.PROJECT_FILE, io.PROJECT_FILE,
                                   "\no-drive\\" + io.PROJECT_FILE])
def test_relative_project_env_is_refused(value, tmp_path):
    problem = io.project_env_problem(value)
    assert problem and problem.startswith(io.PROJECT_ENV + " must be a full path")
    with pytest.raises(ValueError, match="must be a full path"):
        io.locate_project(value, tmp_path)


def test_absolute_or_none_project_env_is_fine(tmp_path):
    assert io.project_env_problem(None) is None
    assert io.project_env_problem("none") is None
    assert io.project_env_problem('"NONE"') is None
    assert io.project_env_problem(str(tmp_path / io.PROJECT_FILE)) is None


def test_relative_project_env_stops_the_server(monkeypatch, tmp_path):
    monkeypatch.setattr(io.CONFIG, "out_dir_error", io.project_env_problem("rel.properties"))
    with pytest.raises(SystemExit, match="must be a full path"):
        server.configure(argparse.Namespace(out_dir=None, protect=[], log=None))


def _first_above(d: Path):
    for x in [d, *d.parents]:
        if (x / io.PROJECT_FILE).is_file():
            return x / io.PROJECT_FILE
    return None


@pytest.mark.parametrize("name", NAMES)
def test_legacy_project_file_near_the_starting_folder_is_named(name, tmp_path):
    code = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    if io.locate_project(None, code) is not None:
        pytest.skip("a project file above the stand-in code folder")
    start = tmp_path / name / "song"
    start.mkdir(parents=True)
    assert io.legacy_candidate(None, code, start) == _first_above(start)
    above = write_project(start.parent, "protect = x\n")
    assert io.legacy_candidate(None, code, start) == above
    here = write_project(start, "analysis.dir = y\n")
    assert io.legacy_candidate(None, code, start) == here
    assert io.legacy_candidate(str(here), code, start) is None
    assert io.legacy_candidate("none", code, start) is None
    assert io.legacy_candidate(None, code, None) is None
    line = io.legacy_log_line(here)
    assert f"{io.PROJECT_ENV}={here}" in line and f"{io.PROJECT_ENV}=none" in line


def test_legacy_project_file_holds_writes(monkeypatch, tmp_path):
    f = tmp_path / io.PROJECT_FILE
    monkeypatch.setattr(io.CONFIG, "project", None)
    monkeypatch.setattr(io.CONFIG, "extra_protect", [])
    monkeypatch.setattr(io.CONFIG, "unused_project", f)
    with pytest.raises(EarError) as e:
        io.check_out_dir(str(tmp_path / "out"), [])
    assert e.value.code == "PROJECT_FILE_NOT_USED"
    assert str(f) in e.value.message and "none" in e.value.message and "\n" not in e.value.message
    monkeypatch.setattr(io.CONFIG, "unused_project", None)
    assert io.check_out_dir(str(tmp_path / "out"), []) == tmp_path / "out"


def test_configure_names_the_legacy_file(monkeypatch, tmp_path, caplog):
    code_has_file = io.locate_project(None, io.CODE_DIR) is not None
    start = tmp_path / "a \u2013 b"
    start.mkdir()
    write_project(start, "protect = C:\\n")
    monkeypatch.delenv(io.PROJECT_ENV, raising=False)
    monkeypatch.setattr(io, "START_DIR", start)
    monkeypatch.setattr(io.CONFIG, "out_dir_error", None)
    monkeypatch.setattr(io.CONFIG, "unused_project", None)
    server.configure(argparse.Namespace(out_dir=None, protect=[], log=None))
    if code_has_file:          # a developer's file above the checkout: 0.7 would have used that one too
        assert io.CONFIG.unused_project is None
    else:
        assert io.CONFIG.unused_project == start / io.PROJECT_FILE
        assert any("project file NOT used" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("argv", [["--protect", "rel"], ["--protect", ".\\rel"], ["--protect", "\\no-drive"],
                                  ["--protect", "C:rel"], ["--log", "ear.log"], ["--log", "logs\\ear.log"]])
def test_relative_path_options_stop_the_server(argv):
    """Like the bridge's options, a relative --protect or --log would depend on the starting folder."""
    with pytest.raises(SystemExit) as e:
        server.main(argv)
    msg = str(e.value)
    assert msg.startswith(f"[run-ear] ERROR: {argv[0]} must be a full path") and msg.endswith("got: " + argv[1])
    assert "\n" not in msg


# ---------------------------------------------------------------- one rule with the bridge

def _free_drives():
    import string
    return [letter + ":" for letter in reversed(string.ascii_uppercase[3:]) if not os.path.exists(letter + ":\\")]


SUBST = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "subst.exe"


@pytest.mark.skipif(os.name != "nt" or not SUBST.is_file(), reason="Windows subst drives only")
def test_install_folder_is_taken_as_started_not_resolved(tmp_path):
    """"Above the install folder" means above the path the launcher started the server from: a subst drive is not
    followed to its target (the bridge's rule: the jar folder as given). Real process, real run_ear.py."""
    import shutil
    real = tmp_path / "real"
    above = write_project(real, "protect = C:\\nowhere-l1\n")
    inst = real / "inst" / "analysis"
    shutil.copytree(ANALYSIS / "mabiear", inst / "mabiear", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ANALYSIS / "run_ear.py", inst / "run_ear.py")
    start = tmp_path / "start"
    planted = write_project(start, "protect = C:\\nowhere-l1-start\n")
    env = {k: v for k, v in os.environ.items() if k.upper() not in (io.PROJECT_ENV, "PYTHONPATH")}
    env["PUNCHSTRIP_START_DIR"] = str(start)
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    def start_log(run_ear: Path) -> str:
        r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(run_ear), "--log", str(tmp_path / "ear.log")],
                           stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=120)
        return r.stderr.decode("utf-8", "replace")

    # the real path: the file above the install is used, no notice
    err = start_log(inst / "run_ear.py")
    assert f"project file: {above} (found above the install folder)" in err, err
    assert "NOTICE" not in err
    # a letter can look free and still be refused (taken by a device or by another session): try the next one
    drive = next((d for d in _free_drives()
                  if subprocess.run([str(SUBST), d, str(real / "inst")], capture_output=True).returncode == 0), None)
    if drive is None:
        pytest.skip("no free drive letter")
    try:
        err = start_log(Path(drive + "\\") / "analysis" / "run_ear.py")
    finally:
        subprocess.run([str(SUBST), drive, "/D"], capture_output=True)
    assert not os.path.exists(drive + "\\")
    # through the subst drive nothing lies above the install: no project file, and the one in the starting folder
    # is named (the bridge does the same, ProjectNoticeTest.substInstallIsTakenAsStarted)
    assert "project file: none" in err, err
    assert f"NOTICE: project file NOT used: {planted}" in err, err
