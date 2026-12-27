"""The whole pipeline on synthetic audio with every model stage mocked (no GPU, no weights, no GAME, no mabi-ear):
report schema, outputs, excerpts, cache reuse when a manifest changes, URL input with a stubbed yt-dlp, and the
error messages when GAME, mabi-ear or the weights are missing."""
import json
import sys
from pathlib import Path

import mido
import numpy as np
import pytest
import soundfile as sf

from conftest import SR, click_track, tone_seq
from punchstrip_draft import cli, models
from punchstrip_draft import pipeline as PL
from punchstrip_draft.config import Paths, SetupError, check_game, resolve

BPM = 120.0
Q = 60 / BPM
DUR = 64.0
BEATS = [0.5 + i * Q for i in range(int((DUR - 1) / Q))]
DOWN = BEATS[::4]
MEL = [(0.5 + i * Q, Q * 0.9, 64 + (i % 5)) for i in range(8, 64)]                 # a sung line, one note per beat
TWO = [(s, d, m + 4) for s, d, m in MEL if 20.0 <= s < 24.0]                        # a second voice a third above
BASS = [(0.5 + i * Q / 2, Q / 2 - 0.01, 40 + 5 * ((i // 16) % 2)) for i in range(int((DUR - 2) / (Q / 2)))]


def _write_mix(path):
    y = click_track(BEATS, DUR) + tone_seq(MEL, total=DUR) + tone_seq(TWO, total=DUR) + \
        tone_seq(BASS, total=DUR, decay=0.15)
    y = (0.5 * y / np.max(np.abs(y))).astype(np.float32)
    y = np.c_[y, y]
    y[-1, 1] += 2 / 32768                # one sample apart: a stereo recording, if only just (nothing is said of a mono one)
    sf.write(str(path), y, SR)
    return path


def _paths(tmp):
    model = tmp / "game" / "model.pt"
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_bytes(b"x")
    return Paths(models_dir=tmp / "models", cache_dir=tmp / "cache", game_dir=tmp / "game", game_model=model,
                 ear_python=Path(sys.executable), ear_pkg=tmp, yt_dlp=None)


@pytest.fixture
def mocked(monkeypatch, tmp_path):
    calls = {"separate": 0, "beats": 0, "game": 0, "ear": []}

    def separate(mix, d, model_name="htdemucs_ft", cpu=False, offline=True, shifts=2):
        calls["separate"] += 1
        n = int(DUR * 44100)
        sf.write(str(d / "drums.wav"), np.c_[click_track(BEATS, DUR, 44100)[:n]] * [1, 1], 44100)
        sf.write(str(d / "bass.wav"), np.c_[tone_seq(BASS, 44100, DUR, decay=0.15)[:n]] * [1, 1], 44100)
        sf.write(str(d / "vocals.wav"), np.c_[(tone_seq(MEL, 44100, DUR) + tone_seq(TWO, 44100, DUR))[:n]] * [1, 1],
                 44100)
        sf.write(str(d / "other.wav"), np.zeros((n, 2), np.float32), 44100)
        return {"model": model_name, "_meta": {"device": "mock"}}

    def beats(mix, cpu=False, checkpoint="final0"):
        calls["beats"] += 1
        return {"beats": BEATS, "downbeats": DOWN, "_meta": {"device": "mock"}}

    def run_game(py, game_dir, model, wav, d, seed=0, lang="ja", cpu=False, seg_threshold=None):
        calls["game"] += 1
        sh = 0.0 if seed == 0 else 0.01
        notes = [[s + sh, s + d0, float(m)] for s, d0, m in MEL]
        for k, (s, d0, m) in enumerate(TWO):              # the seeds disagree where two voices sing
            if seed == 1:
                notes = [n for n in notes if abs(n[0] - s) > 0.05] + [[s + 0.12, s + d0, float(m)]]
        return {"seed": seed, "notes": sorted(notes)}

    def run_ear(paths, croot, d, job):
        calls["ear"].append(job["task"])
        if job["task"] == "bass_raw":
            notes = [{"t0": s, "t1": s + d0, "pitch": m, "onset": True, "confidence": 0.8, "octave_ambiguous": False}
                     for s, d0, m in BASS]
            return {"notes": notes, "frames": {"hop_s": 256 / 22050, "voiced": [1] * int(DUR * 22050 / 256)}}
        if job["task"] == "drums":
            return {"hits": [[b, "kick" if i % 2 == 0 else "snare", 0.9] for i, b in enumerate(BEATS)] +
                    [[b + Q / 2, "closed_hat", 0.7] for b in BEATS]}
        if job["task"] == "chords":
            return {"chords": [[b, b + Q, "C", "maj", 0.8] for b in BEATS], "key": "C major", "errors": []}
        if job["task"] == "melody":
            return {"notes": [[s, s + d0, m + (3 if 20.0 <= s < 24.0 else 0), 0.5] for s, d0, m in MEL]}
        if job["task"] == "bass_detect":          # the optional bass detectors' signal tests: nothing found
            return {"attacks": [{"t": t, "pitch": None} for t, _ in job["cells"]],
                    "octave": [{"t0": a, "pitch": p, "lower": False} for a, _, p in job["notes"]],
                    "octave_reasons_interp": [[] for _ in job["notes"]]}
        if job["task"] == "stereo":               # nothing cancels between the channels
            nothing = {role: None for role in job["signals"]}
            return {"roles": nothing, "ask": {"loss_db": -job["ask_db"], "roles": dict(nothing), "unresolved_sec": {}, "whole": {}}}
        raise AssertionError(job["task"])

    monkeypatch.setattr(models, "separate", separate)
    monkeypatch.setattr(models, "beats", beats)
    import punchstrip_draft.game as G
    monkeypatch.setattr(G, "run_game", run_game)
    monkeypatch.setattr(PL, "run_ear", run_ear)
    monkeypatch.setattr(PL, "check_ear", lambda paths: (paths.ear_python, paths.ear_pkg))
    monkeypatch.setattr(PL, "check_game", lambda paths: (Path(sys.executable), paths.game_dir / "infer.py",
                                                         paths.game_model))
    return calls


def test_full_run_report_schema_and_outputs(mocked, tmp_path):
    mix = _write_mix(tmp_path / "song.wav")
    out = tmp_path / "out"
    R = PL.run(mix, out, _paths(tmp_path), PL.Options(quiet=True, n_excerpts=3))
    for f in ("roles.mid", "draft_report.json", "draft_report.md"):
        assert (out / f).exists()
    J = json.loads((out / "draft_report.json").read_text(encoding="utf-8"))
    assert J["schema"] == "punchstrip-draft/report-1"
    for k in ("input", "outputs", "grid", "roles", "headline", "sections", "questions", "excerpts", "manifest",
              "limits", "timing", "per_bar"):
        assert k in J
    assert J["headline"]["label"] in ("draft", "playable", "checked") and J["headline"]["rule"]
    assert J["grid"]["tempo_bpm"] == 120 and J["grid"]["meter"] == "4/4"
    for s in J["sections"]:
        # only the grid has a traffic light; the other roles carry unverified hints, never a green light
        assert set(s["lights"]) == {"grid"} and s["lights"]["grid"] in ("green", "yellow", "red")
        assert set(s["hints"]) == {"lead", "bass", "drums", "chords"}
        assert s["bars"][1] - s["bars"][0] + 1 in (4, 8) or s is J["sections"][-1]
    # no remains of harmony "detection" in the default output (it does not find harmony bars reliably)
    txt = json.dumps(J)
    assert "LEAD_TWO_VOICES" not in txt and "two_voice_bar" not in txt and "lead_two_voices" not in txt
    assert "harmony_rule" not in txt
    assert J["questions"][0]["kind"] == "two_voices_standing"
    assert all("downbeat_share" in s["grid_evidence"] for s in J["sections"])
    # excerpts: <= 4 files, 22.05 kHz mono
    assert 1 <= len(J["excerpts"]) <= 3
    for e in J["excerpts"]:
        info = sf.info(str(out / e["file"]))
        assert info.samplerate == 22050 and info.channels == 1 and info.duration <= 15
    m = mido.MidiFile(str(out / "roles.mid"))
    names = [next((x.name for x in t if x.type == "track_name"), "") for t in m.tracks]
    assert {"lead", "bass", "drums", "chord_hint"} <= set(names)
    assert not any(n.startswith("lead_alt") for n in names)          # only with --salience
    md = (out / "draft_report.md").read_text(encoding="utf-8")
    assert "판정" in md and "확인 안 된 힌트" in md and "예측하지 못했으므로" in md
    # bass: eighth notes on one pitch are kept (re-struck), not merged into long notes
    assert J["roles"]["bass"]["notes"] > 0.8 * len(BASS) - 5


def test_report_is_honest_about_two_voices(mocked, tmp_path):
    """Harmony passages are not detected (measured recall 0): every report says so, asks the standing question, never
    claims 'one voice', and writes the alternative voice only as an experimental, opt-in track."""
    from punchstrip_draft import report as RP
    mix = _write_mix(tmp_path / "song.wav")
    paths = _paths(tmp_path)
    R = PL.run(mix, tmp_path / "o", paths, PL.Options(quiet=True))
    md = (tmp_path / "o" / "draft_report.md").read_text(encoding="utf-8")
    assert R["questions"][0]["kind"] == "two_voices_standing"
    q = R["questions"][0]
    assert "0.95" in q["agent"] and "0.56" in q["agent"] and "lead.voice" in q["agent"] and "찾지 못합니다" in q["agent"]
    assert q["text"] in md and q["agent"] in md
    assert "one voice" not in " ".join(R["headline"]["reasons"]) and "mostly one voice" not in md
    assert not any("lead_alt에 다른 목소리 후보를 둡니다" in x for x in RP.LIMITS)
    assert any("찾지 못합니다" in x and "재현율 0" in x for x in R["limits"])
    assert R["roles"]["lead_alt"]["written"] is False
    R2 = PL.run(mix, tmp_path / "o2", paths, PL.Options(quiet=True, harmony_salience=True))
    names = [next((x.name for x in t if x.type == "track_name"), "") for t in mido.MidiFile(str(tmp_path / "o2" / "roles.mid")).tracks]
    assert "lead_alt_experimental" in names and "lead_alt" not in names
    assert R2["roles"]["lead_alt"]["written"] and R2["roles"]["lead_alt"]["experimental"]
    # with --salience the flags are there, named experimental (the two-voice passage: seeds and trackers disagree)
    flagged = R2["roles"]["lead"]["two_voice_bar_list_experimental"]
    assert flagged and all(10.0 <= R2["grid"]["bars"][b - 1]["start"] <= 24.5 for b in flagged)
    assert "two_voice_bar_list" not in R2["roles"]["lead"] and "lead_two_voices_experimental" in R2["per_bar"]
    # a reviewer's upper-voice choice still works without the experimental track
    from punchstrip_draft import manifest as MF
    m = MF.validate({"lead": {"voice": [{"bars": [1, 20], "use": "upper"}]}})
    R3 = PL.run(mix, tmp_path / "o3", paths, PL.Options(quiet=True, manifest=m))
    assert any("use upper voice" in x for x in R3["manifest"]["log"])
    assert not any(n.startswith("lead_alt") for n in [next((x.name for x in t if x.type == "track_name"), "")
                                                       for t in mido.MidiFile(str(tmp_path / "o3" / "roles.mid")).tracks])


def test_manifest_reruns_only_what_it_affects(mocked, tmp_path):
    mix = _write_mix(tmp_path / "song.wav")
    paths = _paths(tmp_path)
    PL.run(mix, tmp_path / "o1", paths, PL.Options(quiet=True))
    n_sep, n_game, n_ear = mocked["separate"], mocked["game"], len(mocked["ear"])
    # lead edit only: no stage runs again
    from punchstrip_draft import manifest as MF
    m1 = MF.validate({"lead": {"octave": [{"bars": [5, 8], "shift": -12}]}})
    R1 = PL.run(mix, tmp_path / "o2", paths, PL.Options(quiet=True, manifest=m1))
    assert (mocked["separate"], mocked["game"], len(mocked["ear"])) == (n_sep, n_game, n_ear)
    assert all(t["status"] == "cached" for t in R1["timing"] if t["stage"] != "total")
    assert any("octave -12" in x for x in R1["manifest"]["log"])
    # barline shift: grid-dependent mabi-ear stages run again, detection stages stay cached
    m2 = MF.validate({"grid": {"bar1_shift_beats": 1}})
    R2 = PL.run(mix, tmp_path / "o3", paths, PL.Options(quiet=True, manifest=m2))
    st = {t["stage"]: t["status"] for t in R2["timing"]}
    for s in ("decode", "separate", "beats", "game_s0", "game_s1", "bass_raw", "stem_feats"):
        assert st[s] == "cached"
    assert st["drums"] == "computed" and st["chords"] == "computed"
    assert mocked["separate"] == n_sep
    # 'checked' needs EVERY bar reviewed: all but one bar is not enough
    n = len(R1["grid"]["bars"])
    m4 = MF.validate({"reviewed": [{"bars": [1, n - 1]}]})
    R4 = PL.run(mix, tmp_path / "o5", paths, PL.Options(quiet=True, manifest=m4))
    assert R4["headline"]["label"] != "checked"
    m3 = MF.validate({"reviewed": [{"bars": [1, n // 2]}, {"bars": [n // 2 + 1, n]}]})
    R3 = PL.run(mix, tmp_path / "o4", paths, PL.Options(quiet=True, manifest=m3))
    assert R3["headline"]["label"] == "checked"


def test_missing_game_and_ear_messages(tmp_path):
    p = resolve(cache_dir=tmp_path / "c", game_dir=None, ear_pkg=tmp_path / "nothing", ear_python=tmp_path / "no.exe")
    p.game_dir = None
    with pytest.raises(SetupError, match="--game-dir"):
        check_game(p)
    p.game_dir = tmp_path / "GAME"
    with pytest.raises(SetupError, match="GAME"):
        check_game(p)
    from punchstrip_draft.config import check_ear
    with pytest.raises(SetupError, match="mabi-ear"):
        check_ear(p)
    mix = _write_mix(tmp_path / "song.wav")
    rc = cli.main([str(mix), "--out", str(tmp_path / "o"), "--game-dir", str(tmp_path / "GAME"),
                   "--cache-dir", str(tmp_path / "c")])
    assert rc == 2


def _fake_game(tmp, monkeypatch):
    import punchstrip_draft.config as CFG
    gd = tmp / "GAME"
    (gd / "_models" / "GAME-1.0-large").mkdir(parents=True)
    (gd / "infer.py").write_text("", encoding="utf-8")
    fake_checkpoint(gd / "_models" / "GAME-1.0-large" / "model.pt")
    monkeypatch.setattr(CFG, "game_python", lambda d: Path(sys.executable))
    return gd


def fake_checkpoint(path, size=6 * 2**20, data_pkl=True):
    """A file shaped like a PyTorch checkpoint (zip with model/data.pkl and a tensor file); nothing loadable."""
    import zipfile
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
        if data_pkl:
            z.writestr("model/data.pkl", b"not a pickle")
        z.writestr("model/data/0", bytes(size))
    return path


def test_check_game_really_imports(tmp_path, monkeypatch):
    """check_game runs GAME's python with an import probe; a missing piece is named, with the real fallback option."""
    from punchstrip_draft import config as CFG
    gd = _fake_game(tmp_path, monkeypatch)
    p = resolve(cache_dir=tmp_path / "c", game_dir=gd)
    with pytest.raises(SetupError) as e:
        CFG.check_game(p, modules=("json", "lightning_not_here_xyz"))
    assert "lightning_not_here_xyz" in str(e.value) and "--lead-tracker ear" in str(e.value)
    assert "--no-lead" not in str(e.value)
    assert "PyTorch" in CFG._probe_message("torch", "x") and "requirements.txt" in CFG._probe_message("lightning", "x")
    py, infer, model = CFG.check_game(p, modules=("json",))          # passes and is remembered
    assert model.name == "model.pt" and list((tmp_path / "c" / "_probe").glob("game-*.ok"))
    # what the real run probes: torch and GAME's own inference package
    assert "torch" in CFG.GAME_MODULES and "inference.api" in CFG.GAME_MODULES
    # an empty GAME folder (no lib/, no inference/): the default probe fails, naming a module
    with pytest.raises(SetupError, match="MISSING|불러오지|없습니다"):
        CFG.check_game(resolve(cache_dir=tmp_path / "c2", game_dir=gd))
    # CLI subcommand: exit 2 with the message
    assert cli.main(["check-game", "--game-dir", str(tmp_path / "nowhere"), "--cache-dir", str(tmp_path / "c3")]) == 2


def test_missing_game_message_names_real_option(tmp_path):
    from punchstrip_draft import config as CFG
    p = resolve(cache_dir=tmp_path / "c")
    p.game_dir = None
    with pytest.raises(SetupError) as e:
        CFG.check_game(p)
    assert "--lead-tracker ear" in str(e.value) and "--no-lead" not in str(e.value)
    import inspect
    assert "--no-lead" not in inspect.getsource(CFG)


def test_missing_weights_message(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    monkeypatch.setenv("TORCH_HOME", str(tmp_path / "torch"))
    with pytest.raises(SetupError, match="fetch-models"):
        models.separate(tmp_path / "x.wav", tmp_path, "htdemucs_ft")
    with pytest.raises(SetupError, match="fetch-models"):
        models.beats(tmp_path / "x.wav")


def _stub_ytdlp(tmp, name="yt-dlp.exe"):
    """A fake yt-dlp (a real .exe, see conftest.exe_stub): writes a 2 s WAV to the -o template (ext = wav)."""
    from conftest import exe_stub
    return exe_stub(tmp / name,
                    "import sys, numpy as np, soundfile as sf\n"
                    "a = sys.argv[1:]\n"
                    "o = a[a.index('-o') + 1].replace('%(ext)s', 'wav')\n"
                    "t = np.arange(44100 * 2) / 44100\n"
                    "sf.write(o, 0.2 * np.sin(2 * np.pi * 440 * t), 44100)\n")


def test_url_input_with_stubbed_ytdlp(tmp_path, monkeypatch, capsys):
    from conftest import exe_stub
    from punchstrip_draft import fetch_url
    stub = _stub_ytdlp(tmp_path)
    got = fetch_url.fetch("https://example.invalid/watch?v=test", str(stub), tmp_path / "cache")
    assert got.exists() and got.name == "audio.wav"
    # second call: from the cache, yt-dlp not run again
    exe_stub(stub, "import sys\nsys.exit(9)\n")
    assert fetch_url.fetch("https://example.invalid/watch?v=test", str(stub), tmp_path / "cache") == got
    # CLI: prints the one-sentence notice, then runs the pipeline on the fetched file
    (tmp_path / "s2").mkdir()
    stub2 = _stub_ytdlp(tmp_path / "s2")
    seen = {}
    monkeypatch.setattr(PL, "run", lambda audio, out, paths, opts: seen.setdefault("audio", audio))
    rc = cli.main(["--url", "https://example.invalid/other", "--out", str(tmp_path / "o"), "--yt-dlp", str(stub2),
                   "--cache-dir", str(tmp_path / "c2")])
    assert rc == 0 and Path(seen["audio"]).exists()
    assert "권리" in capsys.readouterr().out


def test_url_without_ytdlp_is_a_setup_error(tmp_path, monkeypatch):
    from punchstrip_draft import fetch_url
    with pytest.raises(SetupError, match="yt-dlp"):
        fetch_url.fetch("https://example.invalid/x", None, tmp_path)
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("YT_DLP", raising=False)
    rc = cli.main(["--url", "https://example.invalid/x", "--out", str(tmp_path / "o"), "--cache-dir", str(tmp_path)])
    assert rc == 2


@pytest.mark.e2e
def test_real_end_to_end_optional(tmp_path):
    """Real models (Demucs, Beat This, GAME, mabi-ear) on the synthetic song. Run with: pytest -m e2e. GAME and
    mabi-ear are found like a normal run (env GAME_DIR / MABIEAR_PKG / MABIEAR_PYTHON or local.json)."""
    from punchstrip_draft.config import check_ear
    p = resolve()
    try:
        check_game(p, probe=False)
        check_ear(p)
    except SetupError as e:
        pytest.skip(f"e2e needs GAME and mabi-ear configured: {e}")
    mix = _write_mix(tmp_path / "song.wav")
    rc = cli.main([str(mix), "--out", str(tmp_path / "out"), "--quiet", "--cache-dir", str(tmp_path / "cache")])
    assert rc == 0 and (tmp_path / "out" / "roles.mid").exists()


def test_game_without_singing_gives_no_notes(tmp_path):
    """GAME exits 0 and writes no CSV when its slicer hears no singing: that is 'no notes', not a failure."""
    from punchstrip_draft.game import run_game
    gd = tmp_path / "GAME"
    gd.mkdir()
    (gd / "infer.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
    r = run_game(Path(sys.executable), gd, tmp_path / "model.pt", tmp_path / "v.wav", tmp_path / "out")
    assert r["notes"] == []
    (gd / "infer.py").write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
    with pytest.raises(SetupError, match="exit 3"):
        run_game(Path(sys.executable), gd, tmp_path / "model.pt", tmp_path / "v.wav", tmp_path / "out2")


def test_manifest_tempo_fold_reaches_the_final_grid(mocked, tmp_path):
    from punchstrip_draft import manifest as MF
    mix = _write_mix(tmp_path / "song.wav")
    paths = _paths(tmp_path)
    R0 = PL.run(mix, tmp_path / "o0", paths, PL.Options(quiet=True))
    m = MF.validate({"grid": {"tempo_fold": [{"bars": [5, 12], "factor": 0.5}]}})
    R1 = PL.run(mix, tmp_path / "o1", paths, PL.Options(quiet=True, manifest=m))
    t0, t1 = R0["grid"]["bars"][4]["start"], R0["grid"]["bars"][11]["end"]
    inside = [b["end"] - b["start"] for b in R1["grid"]["bars"] if t0 + 0.1 <= b["start"] and b["end"] <= t1 - 0.1]
    assert inside and all(abs(x - 4.0) < 0.1 for x in inside)          # x0.5: half-speed bars, not folded back
    assert len(R1["grid"]["bars"]) < len(R0["grid"]["bars"])


def test_short_input_is_draft_and_asks_for_tempo_and_meter(mocked, tmp_path):
    mix = _write_mix(tmp_path / "song.wav")
    y, sr = sf.read(str(mix))
    short = tmp_path / "short.wav"
    sf.write(str(short), y[: int(40 * sr)], sr)
    R = PL.run(short, tmp_path / "o", _paths(tmp_path), PL.Options(quiet=True))
    assert R["headline"]["label"] == "draft"
    assert all(s["lights"]["grid"] != "green" for s in R["sections"])
    assert any(q["kind"] == "grid_evidence" for q in R["questions"])
    from punchstrip_draft import manifest as MF
    m = MF.validate({"grid": {"tempo_bpm": 120, "meter": "4/4"}})
    R2 = PL.run(short, tmp_path / "o2", _paths(tmp_path), PL.Options(quiet=True, manifest=m))
    assert not R2["grid"]["minimum_evidence"]["uncertain"] and R2["grid"]["minimum_evidence"]["settled_by_manifest"]


def test_manifest_bass_repeats_switch(mocked, tmp_path):
    from punchstrip_draft import manifest as MF
    mix = _write_mix(tmp_path / "song.wav")
    paths = _paths(tmp_path)
    R0 = PL.run(mix, tmp_path / "o0", paths, PL.Options(quiet=True))
    n = len(R0["grid"]["bars"])
    m = MF.validate({"bass": {"repeats": [{"bars": [1, n], "mode": "merge"}]}})
    R1 = PL.run(mix, tmp_path / "o1", paths, PL.Options(quiet=True, manifest=m))
    assert R1["roles"]["bass"]["notes"] < 0.7 * R0["roles"]["bass"]["notes"]
    assert any("repeats merge" in x for x in R1["manifest"]["log"])
    assert all(t["status"] == "cached" for t in R1["timing"] if t["stage"] != "total")   # assembly only
