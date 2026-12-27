"""listening files: phone_version (one file -> phone WAV) and excerpt_ab (A = render, B = original or a second render).

Phone format = mono PCM_16 at 22.05 kHz, peak-normalised to 0.98. With phone false an excerpt keeps the sample rate, the channels and
the PCM depth of its source; a source in floating point is written as PCM_16, which phones and every editor open, and only
``float_wav`` writes 32-bit float. The 16-bit write is libsndfile's in both cases: the next lower step, no dither.
Output rule (differs from the JSON tools): these tools write *new* audio files whose names never equal an input
(suffix "_폰용", "_A_우리", "_B_원곡"), so they may write next to / below the input folder (the project's
`렌더/<곡>/변형/폰용/` layout). Protected folders (project file, --protect) are still refused (PROTECTED_PATH), a target equal
to an input is refused, and an existing target needs overwrite: true (EXISTS).

excerpt_ab promises one thing: A and B start on the same beat of the same bar and run through the same bars. Where the
given map cannot keep that it says so (warnings) or refuses (a cut of the arrangement inside the asked bars):
- ``grid`` + ``render_meta``: B is placed by the score's own bars (ticks), so a bar of another length is no problem.
- Any ``grid`` claims one constant tempo for the recording. ``tempo_warning`` speaks when the render changes tempo, and
  ``placement`` listens to both files: it warns when the recording fits clearly better a little earlier or later, and says
  so when it cannot tell.
- ``align_json``: the bar table of the align result; its doubts are passed on (align.align_doubts).
- B a second render (``b_wav`` + ``b_meta``, plan_versions): each side is placed by its own bar table.

The joined file (join_pairs) plays every window's two sides one after the other. Its names are ASCII only.
"""
from __future__ import annotations

import logging
import math
import os
import re
from pathlib import Path
from typing import Any

from . import io
from .io import EarError, r

log = logging.getLogger("mabiear.listen")

PHONE_SR = 22050
PHONE_PEAK = 0.98
WAV_SUBTYPES = ("PCM_16", "PCM_24", "PCM_32", "FLOAT")     # what is written, by depth
FLOAT_SUBTYPES = ("FLOAT", "DOUBLE")                       # of a source: samples that may lie above full scale


# ---------------------------------------------------------------- paths

def check_dir(d: Path, arg: str) -> Path:
    """The write gate (PROJECT_FILE_NOT_USED) and the protected folders: io.check_write_dir, the check every output
    folder of this server passes."""
    return io.check_write_dir(d, arg)


def check_target(value: Any, arg: str, inputs: list[Path], overwrite: bool) -> Path:
    """An output WAV path: absolute, .wav, outside protected roots, not an input, EXISTS unless overwrite."""
    if isinstance(value, Path):
        value = str(value)
    if not isinstance(value, str) or not value.strip():
        raise EarError("BAD_ARGUMENT", f"'{arg}'는 절대 경로 문자열이어야 합니다.", {arg: value})
    io.check_path_syntax(value.strip(), arg)
    p = Path(value.strip())
    if not p.is_absolute() or p.suffix.lower() != ".wav":
        raise EarError("BAD_ARGUMENT", f"'{arg}'는 .wav로 끝나는 절대 경로여야 합니다.", {arg: value})
    check_dir(p.parent, arg)
    if any(io._norm(p) == io._norm(i) for i in inputs):
        raise EarError("PROTECTED_PATH", "출력 파일이 입력 파일과 같습니다.", {"path": str(p)})
    if p.exists() and not overwrite:
        raise EarError("EXISTS", f"이미 파일이 있습니다(덮어쓰려면 overwrite: true): {p}", {"path": str(p)})
    return p


def out_dir_arg(value: Any, default: Path) -> Path:
    if value in (None, ""):
        return check_dir(default, "out_dir")
    if not isinstance(value, str):
        raise EarError("BAD_ARGUMENT", "'out_dir'는 절대 경로 문자열이어야 합니다.", {"out_dir": value})
    io.check_path_syntax(value.strip(), "out_dir")
    d = Path(value.strip())
    if not d.is_absolute():
        raise EarError("BAD_ARGUMENT", "'out_dir'는 절대 경로여야 합니다.", {"out_dir": value})
    return check_dir(d, "out_dir")


def write_wav(target: Path, y, sr: int, subtype: str, overwrite: bool) -> None:
    """Atomic WAV write: io.write_audio (every file this server writes goes through io's primitives)."""
    io.write_audio(target, y, sr, subtype, overwrite)


# ---------------------------------------------------------------- audio

def read_native(path: Path):
    """(frames x channels float32, sr, subtype)."""
    y, sr = io.read_audio(path)
    return y, sr, io.probe(path)["subtype"]


def to_phone_mono(y2d, sr: int, target_sr: int):
    import numpy as np

    y = y2d.mean(axis=1).astype(np.float32)
    if sr != target_sr and y.size:
        import librosa
        y = librosa.resample(y, orig_sr=sr, target_sr=target_sr, res_type="soxr_hq").astype(np.float32)
    return y


def scale_peak(y, peak: float, normalize: bool):
    """normalize: scale to exactly `peak` (up or down). Otherwise only scale down when above `peak`. Returns (y, gain)."""
    import numpy as np

    m = float(np.max(np.abs(y))) if y.size else 0.0
    if m <= 1e-12:
        return y, 1.0
    g = peak / m if (normalize or m > peak) else 1.0
    return (y * g).astype(np.float32), g


def cut(y, sr: int, start_sec: float, dur_sec: float):
    """Cut [start, start+dur) from y (1-D or frames x ch), zero-padding outside. Returns (seg, pad_start, pad_end)."""
    import numpy as np

    n = int(round(dur_sec * sr))
    x = start_sec * sr  # truncate toward zero (+1e-6 against float noise)
    s = int(math.copysign(math.floor(abs(x) + 1e-6), x))
    out = np.zeros((n,) + tuple(y.shape[1:]), dtype=np.float32)
    a, b = max(0, s), min(y.shape[0], s + n)
    if b > a:
        out[a - s:b - s] = y[a:b]
    pad_start = max(0, min(n, -s))
    pad_end = max(0, min(n, s + n - y.shape[0]))
    return out, pad_start / sr, pad_end / sr


def _stats(y, sr: int, path: Path) -> dict:
    import numpy as np

    pk = float(np.max(np.abs(y))) if y.size else 0.0
    return {"duration_sec": r(y.shape[0] / sr, 3), "peak": r(pk, 4), "peak_dbfs": r(io.db(pk), 2),
            "size_bytes": path.stat().st_size, "sample_rate": sr}


# ---------------------------------------------------------------- phone_version

