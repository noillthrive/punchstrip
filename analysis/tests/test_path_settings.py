"""Every path-valued setting goes through one normalisation (io.path_setting), and the value that is
checked is the value that takes effect. Before, `--protect " C:\\dir"` (leading space) passed the start-up check (which
trimmed the value) and then protected nothing (the stored value was not trimmed). The bridge has the same rule
(mabibridge.engine.PathSetting, PathSettingTest)."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import synth
from mabiear import io, server

RUN_EAR = Path(__file__).resolve().parents[1] / "run_ear.py"
WIN = os.name == "nt"


def spellings(d: Path) -> list[str]:
    """Spellings of one folder that Windows opens as that folder."""
    s = str(d)
    l = [" " + s, s + " ", "  " + s + "  ", '"' + s + '"', ' "' + s + '" ', '" ' + s + ' "', s + "\\", s + "\\\\"]
    if WIN:
        l += [s + ".", s + ". .", s.replace("\\", "/"), s.replace("\\", "/", 1), s + "\\x\\..",
              s + "\\.", s[:3] + s[3:].replace("\\", ".\\", 1)]
    return l


def test_spellings_of_one_folder_normalise_to_it(tmp_path):
    d = tmp_path / "guard"
    for sp in spellings(d):
        assert io.path_setting("--protect", sp) == d, sp


@pytest.mark.parametrize("raw", ['"C:\\x', 'C:\\x"', 'C:\\a"b\\c', '', '   ', '""', '" "', "C:\\...\\x", "C:\\x\\ . ",
                                 "C:\\a|b", "C:\\a?b", "C:\\a:b"])
def test_values_that_name_no_usable_folder_are_refused(raw):
    if not WIN and raw.startswith("C:"):
        pytest.skip("Windows path rules")
    with pytest.raises(io.BadSetting) as e:
        io.path_setting("--protect", raw)
    assert not e.value.relative and "\n" not in str(e.value)


@pytest.mark.parametrize("raw", ["rel", ".\\rel", "\\no-drive", "C:rel", ' "rel" '])
def test_relative_values_are_refused_unless_a_base_is_given(raw, tmp_path):
    with pytest.raises(io.BadSetting) as e:
        io.path_setting("--log", raw, example="C:\\mabi-out\\ear.log")
    assert e.value.relative and "such as C:\\mabi-out\\ear.log" in str(e.value)
    if raw in ("rel", ".\\rel", ' "rel" '):
        assert io.path_setting("protect.1", raw, tmp_path) == tmp_path / "rel"


def test_command_line_protect_with_spaces_protects_the_folder(monkeypatch, tmp_path):
    guard = tmp_path / "guard"
    guard.mkdir()
    monkeypatch.setattr(io.CONFIG, "out_dir_error", None)
    monkeypatch.setattr(io.CONFIG, "project", None)
    monkeypatch.setattr(io.CONFIG, "unused_project", None)
    monkeypatch.setattr(io.CONFIG, "extra_protect", [])
    monkeypatch.setattr(io.CONFIG, "out_dir", io.CONFIG.out_dir)
    for sp in spellings(guard):
        args = server.parse_args(["--protect", sp, "--out-dir", " " + str(tmp_path / "out") + ". "])
        server.configure(args)
        assert io.CONFIG.extra_protect == [guard], sp
        assert io.CONFIG.out_dir == tmp_path / "out"
        with pytest.raises(io.EarError) as e:
            io.check_out_dir(str(guard / "sub"), [])
        assert e.value.code == "PROTECTED_PATH", sp


@pytest.mark.parametrize("argv", [["--protect", '"C:\\x'], ["--protect", ""], ["--log", '" "'], ["--out-dir", "rel"],
                                  ["--protect", "C:\\...\\x"]])
def test_bad_path_options_stop_the_server_with_one_line(argv):
    with pytest.raises(SystemExit) as e:
        server.main(argv)
    msg = str(e.value)
    assert msg.startswith(f"[run-ear] ERROR: {argv[0]} ") and "\n" not in msg


def write_project(d: Path, text: str) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    f = d / io.PROJECT_FILE
    f.write_text(text, encoding="utf-8")
    return f


def test_project_file_entries_are_normalised(tmp_path):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "proj" / "rel"
    f = write_project(tmp_path / "proj", f'protect = "{a}" ; {b}. ;; \n'
                                         f"protect.x =  rel\\.  \n"
                                         f'analysis.dir = " {tmp_path / "ana"} "\n')
    p = io.load_project(f)
    assert p.protect == [a, b, c] and p.errors == [] and p.analysis_dir == tmp_path / "ana"


def test_project_file_protect_entry_that_names_no_folder_stops_the_start(monkeypatch, tmp_path):
    f = write_project(tmp_path / "proj", 'protect.1 = C:\\ok\nprotect.2 = "C:\\x\n')
    p = io.load_project(f)
    assert p.protect == [Path("C:\\ok")] and len(p.errors) == 1 and "protect.2" in p.errors[0]
    monkeypatch.setattr(io.CONFIG, "out_dir_error", None)
    monkeypatch.setattr(io.CONFIG, "project", p)
    with pytest.raises(SystemExit, match="would not be protected"):
        server.configure(argparse.Namespace(out_dir=None, protect=[], log=None))


def test_environment_values_are_normalised(tmp_path):
    out = tmp_path / "o"
    assert io.default_out_dir(env=f' "{out}." ', project=None) == out / "analysis"
    f = write_project(tmp_path / "p", "")
    assert io.locate_project(f' "{f}" ', None) == f
    assert io.locate_project(' "none" ', None) is None
    assert io.project_env_problem('"C:\\x') is not None and "quote" in io.project_env_problem('"C:\\x')


# ---------------------------------------------------------------- end to end: from the option to a refused write

def _start(tmp_path: Path, args: list[str], env: dict | None = None):
    e = dict(os.environ if env is None else env)
    e.pop("MABIBRIDGE_OUT", None)
    return subprocess.Popen([sys.executable, "-I", "-X", "utf8", str(RUN_EAR), "--log", str(tmp_path / "ear.log"),
                             *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=e)


def _call(proc, arguments: dict) -> dict:
    def send(o):
        proc.stdin.write((json.dumps(o, ensure_ascii=False) + "\n").encode("utf-8"))
        proc.stdin.flush()
    send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
          "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}})
    proc.stdout.readline()
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "audio_info", "arguments": arguments}})
    line = proc.stdout.readline()
    proc.stdin.close()
    proc.communicate(timeout=60)
    return json.loads(json.loads(line)["result"]["content"][0]["text"])


@pytest.mark.parametrize("spelling", [" {d}", "{d} ", '"{d}"', "{d}.", "{d}\\"])
def test_protect_with_a_leading_space_protects_through_the_launcher_entry(tmp_path, spelling):
    guard = tmp_path / "guard"
    guard.mkdir()
    wav = synth.write_wav(tmp_path / "in" / "a.wav", synth.song([["C4", "E4", "G4"]], 120))
    proc = _start(tmp_path, ["--out-dir", str(tmp_path / "out"), "--protect", spelling.format(d=guard)])
    body = _call(proc, {"path": str(wav), "save": True, "out_dir": str(guard)})
    assert body["ok"] is False and body["error"] == "PROTECTED_PATH", body
    assert list(guard.iterdir()) == []


def test_bad_project_protect_entry_stops_the_launcher_entry(tmp_path):
    f = write_project(tmp_path / "proj", 'protect.1 = "C:\\x\n')
    env = dict(os.environ, MABIBRIDGE_PROJECT=str(f))
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(RUN_EAR), "--log", str(tmp_path / "ear.log")],
                       stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=60)
    err = r.stderr.decode("utf-8", "replace").strip().splitlines()
    assert r.returncode == 1 and err[-1].startswith("[run-ear] ERROR: ") and "protect.1" in err[-1], err
    assert not (tmp_path / "ear.log").exists()


# ---------------------------------------------------------------- 0.8.0: an explicit project file that cannot be used

def _bad_project_files(tmp_path: Path) -> dict:
    """A path that does not exist, a folder, and a file that is not UTF-8 text: each names no usable project file."""
    folder = tmp_path / "a_folder"
    folder.mkdir()
    bad = tmp_path / "bad" / io.PROJECT_FILE
    bad.parent.mkdir()
    bad.write_bytes(b"protect = C:\\x\n\xff\xfe\xfa not utf-8\n")
    return {"missing": tmp_path / "nowhere" / io.PROJECT_FILE, "folder": folder, "unreadable": bad}


@pytest.mark.parametrize("kind,words", [("missing", "does not exist"), ("folder", "not a file"),
                                        ("unreadable", "cannot be read")])
def test_explicit_project_file_that_cannot_be_used_is_a_start_error(monkeypatch, tmp_path, kind, words):
    f = _bad_project_files(tmp_path)[kind]
    monkeypatch.setenv(io.PROJECT_ENV, f' "{f}" ')
    p = io.find_project()
    assert p is not None and p.errors and words in p.errors[0] and str(f) in p.errors[0], p and p.errors
    monkeypatch.setattr(io.CONFIG, "out_dir_error", None)
    monkeypatch.setattr(io.CONFIG, "project", p)
    with pytest.raises(SystemExit, match=words):
        server.configure(argparse.Namespace(out_dir=None, protect=[], log=None))


def test_none_and_unset_project_setting_behave_as_before(monkeypatch, tmp_path):
    monkeypatch.setenv(io.PROJECT_ENV, " none ")
    assert io.find_project() is None
    monkeypatch.delenv(io.PROJECT_ENV, raising=False)
    monkeypatch.setattr(io, "CODE_DIR", tmp_path / "install" / "analysis")
    f = write_project(tmp_path / "install", "protect = C:\\x\n")           # found above the install: no new check
    assert io.find_project().file == f and io.find_project().errors == []


@pytest.mark.parametrize("kind", ["missing", "unreadable"])
def test_explicit_project_file_that_cannot_be_used_stops_the_launcher_entry(tmp_path, kind):
    f = _bad_project_files(tmp_path)[kind]
    env = dict(os.environ, MABIBRIDGE_PROJECT=str(f))
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(RUN_EAR), "--log", str(tmp_path / "ear.log")],
                       stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=60)
    err = r.stderr.decode("utf-8", "replace").strip().splitlines()
    assert r.returncode == 1 and err[-1].startswith("[run-ear] ERROR: MABIBRIDGE_PROJECT names"), err
    assert str(f) in err[-1]
    assert not (tmp_path / "ear.log").exists()


# ---------------------------------------------------------------- a project file that cannot even be looked at
# On Windows stat() itself can fail (access denied: WinError 5; an unreachable share: WinError 53 / 67), and
# Path.exists() / is_file() re-raise it. Every look at the project file, the explicit one and the searches above the
# install and the starting folder, must end in the one-line stop or a quiet "not here", never in a traceback at import.

def _stat_fails_for(monkeypatch, target_name: str, err: OSError):
    real = Path.stat

    def stat(self, *a, **k):
        if self.name == target_name or target_name in self.parts:
            raise err
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "stat", stat)


@pytest.mark.parametrize("err", [PermissionError(13, "Access is denied", None, 5),
                                 OSError(22, "The network name cannot be found", None, 67),
                                 OSError(22, "The network path was not found", None, 53)])
def test_a_project_file_whose_stat_fails_is_a_one_line_start_error(monkeypatch, tmp_path, err):
    f = tmp_path / "locked" / io.PROJECT_FILE
    monkeypatch.setenv(io.PROJECT_ENV, str(f))
    _stat_fails_for(monkeypatch, "locked", err)
    problem = io.explicit_file_problem(f)
    # access denied is "cannot be read"; Python maps a missing share (WinError 53 / 67) to ENOENT: "does not exist"
    words = "cannot be read" if isinstance(err, PermissionError) else "does not exist"
    assert problem and problem.startswith(f"{io.PROJECT_ENV} names a project file that {words}: {f}"), problem
    cfg = io._Config()                                       # what runs at import: must not raise
    assert cfg.project is not None and cfg.project.errors[0] == problem
    monkeypatch.setattr(io.CONFIG, "out_dir_error", cfg.out_dir_error)
    monkeypatch.setattr(io.CONFIG, "project", cfg.project)
    with pytest.raises(SystemExit) as e:
        server.configure(argparse.Namespace(out_dir=None, protect=[], log=None))
    assert str(e.value) == "[run-ear] ERROR: " + problem and "\n" not in str(e.value)


def test_the_searches_above_the_install_and_the_start_folder_treat_a_failed_stat_as_no_file(monkeypatch, tmp_path):
    monkeypatch.delenv(io.PROJECT_ENV, raising=False)
    inst = tmp_path / "locked" / "install" / "analysis"
    _stat_fails_for(monkeypatch, io.PROJECT_FILE, PermissionError(13, "Access is denied", None, 5))
    assert io.locate_project(None, inst) is None
    assert io.legacy_candidate(None, inst, tmp_path / "start") is None
    cfg = io._Config()
    assert cfg.out_dir_error is None
