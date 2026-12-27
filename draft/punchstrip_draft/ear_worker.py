"""Worker run with mabi-ear's own Python (read-only use of the mabi-ear package; nothing in it is changed).

Usage: <ear python> -B -X utf8 ear_worker.py <job.json> <out.json>
job = {"pkg": <folder that holds mabiear/>, "cache": <folder for numba/librosa caches: <pkg>/.cache, with the
       installed package, because those caches hold pickled code>, "work": <the stage folder>, "task": ..., ...}

Tasks
  bass_raw  {bass}                       pYIN notes in seconds BEFORE mabi-ear's same-pitch merge (the merge erases
                                         repeated eighth-note bass; the split rule lives in punchstrip_draft.bass):
                                         mabi-ear's public stems.bass_notes_sec, with its `stereo` block when it gives
                                         one: unresolved_sec, the seconds in which the stem cancels and the pitch was read
                                         from the mean of the channels only, and read_sec, those it read in both
  drums     {drums, bpm, first, ts}      stem_drum_hits; hit seconds are raw onsets (the grid only sets its phase),
                                         those before `first` included: the draft's bar 1 holds the pickup;
                                         "would": per hit the verdicts of mabi-ear's drum detectors (hats, crash),
                                         applied by punchstrip_draft.drums only for the detectors switched on
  bass_detect {bass, cells, notes}       the bass detectors' signal tests on this grid (stems.bass_detect)
  chords    {paths, bass, segments}      stem_chords once per constant-tempo segment, beats inside the segment;
                                         "errors": the segments it failed on (start, end, error). When nothing came
                                         out of the others either, the task fails like any other
  melody    {vocals, bpm, first, ts, method}  stem_melody_notes (second pitch tracker for the harmony flags, or the
                                         lead of an instrumental song when run on a non-vocal stem)
  stereo    {signals: {role: stem}, bars: [[n, start, end]], ask_db, seconds: [role]}
                                         where the average of left and right, which every tracker listens to, loses sound
                                         of a stem: mabi-ear's public stereo.cancelling (the measure behind the `stereo`
                                         block of its tools) on the bars of the draft's own grid, at mabi-ear's limit and
                                         at ask_db. -> {"roles": {role: its findings, or null when nothing cancels},
                                         "ask": {"loss_db", "roles": the same, "unresolved_sec": {role: [[from, to]]},
                                         "whole": {role: the share and the strongest notes of the reading in seconds}}}
"stereo_handled" in the result of bass_raw, chords and melody: what the tool did where left and right cancel (_handled).
This file must stay importable without numpy (it is imported by the main package only for its path).
"""
from __future__ import annotations

import inspect
import json
import os
import sys
import time
from pathlib import Path


