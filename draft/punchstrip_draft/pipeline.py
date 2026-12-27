"""The whole run: decode -> separate -> (beats | GAME | bass pYIN | stem features) -> grid -> (drums | chords |
second melody tracker | two-pitch salience | where left and right cancel) -> assembly (roles.mid,
draft_report.json/.md, excerpts/).

Stages before the grid do not depend on it, so a manifest that changes the grid re-runs only the grid, the
grid-dependent mabi-ear tools (drums phase, chords, second tracker, channel check) and the assembly. Lead/bass edits
re-run only the assembly. Independent stages run in parallel (GPU models in this process, mabi-ear and GAME as
subprocesses).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import __version__
from . import audio as A
from . import bass as BASS
from . import chords as CH
from . import detectors as DET
from . import drums as DR
from . import features as FE
from . import lead as LEAD
from . import manifest as MF
from . import midi_out
from . import report as RP
from .cache import (CacheStageError, SongCache, clear_hint, finite_positive, is_link, jsave, key_of, plain_result,
                    remove_tree, sha256_file, write_text_new)
from .config import InputError, OutputError, Paths, SetupError, WorkerError, check_ear, check_game
from .grid import onset_times
from .notes import pname

WORKER = Path(__file__).resolve().parent / "ear_worker.py"
SEP_MODEL = "htdemucs_ft"
VOCAL_MIN_SHARE = 0.15
ALT_TRACK = "lead_alt_experimental"


@dataclass
class Options:
    cpu: bool = False
    lang: str = "ja"
    lead: str = "game"                 # game | ear (mabi-ear tracker, when GAME is not installed)
    harmony_salience: bool = False      # two-pitch test as flag evidence (experimental; always computed)
    bass_mode: str = "split"           # split | merge | none
    drums_normalise: bool = False
    drums_ghosts: bool = False         # write ghost-note hits on the snare key (off: they cost snare accuracy)
    drums_snare: str = "prior"         # prior (kick-click and learned-backbeat filter) | all (every snare hit)
    drums_side_stick: str = "confident"  # confident (only a learned groove) | all | none
    lead_snap: str = "off"             # off | key | key+chord: GAME pitches that sit between two semitones
    try_detectors: tuple = DET.DEFAULT_ON  # final selection after --try and --no-try
    section_bars: int | None = None
    n_excerpts: int = 4
    manifest: dict = field(default_factory=dict)
    seeds: tuple = (0, 1)
    shifts: int | None = None          # Demucs shifts; None = 2 on GPU, 1 on CPU
    quiet: bool = False
    debug: bool = False                # print a failed worker's own output too


def say(opts: Options, msg: str):
    if not opts.quiet:
        print(msg, flush=True)


def warn(msg: str):
    print(f"알림: {msg}", file=sys.stderr, flush=True)


def run_ear(paths: Paths, cache_root: Path, d: Path, job: dict) -> dict:
    """One mabi-ear task in mabi-ear's own python. A failure raises WorkerError with one plain line; the worker's
    output goes to worker_log.txt in the stage folder (shown with --debug)."""
    py, pkg = check_ear(paths)
    # The numerical libraries' own caches (numba, librosa) can hold pickled code, so they live with the installed
    # mabi-ear package (the same <analysis>\.cache its MCP launcher uses), never in this tool's data cache, which
    # somebody else may have prepared. The worker uses a new temporary folder when that one is not writable.
    job = dict(job, pkg=str(pkg), cache=str(Path(pkg) / ".cache"), work=str(d))
    jp, op = d / "job.json", d / "worker_out.json"
    jsave(jp, job, indent=None)
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        env.setdefault(k, "1")
    try:
        # -I: isolated (no PYTHON* variables, no user site, neither the script's nor the current folder on
        # sys.path). The working folder is the stage folder, new and empty: nothing is looked up in the caller's.
        p = subprocess.run([str(py), "-I", "-B", "-X", "utf8", "-W", "ignore", str(WORKER), str(jp), str(op)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=str(d))
        rc, out, err = p.returncode, p.stdout or "", p.stderr or ""
    except OSError as e:
        rc, out, err = -1, "", f"{type(e).__name__}: {e}"
    if rc != 0 or not op.exists():
        log = d / "worker_log.txt"
        write_text_new(log, out + "\n---\n" + err)
        last = next((x.strip() for x in reversed(err.strip().splitlines()) if x.strip()), "")
        kind = last.split(":", 1)[0] if ":" in last else last
        raise WorkerError(f"mabi-ear 작업 '{job['task']}'이(가) 실패했습니다({kind[:60] or f'exit {rc}'})",
                          log=log, tail=err.strip()[-3000:])
    res = json.loads(op.read_text(encoding="utf-8"))
    op.unlink()
    return res


def ear_fingerprint(pkg) -> str:
    """Short hash of the mabi-ear code a worker runs (every mabiear/*.py, its version line included, and
    ear_worker.py). It is part of the cache key of every mabi-ear stage, so a result computed with one mabi-ear (or a
    stage that an older mabi-ear could not run) is never reused after mabi-ear changes."""
    import hashlib
    h = hashlib.sha1()
    files = sorted((Path(pkg) / "mabiear").glob("*.py")) if pkg else []
    for f in files + [WORKER]:
        try:
            h.update(f.name.encode("utf-8") + b"\0" + f.read_bytes() + b"\0")
        except OSError:
            h.update(f.name.encode("utf-8") + b"\0-\0")
    return h.hexdigest()[:12]


# mabi-ear stages a run can do without: the role they give is left out and the report says so
SKIPPABLE = {"bass_raw": "bass", "drums": "drums", "chords": "chord_hint", "melody_vocals": "lead (second tracker)",
             "melody_other": "lead"}


def _main_segment(grid):
    segs = grid.segments
    dur = max(s["end"] for s in segs)
    m = max(segs, key=lambda s: min(s["end"], dur) - max(s["start"], 0.0))
    first = min(max(0.0, s["first_downbeat"]) for s in segs)
    # first downbeat must be >= 0 for the tools: move it forward by whole bars
    bar = grid.meter.bpb * m["beat_sec"]
    while first < 0:
        first += bar
    return {"bpm_quarter": m["bpm_quarter"], "first_downbeat": round(first, 4), "ts": grid.meter.ts}


def _tool_segments(grid):
    out = []
    for s in grid.segments:
        bar = grid.meter.bpb * s["beat_sec"]
        fd = s["first_downbeat"]
        while fd < max(0.0, s["start"]):
            fd += bar
        out.append({"start": s["start"], "end": s["end"], "bpm_quarter": s["bpm_quarter"],
                    "first_downbeat": round(fd, 4), "ts": grid.meter.ts})
    return out


# what a cached stage result can break without being caught by its own check
CACHE_SUSPECT = (TypeError, KeyError, IndexError, AttributeError, ValueError, OverflowError, ZeroDivisionError)


def _name_cancellation(e: Exception, mix: Path | None) -> None:
    """A run that passed the input checks and stops for want of sound or beats: when the channels of the input cancel,
    its message says so. A problem while measuring never hides the message itself."""
    try:
        note = A.cancel_note(mix) if mix is not None else None
    except (OSError, RuntimeError, ValueError):
        return
    if note:                                       # the command line puts the full stop after a WorkerError itself
        e.args = (f"{e}. {note}" if isinstance(e, WorkerError) else f"{e} {note}.",)


def run(audio_path: Path, out_dir: Path, paths: Paths, opts: Options) -> dict:
    """One recording -> outputs in out_dir. An unexpected error while at least one stage came from the cache is
    reported as a damaged cache entry of this recording, with the folder to delete (CacheStageError, exit 2)."""
    box: dict = {}
    try:
        return _run(audio_path, out_dir, paths, opts, box)
    except (InputError, WorkerError) as e:
        _name_cancellation(e, box.get("mix"))
        raise
    except CACHE_SUSPECT as e:
        cache = box.get("cache")
        from .manifest import ManifestError
        if (cache is None or isinstance(e, ManifestError) or not any(t.get("status") == "cached" for t in cache.log)
                or opts.debug):
            raise
        raise CacheStageError(f"캐시에서 읽은 중간 결과가 서로 맞지 않습니다({type(e).__name__}). 다른 곳에서 가져왔거나 "
                              "손상된 캐시일 수 있습니다. " + clear_hint(cache.song_id)
                              + " --debug를 붙이면 자세한 내용을 보여 줍니다.") from e


def _decode_ok(d: Path, res) -> str | None:
    """A cached decode must describe its own mix.wav: a forged duration (1e9 s) would keep the grid stages running for hours."""
    if not isinstance(res, dict) or not finite_positive(res.get("duration")):
        return "duration"
    try:
        import soundfile as sf
        info = sf.info(str(d / "mix.wav"))
    except Exception:  # noqa: BLE001  (any unreadable mix.wav: compute again)
        return "mix.wav"
    if info.samplerate != A.SR or abs(info.frames / info.samplerate - res["duration"]) > 0.01:
        return "duration does not match mix.wav"
    return None


def _tone_ok(n: int):
    """The check of a cached tone_changes result: two numbers or None for each of the n raw bass notes."""
    def check(d: Path, res) -> str | None:
        ch = res.get("changes") if isinstance(res, dict) else None
        fits = isinstance(ch, list) and len(ch) == n and all(
            c is None or isinstance(c, list) and len(c) == 2 and all(type(v) in (int, float) for v in c) for c in ch)
        return None if fits else "changes"
    return check


def _chords_ok(d: Path, res) -> str | None:
    """A cached chord result with nothing in it but errors is a failed stage: compute it again."""
    bad = plain_result(d, res)
    if bad or not res:
        return bad
    errors = res.get("errors") or []
    if errors and not res.get("chords"):
        return "failed for every segment"
    return None if all(isinstance(e, dict) for e in errors) else "errors without their segment"


def _stereo_ok(d: Path, res) -> str | None:
    """The bar ranges of every role the cached stereo result has. A role it lacks is reported as not measured."""
    bad = plain_result(d, res)
    if bad:
        return bad
    if not isinstance(res, dict) or not isinstance(res.get("roles"), dict):       # no result.json at all: None
        return "no roles"
    ask = res.get("ask")
    if not isinstance(ask, dict) or not all(isinstance(ask.get(k), dict) for k in ("roles", "unresolved_sec", "whole")):
        return "no second limit"
    if not all(isinstance(at, list) and all(isinstance(r, list) and len(r) == 2 and all(type(t) in (int, float) for t in r) for r in at)
               for at in ask["unresolved_sec"].values()):
        return "seconds"
    if not all(isinstance(x := ask["whole"].get(role), dict) and type(x.get("affected_pct_exact")) in (int, float)
               for role, at in ask["unresolved_sec"].items() if at):
        return "seconds without their share"
    for x in [*res["roles"].values(), *ask["roles"].values()]:
        at = x.get("measures_at") if isinstance(x, dict) else [] if x is None else None
        if not isinstance(at, list) or not all(isinstance(r, list) and len(r) == 2 and all(type(n) is int for n in r)
                                               and 1 <= r[0] <= r[1] for r in at):
            return "bar ranges"
    return None


def _one_channel(mix: Path, block: int = 10 * A.SR) -> bool:
    """Do both channels of the decode hold the same samples (a mono recording)?"""
    import soundfile as sf
    return all(np.array_equal(y[:, 0], y[:, -1])
               for y in sf.blocks(str(mix), blocksize=block, dtype="float32", always_2d=True))


def _run(audio_path: Path, out_dir: Path, paths: Paths, opts: Options, box: dict) -> dict:
    t_start = time.perf_counter()
    audio_path = Path(audio_path)
    if not audio_path.exists():
        raise SetupError(f"입력 파일이 없습니다: {audio_path}")
    out_dir = Path(out_dir)            # created only when the outputs are complete (see _publish)
    os.environ.update({k: v for k, v in paths.model_env().items()})
    clean_stale_staging(out_dir)
    sha = sha256_file(audio_path)
    cache = SongCache(paths.cache_dir, sha[:16])
    box["cache"] = cache
    croot = Path(paths.cache_dir)
    skipped: list[dict] = []

    def soft(stage: str, fn, empty):
        """Run a skippable mabi-ear stage; on a worker failure go on without its role and say so."""
        try:
            return fn()
        except WorkerError as e:
            skipped.append({"stage": stage, "role": SKIPPABLE[stage], "reason": str(e)})
            warn(f"{e}. {SKIPPABLE[stage]} 없이 계속합니다. {e.hint()}")
            if opts.debug and e.tail:
                print(e.tail, file=sys.stderr)
            return {**empty, "problem": str(e)}
    # 1. decode
    k_dec = key_of("decode", 1)
    say(opts, "[1/6] 디코드")
    d_dec, r_dec = cache.run("decode", k_dec, lambda d: _decode(audio_path, d), check=_decode_ok)
    mix = d_dec / "mix.wav"
    duration = r_dec["duration"]
    loud = A.loudness(mix)
    if loud["peak_dbfs"] < A.SILENT_PEAK_DB or loud["active_sec"] < 3.0:
        peak = "디지털 무음" if loud["peak_dbfs"] <= -200 else f"최고 {loud['peak_dbfs']} dBFS"
        raise InputError(f"'{audio_path.name}'에 들리는 소리가 거의 없습니다({peak}, -50 dBFS를 넘는 "
                         f"시간 {loud['active_sec']}초). 음악 파일인지 확인하세요. 아무것도 쓰지 않았습니다.")
    box["mix"] = mix                    # there is sound: a later stop may be for channels that cancel
    # Decided here, once. What the stems of a mono recording differ left and right comes from the separation, so nothing in
    # the report of such a run speaks of two channels, whatever a tool says of a stem (`_stereo`, `stereo`, `mean_loss`).
    mono = _one_channel(mix)
    info = cache.run("input_info", key_of("input_info", k_dec, 3), lambda d: {
        "sample_rate": A.input_rate(audio_path), "bandwidth_hz": round(A.bandwidth_hz(mix))})[1]
    # the input is usable: now the tools (fail with the fix before minutes of work)
    if opts.lead == "game":
        game_py, _, game_model = check_game(paths)
    check_ear(paths)
    k_ear = ear_fingerprint(paths.ear_pkg)

    # 2. separation (GPU if present)
    shifts = opts.shifts or (1 if opts.cpu or not _gpu() else 2)
    # A recording whose channels cancel is scaled differently than by earlier builds: stems those left for it can be
    # flat, so it has a key of its own. Every other recording keeps its key and its stems.
    k_sep = key_of("separate", k_dec, SEP_MODEL, shifts, *(["pooled scale"] if A.mean_is_gone(mix) else []))
    say(opts, f"[2/6] 분리 (Demucs htdemucs_ft, shifts {shifts})")

    def _sep(d):
        from .models import separate
        return separate(mix, d, SEP_MODEL, cpu=opts.cpu, shifts=shifts)
    d_sep, _ = cache.run("separate", k_sep, _sep, {"model": SEP_MODEL, "shifts": shifts})
    stems = {s: d_sep / f"{s}.wav" for s in ("drums", "bass", "other", "vocals")}
    for s, p in stems.items():
        if not p.exists():   # stems were dropped after an earlier run: separate again
            d_sep, _ = cache.run("separate", k_sep, _sep, {"model": SEP_MODEL, "shifts": shifts}, force=True)
            break

    # 3. grid-independent detection, in parallel
    say(opts, "[3/6] 박 · 노래 음표 · 베이스 음높이 · 스템 특징 (병렬)")
    k_beats = key_of("beats", k_dec, "final0")
    k_feats = key_of("stem_feats", k_sep, 2)
    k_bass = key_of("bass_raw", k_sep, 23, 71, k_ear)

    def _beats():
        from .models import beats
        return cache.run("beats", k_beats, lambda d: beats(mix, cpu=opts.cpu))[1]

    def _feats():
        return cache.run("stem_feats", k_feats, lambda d: FE.stem_feats(stems, mix))[1]

    def _bass():
        raw = soft("bass_raw", lambda: cache.run("bass_raw", k_bass, lambda d: run_ear(
            paths, croot, d, {"task": "bass_raw", "bass": str(stems["bass"])}))[1],
            {"notes": [], "frames": {}, "skipped": True})
        if raw["notes"]:
            ch = cache.run("bass_tone", key_of("bass_tone", k_bass, 3), lambda d: {"changes": FE.tone_changes(
                A.read_mono(stems["bass"], FE.SR)[0], raw["notes"])}, check=_tone_ok(len(raw["notes"])))[1]["changes"]
            raw = {**raw, "notes": [{**n, "tone_change": c} for n, c in zip(raw["notes"], ch)]}
        return raw

    def _game():
        res = {}
        if opts.lead != "game":
            return res
        from .game import run_game
        for seed in opts.seeds:
            k = key_of("game", k_sep, seed, opts.lang, str(game_model.name), game_model.stat().st_size)
            res[seed] = cache.run(f"game_s{seed}", k, lambda d, s=seed: run_game(
                game_py, paths.game_dir, game_model, stems["vocals"], d, seed=s, lang=opts.lang, cpu=opts.cpu),
                {"seed": seed, "lang": opts.lang})[1]
        return res

    # torch and librosa's libraries both ask Python for these when they are first imported. Python 3.11 fills them in on the
    # first call without a lock, and a second thread that asks meanwhile gets None: torch's import then fails. A run reaches
    # this point without torch when the stems come from the cache.
    sysconfig.get_config_vars()
    with ThreadPoolExecutor(max_workers=4) as ex:
        f_beats, f_feats, f_bass, f_game = ex.submit(_beats), ex.submit(_feats), ex.submit(_bass), ex.submit(_game)
        bt, feats, bass_raw, games = f_beats.result(), f_feats.result(), f_bass.result(), f_game.result()

    # 4. grid (base = automatic; corrected = with the manifest's grid part)
    say(opts, "[4/6] 격자")
    k_gin = key_of("grid_in", k_beats, k_sep, 2)

    def _onsets(d):
        y = A.load_mono(stems["drums"], 22050)
        return {"onsets": [round(float(x), 4) for x in onset_times(y, 22050)]}
    on = cache.run("drum_onsets", key_of("drum_onsets", k_sep), _onsets)[1]["onsets"]
    base = MF.automatic_grid(opts.manifest, bt["beats"], bt["downbeats"], on, duration)
    gpart = MF.grid_part(opts.manifest)
    grid = MF.corrected_grid(opts.manifest, base, bt["beats"], bt["downbeats"], on, duration) if gpart else base
    if opts.manifest and not gpart:
        MF.check_ranges(opts.manifest, base, grid)        # every problem at once, before any work or output
    idle_mf = MF.no_effect(opts.manifest, grid) if gpart else []                 # from here on as if these were not written
    gpart = MF.grid_part(MF.in_effect(opts.manifest, grid)) if gpart else gpart
    evidence = RP.grid_evidence(duration, grid, gpart, info)
    k_grid = key_of("grid", k_gin, MF.grid_key({"grid": gpart}), [(b.start, b.end) for b in grid.bars][:3],
                    len(grid.bars), grid.segments)

    # 5. grid-dependent mabi-ear tools + salience, in parallel
    say(opts, "[5/6] 드럼 · 화음 · 두 번째 멜로디 추적 · 두 음 검사 (병렬)")
    main = _main_segment(grid)
    vp = FE.vocal_presence(feats)
    instrumental = vp["active_share"] < VOCAL_MIN_SHARE
    k_main = key_of(main)

    def _drums():
        k = key_of("drums", k_sep, k_main, k_ear)
        return soft("drums", lambda: cache.run("drums", k, lambda d: run_ear(paths, croot, d, {
            "task": "drums", "drums": str(stems["drums"]), "bpm": main["bpm_quarter"], "first": main["first_downbeat"],
            "ts": main["ts"]}))[1], {"hits": [], "tempo_check": None, "skipped": True})

    def _chords():
        segs = _tool_segments(grid)
        k = key_of("chords", k_sep, segs, k_ear)
        return soft("chords", lambda: cache.run("chords", k, lambda d: run_ear(paths, croot, d, {
            "task": "chords", "paths": [str(stems["other"])], "bass": str(stems["bass"]), "segments": segs}),
            check=_chords_ok)[1],
            {"chords": [], "key": None, "errors": [], "skipped": True})

    def _melody(stem):
        k = key_of("melody", k_sep, k_main, stem, k_ear)
        return soft(f"melody_{stem}", lambda: cache.run(f"melody_{stem}", k, lambda d: run_ear(paths, croot, d, {
            "task": "melody", "vocals": str(stems[stem]), "bpm": main["bpm_quarter"], "first": main["first_downbeat"],
            "ts": main["ts"], "method": "auto"}))[1], {"notes": [], "skipped": True})

    g0rows = LEAD.clean(games[0]["notes"]) if 0 in games else None

    def _sal():
        if not g0rows:
            return None
        k = key_of("salience", k_sep, key_of(g0rows), 1)

        def f(d):
            C, hop = FE.vocal_cqt(stems["vocals"])
            return {"notes": FE.salience_notes(C, hop, g0rows)}
        return cache.run("salience", k, f)[1]["notes"]

    def _tracker():
        """The second tracker, then GAME's finer cut for the list of other readings (lead.alternatives), which needs
        both: without a tracker reading, or on an instrumental, GAME does not run again. It starts after the tracker,
        beside mabi-ear's tools (all on the CPU) and after the two GAME runs and the beat model of step 3, so one GAME
        at a time is on the GPU. A failure costs the list, not the run."""
        m = _melody("vocals")
        if (DET.ALTERNATIVES not in opts.try_detectors or opts.lead != "game" or instrumental or m.get("skipped")
                or not m["notes"] or not games[0]["notes"]):
            return m, None
        from .game import FINE_SEG_THRESHOLD, run_game
        k = key_of("game_fine", k_sep, 0, opts.lang, str(game_model.name), game_model.stat().st_size,
                   FINE_SEG_THRESHOLD)
        try:
            return m, cache.run("game_fine", k, lambda d: run_game(
                game_py, paths.game_dir, game_model, stems["vocals"], d, seed=0, lang=opts.lang, cpu=opts.cpu,
                seg_threshold=FINE_SEG_THRESHOLD),
                {"seed": 0, "lang": opts.lang, "seg_threshold": FINE_SEG_THRESHOLD})[1]
        except WorkerError as e:
            warn(f"GAME을 한 번 더 돌리지 못해, 멜로디가 다르게 들린 곳의 목록 없이 계속합니다. {e.hint()}")
            if opts.debug and e.tail:
                print(e.tail, file=sys.stderr)
            return m, {"problem": "GAME을 한 번 더 돌리지 못했습니다"}

    det_problem: list[str] = []
    role_stem = {"lead": "other" if instrumental else "vocals", "bass": "bass", "chords": "other"}

    def _stereo():
        """Where the average of left and right that the trackers (GAME and mabi-ear's) listen to loses part of a role's
        stem. Measured on this grid's own bars, not taken from the tools' replies: the bass entry point names seconds
        only, and the others count in one fixed grid that leaves these bars after an odd bar or a tempo change. A failure costs
        the notice only; it is no skipped role."""
        if mono:
            return {"roles": dict.fromkeys(role_stem), "ask": {"roles": dict.fromkeys(role_stem)}}
        bars = [[b.n, round(max(0.0, b.start), 4), round(min(b.end, duration), 4)] for b in grid.bars]
        try:
            return cache.run("stereo", key_of("stereo", k_sep, role_stem, bars, k_ear, RP.STEREO_ASK_DB), lambda d: run_ear(
                paths, croot, d, {"task": "stereo", "bars": bars, "ask_db": RP.STEREO_ASK_DB, "seconds": ["bass"],
                                  "signals": {r: str(stems[s]) for r, s in role_stem.items()}}), check=_stereo_ok)[1]
        except WorkerError as e:
            warn(f"{e}. 왼쪽과 오른쪽 소리가 서로 지워지는 곳은 재지 못한 채 계속합니다. {e.hint()}")
            if opts.debug and e.tail:
                print(e.tail, file=sys.stderr)
            return {"problem": str(e)}

    def _bass_detect():
        """Signal tests of the bass detectors on this grid (always run: they also give the report's suggestion when
        --no-try switched a detector off). A failure never stops the run nor counts as a skipped role."""
        if bass_raw.get("skipped"):
            det_problem.append(bass_raw.get("problem") or "베이스 음높이 분석을 건너뛰었습니다")
            return None
        # A loud, unpitched stem is precisely where the attack detector can help.
        # Only skip an empty track when its entire envelope is at the features._db floor.
        if not bass_raw["notes"] and max(feats["bass_env_db"], default=-120) <= -120:
            det_problem.append("베이스 대역이 무음입니다")
            return None
        cells = BASS.cells_of(grid)
        notes = BASS.stage_spans(bass_raw["notes"])
        k = key_of("bass_detect", k_sep, k_bass, key_of(cells), key_of(notes), k_ear)
        try:
            return cache.run("bass_detect", k, lambda d: run_ear(paths, croot, d, {
                "task": "bass_detect", "bass": str(stems["bass"]), "cells": cells, "notes": notes}))[1]
        except WorkerError as e:
            det_problem.append(str(e))
            if any(x in opts.try_detectors for x in DET.BASS):
                warn(f"{e}. 베이스 검출기 없이 계속합니다. {e.hint()}")
            return None

    with ThreadPoolExecutor(max_workers=4) as ex:
        f_d, f_c, f_s = ex.submit(_drums), ex.submit(_chords), ex.submit(_sal)
        f_m = ex.submit(_tracker)
        f_o = ex.submit(_melody, "other") if (instrumental or opts.lead == "ear") else None
        f_b = ex.submit(_bass_detect)
        f_st = ex.submit(_stereo)
        dr, ch, sal, (mel, fine) = f_d.result(), f_c.result(), f_s.result(), f_m.result()
        mel_other = f_o.result() if f_o else None
        bdet = f_b.result()
        heard = f_st.result()
    # The results whose notes are written. GAME says nothing of the channels: it reads the mean of the vocal stem.
    read = {"lead": mel_other if instrumental else mel if opts.lead == "ear" else {}, "bass": bass_raw, "chords": ch}
    said = {r: (None, None) if mono else (x.get("stereo_handled"), x.get("stereo")) for r, x in read.items()}
    stereo = {r: RP.stereo_role(heard, r, s, grid, duration, bool(read[r].get("skipped")), *said[r])
              for r, s in role_stem.items()}
    mean_loss = 0.0 if mono else A.mean_loss_db(mix)

    # 6. assembly
    say(opts, "[6/6] 조립 (roles.mid, 보고서, 발췌)")
    log_mf = MF.applied(MF.in_effect(opts.manifest, grid) if idle_mf else opts.manifest) if opts.manifest else []
    if instrumental:
        lead_rows = [[a, b, p] for a, b, p, *_ in mel_other["notes"]]
        lead_src = "most salient non-vocal line (mabi-ear stem_melody_notes on the 'other' stem): weak vocal stem"
    elif opts.lead == "game":
        lead_rows = games[0]["notes"]
        lead_src = "GAME on the vocal stem (seed 0), octave as sung"
    else:
        lead_rows = [[a, b, p] for a, b, p, *_ in mel["notes"]]
        lead_src = "mabi-ear stem_melody_notes on the vocal stem (GAME not used)"
    snap_rows, snap_info = lead_rows, None
    if opts.lead_snap != "off" and not instrumental and opts.lead == "game":
        snap_rows, snap_info = LEAD.snap_ambiguous(lead_rows, ch.get("key"), ch.get("chords"), opts.lead_snap)
    lead_notes = LEAD.build(grid, snap_rows)
    # a second opinion on GAME's reading of a voice; with --lead-tracker ear the tracker itself is the lead
    second = mel["notes"] if opts.lead == "game" and not (instrumental or mel.get("skipped")) else None
    replaced = (opts.manifest.get("lead") or {}).get("replace") or []
    muted = MF.muted_bars(opts.manifest)
    lead_notes, lead_low, lead_det = LEAD.apply_detectors(
        grid, lead_notes, second, opts.try_detectors, replaced, (opts.manifest.get("lead") or {}).get("drop"), muted)
    g0 = LEAD.clean(lead_rows)
    g1 = LEAD.clean(games[1]["notes"]) if (opts.lead == "game" and 1 in games and not instrumental) else None
    sig = LEAD.bar_signals(grid, g0, g1, mel["notes"] if not (instrumental or mel.get("skipped")) else None,
                           sal if (sal is not None and not instrumental) else None)
    hflags = LEAD.harmony_flags(sig, use_salience=opts.harmony_salience)
    have_sal = sal is not None and not instrumental
    # lead_alt_experimental: only with --salience (the two-pitch test does not find harmony bars reliably)
    alt = LEAD.alt_notes(grid, g0, sal, hflags) if (have_sal and opts.harmony_salience) else []
    # the manifest's upper/lower voice choice: second-pitch candidates in the bars the reviewer named
    vflags = MF.voice_bar_flags(opts.manifest, grid)
    alt_mf = LEAD.alt_notes(grid, g0, sal, vflags) if (have_sal and any(vflags)) else []
    before = [(n, n.pitch, n.sec, n.sec_end) for n in lead_notes]
    lead_notes, lg = MF.apply_notes(opts.manifest, "lead", lead_notes, grid, alt_mf)
    lead_notes = midi_out.written(lead_notes)          # an octave shift can leave what a MIDI file can hold
    log_mf += lg
    kept = {id(n) for n in lead_notes}                 # the octave question speaks of the lead as written
    edited = [n for n, pitch, *_ in before if id(n) not in kept or n.pitch != pitch]
    sig_written = LEAD.without_dropped(grid, sig, lead_notes, lead_low + edited)
    jumps = LEAD.octave_jumps(sig_written)
    other = None                       # where another reading of the sung line exists: listed, never written
    if fine is not None:
        other = {"problem": fine["problem"]} if "problem" in fine else {"entries": [e for e in LEAD.alternatives(
            grid, lead_notes, g0, second, fine["notes"], before, LEAD.reviewed_ids(grid, lead_notes, replaced))
            if e["bar"] not in muted]}

    level = np.asarray(feats["bass_env_db"], float)
    rep = [(*grid.bar_span(*x["bars"]), x["mode"]) for x in (opts.manifest.get("bass") or {}).get("repeats") or []]
    bass_notes, bass_info = BASS.build(grid, bass_raw, level, feats["bass_env_hop_s"], mode=opts.bass_mode,
                                       overrides=rep)
    vflags = BASS.bar_flags(grid, bass_notes, bass_raw, None if bass_raw.get("skipped") else feats)
    bass_notes, bass_det = BASS.apply_detectors(grid, bass_notes, bass_raw, bdet,
                                                [d["voiced_share"] for d in vflags], opts.try_detectors)
    if det_problem:
        bass_det["problem"] = det_problem[0][:300]
    if rep:
        log_mf += [f"bass bars {x['bars'][0]}-{x['bars'][1]}: repeats {x['mode']}"
                   for x in opts.manifest["bass"]["repeats"]]
    bass_notes, lg = MF.apply_notes(opts.manifest, "bass", bass_notes, grid)
    bass_notes = midi_out.written(bass_notes)          # from here on every count is one of roles.mid
    bflags = None
    if opts.manifest.get("bass"):
        BASS.after_manifest(bass_notes, bass_det)
        bflags = BASS.bar_flags(grid, bass_notes, bass_raw, None if bass_raw.get("skipped") else feats,
                                answered=[r[:2] for r in rep])
    log_mf += lg
    # the line as written, and what the hints and questions read: the same but for what the manifest has answered
    written_flags = BASS.bar_flags(grid, bass_notes, bass_raw, None if bass_raw.get("skipped") else feats)
    bflags = bflags or written_flags

    det_hits, drum_det = DET.apply_drums(dr["hits"], dr.get("would"), opts.try_detectors, dr.get("stereo"), grid,
                                        cap_hits=DR.written_hits(grid, dr["hits"], opts.drums_snare,
                                                                 opts.drums_ghosts))
    if dr.get("problem"):
        drum_det["problem"] = dr["problem"]
    drum_hits, drum_filter = DR.filter_hits(grid, det_hits, snare=opts.drums_snare, side_stick=opts.drums_side_stick,
                                            drum_stem=stems["drums"])
    drum_notes = DR.build(grid, drum_hits, ghosts=opts.drums_ghosts)
    chord_notes = CH.build(grid, ch["chords"])
    tracks = {"lead": lead_notes, "bass": bass_notes, "drums": drum_notes, "chord_hint": chord_notes}
    if opts.harmony_salience:
        tracks = {"lead": lead_notes, ALT_TRACK: alt, **{k: v for k, v in tracks.items() if k != "lead"}}
    norm_info = None
    if opts.drums_normalise:
        tracks["drums_norm"], norm_info = DR.normalise_patterns(grid, drum_notes)
    stage = out_dir.parent / f".{out_dir.name}.partial-{os.getpid()}"
    _fresh_dir(stage, "준비 폴더")
    (stage / STAGE_MARK).write_text("punchstrip-draft staging folder (safe to delete when no run is going)\n",
                                    encoding="utf-8")
    try:
        midi_info = midi_out.write(stage / "roles.mid", grid, tracks)

        # sections: what sounds is read from the notes as written, the hints from what was heard
        rows = {r: midi_out.clean_notes(tracks[t]) for r, t in RP.ROLE_TRACK.items()}
        sections = []
        drum_check = set()
        for a, b in RP.section_bars(grid, opts.section_bars):
            t0, t1 = grid.bar_span(a, b)
            gl, gc = RP.grid_light(grid, a, b, evidence)
            _, lc = RP.lead_light(sig, hflags if opts.harmony_salience else None, jumps, a, b, instrumental)
            _, bc = RP.bass_light(bflags, a, b)
            dlab = DR.section_labels(grid, drum_hits, feats, (a, b), heard=dr["hits"])
            _, dc = RP.drums_light(dlab)
            drum_check |= set(dlab["check"])
            clab = CH.section_labels(ch["chords"], t0, t1)
            _, cc = RP.chords_light(clab)
            lc, bc, cc = (x + RP.stereo_codes(stereo, r, a, b) for r, x in (("lead", lc), ("bass", bc), ("chords", cc)))
            wr = {r: RP.written_notes(grid, x, a, b) for r, x in rows.items()}
            s = {"bars": [a, b], "start_sec": round(t0, 2), "end_sec": round(t1, 2),
                 "lights": {"grid": gl},
                 "sounding": {r: on for r, (on, _) in wr.items()},
                 "notes_written": {r: n for r, (_, n) in wr.items()},
                 "hints": {"lead": lc, "bass": bc, "drums": dc, "chords": cc},
                 "codes": gc + lc + bc + dc + cc,
                 "grid_evidence": RP.barline_confidence(grid, a, b),
                 "lead": {**({"two_voice_bars_experimental": sum(hflags[a - 1:b])} if opts.harmony_salience else {}),
                          **{k: _mean([d.get(k) for d in sig[a - 1:b]]) for k in
                             ("seed_disagree", "tracker_disagree", "offpitch", "two_pitch")}},
                 "bass": {"notes": sum(d["notes"] for d in written_flags[a - 1:b]),
                          "repeats_kept": sum(d["repeats"] for d in written_flags[a - 1:b]),
                          "untracked_bars": sum(d["untracked"] for d in bflags[a - 1:b])},
                 "drums": dlab, "chords": clab}
            if gpart:
                s["base_bars"] = [base.bars[base.bar_at(t0 + 1e-3)].n, base.bars[base.bar_at(t1 - 1e-3)].n]
            sections.append(s)
        reviewed = MF.reviewed_bars(opts.manifest) if opts.manifest else set()
        n_tempo_seg = sum(1 for e in grid.events if e["type"] == "tempo_segment")
        label, reasons = RP.headline(sections, grid, bool(lead_notes), reviewed, n_tempo_seg, evidence, instrumental,
                                     skipped=skipped)

        exact = RP.exact_bars(grid, jumps, bflags, stereo)
        asked = RP.questions(sections, evidence, grid=grid, exact=exact, duration=duration,
                             alternatives=(other or {}).get("entries"),
                             octave_apart=any(d["repeats_octave_apart"] for d in bflags), stereo=stereo)

        # excerpts of the original: what the questions ask about, then the least certain sections
        exdir = stage / "excerpts"                         # the stage folder is new and empty
        excerpts = []
        for i, e in enumerate(RP.plan_excerpts(asked, sections, grid, exact, opts.n_excerpts), 1):
            a, b = e["bars"]
            t0, t1 = grid.bar_span(a, b)
            t0, t1 = max(0.0, t0 - RP.EXCERPT_MARGIN), min(duration, t1 + RP.EXCERPT_MARGIN)
            t1 = min(t1, t0 + RP.EXCERPT_SEC)              # only a single bar can be longer
            name = f"ex{i}_bars_{a}-{b}.wav"
            both = RP.cancels_in(stereo, a, b)
            A.excerpt(mix, t0, t1, exdir / name, stereo=both)
            excerpts.append({"file": f"excerpts/{name}", "start_sec": round(t0, 2), "end_sec": round(t1, 2),
                             "channels": 2 if both else 1, **e})

        too_low = BASS.below_game(bass_notes)
        roles = {
            "lead": {"notes": len(lead_notes), "source": lead_src, "octave_jump_bars": jumps, "stereo": stereo["lead"],
                     **({"snap": snap_info} if snap_info else {}),
                     **({"detectors": lead_det} if lead_det else {}),
                     **({"alternatives": other} if other else {}),
                     "vocal_presence": vp, "instrumental": instrumental,
                     **({"two_voice_bars_experimental": int(sum(hflags)),
                         "two_voice_bar_list_experimental": [d["bar"] for d, f in zip(sig, hflags) if f],
                         "harmony_rule_experimental": {
                             "two_pitch_ratio": LEAD.TWO_PITCH_RATIO, "two_pitch_share": LEAD.TWO_PITCH_SHARE,
                             "disagree": LEAD.DISAGREE, "seed_disagree": LEAD.SEED_DISAGREE,
                             "note": "measured: did not find harmony bars on the duet benchmark"}}
                        if opts.harmony_salience else {})},
            "lead_alt": {"notes": midi_info["tracks"].get(ALT_TRACK, len(alt)), "written": bool(opts.harmony_salience), "track": ALT_TRACK,
                         "experimental": True,
                         "note": "written only with --salience; the two-pitch test it comes from did not find harmony "
                                 "bars on the duet benchmark (bar AUC 0.51-0.57)"},
            "bass": {**bass_info, "notes": len(bass_notes), "repeats_kept": sum(d["repeats"] for d in written_flags),
                     "repeats_octave_apart": sum(d["repeats_octave_apart"] for d in written_flags),
                     "low_notes": sum("LOW_NOTE" in n.tags for n in bass_notes),
                     "octave_ambiguous": sum("OCTAVE_AMBIGUOUS" in n.tags for n in bass_notes),
                     "untracked_bars": sum(d["untracked"] for d in bflags),
                     "below_game": {"lowest": pname(BASS.GAME_LOWEST), "notes": len(too_low),
                                    **RP.bars_with_times(grid, [n.bar for n in too_low], duration)},
                     "not_asked": RP.unasked(sections, grid, exact, duration), "stereo": stereo["bass"],
                     "detectors": bass_det},
            "drums": {"counts": _count([h[1] for h in dr["hits"]]), "written": _count([n.tags[0] for n in drum_notes]),
                      "ear_dropped": {k: v for k, v in (dr.get("dropped") or {}).items() if v},
                      "not_written": DR.not_written(drum_hits, drum_notes, opts.drums_ghosts),
                      "filter": drum_filter, "check": sorted(drum_check), "detectors": drum_det,
                      "ghosts_written": bool(opts.drums_ghosts), "notes_in_midi": midi_info["tracks"]["drums"],
                      "tempo_check": dr.get("tempo_check"), **({"normalised": norm_info} if norm_info else {})},
            "chords": {"beats": len(ch["chords"]), "key": ch.get("key"),
                       "mean_conf": _mean([c[4] for c in ch["chords"] if c[2]]), "stereo": stereo["chords"],
                       "errors": RP.failed_segments(grid, ch.get("errors"))},
        }
        detector_lines, suggestions = DET.report_lines(drum_det, bass_det, lead_det, other)
        detector_agent = DET.agent_lines(lead_det)
        R = {
            "schema": RP.SCHEMA, "tool": f"punchstrip-draft {__version__}",
            "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "input": {"name": audio_path.name, "sha256_16": sha[:16], "duration_sec": round(duration, 2),
                      "decoder": r_dec["decoder"], "sample_rate": info.get("sample_rate"),
                      "bandwidth_hz": info.get("bandwidth_hz"),
                      **({"mean_loss_db": round(mean_loss, 1)} if mean_loss <= A.CANCEL_DB else {})},
            "outputs": {"midi": "roles.mid", **midi_info},
            "grid": {**{k: v for k, v in grid.as_dict().items() if k not in ("bars", "evidence")},
                     "downbeat_agreement": grid.evidence.get("downbeat_agreement"),
                     "subdivision": grid.evidence.get("subdivision"),
                     "minimum_evidence": evidence,
                     "bars": [b.as_dict() for b in grid.bars]},
            "roles": roles,
            "try": {"on": list(opts.try_detectors), "default_on": list(DET.DEFAULT_ON),
                    "lines_ko": detector_lines, "suggestions_ko": suggestions,
                    **({"agent_ko": detector_agent} if detector_agent else {})},
            "skipped": skipped,
            "headline": {"label": label, "reasons": [str(x) for x in reasons], "codes": [x.code for x in reasons],
                         "reasons_ko": [x.ko for x in reasons], "rule": RP.__doc__.split("Headline label rule")[1].split(":", 1)[1].strip()},
            "sections": sections,
            "questions": asked,
            "excerpts": excerpts,
            "manifest": {"applied": bool(opts.manifest), "log": log_mf, **({"no_effect": idle_mf} if idle_mf else {}),
                         "grid_changed": bool(gpart),
                         "bar_numbers": "grid.meter_changes, lead, bass and reviewed: this report's grid; grid.tempo_fold and "
                                        f"grid.meter_holds: {MF.base_name_en(base)} (base_bars in each section); "
                                        "grid.bar1_shift_beats is a number of beats",
                         **({"base_grid": {"entries": base.made_from, "bars": len(base.bars), "name_ko": MF.base_name(base)}}
                            if base.made_from else {}),
                         **({"tempo": {"given_bpm": gpart["tempo_bpm"], "measured_bpm": grid.quarter_bpm,
                                       "midi_bpm": grid.tempo_bpm}} if (gpart or {}).get("tempo_bpm") else {})},
            "limits": RP.LIMITS,
            "timing": cache.log + [{"stage": "total", "status": "", "seconds": round(time.perf_counter() - t_start, 1)}],
            "per_bar": {"lead": [{**d, "notes": RP.written_notes(grid, rows["lead"], d["bar"], d["bar"])[1]}
                                 for d in sig_written],
                        "bass": written_flags,
                        **({"lead_two_voices_experimental": hflags} if opts.harmony_salience else {})},
        }
        jsave(stage / "draft_report.json", R)
        (stage / "draft_report.md").write_text(RP.render_md(R), encoding="utf-8")
        _publish(stage, out_dir)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    say(opts, f"끝: {label}. {out_dir / 'roles.mid'}, draft_report.md ({R['timing'][-1]['seconds']}초)")
    return R


STAGE_MARK = ".punchstrip-draft-staging"
# The only names this tool ever writes, moves or deletes inside --out (and inside a staging folder). Everything that
# acts on data read back from disk (a publish journal, an old excerpt, a staging folder) is checked against this list.
OUR_NAMES = ("roles.mid", "draft_report.json", "draft_report.md")
EXCERPT_NAME = re.compile(r"ex[0-9]{1,2}_bars_[0-9]{1,6}-[0-9]{1,6}\.wav", re.ASCII)
MAX_JOURNAL_ENTRIES = 64


def our_output(rel) -> bool:
    """Is `rel` (a '/'-separated path relative to --out) one of this tool's own output names?"""
    if not isinstance(rel, str):
        return False
    if rel in OUR_NAMES:
        return True
    parts = rel.split("/")
    return len(parts) == 2 and parts[0] == "excerpts" and EXCERPT_NAME.fullmatch(parts[1]) is not None


def safe_target(root: Path, rel) -> Path | None:
    """root/rel when `rel` is one of our output names and no step below `root` is a link or junction and the result
    stays inside `root`; None otherwise. `root` itself is the folder the user named."""
    if not our_output(rel):
        return None
    p = Path(root)
    for part in rel.split("/"):
        p = p / part
        if is_link(p):
            return None
    try:
        if not p.resolve().is_relative_to(Path(root).resolve()):
            return None
    except (OSError, RuntimeError, ValueError):
        return None
    return p


def _plain_tree(d: Path, allow) -> str | None:
    """Walk `d` without following anything; return a reason when a link/junction or a file `allow(rel)` rejects is
    inside, else None."""
    for top, dirs, files in os.walk(d, followlinks=False):
        for name in dirs + files:
            p = Path(top) / name
            rel = p.relative_to(d).as_posix()
            if is_link(p):
                return f"link {rel}"
            if name in files and not allow(rel):
                return f"unexpected {rel}"
    return None


def _journal(back: Path, phase: str, aside, new) -> None:
    jsave(back / "journal.json", {"tool": "punchstrip-draft", "phase": phase, "aside": [r.as_posix() for r in aside],
                                  "new": [r.as_posix() for r in new]})


def _fresh_dir(d: Path, what: str) -> None:
    """Create `d` (a folder name only this tool uses) empty; a link or a non-folder in its place stops the run."""
    if is_link(d) or (d.exists() and not d.is_dir()):
        raise OutputError(f"{what} 자리({d.name})에 이 도구가 만들지 않은 링크나 파일이 있습니다. 그것을 치우고 다시 "
                          "실행하세요. --out은 바뀌지 않았습니다.")
    shutil.rmtree(d, ignore_errors=True)
    if d.exists():
        raise OutputError(f"{what}({d.name})를 비우지 못했습니다. --out은 바뀌지 않았습니다.")
    d.mkdir(parents=True)


def _publish(stage: Path, out_dir: Path) -> None:
    """Move the finished outputs into --out, all or nothing.

    1. every file the new set replaces (and every old excerpt) is first moved aside into a hidden folder inside --out;
       a file another program holds open cannot be moved, so the run stops there with OutputError (exit 2) and the
       files already moved go back: --out is the complete old set;
    2. only then are the new files moved in; if one fails, the new files go back out and the old ones back in.
    A journal in the hidden folder says how far it got, so a run killed in between is undone by the next run
    (`clean_stale_staging`). Renames stay on one drive, so each step is a rename, never a copy. Only this tool's own
    output names are touched (`our_output`), never through a link or junction (`safe_target`)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    new = [f.relative_to(stage) for f in sorted(stage.rglob("*")) if f.is_file() and f.name != STAGE_MARK]
    bad = [r for r in new if not our_output(r.as_posix())]
    if bad:                                                  # cannot happen: the stage holds only what run() wrote
        raise RuntimeError(f"unexpected staged file {bad[0]}")
    exd = out_dir / "excerpts"
    if is_link(exd) or (exd.exists() and not exd.is_dir()):
        raise OutputError("--out의 excerpts가 폴더가 아니거나 다른 곳을 가리키는 링크입니다. 그것을 치우고 다시 실행하세요. "
                          "--out은 바뀌지 않았습니다.")
    old_ex = ([Path("excerpts") / f.name for f in sorted(exd.iterdir()) if EXCERPT_NAME.fullmatch(f.name)]
              if exd.is_dir() else [])
    aside = sorted({r for r in new if os.path.lexists(out_dir / r)} | set(old_ex))
    for r in aside:
        t = safe_target(out_dir, r.as_posix())
        if t is None or is_link(t) or not t.is_file():
            raise OutputError(f"--out의 {r.as_posix()}이(가) 보통 파일이 아닙니다(폴더나 링크). 그것을 치우고 다시 실행하세요. "
                              "--out은 바뀌지 않았습니다.")
    back = out_dir / f".publish-old-{os.getpid()}"
    _fresh_dir(back, "임시 폴더")
    _journal(back, "aside", aside, new)          # the journal first: a kill before it leaves only `first_step_leftover`
    (back / "files").mkdir()
    moved, placed = [], []
    try:
        for r in aside:
            dst = back / "files" / r
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.replace(out_dir / r, dst)
            except OSError as e:
                raise OutputError(
                    f"--out의 {r.as_posix()}을(를) 바꿀 수 없습니다({type(e).__name__}). 다른 프로그램이 이 파일을 열고 "
                    "있을 수 있습니다. 그 프로그램에서 닫고 다시 실행하세요. --out은 이전 결과 그대로이고, 다시 실행하면 "
                    "끝난 단계는 캐시에서 이어 갑니다.") from None
            moved.append(r)
        _journal(back, "place", aside, new)
        for r in new:
            dst = out_dir / r
            dst.parent.mkdir(parents=True, exist_ok=True)
            if is_link(dst.parent):
                raise OutputError("--out의 excerpts가 실행 중에 링크로 바뀌었습니다. --out은 이전 결과로 되돌렸습니다.")
            os.replace(stage / r, dst)
            placed.append(r)
        _journal(back, "done", aside, new)
    except BaseException:
        ok = True
        for r in reversed(placed):
            try:
                os.replace(out_dir / r, stage / r)
            except OSError:
                ok = False
        for r in reversed(moved):
            try:
                os.replace(back / "files" / r, out_dir / r)
            except OSError:
                ok = False
        if ok:
            shutil.rmtree(back, ignore_errors=True)
        raise
    shutil.rmtree(back, ignore_errors=True)


def pid_alive(pid: int) -> bool:
    """Is a process with this id running? (Unknown counts as alive: nothing of a live run is ever removed.)"""
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        h = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() != 87       # 87 = invalid parameter: no such process
        try:
            code = wintypes.DWORD()
            if not k.GetExitCodeProcess(h, ctypes.byref(code)):
                return True
            return code.value == 259                   # STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _only_ours(d: Path) -> bool:
    """A staging folder holds only our output names (or carries our marker), and no link or junction at all."""
    marked = (d / STAGE_MARK).is_file() and not is_link(d / STAGE_MARK)
    return _plain_tree(d, (lambda rel: True) if marked else (lambda rel: rel == STAGE_MARK or our_output(rel))) is None


def _journal_problem(out_dir: Path, back: Path):
    """(journal, None) when the publish journal in `back` is ours and safe to act on, else (None, reason)."""
    jp = back / "journal.json"
    if is_link(jp) or not jp.is_file():
        return None, "기록 파일 없음"
    try:
        j = json.loads(jp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "기록을 읽지 못함"
    if not isinstance(j, dict) or j.get("tool") != "punchstrip-draft":
        return None, "이 도구의 기록이 아님"
    if j.get("phase") not in ("aside", "place", "done"):
        return None, "알 수 없는 단계"
    lists = [j.get("aside"), j.get("new")]
    if not all(isinstance(x, list) and len(x) <= MAX_JOURNAL_ENTRIES for x in lists):
        return None, "목록 형식이 아님"
    for r in lists[0] + lists[1]:
        if safe_target(out_dir, r) is None:
            return None, f"이 도구의 결과 이름이 아니거나 --out 밖을 가리킴: {str(r)[:60]!r}"
    aside = set(lists[0])
    files = back / "files"
    if is_link(files) or (files.exists() and not files.is_dir()):
        return None, "보관 폴더가 링크임"
    if files.is_dir():
        why = _plain_tree(files, lambda rel: rel in aside)
        if why:
            return None, f"보관 폴더에 {why}"
    return j, None


JOURNAL_TMP = re.compile(r"journal\.json\.[A-Za-z0-9_]{1,16}\.tmp", re.ASCII)


def first_step_leftover(back: Path) -> bool:
    """A swap folder that a run killed during its very first step left behind, before any file was moved: it holds
    nothing but this tool's temporary journal files (`journal.json.<random>.tmp`, see cache.write_text_new) and
    perhaps an empty `files` folder, no link or junction anywhere, every file with one name. Such a folder is
    provably ours and empty of user data, so it is removed instead of being warned about on every run."""
    if is_link(back) or not back.is_dir():
        return False
    try:
        entries = list(os.scandir(back))
    except OSError:
        return False
    for e in entries:
        q = Path(e.path)
        if is_link(q):
            return False
        if e.name == "files":
            if not e.is_dir(follow_symlinks=False) or any(True for _ in os.scandir(q)):
                return False
        elif not (JOURNAL_TMP.fullmatch(e.name) and e.is_file(follow_symlinks=False) and os.lstat(q).st_nlink == 1):
            return False
    return True


def clean_stale_staging(out_dir: Path) -> list[str]:
    """Before a run: remove the staging folders this tool left next to --out when a run was killed
    (`.<out>.partial-<pid>`, the pid no longer running, only our files inside, no link), and undo a publish that was
    killed half-way (`<out>/.publish-old-<pid>` with its journal): --out gets back the complete old set.

    The journal is data read from --out, so it is acted on only when every entry is one of this tool's own output
    names, inside --out, reached through no link or junction, and the folder holds nothing else; otherwise it is left
    alone and one line says so. Returns log lines."""
    log = []
    out_dir = Path(out_dir)
    pat = re.compile(r"\." + re.escape(out_dir.name) + r"\.partial-([0-9]{1,10})")
    parent = out_dir.parent
    if parent.is_dir():
        for x in parent.iterdir():
            m = pat.fullmatch(x.name)
            if m and not is_link(x) and x.is_dir() and not pid_alive(int(m.group(1))) and _only_ours(x):
                shutil.rmtree(x, ignore_errors=True)
                log.append(f"removed {x.name}")
    if out_dir.is_dir():
        for back in sorted(out_dir.iterdir()):
            m = re.fullmatch(r"\.publish-old-([0-9]{1,10})", back.name)
            if not m or is_link(back) or not back.is_dir() or pid_alive(int(m.group(1))):
                continue
            j, why = _journal_problem(out_dir, back)
            if j is None and first_step_leftover(back):
                remove_tree(back)                       # killed before its journal was in place: nothing was moved
                log.append(f"removed {back.name} (no journal yet)")
                continue
            if j is None:
                warn(f"--out 안의 {back.name}은(는) 이 도구가 남긴 것으로 확인되지 않아 건드리지 않았습니다({why}).")
                log.append(f"ignored {back.name}: {why}")
                continue
            if j["phase"] == "place":                   # killed while moving the new files in: take them out
                for r in j["new"]:
                    t = safe_target(out_dir, r)
                    if t is not None and not is_link(t) and t.is_file():
                        try:
                            t.unlink()
                        except OSError:
                            pass
            if j["phase"] in ("aside", "place"):
                for r in j["aside"]:
                    src = back / "files" / r
                    if is_link(src) or not src.is_file():
                        continue
                    dst = safe_target(out_dir, r)
                    if dst is None:
                        continue
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if safe_target(out_dir, r) is None:     # excerpts turned into a link meanwhile
                        continue
                    os.replace(src, dst)
                warn("중단된 이전 실행이 --out을 반쯤 바꾼 채 남겨서, 이전 결과로 되돌렸습니다.")
            shutil.rmtree(back, ignore_errors=True)
            log.append(f"recovered {back.name} ({j['phase']})")
    return log


def _gpu() -> bool:
    try:
        import torch
        return bool(torch.cuda.is_available())
    except ImportError:
        return False


def _decode(audio_path: Path, d: Path) -> dict:
    y, how = A.decode(audio_path)
    A.write_wav(d / "mix.wav", y, A.SR)
    return {"duration": len(y) / A.SR, "decoder": how, "sr": A.SR}


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(float(np.mean(xs)), 3) if xs else None


def _count(xs):
    out = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))

