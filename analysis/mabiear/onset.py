"""온셋(음이 시작하는 순간) 비교(onset_compare).

두 쪽 온셋을 librosa.onset.onset_detect(backtrack=False, hop 512)로 구하고, 원곡 온셋을
정렬표(align_json 의 경로, 구간별 정렬이면 구간마다의 지도)로 렌더 시각으로 옮긴 뒤 허용 오차(기본 50ms) 안에서
1:1로 짝지어 마디마다 정밀도·재현율·F-점수를 낸다. 온셋 강도 곡선의 마디별 상관도 함께 적는다.

짝은 곡 전체에서 먼저 짓고 그다음에 마디로 나눈다. 짝지은 온셋은 둘 다 렌더 온셋의 마디에 들어간다: 정렬이 허용 오차보다 작게
밀리면 원곡의 첫 박은 마디 선 너머에 놓이는데, 마디로 먼저 자르면 짝이 있는 첫 박이 앞 마디의 남는 온셋이 된다.
원곡에 온셋이 하나도 없는 마디(화음 하나가 울리고만 있는 마디, 쉬는 마디)는 견줄 것이 없다: 점수를 매기지 않고(nothing_to_compare)
평균과 낮은 마디 목록에서 뺀다. 우리 쪽에만 온셋이 없으면 그것은 빠진 음이라 F가 0이다.
온셋을 찾는 것은 23ms 틀(hop 512)이고, 시각은 3ms 틀에서 다시 읽는다(exact_times): 23ms 틀의 시각은 같은 소리끼리도 22ms까지
달라서, 30ms 밀린 정렬이 허용 오차 50ms를 넘을 수 있다.
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from . import io
from .align import KNOT_TOL, cut_bars, map_pieces, orig_places, pieces_orig
from .chroma import HOP, orig_window
from .io import EarError, r

log = logging.getLogger("mabiear.onset")

FINE_HOP = 64         # 온셋 시각을 다시 읽는 틀(22050Hz 에서 2.9ms)
START_PAD = 8         # 파일 첫머리에 붙이는 무음(hop 512 틀 수): 앞이 없으면 0초에서 시작하는 첫 음을 온셋으로 찾지 못한다
FINE_BLOCK = 400      # 한 번에 읽는 길이(hop 512 틀 수, 약 9초): 촘촘한 STFT 의 메모리를 줄인다


def detect(y: np.ndarray, sr: int):
    import librosa

    env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=HOP)
    on = librosa.onset.onset_detect(onset_envelope=env, sr=sr, hop_length=HOP, backtrack=False, units="time")
    times = librosa.times_like(env, sr=sr, hop_length=HOP)
    return np.asarray(on, dtype=float), env.astype(float), times


def exact_times(y: np.ndarray, sr: int, on: np.ndarray) -> np.ndarray:
    """온셋 시각(hop 512 의 틀)을 FINE_HOP 틀에서 다시 읽는다: 같은 23ms 차이의 온셋 강도가 그 틀의 앞뒤 한 틀 안에서 가장 큰 곳."""
    import librosa

    q, pad = HOP // FINE_HOP, 8
    k = np.rint(np.asarray(on, dtype=float) * sr / HOP).astype(int)
    out = []
    for b in range(0, int(k.max(initial=-1)) + 1, FINE_BLOCK):
        here = k[(k >= b) & (k < b + FINE_BLOCK)]
        if not here.size:
            continue
        f0 = max(0, b - pad)
        env = librosa.onset.onset_strength(y=y[f0 * HOP:(b + FINE_BLOCK + pad) * HOP], sr=sr, hop_length=FINE_HOP, lag=q)
        for x in (here - f0) * q:
            a = max(0, int(x) - q)
            out.append((f0 * q + a + int(np.argmax(env[a:x + q + 1]))) * FINE_HOP / float(sr))
    return np.sort(np.asarray(out, dtype=float))


def _listen(y: np.ndarray, sr: int, from_start: bool):
    """(정확한 온셋 시각, 온셋 강도, 강도의 시각). from_start: y 가 파일의 처음부터다."""
    n = START_PAD * HOP if from_start else 0
    y = np.concatenate([np.zeros(n, dtype=y.dtype), y])
    on, env, times = detect(y, sr)
    return exact_times(y, sr, on) - n / float(sr), env, times - n / float(sr)


def match(a: np.ndarray, b: np.ndarray, tol: float) -> list[tuple[int, int]]:
    """시간순인 a, b 의 1:1 짝짓기(허용 오차 tol 초 안): 짝이 가장 많은 것, 같으면 시각 차의 합이 가장 작은 것.

    가까운 쌍부터 고르면 빠른 음들에서 짝을 잃는다: 렌더 0, 60ms 와 원곡 40, 100ms(40ms 밀림)에서 60-40 을 먼저 짝지어
    0 과 100 이 남는다. tol 보다 넓게 빈 곳을 사이에 둔 온셋끼리는 짝이 될 수 없으므로 그런 곳에서 나누어 푼다.
    """
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    t = np.sort(np.concatenate([a, b]))
    cuts = t[1:][np.diff(t) > tol]
    out = []
    for i, j in zip(np.split(np.arange(a.size), np.searchsorted(a, cuts)), np.split(np.arange(b.size), np.searchsorted(b, cuts))):
        if i.size and j.size:
            out += [(int(i[p]), int(j[q])) for p, q in _best_pairs(a[i], b[j], tol)]
    return out


def _best_pairs(a: np.ndarray, b: np.ndarray, tol: float) -> list[tuple[int, int]]:
    """match 의 한 토막. 가장 좋은 짝은 서로 엇갈리지 않으므로 앞에서부터 차례로 푼다(동적 계획)."""
    n, m = a.size, b.size
    best = np.zeros((n + 1, m + 1))  # best[i, j] = a 의 앞 i 개와 b 의 앞 j 개로 얻은 점수(짝 수 - 작은 거리 벌점)
    small = 1.0 / (max(tol, 1e-9) * (min(n, m) + 1))  # 벌점을 다 더해도 짝 하나보다 작다. tol 0 은 같은 시각끼리만 짝이다
    for i in range(n):
        d = np.abs(a[i] - b)
        pair = np.where(d <= tol, best[i, :-1] + 1.0 - small * d, 0.0)
        best[i + 1, 1:] = np.maximum.accumulate(np.maximum(best[i, 1:], pair))
    out, i, j = [], n, m
    while i and j:
        if best[i, j] == best[i - 1, j]:
            i -= 1
        elif best[i, j] == best[i, j - 1]:
            j -= 1
        else:
            i, j = i - 1, j - 1
            out.append((i, j))
    return out[::-1]


def left_out_line(out: dict) -> str:
    """nothing_to_compare as a line of the reply and the report."""
    ms = out["measures"]
    return (f"원곡에 온셋이 없어 비교에서 뺀 마디 {out['count']}개: " + ", ".join(str(m) for m in ms[:12])
            + (" …" if len(ms) > 12 else ""))


def run_onset_compare(render_wav: Path, original: Path, align: dict, measures: list[dict],
                      tol_ms: float, top_n: int) -> dict:
    amap = {int(m["measure"]): m for m in align["measures"]}
    use = [m for m in measures if m["measure"] in amap]
    if not use:
        raise EarError("BAD_ARGUMENT", "align_json에 고른 마디가 없습니다.", {})
    tol = tol_ms / 1000.0
    yr, sr = io.load_mono(render_wav)
    lo, hi = orig_window(amap, use, cut_bars(align))
    yo, _ = io.load_mono(original, offset=lo, duration=hi - lo)
    on_r, env_r, t_r = io.kept([render_wav], ("onsets", "exact"), lambda: _listen(yr, sr, True))
    on_o, env_o, t_o = _listen(yo, sr, lo <= 0)
    on_o_abs = on_o + lo
    # 원곡 온셋을 렌더 시각으로. 편곡이 쓰지 않는 원곡의 온셋은 빠지고, 두 번 쓰는 원곡의 온셋은 두 자리에 들어간다
    on_o_r = np.sort(orig_places(align, on_o_abs, tol)[1])
    pieces = map_pieces(align) if align.get("mapping_used") == "segments" else None
    # 짝지은 원곡 온셋은 렌더 온셋의 시각으로 마디에 넣는다. 고른 마디 밖의 온셋도 짝을 찾는다(고른 범위의 양 끝도 마디 선이다)
    pairs = match(on_r, on_o_r, tol + FINE_HOP / float(sr))  # 읽는 틀 한 칸만큼은 오차로 치지 않는다
    left_r, left_o = np.ones(on_r.size, dtype=bool), np.ones(on_o_r.size, dtype=bool)
    for i, j in pairs:
        left_r[i] = left_o[j] = False
    paired = on_r[~left_r]
    rows, misbeats = [], []
    for m in use:
        s, e = m["start_sec"], m["end_sec"]
        nm = int(np.sum((paired >= s) & (paired < e)))
        un_r = [float(t) for t in on_r[left_r] if s <= t < e]
        un_o = [float(t) for t in on_o_r[left_o] if s <= t < e]
        n_r, n_o = nm + len(un_r), nm + len(un_o)
        prec = nm / n_r if n_r and n_o else None
        rec = nm / n_o if n_o else None
        if n_o == 0:
            f = None
        elif prec is None or rec is None or (prec + rec) == 0:
            f = 0.0
        else:
            f = 2 * prec * rec / (prec + rec)
        # 박별로 어긋난 온셋 모으기
        segs = io.beat_segments(m)
        for bi, (b0, b1) in enumerate(segs, start=1):
            ro = [t for t in un_o if b0 <= t < b1]
            rr = [t for t in un_r if b0 <= t < b1]
            if ro or rr:
                misbeats.append({"measure": m["measure"], "beat": bi,
                                 "orig_only_render_sec": [r(t) for t in ro],
                                 "render_only_sec": [r(t) for t in rr]})
        # 온셋 강도 곡선 상관(원곡 곡선을 렌더 시각으로 옮겨 같은 격자에서)
        grid = np.arange(s, e, HOP / float(sr))
        corr = None
        if grid.size >= 4:
            er = np.interp(grid, t_r, env_r)
            am = amap[m["measure"]]
            og = (np.interp(grid, [s, e], [am["orig_start_sec"], am["orig_end_sec"]]) if pieces is None
                  else pieces_orig(pieces, grid, KNOT_TOL)) - lo
            eo = np.interp(og, t_o, env_o)
            if er.std() > 1e-9 and eo.std() > 1e-9:
                corr = float(np.corrcoef(er, eo)[0, 1])
        rows.append({"measure": m["measure"], "f": r(f, 4), "precision": r(prec, 4), "recall": r(rec, 4),
                     "render_onsets": n_r, "orig_onsets": n_o, "matched": nm,
                     "envelope_corr": r(corr, 4), **({} if n_o else {"nothing_to_compare": True}),
                     "render_only_sec": [r(t) for t in un_r], "orig_only_render_sec": [r(t) for t in un_o]})
    scored = [x for x in rows if x["f"] is not None]
    ranked = sorted(scored, key=lambda x: x["f"])
    mean_f = float(np.mean([x["f"] for x in scored])) if scored else None
    left_out = [x["measure"] for x in rows if x["f"] is None]
    return {"measures": rows, "mean_f": r(mean_f, 4), "scored_measures": len(scored), "nothing_to_compare": {"count": len(left_out), "measures": left_out},
            "bottom": [{"measure": x["measure"], "f": x["f"], "render_onsets": x["render_onsets"],
                        "orig_onsets": x["orig_onsets"]} for x in ranked[:top_n]],
            "mismatched_beats": misbeats,
            "params": {"detector": "librosa.onset.onset_detect(backtrack=False)", "hop": HOP, "sr": sr,
                       "time_step_ms": r(1000.0 * FINE_HOP / sr, 1), "tolerance_ms": tol_ms,
                       "matching": "곡 전체에서 1:1로 가장 많은 짝, 같으면 시각 차가 작은 짝. 짝은 렌더 온셋의 마디에 넣음",
                       "times": "모든 시각은 렌더 기준 초(원곡 온셋은 정렬 경로로 옮김)",
                       "orig_window_sec": [r(lo), r(hi)]}}
