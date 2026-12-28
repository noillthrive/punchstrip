"""렌더(마디 표 있음)와 원곡 녹음의 크로마 DTW 정렬.

기본(tempo_ratio_range=(0.9, 1.1)): 비율을 그 범위로 묶는다.
  A) global_search: 비율 격자 x 모든 오프셋 전수 탐색(FFT 상호상관)으로 전역 직선(a, b)
  B) refine_linear: 범위 안에서 warp_score 를 2단 격자로 최대화(오프셋은 마디 표 가운데 기준)
  C) banded_dtw: 그 직선 주위 ±1초 띠 안에서만 DTW 경로 -> 아래 6)의 마디·박 옮기기에 쓴다
  비율이 범위 끝에 걸리거나 다른 위치 점수가 거의 같으면 confidence.warnings 에 적는다.
tempo_ratio_range=None: 아래 1)~5) 예전 자유 DTW(드럼 없는 성긴 렌더에서 경로가 접혀 비율을 틀릴 수 있다).

1) 두 쪽 크로마(chroma_cqt, hop 512, 22050Hz 모노)
2) 프레임 수가 3000을 넘으면 두 쪽을 같은 배수 k로 시간 방향 평균해 줄인다(DTW 행렬 3000x3000 이하)
3) librosa.sequence.dtw(metric='cosine', subseq=True): 렌더가 원곡의 어느 구간인지 찾는다
4) k>1이었으면 찾은 구간 앞뒤 3초만 다시 더 촘촘하게 DTW(정밀화)
5) 경로를 직선 적합(원곡 시각 = a + b x 렌더 시각) -> 시작 오프셋 a, 템포 비율 b
   이어서 직선 변형 유사도(렌더 크로마와, 직선으로 옮긴 원곡 크로마의 평균 코사인)가 가장 큰
   (a, b)를 경로 적합값 근처에서 찾아 더 좋으면 그 값을 쓴다(일정한 화음이 길게 이어지면
   DTW 경로가 블록 안에서 계단처럼 흔들려 직선 적합이 치우치는 것을 바로잡기 위함).
6) 마디·박 경계는 DTW 경로(mapping='path') 또는 직선(mapping='linear')으로 원곡 시각으로 옮긴다.
   경로는 직선과의 편차를 1초 이동 중앙값으로 다듬어 쓴다(경로 끝의 CQT 가장자리 효과 제거).
   저장하는 path 도 다듬은 경로다(직선을 쓰면 직선 위 점).
7) mapping='auto'(기본): 마디·박 경계마다 경로와 직선의 편차 |path - line|(원곡 초)를 재서
   중앙값 <= auto_median_beats 박이고, 최대(1마디 폭 이동 중앙값으로 튀는 점을 누른 뒤) <= auto_max_beats 박이면
   직선, 아니면 경로를 쓴다(path_deviation_decision). 템포가 고정된 곡에서 DTW 경로가 마디 경계를 끌어당기는
   것을 막고, 원곡 템포가 실제로 바뀌는 곳에서만 경로를 쓴다.
   경로를 골랐어도 최종 신뢰도(몰린 박을 고친 뒤)가 낮음이면 직선으로 바꾼다: 믿지 못할 경로의 굴곡은 템포가 아니다.
8) 내보내는 마디·박 표는 한 지도 안에서 언제나 순서대로다. 경로가 여러 박을 한 시각에 몰아 놓은 곳(collapsed_spans)은
   앞뒤의 제대로 벌어진 박 사이를 곧게 나눠 메우고 beat_repairs 에 몇 개인지·어디인지 적는다. segments 의 경계에서만
   원곡 시각이 건너뛰거나 되돌아간다.
9) 경로는 음악이 있는 마디만 따라간다(music_span). 앞의 시그니처와 끝의 쉼은 not_placed, 끝에서 작아졌지만 아직 들리는
   마디(sounding_end)는 지도를 이어 놓고 extrapolated 에 적는다.
"""
from __future__ import annotations

import logging
import math
import time
from pathlib import Path
from typing import NamedTuple

import numpy as np

from . import io
from .chroma import Chroma, HOP, for_file
from .io import EarError, r
from .stems import outside_block
from .stereo import ranges

log = logging.getLogger("mabiear.align")

MAX_FRAMES = 3000
REFINE_MARGIN_SEC = 3.0
SMOOTH_SEC = 1.0  # 경로 편차 이동 중앙값 폭
MIN_SEC = 0.5     # 이보다 짧은 오디오는 정렬하지 않는다
SCHEMA = "mabiear.align/1"
MAPPINGS = ("auto", "path", "linear")
AUTO_MEDIAN_BEATS = 0.5  # auto: 경계 편차 중앙값 기준(박)
AUTO_MAX_BEATS = 1.0     # auto: 경계 편차 최대 기준(박, 1마디 이동 중앙값 뒤)
EDGE_SEC = 1.0           # auto 편차 통계에서 뺄 경로 양 끝 폭(CQT 가장자리 효과, SMOOTH_SEC 와 같은 폭)
AUTO_SUSTAIN_MEASURES = 2  # auto: 넘는 경계가 이 마디 수(x 마디당 박 수 경계) 이상 이어지면 '튐'이 아님
LOCAL_SLOPE_SEC = 8.0    # past an end of the music the map goes on with the pace of this much of the path beside it
QUIET_BAR_DB = 30.0      # a bar this far under the middle bar of the render holds no music (what is left there is ringing)
LEAD_IN_COST = 0.3       # the notes of a lead-in figure match the recording worse than this on the path, each counted once ...
LEAD_IN_TIMES = 1.5      # ... and worse than the middle bar by this factor
LEAD_IN_GAP_DB = 12.0    # its last quarter is this much quieter than its loudest one
LEAD_IN_BARS = 8         # "the other bars" are the first ones of the music, so that the length of the song decides nothing
LEAD_IN_NEARER_SEC = 0.01  # a map without the lead-in brings one of these bars nearer to where it is heard by this much more than it takes any other away
LEAD_IN_LOOK_SEC = 1.5    # where these bars are heard is sought this far around the places the two maps give them
PLACE_APART_SEC = 0.3     # two places where they may be heard are two when they lie this far apart
PLACE_SAME = 0.004        # ... and cannot be told apart when their scores differ by this or less: the same music laid down twice scores up to 0.003 apart
PLACE_COARSE = 0.015      # a place this far below the best one before refining is no rival: refining adds up to 0.008
FIGURE_UNITS = (0, 1, 2, 3, 8)   # the figure of score_finalize: three short notes and a long one, in units of its short note
FIGURE_TOL_SEC = 0.035   # an onset this near to a note of the figure is that note
FIGURE_WEAK = 0.1        # each of its notes begins at least this strongly (share of the strongest)
FIGURE_STRAY = 0.25      # an onset between them of this strength is another note: the bar holds something else
FIGURE_HELD_DB = 27.0    # the long note is held: this far under its attack at most, in the middle of its length
FIGURE_LATE_SEC = 0.09   # an instrument sounds up to this long after the written time, each by its own delay
FIGURE_WINDOW, FIGURE_BANDS = 1024, 64   # samples of a window and mel bands of the curve its onsets are read from
TAIL_FLOOR_DBFS = -60.0  # after the music the render still sounds where two blocks in a row reach this ...
TAIL_UNDER_DB = 45.0     # ... and this far under its loudest second
TAIL_BLOCK_SEC = 0.1
FIGURE_FLOOR_DB = 40.0   # onsets are measured above this level under the loudest: from digital silence the first one would dwarf the rest
LEVEL_FRAME_SEC = 0.1    # a level frame (chroma.compute) reaches less than this far ahead
AUTO_P90_BEATS = 0.4       # auto: 경계 편차의 90번째 백분위가 이 박 수를 넘으면 편차가 퍼진 것(템포가 바뀜)으로 봄


def group(c: np.ndarray, k: int) -> np.ndarray:
    if k <= 1:
        return c
    n = c.shape[1] // k * k
    rest = c.shape[1] - n
    g = c[:, :n].reshape(12, -1, k).mean(axis=2)
    if rest:
        g = np.concatenate([g, c[:, n:].mean(axis=1, keepdims=True)], axis=1)
    nv = np.linalg.norm(g, axis=0)
    nv[nv < 1e-12] = 1.0
    return g / nv


def group_times(times: np.ndarray, k: int) -> np.ndarray:
    if k <= 1:
        return times
    n = times.size // k * k
    t = times[:n].reshape(-1, k).mean(axis=1)
    if times.size > n:
        t = np.concatenate([t, [times[n:].mean()]])
    return t


def dtw(X: np.ndarray, Y: np.ndarray):
    import librosa

    subseq = X.shape[1] <= Y.shape[1]
    D, wp = librosa.sequence.dtw(X=X, Y=Y, metric="cosine", subseq=subseq, backtrack=True)
    wp = np.asarray(wp)[::-1]
    # 경로 비용 = 경로가 지나는 칸의 코사인 거리 평균
    cost = 1.0 - np.sum(X[:, wp[:, 0]] * Y[:, wp[:, 1]], axis=0)
    return wp, cost, subseq


def baseline_cost(X: np.ndarray, Y: np.ndarray) -> float:
    """아무렇게나 맞췄을 때의 평균 코사인 거리(신뢰도 비교용). 큰 행렬은 표본으로."""
    rng = np.random.default_rng(0)
    xi = rng.integers(0, X.shape[1], size=min(4000, X.shape[1] * 4))
    yi = rng.integers(0, Y.shape[1], size=xi.size)
    return float(np.mean(1.0 - np.sum(X[:, xi] * Y[:, yi], axis=0)))


def dedupe(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """x 가 같은 점들은 y 평균으로 합친다(x 오름차순)."""
    ux, inv = np.unique(x, return_inverse=True)
    sums = np.bincount(inv, weights=y)
    cnt = np.bincount(inv)
    return ux, sums / cnt


def warp_score(Xr: np.ndarray, tr: np.ndarray, Yo: np.ndarray, to: np.ndarray, a: float, b: float) -> float:
    """렌더 프레임 t 를 원곡 a + b t 로 옮겼을 때 평균 코사인 유사도(범위 밖 프레임은 0).

    원곡 구간(search_sec)이 렌더(× b)보다 짧으면 렌더 프레임 수로 나누지 않고 구간 안에 든 프레임의 평균을 쓴다
    (든 프레임이 들어갈 수 있는 수의 MIN_OVERLAP 미만이면 0). 렌더 프레임 수로 나누면 b 가 작을수록 렌더가 줄어 구간에
    더 많이 들어가 점수가 커져 비율이 범위 아래 끝으로 쏠린다. 구간이 렌더보다 길면(보통) 렌더 프레임 수로 나눈다.
    """
    dt = (to[-1] - to[0]) / max(1, to.size - 1)
    pos = (a + b * tr - to[0]) / dt
    valid = (pos >= 0) & (pos <= Yo.shape[1] - 1)
    if not valid.any():
        return 0.0
    p = pos[valid]
    i0 = np.floor(p).astype(int)
    i1 = np.minimum(i0 + 1, Yo.shape[1] - 1)
    f = p - i0
    w = Yo[:, i0] * (1 - f) + Yo[:, i1] * f
    nw = np.linalg.norm(w, axis=0)
    nw[nw < 1e-12] = 1.0
    sim = np.sum(Xr[:, valid] * w, axis=0) / nw
    cap = fit_frames(tr, to, b)
    if cap >= tr.size:
        return float(sim.sum() / tr.size)
    n_valid = int(valid.sum())
    if n_valid < MIN_OVERLAP * cap:
        return 0.0
    return float(sim.sum() / n_valid)


MIN_OVERLAP = 0.5  # 원곡 구간이 렌더보다 짧을 때 점수를 매기는 최소 겹침(들어갈 수 있는 프레임 수에 대한 비율)
WINDOW_OUT_TOL = 0.5  # 2차: 옮긴 렌더 마디 범위가 search_sec 구간을 이보다(초) 많이 벗어나면 경고


def fit_frames(tr: np.ndarray, to: np.ndarray, b: float) -> float:
    """비율 b 에서 원곡 구간 [to[0], to[-1]] 에 들어갈 수 있는 렌더 프레임 수(렌더 프레임 수 이하)."""
    if tr.size < 2 or b <= 0:
        return float(max(1, tr.size))
    dtr = (tr[-1] - tr[0]) / (tr.size - 1)
    cap = (to[-1] - to[0]) / (b * dtr) + 1.0 if dtr > 0 else float(tr.size)
    return float(max(1.0, min(tr.size, cap)))


FREE_REFINE = ((0.5, 0.02, 0.03, 0.0025), (0.04, 0.002, 0.003, 0.00025))
# 전역 탐색 뒤 다듬기: 전역 격자(오프셋 = 원곡 1프레임 약 23ms, 비율 RATIO_STEP)보다 조금 넓게
RANGE_REFINE = ((0.05, 0.005, 0.005, 0.0005), (0.006, 0.001, 0.0006, 0.00005))
OFFSET_REFINE = ((0.05, 0.005, 0.0, 1.0), (0.006, 0.0005, 0.0, 1.0))  # 비율을 고정했을 때


def refine_linear(Xr, tr, Yo, to, a0, b0, stages=FREE_REFINE, b_lo: float = 0.3,
                  b_hi: float = math.inf, tc: float = 0.0) -> tuple[float, float, float]:
    """(a, b) 격자를 좁혀 가며 warp_score 최대. b는 [b_lo, b_hi] 안만.

    tc: 격자의 기준 시각. 오프셋을 '렌더 tc초가 원곡 몇 초인가'(ac = a + b·tc)로 두고 찾으면 긴 렌더에서
    a와 b가 서로 얽히지 않는다(tc=0이면 a 를 그대로 찾는다). 반환 (점수, a, b).
    """
    best = (warp_score(Xr, tr, Yo, to, a0, b0), a0 + b0 * tc, b0)
    for da, sa, db_, sb in stages:
        _, cac, cb = best
        for b in np.arange(cb - db_, cb + db_ + 1e-12, sb):
            if b <= b_lo - 1e-12 or b > b_hi + 1e-12 or b <= 0.3:
                continue
            for ac in np.arange(cac - da, cac + da + 1e-12, sa):
                s = warp_score(Xr, tr, Yo, to, ac - b * tc, b)
                if s > best[0] + 1e-9:
                    best = (s, float(ac), float(b))
    s, ac, b = best
    return s, ac - b * tc, b


# ---------------------------------------------------------------- 비율 범위 제한 정렬

DEFAULT_RATIO_RANGE = (0.9, 1.1)
FREE_RATIO_RANGE = (0.5, 2.0)  # what an alignment without a range accepts
RATIO_STEP = 0.005   # 전역 탐색의 비율 격자
ALT_MAX = 3          # 반복 후보(다른 위치)를 이만큼까지 적는다
REPEAT_RATIO = 0.95  # 다른 위치 점수가 최고점의 이 비율 이상이면 반복 경고 + 신뢰도 한 단계 낮춤
BAND_SEC = 1.0       # 띠 DTW: 전역 직선에서 원곡 쪽으로 ±BAND_SEC 안만
BAND_PENALTY = 1e3   # 띠 밖 칸의 비용(코사인 거리는 0~2)
EDGE_TOL = RATIO_STEP / 2  # 비율이 범위 끝에서 이만큼 안이면 '끝에 걸림'


def parse_ratio_range(v) -> tuple[float, float] | None:
    if v is None:
        return None
    if (not isinstance(v, (list, tuple)) or len(v) != 2
            or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)):
        raise EarError("BAD_ARGUMENT", "'tempo_ratio_range'는 [최소, 최대] 두 숫자이거나 null이어야 합니다.",
                       {"tempo_ratio_range": v})
    lo, hi = float(v[0]), float(v[1])
    if not (0.5 <= lo < hi <= 2.0):
        raise EarError("BAD_ARGUMENT", "'tempo_ratio_range'는 0.5 ≤ 최소 < 최대 ≤ 2.0 이어야 합니다.",
                       {"tempo_ratio_range": v})
    return lo, hi


def global_search(Xr: np.ndarray, tr: np.ndarray, Yo: np.ndarray, to: np.ndarray, t0: float, t1: float,
                  lo: float, hi: float) -> dict:
    """렌더 [t0, t1] 구간 크로마를 비율 b만큼 늘려 원곡 크로마 위를 미는 전수 탐색.

    b 격자(lo~hi, RATIO_STEP)마다 렌더 크로마를 원곡 프레임 간격으로 다시 뽑고(선형 보간 뒤 L2 정규화),
    12음 각각을 FFT 상호상관해 모든 오프셋의 코사인 합을 한 번에 구한다. 점수 = 코사인 합 / 렌더 프레임 수
    (원곡 밖으로 나간 프레임은 0). 반환 a = 렌더 0초가 원곡 몇 초인지.

    원곡 구간이 렌더(× b, L 프레임)보다 짧으면 점수 = 겹친 프레임의 평균 코사인(겹침이 원곡 프레임 수의 MIN_OVERLAP
    미만인 오프셋은 뺀다). L 로 나누면 b 가 작을수록(L 이 작을수록) 점수가 커져 비율이 범위 아래 끝으로 쏠리고,
    원곡 프레임 수로 나누면 반대로 렌더를 늘려 원곡의 다른 소리(앞 무음 등)까지 덮는 쪽으로 쏠린다. L ≤ 원곡 프레임 수면
    L 로 나눈다. 반환 window_shorter = 어떤 비율에서든 렌더가 원곡 구간보다 길었는가, curve = 고른 비율의 오프셋별 점수(원곡 1프레임 간격).
    """
    dt = float((to[-1] - to[0]) / max(1, to.size - 1))
    n_o = Yo.shape[1]
    sel = (tr >= t0) & (tr <= t1)
    if sel.sum() < 4:
        sel = np.ones_like(tr, dtype=bool)
    Xs, ts = Xr[:, sel], tr[sel]
    ratios = np.arange(lo, hi + 1e-9, RATIO_STEP)
    if ratios[-1] < hi - 1e-9:
        ratios = np.append(ratios, hi)
    best = {"score": -1.0}
    per_ratio = []
    shorter = False
    Yf_cache: dict[int, np.ndarray] = {}
    for b in ratios:
        L = max(4, int(np.floor((ts[-1] - ts[0]) * b / dt)) + 1)
        tq = ts[0] + np.arange(L) * dt / b
        R = np.empty((12, L))
        for c in range(12):
            R[c] = np.interp(tq, ts, Xs[c])
        nr = np.linalg.norm(R, axis=0)
        nr[nr < 1e-12] = 1.0
        R /= nr
        nfft = 1 << int(np.ceil(np.log2(n_o + L)))
        if nfft not in Yf_cache:
            Yf_cache[nfft] = np.fft.rfft(Yo, n=nfft, axis=1)
        Rf = np.fft.rfft(R[:, ::-1], n=nfft, axis=1)
        full = np.fft.irfft((Yf_cache[nfft] * Rf).sum(axis=0), n=nfft)
        # full[L-1+s] = sum_j R[:, j]·Y[:, s+j], s = -(L-1) .. n_o-1
        if L > n_o:
            shorter = True
            s_all = np.arange(n_o + L - 1) - (L - 1)
            ov = np.minimum(n_o, s_all + L) - np.maximum(0, s_all)
            sc = np.where(ov >= MIN_OVERLAP * n_o, full[: n_o + L - 1] / np.maximum(ov, 1), -1.0)
        else:
            sc = full[: n_o + L - 1] / L
        i = int(np.argmax(sc))
        s = i - (L - 1)
        a = float(to[0] + s * dt - b * ts[0])
        per_ratio.append((float(b), float(sc[i])))
        if sc[i] > best["score"]:
            # 같은 비율에서 2초 넘게 떨어진 다음 봉우리(애매함 판단용)
            far = np.abs(np.arange(sc.size) - i) * dt > 2.0
            second = float(sc[far].max()) if far.any() else None
            # other placements (each >= 2 s from the ones already taken) scoring >= 0.85 of the best: repeats
            alts = []
            taken = [i]
            for jj in np.argsort(sc)[::-1][:4000]:
                if sc[jj] < 0.85 * sc[i] or len(alts) >= ALT_MAX:
                    break
                if all(abs(int(jj) - k) * dt > 2.0 for k in taken):
                    taken.append(int(jj))
                    alts.append({"offset_sec": float(to[0] + (int(jj) - (L - 1)) * dt - b * ts[0]),
                                 "score": float(sc[jj])})
            best = {"score": float(sc[i]), "a": a, "b": float(b), "second_peak": second, "alternatives": alts, "curve": sc}
    best["ratios_tried"] = int(ratios.size)
    best["window_shorter"] = bool(shorter)
    best["score_by_ratio"] = [[r(b, 4), r(v, 4)] for b, v in per_ratio]
    best["per_ratio"] = per_ratio
    return best