def mono_loss(sides: list[tuple[str, Path, list]], seconds: bool = False) -> dict | None:
    """The ``stereo`` block of a mono file made of ``sides`` = [(name, file, [(measure, start, end)])]: what the fold of
    left and right loses in it. None when nothing does."""
    from . import stereo

    lo, hi = stereo.CHROMA_RANGE
    return stereo.mono_block([dict(name=n, plus=[p], spans=spans, lo=lo, hi=hi) for n, p, spans in sides], seconds)


def phone_loss(src: Path) -> dict | None:
    """``mono_loss`` of a whole file, by its seconds."""
    sec = io.probe(src)["duration_sec"]
    spans = [(i, float(i), min(i + 1.0, sec)) for i in range(math.ceil(sec))]
    return io.kept_block(src, ("lost in mono",), lambda: mono_loss([("input", src, spans)], seconds=True))


def heard_spans(windows: list[dict], side: str) -> list[tuple[int, float, float]]:
    """The seconds of one side ("A" or "B") that its excerpts hold, by measure; the lead-in belongs to the first measure of
    a window, the tail to its last."""
    col, start, out = 1 if side == "A" else 2, f"{side.lower()}_start_sec", []
    for w in windows:
        ends = [*(b[col] for b in w["bars"][1:]), w[start] + w["length_sec"]]
        starts = [w[start], *ends[:-1]]
        out += [(b[0], max(0.0, x), y) for b, x, y in zip(w["bars"], starts, ends)]
    return out


def run_phone_version(src: Path, target: Path, sample_rate: int, peak: float, normalize: bool, overwrite: bool) -> dict:
    y2, sr, sub = read_native(src)
    in_peak = float(abs(y2).max()) if y2.size else 0.0
    y = to_phone_mono(y2, sr, sample_rate)
    y, g = scale_peak(y, peak, normalize)
    write_wav(target, y, sample_rate, "PCM_16", overwrite)
    st = _stats(y, sample_rate, target)
    return {"out_path": str(target), **st, "channels": 1, "subtype": "PCM_16", "gain_db": r(20 * math.log10(g), 2),
            "input": {"path": str(src), "sample_rate": sr, "channels": int(y2.shape[1]), "subtype": sub,
                      "duration_sec": r(y2.shape[0] / sr, 3), "peak": r(in_peak, 4)}}


# ---------------------------------------------------------------- excerpt_ab

def parse_measures(v: Any) -> list[tuple[int, int]]:
    def is_int(x):
        return isinstance(x, int) and not isinstance(x, bool)

    if isinstance(v, list) and len(v) == 2 and all(is_int(x) for x in v):
        v = [v]
    ok = isinstance(v, list) and 1 <= len(v) <= 64 and all(
        isinstance(p, list) and len(p) == 2 and all(is_int(x) for x in p) and 1 <= p[0] <= p[1] for p in v)
    if not ok:
        raise EarError("BAD_ARGUMENT", "'measures'는 [첫 마디, 끝 마디](1부터, 첫 ≤ 끝) 하나 또는 그 목록(64개까지)입니다.",
                       {"measures": v})
    return [(p[0], p[1]) for p in v]


def parse_grid(g: Any, by_score: bool = False) -> dict:
    """grid 인자. by_score(render_meta 를 함께 줌): 마디 길이는 악보에서 읽으므로 beats_per_measure 를 안 주면 비워 둔다."""
    allowed = {"bpm", "measure1_sec", "beats_per_measure", "measure_offset"}
    if not isinstance(g, dict) or set(g) - allowed or not {"bpm", "measure1_sec"} <= set(g):
        raise EarError("BAD_ARGUMENT", "'grid'는 {\"bpm\": 숫자, \"measure1_sec\": 숫자, \"beats_per_measure\": 정수(기본 4), "
                       "\"measure_offset\": 정수(기본 1)}입니다.", {"grid": g})

    def num(x, k, lo, hi):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not (lo <= float(x) <= hi):
            raise EarError("BAD_ARGUMENT", f"grid.{k}가 잘못됐습니다({lo}~{hi}).", {"grid": g})
        return float(x)

    def whole(x, k, lo, hi):
        if isinstance(x, bool) or not isinstance(x, int) or not lo <= x <= hi:
            raise EarError("BAD_ARGUMENT", f"grid.{k}는 {lo}~{hi} 정수입니다.", {"grid": g})
        return x

    bpm = num(g["bpm"], "bpm", 20.0, 400.0)
    m1 = num(g["measure1_sec"], "measure1_sec", -36000.0, 36000.0)
    bp = None if by_score and "beats_per_measure" not in g else whole(g.get("beats_per_measure", 4), "beats_per_measure", 1, 16)
    mo = whole(g.get("measure_offset", 1), "measure_offset", 1, 100000)
    return {"bpm": bpm, "measure1_sec": m1, "beats_per_measure": bp, "measure_offset": mo,
            "measure_sec": None if bp is None else 60.0 / bpm * bp}


TPQ = 96                            # 악보의 4분음표 틱
BEAT_TICKS = (24, 48, 96, 144, 192)  # bpm이 세는 박으로 받는 음표: 16분, 8분, 4분, 점4분, 2분
SAME_BEAT = 0.5                     # A와 B가 이만큼(박)보다 벌어지면 다른 박을 내는 것
TEMPO_TOL_SEC = 0.05                # 렌더의 템포 변화가 B의 자리에 주는 차이가 이보다 크면 알린다
CHECK_WIDE_SEC = 24.0               # 소리로 자리 확인: 견주는 길이(구간이 짧으면 앞뒤로 넓힘). 짧으면 비슷한 화음에 속는다
CHECK_NEAR_SEC = 8.0                # 더 잘 맞는 자리는 구간 바로 둘레만 봐도 더 잘 맞아야 한다
CHECK_MIN_SEC = 4.0                 # 견줄 소리가 이보다 짧으면 판단하지 않는다
CHECK_REACH_BARS = 2.0              # 찾아보는 범위(마디, 앞뒤로)와 그 하한·상한(초)
CHECK_REACH_SEC = (2.5, 10.0)
CHECK_STEP_SEC = 0.05
CHECK_HERE_SEC = 0.15               # 이만큼 안의 차이는 같은 자리로 본다
CHECK_GAIN = 0.1                    # 다른 자리가 이만큼 넘게 잘 맞으면 그 자리를 알린다. 그보다 조금 나으면 '확인 못 함'
EDGE_SEC = 0.01                     # 이은 파일에서 발췌의 양끝을 이만큼 여리게 열고 닫는다
CHECK_SURE = 0.01                   # 지금 자리가 다른 모든 자리보다 이만큼 나아야 확인된 것이다


