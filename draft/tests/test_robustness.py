"""Robustness regressions: --out on a missing drive, all-or-nothing publishing (locked
file, failure half-way, killed runs), external worker failures (one plain line, skippable stages), mabi-ear's
abrupt-end crash worked around in the worker. No GPU, no models; model stages mocked as in test_pipeline."""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from punchstrip_draft import cli
from punchstrip_draft import pipeline as PL
from punchstrip_draft.config import Paths, SetupError, WorkerError
from test_cli_errors import _cli, _snapshot
from test_pipeline import _paths, _write_mix, mocked  # noqa: F401  (fixture)


# ------------------------------------------------------------------------------------------------ --out

def _missing_drive():
    if sys.platform != "win32":
        return None
    return next((f"{c}:" for c in "QXYZJKLMNOPRSTUVW" if not Path(f"{c}:/").exists()), None)


def test_out_on_a_drive_that_does_not_exist_fails_at_once(mocked, tmp_path, capsys):
    drive = _missing_drive()
    if drive is None:
        pytest.skip("needs Windows and a free drive letter")
    mix = _write_mix(tmp_path / "song.wav")
    res = {}
    t = threading.Thread(target=lambda: res.setdefault("rc", _cli(tmp_path, mix, "--out", f"{drive}/nowhere/x")),
                         daemon=True)
    t.start()
    t.join(30)
    assert not t.is_alive(), "--out on a missing drive must not hang"
    err = capsys.readouterr().err
    assert res["rc"] == 2 and "쓸 수 없습니다" in err and "Traceback" not in err
    assert mocked["separate"] == 0
    with pytest.raises(SetupError):                      # also the drive-relative form 'Q:nowhere' and the bare root
        cli._writable_dir(Path(f"{drive}nowhere"))
    with pytest.raises(SetupError):
        cli._writable_dir(Path(f"{drive}/"))


# ------------------------------------------------------------------------------------------------ publish

def _octave_manifest(tmp):
    mf = tmp / "oct.json"
    mf.write_text(json.dumps({"lead": {"octave": [{"bars": [5, 8], "shift": -12}]}}), encoding="utf-8")
    return mf


@pytest.mark.skipif(sys.platform != "win32", reason="an open file blocks a rename only on Windows")
def test_locked_output_file_exit_2_and_out_unchanged(mocked, tmp_path, capsys):
    mix = _write_mix(tmp_path / "song.wav")
    out = tmp_path / "out"
    assert _cli(tmp_path, mix, "--out", out) == 0
    before = _snapshot(out)
    capsys.readouterr()
    with open(out / "roles.mid", "rb"):                  # another program holds roles.mid open
        rc = _cli(tmp_path, mix, "--out", out, "--manifest", _octave_manifest(tmp_path))
    err = capsys.readouterr().err
    assert rc == 2 and "roles.mid" in err and "Traceback" not in err and "출력 문제" in err
    assert _snapshot(out) == before                      # the complete old set, not new report + old MIDI
    assert not list(tmp_path.glob(".out.partial-*")) and not list(out.glob(".publish-old-*"))
    assert _cli(tmp_path, mix, "--out", out, "--manifest", _octave_manifest(tmp_path)) == 0   # released: goes through
    assert _snapshot(out) != before