def banded_dtw(Xr: np.ndarray, tr: np.ndarray, Yo: np.ndarray, to: np.ndarray, a: float, b: float,
               band: float = BAND_SEC):
    """직선 원곡 = a + b x 렌더 주위 ±band초 띠 안에서만 DTW 경로를 찾는다(띠 밖 칸은 큰 비용).

    렌더 프레임 중 직선 위치가 원곡 범위(±band) 밖인 것은 뺀다. 반환 (wp[렌더idx, 원곡idx], cost, info).
    """
    import librosa

    line = a + b * tr
    keep = np.nonzero((line >= to[0] - band) & (line <= to[-1] + band))[0]
    if keep.size < 4:
        raise EarError("ALIGN_FAILED", "정렬 직선(찾았거나 고정한 시작·비율)이 원곡 범위 밖입니다.",
                       {"offset_sec": r(a), "tempo_ratio": r(b, 4)})
    lo_t, hi_t = line[keep[0]] - band - 0.5, line[keep[-1]] + band + 0.5
    osel = np.nonzero((to >= lo_t) & (to <= hi_t))[0]
    X = Xr[:, keep]
    Y = Yo[:, osel]
    C = 1.0 - X.T @ Y
    dist = np.abs(to[osel][None, :] - line[keep][:, None])
    C[dist > band] = BAND_PENALTY
    m_real = C.shape[1]
    if C.shape[0] >= m_real:
        # librosa 의 subseq DTW 는 행(렌더)이 열(원곡)보다 많으면 범위 밖 열 번호를 돌려준다.
        # 띠 밖과 같은 비용의 열을 덧대 열을 행보다 많게 한다(경로는 덧댄 열을 쓰지 않는다).
        C = np.concatenate([C, np.full((C.shape[0], C.shape[0] - m_real + 2), BAND_PENALTY)], axis=1)
    D, wp = librosa.sequence.dtw(C=C, subseq=True, backtrack=True)
    wp = np.asarray(wp)[::-1]
    wp = wp[(wp[:, 1] < m_real) & (wp[:, 0] < C.shape[0])]
    if wp.shape[0] < 2:
        raise EarError("ALIGN_FAILED", "띠 DTW 경로가 너무 짧습니다.", {"path_points": int(wp.shape[0])})
    cost = C[wp[:, 0], wp[:, 1]]
    if np.any(cost >= BAND_PENALTY):
        log.warning("banded dtw path left the band at %d cells", int(np.sum(cost >= BAND_PENALTY)))
        cost = np.minimum(cost, 2.0)
    wp_full = np.stack([keep[wp[:, 0]], osel[wp[:, 1]]], axis=1)
    return wp_full, cost, {"band_sec": band, "render_frames": int(keep.size), "orig_frames": int(osel.size)}


def parse_search(search_sec, orig_dur: float) -> tuple[float, float]:
    if search_sec is None:
        return 0.0, orig_dur
    if (not isinstance(search_sec, (list, tuple)) or len(search_sec) != 2
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in search_sec)):
        raise EarError("BAD_ARGUMENT", "'search_sec'는 [시작초, 끝초] 두 숫자여야 합니다.", {"search_sec": search_sec})
    a, b = float(search_sec[0]), float(search_sec[1])
    if not (math.isfinite(a) and math.isfinite(b)):
        raise EarError("BAD_ARGUMENT", "'search_sec'는 유한한 숫자여야 합니다(NaN·무한대 안 됨).", {"search_sec": str(search_sec)})
    b = min(b, orig_dur)
    if a < 0 or b - a < 1.0:
        raise EarError("BAD_ARGUMENT", "'search_sec' 구간이 잘못됐습니다(0 이상, 1초 이상).",
                       {"search_sec": search_sec, "orig_duration_sec": r(orig_dur)})
    return a, b


def render_beat_sec(meta: dict) -> tuple[float, str]:
    """렌더 박 길이(초). 메타 마디 표의 박 간격 중앙값(렌더 메타의 템포로 계산된 값), 없으면 tempo_map 첫 템포."""
    gaps = []
    for m in meta.get("measures") or []:
        b = list(m.get("beats") or []) + [m["end_sec"]]
        if len(b) >= 3:  # 박이 둘 이상 적힌 마디만
            gaps += [b[i + 1] - b[i] for i in range(len(b) - 1) if b[i + 1] > b[i]]
    if gaps:
        return float(np.median(gaps)), "메타 measures[].beats 간격 중앙값(렌더 초)"
    tm = meta.get("tempo_map")
    if (isinstance(tm, list) and tm and isinstance(tm[0], dict) and isinstance(tm[0].get("bpm"), (int, float))
            and tm[0]["bpm"] > 0):
        return 60.0 / float(tm[0]["bpm"]), "tempo_map 첫 템포"
    return 0.5, "기본값 0.5초(메타에 박·템포 없음)"


def on_record(a: float, b: float, t: np.ndarray, recorded: tuple[float, float]) -> np.ndarray:
    """Which of the render seconds t the line a + b t places inside the recording."""
    return (a + b * t >= recorded[0] - 0.001) & (a + b * t <= recorded[1] + 0.001)