def score_bars(meta: dict) -> dict[int, dict]:
    """render_meta 의 마디: {마디: {tick, end_tick, start_sec, end_sec, beats, sig}}. 마디 길이(틱)는 다음 마디의 시작, 없으면 박자표."""
    ms = sorted(meta["measures"], key=lambda m: m["measure"])
    if any(m["tick"] is None for m in ms):
        raise EarError("META_INVALID", "render_meta의 마디 표에 tick이 없어 grid로 원곡 자리를 셀 수 없습니다.", {"arg": "render_meta"})
    out, length = {}, 4 * TPQ
    for i, m in enumerate(ms):
        nxt = ms[i + 1] if i + 1 < len(ms) and ms[i + 1]["measure"] == m["measure"] + 1 else None
        if nxt is not None:
            length = nxt["tick"] - m["tick"]
        elif m["sig"] is not None:
            from .scorenotes import _sig_ticks
            length = _sig_ticks(m["sig"])[0]
        if length <= 0:
            raise EarError("META_INVALID", f"render_meta의 {m['measure']}마디 tick이 잘못됐습니다.", {"arg": "render_meta"})
        out[m["measure"]] = {**m, "end_tick": m["tick"] + length}
    return out


def grid_beat_ticks(beats: int | None, bars: dict[int, dict]) -> int:
    """grid 의 bpm 이 세는 한 박의 틱. beats_per_measure 를 안 줬거나 4분음표로 세어 맞는 마디가 있으면 4분음표, 아니면 가장
    흔한 마디를 그 수로 나눈 음표(6/8을 6으로 = 8분음표). 음표가 되지 않으면 grid 와 악보의 박자가 다른 것이라 거절한다."""
    lengths = [b["end_tick"] - b["tick"] for b in bars.values()]
    if beats is None or beats * TPQ in lengths:
        return TPQ
    usual = max(sorted(set(lengths)), key=lengths.count)
    if usual % beats or usual // beats not in BEAT_TICKS:
        raise EarError("BAD_ARGUMENT", f"grid.beats_per_measure {beats}이 악보의 마디(4분음표 {usual / TPQ:g}개)와 맞지 않습니다. "
                       "render_meta를 주면 마디 길이는 악보에서 읽으니 beats_per_measure를 빼고 bpm을 4분음표 템포로 줍니다.",
                       {"beats_per_measure": beats, "bar_quarters": usual / TPQ})
    return usual // beats


def tempo_warning(grid: dict, spt: float, anchor: int, bars: dict[int, dict], meta: dict,
                  pairs: list[tuple[int, int]]) -> list[str]:
    """렌더의 템포가 바뀌는데 grid 는 하나뿐일 때: 원곡도 렌더처럼 바뀐다면 B가 몇 초 어긋나는지(마디 안에서도)."""
    import numpy as np

    from .scorenotes import score_line, tempo_events

    rows, events = [bars[k] for k in sorted(bars)], tempo_events(meta)
    if anchor < rows[0]["tick"] and not events:  # 중간부터 렌더한 파일: 앞부분은 tempo_map 으로만 셀 수 있다
        return []
    tick, sec = score_line(rows, events, anchor)
    last = max(bars[b]["end_tick"] for _, b in pairs)
    # 렌더의 템포들: 마디마다의 평균(표 앞은 템포마다), 마디 안에서 바뀌면 tempo_map 의 값도
    lines = np.array([*tick[tick < rows[0]["tick"]], *(b["tick"] for b in rows), rows[-1]["end_tick"]], dtype=float)
    pace = [p for p, u, v in zip(np.diff(np.interp(lines, tick, sec)) / np.diff(lines), lines, lines[1:]) if v > anchor and u < last]
    if any(lines[0] < t < last and t not in lines for t, _ in events):
        pace += [60.0 / bpm / TPQ for (t, bpm), nxt in zip(events, [*events[1:], (math.inf, 0)]) if nxt[0] > anchor and t < last]
    if not pace:
        return []
    k = min((spt / p for p in pace), key=lambda x: abs(np.log(x)))  # grid 와 가장 가까운 렌더 템포를 같은 템포로 본다
    out = []
    zero = float(np.interp(anchor, tick, sec))
    for a, b in pairs:
        sel = (tick >= bars[a]["tick"]) & (tick <= bars[b]["end_tick"])
        off = k * (sec[sel] - zero) - (tick[sel] - anchor) * spt
        if np.abs(off).max() > TEMPO_TOL_SEC:
            where = f"처음은 {abs(off[0]):.2f}초, 끝은 {abs(off[-1]):.2f}초"
            if np.abs(off).max() > max(abs(off[0]), abs(off[-1])) + TEMPO_TOL_SEC:
                where += f", 가운데에서 많게는 {np.abs(off).max():.2f}초"
            out.append(f"{a}~{b}마디: 렌더는 템포가 바뀌는데 grid는 원곡의 템포가 {grid['bpm']:g} 하나라고 본다. 원곡도 렌더처럼 바뀐다면 B의 "
                       f"자리가 {where} 어긋난다. 그럴 때는 align_json으로 자른다")
    return out


def check_pace(w: dict, a_marks: list[float], b_marks: list[float], beat_sec: float) -> str | None:
    """구간 안에서 A와 B가 벌어지는 정도. marks 는 마디 선과 마디 안의 박·템포 변화다. 반 박을 넘으면 경고문.

    가장 벌어진 곳과 끝의 부호가 반대면 어느 쪽이 빠르다고 할 수 없다: 두 값을 부호와 함께 적기만 한다(0.00초로 적히는 끝은 부호가 없다)."""
    off = [(y - b_marks[0]) - (x - a_marks[0]) for x, y in zip(a_marks, b_marks)]
    i = max(range(len(off)), key=lambda n: abs(off[n]))
    worst, end = off[i], off[-1]
    w["max_drift_sec"] = worst
    if abs(worst) <= SAME_BEAT * beat_sec:
        return None
    if worst * end < 0 and abs(end) >= 0.005:
        return (f"{w['from']}~{w['to']}마디: 같이 시작해도 원곡과 렌더의 차이가 구간 안에서 뒤집힌다. 첫 박에서 {a_marks[i] - a_marks[0]:.1f}초 뒤에 "
                f"{worst:+.2f}초({abs(worst) / beat_sec:.1f}박), 끝에서 {end:+.2f}초로 벌어진다(+는 원곡이 늦고 -는 앞선다). A와 B가 다른 박을 "
                "내는 곳이 있으니 구간을 더 짧게 자른다")
    far = f"{abs(worst):.2f}초({abs(worst) / beat_sec:.1f}박)까지 벌어진다"
    if worst * end > 0 and abs(end) >= abs(worst) - SAME_BEAT * beat_sec:
        return (f"{w['from']}~{w['to']}마디: 원곡이 렌더보다 {'느려' if worst > 0 else '빨라'} 같이 시작해도 {far}. "
                "뒤로 갈수록 A와 B가 다른 박을 내니 구간을 더 짧게 자른다")
    return (f"{w['from']}~{w['to']}마디: 같이 시작해도 가운데(첫 박에서 {a_marks[i] - a_marks[0]:.1f}초 뒤)에서 원곡이 렌더보다 "
            f"{'늦어' if worst > 0 else '일러'} {far}. 그 둘레에서 A와 B가 다른 박을 낸다")


