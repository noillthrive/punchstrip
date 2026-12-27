"""Stem clues: drum-stem hits and bass-stem notes on the MabiIcco grid.

Rules only, no learning.

Timeline: the tool measure ``measure_offset`` (default 1) starts at ``first_downbeat_sec`` (+ the estimated phase),
quarter = 96 ticks, ``bpm`` is quarter notes per minute (MabiIcco ``t``), one time signature for the whole stem.

Drums (``stem_drum_hits``): STFT 2048/256 of the mono drum stem at 44.1 kHz. Band powers low 30-150, lowmid 80-300,
body 150-400, noise 1.5-5k, high 6-16k, cymbal 3-16k. Band-limited spectral flux per band group with adaptive peak
picking gives three event lists (so a kick and a hat on the same 16th are both kept):

- low-band onset -> kick, or tom when 80-300 Hz dominates, the low band takes >= 150 ms to fall 10 dB and the body
  band is not above the low band;
- body+noise onset -> snare (noise jump >= 5 dB, body jump >= 3 dB, noise decay >= 50 ms), side stick (noise jump,
  decay < 50 ms, weak body), ghost (snare shape, >= 10 dB under the section's 90th-percentile snare);
- high-band onset -> crash (3-16k decay >= 450 ms and jump >= 9 dB), ride (long decay, small jump, flatness < 0.2;
  low confidence), closed hat (6-16k decay < 120 ms), open hat (120-450 ms), unknown otherwise.

Cross-band clean-up drops the snare body seen in the low band, the kick click seen in the mid/high band and the snare
wires seen as an open hat. Hits are quantised to the 16th grid (24 ticks), or to the 32nd grid (12 ticks) when the
residual exceeds 7 ticks or two same-class hits collide (``grid: 16``); ``grid: 32`` always uses 12 ticks.
Hits more than half a 16th before the start (``first_downbeat_sec``) are left out and counted in
``dropped.before_start``: a score that starts there has no place for them. A component with its own bars before that
point (punchstrip-draft: the pickup) passes ``keep_before_start`` and gets them, at ticks before the start.

Levels: every hit gets a K-weighted level (BS.1770 filter, 100 ms from the onset) relative to the stem's
99.5th-percentile 100 ms level (``level_db``). A hit that starts within 30 ms of a hit of another band group takes its
own band's level plus the median (full - band) offset of isolated hits of its class instead (``level_source``
"band_est"). ``rel_kick_db`` = level_db minus the 90th percentile of isolated kick levels. The suggested drum-27 key
velocity solves ``level_db_vs_kick(key) + 40*log10(v/15) = rel_kick_db`` (table ``drum27_keys.json`` in the bridge),
rounded and clamped to 1..15 (``capped`` when the stem hit is louder than the key can be).

Bass (``stem_bass_notes``): mono bass stem at 22050 Hz, pyin (frame 2048, hop 256) between ``range_low`` and
``range_high``; onsets from band flux; a note runs from an onset/voiced start until the band envelope falls 12 dB
under the note peak, the pitch moves >= 0.8 semitone for 60 ms, or the next onset. Pitch = median rounded MIDI of the
voiced frames (sounding pitch). Loud frames that pyin does not call voiced get a second look (``_weak_bass_notes``): a
steady run is a note when the signal repeats at that pitch and one of its overtones stands clear, with confidence low
and the mark ``second_look``. Notes are quantised to the grid, same-pitch touching notes are merged; a note of the second
look merges with its like only and takes the room the tracked notes leave.
"""
from __future__ import annotations

import bisect
import json
import logging
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

from . import detect, io
from .io import EarError, r

log = logging.getLogger("mabiear.stems")

SCHEMA_DRUMS = "mabiear.stem_drums/1"
SCHEMA_BASS = "mabiear.stem_bass/1"
TPQ = 96
DRUM_SR = 44100
NFFT = 2048
HOP = 256
BASS_SR = 22050
# The drum-27 key table is shipped as package data (mabiear/data/drum27_keys.json, a copy of the bridge's
# src-bridge/mabibridge/engine/drum27_keys.json; tests/test_stems_drum_bass.py checks that the two are identical). The source-tree
# copy is the fallback for an old checkout without the package data.
DRUM_TABLE_PACKAGE = Path(__file__).resolve().parent / "data" / "drum27_keys.json"
DRUM_TABLE_BRIDGE = io.REPO_ROOT / "src-bridge" / "mabibridge" / "engine" / "drum27_keys.json"
DRUM_TABLE_PATH = DRUM_TABLE_PACKAGE if DRUM_TABLE_PACKAGE.is_file() else DRUM_TABLE_BRIDGE

# class -> drum-27 key id in the table
CLASS_KEY_ID = {"kick": "kick", "snare": "snare", "ghost": "ghost", "side_stick": "side_stick",
                "closed_hat": "closed_hat", "open_hat": "open_hat", "crash": "crash", "ride": "ride",
                "low_tom": "low_tom", "mid_tom": "mid_tom", "high_tom": "high_tom"}
CLASSES = ("kick", "snare", "ghost", "side_stick", "closed_hat", "open_hat", "crash", "ride", "low_tom", "mid_tom",
           "high_tom", "unknown")
GROUP = {"kick": "low", "low_tom": "low", "mid_tom": "low", "high_tom": "low", "snare": "mid", "ghost": "mid",
         "side_stick": "mid", "closed_hat": "high", "open_hat": "high", "crash": "high", "ride": "high",
         "unknown": "high"}
CONF_VALUE = {"high": 0.85, "medium": 0.6, "low": 0.3}
LEVEL_WIN_SEC = 0.100

DRUM_NOTES = [
    "Ride vs open hat is unreliable: both are long high-band decays; ride needs low flatness and is always low "
    "confidence.",
    "Shaker vs hat is unreliable: a dense shaker texture shows up as many quiet closed/open hats; beats marked in "
    "shaker_beats (>= 4 high-band onsets, no 10 dB dip, flatness >= 0.25) are textures, not single hits.",
    "Toms are reported only when 80-300 Hz dominates with a long decay; kick/snare fills are not split into toms.",
    "Crashes under dense cymbals or right after another crash can be missed; crashes often fall on the last beat "
    "before a section (pickup: true).",
    "Bleed: kick clicks in the mid/high band and snare wires in the high band are dropped by the cross-band rules "
    "(counts in dropped); other instruments bleeding into the stem (music box, piano attacks) appear as quiet hats or "
    "side sticks.",
    "Levels are K-weighted 100 ms windows relative to the stem, not absolute; the key table is 400 ms K-weighted at v12, "
    "so suggested velocities are approximate. The kick 41 is quiet in game: low_tom_layer adds 43 v9 on beats 1 and 3.",
]
BASS_NOTES = [
    "Pitches are sounding MIDI numbers (use score_put_notes pitch_mode \"sounding\" on a bass 29 track).",
    "octave_ambiguous, the reasons in octave_reasons: pyin jumped by an octave inside the note (pyin_octave_jumps), the "
    "fundamental is >= 10 dB under the 2nd harmonic (weak_fundamental: the ear may take the octave above), or the "
    "sub-octave carries energy within 6 dB (sub_octave_energy: the note may be an octave lower). The bass-octave detector "
    "adds its own: octave_lowered or octave_raised on a note it moved (pitch is the new one), octave_high_suspect (may be "
    "an octave lower) or third_harmonic_suspect (may be 19 semitones lower) on one it left as read. Check those by ear.",
    "min_confidence is applied before the detectors: a note that the bass detector adds (detector \"bass\", confidence "
    "0.5) stays at any cutoff.",
    "Slides, ghost notes and notes shorter than min_note_ticks are dropped; chords on the bass stem give the lowest "
    "stable pitch only.",
]
SECOND_LOOK_CONF = 0.5     # what the second look finds stays under this confidence: a caller that asks for this much or more
                           # gets the tracker's notes alone
SECOND_LOOK_NOTE = ("second_look: loud, steady notes that the pitch tracker does not call voiced, read after a second look at "
                    "the signal, beside the tracked ones and without changing them: touching notes of one pitch are merged "
                    "only when both are tracked or both are second_look. They have confidence_label low and their octave is "
                    "less sure. min_confidence 0.5 leaves them out, and with them the tracked notes labelled low.")


# ---------------------------------------------------------------- table, grid

_table_cache: dict | None = None


