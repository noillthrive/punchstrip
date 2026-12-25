"""The component inside a punchstrip tree: default mabi-ear lookup, the mabi-ear entry point the worker uses, and
the documents the user-facing messages point to."""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

from punchstrip_draft import config as CFG
from punchstrip_draft import ear_worker
from punchstrip_draft.cli import LICENSES
from test_pipeline import mocked  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[1]


def _fake_ear(root: Path) -> Path:
    (root / "mabiear").mkdir(parents=True)
    (root / "mabiear" / "server.py").write_text("", encoding="utf-8")
    return root


def test_default_ear_pkg_is_the_sibling_analysis_folder(monkeypatch, tmp_path):
    comp = tmp_path / "punchstrip" / "draft"
    comp.mkdir(parents=True)
    ear = _fake_ear(tmp_path / "punchstrip" / "analysis")
    monkeypatch.setattr(CFG, "COMPONENT_DIR", comp)
    monkeypatch.delenv("MABIEAR_PKG", raising=False)
    monkeypatch.delenv("MABIEAR_PYTHON", raising=False)
    assert CFG._ear_candidates()[0] == ear
    assert CFG.resolve(cache_dir=tmp_path / "c").ear_pkg == ear
    # the venv run-ear.cmd makes is the default python
    py = ear / ".venv" / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.write_bytes(b"")
    assert CFG.resolve(cache_dir=tmp_path / "c").ear_python == py


def test_ear_pkg_precedence_flag_env_local_default(monkeypatch, tmp_path):
    comp = tmp_path / "punchstrip" / "draft"
    comp.mkdir(parents=True)
    _fake_ear(tmp_path / "punchstrip" / "analysis")
    local, env, flag = (_fake_ear(tmp_path / n) for n in ("local", "env", "flag"))
    monkeypatch.setattr(CFG, "COMPONENT_DIR", comp)
    monkeypatch.setattr(CFG, "_local", lambda: {"ear_pkg": str(local)})
    monkeypatch.setenv("MABIEAR_PKG", str(env))
    assert CFG.resolve(cache_dir=tmp_path / "c", ear_pkg=flag).ear_pkg == flag
    assert CFG.resolve(cache_dir=tmp_path / "c").ear_pkg == env
    monkeypatch.delenv("MABIEAR_PKG")
    assert CFG.resolve(cache_dir=tmp_path / "c").ear_pkg == local


def test_this_tree_finds_its_own_mabi_ear():
    """In the punchstrip tree (the development tree and every export) mabi-ear is ../analysis."""
    sib = ROOT.parent / "analysis"
    if not (sib / "mabiear" / "server.py").exists():
        pytest.skip("not inside a punchstrip tree")
    assert CFG._ear_candidates()[0] == sib


def _worker_with(monkeypatch, tmp_path, stems_src: str):
    pkg = tmp_path / "pkg"
    (pkg / "mabiear").mkdir(parents=True)
    (pkg / "mabiear" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "mabiear" / "stems.py").write_text(stems_src, encoding="utf-8")
    for m in [m for m in sys.modules if m == "mabiear" or m.startswith("mabiear.")]:
        monkeypatch.delitem(sys.modules, m)
    monkeypatch.syspath_prepend(str(pkg))
    importlib.invalidate_caches()


def test_worker_bass_uses_the_public_entry_point(monkeypatch, tmp_path):
    _worker_with(monkeypatch, tmp_path, "def bass_notes_sec(path, lo, hi):\n"
                                        "    return {'notes': [], 'called': [path, lo, hi]}\n")
    r = ear_worker.bass_raw({"bass": "b.wav"})
    assert r["called"] == ["b.wav", 23, 71]


def test_worker_bass_refuses_an_older_mabi_ear(monkeypatch, tmp_path):
    _worker_with(monkeypatch, tmp_path, "BASS_SR = 22050\n")
    with pytest.raises(ear_worker.MabiEarTooOld, match="bass_notes_sec"):
        ear_worker.bass_raw({"bass": "b.wav"})


def test_worker_reads_no_private_mabi_ear_names():
    src = Path(ear_worker.__file__).read_text(encoding="utf-8")
    import re
    assert not re.findall(r"\b(?:stems|server|io)\._[a-z]", src)


def test_messages_point_to_documents_that_exist():
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert (ROOT / "README.md").is_file()
    assert "## GAME setup" in agents
    for text in (CFG.NO_GAME_HINT, Path(CFG.__file__).read_text(encoding="utf-8")):
        assert "README의" not in text and "README '" not in text
    for name, _, _ in LICENSES:
        assert name.split(" (")[0].split()[0] in agents


def test_relative_settings_become_absolute(monkeypatch, tmp_path):
    """GAME runs with cwd = the GAME folder: a relative --game-dir must not reach it as a relative model path."""
    monkeypatch.chdir(tmp_path)
    p = CFG.resolve(cache_dir="c", models_dir="m", game_dir="GAME", ear_pkg="ear", ear_python="ear/py.exe")
    for x in (p.cache_dir, p.models_dir, p.game_dir, p.game_model, p.ear_pkg, p.ear_python):
        assert x.is_absolute(), x
    assert p.game_model == tmp_path / "GAME" / "_models" / "GAME-1.0-large" / "model.pt"


def test_ear_fingerprint_follows_the_mabi_ear_code(tmp_path):
    from punchstrip_draft.pipeline import ear_fingerprint
    pkg = _fake_ear(tmp_path / "analysis")
    (pkg / "mabiear" / "stems.py").write_text("BASS_SR = 22050\n", encoding="utf-8")
    a = ear_fingerprint(pkg)
    assert a == ear_fingerprint(pkg)
    (pkg / "mabiear" / "stems.py").write_text("BASS_SR = 22050\ndef bass_notes_sec(p, lo, hi):\n    return {}\n",
                                              encoding="utf-8")
    assert ear_fingerprint(pkg) != a
    (pkg / "mabiear" / "__init__.py").write_text('__version__ = "0.5.1"\n', encoding="utf-8")
    assert len({a, ear_fingerprint(pkg), ear_fingerprint(tmp_path / "nothing")}) == 3