def _writable(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        import tempfile
        fd, t = tempfile.mkstemp(dir=d)
        os.close(fd)
        os.unlink(t)
        return True
    except OSError:
        return False


def _setup(job):
    c = Path(job["cache"])
    if not _writable(c):                     # a read-only mabi-ear install: a new private folder for this run only
        import atexit
        import shutil
        import tempfile
        c = Path(tempfile.mkdtemp(prefix="mabiear-cache-"))
        atexit.register(shutil.rmtree, c, True)
    for k, sub in (("NUMBA_CACHE_DIR", "numba"), ("LIBROSA_CACHE_DIR", "librosa"), ("LIBROSA_DATA_DIR", "librosa_data"),
                   ("MPLCONFIGDIR", "mpl")):
        os.environ[k] = str(c / sub)
    os.environ.setdefault("LIBROSA_CACHE_LEVEL", "1")
    sys.path.insert(0, str(job["pkg"]))
    sys.dont_write_bytecode = True


class MabiEarTooOld(RuntimeError):
    """The mabi-ear package given with --ear-pkg predates the public entry point this worker needs."""


HANDLED = ("warned", "per_channel", "pooled")   # what a `stereo` block may say; the first of these in several replies counts


def _handled(blocks) -> dict:
    """{"stereo_handled": how} from the `stereo` blocks of a tool's replies (None: nothing cancels there); {} when there
    is none, or one that does not say (an older mabi-ear, which reads the mean of the channels)."""
    how = [b.get("handled") for b in blocks if b]
    if not how or any(h not in HANDLED for h in how):
        return {}
    return {"stereo_handled": min(how, key=HANDLED.index)}


def bass_raw(job):
    from mabiear import stems
    if not hasattr(stems, "bass_notes_sec"):
        raise MabiEarTooOld("this mabi-ear has no stems.bass_notes_sec (added after 0.5.0): use the analysis folder "
                            "of the same punchstrip tree as this component")
    r = stems.bass_notes_sec(job["bass"], int(job.get("range_low", 23)), int(job.get("range_high", 71)))
    return {**r, **_handled([r.get("stereo")])}


def drums(job):
    import inspect

    from mabiear import server
    if "keep_before_start" not in inspect.signature(server.tool_stem_drum_hits).parameters:
        raise MabiEarTooOld("this mabi-ear leaves out the drum hits before the first downbeat without counting them "
                            "(stem_drum_hits has no keep_before_start): use the analysis folder of the same punchstrip "
                            "tree as this component")
    r = server.tool_stem_drum_hits(job["drums"], job["bpm"], job["first"], job["ts"],
                                   keep_before_start=True)["result"]
    hits = [[round(h["sec"], 4), h.get("class") or h.get("cls"), h.get("confidence")] for h in r["hits"]]
    det = r.get("detectors") or {}
    return {"hits": hits, "tempo_check": r.get("tempo_check"), "counts": r.get("counts"), "levels": r.get("levels"),
            "dropped": r.get("dropped"), "would": [h.get("would") for h in r["hits"]],
            "stereo": {"kind": det.get("stereo"), "width_db": det.get("stereo_width_db")} if det else None}


def bass_detect(job):
    from mabiear import stems
    if not hasattr(stems, "bass_detect"):
        raise MabiEarTooOld("this mabi-ear has no stems.bass_detect (added in 0.8.x): use the analysis folder of the "
                            "same punchstrip tree as this component")
    return stems.bass_detect(job["bass"], job["cells"], job["notes"])


def chords(job):
    from mabiear import server
    out, errors, key, failure, blocks = [], [], None, None, []
    for s in job["segments"]:
        try:
            rr = server.tool_stem_chords(job["paths"], s["bpm_quarter"], s["first_downbeat"], s["ts"],
                                         bass_stem_path=job.get("bass"))["result"]
        except Exception as e:  # noqa: BLE001 - e.g. a segment that starts after the audio
            errors.append({"start": s["start"], "end": s["end"], "error": f"{type(e).__name__}: {str(e)[:200]}"})
            failure = failure or e
            continue
        blocks.append(rr.get("stereo"))
        num, den = map(int, s["ts"].split("/"))
        bsec = 60 / s["bpm_quarter"] * 4 / den
        for b in rr["beats"] or []:
            t = s["first_downbeat"] + ((b["measure"] - 1) * num + (b["beat"] - 1)) * bsec
            if s["start"] - 1e-6 <= t < s["end"]:
                out.append([round(t, 4), round(t + bsec, 4), b["root"], b["quality"], b.get("confidence")])
        key = key or rr.get("key")
    if failure is not None and not out:          # a failed stage, not an empty result: that would be cached as a success
        for x in errors:
            print(f"{x['start']:.2f}-{x['end']:.2f} s: {x['error']}", file=sys.stderr)
        raise failure
    return {"chords": sorted(out), "key": key, "errors": errors, **_handled(blocks)}


def _padded_copy(wav: str, work: str) -> tuple[str, float]:
    """A copy of the stem with one second of silence at the end (-> path, original length in seconds)."""
    import numpy as np
    import soundfile as sf
    y, sr = sf.read(wav, always_2d=True, dtype="float32")
    out = str(Path(work) / "padded_stem.wav")
    sf.write(out, np.concatenate([y, np.zeros((sr, y.shape[1]), np.float32)]), sr, subtype="FLOAT")
    return out, len(y) / sr


def melody(job):
    from mabiear import server
    wav, cut, padded = job["vocals"], None, False
    try:
        r = server.tool_stem_melody_notes(wav, job["bpm"], job["first"], job["ts"], method=job.get("method", "auto"))
    except ValueError as e:
        # mabi-ear up to 0.5.x: a level dip in the very last frame (a file that ends abruptly, mid-note) makes its
        # onset look-ahead take the argmax of an empty slice. One second of silence at the end avoids that frame;
        # notes are cut back to the original length. Fixed in mabi-ear's source; this keeps older installs working.
        if "empty sequence" not in str(e) or not job.get("work"):
            raise
        wav, cut = _padded_copy(wav, job["work"])
        padded = True
        r = server.tool_stem_melody_notes(wav, job["bpm"], job["first"], job["ts"], method=job.get("method", "auto"))
        Path(wav).unlink()
    r = r["result"]
    qs = 60 / job["bpm"]
    notes = [[round(n["sec"], 4), round(n.get("sec_end") or n["sec"] + n["len"] / 96 * qs, 4), int(n["pitch"]),
              n.get("confidence")] for n in r["notes"]]
    if cut is not None:
        notes = [[a, min(b, round(cut, 4)), p, c] for a, b, p, c in notes if a < cut]
    return {"notes": notes, "method": r.get("method") or job.get("method", "auto"),
            **({"padded_retry": True} if padded else {}), **_handled([r.get("stereo")])}


# MIDI range each role's trackers listen to, as in the `stereo` block of stem_melody_notes and stem_bass_notes (an
# octave above the highest pitch searched) and of stem_chords (C1 to C8); tests/test_stereo_cancel.py compares them
STEREO_RANGE = {"lead": (45, 86 + 12), "bass": (23, 71 + 12), "chords": (24, 108)}


def stereo(job):
    """The bars at mabi-ear's own limit (`roles`), and the same measure once more at `ask_db`, the loss from which the
    report asks (`ask`), there with the share of the sound unrounded. `seconds`: roles whose tool names seconds instead
    of bars; theirs at that limit are in ask.unresolved_sec, and what that reading of the whole stem says of the share in
    ask.whole: a sound cut in two by a bar line can be too short for either bar and still be named in seconds."""
    try:
        from mabiear.stereo import cancelling, open_block
    except ImportError:
        cancelling = open_block = None
    if not all(f and {"loss_db", "exact"} <= inspect.signature(f).parameters.keys() for f in (cancelling, open_block)):
        raise MabiEarTooOld("this mabi-ear has no stereo.cancelling and stereo.open_block with loss_db and exact (added in 0.8.1): "
                            "use the analysis folder of the same punchstrip tree as this component")
    bars = [(int(n), float(a), float(b)) for n, a, b in job["bars"]]
    signals = {role: Path(wav) for role, wav in job["signals"].items()}
    db = float(job["ask_db"])

    def roles(**limit):
        return {role: cancelling([wav], [], bars, *STEREO_RANGE[role], **limit) for role, wav in signals.items()}
    sec, whole = {}, {}
    for role in job.get("seconds") or []:
        blk = open_block(signals[role], *STEREO_RANGE[role], loss_db=db, exact=True) or {}
        sec[role] = blk.get("unresolved_sec") or []
        if sec[role]:
            whole[role] = {k: blk["signals"][0][k] for k in ("affected_pct_exact", "strongest")}
    return {"roles": roles(), "ask": {"loss_db": -db, "roles": roles(loss_db=db, exact=True), "unresolved_sec": sec, "whole": whole}}


TASKS = {"bass_raw": bass_raw, "drums": drums, "chords": chords, "melody": melody, "bass_detect": bass_detect,
         "stereo": stereo}


def main():
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    _setup(job)
    t0 = time.perf_counter()
    res = TASKS[job["task"]](job)
    res["_wall_s"] = round(time.perf_counter() - t0, 2)
    Path(sys.argv[2]).write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
