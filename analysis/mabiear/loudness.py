"""Loudness inside the mix, ours against the original (loudness_compare).

For each named pair (our track files, original stem files) and each section, the tool measures how loud the pair's
part sits inside the mix of its own side, on both sides, and compares the two:

    level = LUFS(part) - LUFS(mix of that side)        difference = level(ours) - level(original)

Absolute volume (render gain, mastering) cancels out. The part of a side is the sum of the files given for it; the
mix of a side is the sum of every distinct file given for that side (over all pairs), unless a mix file is passed.

Loudness follows ITU-R BS.1770 integrated loudness without the relative gate: K-weighting
(balance.k_weighting_sos), channel powers summed, non-overlapping 400 ms blocks laid from the start of every span of the section, blocks under the absolute gate (-70 LUFS) dropped,
LUFS = -0.691 + 10*log10(mean block power). A part that sounds in only some of a section is therefore measured over the
blocks where it sounds. Block power is read from 1 ms frame sums, so a block start is rounded to 1 ms.

Time: our side uses the render meta's measure table; the original side uses the align result's per-measure original
times (orig_start_sec / orig_end_sec), the same mapping chroma_compare and richness_compare use; a section is cut
into runs of measures that follow each other in time, on each side separately (a segmented align file may skip or
reorder parts of the original). A mix file that ends more than one block before the measured span is refused.
Each side is analysed at its own sample rate (files of one side that differ are resampled to the highest rate of that side) and
channel count (mono files on a stereo side are played on both channels; more than two channels are refused).

One-sided silence: a side's part is silent in a section when none of its blocks passes the gate, or when its level is
at or below silent_below_lu (default -30 LU) under its mix. Separated stems keep some bleed of the other instruments,
so "far under its mix" counts as silent. Such a section is reported as one-sided silence, with no difference number.

Silence on both sides: a part that has stopped still leaves something: the tail of its last note, a sliver of a
neighbour's note, bleed, a mix that is fading out itself. The level above hides that, because it averages only the blocks
over the gate and compares with the mix of the same moment. So each side also has a level over the whole section
(heard_lu): the mean power of all its blocks under the mix of the section, a mix that counts as no quieter than QUIET_MIX_LU
under the side's mix over the whole song. When one side is at or below silent_below_lu by either level and the other no more than NEAR_LU above it, the
section is silent on both sides: listed in both_silent, no difference number, no flag.

Flags: |difference| > threshold_lu (default 6.0), or one-sided silence. Every flag carries the advice "listen and
decide": the stems are separated by a model and bleed into each other, and the ear of the person who arranges decides.
"""
from __future__ import annotations

import logging
import math
from itertools import groupby
from pathlib import Path

import numpy as np

from . import io
from .balance import k_weighting_sos
from .io import EarError, r

log = logging.getLogger("mabiear.loudness")

SCHEMA = "mabiear.loudness/1"
BLOCK_SEC = 0.4
FRAME_SEC = 0.001
BLOCK_FRAMES = int(round(BLOCK_SEC / FRAME_SEC))
GATE_LUFS = -70.0
LUFS_OFFSET = -0.691
THRESHOLD_LU = 6.0
SILENT_BELOW_LU = -30.0
NEAR_LU = 6.0          # beside a silent side, the other one counts as silent up to this far above silent_below_lu ...
NEAR_TOP_LU = -24.0    # ... but not above this level (or silent_below_lu itself, when that is higher)
QUIET_MIX_LU = 10.0    # heard_lu: a mix further than this under the song's is taken as this far under it
WINDOW_MEASURES = 8
ADVICE = "listen and decide"
MAX_PAIRS = 32
MAX_FILES_PER_SIDE = 64
MAX_SECTIONS = 200
MAX_CHANNELS = 2
ALIGN_MISMATCH_SEC = 0.05
CONTIGUOUS_SEC = 0.05  # on one side, a measure that starts further than this from the previous one's end starts a run
FLAGGED = ("ours_louder", "ours_quieter", "ours_silent", "original_silent")
SIDES = ("ours", "original")


# ---------------------------------------------------------------- arguments

def _entries(v, arg: str, allow_int: bool) -> list:
    if isinstance(v, (str, int)) and not isinstance(v, bool):
        v = [v]
    if not isinstance(v, list) or not v or len(v) > MAX_FILES_PER_SIDE:
        raise EarError("BAD_ARGUMENT", f"'{arg}'는 파일 경로{'·트랙 번호' if allow_int else ''} 하나 또는 목록"
                                       f"(1–{MAX_FILES_PER_SIDE}개)입니다.", {"arg": arg})
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (str, int)) or (isinstance(x, int) and not allow_int):
            raise EarError("BAD_ARGUMENT", f"'{arg}'의 항목은 파일 경로(문자열){'나 트랙 번호(정수)' if allow_int else ''}"
                                           "입니다.", {"arg": arg, "entry": x})
    return v