def test_publish_rolls_back_when_a_move_fails_half_way(mocked, tmp_path, monkeypatch):
    mix = _write_mix(tmp_path / "song.wav")
    out = tmp_path / "out"
    paths = _paths(tmp_path)
    PL.run(mix, out, paths, PL.Options(quiet=True))
    before = _snapshot(out)
    real = os.replace

    def flaky(src, dst):
        if ".partial-" in str(src) and Path(dst).name == "draft_report.md":
            raise PermissionError(13, "denied")
        return real(src, dst)
    monkeypatch.setattr(os, "replace", flaky)
    from punchstrip_draft import manifest as MF
    with pytest.raises(PermissionError):
        PL.run(mix, out, paths, PL.Options(quiet=True, manifest=MF.validate(
            {"lead": {"octave": [{"bars": [5, 8], "shift": -12}]}})))
    monkeypatch.setattr(os, "replace", real)
    assert _snapshot(out) == before
    assert not list(out.glob(".publish-old-*")) and not list(tmp_path.glob(".out.partial-*"))


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def test_stale_staging_of_dead_runs_is_removed_only_when_ours(tmp_path):
    out = tmp_path / "out"
    dead = _dead_pid()
    ours = tmp_path / f".out.partial-{dead}"
    (ours / "excerpts").mkdir(parents=True)
    (ours / "roles.mid").write_bytes(b"x")
    (ours / "excerpts" / "ex1_bars_1-4.wav").write_bytes(b"x")
    marked = tmp_path / f".out.partial-{dead + 1}" if not PL.pid_alive(dead + 1) else None
    if marked:
        marked.mkdir()
        (marked / PL.STAGE_MARK).write_text("x", encoding="utf-8")
        (marked / "anything.bin").write_bytes(b"x")
    foreign = tmp_path / f".out.partial-{dead + 2}"
    foreign.mkdir()
    (foreign / "my_notes.txt").write_text("not from this tool", encoding="utf-8")
    alive = tmp_path / f".out.partial-{os.getpid()}"
    alive.mkdir()
    (alive / "roles.mid").write_bytes(b"x")
    other = tmp_path / f".other.partial-{dead}"
    other.mkdir()
    PL.clean_stale_staging(out)
    assert not ours.exists() and (marked is None or not marked.exists())
    assert foreign.exists() and alive.exists() and other.exists()


def test_a_publish_killed_half_way_is_undone_by_the_next_run(tmp_path):
    out = tmp_path / "out"
    (out / "excerpts").mkdir(parents=True)
    dead = _dead_pid()
    back = out / f".publish-old-{dead}"
    (back / "files" / "excerpts").mkdir(parents=True)
    for name, data in (("roles.mid", b"OLD-MIDI"), ("draft_report.json", b"OLD-J"), ("excerpts/ex1_bars_1-4.wav", b"O")):
        (back / "files" / name).write_bytes(data)
    (out / "roles.mid").write_bytes(b"NEW-MIDI")              # moved in before the kill
    (back / "journal.json").write_text(json.dumps({"tool": "punchstrip-draft", "phase": "place",
                                                   "aside": ["roles.mid", "draft_report.json",
                                                             "excerpts/ex1_bars_1-4.wav"],
                                                   "new": ["roles.mid", "draft_report.json", "draft_report.md"]}),
                                       encoding="utf-8")
    PL.clean_stale_staging(out)
    assert (out / "roles.mid").read_bytes() == b"OLD-MIDI" and (out / "draft_report.json").read_bytes() == b"OLD-J"
    assert (out / "excerpts" / "ex1_bars_1-4.wav").read_bytes() == b"O" and not back.exists()
    assert not (out / "draft_report.md").exists()


# ------------------------------------------------------------------------------------------------ workers

def test_a_failed_mabi_ear_stage_is_left_out_and_reported(mocked, tmp_path, monkeypatch, capsys):
    real = PL.run_ear

    def ear(paths, croot, d, job):
        if job["task"] == "drums":
            log = d / "worker_log.txt"
            log.write_text("Traceback ...\nValueError: attempt to get argmax of an empty sequence", encoding="utf-8")
            raise WorkerError("mabi-ear 작업 'drums'이(가) 실패했습니다(ValueError)", log=log, tail="TAIL-XYZ")
        return real(paths, croot, d, job)
    monkeypatch.setattr(PL, "run_ear", ear)
    mix = _write_mix(tmp_path / "song.wav")
    capsys.readouterr()
    rc = _cli(tmp_path, mix, "--out", tmp_path / "o")
    err = capsys.readouterr().err
    assert rc == 0
    lines = [x for x in err.splitlines() if x.strip()]
    assert len(lines) == 1 and "drums" in lines[0] and "Traceback" not in err and "TAIL-XYZ" not in err
    assert str(tmp_path) not in err                       # no absolute PC path in normal output
    J = json.loads((tmp_path / "o" / "draft_report.json").read_text(encoding="utf-8"))
    assert J["skipped"] and J["skipped"][0]["role"] == "drums"
    assert J["headline"]["label"] == "draft" and J["roles"]["drums"]["notes_in_midi"] == 0
    # --debug shows the worker's own output
    rc = cli.main([str(mix), "--out", str(tmp_path / "o2"), "--quiet", "--debug", "--cache-dir", str(tmp_path / "c2"),
                   "--game-dir", str(tmp_path / "game"), "--game-model", str(tmp_path / "game" / "model.pt"),
                   "--ear-pkg", str(tmp_path), "--ear-python", sys.executable])
    assert rc == 0 and "TAIL-XYZ" in capsys.readouterr().err


