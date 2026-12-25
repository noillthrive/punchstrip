"""크로마(12음 세기) 특징과 마디·박 단위 비교(chroma_compare).

기본값: librosa.feature.chroma_cqt, hop 512, 22050Hz 모노. 프레임마다 L2 정규화.
거의 무음인 프레임(파일 최대 RMS보다 50dB 넘게 작거나 -100dBFS 미만)은 12음이 같은
'평평한' 벡터로 둔다(무음끼리는 서로 닮고, 음이 있는 프레임과는 중간 정도로 다르게).

One-sided silence: the flat vector of a silent measure is close to the near-flat chroma of noise-like sound
(percussion): a measure whose percussion is missing in one render can score above 0.99. So silence is reported on its own, per
measure, independently of the chroma score: a side is silent in a measure when at least SILENT_SHARE of its frames are
silent by the rule above; `one_sided_silence` names the silent side when only one side is.
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from . import io
from .io import EarError, PITCH_NAMES, r

log = logging.getLogger("mabiear.chroma")

HOP = 512
SILENCE_REL_DB = -50.0
SILENCE_ABS = 1e-5
UNIFORM = np.full(12, 1.0 / np.sqrt(12.0))
CHUNK_SEC = 30.0      # 긴 신호의 크로마는 30초 블록으로 나눠 계산(메모리 제한)
CHUNK_PAD_SEC = 2.0   # 블록 앞뒤 겹침(가장자리 효과 제거)
SILENT_SHARE = 0.9    # a measure is silent on one side when this share of its frames is silent there

_feat_cache: dict[tuple, Any] = {}
_feat_order: list[tuple] = []
_feat_lock = threading.Lock()


class Chroma:
    """chroma 특징 묶음. unit: L2 정규화(무음=평평), raw: 프레임 최대=1(무음=0), times: 프레임 중심(초)."""

    def __init__(self, unit: np.ndarray, raw: np.ndarray, times: np.ndarray, rms: np.ndarray, sr: int,
                 silent: np.ndarray | None = None, end_sec: float | None = None):
        self.unit = unit
        self.raw = raw
        self.times = times
        self.rms = rms
        self.sr = sr
        self.end_sec = end_sec if end_sec is not None else (times[-1] + HOP / sr if times.size else 0.0)
        self.silent = silent if silent is not None else ~(np.linalg.norm(raw, axis=0) > 1e-9)

    @property
    def n(self) -> int:
        return self.unit.shape[1]


def compute(y: np.ndarray, sr: int, t0: float = 0.0) -> Chroma:
    import librosa

    end_sec = t0 + y.size / sr  # before padding short inputs
    if y.size < HOP * 4:
        y = np.pad(y, (0, HOP * 4 - y.size))
    raw = _chroma_chunked(y, sr)  # 프레임마다 최대 1
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=HOP)[0]
    n = min(raw.shape[1], rms.size)
    raw = raw[:, :n].astype(np.float64)
    rms = rms[:n].astype(np.float64)
    silent = quiet_frames(rms)
    raw[:, silent] = 0.0
    norms = np.linalg.norm(raw, axis=0)
    unit = np.empty_like(raw)
    ok = norms > 1e-9
    unit[:, ok] = raw[:, ok] / norms[ok]
    unit[:, ~ok] = UNIFORM[:, None]
    times = t0 + np.arange(n) * HOP / float(sr)
    return Chroma(unit, raw, times, rms, sr, silent | ~ok, end_sec)


def quiet_frames(rms: np.ndarray) -> np.ndarray:
    return rms < max(SILENCE_ABS, float(rms.max(initial=0.0)) * 10 ** (SILENCE_REL_DB / 20.0))


class Silence:
    """크로마 없이 무음 틀만(silent_share 에 쓴다): 크로마 비교와 같은 무음 기준."""

    def __init__(self, y: np.ndarray, sr: int, t0: float = 0.0):
        import librosa

        self.end_sec = t0 + y.size / sr
        rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=HOP)[0] if y.size else np.zeros(0)
        self.silent = quiet_frames(rms.astype(np.float64))
        self.times = t0 + np.arange(rms.size) * HOP / float(sr)


def _chroma_chunked(y: np.ndarray, sr: int) -> np.ndarray:
    """긴 신호는 CHUNK_SEC 단위(앞뒤 CHUNK_PAD_SEC 겹침)로 나눠 chroma_cqt 를 구해 이어 붙인다.

    librosa 의 CQT 는 신호 전체 STFT 를 한 번에 만들어 216초 곡이면 1GB 넘게 잡는다. 블록 시작을
    hop 의 배수로 두어 프레임 격자가 전체 계산과 같게 하고, 겹친 가장자리 프레임은 버린다.
    """
    import librosa

    n_frames = 1 + y.size // HOP
    block = int(CHUNK_SEC * sr) // HOP * HOP
    pad = int(CHUNK_PAD_SEC * sr) // HOP * HOP
    if y.size <= block + 2 * pad:
        return librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=HOP)[:, :n_frames]
    out = np.zeros((12, n_frames), dtype=np.float32)
    for s0 in range(0, y.size, block):
        a = max(0, s0 - pad)
        b = min(y.size, s0 + block + pad)
        c = librosa.feature.chroma_cqt(y=y[a:b], sr=sr, hop_length=HOP)
        f0 = s0 // HOP                     # 이 블록이 맡는 전체 프레임 범위
        f1 = min(n_frames, (s0 + block) // HOP)
        off = (s0 - a) // HOP              # 블록 안에서 f0 의 위치
        k = min(f1 - f0, c.shape[1] - off)
        out[:, f0:f0 + k] = c[:, off:off + k]
    return out


def for_file(path: Path, offset: float = 0.0, duration: float | None = None) -> Chroma:
    """파일(또는 그 일부)의 크로마. 같은 파일·구간은 프로세스 안에서 재사용한다."""
    st = path.stat()
    key = (str(path).lower(), st.st_mtime_ns, st.st_size, round(offset, 4),
           None if duration is None else round(duration, 4))
    with _feat_lock:
        if key in _feat_cache:
            return _feat_cache[key]
    t = time.perf_counter()
    y, sr = io.load_mono(path, offset=offset, duration=duration)
    c = compute(y, sr, t0=offset)
    log.info("chroma %s (%.1fs~, %d frames) %.2fs", path.name, offset, c.n, time.perf_counter() - t)
    with _feat_lock:
        _feat_cache[key] = c
        _feat_order.append(key)
        while len(_feat_order) > 6:
            _feat_cache.pop(_feat_order.pop(0), None)
    return c


def seg_index(times: np.ndarray, t0, t1: float | None = None) -> np.ndarray:
    """[t0, t1) 의 틀. t1 없이 토막 목록 [(시작, 끝), ...]을 주면 토막들의 틀을 이어 붙인다(seg_unit·seg_profile·silent_share 도 같다)."""
    if t1 is None:
        return np.concatenate([seg_index(times, a, b) for a, b in t0])
    idx = np.nonzero((times >= t0) & (times < t1))[0]
    if idx.size == 0 and times.size:
        mid = 0.5 * (t0 + t1)
        idx = np.array([int(np.argmin(np.abs(times - mid)))])
    return idx


def seg_unit(c: Chroma, t0, t1: float | None = None) -> np.ndarray:
    idx = seg_index(c.times, t0, t1)
    v = c.unit[:, idx].mean(axis=1)
    nv = np.linalg.norm(v)
    return v / nv if nv > 1e-12 else UNIFORM.copy()


def seg_profile(c: Chroma, t0, t1: float | None = None) -> np.ndarray:
    """구간 평균 raw 크로마를 최대 1로 맞춘 12음 세기(무음이면 0)."""
    idx = seg_index(c.times, t0, t1)
    v = c.raw[:, idx].mean(axis=1)
    mx = v.max(initial=0.0)
    return v / mx if mx > 1e-9 else np.zeros(12)


def silent_share(c: Chroma | Silence, t0, t1: float | None = None) -> float:
    """Weight the in-recording frame share by coverage. Time before or after the audio is silent."""
    if t1 is None:
        size = [max(0.0, b - a) for a, b in t0]
        return round(sum(n * silent_share(c, a, b) for n, (a, b) in zip(size, t0)) / max(1e-9, sum(size)), 12)
    if not c.times.size or t1 <= t0:
        return 1.0
    start, end = max(t0, c.times[0]), min(t1, c.end_sec)
    if end <= start:
        return 1.0
    audible = np.mean(~c.silent[seg_index(c.times, start, end)])
    # Subtracting timestamps can turn an exact 90% cutoff into 0.8999999999999999.
    return round(float(1.0 - audible * (end - start) / (t1 - t0)), 12)


def one_sided(share_a: float, share_b: float, a_name: str, b_name: str) -> str | None:
    """Which side is silent when only one is (SILENT_SHARE of its frames), else None."""
    sa, sb = share_a >= SILENT_SHARE, share_b >= SILENT_SHARE
    if sa and not sb:
        return a_name
    if sb and not sa:
        return b_name
    return None


def cos(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.clip(np.dot(a, b), -1.0, 1.0))


def note_diff(orig_prof: np.ndarray, rend_prof: np.ndarray, hi: float, lo: float) -> tuple[list[str], list[str]]:
    missing = [PITCH_NAMES[i] for i in range(12) if orig_prof[i] >= hi and rend_prof[i] < lo]
    added = [PITCH_NAMES[i] for i in range(12) if rend_prof[i] >= hi and orig_prof[i] < lo]
    return missing, added


ALIGN_SCHEMA = "mabiear.align/1"


def load_align(path: Path) -> dict:
    """align_json 을 읽는다. 예전 판이 쓴 파일의 몰린 박과 구간 경계 마디는 읽으면서 바로잡는다(align.repair_loaded)."""
    from .align import repair_loaded

    a = io.read_json(path, "align_json")
    if a.get("schema") != ALIGN_SCHEMA or not isinstance(a.get("measures"), list):
        raise EarError("BAD_ARGUMENT", f"align_json이 '{ALIGN_SCHEMA}' 형식이 아닙니다.",
                       {"path": str(path), "schema": a.get("schema")})
    return repair_loaded(a)


def orig_window(amap: dict[int, dict], measures: list[dict], cuts: dict, margin: float = 1.0) -> tuple[float, float]:
    """고른 마디들이 쓰는 원곡 전체를 담는 범위. cuts = align.cut_bars: 안에서 원곡이 끊기는 마디는 토막의 끝까지 본다."""
    rows = [amap[m["measure"]] for m in measures if m["measure"] in amap]
    at = [x for a in rows for x in (a["orig_start_sec"], a["orig_end_sec"], *(a.get("beats_orig") or []))]
    at += [x for m in measures if m["measure"] in cuts for span in cuts[m["measure"]].bar for x in span]
    return max(0.0, min(at) - margin), max(at) + margin


def orig_parts(spans: list[tuple[float, float]]) -> dict:
    """결과에 적는 원곡 토막들. 원곡이 이어진 보통의 마디·박에는 적지 않는다."""
    return {"orig_parts": [[r(a), r(b)] for a, b in spans]} if len(spans) > 1 else {}


def run_chroma_compare(render_wav: Path, meta: dict, original: Path, align: dict, measures: list[dict],
                       missing_hi: float, missing_lo: float, top_n: int) -> dict:
    from .align import cut_bars

    amap, cuts = {int(m["measure"]): m for m in align["measures"]}, cut_bars(align)
    use = [m for m in measures if m["measure"] in amap]
    if not use:
        raise EarError("BAD_ARGUMENT", "align_json에 고른 마디가 없습니다.",
                       {"measures": [m["measure"] for m in measures][:20]})
    cr = for_file(render_wav)
    lo, hi = orig_window(amap, use, cuts)
    co = for_file(original, offset=lo, duration=hi - lo)
    rows = []
    for m in use:
        am = amap[m["measure"]]
        rsegs = io.beat_segments(m)
        ob = list(am.get("beats_orig") or [am["orig_start_sec"]])
        cut = cuts.get(m["measure"])
        whole = cut.bar if cut else [(am["orig_start_sec"], am["orig_end_sec"])]
        osegs = cut.beats if cut else [[(ob[i], max((ob + [am["orig_end_sec"]])[i + 1], ob[i] + 1e-3))] for i in range(len(ob))]
        if len(osegs) != len(m["beats"]):
            osegs = [whole]
            rsegs = [(m["start_sec"], m["end_sec"])]
        beats = []
        for bi, ((r0, r1), os_) in enumerate(zip(rsegs, osegs), start=1):
            beats.append({"beat": bi, "render": [r(r0), r(r1)], "orig": [r(os_[0][0]), r(os_[-1][1])], **orig_parts(os_),
                          "cos": r(cos(seg_unit(cr, r0, r1), seg_unit(co, os_)), 4)})
        mcos = cos(seg_unit(cr, m["start_sec"], m["end_sec"]), seg_unit(co, whole))
        rp = seg_profile(cr, m["start_sec"], m["end_sec"])
        op = seg_profile(co, whole)
        missing, added = note_diff(op, rp, missing_hi, missing_lo)
        score = float(np.mean([b["cos"] for b in beats])) if beats else mcos
        sil = one_sided(silent_share(cr, m["start_sec"], m["end_sec"]),
                        silent_share(co, whole), "render", "original")
        rows.append({"measure": m["measure"], **orig_parts(whole), "score": r(score, 4), "measure_cos": r(mcos, 4),
                     "missing": missing, "added": added, "one_sided_silence": sil, "beats": beats,
                     "render_profile": [r(v, 3) for v in rp], "orig_profile": [r(v, 3) for v in op]})
    ranked = sorted(rows, key=lambda x: (x["score"] if x["score"] is not None else 2.0))
    bottom = [{"measure": x["measure"], "score": x["score"], "missing": x["missing"], "added": x["added"]}
              for x in ranked[:top_n]]
    mean = float(np.mean([x["score"] for x in rows]))
    return {"measures": rows, "mean_score": r(mean, 4), "bottom": bottom,
            "one_sided_silence": [{"measure": x["measure"], "silent": x["one_sided_silence"]} for x in rows
                                  if x["one_sided_silence"]],
            "params": {"feature": "librosa.feature.chroma_cqt", "hop": HOP, "sr": io.ANALYSIS_SR,
                       "score": "박 단위 평균 크로마(L2 정규화)의 코사인 유사도를 마디 안에서 평균",
                       "missing_hi": missing_hi, "missing_lo": missing_lo,
                       "orig_window_sec": [r(lo), r(hi)]}}


def run_compare_renders(a_wav: Path, a_meta: dict, b_wav: Path, b_meta: dict, a_meas: list[dict],
                        missing_hi: float, missing_lo: float, top_n: int, b_offset: int = 0) -> dict:
    """A의 마디 n 을 B의 마디 n + b_offset 과 짝짓는다(짝 없는 A 마디는 건너뛰고 skipped_measures 에 적는다)."""
    bmap = {m["measure"]: m for m in b_meta["measures"]}
    common = [m for m in a_meas if m["measure"] + b_offset in bmap]
    if not common:
        if b_offset == 0:
            msg = "두 메타에 같은 마디 번호가 없습니다."
        else:
            msg = f"A 마디 + {b_offset}에 해당하는 B 마디가 없습니다(b_measure_offset {b_offset})."
        raise EarError("BAD_ARGUMENT", msg,
                       {"a": [m["measure"] for m in a_meas][:20], "b": list(bmap)[:20], "b_measure_offset": b_offset})
    ca = for_file(a_wav)
    cb = for_file(b_wav)
    ya, sr = io.load_mono(a_wav)
    yb, _ = io.load_mono(b_wav)

    def seg_db(y: np.ndarray, t0: float, t1: float) -> float:
        s = y[int(t0 * sr): max(int(t0 * sr) + 1, int(t1 * sr))]
        return io.db(float(np.sqrt(np.mean(s.astype(np.float64) ** 2))) if s.size else 0.0)

    rows = []
    for ma in common:
        mb = bmap[ma["measure"] + b_offset]
        sa, sb = io.beat_segments(ma), io.beat_segments(mb)
        if len(sa) == len(sb) and sa:
            bc = [cos(seg_unit(ca, *x), seg_unit(cb, *y)) for x, y in zip(sa, sb)]
            score = float(np.mean(bc))
        else:
            bc = []
            score = cos(seg_unit(ca, ma["start_sec"], ma["end_sec"]), seg_unit(cb, mb["start_sec"], mb["end_sec"]))
        pa = seg_profile(ca, ma["start_sec"], ma["end_sec"])
        pb = seg_profile(cb, mb["start_sec"], mb["end_sec"])
        only_a, only_b = note_diff(pa, pb, missing_hi, missing_lo)
        da, dbb = seg_db(ya, ma["start_sec"], ma["end_sec"]), seg_db(yb, mb["start_sec"], mb["end_sec"])
        sil = one_sided(silent_share(ca, ma["start_sec"], ma["end_sec"]),
                        silent_share(cb, mb["start_sec"], mb["end_sec"]), "a", "b")
        rows.append({"measure": ma["measure"], "b_measure": mb["measure"], "score": r(score, 4),
                     "beat_cos": [r(v, 4) for v in bc],
                     "a_rms_dbfs": r(da, 2), "b_rms_dbfs": r(dbb, 2), "rms_diff_db": r(dbb - da, 2),
                     "only_a": only_a, "only_b": only_b, "one_sided_silence": sil})
    ranked = sorted(rows, key=lambda x: x["score"])
    skipped = [m["measure"] for m in a_meas if m["measure"] + b_offset not in bmap]  # A 마디 번호
    return {"measures": rows, "mean_score": r(float(np.mean([x["score"] for x in rows])), 4),
            "bottom": [{"measure": x["measure"], "b_measure": x["b_measure"], "score": x["score"],
                        "rms_diff_db": x["rms_diff_db"], "only_a": x["only_a"], "only_b": x["only_b"]}
                       for x in ranked[:top_n]],
            "b_measure_offset": b_offset,
            "one_sided_silence": [{"measure": x["measure"], "b_measure": x["b_measure"], "silent": x["one_sided_silence"]}
                                  for x in rows if x["one_sided_silence"]],
            "skipped_measures": skipped, "skipped_count": len(skipped),
            "params": {"feature": "librosa.feature.chroma_cqt", "hop": HOP, "sr": io.ANALYSIS_SR,
                       "rms": "모노(채널 평균) 마디 RMS, dBFS. rms_diff_db = b - a",
                       "pairing": "A 마디 n ↔ B 마디 n + b_measure_offset (measure = A 번호, b_measure = B 번호)",
                       "missing_hi": missing_hi, "missing_lo": missing_lo}}