def cut_windows(pairs, lead_in: float, tail: float, align: dict, by: dict[int, dict]) -> list[str]:
    """구간별 정렬: 고른 마디 안에서 원곡이 끊기면 거절한다(그 뒤로 B는 다른 음악이다). 바로 앞뒤가 끊긴 것은 알려 준다."""
    from .align import KNOT_TOL, map_pieces

    warns, bad, split = [], [], []
    pieces = map_pieces(align)
    beat = _beat_sec(align)
    for a, b in pairs:
        t0, t1 = float(by[a]["render_start_sec"]), float(by[b]["render_end_sec"])
        parts, start = [], a
        for p in pieces[1:]:
            c = float(p.x[0])
            if p.linked:
                continue
            if abs(c - t0) <= KNOT_TOL and lead_in > 0:
                warns.append(f"{a}마디 앞에서 편곡이 원곡을 {p.jump:+.1f}초 건너뛴다: B의 앞 여유 {lead_in:g}초는 악보의 앞 마디가 아니라 원곡에서 "
                             "바로 앞에 있는 음악이다")
            elif abs(c - t1) <= KNOT_TOL and tail > 0:
                warns.append(f"{b}마디 뒤에서 편곡이 원곡을 {p.jump:+.1f}초 건너뛴다: B의 뒤 {tail:g}초는 악보의 다음 마디가 아니라 원곡에서 바로 "
                             "뒤에 있는 음악이다")
            elif t0 < c < t1:
                n = max(k for k in by if a <= k <= b and float(by[k]["render_start_sec"]) <= c + KNOT_TOL)
                inside = c > float(by[n]["render_start_sec"]) + KNOT_TOL
                if abs(p.jump) <= SAME_BEAT * beat:
                    warns.append(f"{a}~{b}마디: {n}마디{' 안' if inside else ''}에서 원곡이 {p.jump:+.2f}초 뛴다(segments 경계). 그 뒤로 B가 그만큼 "
                                 f"{'이르다' if p.jump > 0 else '늦다'}")
                    continue
                bad.append({"measures": [a, b], "cut_at_measure": n, "inside_measure": inside, "jump_sec": r(p.jump)})
                if start < n:
                    parts.append([start, n - 1])
                start = n + 1 if inside else n
        if parts or start != a:
            split += parts + ([[start, b]] if start <= b else [])
        else:
            split.append([a, b])
    if bad:
        x = bad[0]
        raise EarError("BAD_ARGUMENT", f"{x['measures'][0]}~{x['measures'][1]}마디 안({x['cut_at_measure']}마디"
                       f"{' 가운데' if x['inside_measure'] else ' 앞'})에서 편곡이 원곡을 {x['jump_sec']:+.1f}초 건너뜁니다. 이어서 자르면 그 뒤로 A와 "
                       f"B가 다른 음악을 냅니다. measures를 {split}로 나눠 주세요.", {"cuts": bad, "measures": split})
    return warns


def _beat_sec(align: dict) -> float:
    """원곡의 한 박(초). 정렬표에 없으면 첫 마디의 박 수로 센다."""
    v = align.get("beat_sec")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return float(v)
    m = align["measures"][0]
    return max(0.05, (float(m["render_end_sec"]) - float(m["render_start_sec"])) / max(1, len(m.get("beats_render") or [0] * 4)))


def plan_windows(pairs, lead_in: float, tail: float, grid: dict | None, render_offset: float | None,
                 meta: dict | None, align: dict | None, write_b: bool = True) -> tuple[list[dict], str, list[str], tuple | None]:
    """Per pair: B start/span on the original timeline, A start/span on the render timeline, common length.

    A window's "bars" are [measure, A start, B start] of each of its measures, in the seconds of the two files.

    Returns (windows, render_timeline, warnings, claim). render_timeline names the source of the A times. claim = (render
    seconds, original seconds, seconds per beat): the straight or broken line a grid claims, for run_excerpt_ab to check by
    ear; None with align_json. write_b False: only A is cut, so nothing is refused or warned about B's side.
    """
    import numpy as np

    from .scorenotes import score_line, tempo_events

    out, warns, claim = [], [], None

    def add(a, b, am, bm, beat, bars):
        w = {"from": a, "to": b, "b_measure_sec": bm[0], "b_span_sec": bm[-1] - bm[0], "a_measure_sec": am[0],
             "a_span_sec": am[-1] - am[0], "bars": bars}
        warns.extend(x for x in [check_pace(w, am, bm, beat)] if x)
        out.append(w)

    if align is not None:
        by = {int(m["measure"]): m for m in align.get("measures") or []}
        if not by:
            raise EarError("BAD_ARGUMENT", "align_json에 measures 표가 없습니다.", {})
        for a, b in pairs:
            if a not in by or b not in by:
                raise EarError("BAD_ARGUMENT", f"align_json에 {a}~{b}마디가 없습니다.",
                               {"measures": [a, b], "available": [min(by), max(by)]})
        cut_warns = cut_windows(pairs, lead_in, tail, align, by) if write_b else []
        for a, b in pairs:
            am, bm = [], []
            starts = [[n, float(by[n]["render_start_sec"]), float(by[n]["orig_start_sec"])] for n in range(a, b + 1) if n in by]
            for m in (by[n] for n in range(a, b + 1) if n in by):
                x, y = m.get("beats_render") or [], m.get("beats_orig") or []
                am += [float(m["render_start_sec"]), *(map(float, x[1:]) if len(x) == len(y) else ())]
                bm += [float(m["orig_start_sec"]), *(map(float, y[1:]) if len(x) == len(y) else ())]
            add(a, b, [*am, float(m["render_end_sec"])], [*bm, float(m["orig_end_sec"])], _beat_sec(align), starts)
        warns += cut_warns
        timeline = "align_json"
    elif meta is not None and render_offset is None:
        bars = score_bars(meta)
        for a, b in pairs:
            if any(n not in bars for n in range(a, b + 1)):
                raise EarError("BAD_ARGUMENT", f"render_meta에 {a}~{b}마디가 없습니다.",
                               {"measures": [a, b], "available": [min(bars), max(bars)]})
        unit = grid_beat_ticks(grid["beats_per_measure"], bars)
        spt = 60.0 / grid["bpm"] / unit
        mo = grid["measure_offset"]
        if mo not in bars and mo != 1:
            raise EarError("BAD_ARGUMENT", f"render_meta에 {mo}마디가 없습니다(grid.measure_offset).",
                           {"measure_offset": mo, "available": [min(bars), max(bars)]})
        anchor = bars[mo]["tick"] if mo in bars else 0
        tick, sec = score_line([bars[k] for k in sorted(bars)], tempo_events(meta))
        orig = grid["measure1_sec"] + (tick - anchor) * spt
        for a, b in pairs:
            sel = (tick >= bars[a]["tick"]) & (tick <= bars[b]["end_tick"])
            at = [bars[n]["tick"] for n in range(a, b + 1)]
            add(a, b, sec[sel].tolist(), orig[sel].tolist(), spt * unit,
                [[n, float(np.interp(t, tick, sec)), grid["measure1_sec"] + (t - anchor) * spt] for n, t in zip(range(a, b + 1), at)])
        warns = tempo_warning(grid, spt, anchor, bars, meta, pairs) + warns
        claim = (sec, orig, spt * unit)
        timeline = "render_meta"
    else:
        ml = grid["measure_sec"]
        for a, b in pairs:
            n = b - a + 1
            am, bm = (render_offset or 0.0) + (a - 1) * ml, grid["measure1_sec"] + (a - grid["measure_offset"]) * ml
            add(a, b, [am, am + n * ml], [bm, bm + n * ml], 60.0 / grid["bpm"], [[a + i, am + i * ml, bm + i * ml] for i in range(n)])
        timeline = "render_offset_sec"
        far = 1e5
        zero = grid["measure1_sec"] + (1 - grid["measure_offset"]) * ml - (render_offset or 0.0)
        claim = ([-far, far], [zero - far, zero + far], 60.0 / grid["bpm"])
    return _with_room(out, lead_in, tail), timeline, warns if write_b else [], claim if write_b else None