def path_deviation_decision(meta: dict, path_map, a: float, b: float, ux: np.ndarray, median_beats: float,
                            max_beats: float, recorded: tuple[float, float] | None = None) -> dict:
    """마디·박 경계마다 경로(path_map)와 직선 a + b t 의 편차를 재 직선/경로 중 하나를 고른다.

    - 경계 = 메타 마디의 박 시각과 마지막 마디 끝(렌더 초, 같은 시각은 하나로).
    - 경로 양 끝 EDGE_SEC 안(과 경로 밖에서 늘려 쓴 곳)의 경계는 통계에서 뺀다(CQT 가장자리 효과로 경로가
      한 점에 몰리기 쉬움). 남는 경계가 3개 미만이면 모두 쓴다.
    - median = |편차| 중앙값. max = 편차를 1마디 폭(박 수 + 1개 경계) 이동 중앙값으로 다듬은 뒤의 |최대|
      (DTW 경로의 한두 박짜리 튐은 누르고, 원곡 템포가 실제로 바뀌어 여러 박 이어지는 편차는 남긴다).
      max_raw = 다듬기 전 |최대|(참고값).
    - 박 길이(beat_sec) = 렌더 박 길이 x 템포 비율(원곡 초).
    - recorded = 녹음에 있는 원곡 시각 (처음, 끝). 직선이 그 밖에 놓는 경계는 세지 않는다.
    """
    from scipy.ndimage import median_filter

    ms = meta["measures"]
    t = sorted({round(float(x), 6) for m in ms for x in m["beats"]} | {round(float(ms[-1]["end_sec"]), 6)})
    t = np.asarray(t, dtype=float)
    if recorded is not None and (k := on_record(a, b, t, recorded)).sum() >= 3:
        t = t[k]
    dev = np.asarray(path_map(t), dtype=float) - (a + b * t)
    inner = (t >= ux[0] + EDGE_SEC) & (t <= ux[-1] - EDGE_SEC)
    use = inner if inner.sum() >= 3 else np.ones_like(inner)
    tu, du = t[use], dev[use]
    beats_per_measure = int(np.median([len(m["beats"]) for m in ms])) if ms else 4
    win = max(1, beats_per_measure + 1) | 1
    win = min(win, max(1, (du.size // 2) * 2 - 1))
    dsm = median_filter(du, size=win, mode="mirror") if du.size > 2 and win > 1 else du
    rb, src = render_beat_sec(meta)
    beat = rb * b
    med = float(np.median(np.abs(du))) if du.size else 0.0
    mx = float(np.max(np.abs(dsm))) if dsm.size else 0.0
    i_raw = int(np.argmax(np.abs(du))) if du.size else 0
    mx_raw = float(abs(du[i_raw])) if du.size else 0.0
    i_sm = int(np.argmax(np.abs(dsm))) if dsm.size else 0
    med_b, mx_b = med / beat, mx / beat
    # 최대 편차가 기준을 넘어도 그 묶음들이 짧고(AUTO_SUSTAIN_MEASURES마디 미만) 나머지 경계가 대부분 직선 가까이 있으면
    # (경계 편차의 90번째 백분위 <= AUTO_P90_BEATS박) 직선을 지킨다. 긴 고정 템포 렌더에서 빈 마디 등 한 마디짜리 튐 몇 개
    # 때문에 렌더 전체가 경로로 바뀌는 것을 막는다. 템포가 실제로 바뀌면 편차가 여러 곳에 퍼져 90번째 백분위가 커진다.
    # ('앞뒤 1마디가 직선으로 돌아옴'을 조건으로 삼지 않는 까닭: 1마디 이동 중앙값이 튐 둘레를 넓혀 실제 녹음에서는 거의 늘 실패한다.)
    over = np.abs(dsm) > max_beats * beat if dsm.size else np.zeros(0, dtype=bool)
    frac = float(over.mean()) if over.size else 0.0
    p90_b = float(np.percentile(np.abs(dsm), 90)) / beat if dsm.size else 0.0
    sustain_n = AUTO_SUSTAIN_MEASURES * max(1, beats_per_measure)
    runs = []
    i = 0
    while i < over.size:
        if over[i]:
            j = i
            while j + 1 < over.size and over[j + 1]:
                j += 1
            side = "start" if i == 0 else ("end" if j == over.size - 1 else None)
            runs.append({"from_render_sec": r(float(tu[i]), 3), "to_render_sec": r(float(tu[j]), 3),
                         "boundaries": j - i + 1, "spike": (j - i + 1) < sustain_n, "touches_edge": side})
            i = j + 1
        else:
            i += 1
    spikes = sum(x["boundaries"] for x in runs if x["spike"])
    long_runs = [x for x in runs if not x["spike"]]
    const = constant_tempo(meta)
    if med_b > median_beats:
        linear_ok = False
        reason = f"경계 편차 중앙값 {med_b:.2f}박 > {median_beats:g}박이라 경로"
    elif mx_b <= max_beats:
        linear_ok = True
        reason = f"경계 편차 중앙값 {med_b:.2f}박·최대 {mx_b:.2f}박이 기준 안이라 직선"
    else:
        spread = p90_b > AUTO_P90_BEATS
        linear_ok = not long_runs and not spread
        detail = (f"최대 {mx_b:.2f}박 > {max_beats:g}박인 경계 {int(over.sum())}/{over.size}곳, 묶음 {len(runs)}개"
                  f"(가장 긴 것 {max(x['boundaries'] for x in runs)}경계, 기준 {sustain_n}경계 = {AUTO_SUSTAIN_MEASURES}마디), "
                  f"편차 90번째 백분위 {p90_b:.2f}박(기준 {AUTO_P90_BEATS:g}박)")
        if linear_ok:
            reason = f"{detail}: 짧은 튐뿐이고 경계 90%가 직선 가까이 있어 직선 유지"
        elif long_runs:
            d0 = long_runs[0]
            reason = (f"{detail}: {d0['from_render_sec']}~{d0['to_render_sec']}초 렌더에서 편차가 "
                      f"{AUTO_SUSTAIN_MEASURES}마디 넘게 이어져 경로")
        else:
            reason = f"{detail}: 직선에서 벗어난 경계가 곳곳에 퍼져 있어(원곡 템포가 바뀌거나 구간이 다름) 경로"
    return {
        "mapping_used": "linear" if linear_ok else "path",
        "mapping_reason": reason,
        "over_max": {"boundaries": int(over.sum()), "fraction": r(frac, 3), "runs": runs[:20],
                     "spike_boundaries": int(spikes), "sustain_boundaries": int(sustain_n),
                     "p90_beats": r(p90_b, 3), "p90_threshold_beats": AUTO_P90_BEATS,
                     "constant_render_tempo": const},
        "path_deviation_sec": {"median": r(med, 4), "max": r(mx, 4), "max_raw": r(mx_raw, 4),
                               "max_at_render_sec": r(float(tu[i_sm]), 3) if tu.size else None,
                               "max_deviation_at_sec": r(float(a + b * tu[i_sm]), 3) if tu.size else None,
                               "max_raw_at_render_sec": r(float(tu[i_raw]), 3) if tu.size else None},
        "path_deviation_beats": {"median": r(med_b, 3), "max": r(mx_b, 3), "max_raw": r(mx_raw / beat, 3)},
        "beat_sec": r(beat, 4), "beat_sec_render": r(rb, 4), "beat_source": src,
        "thresholds_beats": {"median": median_beats, "max": max_beats},
        "boundaries": int(t.size), "boundaries_used": int(tu.size), "edge_excluded": int(t.size - tu.size),
        "smoothing_boundaries": int(win),
        "rule": (f"경계 편차 중앙값 > {median_beats:g}박이면 경로. 아니고 최대(1마디 이동 중앙값 뒤) <= {max_beats:g}박이면 직선. "
                 f"최대가 넘으면 넘는 묶음이 {AUTO_SUSTAIN_MEASURES}마디 넘게 이어지거나 경계 편차의 90번째 백분위가 "
                 f"{AUTO_P90_BEATS:g}박을 넘을 때만 경로. 경로 양 끝 {EDGE_SEC:g}초 안 경계는 뺌. "
                 "auto에서 경로를 골랐어도 정렬 신뢰도가 낮음이면 직선(path_refused)"),
    }


def figure_unit(meta: dict) -> int:
    """Ticks of a short note of the figure score_finalize puts in front of a score: it follows the first tempo."""
    from .scorenotes import tempo_events

    bpm = next((v for _, v in tempo_events(meta)), 120.0)
    return 12 if bpm < 85 else 24 if bpm < 170 else 48


def declared_lead_in(meta: dict) -> int | None:
    """How many bars at the start of the render its meta names as the signature's (lead_in_measures of render_wav): 0 when it
    names none there, None when it does not say, as one of an older version or of another program. These bars are not placed,
    but for a render that has no others and for bars in a segment the caller named (lead_in_placed). A silent bar at the start
    that is not named falls out by a rule of its own (music_span)."""
    said = meta.get("lead_in_measures")
    if not isinstance(said, list) or any(not isinstance(x, int) or isinstance(x, bool) for x in said):
        return None
    ms = meta["measures"]
    return next((i for i, m in enumerate(ms) if m["measure"] not in said), len(ms))


def lead_in_bars(meta: dict) -> int:
    """How many bars score_finalize puts in front of this score, if it ran: whole bars for its figure and a quarter of rest.
    0 when the render does not begin with bar 1 or has no ticks."""
    ms = meta["measures"]
    if ms[0]["measure"] != 1 or any(not isinstance(m.get("tick"), int) for m in ms):
        return 0
    need = FIGURE_UNITS[-1] * figure_unit(meta) + 96
    return next((i for i, m in enumerate(ms) if m["tick"] - ms[0]["tick"] >= need), 0)


def figure_times(meta: dict, n: int) -> np.ndarray:
    """Render seconds of the four onsets of the figure and of its end, for a lead-in of n bars."""
    a, b = meta["measures"][0], meta["measures"][n]
    return a["start_sec"] + np.array(FIGURE_UNITS) * figure_unit(meta) * (b["start_sec"] - a["start_sec"]) / (b["tick"] - a["tick"])


def figure_onsets(render_wav: Path, start: float, end: float, unit: float) -> tuple[np.ndarray, np.ndarray]:
    """(seconds after start, strength with the strongest = 1) of the note onsets in [start, end) of the render. The curve is
    fine enough for notes a unit apart, and no window reaches past the end, where the music begins. A place where the sound
    stops is no onset, however sharp the cut."""
    import librosa

    from .downbeat import HOP_FULL, pick_peaks

    y, sr = io.load_mono(render_wav, offset=start, duration=end - start)
    size, lag, lead = FIGURE_WINDOW, 4, sr // 4                              # the silence in front gives a note at the very start its onset
    if y.size < size or not np.any(y):
        return np.zeros(0), np.zeros(0)
    mel = librosa.feature.melspectrogram(y=np.concatenate([np.zeros(lead, dtype=np.float32), y]), sr=sr, n_fft=size,
                                         hop_length=HOP_FULL, n_mels=FIGURE_BANDS, center=False)
    env = librosa.onset.onset_strength(S=librosa.power_to_db(mel, ref=np.max, top_db=FIGURE_FLOOR_DB), sr=sr,
                                       hop_length=HOP_FULL, lag=lag, center=False)
    t, s = pick_peaks(env / max(float(env.max()), 1e-9), sr, HOP_FULL, min(50.0, 500.0 * unit))
    t = t + (0.5 * size - 0.5 * lag * HOP_FULL - lead) / sr

    def power(x, z):
        part = y[max(0, int(x * sr)):max(0, int(z * sr))]
        return float(np.mean(part ** 2)) if part.size else 0.0

    note = np.array([power(x + 0.015, x + 0.065) > 10 ** (-LEAD_IN_GAP_DB / 10) * power(x - 0.065, x - 0.015) for x in t], dtype=bool)
    return t[note], s[note]


def not_the_figure(render_wav: Path, meta: dict, n: int) -> str | None:
    """None when the first n bars of the render hold the rhythm of the figure and nothing else, else what is against it (for
    the reply). Heard in the render itself: an onset at each of its four notes, all by the same delay, and no other of some
    strength up to the music: none as strong as the weakest of the four, which the wavering of a held note may be. An onset
    where the long note ends is one more note like any other. The fourth note is held: measured against its own attack, for a
    quiet mix is quiet throughout, and a short note may ring."""
    at = figure_times(meta, n) - meta["measures"][0]["start_sec"]
    unit = float(at[1])
    if unit <= 2 * FIGURE_TOL_SEC:
        return "음 사이가 너무 짧아 시그니처의 네 음을 가려 들을 수 없다"
    start = meta["measures"][0]["start_sec"]
    t, s = figure_onsets(render_wav, start, meta["measures"][n]["start_sec"], unit)
    best = (0, 0.0, [0.0] * 4, 0.0, 0.0)
    for late in np.arange(-0.01, FIGURE_LATE_SEC + 1e-6, 0.005):
        off = t[:, None] - late - at[None, :4]
        near = np.abs(off) <= FIGURE_TOL_SEC
        note = [float(s[near[:, k]].max(initial=0.0)) for k in range(4)]
        # an instrument that speaks later than the others repeats a note of theirs a little behind it
        echo = near | ((off > 0) & (off <= min(FIGURE_LATE_SEC, unit - FIGURE_TOL_SEC)))
        got = (sum(x > 0 for x in note), sum(note), note, float(s[~echo.any(axis=1)].max(initial=0.0)), float(late))
        best = max(best, got, key=lambda g: g[:2])
    note, other, late = best[2:]
    heard = sum(x > FIGURE_WEAK * max(note) for x in note)
    if heard < 4:
        return f"시그니처의 네 음 가운데 {heard}개만 들린다"
    if other >= min(FIGURE_STRAY * max(note), *note):
        return "시그니처에 없는 음이 더 들린다"
    y, sr = io.load_mono(render_wav, offset=start, duration=meta["measures"][n]["start_sec"] - start)
    power = lambda x, z: float(np.mean(y[max(0, int(x * sr)):int(z * sr)].astype(float) ** 2))  # noqa: E731
    attack = max(power(at[3] + late + x, at[3] + late + x + 0.04) for x in np.arange(0.0, 0.1, 0.01))
    held = power(at[3] + 2.5 * unit, at[3] + 3.5 * unit)
    return None if held > 0 and held >= attack * 10 ** (-FIGURE_HELD_DB / 10) else "넷째 음이 시그니처처럼 길게 이어지지 않는다"


def is_figure(render_wav: Path, meta: dict, n: int) -> bool:
    """Whether the first n bars of the render hold the figure of score_finalize (not_the_figure)."""
    return not_the_figure(render_wav, meta, n) is None


def music_span(cr: Chroma, meta: dict, skip: int = 0) -> tuple[float, float, int, int] | None:
    """The part of the render that holds music: (from sec, to sec, first bar, last bar as indices). None when it is all of it.

    Bars at both ends without music are left out, ``skip`` bars at the start whatever they hold, and in the first and last
    bar with music a silence of a beat or more: a path has nothing to follow there and is pulled aside."""
    from .chroma import SILENT_SHARE, seg_index

    ms = meta["measures"]
    beat = render_beat_sec(meta)[0]
    at = [seg_index(cr.times, m["start_sec"], m["end_sec"]) for m in ms]
    power = np.array([float(np.mean(cr.rms[i] ** 2)) if np.size(cr.rms[i]) else 0.0 for i in at])
    if not (power > 0).any():
        return None
    floor = float(np.median(power[power > 0])) * 10 ** (-QUIET_BAR_DB / 10)
    full = [k for k, i in enumerate(at) if k >= skip and power[k] >= floor and np.mean(cr.silent[i]) < SILENT_SHARE]
    if not full:
        return None
    i, j = full[0], full[-1]
    t = cr.times[(~cr.silent) & (cr.times >= ms[i]["start_sec"]) & (cr.times <= ms[j]["end_sec"])]
    lead, rest = t[0] - ms[i]["start_sec"] >= beat, ms[j]["end_sec"] - t[-1] >= beat
    if not (i or j < len(ms) - 1 or lead or rest):
        return None
    t0 = float(t[0]) if lead else ms[i]["start_sec"] if i else -math.inf
    return t0, float(t[-1]) if rest else ms[j]["end_sec"] if j < len(ms) - 1 else math.inf, i, j


def sounding_end(render_wav: Path, meta: dict, j: int) -> int:
    """The last bar after bar j in which the render still sounds (its index; j when there is none): a soft ending, a last chord
    that rings. Power is the mean of the channels, as the file has it."""
    ms, sf = meta["measures"], io._sf()
    if j >= len(ms) - 1:
        return j
    try:
        with sf.SoundFile(str(render_wav)) as f:
            sr, step = f.samplerate, max(1, f.samplerate // 100)
            power = np.concatenate([np.zeros(0), *(np.mean(b[:len(b) // step * step].astype(np.float64) ** 2, axis=1).reshape(-1, step).mean(axis=1)
                                                   for b in f.blocks(blocksize=1000 * step, dtype="float32", always_2d=True))])
            second = np.convolve(power, np.ones(min(100, power.size)) / min(100, power.size), "valid") if power.size else power
            floor = max(10 ** (TAIL_FLOOR_DBFS / 10), float(second.max(initial=0.0)) * 10 ** (-TAIL_UNDER_DB / 10))
            size = max(1, round(TAIL_BLOCK_SEC * sr))
            for k in range(len(ms) - 1, j, -1):
                a, b = (min(f.frames, round(ms[k][x] * sr)) for x in ("start_sec", "end_sec"))
                f.seek(a)
                y = f.read((b - a) // size * size, dtype="float32", always_2d=True).astype(np.float64)
                loud = np.mean(y ** 2, axis=1).reshape(-1, size).mean(axis=1) >= floor
                if np.any(loud[1:] & loud[:-1]):
                    return k
    except (OSError, sf.LibsndfileError) as e:
        raise EarError("AUDIO_READ_FAILED", f"오디오를 읽지 못했습니다: {render_wav}", {"path": str(render_wav), "reason": str(e)})
    return j


def path_frames(cr: Chroma, meta: dict, mapping: str, skip: int):
    """(music_span, the frames of the render the path is made of). (None, all of them) with a straight line asked for, or when
    the music is too short for a path of its own."""
    music = None if mapping == "linear" else music_span(cr, meta, skip)
    heard = slice(None) if music is None else (cr.times >= music[0]) & (cr.times <= music[1])
    return (music, heard) if music is None or np.count_nonzero(heard) >= 8 else (None, slice(None))


def head_line(cr: Chroma, co: Chroma, sec: tuple[float, float], a: float, b: float) -> tuple[float, float]:
    """The straight line (a, b) on which the render between two times lies best in the recording, near a given one. In single
    frames and on a grid that does not hang on the given line, so that lines a little apart lead to the same one."""
    on = (cr.times >= sec[0]) & (cr.times < sec[1])
    X, t, mid = cr.unit[:, on], cr.times[on], round(0.5 * (sec[0] + sec[1]), 3)
    at = (a + b * mid, b)
    for step, slope, wide, slopes, turns in ((0.04, 0.01, 16, 4, 4), (0.01, 0.0025, 4, 4, 1)):
        for _ in range(turns):                                      # again from there when the best lies at the edge
            i0, j0 = round(at[0] / step), round(at[1] / slope)
            _, i, j = max((warp_score(X, t, co.unit, co.times, i * step - j * slope * mid, j * slope), i, j)
                          for i in range(i0 - wide, i0 + wide + 1) for j in range(j0 - slopes, j0 + slopes + 1) if j * slope > 0.3)
            at = (i * step, j * slope)
            if abs(i - i0) < wide and abs(j - j0) < slopes:
                break
    return at[0] - at[1] * mid, at[1]


def head_fit(cr: Chroma, co: Chroma, meta: dict, n: int, line: tuple[float, float], path: tuple[np.ndarray, np.ndarray]) -> str | None:
    """How the notes of the figure in the first n bars fit the recording: "worse" than the first bars of the music, "alike",
    or "nothing": the recording does not reach there or is silent, so that there is nothing to match.

    The line and the path of the whole song only say where to look. The path of a long song is made of frames put together,
    longer than a short note, and its costs depend on the length of the song; here the first bars get a line and a path of
    their own in single frames. Each note counts the same, by the half of it at least that has sound beside it: one long note
    that happens to fit must not outweigh three that do not."""
    ms, (a, b), (t, v) = meta["measures"], line, path
    until = [m["end_sec"] for m in ms[n:n + LEAD_IN_BARS]]
    until = ([x for x in until if x - ms[0]["start_sec"] <= MAX_FRAMES * HOP / io.ANALYSIS_SR] or until[:1])[-1]
    on = (t >= ms[n]["start_sec"]) & (t < until)
    if np.count_nonzero(on) >= 4 and np.ptp(t[on]) > 1.0:
        slope = float(np.clip(np.polyfit(t[on], v[on], 1)[0], 0.8 * b, 1.25 * b))
        a, b = float(np.median(v[on] - slope * t[on])), slope
    a, b = head_line(cr, co, (ms[n]["start_sec"], until), a, b)
    at = figure_times(meta, n)
    head = (cr.times >= ms[0]["start_sec"]) & (cr.times < until)
    k = np.round((a + b * cr.times - co.times[0]) * io.ANALYSIS_SR / HOP).astype(int)      # the frame beside it on the line
    sound = (k >= 0) & (k < co.n)
    sound[sound] = ~co.silent[k[sound]]
    there = [np.mean(sound[i]) >= 0.5 if (i := (cr.times >= x) & (cr.times < y)).any() else False for x, y in zip(at[:4], at[1:])]
    if not any(there):
        return "nothing"
    try:
        wp, cost, _ = banded_dtw(cr.unit[:, head], cr.times[head], co.unit, co.times, a, b)
    except EarError:                                                # these bars lie outside the recording
        return "nothing"
    t = cr.times[head][wp[:, 0]]
    part = lambda x, y: cost[(t >= x) & (t < y)]  # noqa: E731
    rest = [float(c.mean()) for m in ms[n:n + LEAD_IN_BARS] if (c := part(m["start_sec"], m["end_sec"])).size]
    note = [float(c.mean()) for x, y, ok in zip(at, at[1:], there) if ok and (c := part(x, y)).size]
    if not rest or not note:
        return "nothing"
    return "worse" if float(np.mean(note)) > max(LEAD_IN_COST, LEAD_IN_TIMES * float(np.median(rest))) else "alike"


def lead_in(cr: Chroma, co: Chroma, meta: dict, n: int, line: tuple[float, float], path: tuple[np.ndarray, np.ndarray],
            render_wav: Path) -> dict | None:
    """What is said of the first n bars of a render whose meta does not name its signature: set aside, or kept although they
    look like one, with the reason (lead_in_block); None when they do not.

    They are set aside when the render holds the figure of score_finalize and a rest there, and the recording has either
    nothing beside it or something that fits clearly worse than the first bars of the music. A first bar of music in this
    very rhythm stays when it matches."""
    ms = meta["measures"]
    edges = np.linspace(ms[0]["start_sec"], ms[n]["start_sec"], max(2, round((ms[n]["tick"] - ms[0]["tick"]) / 96)) + 1)
    edges[-1] = max(edges[-1] - LEVEL_FRAME_SEC, 0.5 * (edges[-2] + edges[-1]))    # a level frame there hears the music already
    power = [float(np.mean(cr.rms[s] ** 2)) if (s := (cr.times >= x) & (cr.times < y)).any() else 0.0 for x, y in zip(edges, edges[1:])]
    rests = 0 < max(power) and power[-1] <= max(power) * 10 ** (-LEAD_IN_GAP_DB / 10)
    why = not_the_figure(render_wav, meta, n)
    if why and not rests:
        return None
    fit = head_fit(cr, co, meta, n, line, path)
    if fit == "alike":
        return None if why else lead_in_block(ms, n, "시그니처 리듬이 들리지만 뒤따르는 마디들만큼 원곡과 맞는다")
    return lead_in_block(ms, n, why or ("" if rests else "시그니처 뒤의 쉼이 들리지 않는다"), fit)


ONLY_THE_SIGNATURE = "시그니처 판정만 끈다. 끝마디 처리는 바뀌지 않는다"


def lead_in_block(ms: list[dict], n: int, why: str = "", fit: str = "") -> dict:
    """What the reply says of the first n bars. why: they stay in the song, for this reason. Else they are set aside, by the
    meta, or (fit) by ear: not placed, while the path may still run through them (through_the_lead_in). The tools that read the
    alignment compare the bars they are asked for, so the text names the bar to begin with."""
    bars = [m["measure"] for m in ms[:n]]
    name, again = f"{bars_text(bars)}마디는", f"keep_lead_in: true로 다시 정렬한다({ONLY_THE_SIGNATURE})"
    begin = f"원곡에 놓지 않았다. 비교는 from_measure: {ms[n]['measure']}부터 한다"
    by_ear = "렌더 메타에 시그니처 표시가 없어 소리로 판단했다. 이 판의 render_wav로 다시 렌더하면 메타가 알려 준다"
    if why:
        text = f"{name} 시그니처로 확인되지 않아 곡에 포함했다({why}). 시그니처면 from_measure: {ms[n]['measure']}부터 비교한다. {by_ear}"
    elif fit:
        text = (f"{name} 시그니처 리듬이 들리고 " + ("들어 본 원곡의 그 자리에는 견줄 소리가 없어" if fit == "nothing" else
                                         "뒤따르는 마디들보다 원곡과 덜 맞아") + f" {begin}. 곡의 일부라면 {again}. {by_ear}")
    else:
        text = f"{name} 렌더 메타가 시그니처 마디로 표시해 {begin}. 곡의 마디로 놓으려면 {again}"
    return {"measures": bars, "set_aside": not why, "source": "render" if fit or why else "meta", "text": text}


def lead_in_placed(bars: list[int], why: str) -> dict:
    """What the reply says of bars that the meta names as the signature's and that are placed all the same."""
    return {"measures": bars, "set_aside": False, "source": "meta",
            "text": f"{bars_text(bars)}마디는 렌더 메타가 시그니처 마디로 표시했지만 {why} 곡의 마디로 놓았다"}


def music_line(cr: Chroma, co: Chroma, ms: list[dict], n: int, maps: tuple[dict, ...], rng, fixed: dict | None) -> tuple[float, float] | None:
    """The straight line (a, b) on which the first bars of the music, those after a lead-in of n bars, lie best in the recording.
    None when the recording holds nothing there.

    It is what the maps are held against, so it is heard anew and taken from none of them: the line that they carry was fitted
    with the lead-in, which the recording does not hold, and may lie half a second off; a map that is that line would be
    measured by itself. The maps say where to listen and nothing else, their ratios neither: a limit made of them is one that a
    wrong map moves. Only the bars that are judged are heard, so that neither the length of the song nor a tempo that changes
    later decides anything. A range, a start or a ratio that the caller gave holds here too.

    Music that repeats is heard at several places, and which of them scores best is chance (PLACE_SAME). They agree on where in
    the bar the music lies and on nothing else. So the line is the one of them that both maps lie nearest to, and None when each
    map lies at another. One case is told apart there: music begins with the first of its repeats, so when the second map, the one
    made without the lead-in, lies at the earlier place, has every bar on it within a frame and is a path that was not refused,
    the line is that place and the first map came in late."""
    head = [m[n:n + LEAD_IN_BARS] for m in (ms, *(x["measures"] for x in maps))]
    t0, t1 = head[0][0]["start_sec"], head[0][-1]["end_sec"]
    at = [m[k] for x in head[1:] for m in x for k in ("orig_start_sec", "orig_end_sec")]
    lo, hi = rng if rng is not None else FREE_RATIO_RANGE
    # what lies farther off is muted and not cut away, up to the length of these bars at the highest ratio: beside a recording that
    # is the shorter one a score counts only the frames inside it (warp_score), and a line gains by leaving bars outside
    far = LEAD_IN_LOOK_SEC + max(0.0, hi * (t1 - t0) - (max(at) - min(at)))
    if lo < DEFAULT_RATIO_RANGE[0] or hi > DEFAULT_RATIO_RANGE[1]:
        co = reaching(co, min(at) - far, max(at) + far)
    around = lambda sec: (co.times >= min(at) - sec) & (co.times <= max(at) + sec)  # noqa: E731
    heard, there = around(LEAD_IN_LOOK_SEC), around(far)
    on = (cr.times >= t0) & (cr.times <= t1)
    if np.count_nonzero(heard & ~co.silent) < 8 or np.count_nonzero(on) < 8:
        return None
    near = Chroma((co.unit * heard)[:, there], co.raw[:, there], co.times[there], co.rms[there], co.sr, co.silent[there])
    if fixed is not None and fixed["anchor"] is not None:
        return fixed_line(cr, near, t0, t1, fixed, rng)[:2]
    found = heard_at(cr, near, t0, t1, lo, hi, None if fixed is None else fixed["b"])
    best = max(found)
    alike = [x for x in found if best[0] - x[0] <= PLACE_SAME]
    starts = np.array([m["start_sec"] for m in head[0]])
    beside = lambda x, bars: np.array([abs(m["orig_start_sec"] - x[1] - x[2] * t) for m, t in zip(bars, starts)])  # noqa: E731
    first, second = (min(alike, key=lambda x: float(np.median(beside(x, bars)))) for bars in head[1:])
    if first is not second and (maps[1]["mapping_decision"]["path_refused"] or second[1] + second[2] * t0 >= first[1] + first[2] * t0
                                or beside(second, head[2]).max() > HOP / io.ANALYSIS_SR):
        return None
    return second[1:]


def heard_at(cr: Chroma, co: Chroma, t0: float, t1: float, lo: float, hi: float, b: float | None = None) -> list[tuple[float, float, float]]:
    """Where the render from t0 to t1 can be heard in the recording: (score, a, b) of the best line and of its rivals at the same
    ratio, each refined, since the grid alone may put the wrong one first. b: a ratio that was given."""
    g = global_search(cr.unit, cr.times, co.unit, co.times, t0, t1, *((lo, hi) if b is None else (b, b)))
    sc, dt = g["curve"], float((co.times[-1] - co.times[0]) / max(1, co.times.size - 1))
    taken = [int(np.argmax(sc))]
    peaks = 1 + np.flatnonzero((sc[1:-1] >= sc[:-2]) & (sc[1:-1] >= sc[2:]) & (sc[1:-1] >= sc[taken[0]] - PLACE_COARSE))
    for k in peaks[np.argsort(-sc[peaks], kind="stable")]:
        if all(abs(k - x) * dt > PLACE_APART_SEC for x in taken):
            taken.append(int(k))
    on = (cr.times >= t0) & (cr.times <= t1)
    refine = (RANGE_REFINE, lo, hi) if b is None else (OFFSET_REFINE, 0.3, math.inf)
    return [refine_linear(cr.unit[:, on], cr.times[on], co.unit, co.times, g["a"] + (k - taken[0]) * dt, g["b"], *refine, tc=0.5 * (t0 + t1))
            for k in taken]


def reaching(co: Chroma, lo: float, hi: float) -> Chroma:
    """The recording made to reach from lo to hi sec. Where it holds nothing every pitch class is equally loud, which is somewhat
    like every bar and tells none from another. Left out, these frames count as bars that do not match, and in a wide range of
    ratios the line of a recording that begins within the song squeezes the bars into it, or stretches them past its ends. The
    default range leaves little room for that. There it changes no choice for the better, and some for the worse where a bar
    repeats."""
    dt = (co.times[-1] - co.times[0]) / max(1, co.times.size - 1)
    before, after = (max(0, math.ceil(x / dt)) for x in (co.times[0] - lo, hi - co.times[-1]))
    fill = lambda x, value: np.pad(x, [(0, 0)] * (x.ndim - 1) + [(before, after)], constant_values=value)  # noqa: E731
    times = np.concatenate([co.times[0] - dt * np.arange(before, 0, -1), co.times, co.times[-1] + dt * np.arange(1, after + 1)])
    return Chroma(fill(co.unit, 12 ** -0.5), fill(co.raw, 0.0), times, fill(co.rms, 0.0), co.sr, fill(co.silent, True))


def through_the_lead_in(full: dict, alone: dict, n: int, line: tuple[float, float] | None) -> bool:
    """Whether the map made through the first n bars, a lead-in, stays the map of the music after them. Of the two maps the one
    nearer to where the first bars of the music are heard (music_line) is taken, and nothing goes before that: a bar that begins
    before the recording does is right when the recording was cut within it.

    A bar counts by how much nearer the one map has it than the other, so a bar on which they agree says nothing, however far off
    it lies. No straight line is an exact measure, and the map through the lead-in stays in doubt. The other one is taken when the
    bar it brings nearest gains more, by LEAD_IN_NEARER_SEC, than any bar loses, the first bar does not go farther by a frame, and
    of the bars that differ the worst does not grow worse: a path that starts late on a held chord may do well on the others. Maps
    that differ by less than a frame at every bar are told apart by the average and the worst.

    Where nothing is heard the map through the lead-in stays, unless it alone fell back to the line (auto, a path of low
    confidence), which rests on no evidence."""
    if line is None:
        fell = [bool(x["mapping_decision"]["path_refused"]) for x in (full, alone)]
        return fell[1] or not fell[0]
    was, now = (off_the_line(x, n, line) for x in (full, alone))
    frame = HOP / io.ANALYSIS_SR
    differ = np.abs(was - now) > frame
    was, now = np.abs(was), np.abs(now)
    if not differ.any():
        return bool(was.mean() < now.mean() or was.max() < now.max())
    gain = np.where(differ, was - now, 0.0)
    return bool(gain[0] < -frame or now[differ].max() > was[differ].max() or gain.max() < max(0.0, -gain.min()) + LEAD_IN_NEARER_SEC)


def off_the_line(res: dict, n: int, line: tuple[float, float]) -> np.ndarray:
    """How far (sec) each of the first bars of the music begins after the straight line (a, b)."""
    return np.array([m["orig_start_sec"] - line[0] - line[1] * m["render_start_sec"] for m in res["measures"][n:n + LEAD_IN_BARS]])


def not_placed(ms: list[dict], span: tuple[float, float, int, int], held, line: bool = False, last: int = 0,
               through: bool = False) -> dict | None:
    """The bars outside the music, for the result; None when there are none. held: per bar, whether something else placed it.
    line: the map is a straight line, which runs on through these bars. last: the last bar in which the render sounds, when that
    is later than the music the path follows. through: the path runs through the bars before the music."""
    before = [m["measure"] for m, h in zip(ms[:span[2]], held) if not h]
    end = max(span[3], last) + 1
    after = [m["measure"] for m, h in zip(ms[end:], held[end:]) if not h]
    if not (before or after):
        return None
    return {"before": before, "after": after, "music_render_sec": [r(ms[span[2]]["start_sec"]), r(ms[span[3]]["end_sec"])],
            "text": f"{bars_text([*before, *after])}마디는 원곡에 놓지 않았다: 곡의 음악이 없는 마디(앞의 시그니처나 앞뒤의 쉼)라 맞출 것이 없다. 표의 "
                    f"원곡 시각은 {'직선을 그대로 이은' if line else '경로를 그대로 이은' if through and not after else '옆 마디의 빠르기로 이어 본'} 값이다"}


def extrapolated_block(ms: list[dict], bars: list[int]) -> dict:
    """The ``extrapolated`` entry of the result: bars at the end that sound, but too softly for the path; they have their place
    from the map run on. Nothing when there are none."""
    at = [m for m in ms if m["measure"] in set(bars)]
    if not at:
        return {}
    return {"extrapolated": {
        "measures": bars, "render_sec": [r(at[0]["start_sec"]), r(at[-1]["end_sec"])],
        "text": f"{bars_text(bars)}마디는 렌더 끝부분까지 앞선 정렬을 연장해 원곡 시각을 추정했다. 원곡에 같은 대목이 있는지 먼저 들어 본다"}}


def constant_tempo(meta: dict) -> bool:
    """렌더 메타의 템포가 하나뿐인가(tempo_map 의 bpm 이 모두 같음)."""
    tm = meta.get("tempo_map")
    if not isinstance(tm, list) or not tm:
        return False
    bpms = {round(float(x.get("bpm")), 3) for x in tm if isinstance(x, dict) and isinstance(x.get("bpm"), (int, float))}
    return len(bpms) == 1


# ---------------------------------------------------------------- 마디·박 시각 표

KNOT_TOL = 1e-3       # 렌더 시각이 이 안이면 같은 마디·박 선(내보내는 시각의 자릿수). 구간 경계도 이만큼 너그럽게 본다
MIN_BEAT_SHARE = 0.33  # 박의 원곡 길이가 직선으로 잰 길이의 이 비율에 못 미치면(0초·거꾸로 포함) 경로가 몰린 박
RUN_SHARE = 0.5       # 메운 토막의 기울기는 비율의 이 배~그 역수 배 안이어야 한다(아니면 앞뒤 박까지 넓혀 다시 메움)
REPAIR_SHARE = 0.1    # 고친 박이 전체의 이 비율을 넘으면 신뢰도 한 단계 낮춤
LEVELS = ("낮음", "보통", "높음")


def lower(level: str) -> str:
    return LEVELS[max(0, LEVELS.index(level) - 1)]


def sec_text(x: float) -> str:
    """초를 줄이지 않고(소수 셋째 자리까지, 끝의 0은 뺌) 적는다. 사람이 segments 에 옮겨 적는 값이다."""
    s = f"{float(x):.3f}".rstrip("0")
    return s + "0" if s.endswith(".") else s


def bars_text(nums) -> str:
    """[3, 4, 5, 9] -> '3-5, 9'."""
    out: list[list[int]] = []
    for n in sorted(set(nums)):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(p) if p == q else f"{p}-{q}" for p, q in out)


def table_rows(ms: list[dict], start: str, beats: str, end: str) -> tuple[list[tuple[int, object]], np.ndarray, np.ndarray]:
    """마디 표를 시각 하나에 한 줄로 편다. 반환 (자리 [(마디 순번, 'start'|박 순번|'end')], 렌더 시각, 옆).

    옆: 시작하는 시각은 +1(그 시각 바로 뒤의 지도를 따름), 마디 끝은 -1(바로 앞의 지도를 따름).
    """
    where: list[tuple[int, object]] = []
    t, side = [], []
    for i, m in enumerate(ms):
        for key, x in [("start", m[start]), *enumerate(m[beats]), ("end", m[end])]:
            where.append((i, key))
            t.append(float(x))
            side.append(-1.0 if key == "end" else 1.0)
    return where, np.asarray(t, dtype=float), np.asarray(side, dtype=float)


def piece_of(t, side, bounds: list[tuple[float, float]]) -> np.ndarray:
    """시각마다 몇 번째 구간(segments)의 지도를 쓰는지. -1 = 구간 밖(전역). 경계는 KNOT_TOL 만큼 어긋나도 같은 선으로 본다."""
    x = np.asarray(t, dtype=float) + np.asarray(side, dtype=float) * KNOT_TOL
    p = np.full(x.shape, -1, dtype=int)
    for k, (t0, t1) in enumerate(bounds):
        p = np.where((x >= t0) & (x < t1), k, p)
    return p


def mask_runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """참이 이어진 곳들의 (처음, 끝) 순번."""
    e = np.diff(np.concatenate([[0], np.asarray(mask, dtype=int), [0]]))
    return list(zip(np.nonzero(e == 1)[0].tolist(), (np.nonzero(e == -1)[0] - 1).tolist()))


def collapsed_spans(t: np.ndarray, v: np.ndarray, piece: np.ndarray, a: float, b: float) -> list[tuple]:
    """표의 줄(렌더 t, 원곡 v)에서 박이 몰린 곳을 찾아 다시 그을 직선 토막들로 돌려준다.

    토막 = (렌더 시작, 렌더 끝, 기준 렌더, 기준 원곡, 기울기). 이웃한 두 시각 사이의 원곡 길이가 직선 길이의 MIN_BEAT_SHARE
    배에 못 미치면 그 두 시각을 모두 의심하고(어느 쪽이 맞는지 알 수 없다), 의심하지 않는 앞뒤 시각을 잇는다. 이은 토막의
    기울기가 여전히 음악 같지 않으면(RUN_SHARE) 그 앞뒤까지 의심해 넓힌다. 표의 처음·끝에 닿아 한쪽뿐이면 남은 쪽에서 비율 b 로, 모두 의심스러우면
    전역 직선 a + b t 로 긋는다. 지도(piece)가 바뀌는 곳은 넘지 않는다: 거기서 뛰는 것은 몰린 것이 아니다.
    """
    spans: list[tuple] = []
    cut = np.nonzero(np.diff(piece))[0] + 1
    for s, e in zip([0, *cut.tolist()], [*cut.tolist(), t.size]):
        o = s + np.argsort(t[s:e], kind="stable")
        first = np.concatenate([[True], np.diff(t[o]) > KNOT_TOL])  # 마디 끝 = 다음 마디 시작은 한 시각
        x, y = t[o][first], v[o][first]
        low = np.diff(y) < MIN_BEAT_SHARE * b * np.diff(x)
        if not low.any():
            continue
        sus = np.concatenate([low, [False]]) | np.concatenate([[False], low])
        x0 = -math.inf if s == 0 else float(x[0])
        x1 = math.inf if e == t.size else float(x[-1])
        while True:
            found, weak = [], []
            for i, j in mask_runs(sus):
                p, q = i - 1, j + 1
                if p >= 0 and q < x.size:
                    k = float((y[q] - y[p]) / (x[q] - x[p]))
                    if not RUN_SHARE * b <= k <= b / RUN_SHARE:
                        weak += [p, q]
                    found.append((float(x[p]), float(x[q]), float(x[p]), float(y[p]), k))
                elif q < x.size:
                    found.append((x0, float(x[q]), float(x[q]), float(y[q]), b))
                elif p >= 0:
                    found.append((float(x[p]), x1, float(x[p]), float(y[p]), b))
                else:
                    found.append((x0, x1, 0.0, a, b))
            if not weak:
                break
            sus[weak] = True
        spans += found
    return spans


def apply_spans(t, v, spans: list[tuple]) -> np.ndarray:
    t, v = np.asarray(t, dtype=float), np.asarray(v, dtype=float)
    for lo, hi, t0, v0, k in spans:
        v = np.where((t >= lo) & (t <= hi), v0 + k * (t - t0), v)
    return v


def repair_report(ms: list[dict], where: list[tuple[int, object]], t: np.ndarray, before: np.ndarray,
                  after: np.ndarray) -> dict:
    """바뀐 시각 목록(beat_repairs). 같은 렌더 시각의 줄(마디 끝 = 다음 마디 시작 = 그 첫 박)은 하나로 센다."""
    rank = [2 if k == "end" else (1 if k == "start" else 0) for _, k in where]  # 같은 시각이면 박 이름을 먼저 쓴다
    rows: list[dict] = []
    total = 0
    order = np.argsort(t, kind="stable")
    for g in np.split(order, np.nonzero(np.diff(t[order]) > KNOT_TOL)[0] + 1):
        total += 1
        moved = [n for n in g.tolist() if abs(after[n] - before[n]) >= 5e-4]
        if moved:
            n = min(moved, key=lambda n: rank[n])
            i, k = where[n]
            rows.append({"measure": ms[i]["measure"], "beat": k + 1 if rank[n] == 0 else (1 if k == "start" else "end"),
                         "was_sec": r(before[n]), "orig_sec": r(after[n])})
    return {"count": len(rows), "share": r(len(rows) / max(1, total), 3), "beats": rows,
            "rule": (f"원곡 길이가 직선 길이의 {MIN_BEAT_SHARE:g}배에 못 미치는 박(0초·거꾸로 포함)과 그 이웃을, 앞뒤의 제대로 벌어진 "
                     "박 사이에 고르게 나눔")}


def join_confirmed(u: np.ndarray, y: np.ndarray, v: float, b: float) -> bool:
    """구간 경계의 저장된 원곡 시각 v 를 그 줄과 같은 쪽의 전역 시각들(u = 경계에서 잰 렌더 초, y = 원곡 초)이 뒷받침하는가.

    전역 지도가 구간의 직선에 그대로 이어지면 구간의 시각은 전역 지도의 시각이기도 하다. 가장 가까운 시각에서 비율 b 로, 가까운 두 시각의
    직선으로, 세 시각의 곡선으로 경계까지 늘려 본 값 가운데 하나라도 v 와 LOADED_LINE_TOL 안이면 그렇다. 시각끼리는 늘리는 거리만큼
    떨어진 것만 쓴다(더 가까우면 적힌 시각의 반올림이 불어난다).
    """
    at: list[int] = []
    for i in np.argsort(np.abs(u), kind="stable").tolist():
        if len(at) < 3 and (not at or abs(u[i]) - abs(u[at[-1]]) >= abs(u[at[0]]) - KNOT_TOL):
            at.append(i)
    return any(abs(np.polyval(np.polyfit(u[at[:n]], y[at[:n]] - b * u[at[:n]], n - 1), 0.0) - v) <= LOADED_LINE_TOL
               for n in range(1, len(at) + 1))


def outside_times(al: dict, segs: list[dict], bounds: list[tuple[float, float]], t: np.ndarray, side: np.ndarray, v: np.ndarray,
                  piece: np.ndarray, a: float, b: float) -> tuple[np.ndarray, list[int]]:
    """예전 파일에서 구간 밖(전역 지도)인데 경계 하나를 사이에 둔 구간의 시각을 받은 줄을 전역 지도로 돌린다.

    같은 쪽의 전역 시각들이 뒷받침하는 시각(join_confirmed)은 맞는 시각이다: 그대로 두고 어림이라고도 하지 않는다.
    전역 지도의 값은 표에 없으므로 되찾는다: 구간 밖의 다른 줄이 모두 전역 직선 위면 그 직선, 아니면 구간 밖에서 가장 가까운
    시각(저장된 path 의 점이나 표의 줄)에서 비율 b 로. 가까운 시각이 LOADED_NEAR_SEC 안에 없으면 어림이다. 반환 (v, 어림한 줄).
    """
    new, unsure = v.copy(), []
    taken = np.zeros(t.size, dtype=bool)
    for sg, bd in zip(segs, bounds):
        at_edge = (np.abs(t - bd[0]) <= KNOT_TOL) | (np.abs(t - bd[1]) <= KNOT_TOL)
        own = float(sg["offset_sec"]) + float(sg["tempo_ratio"]) * t
        taken |= (piece < 0) & at_edge & (np.abs(own - v) <= LOADED_LINE_TOL)
    if not taken.any():
        return new, unsure
    good = (piece < 0) & ~taken
    straight = good.any() and bool((np.abs(a + b * t[good] - v[good]) <= LOADED_LINE_TOL).all())
    x, y = t[good], v[good]
    p = np.asarray(al.get("path") or [], dtype=float)
    if p.ndim == 2 and p.shape[1] == 2:
        # 경계 바로 옆의 점은 예전 규칙으로 어느 쪽 값인지 알 수 없다: 적힌 경계와 맞춘 경계 사이, 그 둘레 KNOT_TOL 은 뺀다
        free = np.isfinite(p).all(axis=1)
        for sg, bd in zip(segs, bounds):
            lo, hi = min(bd[0], float(sg["render_from_sec"])), max(bd[1], float(sg["render_to_sec"]))
            free &= (p[:, 0] < lo - KNOT_TOL) | (p[:, 0] > hi + KNOT_TOL)
        x, y = np.concatenate([x, p[free, 0]]), np.concatenate([y, p[free, 1]])
    edges = np.array(bounds).ravel()
    for n in np.nonzero(taken)[0].tolist():
        u, far = x - t[n], (edges - t[n]) * side[n]  # 옆(side)은 제 쪽의 방향이고, 다음 구간 너머는 다른 전역 토막이다
        own = (u * side[n] > KNOT_TOL) & (u * side[n] <= far[far > KNOT_TOL].min(initial=math.inf) + KNOT_TOL)
        if join_confirmed(u[own], y[own], v[n], b):
            continue
        g, sure = a + b * t[n], straight
        if not straight and x.size:
            k = int(np.argmin(np.abs(x - t[n])))
            g, sure = y[k] + b * (t[n] - x[k]), bool(abs(x[k] - t[n]) <= LOADED_NEAR_SEC)
        if abs(g - v[n]) > LOADED_LINE_TOL:
            new[n] = g
        if not sure:
            unsure.append(n)
    return new, unsure


def repair_loaded(al: dict) -> dict:
    """예전 판이 쓴 align_json 을 이 판의 표 규칙에 맞춘다(파일은 그대로, 읽은 내용만).

    몰린 박을 펴고, segments 경계의 마디가 경계 너머의 시각을 받았으면 제 쪽의 지도로 돌린다(구간 안은 그 구간의 직선, 구간 밖은
    outside_times). 고친 것은 beat_repairs(by "loader")와 confidence.warnings 에 적고, 구간 밖의 시각을 어림했으면 신뢰도를 한 단계
    낮춘다. 이 판이 쓴 파일(beat_repairs 있음)과 표를 알아볼 수 없는 파일은 그대로 돌려준다.
    """
    if "beat_repairs" in al:
        return al
    try:
        ms = al["measures"]
        a, b = float(al["offset_sec"]), float(al["tempo_ratio"])
        if not (ms and b > 0 and math.isfinite(a) and math.isfinite(b)
                and all(len(m["beats_render"]) == len(m["beats_orig"]) for m in ms)):
            return al
        where, t, side = table_rows(ms, "render_start_sec", "beats_render", "render_end_sec")
        _, v, _ = table_rows(ms, "orig_start_sec", "beats_orig", "orig_end_sec")
        if not (np.isfinite(t).all() and np.isfinite(v).all()):
            return al
        segs, bounds = seg_bounds(al, np.unique(t))
        piece = piece_of(t, side, bounds)
        new, unsure = outside_times(al, segs, bounds, t, side, v, piece, a, b)
        for k, sg in enumerate(segs):
            own = float(sg["offset_sec"]) + float(sg["tempo_ratio"]) * t
            new = np.where((piece == k) & (np.abs(own - v) > LOADED_LINE_TOL), own, new)
        spans = collapsed_spans(t, new, piece, a, b)
        new = np.where(piece < 0, apply_spans(t, new, spans), new)
        rep = repair_report(ms, where, t, v, new)
        out = {**al, "beat_repairs": {**rep, "by": "loader"}}
        guessed = bars_text(ms[where[n][0]]["measure"] for n in unsure)
        if not (np.any(np.abs(new - v) >= 5e-4) or guessed):
            return out
        rows = [{**m, "beats_orig": list(m["beats_orig"])} for m in ms]
        for (i, key), x in zip(where, new):
            if key == "start":
                rows[i]["orig_start_sec"] = r(x)
            elif key == "end":
                rows[i]["orig_end_sec"] = r(x)
            else:
                rows[i]["beats_orig"][key] = r(x)
        out["measures"] = rows
        p = np.asarray(al.get("path") or [], dtype=float)
        if spans and p.ndim == 2 and p.shape[1] == 2:
            free = piece_of(p[:, 0], np.ones(p.shape[0]), [(float(sg["render_from_sec"]), float(sg["render_to_sec"]))
                                                           for sg in segs]) < 0
            y = np.where(free, apply_spans(p[:, 0], p[:, 1], spans), p[:, 1])
            out["path"] = [[r(x), r(z)] for x, z in zip(p[:, 0], y)]
        if isinstance(al.get("confidence"), dict):
            out["confidence"] = {**al["confidence"], "warnings": [*(al["confidence"].get("warnings") or []), (
                f"예전 판이 쓴 정렬표라 읽으면서 박 {rep['count']}개의 원곡 시각을 바로잡았다"
                f"({bars_text(x['measure'] for x in rep['beats'])}마디, beat_repairs)"
                + (f". {guessed}마디는 구간 경계 바로 밖인데 가까이에 견줄 시각이 없어 어림했다" if guessed else "")
                + ". align을 다시 돌리면 새 표가 나온다")]}
            if (guessed or rep["share"] > REPAIR_SHARE) and al["confidence"].get("level") in LEVELS:
                out["confidence"]["level"] = lower(al["confidence"]["level"])
        return out
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as e:
        log.warning("align_json table left as it is: %r", e)
        return al


# ---------------------------------------------------------------- 구간별 정렬

MAX_SEGMENTS = 32
SEG_MIN_SEC = 2.0          # 구간 최소 길이(렌더 초)
SEG_RATIO_MIN_SEC = 10.0   # 이보다 짧은 구간은 혼자 비율을 찾지 않는다(전역 비율 또는 구간들이 함께 고른 비율, 시작 위치만 찾음)
RATIO_KEEP = 0.005         # 짧은 구간들을 함께 맞춘 점수가 최고점에서 이만큼 안이면 구별되지 않는 비율로 본다
RATIO_EDGE_SEC = 0.1       # 구별되지 않는 비율들 사이에서 구간 끝이 이보다(초) 많이 움직이면 비율을 확인하지 못한 것
RATIO_DOUBT = 0.02         # 짧은 구간: 혼자 고른 비율의 점수가 쓴 비율의 점수보다 이만큼 넘게 높으면 신뢰도를 낮춘다
OFFSET_STAGES = ((0.05, 0.01, 0.0, 1.0), (0.01, 0.002, 0.0, 1.0))  # refine_linear: 비율은 두고 시작 위치만
LOCAL_WINDOW_MEASURES = 4  # 건너뜀 찾기: 창 길이(마디)
LOCAL_STEP_MEASURES = 2    # 건너뜀 찾기: 창 간격(마디)
JUMP_MIN_SEC = 2.0         # 건너뜀 찾기: 창의 최적 위치가 전역 직선에서 이만큼(원곡 초) 넘게 떨어지면
JUMP_MIN_GAIN = 0.05       # 그리고 그 위치 점수가 전역 직선 위 점수보다 이만큼 넘게 높으면 후보
IN_TOL = 0.25              # 건너뜀 찾기: 창이 원곡 구간 안에 드는지 볼 때 허용하는 넘침(초, 크로마 프레임 가장자리)
JUMP_SAME_SEC = 1.0        # 이웃 창의 떨어진 정도가 이 안이면 같은 후보 구간으로 묶는다
SEG_SURE_SEC = 30.0        # 이보다 짧은 구간은 다른 자리의 점수가 REPEAT_RATIO배만 되어도 스스로 자리를 정하지 못한 것으로 본다
SURE_GAIN = 0.15           # 구간 견주기: 이웃이 비워 둔 자리보다 점수가 이만큼 넘게 높아야 제 자리를 스스로 뒷받침한 것으로 본다
NEAR_STEP_SEC = 0.05       # 이웃의 직선을 이어 간 자리 둘레(±JUMP_SAME_SEC)를 이 간격으로 듣고
NEAR_PULL = 0.05           # 이은 자리에서 1초 벗어날 때마다 점수를 이만큼 깎아 고른다(1초 = 건너뜀 한 번의 값, 비슷하면 이은 자리 그대로)
SEG_SNAP_SEC = 0.051       # 구간 경계가 마디·박 선에서 이 안이면 그 선으로 본다(0.1초까지 적힌 값을 옮겨 적어도 같은 선)
LOADED_LINE_TOL = 0.02     # 예전 파일: 구간 안 시각이 그 구간 직선에서 이보다(초) 벗어나면 다른 구간 값을 받은 것
LOADED_NEAR_SEC = 0.5      # 예전 파일: 구간 밖의 시각을 되찾을 때, 이보다(초) 먼 시각에서 늘린 값은 어림으로 본다
CUT_SHOW_SEC = 0.05        # 마디 안에 있는 구간 경계에서 원곡 시각이 이보다 많이 뛰면 경고
GAP_MIN_SEC = 0.5          # orig_gaps: 어느 구간도 쓰지 않는 원곡이 이보다 길면 적는다


def snap_bound(x: float, knots: np.ndarray) -> float:
    """구간 경계를 가장 가까운 마디·박 선에 맞춘다(SEG_SNAP_SEC 안일 때만). 반올림해 적은 경계가 마디를 앞 구간에 남기지 않게."""
    k = float(knots[int(np.argmin(np.abs(knots - x)))])
    return k if abs(k - x) <= SEG_SNAP_SEC else x


def parse_segments(v, render_dur: float, knots: np.ndarray):
    """segments: [{"render_from_sec": a, "render_to_sec": b}, …] 또는 None. 시각 순서, 겹치지 않음, 각 SEG_MIN_SEC 이상.
    knots(마디·박의 렌더 시각) 가까이 준 경계는 그 시각으로 바꿔 돌려준다."""
    if v is None:
        return None
    if not isinstance(v, list) or not v or len(v) > MAX_SEGMENTS:
        raise EarError("BAD_ARGUMENT", f"'segments'는 1~{MAX_SEGMENTS}개 항목의 배열이어야 합니다.", {"segments": v})
    out = []
    for i, s in enumerate(v):
        ok = (isinstance(s, dict) and set(s) == {"render_from_sec", "render_to_sec"}
              and all(isinstance(s[k], (int, float)) and not isinstance(s[k], bool) for k in s))
        if not ok:
            raise EarError("BAD_ARGUMENT", "segments 항목은 {\"render_from_sec\": 수, \"render_to_sec\": 수}만 받습니다.",
                           {"index": i, "entry": s})
        a, b = float(s["render_from_sec"]), float(s["render_to_sec"])
        if a < 0 or b - a < SEG_MIN_SEC or a > render_dur:
            raise EarError("BAD_ARGUMENT", f"segments[{i}] 구간이 잘못됐습니다(0 이상, 렌더 안, {SEG_MIN_SEC:g}초 이상).",
                           {"index": i, "entry": s, "render_sec": r(render_dur)})
        a, b = snap_bound(a, knots), snap_bound(b, knots)
        if out and a < out[-1][1] - KNOT_TOL:
            raise EarError("BAD_ARGUMENT", f"segments[{i}]가 앞 구간과 겹치거나 순서가 틀렸습니다.", {"index": i, "entry": s})
        out.append((a, min(b, render_dur)))
    return out


def at_bound(b: float, lo: float, hi: float) -> bool:
    return b - lo < EDGE_TOL or hi - b < EDGE_TOL


def shared_ratio(cr: Chroma, co: Chroma, segs: list[tuple[float, float]], short: list[bool], own: list[dict], lo: float,
                 hi: float, b_global: float, global_failed: bool) -> tuple[float, str, tuple[float, float]]:
    """짧은 구간들이 쓸 비율. 모든 구간을 비율 하나로 함께 맞춘 점수(길이 가중, 시작 위치는 구간마다 따로)로 정한다.

    전역 직선은 잘라 낸 곳까지 비율로 메우려다 틀릴 수 있지만 이 점수는 구간 안의 음악만 본다. own = 구간마다 비율 전체를 훑은
    global_search 결과. 반환 (비율, "global"|"shared", 점수로 구별되지 않는 비율의 범위). 전역 비율이 실패하지 않았고 그 범위의
    점수를 내면 전역 비율. 아니면 함께 고른 비율: 범위가 좁으면 잘게 다시 찾고, 넓으면(짧고 단조로운 음악) 어느 쪽으로도
    덜 틀리게 범위의 가운데를 쓴다.
    """
    w = np.array([t1 - t0 for t0, t1 in segs])
    w = w / w.sum()
    ratios = np.array([x[0] for x in own[0]["per_ratio"]])
    joint = w @ np.array([[x[1] for x in g["per_ratio"]] for g in own])
    near = ratios[joint >= joint.max() - RATIO_KEEP]
    span = (float(near[0]), float(near[-1]))

    def at_ratio(b):
        return [global_search(cr.unit, cr.times, co.unit, co.times, t0, t1, b, b) for t0, t1 in segs]

    if not global_failed and float(np.dot(w, [g["score"] for g in at_ratio(b_global)])) >= joint.max() - RATIO_KEEP:
        return b_global, "global", span
    longest = max(t1 - t0 for (t0, t1), k in zip(segs, short) if k)
    if 0.25 * (span[1] - span[0]) * longest > RATIO_EDGE_SEC:
        return 0.5 * (span[0] + span[1]), "shared", span
    b0 = float(ratios[int(np.argmax(joint))])
    mid = [0.5 * (t0 + t1) for t0, t1 in segs]
    parts = [(cr.unit[:, k], cr.times[k]) for k in ((cr.times >= t0) & (cr.times <= t1) for t0, t1 in segs)]
    at = [g["a"] + b0 * c for g, c in zip(at_ratio(b0), mid)]
    best = (-1.0, b0)
    for half, step in ((RATIO_STEP, 0.0005), (0.0005, 0.0001)):
        c0 = best[1]
        for b in np.arange(c0 - half, c0 + half + 1e-12, step):
            if lo - 1e-12 <= b <= hi + 1e-12:
                v = float(np.dot(w, [refine_linear(X, t, co.unit, co.times, o - b * c, float(b), OFFSET_STAGES, 0.3,
                                                   math.inf, tc=c)[0] for (X, t), c, o in zip(parts, mid, at)]))
                if v > best[0] + 1e-9:
                    best = (v, float(b))
    return best[1], "shared", span


def segment_level(score: float, notes: list[str]) -> str:
    """구간 신뢰도: 점수로 정한 뒤 의심할 까닭마다 한 단계 낮춘다. 점수가 모자라면 notes 맨 앞에 점수를 적는다."""
    level = "높음" if score >= 0.85 else ("보통" if score >= 0.7 else "낮음")
    if level == "낮음":
        notes.insert(0, f"warp_score {score:.2f}")
    for _ in notes:
        level = lower(level)
    return level


def near_line(X: np.ndarray, t: np.ndarray, co: Chroma, a: float, b: float) -> tuple[float, float]:
    """직선 a + b t 둘레(±JUMP_SAME_SEC)에서 이 렌더 프레임들이 가장 잘 맞는 시작 위치. 반환 (점수, a)."""
    n = round(JUMP_SAME_SEC / NEAR_STEP_SEC)
    got = [(warp_score(X, t, co.unit, co.times, a + d, b), a + d, abs(d)) for d in np.arange(-n, n + 1) * NEAR_STEP_SEC]
    s, a, _ = max(got, key=lambda g: g[0] - NEAR_PULL * g[2])
    return s, float(a)


def in_order(blocks: list[tuple[float, float, float]]) -> list[int]:
    """토막 (원곡 시작, 원곡 끝, 무게)들 가운데 원곡 순서가 렌더 순서와 같고 겹치지 않는, 무게의 합이 가장 큰 묶음의 순번들."""
    best: list[tuple[float, int]] = []
    for i, (o0, _, w) in enumerate(blocks):
        top, j = max(((best[j][0], j) for j in range(i) if o0 >= blocks[j][1] - JUMP_SAME_SEC), default=(0.0, -1))
        best.append((top + w, j))
    i, keep = max(range(len(blocks)), key=lambda i: best[i][0]), []
    while i >= 0:
        keep.insert(0, i)
        i = best[i][1]
    return keep


def settle_segments(cr: Chroma, co: Chroma, fits: list[dict], lo: float, hi: float, line, line_sure: bool) -> None:
    """따로 찾은 구간들을 서로에게 견줘, 혼자 점수로는 정하지 못한 자리를 가려낸다(fits 를 고친다).

    녹음된 곡은 되풀이가 많아 구간 하나의 점수로는 자리가 가려지지 않는 때가 잦다(맞는 자리와 다른 자리의 차가 0.01 안팎).
    그래서 렌더에서 이웃한 구간의 원곡 자리가 이어지는지(±JUMP_SAME_SEC), 원곡 순서가 렌더 순서와 같은지를 함께 본다.
    1) 앞뒤 이웃 사이에 꼭 그 길이만큼의 원곡이 비어 있는데 다른 데 놓인 구간: 빈자리의 점수가 JUMP_MIN_GAIN 안으로 비슷하면
       빈자리로 옮긴다(placed_by "neighbours"). 그보다 나쁘면 둔 채 낮추고, 차가 SURE_GAIN 안이면 낮음이다.
       이웃 한쪽만 보고는 옮기지 않는다: 정말 잘라 낸 편곡에서는 맞던 자리를 틀리게 한다. 옮긴 구간은 앞뒤보다 높게 믿지 않는다.
    2) 어느 이웃과도 이어지지 않고 스스로도 자리를 정하지 못한(_unsure) 구간: 낮음.
    3) 원곡 순서가 나머지와 어긋나는 쪽: 한 단계 낮춘다(대목을 옮긴 편곡이면 맞는 자리일 수 있다). 짧고 혼자면 낮음.
    line = (a, b, 렌더 처음, 렌더 끝) 또는 None(전역 직선을 믿을 수 없음): 구간들이 덮지 않는 렌더는 전역 직선에 있는 이웃이다.
    line_sure: 전역 직선의 자리가 하나로 정해졌는가. 그러면 직선 위에 있는 구간은 혼자가 아니다.
    """
    steps, x = [], line[2] if line else -math.inf  # (구간 순번, 렌더 처음, 렌더 끝). 순번 -1 = 전역 직선에 있는 렌더
    for k, f in enumerate(fits):
        if line and f["_t0"] - x > SEG_MIN_SEC:
            steps.append((-1, x, f["_t0"]))
        steps.append((k, f["_t0"], f["_t1"]))
        x = f["_t1"]
    if line and line[3] - x > SEG_MIN_SEC:
        steps.append((-1, x, line[3]))

    def ends(i):
        k, t0, t1 = steps[i]
        a, b = (fits[k]["_a"], fits[k]["_b"]) if k >= 0 else line[:2]
        return a + b * t0, a + b * t1, b

    def joined(i):  # i 의 자리가 i-1 의 자리에서 그대로 이어지는가(사이에 덮지 않은 짧은 렌더가 있으면 그만큼 뒤)
        _, y, b = ends(i - 1)
        return abs(ends(i)[0] - y - b * (steps[i][1] - steps[i - 1][2])) <= JUMP_SAME_SEC

    def doubt(f, level, why):
        f["confidence"] = LEVELS[min(LEVELS.index(level), LEVELS.index(f["confidence"]))]
        f["confidence_notes"].append(why)

    def chain():
        runs = [[0]]
        for i in range(1, len(steps)):
            if joined(i):
                runs[-1].append(i)
            else:
                runs.append([i])
        keep = in_order([(ends(q[0])[0], ends(q[-1])[1], steps[q[-1]][2] - steps[q[0]][1]) for q in runs])
        return runs, keep

    moved = []
    runs, keep = chain()
    for p, q in zip(keep, keep[1:]):
        i, j = runs[p][-1], runs[q][0]
        (_, y0, b), (y1, _, _) = ends(i), ends(j)
        t0, t1 = steps[i][2], steps[j][1]
        if j == i + 1 or abs(y1 - y0 - b * (t1 - t0)) > JUMP_SAME_SEC:
            continue
        for k, u0, u1 in steps[i + 1:j]:
            if k < 0:  # 구간들이 덮지 않은 렌더: 고칠 구간이 없다
                continue
            f, c = fits[k], 0.5 * (u0 + u1)
            b = f["_b"] if f["ratio_fixed"] else min(hi, max(lo, (y1 - y0) / (t1 - t0)))
            sel = (cr.times >= u0) & (cr.times <= u1)
            s, a = near_line(cr.unit[:, sel], cr.times[sel], co, y0 + (y1 - y0) * (c - t0) / (t1 - t0) - b * c, b)
            own, there = r(f["_a"] + f["_b"] * u0, 2), r(a + b * u0, 2)
            gap = f["_s"] - s
            if gap > JUMP_MIN_GAIN:
                f["neighbour_orig_from_sec"] = there
                doubt(f, "낮음" if gap <= SURE_GAIN or f["_unsure"] else lower(f["confidence"]),
                      f"앞뒤 구간이 비워 둔 자리(원곡 {there:.2f}초~, 점수 {s:.2f})가 아닌 곳에 놓임")
                continue
            notes = [f"혼자 찾은 자리(원곡 {own:.2f}초~, 점수 {f['_s']:.2f})가 앞뒤 구간과 이어지지 않아, 점수가 비슷하고 앞뒤가 비워 둔 "
                     f"자리로 옮김(점수 {s:.2f})"]
            f.update(_a=a, _b=b, _s=s, placed_by="neighbours", own_orig_from_sec=own, neighbour_orig_from_sec=there,
                     ratio_at_bound=at_bound(b, lo, hi), confidence=segment_level(s, notes), confidence_notes=notes)
            if not f["ratio_fixed"]:
                f["ratio_source"] = "neighbours"
            moved.append((f, [fits[steps[x][0]] for x in (i, j) if steps[x][0] >= 0]))
    runs, keep = chain()
    for n, run in enumerate(runs):
        for i in run:
            if steps[i][0] < 0:
                continue
            f = fits[steps[i][0]]
            y0, y1, _ = ends(i)
            on_line = line is not None and line_sure and max(
                abs(line[0] + line[1] * t - y) for t, y in zip(steps[i][1:], (y0, y1))) <= JUMP_SAME_SEC
            alone = len(run) == 1 and not on_line and f["placed_by"] == "own"
            if alone and f["_unsure"]:
                doubt(f, "낮음", "앞뒤 구간과 이어지지 않고 다른 자리도 점수가 비슷함")
            if n not in keep:
                doubt(f, "낮음" if alone and f["_t1"] - f["_t0"] < SEG_SURE_SEC else lower(f["confidence"]),
                      "원곡 순서가 다른 구간들과 어긋남(대목을 옮긴 편곡이 아니면 잘못 놓인 자리)")
    for f, by in moved:
        low = min([f, *by], key=lambda x: LEVELS.index(x["confidence"]))
        if low is not f and low["confidence"] != f["confidence"]:
            doubt(f, low["confidence"], "기댄 이웃 구간의 신뢰도에 맞춰 낮춤")


def fit_segments(cr: Chroma, co: Chroma, segs: list[tuple[float, float]], lo: float, hi: float, b_global: float,
                 global_failed: bool, line=None, line_sure: bool = True) -> list[dict]:
    """구간마다 그 렌더 구간만으로 원곡 전체(search_sec 구간)에서 직선(a, b)을 찾는다.

    SEG_RATIO_MIN_SEC 이상이면 비율도 스스로 찾는다(ratio_source "own"). 짧은 구간은 전역 비율("global")을 쓰되, 전역 비율이
    범위 끝에 걸렸거나(global_failed) 구간들의 음악과 맞지 않으면 구간들이 함께 고른 비율("shared")을 쓴다. 신뢰도는 점수로
    정한 뒤 의심할 까닭(confidence_notes)마다 한 단계 낮춘다. 끝으로 구간들을 서로와 전역 직선에 견준다(settle_segments).
    """
    own = [global_search(cr.unit, cr.times, co.unit, co.times, t0, t1, lo, hi) for t0, t1 in segs]
    short = [(t1 - t0) * b_global < SEG_RATIO_MIN_SEC for t0, t1 in segs]
    if any(short):
        b_short, source, span = shared_ratio(cr, co, segs, short, own, lo, hi, b_global, global_failed)
    out = []
    for (t0, t1), g, fixed in zip(segs, own, short):
        sel = (cr.times >= t0) & (cr.times <= t1)
        notes = []
        blo, bhi = lo, hi
        if fixed:
            blo = bhi = b_short
            b_own, s_own = g["b"], g["score"]
            g = global_search(cr.unit, cr.times, co.unit, co.times, t0, t1, b_short, b_short)
            if s_own - g["score"] > RATIO_DOUBT:
                notes.append(f"이 구간만 보면 템포 비율 {b_own:.3f}이 더 잘 맞음({g['score']:.2f} → {s_own:.2f})")
            if max(abs(x - b_short) for x in span) * 0.5 * (t1 - t0) > RATIO_EDGE_SEC:
                notes.append(f"구간이 짧아 템포 비율을 확인하지 못함({span[0]:.3f}~{span[1]:.3f}이 거의 같은 점수)")
        s, a, b = refine_linear(cr.unit[:, sel], cr.times[sel], co.unit, co.times, g["a"], g["b"], RANGE_REFINE, blo, bhi,
                                tc=0.5 * (t0 + t1))
        bound = at_bound(b, lo, hi)
        if bound:
            notes.append(f"템포 비율 {b:.4f}가 tempo_ratio_range의 끝에 걸림")
        amb = g["second_peak"] is not None and g["score"] > 0 and g["second_peak"] >= 0.97 * g["score"]
        if amb:
            notes.append("다른 위치 점수가 거의 같음")
        out.append({"ratio_fixed": fixed, "ratio_source": source if fixed else "own", "ratio_at_bound": bound,
                    "second_peak_score": r(g["second_peak"], 4), "ambiguous": bool(amb), "placed_by": "own",
                    "confidence": segment_level(s, notes), "confidence_notes": notes,
                    "_a": a, "_b": b, "_s": s, "_t0": t0, "_t1": t1,
                    "_unsure": bound or bool(amb) or (t1 - t0 < SEG_SURE_SEC and g["second_peak"] is not None
                                                      and g["second_peak"] >= REPEAT_RATIO * g["score"])})
    settle_segments(cr, co, out, lo, hi, line, line_sure)
    return [{"render_from_sec": r(f["_t0"], 3), "render_to_sec": r(f["_t1"], 3), "offset_sec": r(f["_a"], 4),
             "tempo_ratio": r(f["_b"], 5), "orig_from_sec": r(f["_a"] + f["_b"] * f["_t0"], 3),
             "orig_to_sec": r(f["_a"] + f["_b"] * f["_t1"], 3), "warp_score": r(f["_s"], 4), **f} for f in out]


def local_offsets(cr: Chroma, co: Chroma, ms: list[dict], a: float, b: float) -> tuple[list[dict], list[dict]]:
    """건너뜀 찾기: LOCAL_WINDOW_MEASURES마디 창을 LOCAL_STEP_MEASURES마디씩 옮기며 전역 비율 b 그대로 원곡에서 가장 잘
    맞는 위치를 찾는다. 창의 최적 위치가 전역 직선에서 JUMP_MIN_SEC 넘게 떨어지고 점수가 직선 위보다 JUMP_MIN_GAIN 넘게 높으면
    후보로 보고, 이웃한 후보 창(떨어진 정도가 JUMP_SAME_SEC 안)을 묶어 구간 후보로 돌려준다. 반환 (창 목록, 구간 후보)."""
    n = len(ms)
    rows: list[dict] = []
    if n < 2 * LOCAL_WINDOW_MEASURES:
        return rows, []
    starts = list(range(0, n - LOCAL_WINDOW_MEASURES + 1, LOCAL_STEP_MEASURES))
    if starts[-1] != n - LOCAL_WINDOW_MEASURES:
        starts.append(n - LOCAL_WINDOW_MEASURES)
    for i in starts:
        t0, t1 = ms[i]["start_sec"], ms[i + LOCAL_WINDOW_MEASURES - 1]["end_sec"]
        g = global_search(cr.unit, cr.times, co.unit, co.times, t0, t1, b, b)
        sel = (cr.times >= t0) & (cr.times <= t1)
        on_line = warp_score(cr.unit[:, sel], cr.times[sel], co.unit, co.times, a, b)
        best = warp_score(cr.unit[:, sel], cr.times[sel], co.unit, co.times, g["a"], b)
        shift = g["a"] - a
        # 2차: 전역 직선 위치와 찾은 위치가 둘 다 원곡 구간(search_sec 안, 오디오 안)에 통째로 들어갈 때만 비교한다.
        # 반쯤 밖에 걸리면 직선 위 점수가 0에 가까워져 아무 곳이나 '더 잘 맞는' 거짓 후보가 된다.
        lo_o, hi_o = float(co.times[0]), float(co.times[-1])
        line_in = a + b * t0 >= lo_o - IN_TOL and a + b * t1 <= hi_o + IN_TOL
        best_in = g["a"] + b * t0 >= lo_o - IN_TOL and g["a"] + b * t1 <= hi_o + IN_TOL
        flag = line_in and best_in and abs(shift) > JUMP_MIN_SEC and best - on_line > JUMP_MIN_GAIN
        rows.append({"measures": [ms[i]["measure"], ms[i + LOCAL_WINDOW_MEASURES - 1]["measure"]],
                     "render_from_sec": r(t0, 3), "render_to_sec": r(t1, 3), "shift_sec": r(shift, 3),
                     "score_on_line": r(on_line, 4), "score_best": r(best, 4), "jump": bool(flag),
                     "inside_window": bool(line_in and best_in)})
    cands: list[dict] = []
    for w in rows:
        if not w["jump"]:
            continue
        c = cands[-1] if cands else None
        if (c is not None and w["render_from_sec"] <= c["render_to_sec"] + 1e-6
                and abs(w["shift_sec"] - c["shift_sec"]) <= JUMP_SAME_SEC):
            c["render_to_sec"] = w["render_to_sec"]
            c["measures"][1] = w["measures"][1]
            c["windows"] += 1
            c["score_best"] = max(c["score_best"], w["score_best"])
        else:
            cands.append({"measures": list(w["measures"]), "render_from_sec": w["render_from_sec"],
                          "render_to_sec": w["render_to_sec"], "shift_sec": w["shift_sec"],
                          "orig_from_sec": r(a + b * w["render_from_sec"] + w["shift_sec"], 3),
                          "score_on_line": w["score_on_line"], "score_best": w["score_best"], "windows": 1})
    return rows, cands


def render_tempo_bpm(meta: dict) -> float | None:
    """Constant render tempo (BPM) from the meta tempo_map, None when the map has several different tempos."""
    tm = meta.get("tempo_map") or []
    bpms = {round(float(x.get("bpm")), 6) for x in tm if isinstance(x, dict) and isinstance(x.get("bpm"), (int, float))}
    return float(next(iter(bpms))) if len(bpms) == 1 else None


def parse_fixed(meta: dict, offset_sec=None, first_downbeat_sec=None, measure_offset=None, tempo_ratio=None,
                orig_bpm=None) -> dict | None:
    """What the caller fixes in the line orig = a + b * render (None when nothing is fixed).

    Returns {"anchor": (render_sec, orig_sec) | None, "b": float | None, "given": {...}}. offset_sec fixes the anchor
    (0, offset_sec); first_downbeat_sec fixes (start of render measure measure_offset, first_downbeat_sec), the same
    convention as the stem tools (first_downbeat_sec = start of tool measure measure_offset); measure_offset defaults to
    the first measure of the meta. tempo_ratio fixes b; orig_bpm fixes b = render bpm / orig_bpm (constant render tempo)."""
    given = {k: v for k, v in (("offset_sec", offset_sec), ("first_downbeat_sec", first_downbeat_sec),
                               ("measure_offset", measure_offset), ("tempo_ratio", tempo_ratio),
                               ("orig_bpm", orig_bpm)) if v is not None}
    if not given:
        return None
    if offset_sec is not None and first_downbeat_sec is not None:
        raise EarError("BAD_ARGUMENT", "'offset_sec'와 'first_downbeat_sec'는 함께 줄 수 없습니다(둘 다 시작 위치).", given)
    if tempo_ratio is not None and orig_bpm is not None:
        raise EarError("BAD_ARGUMENT", "'tempo_ratio'와 'orig_bpm'은 함께 줄 수 없습니다(둘 다 템포 비율).", given)
    if measure_offset is not None and first_downbeat_sec is None:
        raise EarError("BAD_ARGUMENT", "'measure_offset'은 'first_downbeat_sec'와 함께만 씁니다.", given)
    anchor = None
    if offset_sec is not None:
        anchor = (0.0, float(offset_sec))
    elif first_downbeat_sec is not None:
        ms = meta["measures"]
        mo = ms[0]["measure"] if measure_offset is None else measure_offset
        hit = [m for m in ms if m["measure"] == mo]
        if not hit:
            raise EarError("BAD_ARGUMENT", f"렌더 메타에 {mo}마디가 없습니다(measure_offset).",
                           {"measure_offset": mo, "available": [ms[0]["measure"], ms[-1]["measure"]]})
        anchor = (float(hit[0]["start_sec"]), float(first_downbeat_sec))
        given["measure_offset_used"] = mo
    b = None
    if tempo_ratio is not None:
        b = float(tempo_ratio)
    elif orig_bpm is not None:
        rb = render_tempo_bpm(meta)
        if rb is None:
            raise EarError("BAD_ARGUMENT", "'orig_bpm'은 렌더 템포가 하나일 때만 씁니다(tempo_ratio를 직접 주세요).",
                           {"tempo_map": meta.get("tempo_map")})
        b = rb / float(orig_bpm)
        given["render_bpm"] = rb
    if b is not None and not (0.5 <= b <= 2.0):
        raise EarError("BAD_ARGUMENT", "고정한 템포 비율이 0.5~2 밖입니다.", {"tempo_ratio": b, **given})
    return {"anchor": anchor, "b": b, "given": given}


def fixed_line(cr: Chroma, co: Chroma, span0: float, span1: float, fixed: dict, rng) -> tuple[float, float, str]:
    """Line (a, b) honouring the fixed parts; the free part is searched like the ratio-limited path."""
    fsel = (cr.times >= span0) & (cr.times <= span1)
    if fsel.sum() < 4:
        fsel = np.ones_like(cr.times, dtype=bool)
    X, tx = cr.unit[:, fsel], cr.times[fsel]
    anchor, b = fixed["anchor"], fixed["b"]
    if anchor is not None and b is not None:
        return anchor[1] - b * anchor[0], b, "fixed", None
    if b is not None:  # offset only: global search at one ratio, then refine the offset
        g = global_search(cr.unit, cr.times, co.unit, co.times, span0, span1, b, b)
        _, a, _ = refine_linear(X, tx, co.unit, co.times, g["a"], b, OFFSET_REFINE, 0.3, math.inf, tc=0.5 * (span0 + span1))
        return a, b, "fixed_ratio+offset_search", g
    lo, hi = rng if rng is not None else DEFAULT_RATIO_RANGE
    ar, ao = anchor
    best = (-1.0, 1.0)
    for step, half in ((RATIO_STEP, None), (0.0005, RATIO_STEP), (0.00005, 0.0005)):
        c = best[1]
        grid = np.arange(lo, hi + 1e-9, step) if half is None else np.arange(c - half, c + half + 1e-12, step)
        for bb in grid:
            if bb < lo - 1e-12 or bb > hi + 1e-12:
                continue
            s = warp_score(X, tx, co.unit, co.times, ao - bb * ar, float(bb))
            if s > best[0] + 1e-9:
                best = (s, float(bb))
    return ao - best[1] * ar, best[1], "fixed_offset+ratio_search", None


def run_align(render_wav: Path, meta: dict, original: Path, search_sec, mapping: str,
              tempo_ratio_range=DEFAULT_RATIO_RANGE, auto_median_beats: float = AUTO_MEDIAN_BEATS,
              auto_max_beats: float = AUTO_MAX_BEATS, segments=None, fixed: dict | None = None,
              keep_lead_in: bool = False, _lead: dict | None = None) -> dict:
    """tempo_ratio_range=(lo, hi): 비율을 그 범위로 제한(전역 탐색 + 띠 DTW). None: 예전 자유 DTW.

    mapping: 'auto'(경로 편차로 직선/경로 자동 선택), 'path', 'linear'.
    segments: [{"render_from_sec", "render_to_sec"}, …]면 구간마다 원곡 전체에서 따로 직선을 찾아(segments[]) 그 구간의
    마디·박·경로를 그 직선으로 옮긴다(mapping_used "segments", 구간 밖은 전역 결과). 비율 범위 제한일 때만.
    fixed: parse_fixed() 결과. 시작 위치·템포 비율 중 준 것은 그대로 쓰고 나머지만 찾는다. 둘 다 주면 탐색 없이 그 직선이고
    mapping 'auto'는 직선(linear)으로 정한다('path'를 주면 그 직선 ±1초 띠 DTW 경로). 언제나 띠 DTW 방식(자유 DTW 아님).
    keep_lead_in: 앞머리의 시그니처도 곡의 마디로 둔다(메타의 표시도, 소리도 보지 않음). 끝마디 처리는 그대로다.
    경로는 음악이 있는 곳만 따라간다(music_span). 시그니처를 빼면 경로를 그것 없이 다시 구하고, 음악의 첫
    마디들이 그 마디들만 듣고 새로 찾은 직선(music_line)에 더 가까울 때만 그 결과를 쓴다(through_the_lead_in).
    _lead: 뺀 시그니처(lead_in_block, 스스로 다시 부를 때만).
    """
    t_start = time.perf_counter()
    if mapping not in MAPPINGS:
        raise EarError("BAD_ARGUMENT", "'mapping'은 'auto', 'path', 'linear' 중 하나입니다.", {"mapping": mapping})
    rng = parse_ratio_range(None if tempo_ratio_range is None else list(tempo_ratio_range))
    oinfo = io.probe(original)
    rinfo = io.probe(render_wav)
    if rinfo["duration_sec"] < MIN_SEC or oinfo["duration_sec"] < MIN_SEC:
        raise EarError("ALIGN_FAILED", f"오디오가 너무 짧아 정렬할 수 없습니다({MIN_SEC}초 미만).",
                       {"render_sec": r(rinfo["duration_sec"]), "orig_sec": r(oinfo["duration_sec"])})
    s0, s1 = parse_search(search_sec, oinfo["duration_sec"])
    ms = meta["measures"]
    segs = parse_segments(segments, rinfo["duration_sec"],
                          np.unique([x for m in ms for x in (m["start_sec"], *m["beats"], m["end_sec"])]))
    if segs is not None and fixed is not None:
        raise EarError("BAD_ARGUMENT", "'segments'와 고정 인자(offset_sec·first_downbeat_sec·tempo_ratio·orig_bpm)는 함께 "
                       "쓸 수 없습니다.", {"fixed": fixed["given"]})
    if segs is not None and rng is None:
        raise EarError("BAD_ARGUMENT", "'segments'는 tempo_ratio_range가 있을 때(비율 범위 제한)만 씁니다.",
                       {"tempo_ratio_range": None})
    cr: Chroma = for_file(render_wav)
    co: Chroma = for_file(original, offset=s0, duration=s1 - s0)
    t_feat = time.perf_counter() - t_start
    if cr.n < 8 or co.n < 8:
        raise EarError("ALIGN_FAILED", "오디오가 너무 짧아 정렬할 수 없습니다.", {"render_frames": cr.n, "orig_frames": co.n})

    span0, span1 = ms[0]["start_sec"], ms[-1]["end_sec"]
    gsearch = None
    warnings_: list[str] = []
    ratio_at_bound = False
    repeat_ambiguous = False
    alternatives = []
    banded = fixed is not None or rng is not None
    # with the start given, bars before the recording or after its end are meant to be there: nothing measures them
    recorded = (0.0, oinfo["duration_sec"]) if fixed is not None and fixed["anchor"] is not None else None
    if not banded:
        # ---- 자유 DTW(tempo_ratio_range: null)
        # 1차: 프레임이 많으면 묶는다
        music, heard = path_frames(cr, meta, mapping, len(_lead["measures"]) if _lead else 0)
        k = max(1, math.ceil(max(cr.n, co.n) / MAX_FRAMES))
        Xr, tr = group(cr.unit[:, heard], k), group_times(cr.times[heard], k)
        Yo, to = group(co.unit, k), group_times(co.times, k)
        try:
            wp, cost, subseq = dtw(Xr, Yo)
        except Exception as e:
            raise EarError("ALIGN_FAILED", "DTW 계산에 실패했습니다.", {"reason": repr(e)})
        stages = [{"k": k, "render_frames": int(Xr.shape[1]), "orig_frames": int(Yo.shape[1]), "subseq": subseq}]
        base = baseline_cost(Xr, Yo)

        # 2차: 찾은 구간만 더 촘촘하게
        if k > 1:
            o_lo = to[wp[0, 1]] - REFINE_MARGIN_SEC
            o_hi = to[wp[-1, 1]] + REFINE_MARGIN_SEC
            sel = np.nonzero((co.times >= o_lo) & (co.times <= o_hi))[0]
            k2 = max(1, math.ceil(max(cr.n, sel.size) / MAX_FRAMES))
            if k2 < k and sel.size >= 8:
                Xr2, tr2 = group(cr.unit[:, heard], k2), group_times(cr.times[heard], k2)
                Yo2, to2 = group(co.unit[:, sel], k2), group_times(co.times[sel], k2)
                try:
                    wp2, cost2, subseq2 = dtw(Xr2, Yo2)
                    Xr, tr, Yo, to, wp, cost, k = Xr2, tr2, Yo2, to2, wp2, cost2, k2
                    stages.append({"k": k2, "render_frames": int(Xr.shape[1]), "orig_frames": int(Yo.shape[1]),
                                   "subseq": subseq2, "orig_window_sec": [r(o_lo), r(o_hi)]})
                except Exception as e:  # 정밀화 실패는 1차 결과로 계속
                    log.warning("refine dtw failed: %r", e)

        pr = tr[wp[:, 0]]
        po = to[wp[:, 1]]
        ux, uy = dedupe(pr, po)
        inside = (ux >= span0 - 1e-6) & (ux <= span1 + 1e-6)
        if inside.sum() < 4:
            inside = np.ones_like(ux, dtype=bool)
        if inside.sum() < 2:
            raise EarError("ALIGN_FAILED", "정렬 경로가 너무 짧습니다.", {"path_points": int(ux.size)})
        b_fit, a_fit = np.polyfit(ux[inside], uy[inside], 1)
        if not (0.5 <= b_fit <= 2.0) or not np.isfinite(a_fit):
            raise EarError("ALIGN_FAILED", "정렬 결과의 템포 비율이 0.5~2 밖입니다(다른 곡이거나 구간이 맞지 않음).",
                           {"tempo_ratio": r(b_fit, 4), "offset_sec": r(a_fit)})
        # 직선 변형 유사도로 다듬기(마디 표 범위의 렌더 프레임만)
        rsel = (tr >= span0) & (tr <= span1)
        if rsel.sum() < 4:
            rsel = np.ones_like(tr, dtype=bool)
        s_fit = warp_score(Xr[:, rsel], tr[rsel], Yo, to, float(a_fit), float(b_fit))
        s_ref, a_ref, b_ref = refine_linear(Xr[:, rsel], tr[rsel], Yo, to, float(a_fit), float(b_fit))
        if s_ref > s_fit and 0.5 <= b_ref <= 2.0:
            a, b, method = a_ref, b_ref, "path_fit+warp_refine"
        else:
            a, b, method = float(a_fit), float(b_fit), "path_fit"
    else:
        # ---- 비율 범위 제한: 전역 직선 탐색(비율 격자 x 모든 오프셋) -> 다듬기 -> 직선 주위 띠 DTW
        b_lo, b_hi = rng if rng is not None else DEFAULT_RATIO_RANGE
        fsel = (cr.times >= span0) & (cr.times <= span1)
        if fsel.sum() < 4:
            fsel = np.ones_like(cr.times, dtype=bool)
        if fixed is not None:
            a, b, method, gfix = fixed_line(cr, co, span0, span1, fixed, (b_lo, b_hi))
            if recorded is not None and (k := fsel & on_record(a, b, cr.times, recorded)).sum() >= 8:
                fsel = k
            s_ref = warp_score(cr.unit[:, fsel], cr.times[fsel], co.unit, co.times, a, b)
            g = gfix if gfix is not None else {"second_peak": None, "score": s_ref, "alternatives": []}
        else:
            g = global_search(cr.unit, cr.times, co.unit, co.times, span0, span1, b_lo, b_hi)
            s_ref, a, b = refine_linear(cr.unit[:, fsel], cr.times[fsel], co.unit, co.times, g["a"], g["b"],
                                        RANGE_REFINE, b_lo, b_hi, tc=0.5 * (span0 + span1))
            method = "global_search+warp_refine"
            gsearch = {"tempo_ratio_range": [b_lo, b_hi], "ratio_step": RATIO_STEP, "ratios_tried": g["ratios_tried"],
                       "offset_sec": r(g["a"], 4), "tempo_ratio": r(g["b"], 4), "score": r(g["score"], 4),
                       "second_peak_score": r(g["second_peak"], 4), "score_by_ratio": g["score_by_ratio"],
                       "window_shorter_than_render": g["window_shorter"],
                       "measures_outside_window_sec": r(max(0.0, s0 - (a + b * span0)) + max(0.0, (a + b * span1) - s1),
                                                        3),
                       "score_normalization": ("코사인 합 ÷ 렌더 프레임 수(원곡 구간이 렌더보다 길 때). 짧으면 겹친 프레임 평균"
                                               f"(겹침이 원곡 구간의 {MIN_OVERLAP:g} 미만인 위치는 뺌)")}
        music, heard = path_frames(cr, meta, mapping, len(_lead["measures"]) if _lead else 0)
        if recorded is not None and not (on := on_record(a, b, cr.times, recorded)).all():
            at = np.arange(cr.n)[heard]
            heard = at[on[at]] if on[at].sum() >= 8 else heard
        k = max(1, math.ceil(max(cr.n, co.n) / MAX_FRAMES))
        Xr, tr = group(cr.unit[:, heard], k), group_times(cr.times[heard], k)
        Yo, to = group(co.unit, k), group_times(co.times, k)
        try:
            wp, cost, binfo = banded_dtw(Xr, tr, Yo, to, a, b)
        except EarError:
            raise
        except Exception as e:
            raise EarError("ALIGN_FAILED", "띠 DTW 계산에 실패했습니다.", {"reason": repr(e)})
        stages = [{"k": k, "mode": "fixed" if fixed is not None else "tempo_ratio_range", "subseq": True, **binfo}]
        base = baseline_cost(Xr, Yo)
        pr = tr[wp[:, 0]]
        po = to[wp[:, 1]]
        ux, uy = dedupe(pr, po)
        inside = (ux >= span0 - 1e-6) & (ux <= span1 + 1e-6)
        if inside.sum() < 4:
            inside = np.ones_like(ux, dtype=bool)
        if inside.sum() < 2:
            raise EarError("ALIGN_FAILED", "정렬 경로가 너무 짧습니다.", {"path_points": int(ux.size)})
        b_fit, a_fit = np.polyfit(ux[inside], uy[inside], 1)  # 참고값(직선은 전역 탐색 결과를 쓴다)
        s_fit = warp_score(cr.unit[:, fsel], cr.times[fsel], co.unit, co.times, float(a_fit), float(b_fit))
        if (fixed is None or fixed["b"] is None) and at_bound(b, b_lo, b_hi):
            ratio_at_bound = True
            side = "아래" if b - b_lo < EDGE_TOL else "위"
            bound = b_lo if b - b_lo < EDGE_TOL else b_hi
            warnings_.append(f"템포 비율 {b:.4f}가 tempo_ratio_range [{b_lo}, {b_hi}]의 끝에 걸렸다({side} 끝 {bound}, "
                             "ratio_at_bound). 실제 비율이 범위 밖일 수 있으니 범위를 넓혀(또는 null로) 다시 확인한다")
        alternatives = [{"offset_sec": r(x["offset_sec"], 4), "score": r(x["score"], 4),
                         "score_ratio": r(x["score"] / g["score"], 3) if g["score"] > 0 else None,
                         "shift_sec": r(x["offset_sec"] - a, 3)}
                        for x in g.get("alternatives") or []]
        repeat_ambiguous = any(x["score_ratio"] is not None and x["score_ratio"] >= REPEAT_RATIO for x in alternatives)
        repeat_score = g["score"]
    declared, head_note = declared_lead_in(meta), _lead
    if _lead is None and declared:
        first = [m["measure"] for m in ms[:declared]]
        if keep_lead_in:
            head_note = lead_in_placed(first, "keep_lead_in: true라")
            head_note["text"] += f". {ONLY_THE_SIGNATURE}"
        else:
            head_note = lead_in_block(ms, declared) if declared < len(ms) else lead_in_placed(first, "렌더에 다른 마디가 없어")
    elif _lead is None and declared is None and not keep_lead_in and mapping != "linear" and (n := lead_in_bars(meta)):
        head_note = lead_in(cr, co, meta, n, (a, b), (ux, uy), render_wav)
    n_lead = len(head_note["measures"]) if head_note and head_note["set_aside"] else 0
    place_at = len(warnings_)  # 위치에 관한 경고는 마디 표가 나온 뒤 여기에 넣는다
    t_dtw = time.perf_counter() - t_start - t_feat

    # 경로가 직선에서 벗어난 정도(편차)를 1초 이동 중앙값으로 다듬는다. 경로 양 끝은 CQT 가장자리 효과로
    # 몇 프레임이 한 점에 몰리기 쉬워(실측 약 0.1초) 그대로 쓰면 첫·끝 마디 경계가 틀어진다.
    from scipy.ndimage import median_filter

    dev = uy - (a + b * ux)
    dt_path = float(np.median(np.diff(ux))) if ux.size > 1 else 1.0
    win = int(round(SMOOTH_SEC / max(dt_path, 1e-6))) | 1
    dev_s = median_filter(dev, size=min(win, max(1, (ux.size // 2) * 2 - 1)), mode="mirror") if ux.size > 2 else dev
    # 서로 다른 줄이 되지 않게 단조 증가 유지
    uy_s = np.maximum.accumulate(a + b * ux + dev_s)

    def pace(near):
        """음악이 없는 쪽으로 지도를 잇는 빠르기: 그 끝에 가까운 경로의 기울기. 경로가 짧으면 전역 비율."""
        x, y = ux[near], uy_s[near]
        if x[-1] - x[0] < LOCAL_SLOPE_SEC / 2:
            return b
        return min(1.2 * b, max(b / 1.2, float(np.polyfit(x, y, 1)[0])))

    b_before = b if music is None or music[0] == -math.inf else pace(ux <= ux[0] + LOCAL_SLOPE_SEC)
    b_after = b if music is None or music[1] == math.inf else pace(ux >= ux[-1] - LOCAL_SLOPE_SEC)

    def path_map(t):
        t = np.asarray(t, dtype=float)
        v = np.interp(t, ux, uy_s)
        lo, hi = t < ux[0], t > ux[-1]
        v = np.where(lo, uy_s[0] + (t - ux[0]) * b_before, v)
        v = np.where(hi, uy_s[-1] + (t - ux[-1]) * b_after, v)
        return v

    # 경로가 직선에서 얼마나 벗어나는지(모든 mapping 에서 기록), auto 면 이것으로 고른다
    decision = path_deviation_decision(meta, path_map, a, b, ux, auto_median_beats, auto_max_beats, recorded)
    fully_fixed = fixed is not None and fixed["anchor"] is not None and fixed["b"] is not None
    mapping_used = decision["mapping_used"] if mapping == "auto" else mapping
    if fully_fixed and mapping == "auto":
        mapping_used = "linear"
    base_used = mapping_used  # segments 를 쓸 때 구간 밖에 쓰는 방식

    # 건너뜀 찾기(비율 범위 제한일 때, 마디 8개 이상)와 구간별 정렬
    local_rows, jump_cands = ([], [])
    if rng is not None:
        local_rows, jump_cands = local_offsets(cr, co, ms if recorded is None else [
            m for m in ms if a + b * m["end_sec"] > recorded[0] + 0.001 and a + b * m["start_sec"] < recorded[1] - 0.001], a, b)
        for c in jump_cands[:3]:
            warnings_.append(f"렌더 {c['measures'][0]}~{c['measures'][1]}마디({sec_text(c['render_from_sec'])}~{sec_text(c['render_to_sec'])}초)는 "
                             f"전역 직선보다 원곡 {c['shift_sec']:+.1f}초 떨어진 곳(원곡 {c['orig_from_sec']:.1f}초~)과 더 잘 맞는다"
                             f"(점수 {c['score_on_line']:.2f} → {c['score_best']:.2f}). 구간을 잘라냈거나 옮긴 편곡일 수 있으니 "
                             "segments로 구간별 정렬을 확인한다")
        if len(jump_cands) > 3:
            warnings_.append(f"그 밖에 건너뜀 후보 구간 {len(jump_cands) - 3}개(segment_candidates)")
    seg_out = None
    if segs is not None:
        seg_out = fit_segments(cr, co, segs, rng[0], rng[1], b, ratio_at_bound,
                               None if ratio_at_bound else (a, b, span0, span1), not repeat_ambiguous)
        for k, sg in enumerate(seg_out):
            if sg["confidence_notes"]:
                warnings_.append(f"segments[{k}]({sec_text(sg['render_from_sec'])}~{sec_text(sg['render_to_sec'])}초)의 정렬을 믿기 "
                                 f"어렵다({', '.join(sg['confidence_notes'])}). 구간을 넓히거나 search_sec으로 원곡 쪽을 좁힌다")
        mapping_used = "segments"
    bounds = [(sg["_t0"], sg["_t1"]) for sg in seg_out or []]
    spans: list[tuple] = []

    def to_orig(t, side=1.0):
        t = np.asarray(t, dtype=float)
        v = (a + b * t) if base_used == "linear" else apply_spans(t, path_map(t), spans)
        p = piece_of(t, side, bounds)
        for k, sg in enumerate(seg_out or []):
            v = np.where(p == k, sg["_a"] + sg["_b"] * t, v)
        return v

    where, row_t, row_side = table_rows(ms, "start_sec", "beats", "end_sec")
    row_piece = piece_of(row_t, row_side, bounds)
    row_raw = to_orig(row_t, row_side)
    spans = collapsed_spans(row_t, row_raw, row_piece, a, b)
    row_v = to_orig(row_t, row_side)
    repairs = repair_report(ms, where, row_t, row_raw, row_v)

    mean_cost = float(cost.mean())
    ratio = mean_cost / base if base > 1e-9 else 1.0
    if mean_cost < 0.15 and ratio < 0.5:
        level, text = "높음", "경로 비용이 낮고 아무렇게나 맞춘 것보다 훨씬 작다"
    elif mean_cost < 0.3 and ratio < 0.75:
        level, text = "보통", "경로 비용이 중간이다. 마디 몇 개는 들어서 확인하는 것이 좋다"
    else:
        level, text = "낮음", "경로 비용이 높다. 다른 구간이거나 편곡이 원곡과 많이 달라 정렬을 믿기 어렵다"
    if rng is not None and ratio_at_bound and level != "낮음":
        level = lower(level)  # 범위 끝에 걸리면 한 단계 낮춘다
        text += " (템포 비율이 범위 끝에 걸려 한 단계 낮춤)"
    if repeat_ambiguous and level != "낮음":
        level = lower(level)
        text += " (다른 위치가 거의 같은 점수라 한 단계 낮춤)"
    if seg_out:
        k = min(range(len(seg_out)), key=lambda k: LEVELS.index(seg_out[k]["confidence"]))
        if LEVELS.index(seg_out[k]["confidence"]) < LEVELS.index(level):
            level = seg_out[k]["confidence"]
            text += f" (segments[{k}]의 신뢰도에 맞춰 낮춤)"
    if repairs["share"] > REPAIR_SHARE and level != "낮음":
        level = lower(level)
        text += f" (경로가 박의 {repairs['share']:.0%}를 한곳에 몰아 놓아 한 단계 낮춤)"

    # auto 가 고른 경로를 믿을 수 없으면(신뢰도 낮음) 직선으로 바꾼다. 신뢰도는 그대로 낮음이다: 직선이 맞다는 증거는 없다
    pdb = decision["path_deviation_beats"]
    refused = None
    if mapping == "auto" and base_used == "path" and level == "낮음" and (row_piece < 0).any():
        refused = {"confidence": level, "repaired_beats": repairs["count"], "repaired_share": repairs["share"],
                   "path_reason": decision["mapping_reason"]}
        base_used, spans = "linear", []
        mapping_used = mapping_used if seg_out else "linear"
        row_v = to_orig(row_t, row_side)
        repairs = repair_report(ms, where, row_t, row_v, row_v)
        warnings_.append(f"정렬 신뢰도가 낮음이라 auto가 경로 대신 전역 직선을 썼다. 원곡의 템포가 실제로 바뀌는 곡이면 마디 시각이 "
                         f"{decision['path_deviation_sec']['max']:.1f}초까지 어긋날 수 있으니 mapping='path'로도 정렬해 견줘 본다")
    decision["mapping_used"], decision["path_refused"] = mapping_used, refused
    kind = "직선" if base_used == "linear" else "경로"
    why = f"경로로는 정렬 신뢰도가 낮음이라 직선(처음 판정: {decision['mapping_reason']})" if refused else decision["mapping_reason"]
    if seg_out:
        outside = f"구간 밖은 전역 {kind}" + ("(경로로는 정렬 신뢰도가 낮음이라)" if refused else "")
        decision["mapping_reason"] = f"segments {len(seg_out)}개 지정: 구간마다 따로 찾은 직선, {outside}"
        decision["text"] = f"구간별 정렬({len(seg_out)}구간, {outside})"
    elif fully_fixed and mapping == "auto":
        decision["mapping_reason"] = "시작 위치와 템포 비율을 모두 고정(직선을 그대로 씀)"
        decision["text"] = (f"고정 직선(시작·비율 지정). 참고: 경로 편차 중앙 {pdb['median']:.2f}박, 최대 {pdb['max']:.2f}박")
    elif mapping == "auto":
        decision["mapping_reason"] = why
        decision["text"] = (f"{kind} 정렬 선택(경로 편차 중앙 {pdb['median']:.2f}박, 최대 {pdb['max']:.2f}박; "
                            f"기준 {auto_median_beats:g}/{auto_max_beats:g}박)")
        if refused or (pdb["median"] <= auto_median_beats and pdb["max"] > auto_max_beats):
            decision["text"] += " — " + why
    else:
        decision["mapping_reason"] = f"mapping='{mapping}' 지정"
        decision["text"] = (f"{kind} 정렬(mapping='{mapping}' 지정). 경로 편차 중앙 {pdb['median']:.2f}박, "
                            f"최대 {pdb['max']:.2f}박")
    if repairs["count"]:
        warnings_.append(f"경로가 박을 한곳에 몰아 놓아 박 {repairs['count']}개의 원곡 시각을 앞뒤 박 사이로 고르게 나눴다"
                         f"({bars_text(x['measure'] for x in repairs['beats'])}마디, beat_repairs). 그 마디의 원곡 시각은 어림값이다. "
                         "템포가 일정한 곡이면 mapping='linear'로도 정렬해 견줘 본다")
    # 위치에 관한 말은 직선의 절편이 아니라 내보내는 마디 표로 한다(경로·구간을 쓰면 둘이 1초 가까이 다를 수 있다)
    place: list[str] = []
    o_lo, o_hi = float(row_v.min()), float(row_v.max())
    out_sec = max(0.0, s0 - o_lo) + max(0.0, o_hi - s1)
    if banded and search_sec is not None and out_sec > WINDOW_OUT_TOL:  # search_sec을 줬을 때만(곡 전체면 알리지 않음)
        place.append(f"렌더 마디 범위가 원곡 {o_lo:.1f}~{o_hi:.1f}초({o_hi - o_lo:.1f}초)로 옮겨져 search_sec 구간 "
                     f"{s0:.1f}~{s1:.1f}초({s1 - s0:.1f}초)를 {out_sec:.1f}초 벗어난다. 렌더의 일부만 원곡과 맞췄고, 구간 밖 "
                     "마디의 원곡 시각은 직선으로 늘린 값이다")
    # 다른 후보는 전역 직선을 통째로 옮긴 것이다. segments 를 쓰면 첫 마디는 자기 구간의 직선에 있으므로 전역 직선끼리 견준다
    first = a + b * span0 if seg_out else float(row_v[0])
    for x in alternatives:
        x["first_measure_orig_sec"] = r(first + x["shift_sec"], 3)
    if repeat_ambiguous:
        place.append(f"다른 위치도 거의 같은 점수다(반복 구간일 수 있음): {'전역 직선의' if seg_out else '고른'} 첫 마디 원곡 "
                     f"{first:.2f}초(점수 {repeat_score:.3f}), 다른 후보 "
                     + ", ".join(f"{x['first_measure_orig_sec']:.2f}초({x['score']:.3f})" for x in alternatives
                                 if x["score_ratio"] is not None and x["score_ratio"] >= REPEAT_RATIO)
                     + ". search_sec으로 원곡 구간을 좁혀 다시 정렬한다(신뢰도 한 단계 낮춤)")
    warnings_[place_at:place_at] = place
    # 마디 안쪽의 구간 경계: 그 마디의 원곡 시작과 끝은 이어진 음악이 아니다
    cuts = [c for c in sorted({x for bd in bounds for x in bd}) if span0 + KNOT_TOL < c < span1 - KNOT_TOL]
    for c in cuts:
        inside = [m["measure"] for m in ms if m["start_sec"] + KNOT_TOL < c < m["end_sec"] - KNOT_TOL]
        jump = float(to_orig(c) - to_orig(c, -1.0))
        if inside and abs(jump) > CUT_SHOW_SEC:
            warnings_.append(f"{inside[0]}마디 안(렌더 {sec_text(c)}초)에 구간 경계가 있어 거기서 원곡이 {jump:+.1f}초 뛴다. 이 마디의 "
                             "원곡 시작과 끝은 이어진 음악이 아니다. 마디 선에서 자르려면 경계를 마디 시작 시각으로 준다")

    def sampled(ts):
        """지도를 렌더 시각 ts 에서 뽑는다(마디 표 범위 안). 구간 경계마다 바로 앞(앞 구간)과 경계(뒤 구간) 두 점을 넣는다."""
        ts = np.asarray(ts, dtype=float)
        ts = ts[(ts > span0 + 2 * KNOT_TOL) & (ts < span1 - 2 * KNOT_TOL)]
        for c in cuts:
            ts = ts[np.abs(ts - c) > 2 * KNOT_TOL]
        x = np.concatenate([ts, [span0, *cuts], np.array([*cuts, span1]) - KNOT_TOL])
        sd = np.concatenate([np.ones(ts.size + 1 + len(cuts)), -np.ones(len(cuts) + 1)])
        o = np.argsort(x, kind="stable")
        return x[o], to_orig(x, sd)[o]

    out_measures = [{"measure": m["measure"], "render_start_sec": r(m["start_sec"]), "render_end_sec": r(m["end_sec"]),
                     "orig_start_sec": None, "orig_end_sec": None, "beats_render": [r(v) for v in m["beats"]],
                     "beats_orig": []} for m in ms]
    ends = {}
    for (i, key), v in zip(where, row_v.tolist()):
        if isinstance(key, int):
            out_measures[i]["beats_orig"].append(r(v))
        else:
            ends[i, key] = v
            out_measures[i][f"orig_{key}_sec"] = r(v)
    for i, m in enumerate(ms):
        o0, o1, dur_r = ends[i, "start"], ends[i, "end"], m["end_sec"] - m["start_sec"]
        out_measures[i]["local_tempo_ratio"] = r((o1 - o0) / dur_r, 4) if dur_r > 0 else None
        out_measures[i]["deviation_from_line_sec"] = r(o0 - (a + b * m["start_sec"]))
    # 경로(렌더초, 원곡초)를 3000점 이하로 줄여 저장 -> chroma/onset 이 재사용
    step = max(1, math.ceil(ux.size / 3000))
    seg_public = None if seg_out is None else [{k: v for k, v in sg.items() if not k.startswith("_")} for sg in seg_out]
    orig_gaps = []
    if mapping_used == "segments":
        path_x, path_y = sampled(ux[::step])
        # 원곡에서 어느 렌더 시각에도 대응하지 않는 사이. 다른 구간이 쓰는 원곡은 빼고, 렌더에서의 순서와 상관없이 센다
        orig_gaps = unused_ranges(map_pieces({"measures": out_measures, "mapping_used": "segments", "segments": seg_public,
                                              "offset_sec": a, "tempo_ratio": b}))
    else:
        path_x = np.unique([*ux[::step], ux[-1], *(x for sp in spans for x in sp[:2] if math.isfinite(x))])
        path_y = to_orig(path_x)
    path = [[r(x), r(y)] for x, y in zip(path_x, path_y)]
    # a bar inside a given segment has its place from that segment
    held = piece_of([m["start_sec"] for m in ms], np.ones(len(ms)), bounds) >= 0
    last = len(ms) - 1 if music is None else sounding_end(render_wav, meta, music[3])
    span = music if not n_lead else (None if music is None else music_span(cr, meta, n_lead)) or (0.0, 0.0, n_lead, len(ms) - 1)
    gone = None if span is None else not_placed(ms, span, held, base_used == "linear", last, bool(n_lead and _lead is None))
    named = {*gone["before"], *gone["after"]} if gone else set()
    if head_note and head_note["set_aside"] and not named.issuperset(head_note["measures"]):
        # a given segment placed them all the same
        inside = [m for m in head_note["measures"] if m not in named]
        head_note = lead_in_placed(inside, "segments로 지정한 구간에 들어 있어") if declared else None
    # by the line when the start was given: a path near its end may lie some hundredths of a second beside it
    at = lambda m, k: m[f"orig_{k}"] if recorded is None else a + b * m[f"render_{k}"]  # noqa: E731
    out = [m["measure"] for m in out_measures if m["measure"] not in named and (
        at(m, "end_sec") <= 0.001 or at(m, "start_sec") >= oinfo["duration_sec"] - 0.001)]
    soft = [] if music is None else [m["measure"] for m, h in zip(ms[music[3] + 1:last + 1], held[music[3] + 1:]) if not h and m["measure"] not in out]
    elapsed = time.perf_counter() - t_start
    res = {
        "offset_sec": r(a, 4), "tempo_ratio": r(b, 5), "fit_method": method, "ratio_at_bound": ratio_at_bound,
        "mapping_requested": mapping, "mapping_used": mapping_used,
        "path_deviation_sec": decision["path_deviation_sec"], "beat_sec": decision["beat_sec"],
        "mapping_decision": decision,
        "path_fit": {"offset_sec": r(a_fit, 4), "tempo_ratio": r(b_fit, 5), "warp_score": r(s_fit, 4)},
        "warp_score": r(max(s_ref, s_fit) if rng is None else s_ref, 4),
        "global_search": gsearch,
        "alternatives": alternatives, "repeat_ambiguous": repeat_ambiguous,
        "fixed": None if fixed is None else {
            "given": fixed["given"], "anchor_render_sec": None if fixed["anchor"] is None else r(fixed["anchor"][0], 6),
            "anchor_orig_sec": None if fixed["anchor"] is None else r(fixed["anchor"][1], 6),
            "tempo_ratio": None if fixed["b"] is None else r(fixed["b"], 6),
            "searched": [k for k, v in (("offset", fixed["anchor"]), ("tempo_ratio", fixed["b"])) if v is None]},
        "segments": seg_public,
        "segments_applied": seg_out is not None,
        "orig_gaps": orig_gaps,
        "beat_repairs": repairs,
        "segment_candidates": jump_cands,
        "local_offsets": local_rows,
        **({"not_placed": gone} if gone else {}), **({"lead_in": head_note} if head_note else {}),
        **extrapolated_block(ms, soft), **outside_block(ranges(out)),
        "first_measure_orig_sec": out_measures[0]["orig_start_sec"],
        "confidence": {"level": level, "mean_path_cost": r(mean_cost, 4), "baseline_cost": r(base, 4),
                       "cost_ratio": r(ratio, 3), "text": text, "warnings": warnings_,
                       "explain": "경로 비용 = 정렬 경로 위 크로마 코사인 거리(0=같음, 1=직교)의 평균. "
                                  "baseline = 아무 프레임끼리 짝지었을 때의 평균."},
        "measures": out_measures,
        "path": path,
        "params": {"feature": "librosa.feature.chroma_cqt", "hop": HOP, "sr": io.ANALYSIS_SR, "mono": True,
                   "dtw": ("librosa.sequence.dtw(metric='cosine', subseq=True)" if rng is None and fixed is None else
                           f"librosa.sequence.dtw(C=코사인 거리, subseq=True), 전역 직선 ±{BAND_SEC:.1f}초 띠 밖은 "
                           f"비용 {BAND_PENALTY:g}"),
                   "tempo_ratio_range": None if rng is None else [rng[0], rng[1]],
                   "max_frames": MAX_FRAMES,
                   "stages": stages, "search_sec": [r(s0), r(s1)], "mapping": mapping_used,
                   "mapping_requested": mapping,
                   "auto_median_beats": auto_median_beats, "auto_max_beats": auto_max_beats,
                   "path_smoothing": f"직선 편차 {SMOOTH_SEC:.1f}초 이동 중앙값(경로 끝 가장자리 효과 보정)",
                   "tempo_ratio_meaning": "원곡 시간 / 렌더 시간(1보다 크면 렌더가 원곡보다 빠름)",
                   "offset_meaning": ("전역 직선의 절편(직선이 렌더 0초에서 갖는 원곡 시각). 마디의 원곡 시각은 "
                                      "measures 표에 있고, mapping_used 가 linear 일 때만 이 직선과 같다")},
        "timing_sec": {"features": r(t_feat, 2), "dtw": r(t_dtw, 2), "total": r(elapsed, 2)},
        "orig_info": {"duration_sec": r(oinfo["duration_sec"]), "sample_rate": oinfo["sample_rate"],
                      "channels": oinfo["channels"]},
    }
    if not (head_note and head_note["set_aside"]) or _lead is not None or mapping == "linear":
        return res
    # The path without the signature is not misled by it, but starts anew at the music, where a held chord may pull it aside.
    alone = run_align(render_wav, meta, original, search_sec, mapping, tempo_ratio_range, auto_median_beats, auto_max_beats,
                      segments, fixed, _lead=head_note)
    return res if through_the_lead_in(res, alone, n_lead, music_line(cr, co, ms, n_lead, (res, alone), rng, fixed)) else alone


# ---------------------------------------------------------------- 정렬표 읽기(정렬을 쓰는 도구들이 함께 씀)

JOIN_TOL = 2e-3            # 마디 선에서 앞 끝과 뒤 시작이 이만큼 안이면 한 토막(적힌 시각의 반올림)
LINKED_SEC = CUT_SHOW_SEC  # 토막이 바뀌어도 원곡이 이만큼(초) 안에서 이어지면 이어진 음악으로 본다


class Piece(NamedTuple):
    """지도에서 원곡이 끊기지 않고 앞으로만 가는 한 토막: x[i](렌더 초 또는 악보 틱)가 원곡 y[i]초."""
    x: np.ndarray
    y: np.ndarray
    jump: float  # 앞 토막의 끝에서 이 토막의 시작까지 원곡이 뛴 초(첫 토막은 0)

    @property
    def linked(self) -> bool:
        return abs(self.jump) <= LINKED_SEC


def seg_bounds(al: dict, knots: np.ndarray) -> tuple[list[dict], list[tuple[float, float]]]:
    """정렬표의 segments 와 그 경계(렌더 초, 마디·박 선에 맞춤). 구간별 정렬이 아니면 둘 다 빈 목록."""
    segs = (al.get("segments") or []) if al.get("mapping_used") == "segments" else []
    return segs, [(snap_bound(float(sg["render_from_sec"]), knots), snap_bound(float(sg["render_to_sec"]), knots))
                  for sg in segs]


def map_pieces(al: dict) -> list[Piece]:
    """정렬표의 마디·박 표를 원곡이 이어진 토막들로 나눈다(렌더 순서).

    segments 의 경계와, 마디 끝이 다음 마디 시작과 다른 곳에서 끊는다. 경계가 마디 안에 있으면 양쪽 구간의 직선을 그
    경계까지 늘려 두 점을 넣는다. 끊긴 곳에서 원곡은 앞으로 뛰거나(잘라 낸 편곡) 뒤로 간다(옮긴 편곡).
    """
    rows: list[list[float]] = []  # [렌더, 옆, 원곡]
    for m in sorted(al["measures"], key=lambda m: float(m["render_start_sec"])):
        rows.append([float(m["render_start_sec"]), 1.0, float(m["orig_start_sec"])])
        br, bo = m.get("beats_render") or [], m.get("beats_orig") or []
        if len(br) == len(bo):
            rows += [[float(x), 1.0, float(y)] for x, y in zip(br, bo)]
        rows.append([float(m["render_end_sec"]), -1.0, float(m["orig_end_sec"])])
    segs, bounds = seg_bounds(al, np.unique([x[0] for x in rows]))
    first, last = rows[0][0], rows[-1][0]
    for c in sorted({x for bd in bounds for x in bd}):
        if not first + KNOT_TOL < c < last - KNOT_TOL:
            continue
        for sd in (-1.0, 1.0):
            if not any(abs(x[0] - c) <= KNOT_TOL and x[1] == sd for x in rows):
                edge = c - KNOT_TOL if sd < 0 else c + KNOT_TOL
                rows.insert(next((i for i, x in enumerate(rows) if x[0] > edge), len(rows)), [c, sd, math.nan])
    t, side, v = (np.array(z, dtype=float) for z in zip(*rows))
    pid = piece_of(t, side, bounds)
    b = float(al.get("tempo_ratio") or 1.0)
    for i in np.nonzero(np.isnan(v))[0]:
        k, j = int(pid[i]), i - 1 if side[i] < 0 else i + 1  # j = 같은 쪽의 이웃 줄
        if k >= 0:
            v[i] = float(segs[k]["offset_sec"]) + float(segs[k]["tempo_ratio"]) * t[i]
        elif pid[j] == -1 and not math.isnan(v[j]):
            v[i] = v[j] + b * (t[i] - t[j])
        else:  # 박 하나보다 짧은 전역 토막
            v[i] = float(al.get("offset_sec") or 0.0) + b * t[i]
    same = np.diff(t) <= KNOT_TOL
    brk = (np.diff(pid) != 0) | (np.diff(v) < -JOIN_TOL) | (same & (np.abs(np.diff(v)) > JOIN_TOL))
    cut = [0, *(np.nonzero(brk)[0] + 1).tolist(), t.size]
    out: list[Piece] = []
    for s, e in zip(cut, cut[1:]):
        g = np.concatenate([[0], np.cumsum(np.diff(t[s:e]) > KNOT_TOL)])
        if g[-1] < 1:
            continue
        x = t[s:e][np.unique(g, return_index=True)[1]]
        y = np.bincount(g, weights=v[s:e]) / np.bincount(g)
        out.append(Piece(x, np.maximum.accumulate(y), float(y[0] - out[-1].y[-1]) if out else 0.0))
    return out


def _slope(p: Piece, end: int) -> float:
    """토막 처음(0) 또는 끝(-1) 칸의 기울기(0이면 토막 전체의 기울기)."""
    i = 0 if end == 0 else p.x.size - 2
    k = float((p.y[i + 1] - p.y[i]) / (p.x[i + 1] - p.x[i]))
    return k if k > 0 else max(1e-9, float((p.y[-1] - p.y[0]) / (p.x[-1] - p.x[0])))


def piece_at(pieces: list[Piece], x, tol: float = 0.0) -> np.ndarray:
    """x 마다 몇 번째 토막인지. 토막이 시작하는 바로 그 자리는 새 토막이다."""
    return np.clip(np.searchsorted([p.x[0] for p in pieces], np.asarray(x, dtype=float) + tol, side="right") - 1, 0, None)


def piece_orig(p: Piece, x) -> np.ndarray:
    """한 토막 위에서 x -> 원곡 초(토막 밖은 끝 칸의 기울기로 늘림)."""
    x = np.asarray(x, dtype=float)
    v = np.interp(x, p.x, p.y)
    v = np.where(x < p.x[0], p.y[0] + (x - p.x[0]) * _slope(p, 0), v)
    return np.where(x > p.x[-1], p.y[-1] + (x - p.x[-1]) * _slope(p, -1), v)


def orig_spans(pieces: list[Piece], a: float, b: float) -> list[tuple[float, float]]:
    """x 가 a~b 인 동안 내는 원곡 [(시작, 끝), ...]. 그 사이에서 원곡이 끊기면 토막이 여럿이고, 렌더 순서대로다."""
    out: list[tuple[float, float]] = []
    prev = None
    for i, p in enumerate(pieces):
        lo = max(a, float(p.x[0])) if i else a
        hi = min(b, float(pieces[i + 1].x[0])) if i + 1 < len(pieces) else b
        if hi - lo <= 2 * KNOT_TOL:
            continue
        o0, o1 = float(piece_orig(p, lo)), float(piece_orig(p, hi))
        if p.linked and prev == i - 1:
            out[-1] = (out[-1][0], max(out[-1][1], o1))
        else:
            out.append((o0, o1))
        prev = i
    return out


class CutBar(NamedTuple):
    """안에서 원곡이 끊기는 마디가 내는 원곡: 마디 전체의 토막들과 박마다의 토막들."""
    bar: list[tuple[float, float]]
    beats: list[list[tuple[float, float]]]


def cut_bars(al: dict) -> dict[int, CutBar]:
    """안에서 원곡이 끊기는 마디(segments 경계가 마디 가운데): {마디: CutBar}.

    그런 마디의 orig_start_sec 와 orig_end_sec 는 이어진 음악의 처음과 끝이 아니다. 뒤로 뛰면 끝이 시작보다 앞이고, 앞으로 뛰면
    편곡이 쓰지 않는 음악까지 그 사이에 든다. 마디 하나를 원곡의 한 구간으로 듣는 도구는 여기 있는 마디를 토막으로 들어야 한다.
    """
    ms = al.get("measures") or []
    if al.get("mapping_used") != "segments" or not all(
            isinstance(m, dict) and m.get("render_start_sec") is not None and m.get("render_end_sec") is not None for m in ms):
        return {}
    pieces, out = map_pieces(al), {}
    for m in ms:
        a, b = float(m["render_start_sec"]), float(m["render_end_sec"])
        bar = orig_spans(pieces, a, b)
        if len(bar) > 1:
            t = [*(float(x) for x in m.get("beats_render") or [a]), b]
            out[int(m["measure"])] = CutBar(bar, [orig_spans(pieces, x, y) for x, y in zip(t, t[1:])])
    return out


def pieces_orig(pieces: list[Piece], x, tol: float = 0.0) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    k = piece_at(pieces, x, tol)
    v = np.empty(x.shape)
    for i, p in enumerate(pieces):
        v = np.where(k == i, piece_orig(p, x), v)
    return v


def places(pieces: list[Piece], sec: float, early: float) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    """원곡 sec초가 놓이는 자리들 [(토막 순번, x)]. 반환 (자리, 바로 뒤 토막의 앞자락 자리).

    악보가 원곡의 같은 곳을 두 번 쓰면 자리도 둘이고, 어느 토막도 쓰지 않는 원곡이면 없다. 토막의 시작보다 early(x 단위)만큼
    앞까지는 그 토막의 첫 박을 조금 일찍 들은 것일 수 있다: 다른 자리가 없으면 가장 가까운 그런 토막이, 원곡의 같은 곳에서
    시작하는 토막이 여럿이면 그 모두가 자리가 되고, 나머지는 둘째 목록으로 준다. 표의 앞뒤로 늘리는 것은 지도가 하나로 이어질 때뿐이다: 끊긴 편곡에서는 표 밖의
    원곡도 쓰지 않는 원곡이다.
    """
    main, near = [], []
    whole = all(p.linked for p in pieces[1:])
    for i, p in enumerate(pieces):
        if p.y[0] <= sec < p.y[-1]:
            nxt = pieces[i + 1] if i + 1 < len(pieces) else None
            if nxt is None or not nxt.linked or not nxt.y[0] <= sec < nxt.y[-1]:
                main.append((i, float(np.interp(sec, p.y, p.x))))
            # 이어진 두 토막이 겹친 몇 ms 는 뒤 토막의 것으로 한 번만 센다
        elif sec < p.y[0]:
            x = float(p.x[0] - (p.y[0] - sec) / _slope(p, 0))
            if i == 0 and whole:
                main.append((i, x))
            elif i and p.linked:
                main += [(i, x)] if pieces[i - 1].y[-1] <= sec else []  # 이어진 두 토막 사이의 몇 ms 틈
            elif p.x[0] - x <= early:
                near.append((i, x))
        elif i == len(pieces) - 1 and whole:
            main.append((i, float(p.x[-1] + (sec - p.y[-1]) / _slope(p, -1))))
    if not main and near:
        start = min(float(pieces[i].y[0]) for i, _ in near)
        main = [q for q in near if pieces[q[0]].y[0] - start <= LINKED_SEC]
        near = [q for q in near if q not in main]
    return main, near


def broken_after(pieces: list[Piece], i: int) -> bool:
    """토막 i 뒤에서 편곡이 원곡을 떠나는가(다음 토막이 이어지지 않거나, 끊긴 편곡의 마지막 토막)."""
    if i + 1 < len(pieces):
        return not pieces[i + 1].linked
    return not all(p.linked for p in pieces[1:])


def unused_ranges(pieces: list[Piece]) -> list[list[float]]:
    """가장 앞 토막과 가장 뒤 토막 사이에서 어느 토막도 쓰지 않는 원곡(GAP_MIN_SEC 초과)."""
    out: list[list[float]] = []
    hi = None
    for y0, y1 in sorted((float(p.y[0]), float(p.y[-1])) for p in pieces):
        if hi is not None and y0 - hi > GAP_MIN_SEC:
            out.append([r(hi), r(y0)])
        hi = y1 if hi is None else max(hi, y1)
    return out


def align_doubts(al: dict, bars=None) -> dict:
    """정렬을 쓰는 도구가 자기 결과에 함께 싣는 의심. bars = 그 도구가 쓰는 마디 번호들(None이면 표 전체).

    정렬 전체에 관한 값은 언제나 싣고, warnings 에는 쓰는 마디에 걸리는 것만 말로 적는다(신뢰도 낮음은 언제나). 손으로 쓴
    표나 예전 파일처럼 적혀 있지 않은 것은 말하지 않는다.
    """
    def table(v):
        return v if isinstance(v, dict) else {}

    def rows_of(v):
        return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []

    conf, rep, dec = table(al.get("confidence")), table(al.get("beat_repairs")), table(al.get("mapping_decision"))
    want = None if bars is None else {int(b) for b in bars}
    ms = [m for m in rows_of(al.get("measures")) if want is None or m.get("measure") in want]
    segs = rows_of(al.get("segments")) if al.get("mapping_used") == "segments" else []
    bounds = [(float(s["render_from_sec"]), float(s["render_to_sec"])) for s in segs]
    at = [float(x) for m in ms for x in (m.get("render_start_sec"), *(m.get("beats_render") or [])) if x is not None]
    used = set(piece_of(at, np.ones(len(at)), bounds).tolist()) if at else {-1}
    on_line = -1 in used  # 쓰는 마디 가운데 구간(segments) 밖, 곧 전역 지도를 따르는 곳이 있다
    fixed = [x for x in rows_of(rep.get("beats")) if want is None or x.get("measure") in want]
    doubted = [(k, s) for k, s in enumerate(segs) if k in used and (s.get("confidence") == "낮음" or s.get("confidence_notes"))]
    out = {"confidence": conf.get("level"), "mapping_used": al.get("mapping_used"),
           "mapping_reason": dec.get("mapping_reason"), "repeat_ambiguous": bool(al.get("repeat_ambiguous")),
           "ratio_at_bound": bool(al.get("ratio_at_bound")),
           "repaired_beats": {"count": int(rep.get("count") or 0), "in_range": len(fixed),
                              "measures": bars_text(x["measure"] for x in fixed)},
           "segments": [{"index": k, "confidence": s.get("confidence"), "confidence_notes": s.get("confidence_notes") or []}
                        for k, s in doubted]}
    say = []
    if out["confidence"] == "낮음":
        say.append("정렬 신뢰도가 낮음이라 여기 쓴 원곡 시각이 다른 자리일 수 있다"
                   + (f"({conf['text']})" if conf.get("text") else "") + ". 원곡 쪽이 같은 대목인지 먼저 들어서 확인한다")
    if table(dec.get("path_refused")) and on_line:
        far = table(al.get("path_deviation_sec")).get("max")
        say.append("정렬 신뢰도가 낮음이라 경로 대신 전역 직선으로 옮긴 시각이다(mapping auto)"
                   + (f". 원곡의 템포가 실제로 바뀌면 {far:.1f}초까지 어긋날 수 있다" if far else ""))
    if out["repeat_ambiguous"] and on_line:
        near = [x for x in rows_of(al.get("alternatives")) if (x.get("score_ratio") or 0) >= REPEAT_RATIO
                and x.get("shift_sec") is not None]
        say.append("정렬이 자리를 하나로 정하지 못했다(반복 구간일 수 있음)"
                   + (f": 원곡에서 {', '.join(format(x['shift_sec'], '+.1f') for x in near)}초 옮긴 자리도 점수가 거의 같다" if near else ""))
    if out["ratio_at_bound"] and on_line:
        say.append("정렬의 템포 비율이 찾는 범위의 끝에 걸렸다. 뒤로 갈수록 원곡 시각이 밀릴 수 있다")
    gone = table(al.get("not_placed"))
    unplaced = [m for m in [*(gone.get("before") or []), *(gone.get("after") or [])] if want is None or m in want]
    if unplaced:
        out["not_placed"] = unplaced
        say.append(f"쓰는 마디 가운데 {bars_text(unplaced)}마디는 정렬이 원곡에 놓지 않았다(곡의 음악이 없는 앞의 시그니처나 앞뒤의 쉼). 그 마디의 "
                   "비교는 뜻이 없다")
    soft = [m for m in (table(al.get("extrapolated")).get("measures") or []) if want is None or m in want]
    if soft:
        out["extrapolated"] = soft
        say.append(f"쓰는 마디 가운데 {bars_text(soft)}마디의 원곡 시각은 앞선 정렬을 연장한 추정값이다. 같은 대목인지 듣고 비교한다")
    for k, s in doubted:
        say.append(f"쓰는 마디가 segments[{k}]({sec_text(bounds[k][0])}~{sec_text(bounds[k][1])}초)에 있는데 그 구간의 신뢰도가 "
                   f"{s.get('confidence') or '-'}이다" + (f"({', '.join(s['confidence_notes'])})" if s.get("confidence_notes") else ""))
    if fixed:
        how = ("예전 판이 쓴 정렬표를 읽으면서 바로잡음" if rep.get("by") == "loader" else "정렬 경로가 박을 한곳에 몰아 놓아 고르게 나눔")
        say.append(f"{out['repaired_beats']['measures']}마디의 박 {len(fixed)}개는 원곡 시각이 어림값이다({how}, 정렬 전체에서 "
                   f"{out['repaired_beats']['count']}개)")
    jumps = [c for c in rows_of(al.get("segment_candidates")) if any(
        p < 0 and c.get("render_from_sec", math.inf) <= t < c.get("render_to_sec", -math.inf)
        for t, p in zip(at, piece_of(at, np.ones(len(at)), bounds)))]
    for c in jumps[:3]:
        say.append(f"렌더 {sec_text(c['render_from_sec'])}~{sec_text(c['render_to_sec'])}초는 원곡의 다른 곳({c.get('shift_sec') or 0:+.1f}초)과 "
                   "더 잘 맞는다(segment_candidates). 구간을 잘라냈거나 옮긴 편곡이면 segments로 다시 정렬한다")
    window = table(al.get("params")).get("search_sec")
    times = [float(m[k]) for m in ms for k in ("orig_start_sec", "orig_end_sec") if m.get(k) is not None]
    if table(al.get("inputs")).get("search_sec") and isinstance(window, list) and len(window) == 2 and times:
        if min(times) < window[0] - WINDOW_OUT_TOL or max(times) > window[1] + WINDOW_OUT_TOL:
            say.append(f"쓰는 마디의 원곡 시각({min(times):.1f}~{max(times):.1f}초)이 정렬이 들어 본 구간(search_sec "
                       f"{window[0]:.1f}~{window[1]:.1f}초)을 벗어난다. 벗어난 곳은 맞춰 보지 않고 늘린 값이다")
    return {**out, "warnings": say}


def path_arrays(align: dict) -> tuple[np.ndarray, np.ndarray]:
    p = np.asarray(align.get("path") or [], dtype=float)
    if p.ndim != 2 or p.shape[0] < 2:
        ms = align["measures"]
        p = np.array([[m["render_start_sec"], m["orig_start_sec"]] for m in ms]
                     + [[ms[-1]["render_end_sec"], ms[-1]["orig_end_sec"]]], dtype=float)
    return p[:, 0], p[:, 1]


def orig_places(align: dict, t_orig, early: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """원곡 시각들이 놓이는 렌더 시각. 반환 (t_orig 의 순번, 렌더 시각).

    구간별 정렬에서는 한 시각이 없거나(쓰지 않는 원곡) 여러 번 나올 수 있다(같은 원곡을 두 번 쓰는 편곡). 온셋은 조금 일찍 잡히기도
    한다: 원곡이 끊기는 마디 선의 early 초 앞은 그 선에서 시작하는 음악의 첫 온셋으로 본다. 그 음악을 쓰는 구간이 있으면 그
    구간의 시작에 놓고, 없으면 뺀다. 한 지도면 정렬 경로의 역이다.
    """
    t = np.atleast_1d(np.asarray(t_orig, dtype=float))
    if align.get("mapping_used") != "segments":
        return np.arange(t.size), _path_inverse(align, t)
    pieces = map_pieces(align)
    idx, out = [], []
    for i, sec in enumerate(t.tolist()):
        main, near = places(pieces, sec, early)
        for k, x in [*(q for q in main if q[1] < pieces[q[0]].x[-1] - early or not broken_after(pieces, q[0])), *near]:
            start = float(pieces[k].x[0])
            idx.append(i)
            out.append(start if start - early <= x < start else x)
    return np.asarray(idx, dtype=int), np.asarray(out, dtype=float)


def _path_inverse(align: dict, t: np.ndarray) -> np.ndarray:
    pr, po = path_arrays(align)
    uo, ur = dedupe(po, pr)
    b = float(align.get("tempo_ratio") or 1.0)
    v = np.interp(t, uo, ur)
    v = np.where(t < uo[0], ur[0] + (t - uo[0]) / b, v)
    return np.where(t > uo[-1], ur[-1] + (t - uo[-1]) / b, v)


def orig_to_render(align: dict, t_orig: np.ndarray) -> np.ndarray:
    """원곡 시각 → 렌더 시각 하나씩(orig_places 의 첫 자리). 구간별 정렬이 쓰지 않는 원곡은 NaN."""
    t = np.atleast_1d(np.asarray(t_orig, dtype=float))
    i, x = orig_places(align, t)
    v = np.full(t.size, np.nan)
    v[i[::-1]] = x[::-1]
    return v