def check_pairs(pairs) -> list[dict]:
    """[{name, ours, original}] -> [{name, ours: [str|int], original: [str]}] (shape only; files are checked later)."""
    if not isinstance(pairs, list) or not pairs or len(pairs) > MAX_PAIRS:
        raise EarError("BAD_ARGUMENT", f"'pairs'는 [{{name, ours, original}}, …] 목록(1–{MAX_PAIRS}개)입니다.", {})
    out, names = [], set()
    for i, p in enumerate(pairs):
        if not isinstance(p, dict) or set(p) - {"name", "ours", "original"} or not {"ours", "original"} <= set(p):
            raise EarError("BAD_ARGUMENT", f"pairs[{i}]는 {{name, ours, original}} 객체입니다.", {"index": i, "entry": p})
        nm = p.get("name", f"pair{i + 1}")
        if not isinstance(nm, str) or not nm.strip() or len(nm.strip()) > 80:
            raise EarError("BAD_ARGUMENT", f"pairs[{i}].name은 비어 있지 않은 문자열(80자 안)입니다.", {"index": i})
        nm = nm.strip()
        if nm in names:
            raise EarError("BAD_ARGUMENT", f"짝 이름이 겹칩니다: {nm}", {"index": i, "name": nm})
        names.add(nm)
        out.append({"name": nm, "ours": _entries(p["ours"], f"pairs[{i}].ours", True),
                    "original": _entries(p["original"], f"pairs[{i}].original", False)})
    return out


def check_sections(sections) -> list[dict] | None:
    """[{name, from_measure, to_measure} | {name, ranges: [[a, b], …]}] -> [{name, ranges: [(a, b)]}]."""
    if sections is None:
        return None
    if not isinstance(sections, list) or not sections or len(sections) > MAX_SECTIONS:
        raise EarError("BAD_ARGUMENT", "'sections'는 [{name, from_measure, to_measure} 또는 {name, ranges: [[첫, 끝], …]}] "
                                       f"목록(1–{MAX_SECTIONS}개)입니다.", {})
    out, names = [], set()
    for i, s in enumerate(sections):
        if not isinstance(s, dict) or not isinstance(s.get("name"), str) or not s["name"].strip():
            raise EarError("BAD_ARGUMENT", f"sections[{i}]에 name(문자열)이 필요합니다.", {"index": i, "entry": s})
        keys = set(s) - {"name"}
        if keys == {"from_measure", "to_measure"}:
            raw = [[s["from_measure"], s["to_measure"]]]
        elif keys == {"ranges"} and isinstance(s["ranges"], list) and s["ranges"]:
            raw = s["ranges"]
        else:
            raise EarError("BAD_ARGUMENT", f"sections[{i}]는 {{name, from_measure, to_measure}} 또는 "
                                           "{name, ranges: [[첫, 끝], …]}입니다.", {"index": i, "entry": s})
        ranges = []
        for rg in raw:
            if (not isinstance(rg, (list, tuple)) or len(rg) != 2
                    or any(isinstance(v, bool) or not isinstance(v, int) or v < 1 for v in rg) or rg[0] > rg[1]):
                raise EarError("BAD_ARGUMENT", f"sections[{i}]: 마디 범위는 1 이상 정수 [첫, 끝](첫 ≤ 끝)입니다.",
                               {"index": i, "range": rg})
            ranges.append((int(rg[0]), int(rg[1])))
        nm = s["name"].strip()
        if nm in names:
            raise EarError("BAD_ARGUMENT", f"구간 이름이 겹칩니다: {nm}", {"index": i, "name": nm})
        names.add(nm)
        out.append({"name": nm, "ranges": ranges})
    return out


def resolve_ours(entries: list, meta: dict, meta_path: Path, arg: str) -> list[Path]:
    """Paths and track numbers -> files. A track number names the render meta's files[] entries of that track (split
    'track' or 'part'; several part files of one track are all taken, so they sum to the track)."""
    out = []
    for x in entries:
        if isinstance(x, str):
            out.append(io.input_file(x, arg))
            continue
        if meta.get("split") not in ("track", "part"):
            raise EarError("BAD_ARGUMENT", f"'{arg}'의 트랙 번호 {x}: render_meta의 split이 'track'·'part'가 아니라 "
                                           "번호로 파일을 찾을 수 없습니다. 파일 경로를 주세요.",
                           {"arg": arg, "track": x, "split": meta.get("split")})
        hit = [f for f in meta.get("files") or [] if isinstance(f, dict) and f.get("tracks") == [x]
               and isinstance(f.get("path"), str)]
        if not hit:
            raise EarError("BAD_ARGUMENT", f"'{arg}'의 트랙 번호 {x}에 맞는 파일이 render_meta에 없습니다.",
                           {"arg": arg, "track": x})
        for f in hit:
            io.require_local(f["path"], arg)  # a path read from the meta file: no SMB to a host it names
            p = Path(f["path"])
            if not p.is_absolute():
                p = meta_path.parent / p
            out.append(io.input_file(str(p), arg))
    keys = [io._norm(p) for p in out]
    if len(set(keys)) != len(keys):
        raise EarError("BAD_ARGUMENT", f"'{arg}'에 같은 파일이 두 번 있습니다.", {"arg": arg, "files": [str(p) for p in out]})
    return out


# ---------------------------------------------------------------- audio -> frame energies

def _fit(x: np.ndarray, sr: int, fs: int, ch: int) -> np.ndarray:
    """Resample to fs (soxr) and play a mono file on every channel of the side."""
    if sr != fs and x.shape[0]:
        import librosa
        x = librosa.resample(x.T, orig_sr=sr, target_sr=fs, res_type="soxr_hq", axis=-1).T.astype(np.float32)
    if x.shape[1] == 1 and ch > 1:
        x = np.repeat(x, ch, axis=1)
    return x