def plan_versions(pairs, lead_in: float, tail: float, meta: dict, b_meta: dict) -> tuple[list[dict], str, list[str], tuple]:
    """plan_windows for two renders of one score: each side is cut by the bar table of its own render meta."""
    by = []
    for arg, m in (("render_meta", meta), ("b_meta", b_meta)):
        bars = {x["measure"]: x for x in m["measures"]}
        for a, b in pairs:
            if any(n not in bars for n in range(a, b + 1)):
                raise EarError("BAD_ARGUMENT", f"{arg}에 {a}~{b}마디가 없습니다.",
                               {"arg": arg, "measures": [a, b], "available": [min(bars), max(bars)]})
        by.append(bars)
    ba, bb = by
    out, warns = [], []
    for a, b in pairs:
        am, bm = [], []
        for x, y in ((ba[n], bb[n]) for n in range(a, b + 1)):
            same = len(x["beats"]) == len(y["beats"])
            am += [x["start_sec"], *(x["beats"][1:] if same else ())]
            bm += [y["start_sec"], *(y["beats"][1:] if same else ())]
        am, bm = [*am, ba[b]["end_sec"]], [*bm, bb[b]["end_sec"]]
        w = {"from": a, "to": b, "b_measure_sec": bm[0], "b_span_sec": bm[-1] - bm[0], "a_measure_sec": am[0],
             "a_span_sec": am[-1] - am[0], "bars": [[n, ba[n]["start_sec"], bb[n]["start_sec"]] for n in range(a, b + 1)]}
        if check_pace(w, am, bm, (ba[a]["end_sec"] - ba[a]["start_sec"]) / len(ba[a]["beats"])):
            warns.append(f"{a}~{b}마디: 두 판의 빠르기나 박자가 다르다(A {w['a_span_sec']:.2f}초, B {w['b_span_sec']:.2f}초). 둘 다 긴 쪽에 맞춰 "
                         "잘라서 짧은 쪽은 다음 마디까지 들린다")
        out.append(w)
    both = sorted(set(ba) & set(bb))
    claim = ([*(ba[n]["start_sec"] for n in both), ba[both[-1]]["end_sec"]],
             [*(bb[n]["start_sec"] for n in both), bb[both[-1]]["end_sec"]],
             (ba[both[0]]["end_sec"] - ba[both[0]]["start_sec"]) / len(ba[both[0]]["beats"]))
    return _with_room(out, lead_in, tail), "render_meta", warns, claim


def _with_room(windows: list[dict], lead_in: float, tail: float) -> list[dict]:
    """Both sides of a window get the same length: the longer of the two spans, with the lead-in and the tail."""
    for w in windows:
        w["length_sec"] = lead_in + max(w["a_span_sec"], w["b_span_sec"]) + tail
        w["b_start_sec"] = w["b_measure_sec"] - lead_in
        w["a_start_sec"] = w["a_measure_sec"] - lead_in
        w["drift_sec"] = w["b_span_sec"] - w["a_span_sec"]
    return windows


def placement(ya, sra: int, yb, srb: int, w: dict, claim: tuple) -> dict:
    """소리로 자리 확인: 구간 둘레(24초)의 화음 흐름을 원곡 위에서 앞뒤로 밀어 보고, 지금 자리가 가장 잘 맞는지 본다.

    grid 는 원곡의 템포가 일정하고 measure1_sec 이 맞을 때만 맞는데, 둘 다 숫자만 보고는 알 수 없다. 견주는 값은 평균을 뺀
    크로마의 상관이다(빼지 않으면 어느 자리나 0.9 안팎이라 구별되지 않는다). 반환 {"result", ...}:
    "fits" 지금 자리가 가장 잘 맞음 / "elsewhere" 다른 자리가 뚜렷이 더 잘 맞음(shift_sec) / "unclear" 판단할 수 없음(화음이
    그대로이거나 되풀이됨, 편곡의 화음이 원곡과 다름, 견줄 소리가 짧음).
    """
    a0, a1 = w["a_measure_sec"], w["a_measure_sec"] + w["a_span_sec"]
    half = CHECK_WIDE_SEC / 2
    spots = [(a0, a1)] if a1 - a0 <= CHECK_WIDE_SEC else [(a0, a0 + half), (a1 - half, a1)]  # 긴 구간은 처음과 끝을 따로
    got = [_placement_at(ya, sra, yb, srb, s, e, w, claim) for s, e in spots]
    order = {"elsewhere": 0, "unclear": 1, "fits": 2}
    return min(got, key=lambda g: order[g["result"]])


