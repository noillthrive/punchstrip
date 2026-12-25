"""A forged or damaged cache entry costs one recomputation or one actionable line, never a hang, the
same internal error on every run, or a message with the full cache path.

- a decode result.json with "duration": 1e9 and a valid meta.json -> the decode is computed again (it used to hang)
- a stage result.json that is a list -> computed again (it used to fail with 내부 오류: TypeError on every run)
- a read-only file left in a stage folder -> removed (it used to fail with PermissionError and the full path)
- a file held open by another program in a stage folder -> exit 2, one line naming <song-id>\\<stage folder> only
- an unexpected error that is not a cache problem keeps the 내부 오류 line, without the cache folder's full path
"""
from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from punchstrip_draft import cli
from punchstrip_draft import config as CFG
from punchstrip_draft import pipeline as PL
from punchstrip_draft.cache import CacheStageError, SongCache, sha256_file
from test_pipeline import _paths, _write_mix, mocked  # noqa: F401  (fixture)


def _run(tmp_path, mix):
    return PL.run(mix, tmp_path / "out", _paths(tmp_path), PL.Options(quiet=True, n_excerpts=1))


def _stage(tmp_path, mix, stage):
    song = tmp_path / "cache" / sha256_file(mix)[:16]
    return next(song.glob(f"{stage}-*")), song.name


def test_c10_a_forged_duration_is_recomputed_not_trusted(mocked, tmp_path, capsys):
    mix = _write_mix(tmp_path / "song.wav")
    _run(tmp_path, mix)
    d, _ = _stage(tmp_path, mix, "decode")
    real = json.loads((d / "result.json").read_text(encoding="utf-8"))
    (d / "result.json").write_text(json.dumps(dict(real, duration=1e9)), encoding="utf-8")
    capsys.readouterr()
    rep = _run(tmp_path, mix)
    assert "decode" in capsys.readouterr().err
    assert json.loads((d / "result.json").read_text(encoding="utf-8"))["duration"] == pytest.approx(real["duration"])
    assert rep is not None


@pytest.mark.parametrize("stage,value", [("beats", [1, 2, 3]), ("drum_onsets", "text"), ("input_info", None)])
def test_c11_a_result_of_the_wrong_type_is_recomputed(mocked, tmp_path, stage, value):
    mix = _write_mix(tmp_path / "song.wav")
    _run(tmp_path, mix)
    d, _ = _stage(tmp_path, mix, stage)
    if value is None:
        (d / "result.json").write_text("{not json", encoding="utf-8")
    else:
        (d / "result.json").write_text(json.dumps(value), encoding="utf-8")
    _run(tmp_path, mix)
    assert isinstance(json.loads((d / "result.json").read_text(encoding="utf-8")), dict)


def test_c12_a_read_only_file_in_a_foreign_stage_folder_is_removed(mocked, tmp_path):
    mix = _write_mix(tmp_path / "song.wav")
    _run(tmp_path, mix)
    d, _ = _stage(tmp_path, mix, "beats")
    (d / "meta.json").unlink()                       # no longer ours: it will be cleared and computed again
    ro = d / "ro.txt"
    ro.write_text("x", encoding="utf-8")
    os.chmod(ro, stat.S_IREAD)
    _run(tmp_path, mix)
    assert not ro.exists() and (d / "meta.json").is_file()


@pytest.mark.skipif(sys.platform != "win32", reason="an open file blocks deletion on Windows only")
def test_a_stage_folder_that_cannot_be_cleared_gives_one_line_with_the_song_folder(mocked, tmp_path):
    mix = _write_mix(tmp_path / "song.wav")
    _run(tmp_path, mix)
    d, song = _stage(tmp_path, mix, "beats")
    (d / "meta.json").unlink()
    with open(d / "held.bin", "wb") as held:          # another program has a file open in the stage folder
        held.write(b"x")
        with pytest.raises(CacheStageError) as e:
            _run(tmp_path, mix)
    msg = str(e.value)
    assert f"{song}\\{d.name}" in msg and str(tmp_path) not in msg and "지우고 다시 실행" in msg


def test_an_inconsistent_cache_becomes_one_actionable_line(mocked, tmp_path, monkeypatch):
    mix = _write_mix(tmp_path / "song.wav")
    _run(tmp_path, mix)
    d, song = _stage(tmp_path, mix, "beats")
    (d / "result.json").write_text(json.dumps({"beats": 5, "downbeats": 5}), encoding="utf-8")   # passes the type check
    with pytest.raises(CacheStageError) as e:
        _run(tmp_path, mix)
    assert song in str(e.value) and str(tmp_path) not in str(e.value)


def test_internal_error_line_hides_the_cache_folder_path(tmp_path, monkeypatch, capsys):
    cache = tmp_path / "private-cache"
    CFG.resolve(cache_dir=str(cache))

    def boom(argv, debug=False):
        raise PermissionError(13, "Access is denied", str(cache / "0123456789abcdef" / "x" / "ro.txt"))
    monkeypatch.setattr(cli, "run_cmd", boom)
    assert cli.main(["x.wav", "--out", str(tmp_path / "o")]) == 1
    err = capsys.readouterr().err
    assert "내부 오류" in err and str(cache) not in err and "<캐시 폴더>" in err