def test_game_failure_is_one_line_exit_2(mocked, tmp_path, monkeypatch, capsys):
    import punchstrip_draft.game as G

    def broken(py, game_dir, model, wav, d, seed=0, lang="ja", cpu=False):
        log = Path(d) / "game_log.txt"
        log.write_text("x", encoding="utf-8")
        raise WorkerError("GAME이 실패했습니다(exit 1)", log=log, tail="CUDA out of memory")
    monkeypatch.setattr(G, "run_game", broken)
    mix = _write_mix(tmp_path / "song.wav")
    rc = _cli(tmp_path, mix, "--out", tmp_path / "o")
    err = capsys.readouterr().err
    assert rc == 2 and "GAME" in err and "game_log.txt" in err and "Traceback" not in err
    assert str(tmp_path) not in err and "CUDA" not in err and not (tmp_path / "o").exists()


def _fake_ear(tmp, behaviour):
    """A mabiear package whose stem_melody_notes fails like mabi-ear <= 0.5 on a file that ends abruptly."""
    pkg = tmp / "fake_ear"
    (pkg / "mabiear").mkdir(parents=True)
    (pkg / "mabiear" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "mabiear" / "server.py").write_text(
        "import soundfile as sf, numpy as np\n"
        "def tool_stem_melody_notes(path, bpm, first, ts, method='auto'):\n"
        "    y, sr = sf.read(path, always_2d=True)\n"
        f"    if {behaviour!r} == 'always' or np.abs(y[-sr // 2:]).max() > 0:\n"
        "        raise ValueError('attempt to get argmax of an empty sequence')\n"
        "    n = len(y) / sr\n"
        "    return {'result': {'notes': [{'sec': 0.5, 'sec_end': 1.0, 'pitch': 60, 'confidence': 1.0},\n"
        "                                 {'sec': n - 1.2, 'sec_end': n - 0.1, 'pitch': 62, 'confidence': 1.0}]}}\n",
        encoding="utf-8")
    wav = tmp / "other.wav"
    t = np.arange(3 * 22050) / 22050
    sf.write(str(wav), 0.3 * np.sin(2 * np.pi * 440 * t), 22050)          # ends mid-note
    return Paths(models_dir=tmp, cache_dir=tmp / "c", game_dir=None, game_model=None, ear_python=Path(sys.executable),
                 ear_pkg=pkg, yt_dlp=None), wav


def test_worker_retries_an_abrupt_end_with_silence_padding(tmp_path):
    paths, wav = _fake_ear(tmp_path, "abrupt")
    d = tmp_path / "stage"
    d.mkdir()
    r = PL.run_ear(paths, tmp_path / "c", d, {"task": "melody", "vocals": str(wav), "bpm": 120.0, "first": 0.0,
                                              "ts": "4/4", "method": "auto"})
    assert r.get("padded_retry") and len(r["notes"]) == 2
    assert max(b for _, b, _, _ in r["notes"]) <= 3.0 + 1e-6           # cut back to the real length
    assert not (d / "padded_stem.wav").exists()