def drum_table() -> dict:
    """The drum-27 key table shared with the bridge (package data, see DRUM_TABLE_PATH)."""
    global _table_cache
    if _table_cache is None:
        try:
            _table_cache = json.loads(DRUM_TABLE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise EarError("INTERNAL", "드럼 키 표(drum27_keys.json)를 읽지 못했습니다.",
                           {"path": str(DRUM_TABLE_PATH), "reason": str(e)})
    return _table_cache


def key_by_id() -> dict[str, dict]:
    return {k["id"]: k for k in drum_table()["keys"]}


def velocity_for(key: dict, rel_kick_db: float) -> tuple[int, bool]:
    """(velocity 1..15, capped) so that the key's level matches rel_kick_db (dB vs the kick at v15)."""
    lv = key.get("level_db_vs_kick")
    vmax = drum_table().get("velocity_max", 15)
    if lv is None:
        return int(key.get("suggested_vel") or vmax), False
    v = vmax * 10 ** ((rel_kick_db - lv) / 40.0)
    capped = v > vmax + 0.5
    return int(min(vmax, max(1, round(v)))), capped


_SIG = re.compile(r"^\s*(\d{1,2})\s*/\s*(\d{1,2})\s*$")


def parse_time_signature(ts) -> tuple[int, int]:
    if not isinstance(ts, str):
        raise EarError("BAD_ARGUMENT", "'time_signature'는 \"4/4\" 같은 문자열이어야 합니다.", {"time_signature": ts})
    m = _SIG.match(ts)
    if not m or int(m.group(2)) not in (1, 2, 4, 8, 16, 32, 64) or not 1 <= int(m.group(1)) <= 64:
        raise EarError("BAD_ARGUMENT", "'time_signature'는 \"분자/분모\"(분자 1~64, 분모 1·2·4·8·16·32·64)입니다.",
                       {"time_signature": ts})
    return int(m.group(1)), int(m.group(2))


class Grid:
    """Seconds <-> MabiIcco ticks for one stem: tick 0 = the start of measure 1 (tool numbering)."""

    def __init__(self, bpm: float, first_downbeat_sec: float, num: int, den: int, measure_offset: int,
                 phase: float = 0.0):
        self.bpm = bpm
        self.num, self.den = num, den
        self.beat_ticks = 4 * TPQ // den
        self.tpm = num * self.beat_ticks
        # counted from the first bar of which something is in the recording: the same ticks, and no work for the bars before it
        self.given, skip = measure_offset, bars_outside(bpm, first_downbeat_sec, num, den)
        self.first = first_downbeat_sec + skip * (num * 4 / den * 60.0 / bpm) if skip else first_downbeat_sec
        self.offset = measure_offset + skip
        self.phase = phase
        self.quarter_sec = 60.0 / bpm

    @property
    def tick0(self) -> int:
        """Absolute tick of the first downbeat (start of measure measure_offset, or of the first one that is recorded)."""
        return (self.offset - 1) * self.tpm

    def tick2sec(self, t: float) -> float:
        return self.first + self.phase + (t - self.tick0) / TPQ * self.quarter_sec

    def sec2tick(self, s: float) -> float:
        return self.tick0 + (s - self.first - self.phase) / self.quarter_sec * TPQ

    def pos(self, t: int) -> tuple[str, int, int, int]:
        """("m:b:t", measure, beat, tick_in_beat) of an absolute tick."""
        t = int(round(t))
        m = t // self.tpm + 1
        rr = t % self.tpm
        b = rr // self.beat_ticks + 1
        return f"{m}:{b}:{rr % self.beat_ticks}", m, b, rr % self.beat_ticks

    def measure_of(self, t: float) -> int:
        # a time on a barline that float arithmetic puts a hair before it (383.99999999999994) belongs to the next bar
        return int((max(0, t) + 1e-6) // self.tpm) + 1

    @property
    def first_recorded(self) -> int:
        """The first measure of which something is in the recording. Those before it are no silence: nothing counts them."""
        return self.offset

    def last_recorded(self, dur: float) -> int:
        """The last measure of which something is in a recording of dur seconds, not one that begins where it ends."""
        return max(self.first_recorded, self.measure_of(self.sec2tick(dur - 0.001)))

    def outside(self) -> dict:
        return outside_block([[self.given, self.offset - 1]] if self.offset > self.given else [])


TIME_LIMIT_SEC = 36000.0     # first_downbeat_sec, either way: ten hours, longer than any song. Beyond it a value is most likely in samples or ms


def bars_outside(bpm: float, first: float, num: int, den: int) -> int:
    """How many whole bars of the grid lie before the recording (second 0). A bar of which a millisecond is left is one of them:
    first_downbeat_sec is often given to the millisecond."""
    return max(0, math.floor((0.001 - first) / (num * 4 / den * 60.0 / bpm))) if first < 0 else 0


def outside_block(measures: list[list[int]], **more) -> dict:
    """The ``outside_recording`` entry of a result's grid: ranges of bars that lie outside the recording and stand in no count.
    Nothing when there are none."""
    got = {**({"measures": measures} if measures else {}), **more}
    return {"outside_recording": got} if got else {}


def outside_text(grid: dict) -> str:
    """The sentence of the reply that names what lies outside the recording, once."""
    o = grid.get("outside_recording")
    if not o:
        return ""
    items = ([", ".join(f"{a}" if a == b else f"{a}–{b}" for a, b in o["measures"]) + "마디는"] if o.get("measures") else []) + (
        [f"{o['cut_measure']}마디는 앞부분이"] if o.get("cut_measure") else []) + (
        [f"{o['beats']['measure']}마디의 처음 {o['beats']['count']}박은"] if o.get("beats") else [])
    return "\n" + " 녹음 밖이고 ".join(items) + " 녹음 밖이라 세지 않았다"


def quant(tk: float, grid: int) -> int:
    return int(round(tk / grid) * grid)


# ---------------------------------------------------------------- args

def check_sections(sections) -> list[dict]:
    if sections is None:
        return []
    if not isinstance(sections, list):
        raise EarError("BAD_ARGUMENT", "'sections'는 [{name, from_measure, to_measure}, …] 목록이어야 합니다.", {})
    out = []
    for i, s in enumerate(sections):
        if not isinstance(s, dict) or set(s) - {"name", "from_measure", "to_measure"}:
            raise EarError("BAD_ARGUMENT", f"sections[{i}]는 {{name, from_measure, to_measure}} 객체여야 합니다.",
                           {"index": i, "entry": s})
        nm = s.get("name")
        a, b = s.get("from_measure"), s.get("to_measure")
        if not isinstance(nm, str) or not nm.strip():
            raise EarError("BAD_ARGUMENT", f"sections[{i}].name은 비어 있지 않은 문자열이어야 합니다.", {"index": i})
        for k, v in (("from_measure", a), ("to_measure", b)):
            if isinstance(v, bool) or not isinstance(v, int) or v < 1:
                raise EarError("BAD_ARGUMENT", f"sections[{i}].{k}는 1 이상 정수여야 합니다.", {"index": i, k: v})
        if a > b:
            raise EarError("BAD_ARGUMENT", f"sections[{i}]: from_measure > to_measure", {"index": i})
        out.append({"name": nm.strip(), "from_measure": a, "to_measure": b})
    return out


def section_of(sections: list[dict], m: int) -> str | None:
    for s in sections:
        if s["from_measure"] <= m <= s["to_measure"]:
            return s["name"]
    return None


# ---------------------------------------------------------------- spectra

def _db(x):
    import numpy as np

    return 10 * np.log10(np.maximum(x, 1e-12))


class Spec:
    def __init__(self, y, sr: int, n_fft: int = NFFT, hop: int = HOP):
        import librosa
        import numpy as np

        self.sr, self.hop = sr, hop
        self.S = np.abs(librosa.stft(y, n_fft=n_fft, hop_length=hop)) ** 2
        self.f = librosa.fft_frequencies(sr=sr, n_fft=n_fft)
        self.t = librosa.frames_to_time(np.arange(self.S.shape[1]), sr=sr, hop_length=hop)
        self.full = self.S[(self.f >= 30) & (self.f <= 16000)].sum(0)

    def band(self, lo, hi):
        sel = (self.f >= lo) & (self.f < hi)
        if not sel.any():
            sel = self.f >= self.f[-1]
        return self.S[sel].sum(0)

    def flux(self, lo, hi):
        import numpy as np

        sel = (self.f >= lo) & (self.f < hi)
        if not sel.any():
            return np.zeros(self.S.shape[1])
        L = _db(self.S[sel])
        return np.maximum(0, np.diff(L, axis=1, prepend=L[:, :1])).mean(0)

    def fr(self, s: float) -> int:
        import numpy as np

        return int(np.clip(round(s * self.sr / self.hop), 0, self.S.shape[1] - 1))


def _peaks(x, delta=0.06, wait=8):
    import librosa
    import numpy as np

    if x.size < 30 or not np.any(x > 0):
        return np.array([], dtype=int)
    x = x / (np.percentile(x, 99.5) + 1e-9)
    return librosa.util.peak_pick(x, pre_max=3, post_max=3, pre_avg=12, post_avg=12, delta=delta, wait=wait)


def _decay_ms(env_db, i, stop, sr, hop, drop=10.0):
    import numpy as np

    pk = i + int(np.argmax(env_db[i:i + 6]))
    p = env_db[pk]
    j = pk
    while j < min(stop, len(env_db) - 1) and env_db[j] > p - drop:
        j += 1
    return (j - pk) * hop / sr * 1000, pk


def _load(path: Path, sr: int):
    y, _ = io.load_mono(path, sr=sr)
    if y.size < sr // 4:
        raise EarError("BAD_ARGUMENT", "스템 오디오가 너무 짧습니다(0.25초 미만).", {"path": str(path)})
    return y


# ---------------------------------------------------------------- tempo / phase

def comb_search(env, sp: Spec, grid: Grid, bpm_ratio_range=(0.97, 1.03), ratio_step=0.0005,
                phase_ms=60.0, phase_step_ms=2.0):
    """16th-grid comb sum of an onset envelope over phase (and tempo ratio). Returns dict."""
    import numpy as np

    env = env / (env.max() + 1e-9)
    envm = np.maximum.reduce([np.roll(env, -1), env, np.roll(env, 1)])
    n_frames = env.size
    dur = sp.t[-1] if sp.t.size else 0.0
    step16 = grid.quarter_sec / 4
    k = np.arange(0, max(1, int((dur - grid.first) / step16 + 1e-6)))
    phases = np.arange(-phase_ms, phase_ms + 1e-9, phase_step_ms) / 1000.0 if phase_ms > 0 else np.array([0.0])

    def score(ratio, ph):
        t = grid.first + ph + ratio * k * step16
        idx = np.round(t * sp.sr / sp.hop).astype(int)
        idx = idx[(idx >= 0) & (idx < n_frames)]
        return float(envm[idx].sum()) / max(1, idx.size)

    base = [(score(1.0, ph), ph) for ph in phases]
    best_phase = max(base)[1]
    ratios = np.arange(bpm_ratio_range[0], bpm_ratio_range[1] + 1e-9, ratio_step)
    coarse_ph = np.arange(-phase_ms, phase_ms + 1e-9, max(phase_step_ms, 4.0)) / 1000.0 if phase_ms > 0 else [0.0]
    best = (-1.0, 1.0, 0.0)
    for ra in ratios:
        for ph in coarse_ph:
            s = score(ra, ph)
            if s > best[0]:
                best = (s, float(ra), float(ph))
    return {"phase_sec": float(best_phase), "score_at_given_bpm": max(base)[0], "best_ratio": best[1],
            "best_score": best[0]}


def tempo_check(y, sr, env, sp: Spec, grid: Grid, phase_ms: float) -> tuple[dict, float]:
    import librosa
    import numpy as np

    cs = comb_search(env, sp, grid, phase_ms=phase_ms)
    try:
        oenv = librosa.onset.onset_strength(y=y, sr=sr, hop_length=512)
        tb = librosa.feature.tempo(onset_envelope=oenv, sr=sr, hop_length=512, start_bpm=grid.bpm)
        beat_track_bpm = float(np.atleast_1d(tb)[0])
    except Exception as e:  # pragma: no cover - librosa version differences
        log.info("beat tempo failed: %s", e)
        beat_track_bpm = None
    # beat tracking can lock to half/double tempo: compare with the nearest of bpm/2, bpm, 2*bpm
    bt_ratio = None
    if beat_track_bpm:
        cands = [grid.bpm / 2, grid.bpm, grid.bpm * 2]
        near = min(cands, key=lambda c: abs(beat_track_bpm / c - 1))
        bt_ratio = beat_track_bpm / near
    comb_bpm = grid.bpm / cs["best_ratio"]
    off = comb_bpm / grid.bpm - 1
    warn = abs(off) > 0.01
    res = {"given_bpm": grid.bpm, "comb_bpm": r(comb_bpm, 3), "comb_off_pct": r(off * 100, 2),
           "beat_track_bpm": r(beat_track_bpm, 2), "beat_track_off_pct": r((bt_ratio - 1) * 100, 2) if bt_ratio else None,
           "warning": (f"스템의 템포가 준 bpm과 {off * 100:+.2f}% 다릅니다(16분 격자 빗살 맞춤 {comb_bpm:.2f} BPM). "
                       "bpm·first_downbeat_sec을 확인하세요.") if warn else None,
           "method": "comb_bpm: 16th-grid comb sum of the full-band onset flux, tempo ratio 0.97-1.03 (step 0.0005) "
                     "x phase; beat_track_bpm: librosa.feature.tempo (coarse, nearest of bpm/2, bpm, 2*bpm)"}
    return res, cs["phase_sec"]


# ---------------------------------------------------------------- drums

def _k_levels(y, sr, times, win=LEVEL_WIN_SEC):
    import numpy as np

    from .balance import K_OFFSET_DB, k_weight

    yk = k_weight(y, sr) ** 2
    c = np.concatenate([[0.0], np.cumsum(yk)])
    n = yk.size

    def lvl(t0):
        a = int(max(0, (t0 - 0.005) * sr))
        b = int(min(n, a + win * sr))
        if b <= a:
            return -120.0
        ms = (c[b] - c[a]) / (b - a)
        return K_OFFSET_DB + 10 * math.log10(ms) if ms > 0 else -120.0

    # stem reference: 99.5th percentile of 100 ms windows (hop 25 ms)
    starts = np.arange(0, max(1, n - int(win * sr)), int(0.025 * sr))
    ends = np.minimum(n, starts + int(win * sr))
    ms = (c[ends] - c[starts]) / np.maximum(1, ends - starts)
    top = float(K_OFFSET_DB + 10 * np.log10(np.percentile(ms[ms > 0], 99.5))) if np.any(ms > 0) else -120.0
    return [lvl(t) for t in times], top


def analyse_drums(path: Path, bpm: float, first: float, num: int, den: int, grid_kind: int, measure_offset: int,
                  sections: list[dict], min_conf: float, low_tom_layer: bool, phase_ms: float,
                  detectors: tuple = (), keep_before_start: bool = False) -> dict:
    """stem_drum_hits (module text). keep_before_start: keep the hits before the start too (their ticks lie before the
    start, measure 0 and lower with measure_offset 1; placements hold only ticks from 0); by default they are left out
    and counted in dropped.before_start."""
    import librosa
    import numpy as np

    y = _load(path, DRUM_SR)
    sr = DRUM_SR
    sp = Spec(y, sr)
    g = Grid(bpm, first, num, den, measure_offset)
    if first >= sp.t[-1]:
        raise EarError("BAD_ARGUMENT", "first_downbeat_sec가 스템 길이보다 깁니다.",
                       {"first_downbeat_sec": first, "duration_sec": r(float(sp.t[-1]), 3)})
    tempo, phase = tempo_check(y, sr, sp.flux(30, 16000), sp, g, phase_ms)
    g.phase = phase
    B = {k: _db(sp.band(*rg)) for k, rg in dict(low=(30, 150), lowmid=(80, 300), body=(150, 400),
                                                 noise=(1500, 5000), high=(6000, 16000), cym=(3000, 16000)).items()}
    hi_sel = sp.f >= 4000
    flat = librosa.feature.spectral_flatness(S=np.sqrt(sp.S[hi_sel]))[0] if hi_sel.any() else np.zeros(sp.S.shape[1])
    cen = librosa.feature.spectral_centroid(S=np.sqrt(sp.S), freq=sp.f)[0]
    top = {k: float(np.percentile(v, 99.5)) for k, v in B.items()}
    nfr = sp.S.shape[1]
    fps = sr / HOP
    hits: list[dict] = []

    def pre(env, i, w=6):
        return float(np.median(env[max(0, i - w - 3):max(1, i - 2)]))

    # low band: kick / tom
    pl = _peaks(sp.flux(30, 150), delta=0.08, wait=10)
    for k, i in enumerate(pl):
        stop = pl[k + 1] if k + 1 < len(pl) else nfr - 1
        dms, pk = _decay_ms(B["low"], i, stop, sr, HOP)
        lvl = B["low"][pk]
        jump = lvl - pre(B["low"], i)
        if lvl < top["low"] - 40 or jump < 4:
            continue
        fsel = (sp.f >= 35) & (sp.f <= 300)
        f0 = float(sp.f[fsel][np.argmax(sp.S[fsel, pk:pk + 12].mean(1))])
        if 80 <= f0 <= 300 and dms >= 150 and B["body"][pk] < lvl + 3:
            cls, conf, margin = "tom", ("medium" if dms >= 200 else "low"), (dms - 150) / 100
        else:
            cls = "kick"
            conf = "high" if (dms < 150 and jump >= 8) else ("medium" if jump >= 6 else "low")
            margin = (jump - 6) / 6
        hits.append(dict(sec=float(sp.t[pk]), band="low", cls=cls, conf=conf, margin=margin, band_db=float(lvl),
                         jump_db=float(jump), decay_ms=round(dms), f0_hz=round(f0), centroid_hz=round(float(cen[pk]))))
    # body + noise: snare / side stick
    pm = _peaks(sp.flux(150, 400) + sp.flux(1500, 5000), delta=0.08, wait=10)
    for k, i in enumerate(pm):
        stop = pm[k + 1] if k + 1 < len(pm) else nfr - 1
        dn, pk = _decay_ms(B["noise"], i, stop, sr, HOP)
        jb = B["body"][pk] - pre(B["body"], i)
        jn = B["noise"][pk] - pre(B["noise"], i)
        if B["noise"][pk] < top["noise"] - 40 or max(jb, jn) < 4:
            continue
        bn = B["body"][pk] - B["noise"][pk]
        if jn >= 5 and jb >= 3 and dn >= 50:
            cls, conf, margin = "snare", ("high" if (jn >= 8 and jb >= 5) else "medium"), (min(jn - 8, jb - 5)) / 6
        elif jn >= 4 and dn < 50 and (jb < 3 or bn < -6):
            cls, conf, margin = "side_stick", ("medium" if jn >= 7 else "low"), (jn - 7) / 6
        elif jn >= 4:
            cls, conf, margin = "snare", "low", (jn - 5) / 6
        else:
            continue
        hits.append(dict(sec=float(sp.t[pk]), band="mid", cls=cls, conf=conf, margin=margin,
                         band_db=float(B["noise"][pk]), body_db=float(B["body"][pk]), jump_db=float(max(jb, jn)),
                         jump_body=float(jb), jump_noise=float(jn), decay_ms=round(dn),
                         centroid_hz=round(float(cen[pk]))))
    # high band: crash / ride / hats
    phh = _peaks(sp.flux(6000, 16000), delta=0.05, wait=6)
    for k, i in enumerate(phh):
        stop = phh[k + 1] if k + 1 < len(phh) else nfr - 1
        dh, pk = _decay_ms(B["high"], i, min(stop, i + int(2.5 * fps)), sr, HOP)
        dc, _ = _decay_ms(B["cym"], i, i + int(3.0 * fps), sr, HOP)
        jh = B["high"][pk] - pre(B["high"], i)
        jc = B["cym"][pk] - pre(B["cym"], i)
        if B["high"][pk] < top["high"] - 40 or jh < 3:
            continue
        if dc >= 450 and jc >= 9:
            cls, conf, margin = "crash", ("high" if (dc >= 800 and jc >= 12) else "medium"), (jc - 12) / 6
        elif dc >= 450 and jc >= 4 and flat[pk] < 0.2:
            cls, conf, margin = "ride", "low", 0.0
        elif dh < 120:
            cls, conf, margin = "closed_hat", ("high" if jh >= 6 else "medium"), (jh - 6) / 6
        elif dh < 450:
            cls, conf, margin = "open_hat", ("medium" if jh >= 6 else "low"), (jh - 6) / 6
        elif jh >= 9:
            # 6-16k rings >= 450 ms after a big jump but the 3-16k band fell fast
            # (a crash on top of a snare, whose 3-6k noise decays first) -> crash
            cls, conf, margin = "crash", "medium", (jh - 12) / 6
        else:
            cls, conf, margin = "unknown", "low", -1.0
        hits.append(dict(sec=float(sp.t[pk]), band="high", cls=cls, conf=conf, margin=margin,
                         band_db=float(B["high"][pk]), jump_db=float(jh), jump_cym=float(jc), decay_ms=round(dh),
                         cym_decay_ms=round(dc), flatness=round(float(flat[pk]), 3),
                         centroid_hz=round(float(cen[pk]))))
    for h in hits:
        h["tick_f"] = g.sec2tick(h["sec"])
        h["measure"] = g.measure_of(h["tick_f"])
    # automatic sections for the ghost rule when none are given: blocks of 8 measures
    rule_secs = sections or [{"name": f"m{a}-{a + 7}", "from_measure": a, "to_measure": a + 7}
                             for a in range((g.offset - 1) // 8 * 8 + 1, max([h["measure"] for h in hits] + [1]) + 8, 8)]
    for h in hits:
        h["section"] = section_of(rule_secs, h["measure"])

    # cross-band clean-up
    def near(arr, s, w=0.025):
        return len(arr) and float(np.min(np.abs(arr - s))) <= w

    kicks = np.array(sorted(h["sec"] for h in hits if h["cls"] == "kick" and h["f0_hz"] < 120))
    msec = np.array(sorted(h["sec"] for h in hits if h["band"] == "mid" and h["jump_body"] >= 6))
    for h in hits:
        if h["cls"] == "kick" and h["f0_hz"] >= 120 and near(msec, h["sec"]):
            h["drop"] = "snare_body_in_low_band"
    for s in rule_secs:
        sn = [h["band_db"] for h in hits if h["cls"] == "snare" and h["section"] == s["name"] and not near(kicks, h["sec"])]
        if not sn:
            sn = [h["band_db"] for h in hits if h["cls"] == "snare" and h["section"] == s["name"]]
        if len(sn) >= 2:
            ref = float(np.percentile(sn, 90))
            for h in hits:
                if h["section"] != s["name"] or h.get("drop"):
                    continue
                if h["band"] == "mid" and near(kicks, h["sec"]) and h["band_db"] < ref - 6:
                    h["drop"] = "kick_click_in_mid_band"
                elif h["cls"] == "snare" and h["band_db"] < ref - 10:
                    h["cls"] = "ghost"
                    if h["conf"] == "high":
                        h["conf"] = "medium"
    for h in hits:
        if h.get("drop"):
            continue
        if (h["band"] == "mid" and near(kicks, h["sec"]) and h["cls"] in ("snare", "ghost", "side_stick")
                and h["band_db"] < top["noise"] - 15 and h["jump_noise"] < h["jump_body"] - 8):
            h["drop"] = "kick_click_in_mid_band"
        if h["band"] == "high" and near(kicks, h["sec"]) and h["cls"] == "closed_hat" and h["band_db"] < top["high"] - 18:
            h["drop"] = "kick_click_in_high_band"
    snr = np.array(sorted(h["sec"] for h in hits if h["cls"] == "snare" and not h.get("drop")))
    for h in hits:
        if h["band"] == "high" and h["cls"] == "open_hat" and not h.get("drop") and near(snr, h["sec"]):
            h["drop"] = "snare_wires_in_high_band"
    dropped = Counter(h["drop"] for h in hits if h.get("drop"))
    hits = [h for h in hits if not h.get("drop")]
    for h in hits:
        if h["cls"] == "tom":
            h["cls"] = "low_tom" if h["f0_hz"] < 110 else ("mid_tom" if h["f0_hz"] < 170 else "high_tom")
    first_tick, n_before = None, 0           # the earliest tick a hit may get (None = no limit)
    if not keep_before_start:
        first_tick = g.tick0
        n_all = len(hits)
        hits = [h for h in hits if h["tick_f"] >= first_tick - 12]
        n_before = n_all - len(hits)
    hits.sort(key=lambda h: h["sec"])
    # quantise
    for h in hits:
        if grid_kind == 32:
            q, gname = quant(h["tick_f"], 12), "32nd"
        else:
            q, gname = quant(h["tick_f"], 24), "16th"
            if abs(h["tick_f"] - q) > 7:
                q, gname = quant(h["tick_f"], 12), "32nd"
        h["tick"], h["grid"] = q if first_tick is None else max(first_tick, q), gname
    seen = {}
    for h in hits:
        key = (h["cls"], h["tick"])
        if key in seen:
            q = quant(h["tick_f"], 12)
            if (h["cls"], q) not in seen and (first_tick is None or q >= first_tick):
                h["tick"], h["grid"] = q, "32nd"
            else:
                h["dup"] = True
        seen[(h["cls"], h["tick"])] = h
    n_dup = sum(1 for h in hits if h.get("dup"))
    hits = [h for h in hits if not h.get("dup")]
    # levels
    lv, stem_top = _k_levels(y, sr, [h["sec"] for h in hits])
    secs = np.array([h["sec"] for h in hits])
    groups = [GROUP[h["cls"]] for h in hits]
    for i, h in enumerate(hits):
        close = np.where(np.abs(secs - h["sec"]) <= 0.030)[0]
        h["isolated"] = all(groups[j] == groups[i] for j in close)
        h["full_db"] = lv[i] - stem_top
    off_by_cls: dict[str, list[float]] = defaultdict(list)
    off_by_band: dict[str, list[float]] = defaultdict(list)
    btop = {"low": top["low"], "mid": top["noise"], "high": top["high"]}
    for h in hits:
        h["band_rel"] = h["band_db"] - btop[h["band"]]
        if h["isolated"]:
            off_by_cls[h["cls"]].append(h["full_db"] - h["band_rel"])
            off_by_band[h["band"]].append(h["full_db"] - h["band_rel"])
    for h in hits:
        if h["isolated"]:
            h["level_db"], h["level_source"] = h["full_db"], "full"
        else:
            o = off_by_cls.get(h["cls"]) or off_by_band.get(h["band"])
            if o:
                h["level_db"], h["level_source"] = min(h["full_db"], h["band_rel"] + float(np.median(o))), "band_est"
            else:
                h["level_db"], h["level_source"] = h["full_db"], "full_overlapped"
    iso_k = [h["level_db"] for h in hits if h["cls"] == "kick" and h["isolated"]]
    any_k = [h["level_db"] for h in hits if h["cls"] == "kick"]
    kick_ref = float(np.percentile(iso_k or any_k, 90)) if (iso_k or any_k) else 0.0
    kick_ref_src = "isolated_kicks_p90" if iso_k else ("kicks_p90" if any_k else "stem_top(no kicks)")
    keys = key_by_id()
    clsref = defaultdict(list)
    for h in hits:
        clsref[(h["section"], h["cls"])].append(h["band_db"])
    out_hits = []
    for h in hits:
        p, m, b, tib = g.pos(h["tick"])
        conf = max(0.05, min(1.0, CONF_VALUE[h["conf"]] + 0.1 * max(-1.0, min(1.0, h["margin"]))))
        rel_kick = h["level_db"] - kick_ref
        kid = CLASS_KEY_ID.get(h["cls"])
        key = keys.get(kid) if kid else None
        vel, capped = velocity_for(key, rel_kick) if key else (None, False)
        o = {"pos": p, "tick": h["tick"], "measure": m, "beat": b, "tick_in_beat": tib,
             "section": section_of(sections, m) if sections else None,
             "class": h["cls"], "confidence": r(conf, 2), "confidence_label": h["conf"],
             "sec": r(h["sec"], 3), "grid": h["grid"], "grid_error_ticks": r(h["tick_f"] - h["tick"], 1),
             "level_db": r(h["level_db"], 1), "level_source": h["level_source"], "rel_kick_db": r(rel_kick, 1),
             "rel_db_class": r(h["band_db"] - float(np.percentile(clsref[(h["section"], h["cls"])], 90)), 1),
             "band": h["band"], "jump_db": r(h["jump_db"], 1), "decay_ms": h["decay_ms"],
             "centroid_hz": h["centroid_hz"],
             "key": key["key"] if key else None, "key_name": key["name_en"] if key else None,
             "velocity": vel, "velocity_capped": capped}
        if "f0_hz" in h:
            o["f0_hz"] = h["f0_hz"]
        if "flatness" in h:
            o["flatness"] = h["flatness"]
        out_hits.append(o)
    out_hits, det_info = _drum_detectors(path, hits, out_hits, keys, kick_ref, detectors, min_conf)
    total_before_conf = len(out_hits)
    out_hits = [h for h in out_hits if h["confidence"] >= min_conf]
    # placements (score_put_notes notes for a drum-27 track, melody part)
    pd_ = {}
    for h in out_hits:
        if h["key"] is None or h["tick"] < 0:
            continue
        if not _placeable(h):
            continue
        k = (h["tick"], h["key"])
        if k not in pd_ or pd_[k]["vel"] < h["velocity"]:
            pd_[k] = {"tick": h["tick"], "len": 24, "pitch": h["key"], "vel": h["velocity"], "pos": h["pos"],
                      "class": h["class"], "confidence": h["confidence"]}
    layered = 0
    if low_tom_layer:
        lt = keys["low_tom"]["key"]
        for h in out_hits:
            if (h["class"] == "kick" and h["tick"] >= 0 and h["tick_in_beat"] == 0 and h["beat"] in (1, 3)
                    and (h["tick"], lt) not in pd_):
                pd_[(h["tick"], lt)] = {"tick": h["tick"], "len": 24, "pitch": lt, "vel": 9, "pos": h["pos"],
                                        "class": "low_tom_layer", "confidence": h["confidence"]}
                layered += 1
    placements = sorted(pd_.values(), key=lambda x: (x["tick"], x["pitch"]))
    # shaker texture beats
    hb = B["high"]
    hi_on = np.array([h["sec"] for h in out_hits if h["band"] == "high"])
    shaker = []
    first_m = g.first_recorded
    last_m = max([h["measure"] for h in out_hits] + [first_m])
    for m in range(first_m, last_m + 1):
        for bt in range(num):
            t0 = g.tick2sec((m - 1) * g.tpm + bt * g.beat_ticks)
            t1 = g.tick2sec((m - 1) * g.tpm + (bt + 1) * g.beat_ticks)
            a, b = sp.fr(t0), sp.fr(t1)
            seg = hb[a:b]
            if len(seg) < 4:
                continue
            n_on = int(((hi_on >= t0) & (hi_on < t1)).sum())
            dip = float(np.percentile(seg, 90) - np.percentile(seg, 5))
            fl = float(np.median(flat[a:b]))
            lvl = float(np.percentile(seg, 90) - top["high"])
            if n_on >= 4 and dip < 10 and fl >= 0.25 and lvl > -35:
                shaker.append({"measure": m, "beat": bt + 1, "high_onsets": n_on, "flatness": r(fl, 3)})
    counts = dict(Counter(h["class"] for h in out_hits))
    by_section = []
    for s in sections:
        hs = [h for h in out_hits if s["from_measure"] <= h["measure"] <= s["to_measure"]]
        by_section.append({**s, "counts": dict(Counter(h["class"] for h in hs)), "hits": len(hs)})
    crashes = [{"pos": h["pos"], "tick": h["tick"], "measure": h["measure"], "beat": h["beat"],
                "confidence": h["confidence"], "rel_kick_db": h["rel_kick_db"], "section": h["section"],
                "pickup": h["beat"] == num and num > 1} for h in out_hits if h["class"] == "crash"]
    return {"grid": {"bpm": bpm, "first_downbeat_sec": first, "phase_sec": r(phase, 3),
                     "time_signature": f"{num}/{den}", "ticks_per_measure": g.tpm, "measure_offset": measure_offset,
                     "grid": grid_kind, "phase_search_ms": phase_ms, **g.outside()},
            "tempo_check": tempo, "levels": {"stem_top_k_db": r(stem_top, 1), "kick_ref_db": r(kick_ref, 1),
                                              "kick_ref_source": kick_ref_src, "window_sec": LEVEL_WIN_SEC},
            "counts": counts, "sections": by_section, "crashes": crashes, "hits": out_hits,
            "placements": placements, "placements_note": "score_put_notes notes for a drum (27) track, part melody "
                                                         "(pitch = key, len 24); low-confidence quiet hits left out",
            "low_tom_layer_added": layered, "shaker_beats": shaker,
            "dropped": {**dict(dropped), "before_start": n_before, "duplicate_on_grid": n_dup,
                        "below_min_confidence": total_before_conf - len(out_hits)},
            "detectors": det_info, "notes": DRUM_NOTES}


# ---------------------------------------------------------------- bass

# Bass notes under the voicing threshold (_weak_bass_notes). pYIN's voicing probability falls with whatever sounds beside
# a note, so a loud, steady tone can stay under the threshold although the signal repeats clearly at its pitch.
WEAK_LEVEL_DB = 12.0       # only frames this near the stem's top level (99.5th percentile)
WEAK_MIN_MS = 105          # a shorter piece is no note of its own (9 frames of 11.6 ms): slides and note ends are that
                           # short; one frame less already writes some of them as notes
WEAK_PERIOD = 0.70         # the strength of the period in the signal that confirms one (1 = repeats exactly)
WEAK_PARTIAL_DB = 8.0      # ... and how far its second or third partial stands clear (detect.partial_stand): the falling tone
                           # of a drum repeats too, but has no overtone there
WEAK_SAME = 0.8            # semitones: pYIN's guess has moved to another pitch
WEAK_TOUCH = 2             # frames between two pieces that still touch


def _weak_bass_notes(y, guess, vp, t, hop, sr, env, onset, top, tracked) -> list[dict]:
    """The second look at what the voicing threshold leaves out: the tracked notes and the ones found here, by time.

    guess: pYIN's best pitch (MIDI) for every frame, also where it calls the frame unvoiced. Candidates are the runs of
    loud frames outside the tracked notes in which the guess holds one pitch; an onset ends a run. One that is long enough
    is a note when the signal itself repeats at that pitch class (detect._period_pitch, whose octave it takes), an
    overtone of that pitch stands clear, and something begins there: another pitch than the note it touches, or an onset.
    A shorter one that runs into a tracked note of its pitch is that note's beginning, so the note starts there and keeps
    the tracker's start in ``tracked_t0``. Notes found here carry ``weak``."""
    import numpy as np

    n = len(env)
    minf = max(2, int(WEAK_MIN_MS / 1000 * sr / hop))
    free = env >= top - WEAK_LEVEL_DB
    frame = lambda s: int(round(s * sr / hop))           # noqa: E731
    notes, found = sorted((dict(x) for x in tracked), key=lambda x: x["t0"]), []
    for x in notes:
        free[frame(x["t0"]):frame(x["t1"])] = False
    begins = [frame(x["t0"]) for x in notes]
    low = detect.low_rate(y)
    i = 0
    while i < n:
        p = float(np.median(guess[i:i + minf]))
        if not free[i] or abs(guess[i] - p) >= WEAK_SAME:
            i += 1
            continue
        st, i = i, i + 1
        while i < n and free[i] and not (onset[i] and i - st >= minf):
            if np.all(np.abs(guess[i:i + minf] - p) >= WEAK_SAME):
                break
            i += 1
        seg, end = guess[st:i], min(i, n - 1)
        p = float(np.median(seg))
        if i - st < minf:
            k = bisect.bisect_left(begins, st)
            if k < len(notes) and begins[k] - end <= WEAK_TOUCH and abs(notes[k]["pitch"] - p) < WEAK_SAME:
                notes[k].update(t0=float(t[st]), tracked_t0=notes[k].get("tracked_t0", notes[k]["t0"]))
            continue
        a = int(round(t[st] * detect.B_SR))
        f, ac = detect._period_pitch(low[a + 20:a + int(round(detect.B_SR * min(.13, t[end] - t[st])))])
        if (ac < WEAK_PERIOD or abs((f - p + 6) % 12 - 6) >= WEAK_SAME
                or detect.partial_stand(low, float(t[st]), float(t[end]), f) < WEAK_PARTIAL_DB):
            continue
        pitch = int(round(f))
        found.append(dict(t0=float(t[st]), t1=float(t[end]), pitch=pitch, peak_db=float(env[st:st + 10].max() - top),
                          stable=float(np.mean(np.abs(seg - p) < 0.5)), voiced=float(np.mean(vp[st:i])),
                          octave_jump=float(np.mean(np.abs(np.abs(seg - pitch) - 12) < 0.6)),
                          onset=bool(onset[max(0, st - 1):st + 2].any()), weak=True))
    out: list[dict] = []
    for x in sorted(notes + found, key=lambda x: x["t0"]):
        b = out[-1] if out else None
        if (x.get("weak") and not x["onset"] and b is not None and b["pitch"] == x["pitch"]
                and frame(x["t0"]) - frame(b["t1"]) <= WEAK_TOUCH):
            continue                                     # the end of the note before it
        out.append(x)
    return out


def _bass_notes_raw(y, sr, f0, vp, t, hop, fmin_band, fmax_band, min_ms=60, vthr=0.25, floor_db=45, guess=None):
    """The notes of pYIN's voiced frames (f0, probability >= vthr). guess: its best frequency in every frame; with it
    the frames under the threshold get a second look (_weak_bass_notes)."""
    import librosa
    import numpy as np

    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop)) ** 2
    f = librosa.fft_frequencies(sr=sr, n_fft=2048)
    sel = (f >= fmin_band) & (f <= fmax_band)
    env = _db(S[sel].sum(0))
    n = min(len(env), len(f0))
    env, f0, vp = env[:n], f0[:n], vp[:n]
    L = _db(S[sel])
    fl = np.maximum(0, np.diff(L, axis=1, prepend=L[:, :1])).mean(0)[:n]
    on = librosa.util.peak_pick(fl / (np.percentile(fl, 99.5) + 1e-9), pre_max=3, post_max=3, pre_avg=10,
                                post_avg=10, delta=0.07, wait=6)
    onset = np.zeros(n, bool)
    onset[on] = True
    midi = np.where(np.isfinite(f0) & (vp >= vthr), librosa.hz_to_midi(np.nan_to_num(f0, nan=1.0)), np.nan)
    top = np.percentile(env, 99.5)
    notes = []
    i = 0
    minf = max(2, int(min_ms / 1000 * sr / hop))
    while i < n:
        if np.isnan(midi[i]) or env[i] < top - floor_db:
            i += 1
            continue
        w = midi[i:i + minf + 1]
        if not np.any(np.isfinite(w)):
            i += 1
            continue
        p = int(round(np.nanmedian(w)))
        st = i
        for k in range(i, max(-1, i - 16), -1):
            if onset[k]:
                st = k
                break
        k = st
        while k > 0 and st - k < 25 and env[k - 1] < env[k] - 0.2:
            k -= 1
        st = k
        pk = env[st:st + 10].max()
        j = i + 1
        miss = 0
        while j < n:
            if onset[j] and j - st > minf:
                break
            if env[j] < pk - 12:
                break
            if np.isnan(midi[j]):
                miss += 1
                if miss > minf:
                    break
            else:
                miss = 0
                nxt = midi[j:j + minf]
                if abs(midi[j] - p) >= 0.8 and np.all(np.abs(nxt[np.isfinite(nxt)] - p) >= 0.8):
                    break
            j += 1
        if j - st >= minf:
            seg = midi[st:j]
            seg = seg[np.isfinite(seg)]
            if len(seg):
                pp = int(round(np.median(seg)))
                notes.append(dict(t0=float(t[st]), t1=float(t[min(j, n - 1)]), pitch=pp, peak_db=float(pk - top),
                                  stable=float(np.mean(np.abs(seg - pp) < 0.5)), voiced=float(np.mean(vp[st:j])),
                                  octave_jump=float(np.mean(np.abs(np.abs(seg - pp) - 12) < 0.6)), onset=bool(onset[st])))
        i = max(j, i + 1)
    if guess is None:
        return notes
    return _weak_bass_notes(y, librosa.hz_to_midi(guess[:n]), vp, t, hop, sr, env, onset, top, notes)


def _placeable(h) -> bool:
    """Placements leave out quiet low-confidence hits; a crash the crash detector wrote stays in: its strength was
    measured against the song's clear crashes (crash_db) and is in its velocity, while rel_db_class is the level of
    the hat it was or of the hit it was added on, within that hit's own class."""
    if h.get("detector") == "crash":
        return True
    return not (h["rel_db_class"] < -14 or (h["confidence_label"] == "low" and h["rel_db_class"] < -8))


def _drum_detectors(path, hits, out_hits, keys, kick_ref, detectors, min_conf=0.0):
    """The optional drum detectors (detect.py): verdicts for every hit (the signs, also when off), applied to the
    hits only for the detectors switched on. hits and out_hits are parallel lists. min_conf: the caller leaves out the
    hits under it afterwards."""
    on = [d for d in detectors if d in detect.DRUM_DETECTORS]
    feat = detect.drum_features(path)
    odd = [int(round(h["tick_f"] / 24)) % 2 == 1 for h in hits]          # nearest 16th is off the eighths
    verd = detect.drum_verdicts(feat, [(h["sec"], o["class"], od) for h, o, od in zip(hits, out_hits, odd)])
    would = {"hats": Counter(verd["hats"][i] for i in range(len(out_hits)) if verd["hats"][i]),
             "crash": len(_new_crash_hits(hits, out_hits, verd))}
    changes = {"hats": Counter(), "crash": Counter()}
    for i, o in enumerate(out_hits):          # the verdicts travel with the hit (other tools apply them themselves)
        w = {k: verd[k][i] for k in ("hats", "crash", "hats_on_eighth", "hats_off_eighth") if verd[k][i]}
        if verd["crash_at"][i] is not None:
            w["crash_at"] = round(verd["crash_at"][i], 3)
        if verd["crash"][i] or verd["crash_at"][i] is not None:
            w["crash_db"] = verd["crash_db"][i]
        if w:
            o["would"] = w
    kept = []
    for i, o in enumerate(out_hits):
        new = detect.combine(verd, o["class"], i, on)
        if new is None or new == o["class"]:
            kept.append(o)
            continue
        by = "crash" if new == "crash" and "crash" in on and verd["crash"][i] else "hats"
        if new == "drop":
            changes[by]["removed"] += 1
            continue
        changes[by][f"{o['class']}->{new}"] += 1
        key = keys.get(CLASS_KEY_ID[new])
        vel, capped = velocity_for(key, o["rel_kick_db"]) if key else (None, False)
        if by == "crash" and key:
            # the hit's level window also holds the drums under it: the crash's strength is its own cymbal level
            # against the song's clear crashes, which sit at the key's suggested velocity
            full = int(key.get("suggested_vel") or drum_table().get("velocity_max", 15))
            vel, capped = max(1, detect.crash_velocity(full, verd["crash_db"][i])), False
            o["crash_db"] = verd["crash_db"][i]
        o.update({"class": new, "key": key["key"] if key else None, "key_name": key["name_en"] if key else None,
                  "velocity": vel, "velocity_capped": capped, "detector": by})
        kept.append(o)
    if "crash" in on and any(a is not None for a in verd["crash_at"]):
        kept = _late_wash_crashes(hits, out_hits, kept, verd, keys, changes, min_conf)
    n_closed = sum(1 for o in out_hits if o["class"] == "closed_hat")
    n_crash = sum(1 for o in out_hits if o["class"] == "crash")
    usable = feat["stereo"] == "stereo"
    info = {"on": on, "stereo": feat["stereo"], "stereo_width_db": feat["width_db"],
            "hats": {"ran": "hats" in on and usable, "changed": dict(changes["hats"]),
                     "would_change": dict(would["hats"]),
                     "sign": usable and "hats" not in on and detect.sign(sum(would["hats"].values()), n_closed)},
            "crash": {"ran": "crash" in on and usable, "changed": dict(changes["crash"]),
                      "would_add": would["crash"],
                      "sign": usable and "crash" not in on and would["crash"] >= 4 and would["crash"] > n_crash}}
    if on and not usable:
        info["skipped"] = ("모노이거나 좌우 폭이 좁은 스템이라 좌우 차이를 쓰는 검출기를 돌리지 않았습니다"
                           f"(폭 {feat['width_db']} dB)." if feat["width_db"] is not None else
                           "모노 스템이라 좌우 차이를 쓰는 검출기를 돌리지 않았습니다.")
    return kept, info


LATE_MATCH_SEC = 0.001     # crash_at names a hit's second; a caller that rounds otherwise still finds it
CAP_CLASSES = ("snare", "kick")    # the hits a moved crash must not cover (its velocity cap)


def _target_rank(cls) -> tuple:
    """Ties between hits at one second: a crash already there first, then a snare or kick, then the rest (by name, so
    the order of the list never decides)."""
    return (cls != "crash", cls not in CAP_CLASSES, str(cls))


def _crash_at_index(hits, out_hits, at):
    """The hit a late-wash crash goes on: crash_at is that hit's second. Among the hits within LATE_MATCH_SEC of it a
    crash first, then a snare or kick, then the rest; with none that close, the nearest hit within
    detect.LATE_HIT_SEC; with none, None."""
    d = {j: abs(hits[j]["sec"] - at) for j in range(len(hits))}
    near = [j for j, x in d.items() if x <= detect.LATE_HIT_SEC]
    if not near:
        return None
    return min(near, key=lambda j: (d[j] > LATE_MATCH_SEC, d[j] if d[j] > LATE_MATCH_SEC else 0.0,
                                    _target_rank(out_hits[j]["class"]), d[j], j))


def _new_crash_hits(hits, out_hits, verd) -> set:
    """The ticks where `crash` on would add a crash, one per tick: the ticks of the candidates promoted on their own
    tick and of the hits a late wash goes to, less the ticks a crash the default found is already on. Counted for
    would_add and the suggestion."""
    ticks = {out_hits[i].get("tick") for i, v in enumerate(verd["crash"]) if v}
    for at in verd["crash_at"]:
        if at is None:
            continue
        m = _crash_at_index(hits, out_hits, at)
        if m is not None:
            ticks.add(out_hits[m].get("tick"))
    return ticks - {o.get("tick") for o in out_hits if o["class"] == "crash"}


def _late_wash_crashes(hits, out_hits, kept, verd, keys, changes, min_conf=0.0):
    """A candidate whose wash begins later, at another hit (verd["crash_at"]): the candidate stays, and a crash goes
    on that hit's tick at the wash's strength. Where a snare or kick is on that tick, every wash that adds a crash
    there is capped at the quietest crash the default would write at their levels (velocity_for at their
    rel_kick_db), so it covers none of them more than such a crash would; on any other tick (a hat, ride, ghost, side
    stick, tom or a dropped hit) the crash keeps the wash's own velocity. A snare or kick that placements leave out
    (_placeable) or that is under min_conf caps nothing: it will not sound. One crash per tick: where another late wash
    already added one, it takes the louder of the two capped velocities; a crash that was there before (found by the
    default or a promoted candidate) takes the louder of its velocity and the wash's, and nothing is added. The
    result does not depend on the order of the washes. A new crash takes the position, confidence and level fields
    of the hit it goes on (crash_from = the candidate's pos)."""
    key = keys.get(CLASS_KEY_ID["crash"])
    if not key:
        return kept
    full = int(key.get("suggested_vel") or drum_table().get("velocity_max", 15))
    before = {o["tick"] for o in kept if o["class"] == "crash"}        # default or promoted, before any late wash
    for i, at in enumerate(verd["crash_at"]):
        if at is None:
            continue
        m = _crash_at_index(hits, out_hits, at)
        if m is None:
            continue
        vel = max(1, detect.crash_velocity(full, verd["crash_db"][i]))
        there = out_hits[m]
        caps = [velocity_for(key, o["rel_kick_db"])[0] for o in kept
                if o["class"] in CAP_CLASSES and o["tick"] == there["tick"] and o.get("rel_kick_db") is not None
                and o["confidence"] >= min_conf and _placeable(o)]
        if caps and there["tick"] not in before:
            vel = min(vel, min(caps))
        same = [o for o in kept if o["class"] == "crash" and o["tick"] == there["tick"]]
        if same:
            same[0]["velocity"] = max(same[0]["velocity"] or 0, vel)
            changes["crash"]["late_wash_on_crash"] += 1
            continue
        o = {k: v for k, v in there.items() if k != "would"}
        o.update({"class": "crash", "key": key["key"], "key_name": key["name_en"], "velocity": vel,
                  "velocity_capped": False, "detector": "crash", "crash_db": verd["crash_db"][i],
                  "crash_from": out_hits[i]["pos"]})
        kept.append(o)
        changes["crash"]["late_wash->crash"] += 1
    return sorted(kept, key=lambda o: o["sec"])


def _octave_check(Sb, fb, tb, note, interp: bool = False) -> tuple[bool, list[str]]:
    """Spectral octave-ambiguity flags for one note (STFT power Sb with bins fb, frame times tb)."""
    import librosa
    import numpy as np

    a = int(np.searchsorted(tb, note["t0"] + 0.03))
    b = max(a + 1, int(np.searchsorted(tb, min(note["t1"], note["t0"] + 0.5))))
    col = Sb[:, a:b].mean(1)
    f0 = float(librosa.midi_to_hz(note["pitch"]))

    def e(fc):
        if interp:            # bass-octave detector: an empty band (B0 at this resolution) is interpolated
            return detect.band_power_db(col, fb, fc)
        sel = (fb >= fc * 2 ** (-0.6 / 12)) & (fb <= fc * 2 ** (0.6 / 12))
        return float(10 * np.log10(col[sel].sum() + 1e-12)) if sel.any() else -120.0

    reasons = []
    if note.get("octave_jump", 0) >= 0.15:
        reasons.append("pyin_octave_jumps")
    e1, e2, eh = e(f0), e(2 * f0), e(f0 / 2)
    if e1 < e2 - 10:
        reasons.append("weak_fundamental")
    if f0 / 2 >= 20 and eh > e1 - 6:
        reasons.append("sub_octave_energy")
    return bool(reasons), reasons


def _bass_track(y, sr: int, range_low: int, range_high: int, second_look: bool = True, path: Path | None = None) -> dict:
    """pYIN over the bass range, the raw notes (seconds, before any grid or merge) and the STFT the octave check
    reads. Shared by stem_bass_notes and bass_notes_sec. ``path``: the file of which y is the whole at sr."""
    import librosa
    import numpy as np

    fmin = max(25.0, float(librosa.midi_to_hz(range_low - 0.5)))
    fmax = min(sr / 4, float(librosa.midi_to_hz(range_high + 0.5)))

    def pitches():
        return librosa.pyin(y, fmin=fmin, fmax=fmax, sr=sr, frame_length=2048, hop_length=256, fill_na=None)

    guess, voiced, vp = pitches() if path is None else io.kept([path], ("pyin", sr, fmin, fmax, 256, None), pitches)
    f0 = np.where(voiced, guess, np.nan)
    t = librosa.frames_to_time(np.arange(len(f0)), sr=sr, hop_length=256)
    raw = _bass_notes_raw(y, sr, f0, vp, t, 256, fmin, max(fmax, 500.0), guess=guess if second_look else None)
    Sb = np.abs(librosa.stft(y, n_fft=8192, hop_length=256)) ** 2
    fb = librosa.fft_frequencies(sr=sr, n_fft=8192)
    tb = librosa.frames_to_time(np.arange(Sb.shape[1]), sr=sr, hop_length=256)
    return {"fmin": fmin, "fmax": fmax, "f0": f0, "vp": vp, "raw": raw, "Sb": Sb, "fb": fb, "tb": tb}


def _bass_conf_label(x: dict) -> str:
    if x.get("weak"):
        return "low"
    return ("high" if (x["stable"] >= 0.8 and x["voiced"] >= 0.5 and x["peak_db"] > -25)
            else ("medium" if x["stable"] >= 0.6 else "low"))


def bass_notes_sec(path, range_low: int = 23, range_high: int = 71) -> dict:
    """Public entry point for other components (punchstrip-draft): the bass notes of a stem in SECONDS, straight from
    pYIN, before stem_bass_notes places them on a grid and merges touching same-pitch notes (that merge also joins a
    re-struck repeated note, e.g. an eighth-note bass line; the caller decides about repeats itself).
    -> {"notes": [{t0, t1, pitch, peak_db, stable, voiced, onset, confidence, conf_label, octave_ambiguous,
    octave_reasons}], "frames": {"hop_s", "voiced": [0/1 per frame: pitched with voicing prob >= 0.25]},
    "pyin": {fmin_hz, fmax_hz, range_low, range_high}}. Notes outside range_low..range_high (MIDI) are left out.
    What the second look (_weak_bass_notes) adds is marked: a note of its own has ``second_look`` (conf_label "low", outside
    the voiced frames), a tracked note that it starts earlier has the tracker's start in ``tracked_t0``.
    When left and right cancel in the channel average that pYIN reads, also "stereo" (stereo.open_block), whose
    ``unresolved_sec`` names the seconds: the notes are the same with and without it."""
    import numpy as np

    from .stereo import open_block

    y = _load(Path(path), BASS_SR)
    sr = BASS_SR
    lo, hi = int(range_low), int(range_high)
    tr = _bass_track(y, sr, lo, hi, path=Path(path))
    out = []
    for x in tr["raw"]:
        if not lo <= x["pitch"] <= hi:
            continue
        lab = _bass_conf_label(x)
        conf = CONF_VALUE[lab] + 0.1 * max(-1.0, min(1.0, (x["stable"] - 0.8) * 5))
        amb, why = _octave_check(tr["Sb"], tr["fb"], tr["tb"], x)
        out.append({"t0": round(x["t0"], 4), "t1": round(x["t1"], 4), "pitch": int(x["pitch"]),
                    "peak_db": round(x["peak_db"], 2), "stable": round(x["stable"], 3), "voiced": round(x["voiced"], 3),
                    "onset": bool(x["onset"]), "confidence": round(max(0.05, min(1.0, conf)), 2),
                    "conf_label": lab, "octave_ambiguous": bool(amb), "octave_reasons": why,
                    **({"second_look": True} if x.get("weak") else {}),
                    **({"tracked_t0": round(x["tracked_t0"], 4)} if "tracked_t0" in x else {})})
    voiced = np.isfinite(tr["f0"]) & (tr["vp"] >= 0.25)
    blk = open_block(Path(path), lo, hi + 12)       # an octave above the highest note, as in stem_bass_notes
    return {"notes": out, "frames": {"hop_s": 256 / sr, "voiced": voiced.astype(int).tolist()},
            "pyin": {"fmin_hz": round(tr["fmin"], 2), "fmax_hz": round(tr["fmax"], 2), "range_low": lo,
                     "range_high": hi}, **({"stereo": blk} if blk else {})}


def measure_roots(notes: list[dict], tpm: int) -> list[dict]:
    """Per-measure root guesses: pitch classes weighted by the note's duration INSIDE the measure x amplitude, x2 for
    a note that sounds on the downbeat (struck there or held through it), x1.5 for the lowest pitch sounding in the
    measure. A held note counts in every measure it sounds in, not only in the one it starts in: otherwise
    a bar under a held note has no root and the next bar goes to a short later note."""
    by_m: dict[int, list[tuple[dict, int, bool]]] = defaultdict(list)
    for n in notes:
        t0, t1 = n["tick"], n["tick"] + max(1, n["len"])
        m0, m1 = t0 // tpm + 1, (t1 - 1) // tpm + 1
        for m in range(m0, m1 + 1):
            a, b = max(t0, (m - 1) * tpm), min(t1, m * tpm)
            if b > a:
                by_m[m].append((n, b - a, t0 <= (m - 1) * tpm < t1))
    roots = []
    for m in sorted(by_m):
        xs = by_m[m]
        low = min((n for n, _, _ in xs), key=lambda n: n["pitch"])
        w = Counter()
        for n, dur, on_down in xs:
            f = (2.0 if on_down else 1.0) * (1.5 if n["pitch"] == low["pitch"] else 1.0)
            w[n["pitch"] % 12] += max(12, dur) * 10 ** (n["strength_db"] / 20) * f
        tot = sum(w.values())
        pc, top_w = w.most_common(1)[0]
        roots.append({"measure": m, "root": io.PITCH_NAMES[pc], "root_pc": pc, "share": r(top_w / tot, 2),
                      "lowest": low["name"], "lowest_pitch": low["pitch"], "notes": len(xs),
                      "held_in": sum(1 for n, _, _ in xs if n["tick"] < (m - 1) * tpm),
                      "pitch_classes": {io.PITCH_NAMES[k]: r(v / tot, 2) for k, v in w.most_common(4)}})
    return roots


def bass_detect(path, cells, notes) -> dict:
    """Public entry point for other components (punchstrip-draft): the signal tests of the bass detectors
    (detect.py) on the consumer's own grid. cells: [[t, cell_sec]] (every grid cell), notes: [[t0, t1, pitch]] (the
    consumer's bass notes). -> {"attacks": per cell {t, pitch | None, ...}, "octave": per note {t0, pitch, ac1, ac2,
    lower, lean, lean_late, third, both, higher, low_body} (detect.octave_tests; t1 ends every test window),
    "octave_reasons_interp": per note the spectral octave reasons with the interpolated band power}. The
    consumer adds the grid tests (empty cell, poorly voiced bar) and applies only the detectors switched on."""
    import librosa
    import numpy as np

    bs = detect.bass_signal(Path(path))
    y = _load(Path(path), BASS_SR)
    Sb = np.abs(librosa.stft(y, n_fft=8192, hop_length=256)) ** 2
    fb = librosa.fft_frequencies(sr=BASS_SR, n_fft=8192)
    tb = librosa.frames_to_time(np.arange(Sb.shape[1]), sr=BASS_SR, hop_length=256)
    reasons = [_octave_check(Sb, fb, tb, {"t0": float(a), "t1": float(b), "pitch": int(p)}, interp=True)[1]
               for a, b, p in notes]
    return {"attacks": detect.attack_cells(bs, cells),
            "octave": detect.octave_tests(bs, [(a, p, b) for a, b, p in notes]), "octave_reasons_interp": reasons}


def _measure_voiced(y, sr, tr, g) -> dict[int, float | None]:
    """pYIN voiced share among each measure's loud frames (frame level > the stem's 90th percentile - 15 dB); None
    when a measure has fewer than 4 loud frames (as the draft tool's bar flags)."""
    import librosa
    import numpy as np

    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=256)[0]
    lv = 20 * np.log10(rms + 1e-9)
    n = min(lv.size, len(tr["f0"]))
    lv, voiced = lv[:n], (np.isfinite(tr["f0"][:n]) & (tr["vp"][:n] >= 0.25))
    loud = lv > np.percentile(lv, 90) - 15
    t = np.arange(n) * 256 / sr
    m_of = np.array([g.measure_of(g.sec2tick(x)) for x in t])
    out = {}
    for m in np.unique(m_of):
        sel = (m_of == m) & loud
        out[int(m)] = round(float(voiced[sel].mean()), 2) if sel.sum() >= 4 else None
    return out


def _bass_detectors(path, y, sr, g, tr, notes, detectors, range_low, range_high):
    """The optional bass detectors (detect.py) on this tool's grid: verdicts always (the signs), changes only for the
    detectors switched on. Returns (notes, info)."""
    on = [d for d in detectors if d in detect.BASS_DETECTORS]
    bs = detect.bass_signal(path)
    vm = _measure_voiced(y, sr, tr, g)
    poor = lambda m: vm.get(m) is not None and vm[m] < detect.VOICED_POOR          # noqa: E731
    step = 24
    cell_sec = step / TPQ * g.quarter_sec
    last = int(g.sec2tick(y.size / sr))
    ticks = list(range(g.tick0, max(g.tick0, last), step))
    att = detect.attack_cells(bs, [(g.tick2sec(t), cell_sec) for t in ticks])
    starts = {n["tick"] for n in notes}
    adds = [(t, a) for t, a in zip(ticks, att) if a["pitch"] is not None and t not in starts
            and range_low <= a["pitch"] <= range_high and poor(g.measure_of(t))]
    span = [(n["sec"], g.tick2sec(n["tick"] + n["len"]), n["pitch"]) for n in notes]
    # the test windows end where the note does, or at the next onset when that comes first: another note, or an attack
    # the bass detector adds (it cuts the note there; the draft tool does the same)
    onsets = sorted({float(n["sec"]) for n in notes} | ({float(a["t"]) for _, a in adds} if "bass" in on else set()))
    ends = [min(b, onsets[k]) if k < len(onsets) else b
            for (a, b, _), k in ((x, bisect.bisect_right(onsets, float(x[0]) + 1e-6)) for x in span)]
    octs = detect.octave_tests(bs, [(a, p, e) for (a, _, p), e in zip(span, ends)])
    ok = [poor(n["measure"]) and n["pitch"] - 12 >= range_low for n in notes]
    low = detect.follow_lowered(span, [o["lower"] or o["low_body"] for o in octs],
                                [bool(o.get("lean") or o.get("lean_late")) for o in octs], ok)
    lows = [i for i, x in enumerate(low) if x]
    highs = [i for i, (n, o, x) in enumerate(zip(notes, octs, low))
             if o["higher"] and not x and n["pitch"] + 12 <= range_high]
    thirds = [i for i, (n, o, x) in enumerate(zip(notes, octs, low)) if not x and o.get("third")
              and poor(n["measure"]) and n["pitch"] - detect.THIRD_SEMITONES >= range_low]
    line = {id(n): (n["pitch"], x, y and bool(o.get("both"))) for n, x, y, o in zip(notes, low, ok, octs)}
    if "bass-octave" in on:
        for i, down, why in [(i, 12, "octave_lowered") for i in lows] + [(i, -12, "octave_raised") for i in highs]:
            n = notes[i]
            n["pitch"] -= down
            n["name"] = io.PITCH_NAMES[n["pitch"] % 12] + str(n["pitch"] // 12 - 1)
            n["octave_ambiguous"] = True
            n["octave_reasons"] = sorted(set(n["octave_reasons"]) | {why})
            n["detector"] = "bass-octave"
        for i in thirds:            # listed for review, left as written (the evidence cannot rule out a true note)
            n = notes[i]
            n["octave_ambiguous"] = True
            n["octave_reasons"] = sorted(set(n["octave_reasons"]) | {"third_harmonic_suspect"})

    def listing(n, down):
        p = n["pitch"] - down
        return {"pos": n["pos"], "pitch": n["pitch"], "name": n["name"],
                "if_lower": io.PITCH_NAMES[p % 12] + str(p // 12 - 1)}
    listed = [listing(notes[i], detect.THIRD_SEMITONES) for i in thirds]
    if "bass" in on and adds:
        for t, a in adds:
            p, m, b, tib = g.pos(t)
            notes.append({"pos": p, "tick": t, "measure": m, "beat": b, "tick_in_beat": tib, "len": step,
                          "pitch": a["pitch"], "name": io.PITCH_NAMES[a["pitch"] % 12] + str(a["pitch"] // 12 - 1),
                          "confidence": 0.5, "confidence_label": "low", "octave_ambiguous": False, "octave_reasons": [],
                          "strength_db": a["peak"], "stable": None, "voiced": None, "reattacks": 0, "sec": a["t"],
                          "grid_error_ticks": 0.0, "detector": "bass"})
        notes.sort(key=lambda n: n["tick"])
        for a, b in zip(notes[:-1], notes[1:]):           # the previous note stops at the new attack
            if a["tick"] + a["len"] > b["tick"]:
                a["len"] = b["tick"] - a["tick"]
    # read on the finished line: an added attack between two notes parts them
    was = [line.get(id(n), (None, False, False)) for n in notes]
    beside = [n for n, x in zip(notes, detect.beside_lowered(
        [(n["tick"], n["tick"] + n["len"], p) for n, (p, _, _) in zip(notes, was)], [x for _, x, _ in was],
        [y for _, _, y in was], [step] * len(notes))) if x]
    if "bass-octave" in on:
        for n in beside:            # listed for review, left as written (a true high note reads the same)
            n["octave_ambiguous"] = True
            n["octave_reasons"] = sorted(set(n["octave_reasons"]) | {"octave_high_suspect"})
    info = {"on": on, "measures_poorly_voiced": sum(1 for m in vm if poor(m)),
            "bass": {"ran": "bass" in on, "added": len(adds) if "bass" in on else 0, "would_add": len(adds),
                     "sign": "bass" not in on and detect.sign(len(adds), len(notes))},
            "bass-octave": {"ran": "bass-octave" in on, "lowered": len(lows) if "bass-octave" in on else 0,
                            "would_lower": len(lows),
                            "raised": len(highs) if "bass-octave" in on else 0, "would_raise": len(highs),
                            "listed_19": len(thirds) if "bass-octave" in on else 0, "would_list_19": len(thirds),
                            "listed_19_at": listed if "bass-octave" in on else [],
                            "listed_12": len(beside) if "bass-octave" in on else 0, "would_list_12": len(beside),
                            "listed_12_at": [listing(n, 12) for n in beside] if "bass-octave" in on else [],
                            "sign": "bass-octave" not in on and detect.sign(len(lows) + len(highs), len(notes))}}
    return notes, info


def _one_bass_line(placed: list[dict]) -> list[dict]:
    """Placed notes -> one line: of two notes on one tick the longer one, touching notes of one pitch merged."""
    by: dict[int, dict] = {}
    for x in placed:
        if x["tick"] not in by or x["len"] > by[x["tick"]]["len"]:
            by[x["tick"]] = x
    res: list[dict] = []
    for x in sorted(by.values(), key=lambda x: x["tick"]):
        if res and res[-1]["pitch"] == x["pitch"] and x["tick"] - (res[-1]["tick"] + res[-1]["len"]) <= 12:
            rr = res[-1]
            rr["len"] = max(rr["len"], x["tick"] + x["len"] - rr["tick"])
            rr["reattacks"] = rr.get("reattacks", 0) + 1
            rr["strength_db"] = max(rr["strength_db"], x["strength_db"])
            if x["conf"] == "high":
                rr["conf"] = "high"
            rr["amb"] = rr["amb"] or x["amb"]
            rr["why"] = sorted(set(rr["why"]) | set(x["why"]))
        elif res and x["tick"] < res[-1]["tick"] + res[-1]["len"]:
            res[-1]["len"] = max(12, x["tick"] - res[-1]["tick"])
            res.append(x)
        else:
            res.append(x)
    return res


def _in_the_gaps(found: list[dict], line: list[dict], gt: int) -> list[dict]:
    """The notes of the second look in the room `line` leaves, which stays as it is: one that starts inside a note of the
    line starts at the first grid step after it, and each ends where the next note of the line begins."""
    out = []
    for x in found:
        a, b = x["tick"], x["tick"] + x["len"]
        for n in line:
            if n["tick"] <= a < n["tick"] + n["len"]:
                a = -(-(n["tick"] + n["len"]) // gt) * gt
        b = min([b] + [n["tick"] for n in line if n["tick"] > x["tick"]])
        if b > a:
            out.append({**x, "tick": a, "len": b - a})
    return out


def analyse_bass(path: Path, bpm: float, first: float, num: int, den: int, grid_kind: int, measure_offset: int,
                 min_note_ticks: int, range_low: int, range_high: int, min_conf: float,
                 detectors: tuple = ()) -> dict:
    y = _load(path, BASS_SR)
    sr = BASS_SR
    g = Grid(bpm, first, num, den, measure_offset)
    dur = y.size / sr
    if first >= dur:
        raise EarError("BAD_ARGUMENT", "first_downbeat_sec가 스템 길이보다 깁니다.",
                       {"first_downbeat_sec": first, "duration_sec": r(dur, 3)})
    look = min_conf < SECOND_LOOK_CONF
    tr = _bass_track(y, sr, range_low, range_high, look, path)
    fmin, fmax, raw, Sb, fb, tb = tr["fmin"], tr["fmax"], tr["raw"], tr["Sb"], tr["fb"], tr["tb"]
    gt = 12 if grid_kind == 32 else 24
    placed = []
    n_early = 0
    for x in raw:
        if not range_low <= x["pitch"] <= range_high:
            continue
        t0 = x.get("tracked_t0", x["t0"])
        tk = g.sec2tick(t0)
        tk1 = g.sec2tick(x["t1"])
        if tk < g.tick0 - 12:
            n_early += 1
            continue
        q = max(g.tick0, quant(tk, gt))
        ln = max(12, int(round((tk1 - tk) / 12) * 12))
        conf_l = _bass_conf_label(x)
        amb, why = _octave_check(Sb, fb, tb, {**x, "t0": t0}, interp="bass-octave" in detectors)
        placed.append({"tick": q, "len": ln, "pitch": x["pitch"], "strength_db": x["peak_db"], "conf": conf_l,
                       "stable": x["stable"], "voiced": x["voiced"], "sec": t0,
                       "amb": amb, "why": why, "weak": bool(x.get("weak"))})
    # the tracker's notes make the line; what the second look found is placed beside them
    res = _one_bass_line([x for x in placed if not x["weak"]])
    res = sorted(res + _in_the_gaps(_one_bass_line([x for x in placed if x["weak"]]), res, gt), key=lambda x: x["tick"])
    short = sum(1 for x in res if x["len"] < min_note_ticks)
    res = [x for x in res if x["len"] >= min_note_ticks]
    notes = []
    for x in res:
        p, m, b, tib = g.pos(x["tick"])
        conf = CONF_VALUE[x["conf"]] + 0.1 * max(-1.0, min(1.0, (x["stable"] - 0.8) * 5))
        notes.append({"pos": p, "tick": x["tick"], "measure": m, "beat": b, "tick_in_beat": tib, "len": x["len"],
                      "pitch": x["pitch"], "name": io.PITCH_NAMES[x["pitch"] % 12] + str(x["pitch"] // 12 - 1),
                      "confidence": r(max(0.05, min(1.0, conf)), 2), "confidence_label": x["conf"],
                      "octave_ambiguous": x["amb"], "octave_reasons": x["why"],
                      "strength_db": r(x["strength_db"], 1), "stable": r(x["stable"], 2), "voiced": r(x["voiced"], 2),
                      "reattacks": x.get("reattacks", 0), "sec": r(x["sec"], 3),
                      "grid_error_ticks": r(g.sec2tick(x["sec"]) - x["tick"], 1), **({"second_look": True} if x["weak"] else {})})
    n_before = len(notes)
    notes = [n for n in notes if n["confidence"] >= min_conf]
    n_low_conf = n_before - len(notes)
    notes, det_info = _bass_detectors(path, y, sr, g, tr, notes, detectors, range_low, range_high)
    roots = measure_roots(notes, g.tpm)
    placements = [{"tick": n["tick"], "len": n["len"], "pitch": n["pitch"],
                   "vel": int(min(15, max(6, round(13 * 10 ** (min(0.0, n["strength_db"] + 6) / 40))))),
                   "pos": n["pos"], "confidence": n["confidence"]} for n in notes]
    return {"grid": {"bpm": bpm, "first_downbeat_sec": first, "time_signature": f"{num}/{den}",
                     "ticks_per_measure": g.tpm, "measure_offset": measure_offset, "grid": grid_kind, **g.outside()},
            "pyin": {"fmin_hz": r(fmin, 2), "fmax_hz": r(fmax, 2), "sr": sr, "frame": 2048, "hop": 256,
                     "range_low": range_low, "range_high": range_high},
            "notes": notes, "measure_roots": roots, "placements": placements,
            "placements_note": "score_put_notes notes with pitch_mode \"sounding\" (bass 29 or another bass track); "
                               "vel is a rough guess from the stem level",
            "counts": {"notes": len(notes), "octave_ambiguous": sum(1 for n in notes if n["octave_ambiguous"]),
                       "dropped_short": short, "dropped_before_start": n_early,
                       "dropped_low_confidence": n_low_conf},
            "detectors": det_info, "limits": BASS_NOTES + ([SECOND_LOOK_NOTE] if look else [])}