class Side:
    """One side (ours or original): a shared sample rate, channel count, length and 1 ms frame grid. For every
    signal, `energy` keeps the cumulative K-weighted power (channels summed) at each frame boundary."""

    def __init__(self, name: str, paths: list[Path], mix_path: Path | None):
        self.name = name
        infos = {io._norm(p): io.probe(p) for p in paths + ([mix_path] if mix_path else [])}
        chans = {v["channels"] for v in infos.values()}
        if max(chans) > MAX_CHANNELS:
            raise EarError("BAD_ARGUMENT", f"{name}: 채널이 {MAX_CHANNELS}개보다 많은 파일은 받지 않습니다(모노·스테레오만).",
                           {"side": name, "channels": sorted(chans)})
        self.fs = max(v["sample_rate"] for v in infos.values())
        self.ch = max(chans)
        self.n = max(int(math.ceil(v["frames"] * self.fs / v["sample_rate"])) for v in infos.values())
        self.rates = sorted({v["sample_rate"] for v in infos.values()})
        self.channels = sorted(chans)
        self.k_frames = int(self.n // (FRAME_SEC * self.fs))
        self.idx = np.minimum(np.round(np.arange(self.k_frames + 1) * FRAME_SEC * self.fs).astype(np.int64), self.n)
        self.sos = k_weighting_sos(self.fs)

    def kweighted(self, path: Path) -> np.ndarray:
        from scipy.signal import sosfilt

        x, sr = io.read_audio(path)
        if not x.shape[0]:  # an empty file is a silent part (energy() reads it as zero power everywhere)
            return np.zeros((0, self.ch), dtype=np.float32)
        x = _fit(x, sr, self.fs, self.ch)
        return sosfilt(self.sos, x.astype(np.float64), axis=0).astype(np.float32)

    def energy(self, xk: np.ndarray) -> np.ndarray:
        """Cumulative power (sum over channels of squares) at the frame boundaries, float64."""
        cs = np.zeros(xk.shape[0] + 1, dtype=np.float64)
        step = 1 << 20
        acc = 0.0
        for a in range(0, xk.shape[0], step):
            sq = np.sum(xk[a:a + step].astype(np.float64) ** 2, axis=1)
            c = np.cumsum(sq) + acc
            cs[a + 1:a + 1 + sq.size] = c
            acc = c[-1] if c.size else acc
        return cs[np.minimum(self.idx, xk.shape[0])]

    def blocks(self, energy: np.ndarray, spans: list[tuple[float, float]]) -> np.ndarray:
        """Mean power of each 400 ms block laid from the start of every span (frames rounded to 1 ms)."""
        out = []
        for t0, t1 in spans:
            f0 = int(round(max(0.0, t0) / FRAME_SEC))
            f1 = min(self.k_frames, int(round(t1 / FRAME_SEC)))
            if f1 - f0 < BLOCK_FRAMES:
                continue
            st = np.arange(f0, f1 - BLOCK_FRAMES + 1, BLOCK_FRAMES)
            en = st + BLOCK_FRAMES
            samples = (self.idx[en] - self.idx[st]).astype(np.float64)
            e = energy[en] - energy[st]
            ok = samples > 0
            out.append(e[ok] / samples[ok])
        return np.concatenate(out) if out else np.zeros(0)


def lufs(block_ms: np.ndarray) -> tuple[float | None, int, int]:
    """(gated LUFS or None, blocks, blocks over the gate)."""
    if block_ms.size == 0:
        return None, 0, 0
    with np.errstate(divide="ignore"):
        lv = LUFS_OFFSET + 10.0 * np.log10(block_ms)
    keep = block_ms[lv > GATE_LUFS]
    if keep.size == 0:
        return None, int(block_ms.size), 0
    return LUFS_OFFSET + 10.0 * math.log10(float(np.mean(keep))), int(block_ms.size), int(keep.size)


def load_side(name: str, pair_files: list[list[Path]], mix_path: Path | None) -> tuple[Side, list[np.ndarray],
                                                                                      np.ndarray, list[str]]:
    """Frame energies of every pair's part (the sum of its files) and of the side's mix."""
    distinct: list[Path] = []
    for fs_ in pair_files:
        for p in fs_:
            if io._norm(p) not in {io._norm(q) for q in distinct}:
                distinct.append(p)
    side = Side(name, distinct, mix_path)
    at = {io._norm(p): i for i, p in enumerate(distinct)}
    how = tuple(tuple(at[io._norm(p)] for p in files) for files in pair_files), mix_path is not None
    parts, mix_e = io.kept([*distinct, *([mix_path] if mix_path is not None else [])], ("energies", how),
                           lambda: _energies(side, pair_files, mix_path))
    return side, list(parts), mix_e, ["mix_file", str(mix_path)] if mix_path is not None else ["sum_of_files"] + [str(p) for p in distinct]


def _energies(side: Side, pair_files: list[list[Path]], mix_path: Path | None) -> tuple[tuple[np.ndarray, ...], np.ndarray]:
    """(the energy of every pair's part, that of the mix)."""
    cache: dict[str, np.ndarray] = {}
    shared = {io._norm(p) for i, a in enumerate(pair_files) for p in a
              if any(io._norm(p) in {io._norm(q) for q in b} for j, b in enumerate(pair_files) if j != i)}
    mix_acc = None if mix_path is not None else np.zeros((side.n, side.ch), dtype=np.float32)
    mixed: set[str] = set()
    parts = []
    for files in pair_files:
        acc = None
        for p in files:
            key = io._norm(p)
            xk = cache.get(key)
            if xk is None:
                xk = side.kweighted(p)
                if key in shared:
                    cache[key] = xk
            if mix_acc is not None and key not in mixed:
                mix_acc[:xk.shape[0]] += xk[:side.n]
                mixed.add(key)
            if len(files) == 1:
                acc = xk
            else:
                if acc is None:
                    acc = np.zeros((side.n, side.ch), dtype=np.float32)
                acc[:xk.shape[0]] += xk[:side.n]
            del xk
        parts.append(side.energy(acc))
        del acc
    cache.clear()
    return tuple(parts), side.energy(side.kweighted(mix_path) if mix_path is not None else mix_acc)


# ---------------------------------------------------------------- time

def measure_table(meta: dict, align: dict, from_measure, to_measure) -> tuple[list[dict], list[str]]:
    """Measures of the render meta (inside from/to) that the align result also maps: {measure, ours: [(s, e)],
    original: [(s, e), ...]}. A measure inside which the arrangement jumps in the recording (align.cut_bars) has several
    original spans, in the order they are played. Warnings when the align was made from a render with other measure times."""
    from .align import cut_bars

    sel, cuts = io.select_measures(meta, from_measure, to_measure), cut_bars(align)
    amap = {}
    for m in align.get("measures") or []:
        try:
            amap[int(m["measure"])] = m
        except (KeyError, TypeError, ValueError):
            continue
    out, missing, off = [], [], []
    for m in sel:
        am = amap.get(m["measure"])
        try:
            o0, o1 = float(am["orig_start_sec"]), float(am["orig_end_sec"])
        except (TypeError, KeyError, ValueError):
            missing.append(m["measure"])
            continue
        rs = am.get("render_start_sec")
        if isinstance(rs, (int, float)) and abs(float(rs) - m["start_sec"]) > ALIGN_MISMATCH_SEC:
            off.append((m["measure"], float(rs) - m["start_sec"]))
        cut = cuts.get(m["measure"])
        out.append({"measure": m["measure"], "ours": [(m["start_sec"], m["end_sec"])], "original": cut.bar if cut else [(o0, o1)]})
    if not out:
        raise EarError("BAD_ARGUMENT", "align_json에 고른 마디가 없습니다.",
                       {"measures": [m["measure"] for m in sel][:20]})
    warns = []
    if missing:
        warns.append(f"align_json에 없는 마디 {len(missing)}개는 뺐습니다: "
                     + ", ".join(str(x) for x in missing[:12]) + (" …" if len(missing) > 12 else ""))
    if off:
        worst = max(off, key=lambda t: abs(t[1]))
        warns.append(f"align_json의 렌더 마디 시각이 render_meta와 {len(off)}마디에서 {ALIGN_MISMATCH_SEC:g}초 넘게 다릅니다"
                     f"(가장 큰 곳 {worst[0]}마디 {worst[1]:+.3f}초): 다른 렌더로 만든 정렬일 수 있습니다.")
    return out, warns


def check_mix_length(table: list[dict], side: str, mix_path: Path | None, arg: str) -> None:
    """A mix file must reach the end of the measured span on its side (one block of slack): past its end its blocks
    would fall under the gate and the mix level would be averaged over a prefix only."""
    if mix_path is None:
        return
    dur = io.probe(mix_path)["duration_sec"]
    end = max(t1 for m in table for _, t1 in m[side])
    if dur < end - BLOCK_SEC:
        raise EarError("BAD_ARGUMENT", f"'{arg}' 파일은 {dur:.1f}초에서 끝나는데 잴 범위는 {end:.1f}초까지입니다. 믹스가 "
                                       "짧으면 믹스 크기를 앞부분으로만 재게 됩니다. 곡 전체 길이의 믹스를 주거나 "
                                       "to_measure로 범위를 줄여 주세요.",
                       {"arg": arg, "path": str(mix_path), "duration_sec": r(dur), "span_end_sec": r(end)})


def spans(table: list[dict], ranges: list[tuple[int, int]]) -> tuple[list[int], dict[str, list[tuple[float, float]]]]:
    """Measures of the ranges that are in the table, and per side the time spans of their runs of neighbouring
    measures. Each side is cut on its own: a run ends at a gap in the table, and also on a side where the next
    measure does not start where the previous one ended (a skipped or reordered part in a segmented align file) or where the
    recording jumps inside a measure, so audio the arrangement leaves out is never measured and no span runs backwards."""
    pos = {m["measure"]: i for i, m in enumerate(table)}
    idx = sorted({pos[n] for a, b in ranges for n in range(a, b + 1) if n in pos})
    sp: dict[str, list[tuple[float, float]]] = {}
    for s in SIDES:
        runs: list[list[float]] = []
        prev = None
        for i in idx:
            for n, (t0, t1) in enumerate(table[i][s]):
                if (n == 0 and runs and i == prev + 1 and table[i]["measure"] == table[prev]["measure"] + 1
                        and abs(t0 - runs[-1][1]) <= CONTIGUOUS_SEC):
                    runs[-1][1] = t1
                else:
                    runs.append([t0, t1])
            prev = i
        sp[s] = [(a, b) for a, b in runs]
    return [table[i]["measure"] for i in idx], sp


def windows(table: list[dict], size: int) -> list[dict]:
    first, last = table[0]["measure"], table[-1]["measure"]
    out = []
    a = first
    while a <= last:
        b = min(last, a + size - 1)
        out.append({"name": f"{a}–{b}", "ranges": [(a, b)]})
        a = b + 1
    return out


# ---------------------------------------------------------------- judging

def near_silent(silent_below: float) -> float:
    """Up to which level a side still counts as silent beside a silent one."""
    return max(silent_below, min(silent_below + NEAR_LU, NEAR_TOP_LU))


def judge(ours: dict, orig: dict, threshold: float, silent_below: float) -> tuple[str, float | None]:
    """Status of one pair in one section from the two sides' {part_lufs, mix_lufs, level_lu, heard_lu}."""
    def silent(s):
        return s["part_lufs"] is None or (s["level_lu"] is not None and s["level_lu"] <= silent_below)

    def lowest(s):
        return -math.inf if s["part_lufs"] is None else min(s["level_lu"], s.get("heard_lu", s["level_lu"]))

    if ours["mix_lufs"] is None or orig["mix_lufs"] is None:
        return "no_data", None
    so, sr_ = silent(ours), silent(orig)
    low, high = sorted((lowest(ours), lowest(orig)))
    if low <= silent_below and high <= near_silent(silent_below):
        return "both_silent", None
    if so:
        return "ours_silent", None
    if sr_:
        return "original_silent", None
    d = round(ours["level_lu"] - orig["level_lu"], 2)  # judged on the number that is written
    if d > threshold:
        return "ours_louder", d
    if d < -threshold:
        return "ours_quieter", d
    return "ok", d


class Analysis:
    def __init__(self, table, sides: dict, parts: dict, mixes: dict, pair_names: list[str], threshold: float,
                 silent_below: float):
        self.table, self.sides, self.parts, self.mixes = table, sides, parts, mixes
        self.pairs, self.threshold, self.silent_below = pair_names, threshold, silent_below
        _, sp = spans(table, [(table[0]["measure"], table[-1]["measure"])])
        self.song = {s: lufs(sides[s].blocks(mixes[s], sp[s]))[0] for s in SIDES}  # each side's mix over the whole song

    def section(self, name: str, ranges: list[tuple[int, int]]) -> dict:
        measures, sp = spans(self.table, ranges)
        rec = {"name": name, "ranges": [list(x) for x in ranges], "measures": len(measures),
               "from_measure": measures[0] if measures else None, "to_measure": measures[-1] if measures else None}
        if not measures:
            rec["pairs"] = [{"pair": p, "status": "no_data", "diff_lu": None, "flag": None} for p in self.pairs]
            return rec
        mix = {}
        for s in SIDES:
            blocks = self.sides[s].blocks(self.mixes[s], sp[s])
            floor = 0.0 if self.song[s] is None else 10 ** ((self.song[s] - QUIET_MIX_LU - LUFS_OFFSET) / 10)
            mix[s] = (lufs(blocks)[0], max(float(blocks.mean()) if blocks.size else 0.0, floor))
        rows = []
        for i, p in enumerate(self.pairs):
            side_vals = {}
            for s in SIDES:
                blocks = self.sides[s].blocks(self.parts[s][i], sp[s])
                lv, nb, ng = lufs(blocks)
                ml, beside = mix[s]
                heard = float(blocks.mean()) / beside if blocks.size and beside else 0.0
                side_vals[s] = {"part_lufs": r(lv, 2), "mix_lufs": r(ml, 2),
                                "level_lu": r(lv - ml, 2) if lv is not None and ml is not None else None,
                                "heard_lu": r(10 * math.log10(heard), 2) if heard > 0 else None,
                                "blocks": nb, "gated_blocks": ng}
            status, d = judge(side_vals["ours"], side_vals["original"], self.threshold, self.silent_below)
            rows.append({"pair": p, "ours_lu": side_vals["ours"]["level_lu"],
                         "original_lu": side_vals["original"]["level_lu"], "diff_lu": r(d, 2), "status": status,
                         "flag": ({"kind": status, "advice": ADVICE} if status in FLAGGED else None),
                         "ours": side_vals["ours"], "original": side_vals["original"]})
        rec["original_sec"] = [[r(a), r(b)] for a, b in sp["original"]]
        rec["ours_sec"] = [[r(a), r(b)] for a, b in sp["ours"]]
        rec["pairs"] = rows
        return rec


def merge_runs(an: Analysis, wins: list[dict]) -> list[dict]:
    """Neighbouring windows that are flagged the same way for a pair become one run, measured again as a whole.

    Gated block averages do not add up linearly (the mix level and the number of blocks over the gate change from
    window to window), so the merged span can come out with another status than its windows: under the threshold,
    the other way round, silent, or audible where every window was silent. Such a run is not merged: each of its
    windows is listed on its own, with its own number. So every item's status, number and direction agree."""
    out = []
    for i, p in enumerate(an.pairs):
        run: list[dict] = []

        def item(windows_: list[dict], row: dict) -> dict:
            a, b = windows_[0]["from_measure"], windows_[-1]["to_measure"]
            return {"pair": p, "name": f"{a}–{b}", "from_measure": a, "to_measure": b, "ranges": [[a, b]],
                    "status": row["status"], "diff_lu": row["diff_lu"],
                    "ours_lu": row["ours_lu"], "original_lu": row["original_lu"],
                    "status_of_merged_span": row["status"],
                    "windows": [{"name": w["name"], "diff_lu": w["pairs"][i]["diff_lu"]} for w in windows_],
                    "flag": {"kind": row["status"], "advice": ADVICE}, "kind": "window_run"}

        def close():
            if not run:
                return
            if len(run) > 1:
                a, b = run[0]["from_measure"], run[-1]["to_measure"]
                row = an.section(f"{a}–{b}", [(a, b)])["pairs"][i]
                if row["status"] == run[0]["pairs"][i]["status"]:
                    out.append(item(run, row))
                    return
            for w in run:
                out.append(item([w], w["pairs"][i]))

        for w in wins:
            st = w["pairs"][i]["status"]
            if st in FLAGGED and run and run[-1]["pairs"][i]["status"] == st \
                    and w["from_measure"] is not None and run[-1]["to_measure"] is not None \
                    and _adjacent(an.table, run[-1]["to_measure"], w["from_measure"]):
                run.append(w)
                continue
            close()
            run = [w] if st in FLAGGED else []
        close()
    return out


def both_silent(an: Analysis, secs: list[dict], wins: list[dict]) -> list[dict]:
    """The sections, and the runs of neighbouring windows, in which a pair is silent on both sides. The levels are heard_lu,
    of a run the highest of its windows; None = nothing at all."""
    out = []
    for i, p in enumerate(an.pairs):
        runs: list[tuple[str, list[dict]]] = [(s["name"], [s]) for s in secs if s["pairs"][i]["status"] == "both_silent"]
        open_run: list[dict] = []
        for w in wins:
            if w["pairs"][i]["status"] != "both_silent":
                open_run = []
            elif open_run and _adjacent(an.table, open_run[-1]["to_measure"], w["from_measure"]):
                open_run.append(w)
            else:
                open_run = [w]
                runs.append(("", open_run))
        for name, ws in runs:
            top = {s: max((v for w in ws if (v := w["pairs"][i][s]["heard_lu"]) is not None), default=None) for s in SIDES}
            out.append({"pair": p, "name": name or f"{ws[0]['from_measure']}–{ws[-1]['to_measure']}",
                        "from_measure": ws[0]["from_measure"], "to_measure": ws[-1]["to_measure"], "ranges": ws[0]["ranges"] if name
                        else [[ws[0]["from_measure"], ws[-1]["to_measure"]]], "ours_heard_lu": top["ours"],
                        "original_heard_lu": top["original"], "kind": "section" if name else "window_run"})
    return out


def no_data(secs: list[dict], wins: list[dict]) -> list[dict]:
    """The sections, and the runs of neighbouring windows, that could not be measured: no measure of the table in them, too
    short for one block, or a mix without sound on one side. That is so for every pair at once. Name and ranges are the
    bars asked for; from_measure and to_measure the first and last of them in the table, None when it has none."""
    def item(name, ws):
        a, b = ws[0]["ranges"][0][0], ws[-1]["ranges"][-1][1]
        inside = [w[k] for w in ws for k in ("from_measure", "to_measure") if w[k] is not None]
        return {"name": name or f"{a}–{b}", "from_measure": min(inside, default=None), "to_measure": max(inside, default=None),
                "ranges": ws[0]["ranges"] if name else [[a, b]], "kind": "section" if name else "window_run"}

    def unmeasured(sec):
        return all(p["status"] == "no_data" for p in sec["pairs"])

    runs = [list(ws) for empty, ws in groupby(wins, unmeasured) if empty]  # windows follow one another without a gap
    return [item(s["name"], [s]) for s in secs if unmeasured(s)] + [item("", ws) for ws in runs]


def _adjacent(table: list[dict], a: int, b: int) -> bool:
    nums = [m["measure"] for m in table]
    return a in nums and b in nums and nums.index(b) == nums.index(a) + 1


def sort_flagged(items: list[dict]) -> list[dict]:
    """Numbers first (largest |difference| first), then one-sided silence (longest first). Every item is kept."""
    num = [x for x in items if x["status"] in ("ours_louder", "ours_quieter") and x["diff_lu"] is not None]
    rest = [x for x in items if not any(x is y for y in num)]
    num.sort(key=lambda x: -abs(x["diff_lu"]))
    rest.sort(key=lambda x: -((x["to_measure"] or 0) - (x["from_measure"] or 0)))
    return num + rest


def run_loudness(pair_specs: list[dict], ours_files: list[list[Path]], orig_files: list[list[Path]],
                 ours_mix: Path | None, orig_mix: Path | None, table: list[dict], sections: list[dict] | None,
                 window_measures: int, threshold: float, silent_below: float) -> dict:
    sides, parts, mixes, mix_info = {}, {}, {}, {}
    for s, files, mp in (("ours", ours_files, ours_mix), ("original", orig_files, orig_mix)):
        side, pe, me, kind = load_side(s, files, mp)
        sides[s], parts[s], mixes[s] = side, pe, me
        mix_info[s] = {"kind": kind[0], "files": kind[1:], "sample_rate": side.fs, "channels": side.ch,
                       "input_sample_rates": side.rates, "input_channels": side.channels}
    names = [p["name"] for p in pair_specs]
    an = Analysis(table, sides, parts, mixes, names, threshold, silent_below)
    whole = an.section("whole song", [(table[0]["measure"], table[-1]["measure"])])
    named = [an.section(s["name"], s["ranges"]) for s in sections] if sections else []
    wins = [an.section(w["name"], w["ranges"]) for w in windows(table, window_measures)] if window_measures else []
    flagged = []
    for sec in named:
        for row in sec["pairs"]:
            if row["flag"]:
                flagged.append({"pair": row["pair"], "name": sec["name"], "from_measure": sec["from_measure"],
                                "to_measure": sec["to_measure"], "ranges": sec["ranges"], "status": row["status"],
                                "diff_lu": row["diff_lu"], "ours_lu": row["ours_lu"],
                                "original_lu": row["original_lu"], "flag": row["flag"], "kind": "section"})
    runs = merge_runs(an, wins) if wins else []
    for x in runs:  # a run over the whole song says what the whole-song row says; kept in JSON, left out of the text
        x["same_as_whole_song"] = (x["from_measure"] == whole["from_measure"] and x["to_measure"] == whole["to_measure"])
    flagged = sort_flagged(flagged + runs)
    rows = [row for sec in (whole, *named, *wins) for row in sec["pairs"]]
    return {"whole_song": whole, "sections": named, "windows": wins, "flagged": flagged,
            "both_silent": both_silent(an, named, wins), "no_data": no_data(named, wins),
            "places": len(rows), "compared_places": sum(map(_compared, rows)), "mix": mix_info,
            "method": {
                "level": "part LUFS - mix LUFS of the same side; difference = ours - original (LU)",
                "loudness": ("ITU-R BS.1770 K-weighting (balance.k_weighting_sos at each side's sample rate), "
                             "channel powers summed, 400 ms non-overlapping blocks from the start of each span, "
                             f"absolute gate {GATE_LUFS:g} LUFS, no relative gate; block starts rounded to 1 ms"),
                "time": ("ours: render_meta measure table; original: align_json per-measure orig_start_sec/"
                         "orig_end_sec; a section's measures split into runs of neighbouring measures, cut on each "
                         f"side where a measure starts more than {CONTIGUOUS_SEC:g} s from the previous one's end"),
                "mix": "sum of every distinct file of the side unless a mix file is given",
                "silence_rule": (f"a side's part is silent when no block passes the gate or its level is at or below "
                                 f"{silent_below:g} LU under its mix; one-sided silence is flagged without a number"),
                "both_silent_rule": (f"one side at or below {silent_below:g} LU and the other at or below "
                                     f"{near_silent(silent_below):g} LU, each by the lower of level_lu and heard_lu (all blocks of "
                                     "the section, under its mix, which counts as no quieter than "
                                     f"{QUIET_MIX_LU:g} LU under the whole song's); not flagged"),
                "places": ("each pair in the whole song, in each section and in each window; compared = neither both_silent "
                           "nor no_data"),
                "flag_rule": f"|difference| > {threshold:g} LU, or one-sided silence; advice '{ADVICE}'",
                "windows": (f"{window_measures} measures, neighbouring windows flagged the same way merged and "
                            "measured again as one span; kept merged only when that span has the same status, "
                            "otherwise each window is listed on its own" if window_measures else None),
                "multi_channel": "mono files on a stereo side are played on both channels; at most 2 channels",
                "resampling": "files of one side resampled (soxr_hq) to the highest sample rate of that side",
                "threshold_lu": threshold, "silent_below_lu": silent_below, "block_sec": BLOCK_SEC,
                "gate_lufs": GATE_LUFS, "frame_sec": FRAME_SEC}}


# ---------------------------------------------------------------- text

_STATUS_TEXT = {"ours_louder": "편곡이 더 큼", "ours_quieter": "편곡이 더 작음",
                "ours_silent": "편곡 쪽이 거의 안 들림", "original_silent": "원곡 쪽이 거의 안 들림"}


def _f(v) -> str:
    return "-" if v is None else f"{v:+.1f}"


def _compared(row: dict) -> bool:
    return row["status"] not in ("both_silent", "no_data")


def _numeric(x: dict) -> bool:
    return x["diff_lu"] is not None and x["status"] in ("ours_louder", "ours_quieter")


def _measures_text(x: dict, whole: dict) -> str:
    """'9–16, 41–48마디' for an item of several ranges (each cut to the measured measures), else 'a–b마디'."""
    rg = x.get("ranges") or []
    if len(rg) > 1 and whole["from_measure"] is not None:
        lo, hi = whole["from_measure"], whole["to_measure"]
        cut = [(max(a, lo), min(b, hi)) for a, b in rg if max(a, lo) <= min(b, hi)]
        if len(cut) > 1:
            return ", ".join(f"{a}–{b}" if a != b else f"{a}" for a, b in cut) + "마디"
    if x["from_measure"] is None and x["kind"] == "section":  # no measured measure in it: as it was asked for
        return ", ".join(f"{a}–{b}" if a != b else f"{a}" for a, b in rg) + "마디"
    a, b = rg[0] if x["kind"] == "window_run" else (x["from_measure"], x["to_measure"])
    return f"{a}–{b}마디"


def _where(x: dict, whole: dict) -> str:
    return f"{x['name']}({_measures_text(x, whole)})" if x["kind"] == "section" else _measures_text(x, whole)


def _nothing_over(res: dict, threshold: float) -> str:
    """The closing line when no place is listed. It claims no more than what was compared."""
    rows = res["whole_song"]["pairs"]
    total, done, done_whole = res["places"], res["compared_places"], sum(map(_compared, rows))
    loud = any(row["status"] in FLAGGED for row in rows)
    if not done:
        return "비교한 곳이 없습니다. 크기가 맞는지는 알 수 없습니다."
    if total == len(rows):
        return "곡 전체만 쟀습니다. 구간마다 어떤지는 알 수 없습니다." if loud else \
            f"곡 전체만 쟀습니다. {_part(total, done)}기준(±{threshold:g} LU)을 넘는 곳은 없습니다."
    if loud and done == done_whole:
        return "곡 전체 외에는 비교한 곳이 없습니다."
    return f"{_part(total, done)}{'곡 전체 외에 따로 ' if loud else ''}기준(±{threshold:g} LU)을 넘는 곳은 없습니다."


def _part(total: int, done: int) -> str:
    return f"{total}곳 중 {done}곳을 비교했고, 그 가운데 " if done < total else ""


def summary_lines(res: dict, threshold: float, silent_below: float, top_n: int) -> list[str]:
    whole = res["whole_song"]
    mi = res["mix"]
    mix_txt = {s: ("믹스 파일" if mi[s]["kind"] == "mix_file" else f"파일 {len(mi[s]['files'])}개의 합") for s in SIDES}
    lines = [f"{whole['from_measure']}–{whole['to_measure']}마디, 짝 {len(whole['pairs'])}개: 각 파트가 자기 믹스 안에서 "
             f"차지하는 크기(LU)를 편곡과 원곡에서 비교(믹스: 편곡 {mix_txt['ours']}, 원곡 {mix_txt['original']}). "
             f"기준 ±{threshold:g} LU"]
    for row in whole["pairs"]:
        tail = ""
        if row["status"] in FLAGGED:
            tail = f" — {_STATUS_TEXT[row['status']]}, 들어 보고 판단"
        elif row["status"] == "both_silent":
            tail = " — 양쪽 모두 거의 안 들림"
        elif row["status"] == "no_data":
            tail = " — 구간이 너무 짧거나 믹스가 무음"
        lines.append(f"· 곡 전체 {row['pair']}: 편곡 {_f(row['ours_lu'])}, 원곡 {_f(row['original_lu'])}, "
                     f"차이 {_f(row['diff_lu'])} LU{tail}")
    status = {row["pair"]: row["status"] for row in whole["pairs"]}

    def said(x: dict, st: str) -> bool:
        """The row of the whole song has said it already: windows over all of it, with the same status."""
        return (x["kind"] == "window_run" and status[x.get("pair", whole["pairs"][0]["pair"])] == st
                and (x["from_measure"], x["to_measure"]) == (whole["from_measure"], whole["to_measure"]))

    gone = [x for x in res["both_silent"] if not said(x, "both_silent")]
    unmeasured = [x for x in res["no_data"] if not said(x, "no_data")]
    fl = [x for x in res["flagged"] if not x.get("same_as_whole_song")]
    if fl:
        has_num = any(_numeric(x) for x in fl)
        order = ("차이 큰 순, 이어서 한쪽 무음" if has_num and len(fl) > sum(map(_numeric, fl))
                 else "차이 큰 순" if has_num else "한쪽 무음, 긴 순")
        lines.append(f"들어 볼 곳 {len(fl)}곳({order}):")
        for x in fl[:top_n]:
            where = _where(x, whole)
            if _numeric(x):
                lines.append(f"· {x['pair']} {where}: {x['diff_lu']:+.1f} LU, {_STATUS_TEXT[x['status']]} — 들어 보고 판단")
            else:
                lines.append(f"· {x['pair']} {where}: {_STATUS_TEXT[x['status']]}(믹스보다 {abs(silent_below):g} LU 이상 "
                             "작거나 무음) — 들어 보고 판단")
        if len(fl) > top_n:
            lines.append(f"… 그 밖에 {len(fl) - top_n}곳은 JSON의 flagged에 있습니다.")
    else:
        lines.append(_nothing_over(res, threshold))
    for head, items in ((f"양쪽 모두 거의 안 들려 차이 목록에서 뺀 곳({len(gone)}곳)", gone),
                        (f"재지 못한 곳({len(unmeasured)}곳, 잰 마디 밖이거나 너무 짧거나 믹스가 무음)", unmeasured)):
        if items:
            lines.append(f"{head}: " + ", ".join((f"{x['pair']} " if "pair" in x else "") + _where(x, whole) for x in items[:top_n])
                         + (f" 외 {len(items) - top_n}곳" if len(items) > top_n else ""))
    lines.append("주의: 원곡 스템은 모델이 나눈 것이라 악기끼리 소리가 조금씩 섞여 있습니다. 차이는 '들어 볼 곳'이라는 뜻이고, "
                 "판단은 귀로 합니다.")
    return lines
