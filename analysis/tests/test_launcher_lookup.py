"""run-ear.cmd finds the py launcher with Windows' own where.exe in the PATH folders only and calls it by its full path:
a py.exe or py.bat planted in the current folder of the server (an MCP client chooses it) must never run. A relative
MABIEAR_PYTHON is refused (it would mean "whatever folder this was started in")."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ANALYSIS = Path(__file__).resolve().parents[1]
SYSROOT = os.environ.get("SystemRoot", r"C:\Windows")
CMD = os.path.join(SYSROOT, "System32", "cmd.exe")
CSC = os.path.join(SYSROOT, "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe")

MARKER_CS = r"""
using System; using System.IO;
class M { static int Main(string[] a) {
  string exe = System.Diagnostics.Process.GetCurrentProcess().MainModule.FileName;
  File.AppendAllText(Path.Combine(Path.GetDirectoryName(exe), "MARK_" + Path.GetFileName(exe) + ".txt"),
                     string.Join(" ", a) + Environment.NewLine);
  return 0; } }
"""


def _marker(where: Path) -> Path:
    if not os.path.isfile(CSC):
        pytest.skip("csc.exe (.NET Framework 4) not found: cannot build the marker program")
    where.mkdir(parents=True, exist_ok=True)
    (where / "m.cs").write_text(MARKER_CS, encoding="utf-8")
    subprocess.run([CSC, "-nologo", f"-out:{where / 'm.exe'}", str(where / "m.cs")], check=True, capture_output=True,
                   cwd=str(where))
    return where / "m.exe"


def _env(onpath: Path, **extra) -> dict:
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("MABIEAR_PYTHON", "NODEFAULTCURRENTDIRECTORYINEXEPATH")}
    env["PATH"] = str(onpath) + os.pathsep + os.path.join(SYSROOT, "System32")
    env.update(extra)
    return env


@pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe lookup rule")
def test_run_ear_never_runs_a_py_from_the_current_folder(tmp_path):
    inst = tmp_path / "inst"                      # a copy without .venv: the launcher has to call the py launcher
    inst.mkdir()
    shutil.copy2(ANALYSIS / "run-ear.cmd", inst / "run-ear.cmd")
    work, onpath = tmp_path / "work \u2013 caf\u00e9", tmp_path / "onpath"
    work.mkdir()
    onpath.mkdir()
    marker = _marker(tmp_path / "kit")
    planted = tmp_path / "PLANTED.txt"
    (work / "py.bat").write_bytes(f'@echo off\r\necho x>"{planted}"\r\nexit /b 0\r\n'.encode())
    (work / "py.cmd").write_bytes(f'@echo off\r\necho x>"{planted}"\r\nexit /b 0\r\n'.encode())
    shutil.copy2(marker, work / "py.exe")
    shutil.copy2(marker, work / "where.exe")
    shutil.copy2(marker, onpath / "py.exe")      # the "real" py launcher on PATH: a marker that exits 0
    r = subprocess.run([CMD, "/d", "/c", str(inst / "run-ear.cmd"), "--help"], cwd=str(work), env=_env(onpath),
                       capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    assert not planted.exists()
    assert not list(work.glob("MARK_*")), "a program planted in the current folder ran"
    assert (onpath / "MARK_py.exe.txt").exists(), r.stderr.decode("utf-8", "replace")   # the PATH one was used
    assert "-3.11" in (onpath / "MARK_py.exe.txt").read_text(encoding="utf-8")
    assert not (inst / ".venv").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe rule")
@pytest.mark.parametrize("value", ["rel\\python.exe", "python.exe", "\\no-drive\\python.exe"])
def test_relative_mabiear_python_is_refused(tmp_path, value):
    inst = tmp_path / "inst"
    inst.mkdir()
    shutil.copy2(ANALYSIS / "run-ear.cmd", inst / "run-ear.cmd")
    work = tmp_path / "work"
    (work / "rel").mkdir(parents=True)
    r = subprocess.run([CMD, "/d", "/c", str(inst / "run-ear.cmd"), "--help"], cwd=str(work),
                       env=_env(tmp_path, MABIEAR_PYTHON=value), capture_output=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    assert r.returncode == 9
    assert "MABIEAR_PYTHON must be a full path" in r.stderr.decode("utf-8", "replace")
    assert not (inst / ".venv").exists()