def _placement_at(ya, sra, yb, srb, a0: float, a1: float, w: dict, claim: tuple) -> dict:
    import numpy as np

    from .chroma import compute

    xs, ys, beat = claim
    da, db_ = ya.shape[0] / sra, yb.shape[0] / srb
    unclear = {"result": "unclear"}

    def around(sec):
        more = max(0.0, sec - (a1 - a0)) / 2
        return max(0.0, xs[0], a0 - more), min(da, xs[-1], a1 + more)

    t0, t1 = around(CHECK_WIDE_SEC)
    if t1 - t0 < CHECK_MIN_SEC:
        return unclear
    reach = float(np.clip(CHECK_REACH_BARS * w["b_span_sec"] / (w["to"] - w["from"] + 1), *CHECK_REACH_SEC))
    o0, o1 = (float(np.interp(t, xs, ys)) for t in (t0, t1))

    def feat(y, sr, s, e):
        i = max(0, int(round(s * sr)))
        return compute(to_phone_mono(y[i:int(round(e * sr))], sr, io.ANALYSIS_SR), io.ANALYSIS_SR, t0=i / sr)

    if min(db_, o1 + reach) - max(0.0, o0 - reach) < CHECK_MIN_SEC:
        return unclear
    cr, co = feat(ya, sra, t0, t1), feat(yb, srb, max(0.0, o0 - reach), min(db_, o1 + reach))
    keep = ~cr.silent
    to = np.interp(cr.times, xs, ys)
    shifts = np.arange(-round(reach / CHECK_STEP_SEC), round(reach / CHECK_STEP_SEC) + 1) * CHECK_STEP_SEC

    def curve(sec):
        s, e = around(sec)
        base = keep & (cr.times >= s) & (cr.times <= e)
        out = np.full(shifts.size, np.nan)
        if not base.any():  # 이 둘레의 렌더가 무음이다: 견줄 것이 없다
            return out
        for n, d in enumerate(shifts):
            sel = base & (to + d >= max(0.0, co.times[0])) & (to + d <= co.times[-1])  # 원곡 밖으로 나가는 부분은 빼고 견준다
            if sel.sum() < 0.8 * base.sum() or np.ptp(cr.times[sel]) < CHECK_MIN_SEC / 2:
                continue
            q = to[sel] + d
            i = np.clip(np.searchsorted(co.times, q) - 1, 0, co.n - 2)
            f = np.clip((q - co.times[i]) / (co.times[i + 1] - co.times[i]), 0, 1)
            x, y = cr.unit[:, sel], co.unit[:, i] * (1 - f) + co.unit[:, i + 1] * f
            x, y = x - x.mean(axis=1, keepdims=True), y - y.mean(axis=1, keepdims=True)
            v = float((x * x).sum() * (y * y).sum())
            out[n] = float((x * y).sum()) / v ** 0.5 if v > 1e-6 else 0.0
        return out

    if not keep.any() or co.n < 8:
        return unclear
    wide, near = curve(CHECK_WIDE_SEC), curve(CHECK_NEAR_SEC)
    here = np.abs(shifts) <= CHECK_HERE_SEC + 1e-9
    off = (np.abs(shifts) > SAME_BEAT * beat) & ~here & np.isfinite(wide)
    if not np.isfinite(wide[here]).any() or not off.any():
        return unclear
    ok = float(np.nanmax(wide[here]))
    b = int(np.flatnonzero(off)[np.argmax(wide[off])])
    best = float(wide[b])
    out = {"score": r(ok, 3), "score_there": r(best, 3), "shift_sec": r(float(shifts[b]), 2)}
    if best - ok > CHECK_GAIN:
        side = near[max(0, b - 3):b + 4]
        if not np.isfinite(side).any() or not np.isfinite(near[here]).any() or np.nanmax(side) > np.nanmax(near[here]):
            return {"result": "elsewhere", **out}
    # 멀리 있는 소리만 맞는 것으로는 이 구간이 맞다고 하지 않는다: 바로 둘레에서도 견준 값이 있어야 한다
    return {"result": "fits" if ok - best > CHECK_SURE and np.isfinite(near[here]).any() else "unclear", **out}


def frame_power(y2d, phone: bool = False):
    """The power of the whole frames in y2d. Of a file read in pieces of whole frames, one after the other, the same.

    내보내는 파일에서 들리는 대로 잰다. phone 은 채널을 섞은 소리의 세기(섞어서 지워진 소리는 폰 파일에서도 들리지 않는다), 아니면
    채널마다 잰 세기의 평균(위상이 반대인 좌우도 소리가 난다)."""
    from .chroma import HOP

    n = y2d.shape[0] // HOP
    y = y2d[:n * HOP]
    if phone:
        y = y.mean(axis=1, keepdims=True)
    return (y * y).mean(axis=1).reshape(n, HOP).mean(axis=1)


def quiet_parts(power, sr: int, end_sec: float):
    """파일의 어디가 무음인지(chroma.silent_share 에 준다): 크로마 비교와 같은 무음 기준, 겹치지 않는 틀. power = 파일의 모든 틀의 세기(``frame_power``)."""
    from types import SimpleNamespace

    import numpy as np

    from .chroma import HOP, quiet_frames

    return SimpleNamespace(times=(np.arange(len(power)) + 0.5) * HOP / sr, silent=quiet_frames(np.sqrt(power)), end_sec=end_sec)


def silent_sides(w: dict, heard: dict) -> str | None:
    """발췌의 마디들이 무음인 쪽: "A", "B", "both", 없으면 None. heard = {"A": quiet_parts, "B": quiet_parts}."""
    from .chroma import SILENT_SHARE, silent_share

    at = {"A": (w["a_measure_sec"], w["a_span_sec"]), "B": (w["b_measure_sec"], w["b_span_sec"])}
    got = [k for k, c in heard.items() if silent_share(c, at[k][0], sum(at[k])) >= SILENT_SHARE]
    return "both" if len(got) == 2 else got[0] if got else None


SIDE_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 _.-]{0,38}[A-Za-z0-9])?")


def check_labels(a_label: Any, b_label: Any, versions: bool) -> dict[str, str]:
    """The names given for the sides: {"A": "piano", "B": "harp"}, only those given. They go into file names, so they are
    ASCII; two sides of one name (in any case, a default name included) could not be told apart."""
    given = {}
    for k, arg, v in (("A", "a_label", a_label), ("B", "b_label", b_label)):
        if v in (None, ""):
            continue
        if not isinstance(v, str) or not SIDE_LABEL.fullmatch(v):
            raise EarError("BAD_ARGUMENT", f"'{arg}'는 영문자·숫자·빈칸·_ . - 로 된 40자까지의 이름입니다(처음과 끝은 영문자나 숫자).", {arg: v})
        given[k] = v
    if given:
        a, b = side_words(versions, given).values()
        if a.lower() == b.lower():
            raise EarError("BAD_ARGUMENT", f"두 쪽의 이름이 같습니다({a}). a_label과 b_label을 다르게 줍니다.",
                           {"a_label": a_label, "b_label": b_label})
    return given


def side_words(versions: bool, labels: dict[str, str] | None = None) -> dict[str, str]:
    """What each side is called in an ASCII file name."""
    return {**({"A": "before", "B": "after"} if versions else {"A": "ours", "B": "original"}),
            **{k: v.replace(" ", "_") for k, v in (labels or {}).items()}}


