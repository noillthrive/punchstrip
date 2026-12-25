"""openvpi GAME (singing voice -> notes), run in GAME's own venv as a subprocess.

GAME samples note boundaries at random (D3PM); torch is seeded before GAME's unmodified infer.py runs, so the same
seed gives the same notes. Two seeds are run: seed 0 is the lead, the disagreement between the seeds is one of the
harmony-section signals. Seed 0 runs once more with FINE_SEG_THRESHOLD: the finer cut that lead.alternatives compares with
the written line (never the lead itself: as a whole lead it is less accurate).
"""
from __future__ import annotations

import csv
import os
import subprocess
import time
from pathlib import Path

from .cache import write_text_new
from .config import WorkerError

FINE_SEG_THRESHOLD = 0.1      # infer.py --seg-threshold of the finer cut (GAME's default is 0.2): more note boundaries

BOOT = ("import sys, runpy, torch; torch.manual_seed(int(sys.argv[1])); "
        "sys.argv = [sys.argv[2]] + sys.argv[3:]; sys.path.insert(0, '.'); "
        "runpy.run_path(sys.argv[0], run_name='__main__')")


def run_game(py: Path, game_dir: Path, model: Path, wav: Path, out_dir: Path, seed: int = 0, lang: str = "ja",
             cpu: bool = False, seg_threshold: float | None = None) -> dict:
    """seg_threshold: GAME's boundary threshold; None = GAME's default, without naming it on the command line."""
    raw = out_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    args = ["extract", str(wav), "-m", str(model), "-l", lang, "--output-formats", "csv", "--pitch-format", "number",
            "--output-dir", str(raw)]
    if seg_threshold is not None:
        args += ["--seg-threshold", str(seg_threshold)]
    cmd = [str(py), "-X", "utf8", "-c", BOOT, str(seed), "infer.py"] + args
    env = dict(os.environ, PYTHONUTF8="1")
    if cpu:
        env["CUDA_VISIBLE_DEVICES"] = ""
    t0 = time.perf_counter()
    p = subprocess.run(cmd, cwd=str(game_dir), env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    wall = time.perf_counter() - t0
    log = out_dir / "game_log.txt"
    write_text_new(log, (p.stdout or "")[-4000:] + "\n---\n" + (p.stderr or "")[-8000:])
    csvs = sorted(raw.glob("*.csv"))
    if p.returncode != 0:
        raise WorkerError(f"GAME이 실패했습니다(exit {p.returncode}). --lead-tracker ear로 GAME 없이 돌릴 수도 있습니다",
                          log=log, tail=(p.stderr or "").strip()[-3000:])
    # exit 0 without a CSV: GAME's slicer found no singing at all (e.g. an instrumental) -> no notes
    notes = read_csv(csvs[0]) if csvs else []
    return {"seed": seed, "lang": lang, "notes": notes,
            "_meta": {"device": "cpu" if cpu else "gpu-if-available", "wall_s": round(wall, 2)}}


def read_csv(path: Path) -> list[list[float]]:
    rows = []
    with open(path, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            rows.append([float(r["onset"]), float(r["offset"]), float(r["pitch"])])
    return rows