def test_worker_failure_is_one_plain_line_with_the_log_in_the_cache(tmp_path):
    paths, wav = _fake_ear(tmp_path, "always")
    d = tmp_path / "stage"
    d.mkdir()
    with pytest.raises(WorkerError) as e:
        PL.run_ear(paths, tmp_path / "c", d, {"task": "melody", "vocals": str(wav), "bpm": 120.0, "first": 0.0,
                                              "ts": "4/4", "method": "auto"})
    msg = str(e.value)
    assert "\n" not in msg and "ValueError" in msg and str(tmp_path) not in msg
    assert (d / "worker_log.txt").exists() and "argmax" in e.value.tail
    assert str(tmp_path) not in e.value.hint() and "worker_log.txt" in e.value.hint()


# ------------------------------------------------------------------------------------------------ narrow band

def test_low_sample_rate_or_narrow_band_input_is_draft_with_the_reason(mocked, tmp_path):
    import librosa
    mix = _write_mix(tmp_path / "song.wav")
    y, sr = sf.read(str(mix), always_2d=True)
    y8 = librosa.resample(y.mean(1), orig_sr=sr, target_sr=8000)
    low = tmp_path / "low8k.wav"
    sf.write(str(low), y8, 8000)
    up = tmp_path / "up44k.wav"                                       # the same, saved again at 44.1 kHz
    sf.write(str(up), librosa.resample(y8, orig_sr=8000, target_sr=44100), 44100)
    paths = _paths(tmp_path)
    R0 = PL.run(mix, tmp_path / "o0", paths, PL.Options(quiet=True))
    assert not R0["grid"]["minimum_evidence"]["uncertain"] and R0["input"]["sample_rate"] == sr
    for f, word in ((low, "샘플레이트"), (up, "좁은 대역")):
        R = PL.run(f, tmp_path / f"o_{f.stem}", paths, PL.Options(quiet=True))
        ev = R["grid"]["minimum_evidence"]
        assert ev["uncertain"] and any(word in x for x in ev["reasons"]), ev
        assert R["headline"]["label"] == "draft" and any(q["kind"] == "grid_evidence" for q in R["questions"])
        md = (tmp_path / f"o_{f.stem}" / "draft_report.md").read_text(encoding="utf-8")
        assert word in md


# ------------------------------------------------------------------------------------------------ messages

def test_non_audio_file_prints_no_decoder_chatter_and_no_false_missing(tmp_path, capfd):
    f = tmp_path / "not_audio.mp3"
    f.write_bytes(b"This is not audio at all.\n" * 400)              # mpg123 used to print "Trying to resync..."
    rc = _cli(tmp_path, f, "--out", tmp_path / "o")
    err = capfd.readouterr().err
    assert rc == 2 and "읽지 못했습니다" in err
    for bad in ("resync", "Note:", "does not exist", "Traceback", str(tmp_path)):
        assert bad not in err, bad


def test_folders_are_called_folders(mocked, tmp_path, capsys):
    (tmp_path / "a_folder").mkdir()
    assert cli.main(["drop-stems", str(tmp_path / "a_folder"), "--cache-dir", str(tmp_path / "c")]) == 2
    assert "폴더" in capsys.readouterr().err
    mix = _write_mix(tmp_path / "song.wav")
    assert _cli(tmp_path, mix, "--out", tmp_path / "o", "--manifest", tmp_path / "a_folder") == 3
    err = capsys.readouterr().err
    assert "폴더" in err and "없습니다" not in err