def excerpt_names(prefix: str, a: int, b: int, label: str | None, phone: bool, versions: bool = False,
                  labels: dict[str, str] | None = None) -> tuple[str, str]:
    lab, what = f"_{label}" if label else "", side_words(versions, labels)
    if versions:
        suf = "_phone.wav" if phone else ".wav"
        return f"{prefix}_{a}-{b}{lab}_A_{what['A']}{suf}", f"{prefix}_{a}-{b}{lab}_B_{what['B']}{suf}"
    suf = "_폰용.wav" if phone else ".wav"
    na, nb = (what[k] if k in (labels or {}) else own for k, own in (("A", "우리"), ("B", "원곡")))
    return f"{prefix}_{a}-{b}{lab}_A_{na}{suf}", f"{prefix}_{a}-{b}_B_{nb}{suf}"


def joined_name(prefix: str, label: str | None, first: str, phone: bool, versions: bool,
                labels: dict[str, str] | None = None) -> str:
    """The joined file's name: what is heard in which order, ASCII letters only whatever the render or the label is called."""
    what = side_words(versions, labels)
    head, lab = (re.sub(r"[^A-Za-z0-9.-]+", "_", x or "").strip("._-") for x in (prefix, label))
    order = f"{what[first]}-{what['B' if first == 'A' else 'A']}"
    return "_".join(x for x in (head or "excerpt", lab, order) if x) + ("_phone.wav" if phone else ".wav")


class Samples:
    """The samples of a file (frames x channels) as ``read_native`` gives them, read where they are asked for: y[a:b]. ``loud`` =
    ``quiet_parts`` of the file."""

    def __init__(self, path: Path, phone: bool):
        info = io.probe(path)
        self.path, self.sr, self.subtype = path, info["sample_rate"], info["subtype"]
        frames, self.loud = io.kept([path], ("loud parts", phone), lambda: self._listen(phone))
        self.shape = frames, info["channels"]

    def _listen(self, phone: bool):
        import numpy as np

        io.note_read(self.path, io.VALUES)
        n, power = 0, [np.zeros(0, np.float32)]
        for x, _ in io.audio_pieces(self.path):             # each of whole frames of ``frame_power``
            io.silence_damage(x)
            n += len(x)
            power.append(frame_power(x, phone))
        return n, quiet_parts(np.concatenate(power), self.sr, n / self.sr)

    def __getitem__(self, at: slice):
        a, b, _ = at.indices(self.shape[0])
        return io.read_audio(self.path, a, max(a, b))[0]


def _prep(path: Path, phone: bool, float_wav: bool = False):
    """(samples, sample rate, subtype to write, whether float samples are written as PCM at their own level)"""
    y2 = Samples(path, phone)
    sr, sub = y2.sr, y2.subtype
    if float_wav:
        return y2, sr, "FLOAT", False
    return y2, sr, (sub if not phone and sub.startswith("PCM_") and sub in WAV_SUBTYPES else "PCM_16"), not phone and sub in FLOAT_SUBTYPES


def side_names(versions: bool, labels: dict[str, str] | None = None) -> dict[str, str]:
    return {**({"A": "고치기 전", "B": "고친 뒤"} if versions else {"A": "렌더", "B": "원곡"}), **(labels or {})}


def cut_side(y, sr: int, start: float, length: float, phone: bool):
    """One side of a window, not yet normalised: (samples, rate, pad_start, pad_end). phone: mono at PHONE_SR."""
    import numpy as np

    seg, ps, pe = cut(y, sr, start, length)
    if not phone:
        return seg, sr, ps, pe
    seg = to_phone_mono(seg, sr, PHONE_SR)
    n = int(round(length * PHONE_SR))
    return seg[:n] if seg.size >= n else np.concatenate([seg, np.zeros(n - seg.size, np.float32)]), PHONE_SR, ps, pe


def excerpt_lufs(y2d, sr: int) -> float | None:
    """Loudness of an excerpt, None when silent: K-weighted, channels summed, 400 ms blocks every 100 ms, absolute gate."""
    import numpy as np

    from .balance import k_weight
    from .loudness import BLOCK_SEC, lufs

    total = np.concatenate([[0.0], np.cumsum((k_weight(y2d.T, sr) ** 2).sum(axis=0))])
    size = min(int(round(BLOCK_SEC * sr)), y2d.shape[0])
    if not size:
        return None
    at = np.arange(0, y2d.shape[0] - size + 1, max(1, int(round(BLOCK_SEC / 4 * sr))))
    return lufs((total[at + size] - total[at]) / size)[0]


def clock(sec: float) -> str:
    """m:ss.s"""
    tenths = int(round(sec * 10))
    return f"{tenths // 600}:{tenths % 600 // 10:02d}.{tenths % 10}"


