"""User errors through the CLI: one plain message, the documented exit code, no traceback, nothing written and no
earlier good output overwritten. Malformed manifests (every problem listed, exit 3), non-audio and missing files,
silence, unwritable --out, bad option combinations, --help, --debug. Model stages are mocked as in test_pipeline."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from conftest import SR
from punchstrip_draft import cli
from punchstrip_draft.audio import DecodeError
from punchstrip_draft.config import InputError
from punchstrip_draft.grid import GridError, build_grid
from test_pipeline import _write_mix, mocked  # noqa: F401  (fixture)


def _cli(tmp, *args):
    """Run the CLI with every path given explicitly (no dependence on a developer's local.json or environment)."""
    model = tmp / "game" / "model.pt"
    model.parent.mkdir(parents=True, exist_ok=True)
    if not model.exists():
        model.write_bytes(b"x")
    paths = ["--cache-dir", str(tmp / "cache"), "--models-dir", str(tmp / "models"), "--game-dir", str(tmp / "game"),
             "--game-model", str(model), "--ear-pkg", str(tmp), "--ear-python", sys.executable]
    if "drop-stems" in map(str, args):
        return cli.main([*map(str, args), "--cache-dir", str(tmp / "cache")])
    return cli.main([*map(str, args), *paths, "--quiet"])


def _snapshot(d: Path):
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


BAD = {
    "bad_json": "{not json",
    "unknown_key": {"extra": 1},
    "factor_string": {"grid": {"tempo_fold": [{"bars": [1, 4], "factor": "x"}]}},
    "bpm_string": {"grid": {"tempo_bpm": "fast"}},
    "meter_change_not_object": {"grid": {"meter_changes": ["107:2/4"]}},
    "meter_bars_string": {"grid": {"meter_changes": [{"bar": 3, "ts": "2/4", "bars": "two"}]}},
    "meter_bar_beyond_song": {"grid": {"meter_changes": [{"bar": 999, "ts": "2/4"}]}},
    "bars_not_int": {"lead": {"octave": [{"bars": [1.5, 3], "shift": 12}]}},
    "octave_bars_beyond_song": {"lead": {"octave": [{"bars": [500, 510], "shift": -12}]}},
    "drop_pos_beyond_song": {"lead": {"drop": [{"pos": "999:1:0"}]}},
    "reviewed_beyond_song": {"reviewed": [{"bars": [1, 999]}]},
    "reviewed_not_object": {"reviewed": [[1, 4]]},
    "pos_beyond_bar": {"bass": {"replace": [{"pos": "3:5:0", "pitch": 40}]}},
    "repeats_bad_mode": {"bass": {"repeats": [{"bars": [1, 4], "mode": "sometimes"}]}},
    # tempo levels, fold ranges, positions
    "tempo_fits_no_beat_level": {"grid": {"tempo_bpm": 180}},              # 180 / 120 = 1.5 without grid.meter
    "fold_ranges_overlap": {"grid": {"tempo_fold": [{"bars": [10, 20], "factor": 2}, {"bars": [15, 25], "factor": 0.5}]}},
    "fold_all_and_range": {"grid": {"tempo_fold": [{"factor": 2}, {"bars": [3, 4], "factor": 0.5}]}},
    "fold_bars_absurd": {"grid": {"tempo_fold": [{"bars": [1, 10 ** 30], "factor": 1}]}},
    "grid_list": {"grid": []},
    "grid_zero": {"grid": 0},
    "grid_false": {"grid": False},
    "grid_null": {"grid": None},
    "lead_list": {"lead": []},
    "lead_empty_string": {"lead": ""},
    "fold_null": {"grid": {"tempo_fold": None}},
    "meter_change_same_bar_twice": {"grid": {"meter_changes": [{"bar": 20, "ts": "2/4"}, {"bar": 20, "ts": "3/4"}]}},
    "voice_ranges_overlap": {"lead": {"voice": [{"bars": [10, 20], "use": "upper"}, {"bars": [15, 25], "use": "mute"}]}},
    "repeats_ranges_overlap": {"bass": {"repeats": [{"bars": [1, 8], "mode": "merge"}, {"bars": [8, 9], "mode": "none"}]}},
    "deep_nesting": "[" * 100000 + "]" * 100000,
}


@pytest.mark.parametrize("case", sorted(BAD))
def test_malformed_manifest_exit_3_no_traceback_no_overwrite(case, mocked, tmp_path, capsys):
    mix = _write_mix(tmp_path / "song.wav")
    out = tmp_path / "out"
    assert _cli(tmp_path, mix, "--out", out) == 0           # a previous good output
    before = _snapshot(out)
    mf = tmp_path / "m.json"
    v = BAD[case]
    mf.write_text(v if isinstance(v, str) else json.dumps(v), encoding="utf-8")
    capsys.readouterr()
    rc = _cli(tmp_path, mix, "--out", out, "--manifest", mf)
    err = capsys.readouterr().err
    assert rc == 3, err
    assert "Traceback" not in err and "매니페스트 오류" in err
    assert _snapshot(out) == before                         # never overwritten, never partially applied
    assert not list(tmp_path.glob(".out.partial-*"))


def test_every_problem_is_listed_and_shape_checked_before_any_work(mocked, tmp_path, capsys):
    mix = _write_mix(tmp_path / "song.wav")
    mf = tmp_path / "m.json"
    mf.write_text(json.dumps({"grid": {"tempo_bpm": "fast", "meter": "x/4"},
                              "lead": {"octave": [{"bars": [1, 2], "shift": 7}]}, "reviewed": [[1, 2]]}),
                  encoding="utf-8")
    rc = _cli(tmp_path, mix, "--out", tmp_path / "o", "--manifest", mf)
    err = capsys.readouterr().err
    assert rc == 3 and err.count("\n- ") >= 4
    assert mocked["separate"] == 0 and mocked["game"] == 0    # stopped before any stage ran
    assert not (tmp_path / "o").exists()


def test_range_problems_are_found_before_the_slow_stages(mocked, tmp_path, capsys):
    mix = _write_mix(tmp_path / "song.wav")
    mf = tmp_path / "m.json"
    mf.write_text(json.dumps({"lead": {"octave": [{"bars": [500, 510], "shift": -12}]},
                              "reviewed": [{"bars": [1, 999]}]}), encoding="utf-8")
    rc = _cli(tmp_path, mix, "--out", tmp_path / "o", "--manifest", mf)
    err = capsys.readouterr().err
    assert rc == 3 and "500-510" in err and "1-999" in err
    assert "drums" not in mocked["ear"] and "chords" not in mocked["ear"]   # grid-dependent stages never started


def test_non_audio_file_exit_2_message_only(tmp_path, capsys):
    f = tmp_path / "not_audio.mp3"
    f.write_text("this is not audio\n" * 50, encoding="utf-8")
    rc = _cli(tmp_path, f, "--out", tmp_path / "o")
    err = capsys.readouterr().err
    assert rc == 2 and "읽지 못했습니다" in err and "Traceback" not in err
    assert not (tmp_path / "o").exists()


def test_debug_shows_the_traceback(tmp_path):
    f = tmp_path / "not_audio.mp3"
    f.write_text("x" * 500, encoding="utf-8")
    with pytest.raises(DecodeError):
        cli.main([str(f), "--out", str(tmp_path / "o"), "--cache-dir", str(tmp_path / "c"), "--debug"])


def test_missing_file_unwritable_out_bad_options(mocked, tmp_path, capsys):
    mix = _write_mix(tmp_path / "song.wav")
    assert _cli(tmp_path, tmp_path / "nope.wav", "--out", tmp_path / "o") == 2
    assert _cli(tmp_path, tmp_path, "--out", tmp_path / "o") == 2                 # a folder, not a file
    blocker = tmp_path / "file.txt"
    blocker.write_text("x", encoding="utf-8")
    assert _cli(tmp_path, mix, "--out", blocker) == 2                            # --out is a file
    assert _cli(tmp_path, mix, "--out", blocker / "sub") == 2                    # cannot create a folder there
    assert _cli(tmp_path, mix, "--url", "https://example.invalid/x", "--out", tmp_path / "o") == 2   # both
    assert _cli(tmp_path, "--out", tmp_path / "o") == 2                          # neither
    assert _cli(tmp_path, mix, "--out", tmp_path / "o", "--section-bars", "0") == 2
    assert cli.main(["drop-stems", str(tmp_path / "nope.wav"), "--cache-dir", str(tmp_path / "c")]) == 2
    assert cli.main(["--manifest"]) == 2                                         # argparse usage error
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert mocked["separate"] == 0


def test_help_lists_exit_codes_and_subcommands(capsys):
    assert cli.main(["--help"]) == 0
    out = capsys.readouterr().out
    for s in ("fetch-models", "check-game", "drop-stems", "끝 코드", "--debug"):
        assert s in out
    for code in ("0 ", "1 ", "2 ", "3 "):
        assert f"\n  {code}" in out
    assert "corrected grid" in out                          # --manifest help agrees with the manifest docs


def test_silence_stops_early_with_exit_2_and_writes_nothing(mocked, tmp_path, capsys):
    f = tmp_path / "silence.wav"
    sf.write(str(f), np.zeros((30 * SR, 2), np.float32), SR)
    rc = _cli(tmp_path, f, "--out", tmp_path / "o")
    err = capsys.readouterr().err
    assert rc == 2 and "소리가 거의 없습니다" in err and "Traceback" not in err
    assert mocked["separate"] == 0 and not (tmp_path / "o").exists()


def test_grid_refuses_nonsense_instead_of_writing_it():
    with pytest.raises(GridError):
        build_grid([1.0, 1.5, 2.0], [1.0], [], 30.0)                                # three beats
    with pytest.raises(GridError):
        build_grid([0.5 + i * 0.05 for i in range(400)], [0.5 + i * 0.2 for i in range(100)], [], 30.0)  # 1200 BPM
    from punchstrip_draft import grid as G
    from punchstrip_draft.grid import Bar
    bars = [Bar(1, -1e5, -1e5 + 2, 16, 120, "4/4")]
    with pytest.raises(GridError, match="1마디의 자리를 녹음"):          # -1e5 is no time: it is not printed
        G.sanity(bars, [{"beat_sec": 0.5, "start": 0, "end": 30}], G.auto_meter(0.5, False, 4), 30.0)
    bars = [Bar(i + 1, i * 2.0, i * 2.0 + 2, 16, 120, "4/4") for i in range(100)]
    with pytest.raises(GridError, match="마디 수"):
        G.sanity(bars, [{"beat_sec": 0.5, "start": 0, "end": 30}], G.auto_meter(0.5, False, 4), 30.0)


def test_url_is_passed_after_a_separator(tmp_path):
    """The URL reaches yt-dlp as one argument after '--'; a 'URL' that starts with '-' is refused before yt-dlp runs."""
    from conftest import exe_stub
    from punchstrip_draft import fetch_url
    log = tmp_path / "argv.json"
    stub = exe_stub(tmp_path / "yt-dlp.exe", "import sys, json\n"
                    f"open({str(log)!r}, 'w').write(json.dumps(sys.argv[1:]))\nsys.exit(1)\n")
    with pytest.raises(InputError):
        fetch_url.fetch("--exec=calc", str(stub), tmp_path / "c")
    assert not log.exists()
    url = "https://example.invalid/watch?v=abc-_.~:@=+,;"
    with pytest.raises(Exception):
        fetch_url.fetch(url, str(stub), tmp_path / "c")
    argv = json.loads(log.read_text(encoding="utf-8"))
    assert argv[-2:] == ["--", url]


def test_manifest_messages_name_the_manifest_and_the_fix(mocked, tmp_path, capsys):
    mix = _write_mix(tmp_path / "song.wav")
    cases = {"tempo.json": ({"grid": {"tempo_bpm": 180}}, ["grid.meter", "겹박자"]),
             "absurd.json": ({"grid": {"tempo_fold": [{"bars": [1, 10 ** 30], "factor": 1}]}}, ["tempo_fold", "31자리"])}
    for name, (m, words) in cases.items():
        mf = tmp_path / name
        mf.write_text(json.dumps(m), encoding="utf-8")
        assert _cli(tmp_path, mix, "--out", tmp_path / "o", "--manifest", mf) == 3
        err = capsys.readouterr().err
        assert name in err and all(w in err for w in words), err
        assert "박을 제대로" not in err and "입력 문제" not in err          # never blamed on the audio


def test_manifest_problem_list_is_capped_and_size_is_limited(mocked, tmp_path, capsys):
    mix = _write_mix(tmp_path / "song.wav")
    mf = tmp_path / "many.json"
    mf.write_text(json.dumps({"lead": {"octave": [{"bars": [k, k], "shift": 7} for k in range(1, 301)]}}), encoding="utf-8")
    assert _cli(tmp_path, mix, "--out", tmp_path / "o", "--manifest", mf) == 3
    err = [x for x in capsys.readouterr().err.splitlines() if x.strip()]
    assert len(err) <= 52 and "250개 더" in err[-1]
    big = tmp_path / "big.json"
    big.write_text('{"note": "' + "x" * (2 << 20) + '"}', encoding="utf-8")
    assert _cli(tmp_path, mix, "--out", tmp_path / "o", "--manifest", big) == 3
    assert "너무 큽니다" in capsys.readouterr().err
    assert _cli(tmp_path, mix, "--out", tmp_path / "o", "--manifest", tmp_path) == 3       # a folder
    assert "폴더" in capsys.readouterr().err