def test_korean_report_has_korean_headline_and_grid_events(mocked, tmp_path):
    mix = _write_mix(tmp_path / "song.wav")
    y, sr = sf.read(str(mix))
    short = tmp_path / "short.wav"
    sf.write(str(short), y[: int(40 * sr)], sr)                       # draft: grid evidence reason
    from punchstrip_draft import manifest as MF
    m = MF.validate({"grid": {"tempo_bpm": 125}})                       # a manifest_tempo grid event
    R = PL.run(short, tmp_path / "o", _paths(tmp_path), PL.Options(quiet=True, manifest=m))
    md = (tmp_path / "o" / "draft_report.md").read_text(encoding="utf-8")
    head = next(x for x in md.splitlines() if x.startswith("**판정"))
    assert "grid uncertain" not in head and "격자를 믿을 근거" in head
    assert R["headline"]["codes"] and R["headline"]["reasons"][0].startswith("grid uncertain")   # JSON: stable English
    ev = [x for x in md.splitlines() if x.startswith("- `manifest_tempo`")]
    assert ev and "매니페스트" in ev[0] and "the manifest says" not in ev[0]
    assert any(e["type"] == "manifest_tempo" and "detail" in e for e in R["grid"]["events"])


def test_digital_silence_message_says_so(mocked, tmp_path, capsys):
    f = tmp_path / "silence.wav"
    sf.write(str(f), np.zeros((30 * 22050, 2), np.float32), 22050)
    assert _cli(tmp_path, f, "--out", tmp_path / "o") == 2
    err = capsys.readouterr().err
    assert "디지털 무음" in err and "-240" not in err


def test_ytdlp_failure_is_one_line(tmp_path, capsys):
    from conftest import exe_stub
    stub = exe_stub(tmp_path / "yt-dlp.exe",
                    "import sys\nsys.stderr.write('ERROR: secret detail X:' + chr(92) + 'private' + chr(92) + 'data')\n"
                    "sys.exit(1)\n")
    rc = cli.main(["--url", "https://example.invalid/x", "--out", str(tmp_path / "o"), "--yt-dlp", str(stub),
                   "--cache-dir", str(tmp_path / "c")])
    err = capsys.readouterr().err
    assert rc == 2 and "yt-dlp" in err and "secret detail" not in err and "yt-dlp_log.txt" in err
    assert str(tmp_path) not in err


# ------------------------------------------------------------------------------------------------ GAME model

def test_check_game_refuses_a_fake_model_file_without_loading_it(tmp_path, monkeypatch):
    from punchstrip_draft import config as CFG
    from test_pipeline import _fake_game, fake_checkpoint
    gd = _fake_game(tmp_path, monkeypatch)
    model = gd / "_models" / "GAME-1.0-large" / "model.pt"
    p = CFG.resolve(cache_dir=tmp_path / "c", game_dir=gd)
    import pickle
    monkeypatch.setattr(pickle, "load", lambda *a, **k: (_ for _ in ()).throw(AssertionError("unpickled")))
    model.write_bytes(b"xx")                                           # a 2-byte fake
    with pytest.raises(SetupError, match="너무 작습니다"):
        CFG.check_game(p, probe=False)
    model.write_bytes(b"\x80\x04" + bytes(6 * 2**20))                  # big enough, but not a checkpoint container
    with pytest.raises(SetupError, match="zip"):
        CFG.check_game(p, probe=False)
    fake_checkpoint(model, data_pkl=False)
    with pytest.raises(SetupError, match="data.pkl"):
        CFG.check_game(p, probe=False)
    fake_checkpoint(model)
    assert CFG.check_game(p, probe=False)[2] == model
    assert cli.main(["check-game", "--game-dir", str(gd), "--game-model", str(tmp_path / "nope.pt"),
                     "--cache-dir", str(tmp_path / "c")]) == 2


def test_readme_states_the_game_licence_correctly():
    root = Path(__file__).resolve().parents[1]
    for text in (root.joinpath("README.md").read_text(encoding="utf-8"), Path(cli.__file__).read_text(encoding="utf-8")):
        assert "재배포 금지" not in text
    agents = root.joinpath("AGENTS.md").read_text(encoding="utf-8").lower()
    assert "no redistribution" not in agents and "may not be redistributed" not in agents
    assert "cc by-nc-sa 4.0" in agents and "sharealike" in agents.replace("-", "")
    from punchstrip_draft.cli import LICENSES
    lic = next(x for x in LICENSES if x[0].startswith("GAME"))[2]
    assert "저작자" in lic and "비상업" in lic and "같은 라이선스" in lic