def test_a_mabi_ear_upgrade_is_never_masked_by_the_stage_cache(mocked, tmp_path, monkeypatch):
    """The mabi-ear stages are cached per mabi-ear code; after an upgrade they run again (here: an older
    mabi-ear made bass fail, the run went on without bass; with the new one the bass stage really runs)."""
    from test_pipeline import _paths, _write_mix
    from punchstrip_draft import pipeline as PL
    from punchstrip_draft.config import WorkerError
    calls = {"bass": 0}
    old = PL.run_ear

    def ear(paths, croot, d, job):
        if job["task"] == "bass_raw":
            calls["bass"] += 1
            if "bass_notes_sec" not in (Path(paths.ear_pkg) / "mabiear" / "stems.py").read_text(encoding="utf-8"):
                raise WorkerError("mabi-ear 작업 'bass_raw'이(가) 실패했습니다(MabiEarTooOld)")
        return old(paths, croot, d, job)
    mix = _write_mix(tmp_path / "song.wav")
    paths = _paths(tmp_path)
    paths.ear_pkg = _fake_ear(tmp_path / "analysis")
    (paths.ear_pkg / "mabiear" / "stems.py").write_text("BASS_SR = 22050\n", encoding="utf-8")
    monkeypatch.setattr(PL, "run_ear", ear)
    R1 = PL.run(mix, tmp_path / "o", paths, PL.Options(quiet=True))
    assert R1["headline"]["label"] == "draft" and "ROLE_SKIPPED" in R1["headline"]["codes"]
    assert [s["stage"] for s in R1["skipped"]] == ["bass_raw"] and R1["roles"]["bass"]["notes"] == 0
    (paths.ear_pkg / "mabiear" / "stems.py").write_text("def bass_notes_sec(p, lo, hi):\n    return {}\n",
                                                        encoding="utf-8")
    R2 = PL.run(mix, tmp_path / "o", paths, PL.Options(quiet=True))
    assert calls["bass"] == 2 and not R2["skipped"] and R2["roles"]["bass"]["notes"] > 0
    R3 = PL.run(mix, tmp_path / "o", paths, PL.Options(quiet=True))            # same mabi-ear: from the cache
    assert calls["bass"] == 2 and R3["roles"]["bass"]["notes"] == R2["roles"]["bass"]["notes"]


def test_a_broken_local_json_is_one_line_not_ignored(monkeypatch, tmp_path, capsys):
    """A local.json that exists but cannot be read stops with one line naming it (it used to be ignored)."""
    from punchstrip_draft import cli
    from punchstrip_draft.config import SetupError
    comp = tmp_path / "draft"
    comp.mkdir()
    monkeypatch.setattr(CFG, "COMPONENT_DIR", comp)
    for text in ('{"game_dir": "D:\\tools\\GAME",}', "[1, 2]", '{"game_dir": 5}', "\ufeff{oops"):
        (comp / "local.json").write_text(text, encoding="utf-8")
        with pytest.raises(SetupError, match="local.json"):
            CFG.resolve()
        rc = cli.main(["check-game"])
        err = [x for x in capsys.readouterr().err.splitlines() if x.strip()]
        assert rc == 2 and len(err) == 1 and "local.json" in err[0]
    (comp / "local.json").write_text('\ufeff{"game_dir": "GAME"}', encoding="utf-8")       # a BOM is fine
    assert CFG.resolve(cache_dir=tmp_path / "c").game_dir == comp / "GAME"


def test_settings_are_cleaned_once_in_every_source(monkeypatch, tmp_path):
    """An option, an environment variable or a local.json value with spaces or quotes around it
    names the same folder as the plain value (the value that is checked is the value that is used)."""
    comp = tmp_path / "draft"
    comp.mkdir()
    game = tmp_path / "GAME"
    monkeypatch.setattr(CFG, "COMPONENT_DIR", comp)
    monkeypatch.delenv("GAME_DIR", raising=False)
    for v in (f" {game}", f"{game} ", f'"{game}"', f' " {game} " '):
        assert CFG.resolve(cache_dir=tmp_path / "c", game_dir=v).game_dir == game, v
        monkeypatch.setenv("GAME_DIR", v)
        assert CFG.resolve(cache_dir=tmp_path / "c").game_dir == game, v
        monkeypatch.delenv("GAME_DIR")
        (comp / "local.json").write_text(json.dumps({"game_dir": v}), encoding="utf-8")
        assert CFG.resolve(cache_dir=tmp_path / "c").game_dir == game, v
    (comp / "local.json").write_text(json.dumps({"game_dir": ' "GAME" '}), encoding="utf-8")
    assert CFG.resolve(cache_dir=tmp_path / "c").game_dir == comp / "GAME"
    monkeypatch.setenv("GAME_DIR", '  ""  ')                       # blank after cleaning: not set, local.json wins
    assert CFG.resolve(cache_dir=tmp_path / "c").game_dir == comp / "GAME"


def test_lang_must_be_one_game_knows(tmp_path, capsys):
    """--lang is checked by the command line (before it used to fail inside GAME after separation)."""
    from punchstrip_draft import cli
    f = tmp_path / "x.wav"
    f.write_bytes(b"RIFF")
    assert cli.main([str(f), "--out", str(tmp_path / "o"), "--lang", "xx"]) == 2
    assert "--lang" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()