def join_pairs(windows: list[dict], parts: list[dict], first: str, gap: float, pair_gap: float):
    """Every window's two sides one after the other: (samples x channels, rate, pairs of the reply).

    B's loudness is brought to A's in each window (b_gain_db; None = not matched, a side is silent); A's own level is kept,
    so the windows stand to each other as they do in A. Rate and channels: the higher of the two sides. A side that reaches
    past its file's beginning or end is silent there: pad_start_sec, pad_end_sec (left out when there is none). bars: where
    each measure of the window starts in the joined file, [measure, seconds, "m:ss.s"]."""
    import numpy as np

    from .loudness import _fit

    sr = max(x[1] for p in parts for x in p.values())
    channels = {x[0].shape[1] if x[0].ndim == 2 else 1 for p in parts for x in p.values()}
    ch = max(channels) if channels <= {1, max(channels)} else 1
    order = (first, "B" if first == "A" else "A")
    out, pos, pairs = [], 0, []

    def put(y):
        nonlocal pos
        out.append(y)
        pos += y.shape[0]

    for w, p in zip(windows, parts):
        n, seg = int(round(w["length_sec"] * sr)), {}
        for k in order:
            y, rate = p[k][:2]
            y = y.reshape(y.shape[0], -1)
            y = _fit(y if ch > 1 or y.shape[1] == 1 else y.mean(axis=1, keepdims=True), rate, sr, ch)[:n]
            y = np.concatenate([y, np.zeros((n - y.shape[0], ch), np.float32)])
            edge = min(n // 2, int(round(EDGE_SEC * sr)))  # 음악 한가운데를 자른 끝이 딸깍거리지 않게
            ramp = np.linspace(0.0, 1.0, edge, dtype=np.float32)[:, None]
            y[:edge] *= ramp
            y[n - edge:] *= ramp[::-1]
            seg[k] = y
        la, lb = (excerpt_lufs(seg[k], sr) for k in "AB")
        gain = None if w["silent"] or la is None or lb is None else la - lb
        if gain is not None:
            seg["B"] = (seg["B"] * 10 ** (gain / 20)).astype(np.float32)
        if out:
            put(np.zeros((int(round(pair_gap * sr)), ch), np.float32))
        row = {"measures": [w["from"], w["to"]]}
        for k in order:
            if k != first:
                put(np.zeros((int(round(gap * sr)), ch), np.float32))
            zero, col = pos / sr - w[f"{k.lower()}_start_sec"], 1 if k == "A" else 2
            row[k] = {"start_sec": r(pos / sr, 3), "at": clock(pos / sr),
                      "bars": [[b[0], r(zero + b[col], 3), clock(zero + b[col])] for b in w["bars"]],
                      **{key: r(v, 3) for key, v in zip(("pad_start_sec", "pad_end_sec"), p[k][3:]) if r(v, 3)}}
            put(seg[k])
        pairs.append({**row, "b_gain_db": r(gain, 2)})
    return np.concatenate(out), sr, pairs


def run_excerpt_ab(render: Path, other: Path, windows: list[dict], targets: list[tuple[Path | None, Path | None]],
                   phone: bool, overwrite: bool, claim: tuple | None = None, join: dict | None = None,
                   versions: bool = False, labels: dict[str, str] | None = None,
                   float_wav: bool = False) -> tuple[list[dict], list[str], dict | None]:
    """Cut at the native rate (sample = round(start * native sr)), then (phone) mix to mono, resample, normalise.

    claim (plan_windows; None = no check): also ask the audio whether B sits where A does (placement). An excerpt whose bars
    are silent on a side is cut all the same and named in a warning. A target of None: that side gets no file of its own.
    join {"target", "first", "gap", "pair_gap"}: also write the joined file. versions: `other` is a second render.
    labels (check_labels): the names given for the sides, for the warnings. float_wav (phone false only): 32-bit float files.
    An excerpt of a float source above full scale is turned down to PHONE_PEAK, as 16 bits would cut its peaks off.
    Returns (files, warnings, joined)."""
    ya, sra, suba, was_a = _prep(render, phone, float_wav)
    yb, srb, subb, was_b = _prep(other, phone, float_wav)
    files, warns, unsure, away, quiet, parts, lowered = [], [], [], [], [], [], []
    use_b = join is not None or any(tb is not None for _, tb in targets)
    loud = {"A": ya.loud, **({"B": yb.loud} if use_b else {})}
    name = {k: f"{k} {v}" for k, v in side_names(versions, labels).items()}
    for w, (ta, tb) in zip(windows, targets):
        n_len = w["length_sec"]
        w["silent"] = silent_sides(w, loud)
        if w["silent"]:
            quiet.append(f"{w['from']}~{w['to']}마디({ {**name, 'both': 'A와 B 모두'}[w['silent']]})")
        if claim is not None and use_b:
            p = w["heard"] = placement(ya, sra, yb, srb, w, claim)
            if w["silent"] and p["result"] == "fits":  # 둘레의 소리만 맞는다
                p["result"] = "unclear"
            if p["result"] == "elsewhere":
                away.append(f"{w['from']}~{w['to']}마디는 {abs(p['shift_sec']):.2f}초 {'뒤' if p['shift_sec'] > 0 else '앞'}"
                            f"(화음 흐름의 상관 {p['score']:.2f} → {p['score_there']:.2f})")
            elif p["result"] == "unclear" and not w["silent"]:
                unsure.append(f"{w['from']}~{w['to']}")
        part = {}
        for side, y, sr, sub, was_float, mstart, t in (("A", ya, sra, suba, was_a, w["a_measure_sec"], ta),
                                                       ("B", yb, srb, subb, was_b, w["b_measure_sec"], tb)):
            if t is None and join is None:
                continue
            start = w["a_start_sec"] if side == "A" else w["b_start_sec"]
            seg, out_sr, ps, pe = cut_side(y, sr, start, n_len, phone)
            part[side] = (seg, out_sr, sub, ps, pe)
            if t is None:
                continue
            if phone:
                seg, _ = scale_peak(seg, PHONE_PEAK, True)
            more = {"subtype": sub} if was_float or float_wav else {}
            if was_float and seg.size and float(abs(seg).max()) > 1.0:
                seg, g = scale_peak(seg, PHONE_PEAK, True)
                more["gain_db"] = r(20 * math.log10(g), 2)
                lowered.append(f"{name[side]} {w['from']}~{w['to']}마디 {more['gain_db']:+.1f}dB")
            write_wav(t, seg, out_sr, sub, overwrite)
            files.append({"side": side, "measures": [w["from"], w["to"]], "path": str(t), "start_sec": r(start, 4),
                          "measure_start_sec": r(mstart, 4), "pad_start_sec": r(ps, 3), "pad_end_sec": r(pe, 3),
                          **_stats(seg, out_sr, t), **more})
        parts.append(part)
    joined = None
    if join is not None:
        y, sr, pairs = join_pairs(windows, parts, join["first"], join["gap"], join["pair_gap"])
        y, g = scale_peak(y, PHONE_PEAK, phone)
        write_wav(join["target"], y, sr, max(suba, subb, key=WAV_SUBTYPES.index), overwrite)
        joined = {"path": str(join["target"]), "first": join["first"], "gap_sec": join["gap"], "pair_gap_sec": join["pair_gap"],
                  **_stats(y, sr, join["target"]), "gain_db": r(20 * math.log10(g), 2), "pairs": pairs}
    if lowered:
        warns.append(f"16비트에 담을 수 있는 크기를 넘어 소리를 줄여 쓴 파일: {', '.join(lowered)}. 원래 크기 그대로가 필요하면 float_wav: true로 쓴다")
    if quiet:
        warns.append(f"고른 마디가 무음이다: {', '.join(quiet)}. 쉬는 마디면 그대로 두고, 소리가 나야 할 곳이면 마디 번호와 자리를 확인한다. "
                     "무음으로는 A와 B가 같은 자리인지 확인할 수 없다")
    if away and versions:
        warns.append(f"소리를 견주면 B는 다른 자리가 더 잘 맞는다: {', '.join(away)}. 한 판에만 앞 마디가 있으면 같은 마디 번호가 다른 대목이니, 마디 수가 같은 "
                     "두 판을 렌더해 자른다")
    elif away:
        warns.append(f"소리를 견주면 B는 원곡에서 다른 자리가 더 잘 맞는다: {', '.join(away)}. A와 B가 다른 박일 수 있으니 grid의 bpm과 "
                     "measure1_sec을 확인한다. 악보에만 있는 앞 마디는 measure_offset으로 건너뛰고(원곡이 악보 2마디에서 시작하면 2), "
                     "원곡의 템포가 흔들리면 align_json으로 자른다")
    if unsure and not versions:  # 두 판의 자리는 저마다의 마디 표가 정한다
        warns.append(f"{', '.join(unsure)}마디: A와 B가 같은 자리인지 소리로 확인하지 못했다(화음이 되풀이되거나 편곡의 화음이 원곡과 다름). grid가 "
                     "맞으면 같은 박이다. 들어 보고 첫 박이 다르면 align_json으로 자른다")
    return files, warns, joined
