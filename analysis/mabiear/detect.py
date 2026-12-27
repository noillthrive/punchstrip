"""Detectors shared by the stem tools and the draft tool. The stem tools (stem_drum_hits / stem_bass_notes) run one
only when asked (argument ``detectors``, empty by default); the draft tool punchstrip-draft turns all four on from the
start (its ``--no-try`` switches one off). Rules only, no learning. Each one repairs a measured blind spot of the
default rules and can cost elsewhere, so the verdicts are computed also when a detector is off and give a sign
(``signs``) that the song may need it.

Drums (stereo drum stem; both use the stereo difference S = (R - L) / 2, so a mono or narrow-stereo stem leaves the
hits unchanged and says so in ``stereo``):

- ``hats`` open hats are cut short by the default decay test, which stops at the next high-band peak, so most open
  hats read as closed. On a closed hat: (1) on an off-eighth 16th, while the stereo high band is still ringing (level
  before the hit > -18 dB) and the new attack is weak (< 12 dB over it), the hit is the open hat's tail, not a new
  stroke: dropped; unless it is a distinct second attack (the hat closing: the only way to write a short open hat in
  the game, where a closed tick masks the open hat's tail), i.e. the stereo band dips over the 40-10 ms before it and
  rises again by >= 10 dB to within 4 dB of the peak of the previous high-band hit (40-400 ms before), with no snare,
  kick, crash or ride within 30 ms (their own high band could make that rise): kept (judged by ear, this
  keeps real closings and still drops the ring); (2) a strong 70-110 ms tail in the stereo and the
  mono high band (> -17 / > -18 dB), little snare body (mono 950-6000 Hz peak < -8 dB) and a quiet lead-in (stereo <
  -18 dB): open hat; (3) on an eighth: a stereo tail at least as loud as the attack minus 3 dB (> -10 dB) that dies
  down later (40-430 ms floor < -10 dB): open hat.
  "On / off an eighth" is read on the tool's grid (the given tempo and first downbeat). That grid drifts where the
  recording's tempo moves, so each hit also carries both verdicts (``hats_on_eighth`` / ``hats_off_eighth``) and a
  consumer with its own grid (punchstrip-draft) picks by its own slot.
- ``crash`` the default crash test wants a long mono 3-16 kHz decay after a big jump, which a crash over a busy kit
  rarely shows. A high-band hit (closed / open hat, ride) whose stereo 6-16 kHz floor over 40-430 ms stays high
  (15th percentile > -10 dB) and rose (lead-in at least 3 dB under it) is a crash candidate. Its own cymbal level
  (median stereo 6-16 kHz over 20-150 ms) is compared with the song's clear crashes (the 75th percentile of that level
  over the default crashes, never under -4 dB; -4 dB when the default found none). ``crash_db`` (that difference,
  0 = as strong) goes with the verdict and sets the velocity: ``crash_velocity`` (full strength x 10^(crash_db / 40),
  never above full), so a quiet real crash is written as a quiet crash. A hit is promoted on its own tick only when
  it carries a wash of its own: its own level is at most 6 dB under its own 40-430 ms floor (further under, the floor
  was filled by something later), whatever the song's crashes. More than 12 dB under the clear crashes it is not
  promoted either: on six measured songs the candidates lie either within 9.3 dB of the reference or 14.8 dB
  and more under it, and the cut-off sits in that gap. (Quiet crashes that are heard in a recording lie 6.2-7.8 dB
  under, so a cut-off of 6 dB leaves them out; at 12 dB under, a crash is written at half of full strength, which in
  the game is still about as loud as a hat at full strength.) The candidates never move the reference. (A reference
  over the candidates too would let a lone weak hit be its own reference, at full strength.)
  A candidate whose wash begins clearly later is not the crash itself: when the strongest later rise of the stereo
  band (median 5-105 ms after against 40-5 ms before, placed on the sharpest 20 ms step) lies 60-350 ms after the hit,
  rises at least 6 dB, and the level after it is at least 4 dB over the hit's own level before the rise (from 20 ms to
  the rise: with a rise 60-85 ms after the hit, the 20-150 ms median is mostly the wash itself), and another hit lies
  within 35 ms of that rise (a crash the default found there first, else the nearest), the candidate stays what it
  was and the crash goes on that hit (``crash_at``), as strong as the wash is there and as long as it lasts
  (``crash_db``: the weaker of its 20-150 ms level against the clear crashes and its 40-430 ms floor against theirs,
  the 75th percentile, never under -7 dB; same cut-off), so a wash that dies within about 300 ms is a quiet crash. A
  consumer never adds it louder than a snare or kick on that tick (the quietest of them, for every wash that adds a
  crash there, in any order); on any other tick it keeps the wash's strength. One crash per tick: on a crash already
  there (found by the default, promoted, or added by another wash) it keeps the louder velocity and adds nothing (a
  crash the default found or promoted is raised to the wash's own strength, uncapped). Ties at one second go to a
  crash, then a snare or kick, then the rest. With no hit there the own-level rule above applies. (On the
  songs measured, most such candidates are a hat or ride 69-104 ms before a crash or snare on the next beat, and human
  transcriptions have the crash at that later hit. Promoted on its own tick, such a crash is heard early; at the
  wash's 20-150 ms level alone, one whose wash is gone within about 300 ms is heard too loud.)

Levels: 5 ms frames (window 1024, hop 220 at 44.1 kHz), band power in dB minus the band's 99.5th percentile over the
whole stem. Windows from the hit frame: peak -15..+25 ms, lead-in -75..-30 ms, tail 70-110 ms, floor 40-430 ms.

Bass (mono bass stem resampled to 4410 Hz; 5 ms frames of 20 ms smoothed band power, dB minus the band's 99th
percentile):

- ``bass`` missing repeated attacks: pYIN leaves very low, rough notes unvoiced, so a re-struck low note has no
  onset to split on. An EMPTY grid cell (no note starts there) in a POORLY VOICED bar (pYIN voiced share < 0.5 among
  the bar's loud frames) gets a one-cell note when: 160-500 Hz rises >= 6 dB and 40-1100 Hz >= 3 dB into the cell
  (min over -60..-5 ms vs max over 0..55 ms), 40-1100 Hz reaches > -12 dB, and the waveform after the attack is
  periodic (normalised autocorrelation >= 0.65 after a 65 Hz high-pass, lags 27-232 Hz) with a pitch within 0.4
  semitone of a note at or below B1 (MIDI 35). The previous note is cut at the new one.
- ``bass-octave`` low notes read an octave high: for a note at MIDI 35-47 in a poorly voiced bar, the normalised
  autocorrelation of the first 6-128 ms at twice the written period beats the written period (> 0.7 and by more
  than 0.03): the note moves an octave down (never below MIDI 23) and is flagged for review. A note whose test only
  leans that way (``lean``: both peaks refined between integer lags by a parabola where the best lag is a local
  maximum, twice the period > 0.7 and clearer by more than 0.01; on integer lags alone a true high note near a
  half-integer lag would lean) follows a lowered note of
  the same written pitch right next to it (gap <= 0.5 s, same eligibility; ``follow_lowered``), and so on along a run
  of such notes: one re-struck note in one phrase has one octave, and a note of a lowered phrase that misses the margin
  sticks out. A note that is neither lowered nor leaning repeats the lean test 60 ms later
  when that whole window still lies inside the note (``lean_late``) and then follows the same way: the window at the
  onset can be the attack's, which repeats at the written period over a note sounding an octave lower.
  A true high note reads the same at both periods in any window, so it never leans there either. A note that may
  have been read on the third partial of a note an octave and a fifth lower (``third``: the refined correlation at
  three times the written period > 0.7 and clearer by more than 0.03 than once, twice and 1.5 times it, that low
  note's 5th partial within 31 dB and its 2nd or 4th partial within 24 dB of the written one) is listed for review
  and left as written (never lowered an octave: F#2 stands there for a B0). It is not moved: a
  true note with a quiet bass note a twelfth under it gives the same evidence (the 1.5-times and 5th-partial tests
  rule out a note a fifth under the written one and fifth or fourth double stops; measured on synthetic
  tones and on songs: the notes it lists are wrong as written, but a true note over a quiet low note with a 5th
  partial still passes 25-50 % of the time). A note left as written right after a lowered
  one of the same written pitch (gap at most one grid cell), whose own window repeats at both periods (``both``: the
  written period clearer than twice it, twice it still > 0.7), is listed for review too and not moved
  (``beside_lowered``): the rule marks very few notes, and nearly all of them are an octave lower in human
  transcriptions; but a true high note that dies away gives the same
  evidence. The test windows (6-128 ms after the onset,
  60 ms later for ``lean_late``) end at the note's end: a note shorter than 66 ms gets no test (a window running into
  the next note would read that note; pYIN's shortest note, 69.7 ms, is tested).
  The note's body (up to 400 ms, to the note's end) is read for both octaves (``_octave_body``). A note at some pitch
  has its third partial; where the third partial lies more than 8 dB under both the second and the fourth, that pitch
  is refuted: only the even partials sound, which are the partials of the note an octave higher. A note at or below
  MIDI 47 whose written pitch is refuted moves an octave up in any bar (``higher``), unless its fifth partial is there
  (over the weaker of the fourth and the sixth: a true note that lacks its third partial alone) or its first partial is
  stronger than its second (that note sounds where it is written; up to 3 dB the first may be another sound's, and the
  note moves when its sixth partial, the upper octave's third, stands 8 dB over the fifth and the seventh). An octave-high
  pure sine has no partial that says so, and stays as written. A note whose lower octave is refuted is never lowered,
  leans nowhere and is not listed; the missing third partial refutes the lower octave only when the written pitch's own
  third is there. In a poorly voiced bar a note at MIDI 35-47 is lowered like a
  ``lower`` one when its first partial is more than 12 dB over its second, its lower octave is not refuted and that
  octave's third partial is a peak of its own, 6 dB over the places between the partials beside it (``low_body``): the
  low note's own first partial is nearly gone in the stem, its second is read as the pitch and its third is there. In
  a well voiced bar a true high note can read the same, so nothing is lowered there. Also the spectral octave
  check reads interpolated band power when no FFT bin falls within +-0.6 semitone of the band centre (B0 and other
  notes below about 39 Hz at 22050 / 8192: the band is empty there and would give -120 dB).
"""
from __future__ import annotations

import math
from pathlib import Path

DRUM_DETECTORS = ("hats", "crash")
BASS_DETECTORS = ("bass", "bass-octave")
NAMES = DRUM_DETECTORS + BASS_DETECTORS
DRUM_SR = 44100
D_WIN, D_HOP = 1024, 220
NARROW_DB = -20.0          # stereo difference this far under the mono high band: narrow stereo, no stereo detectors
                           # (ordinary stereo stems measured -1 to -8 dB)
B_SR = 4410
B_STEP = 22                # 5 ms frames at 4410 Hz
VOICED_POOR = 0.5
ATTACK_MAX_PITCH = 35      # B1
OCTAVE_PITCHES = (35, 47)
SIGN_SHARE = 0.05          # a detector is suggested when it would change >= this share of its class ...
SIGN_MIN = 8               # ... and at least this many hits / notes
HAT_RISE_DB = 10.0         # hats: a second attack rises this much over its 40-10 ms valley ...
HAT_PEAK_GAP_DB = 4.0      # ... to within this of the previous high-band hit's peak (stereo band)
HAT_MASKERS = ("snare", "kick", "crash", "ride")      # a rise on one of these may be its own high band
HIGH_CLASSES = ("closed_hat", "open_hat", "ride", "crash")
CRASH_REF_PCT = 75         # crash: the song's clear crashes = this percentile of the default crashes' own cymbal level
CRASH_WEAK_DB = 12.0       # a candidate more than this under it carries no wash of its own: not a crash
CRASH_REF_MIN_DB = -4.0    # the reference never sits lower (dB re the stem's 99.5th percentile; with no default crash
                           # it is this)
CRASH_REF_FLOOR_MIN_DB = -7.0  # the clear crashes' 40-430 ms floor (75th percentile) never sits lower (the reference
                           # for how long a moved crash's wash lasts; 3 dB under CRASH_REF_MIN_DB)
OWN_WASH_DB = 6.0          # a hit carries a wash of its own when its own level (20-150 ms) is at most this under its
                           # own 40-430 ms floor; further under it, the floor was filled by something later
LATE_WASH_DB = 4.0         # crash: a candidate's wash begins later when the level after its strongest later rise is
LATE_RISE_DB = 6.0         # this much over the hit's own level before that rise, the rise (median 5-105 ms after vs 40-5 ms before) is
LATE_ONSET_SEC = (0.060, 0.350)    # at least this much, and the rise lies this far after the hit (searched from 40 ms)
LATE_HIT_SEC = 0.035       # the crash goes on a hit within this of the rise, a crash first, else the nearest (none
                           # there: the own-level rule)
OCTAVE_MARGIN = 0.03       # bass-octave: twice the period must beat the written period by more than this
NEIGHBOUR_GAP_SEC = 0.5    # bass-octave: a leaning note follows a lowered same-pitch note at most this far away
LEAN_MARGIN = 0.01         # bass-octave: a note leans when twice the period beats it by more than this (peaks refined)
OCTAVE_WINDOW_SEC = (0.006, 0.128)  # bass-octave: the test window after the onset, cut at the note's end ...
OCTAVE_MIN_SEC = 0.060     # ... and tested only when at least this much is left (a shorter note gets no test; pYIN's
                           # shortest note, 69.7 ms, leaves 63.6 ms)
LATE_LEAN_SEC = 0.060      # bass-octave: a note that failed both tests repeats the lean test this much later (the
                           # window at the onset can be the attack's), when the whole later window lies in the note
THIRD_MARGIN = 0.03        # bass-octave: three times the written period beats once, twice and 1.5 times it (half the
                           # low note's period, where a note a fifth under the written one repeats) by more than this
THIRD_FIFTH_DB = -31.0     # ... the low note's 5th partial (5/3 of the written pitch) is at most this far under the
                           # written one (13 real cases: -18.1 to -28.3 dB; a fifth or fourth double stop or a tone
                           # with no 5th partial a twelfth under a true note: -40 dB or less) ...
THIRD_PARTIAL_DB = -24.0   # ... and its 2nd or 4th partial (2/3 or 4/3 of the written pitch) is at most this
                           # far under the written pitch (measured on 15 such notes: -1.9 to -16.4 dB; a true high note
                           # with only a tone a twelfth under it: -39 dB or less)
THIRD_SEMITONES = 19       # three times the period = an octave and a fifth down
BODY_SEC = 0.400           # bass-octave: the partials are read from 6 ms after the onset to the note's end, at most this
BODY_PERIODS = 3           # ... over at least this many periods of the octave tested (fewer do not part its partials)
REFUTED_DB = 8.0           # ... an octave is refuted when its third partial is more than this under both its second and
                           # its fourth
FIFTH_DB = 0.0             # ... and the note moves up only when its fifth partial, too, is this or less over the weaker of
                           # its fourth and its sixth (a string plucked at a third of its length has no third partial)
FIRST_OVER_DB = 3.0        # ... and only when its first partial is not the stronger one; up to this over its second (twice
                           # the power) it may be another sound's, and the sixth partial has to stand clear as well
LOST_FIRST_DB = 12.0       # ... the written pitch's first partial more than this over its second: it may be the second partial
                           # of a note an octave lower
STANDS_DB = 6.0            # ... which it is only when that low note's third partial stands this much over the places
                           # between its partials on either side (noise and the skirt of the written pitch do not)
OWN_THIRD_DB = 8.0         # ... the lower octave is refuted by its missing third partial only when the written pitch's own third
                           # stands this much over the places halfway to its neighbours: a sound of so few partials that
                           # this one is missing too says nothing about either octave


class DetectorError(ValueError):
    pass


def parse(names) -> tuple[str, ...]:
    """None / [] -> (); "all" or ["all"] -> every name; a comma string or a list of names. Unknown names raise
    DetectorError with the list of known ones."""
    if names in (None, "", [], ()):
        return ()
    if isinstance(names, str):
        names = [x.strip() for x in names.split(",") if x.strip()]
    if not isinstance(names, (list, tuple)) or not all(isinstance(x, str) for x in names):
        raise DetectorError(f"detectors: a list of names ({', '.join(NAMES)}) or 'all'")
    out = []
    for x in names:
        x = x.strip().lower()
        if x == "all":
            out += list(NAMES)
        elif x in NAMES:
            out.append(x)
        else:
            raise DetectorError(f"unknown detector {x!r}: known are {', '.join(NAMES)} (or all)")
    return tuple(n for n in NAMES if n in out)


# ---------------------------------------------------------------- drums

def _band_frames(y, sr, bands):
    """Power of each (lo, hi) band in Hann-windowed frames of D_WIN centred every D_HOP samples."""
    import numpy as np

    f = np.arange(D_WIN // 2 + 1) * sr / D_WIN
    sel = [(f >= lo) & (f < hi) for lo, hi in bands]
    yp = np.pad(y.astype(np.float32), D_WIN // 2)
    n = 1 + (yp.size - D_WIN) // D_HOP
    win = np.hanning(D_WIN).astype(np.float32)
    out = np.zeros((n, len(bands)))
    view = np.lib.stride_tricks.sliding_window_view(yp, D_WIN)[::D_HOP]
    for a in range(0, n, 4096):
        P = np.abs(np.fft.rfft(view[a:a + 4096] * win, axis=1)) ** 2
        for j, s in enumerate(sel):
            out[a:a + 4096, j] = P[:, s].sum(1)
    return out


def _rel_db(P, pct):
    import numpy as np

    x = 10 * np.log10(np.maximum(P, 1e-15))
    return x - np.percentile(x, pct, axis=0)


def drum_features(path) -> dict:
    """{"stereo": "stereo"|"narrow"|"mono", "width_db", "x": frames x [H, S, M] in dB re each band's 99.5th
    percentile} (x only for a usable stereo stem). H = mono 6-16 kHz, S = stereo difference 6-16 kHz, M = mono
    950-6000 Hz."""
    from . import io

    names = "stereo", "width_db", "x"
    return dict(zip(names, io.kept([Path(path)], ("drum features",), lambda: tuple(map(_drum_features(path).get, names)))))


def _drum_features(path) -> dict:
    import numpy as np

    from . import io

    data, sr = io.read_audio(path, treat=io.FRAMES)
    if data.shape[1] < 2:
        return {"stereo": "mono", "width_db": None, "x": None}
    data = data[:, :2]
    if sr != DRUM_SR:
        import librosa
        data = np.stack([librosa.resample(data[:, c], orig_sr=sr, target_sr=DRUM_SR, res_type="soxr_hq")
                         for c in range(2)], 1)
    mono = data.mean(1)
    side = (data[:, 1] - data[:, 0]) / 2
    pm = _band_frames(mono, DRUM_SR, [(6000, 16000), (950, 6000)])
    ps = _band_frames(side, DRUM_SR, [(6000, 16000)])
    width = 10 * math.log10(max(float(ps[:, 0].sum()), 1e-20) / max(float(pm[:, 0].sum()), 1e-20))
    if not np.any(ps[:, 0] > 0) or width < NARROW_DB:
        return {"stereo": "mono" if not np.any(ps[:, 0] > 0) else "narrow", "width_db": round(width, 1), "x": None}
    x = _rel_db(np.stack([pm[:, 0], ps[:, 0], pm[:, 1]], 1), 99.5)
    return {"stereo": "stereo", "width_db": round(width, 1), "x": x}


def _hit_window(x, k):
    import numpy as np

    pk = x[k - 3:k + 5].max(0)
    pre = x[k - 15:k - 6].mean(0)
    b = x[k + 14:k + 22].mean(0)
    floor = np.percentile(x[k + 8:k + 86], 15, axis=0)
    return pk, pre, b, floor


def _second_attack(x, k, hits, i, secs) -> bool:
    """A distinct second hat attack (a real closing tick), not the open hat's ring: the stereo high band dips over
    the 40-10 ms before the hit and rises again by HAT_RISE_DB, to within HAT_PEAK_GAP_DB of the peak of the previous
    high-band hit (40-400 ms before), and no snare, kick, crash or ride sits within 30 ms (their own high band could
    make the rise). secs: the hits' seconds (sorted)."""
    import numpy as np

    S = 1
    pk = float(x[k - 3:k + 5, S].max())
    if pk - float(x[k - 8:k - 1, S].min()) < HAT_RISE_DB:
        return False
    sec = hits[i][0]
    a, b = np.searchsorted(secs, [sec - 0.400, sec + 0.030 + 1e-9])
    near = [j for j in range(a, b) if j != i]
    if any(hits[j][1] in HAT_MASKERS and abs(hits[j][0] - sec) <= 0.030 for j in near):
        return False
    prev = [hits[j][0] for j in near if hits[j][1] in HIGH_CLASSES and 0.040 < sec - hits[j][0] <= 0.400]
    if prev:
        kp = int(round(max(prev) * DRUM_SR / D_HOP))
        if kp >= 3 and pk < float(np.max(x[kp - 3:kp + 5, S])) - HAT_PEAK_GAP_DB:
            return False
    return True


def _hat_rule(pk, pre, b, floor, odd: bool, second: bool = False):
    H, S, M = 0, 1, 2
    if odd and pre[S] > -18 and pk[S] - pre[S] < 12:
        return None if second else "drop"
    if b[S] > -17 and b[H] > -18 and pk[M] < -8 and pre[S] < -18:
        return "open_hat"
    if not odd and b[S] > -10 and b[S] - pk[S] > -3 and floor[S] < -10:
        return "open_hat"
    return None


def _crash_body(x, k) -> float:
    """The hit's own cymbal level: median stereo 6-16 kHz level 20-150 ms after it (a crash that is weak or dies
    within a few tens of ms stays low here even when a later wash fills the 40-430 ms floor)."""
    import numpy as np

    return float(np.median(x[k + 4:k + 30, 1]))


def _crash_floor(x, k) -> float:
    """How long the cymbal level holds: the 15th percentile of the stereo 6-16 kHz level 40-430 ms after the hit (the
    candidate test's floor). A full crash holds near its clear crashes' floor; a wash that dies within a few hundred
    ms sits far under it."""
    import numpy as np

    return float(np.percentile(x[k + 8:k + 86, 1], 15))


def _wash_onset(x, k):
    """Where the stereo 6-16 kHz band rises most 40-350 ms after the hit: (frame, rise dB, level after it). The rise
    is the median 5-105 ms after a frame against the median 40-5 ms before it (robust, but a median window flips
    once half of it is in the wash, up to 50 ms early); the frame is then the sharpest 20 ms step from 20 ms before
    to 100 ms after that."""
    import numpy as np

    S = 1
    best, bj, ba = -1e9, None, None
    for j in range(k + 8, k + 71):
        after = float(np.median(x[j + 1:j + 21, S]))
        rise = after - float(np.median(x[j - 8:j - 1, S]))
        if rise > best:
            best, bj, ba = rise, j, after
    step = [float(np.mean(x[j:j + 4, S]) - np.mean(x[j - 4:j, S])) for j in range(bj - 4, bj + 21)]
    return bj - 4 + int(np.argmax(step)), best, ba


def drum_verdicts(feat: dict, hits) -> dict:
    """hits: [(sec, cls, off_eighth)]. -> {"hats": [None | "open_hat" | "drop"], "crash": [None | "crash"],
    "crash_at": [None | sec], "crash_db": [None | dB], "hats_on_eighth": [...], "hats_off_eighth": [...]}, one entry
    per hit (None = unchanged). "crash_at" (a candidate whose wash begins later, at another hit) is the second of the
    hit where the crash goes: the candidate itself stays what it was, and a crash is added there (or the crash already
    there is kept). "hats" uses the given off_eighth; the two others are the verdicts for either slot, so a consumer
    whose own grid follows the recording better (tempo drift, meter changes) picks by its own slot. "crash_db" (with
    a crash verdict) is the hit's own cymbal level against the song's clear crashes (0 = as strong, negative =
    weaker), for the velocity; with "crash_at" it is the wash's level at that hit. All None when the stem has no
    usable stereo difference. hits may come in any order (they are sorted by time here, and the verdicts come back in
    the given order)."""
    import numpy as np

    order = sorted(range(len(hits)), key=lambda i: float(hits[i][0]))
    if order != list(range(len(hits))):
        res = drum_verdicts(feat, [hits[i] for i in order])
        back = {k: [None] * len(hits) for k in res}
        for pos, i in enumerate(order):
            for k in res:
                back[k][i] = res[k][pos]
        return back
    x = feat.get("x")
    out = {k: [None] * len(hits) for k in ("hats", "crash", "crash_at", "crash_db", "hats_on_eighth",
                                            "hats_off_eighth")}
    if x is None:
        return out
    n = x.shape[0]
    S = 1
    secs = np.array([float(h[0]) for h in hits])
    cand, bodies, floors, frames = [], {}, {}, {}
    for i, (sec, cls, odd) in enumerate(hits):
        if cls not in ("closed_hat", "open_hat", "ride", "crash"):
            continue
        k = int(round(sec * DRUM_SR / D_HOP))
        if k < 22 or k + 119 >= n:
            continue
        bodies[i] = _crash_body(x, k)
        floors[i] = _crash_floor(x, k)
        frames[i] = k
        if cls == "crash":                 # the default crashes: part of the song's reference, never relabelled
            continue
        pk, pre, b, floor = _hit_window(x, k)
        if floor[S] > -10 and pre[S] < floor[S] - 3:
            cand.append(i)
        if cls != "closed_hat":
            continue
        second = _second_attack(x, k, hits, i, secs)
        out["hats_on_eighth"][i] = _hat_rule(pk, pre, b, floor, False)
        out["hats_off_eighth"][i] = _hat_rule(pk, pre, b, floor, True, second)
        out["hats"][i] = out["hats_off_eighth"][i] if odd else out["hats_on_eighth"][i]
    # the reference: the default crashes only (a candidate, weak or not, never moves it), never under CRASH_REF_MIN_DB
    crash_ids = [i for i, h in enumerate(hits) if h[1] == "crash" and i in bodies]
    if cand:
        ref = max(float(np.percentile([bodies[i] for i in crash_ids], CRASH_REF_PCT)) if crash_ids
                  else CRASH_REF_MIN_DB, CRASH_REF_MIN_DB)
        ref_floor = max(float(np.percentile([floors[i] for i in crash_ids], CRASH_REF_PCT)) if crash_ids
                        else CRASH_REF_FLOOR_MIN_DB, CRASH_REF_FLOOR_MIN_DB)
        for i in cand:
            k = frames[i]
            j, rise, after = _wash_onset(x, k)
            on = j * D_HOP / DRUM_SR
            # the hit's own level before the rise (20 ms to the rise): with a rise 60-150 ms after the hit, the 20-150
            # ms median is mostly the later wash itself and would hide it
            own = float(np.median(x[k + 4:max(k + 5, min(k + 30, j)), S]))
            if (LATE_ONSET_SEC[0] <= on - secs[i] <= LATE_ONSET_SEC[1] and rise >= LATE_RISE_DB
                    and after - own >= LATE_WASH_DB):
                a, b = np.searchsorted(secs, [on - LATE_HIT_SEC, on + LATE_HIT_SEC + 1e-9])
                near = [m for m in range(a, b) if m != i]
                if near:
                    # the wash begins at another hit: the candidate stays, the crash goes there (on a crash the
                    # default found there if there is one, else on the hit nearest the rise), as strong as the wash
                    # is there and as long as it lasts: the weaker of its 20-150 ms level against the clear crashes
                    # and its 40-430 ms floor against theirs (a short wash is a quiet crash)
                    # (ties at one second: a snare or kick before the rest, as the consumers resolve crash_at)
                    m = min(near, key=lambda m: (hits[m][1] != "crash", abs(secs[m] - on),
                                                 hits[m][1] not in ("snare", "kick"), str(hits[m][1])))
                    km = int(round(secs[m] * DRUM_SR / D_HOP))
                    if km + 86 <= n:
                        d = min(_crash_body(x, km) - ref, _crash_floor(x, km) - ref_floor)
                        if d >= -CRASH_WEAK_DB:
                            out["crash_at"][i] = float(hits[m][0])
                            out["crash_db"][i] = round(d, 1)
                    continue
            if bodies[i] < floors[i] - OWN_WASH_DB:
                continue                   # no wash of its own: its floor was filled by something later
            d = bodies[i] - ref
            if d >= -CRASH_WEAK_DB:
                out["crash"][i] = "crash"
                out["crash_db"][i] = round(d, 1)
    return out


def crash_velocity(full: int, crash_db) -> int:
    """Velocity of a promoted crash: `full` for one as strong as the song's clear crashes, lower by its crash_db
    (the synth's level follows 40*log10(velocity), the drum27_keys rule). Never above `full`."""
    if crash_db is None:
        return int(full)
    return int(round(full * 10 ** (min(0.0, float(crash_db)) / 40.0)))


def combine(verdicts: dict, cls: str, i: int, on) -> str | None:
    """The class a hit gets with the detectors `on` (None = unchanged, "drop" = removed). A crash verdict wins over
    the hat rules (a crash tail also looks like an open hat's)."""
    if "crash" in on and verdicts["crash"][i]:
        return "crash"
    if "hats" in on and verdicts["hats"][i]:
        return verdicts["hats"][i]
    return None


def sign(changed: int, total: int) -> bool:
    return changed >= SIGN_MIN and changed >= SIGN_SHARE * max(1, total)


# ---------------------------------------------------------------- bass

def low_rate(y):
    """A mono signal at 22050 Hz -> B_SR (4410 Hz), for the period tests of the bass."""
    import numpy as np
    from scipy import signal as sig

    return sig.resample_poly(np.asarray(y, np.float64), 1, 22050 // B_SR)


def bass_signal(path) -> dict:
    """The mono bass stem at 4410 Hz and its smoothed band levels E (frames x 4: 30-160, 160-500, 500-1500,
    40-1100 Hz; dB re each band's 99th percentile, 5 ms frames)."""
    import numpy as np
    from scipy import signal as sig
    from scipy.ndimage import uniform_filter1d

    from . import io

    y, sr = io.load_mono(path, sr=22050)
    y = low_rate(y)
    E = []
    for lo, hi in ((30, 160), (160, 500), (500, 1500), (40, 1100)):
        u = sig.sosfilt(sig.butter(3, [lo, hi], fs=B_SR, btype="band", output="sos"), y)
        E.append(10 * np.log10(np.maximum(uniform_filter1d(u ** 2, 88)[::B_STEP], 1e-15)))
    E = np.stack(E, 1)
    return {"y": y, "E": E - np.percentile(E, 99, axis=0)}


def _period_pitch(v):
    """Pitch (float MIDI) and strength of the strongest period of v (4410 Hz) between 27 and 232 Hz."""
    import numpy as np
    from scipy import signal as sig

    if v.size < 170:
        return 0.0, 0.0
    v = sig.sosfilt(sig.butter(2, 65, btype="high", fs=B_SR, output="sos"), v)
    lags = np.arange(19, 162)
    pw = np.r_[0, np.cumsum(v * v)]
    full = sig.correlate(v, v, method="fft")
    # energy of v[lag:] plus energy of v[:-lag]
    ac = full[len(v) - 1 + lags] * 2 / (pw[-1] - pw[lags] + pw[len(v) - lags] + 1e-12)
    mx = sig.find_peaks(ac)[0]
    if not len(mx):
        return 0.0, 0.0
    best = mx[np.argmax(ac[mx] - .0006 * lags[mx])]
    den = ac[best - 1] + ac[best + 1] - 2 * ac[best]
    lag = lags[best] + .5 * (ac[best - 1] - ac[best + 1]) / (den if abs(den) > 1e-12 else 1e-12)
    if lag <= 0:
        return 0.0, 0.0
    return float(69 + 12 * np.log2(B_SR / lag / 440)), float(ac[best])


def partial_stand(y, t0, t1, p) -> float:
    """y: 4410 Hz, p: a pitch (float MIDI) -> how far (dB) its second or its third partial stands between t0 and t1 (at most
    BODY_SEC) over the places halfway to the partials beside it, the better of the two. A partial is a peak within half
    a semitone of its place: a rise towards a sound beside it is none (-99). What a string or a synthesizer holds has
    one; the falling tone of a drum is a single wave, or has overtones at other places."""
    import numpy as np

    f = 440 * 2 ** ((p - 69) / 12)
    v = y[max(0, int(round(t0 * B_SR))):int(round(min(t1, t0 + BODY_SEC) * B_SR))]
    if len(v) < 2 / f * B_SR:
        return -99.0
    P = np.abs(np.fft.rfft((v - v.mean()) * np.hanning(len(v)), 16384)) ** 2 + 1e-20
    fb = np.fft.rfftfreq(16384, 1 / B_SR)

    def at(k):
        i, j = np.searchsorted(fb, [k * f * 2 ** (-.5 / 12), k * f * 2 ** (.5 / 12)])
        m = i + int(np.argmax(P[i:j + 1]))
        return 10 * float(np.log10(P[m])), i < m < j
    out = -99.0
    for k in (2, 3):
        level, peak = at(k)
        if peak:
            out = max(out, level - max(at(k - .5)[0], at(k + .5)[0]))
    return out


def attack_cells(bs: dict, cells) -> list[dict]:
    """cells: [(t, cell_sec)] -> per cell {"t", "pitch" (int or None: the signal tests of ``bass``), "rise_mid",
    "rise_full", "peak", "f", "ac"}. The consumer adds the grid tests (empty cell, poorly voiced bar)."""
    import numpy as np

    y, E = bs["y"], bs["E"]
    dur = y.size / B_SR
    out = []
    for t, cell in cells:
        t, cell = float(t), float(cell)
        row = {"t": round(t, 4), "pitch": None}
        if t < .09 or t + .15 > dur:
            out.append(row)
            continue
        i = int(round(t * B_SR / B_STEP))
        pre = E[i - 12:i - 1].min(0)
        post = E[i:i + 11].max(0)
        rise = post - pre
        k = int(round(t * B_SR))
        f, ac = _period_pitch(y[k + 20:k + int(round(B_SR * min(.13, cell)))])
        row.update(rise_mid=round(float(rise[1]), 1), rise_full=round(float(rise[3]), 1), peak=round(float(post[3]), 1),
                   f=round(f, 2), ac=round(ac, 3))
        if (post[3] >= -12 and rise[1] >= 6 and rise[3] >= 3 and ac >= .65 and f > 0
                and abs(round(f) - f) <= .4 and 23 <= round(f) <= ATTACK_MAX_PITCH):
            row["pitch"] = int(round(f))
        out.append(row)
    return out


def refined_peak(sim, k) -> tuple[float, float]:
    """sim(j) over the integer lags round(0.97 k)..round(1.03 k) -> (best value c at lag j, its refinement). The
    refinement is the vertex of the parabola through j-1, j, j+1 (on integer lags a period near a half-integer lag
    reads lower than twice it, so a true high note would look like leaning lower). It is used only where j is a strict
    local maximum (c above both neighbours; a neighbour outside the window is computed) and the parabola opens down;
    the vertex then lies within half a lag of j by itself. Anywhere else, at either edge of the window with the
    correlation still rising outside it, on a tie, or on a flat or upturned curve, c stands: a parabola there would
    extrapolate past the searched lags (a true high note written a semitone off would lean, or read above 1.0)."""
    s = {j: sim(j) for j in range(int(round(k * .97)), int(round(k * 1.03)) + 1)}
    j = max(s, key=s.get)
    c = s[j]
    l = s[j - 1] if j - 1 in s else sim(j - 1)
    r = s[j + 1] if j + 1 in s else sim(j + 1)
    den = l - 2 * c + r
    if not (c > l and c > r) or den >= 0:
        return c, c
    d = .5 * (l - r) / den                                   # |d| < 0.5 since c > l and c > r
    return c, c + .5 * d * (r - l) + .5 * d * d * den


def octave_tests(bs: dict, notes) -> list[dict]:
    """notes: [(t0, pitch)] or [(t0, pitch, t1)] -> per note {"t0", "pitch", "ac1", "ac2", "lower", "lean",
    "lean_late", "third", "both"}: ``lower`` = the waveform repeats more clearly at twice the written period (signal test of
    ``bass-octave``; the consumer adds the voiced-bar test). ``lean`` = not ``lower`` but the test points the same way
    without the margin: with both peaks refined between integer lags (``refined_peak``: only where the best lag is a
    local maximum), twice the period > 0.7 and clearer than the written period by more than LEAN_MARGIN. On a true
    high note both read the same, so it never leans. Such a note follows a lowered neighbour (``follow_lowered``).
    ``lower``, ``ac1`` and ``ac2`` use the integer lags.
    ``higher`` / ``low_body`` (only with t1, any pitch up to OCTAVE_PITCHES[1] / the pitches of ``lower``): what the
    partials over the note's body say (``_octave_body``; ``third_db``, ``third_low_db`` and ``first_db`` are its
    measures, ``body_end`` where it ended). ``higher`` = the written pitch is refuted and the partials of the octave
    above it stand; the consumer raises it in any bar. ``low_body`` = the lower octave's third partial is there and the written pitch
    reads as its second; the consumer treats it as ``lower``. A note that is ``higher`` or whose lower octave is refuted
    (``low_refuted``) is never ``lower``, ``lean``, ``lean_late`` or ``both``.
    ``lean_late`` (only for a note that is neither ``lower`` nor ``lean`` and whose end t1 is given): the same lean
    test on the window LATE_LEAN_SEC later, when that whole window (to t0 + LATE_LEAN_SEC + 128 ms) still lies inside
    the note. The window at the onset can be taken by the attack, which repeats at the written period although the
    note under it sounds an octave lower; a little later the attack has passed. The consumer lets such a note follow
    a lowered neighbour as a ``lean`` note does, never lower on its own. A true high note reads the same at both
    periods in any window, so it never leans late either.
    ``third`` (only when not ``lower`` and the written pitch minus THIRD_SEMITONES is at least MIDI 23): the pitch may
    have been read on the third partial of a note an octave and a fifth lower. The refined correlation at three times
    the written period (``ac3``) is > 0.7 and beats once, twice and 1.5 times the period (``ac15``: a note a fifth
    under the written one repeats there) by more than THIRD_MARGIN, the low note's 5th partial is within
    THIRD_FIFTH_DB (``fifth_partial_db``: a double stop has nothing there) and its 2nd or 4th partial within
    THIRD_PARTIAL_DB of the written one (``low_partials_db``). Such a row never leans: an octave down would be wrong.
    The consumer lists it for review and leaves it as written: a true note with a quiet low note a twelfth under it
    can give the same evidence.
    ``both`` (only when not ``third``): the waveform repeats at the written period and, a little less clearly, at twice
    it (ac1 > ac2 > 0.7). Every true high note reads like this, and so does a low note whose window its second partial
    took: it says nothing alone. The consumer lists such a note for review right after a lowered one of the same
    written pitch (``beside_lowered``).
    The onset window is 6-128 ms after t0, cut at t1 when t1 is given (``win_end`` = where it ended), and the note is
    tested only when at least OCTAVE_MIN_SEC of it is left; ``late_end`` is where the lean_late window ended."""
    import numpy as np

    y = bs["y"]
    out = []
    for x in notes:
        t0, p = x[0], x[1]
        t1 = float(x[2]) if len(x) > 2 and x[2] is not None else None
        t0 = float(t0)
        row = {"t0": round(t0, 4), "pitch": int(p), "lower": False, "lean": False, "lean_late": False,
               "higher": False, "low_body": False}
        lowest = OCTAVE_PITCHES[0] <= p <= OCTAVE_PITCHES[1] and p - 12 >= 23
        body = _octave_body(y, t0, t1, p, lowest) if t1 is not None and p <= OCTAVE_PITCHES[1] else {}
        row.update(body)
        high = row["higher"] or row.get("low_refuted", False)          # the lower octave is out of question
        if not lowest:
            out.append(row)
            continue
        # the window never runs past the note: 6-128 ms after the onset, cut at the note's end when it is given (a
        # window running into the next note would read that note: a short true high note before a low one)
        end = OCTAVE_WINDOW_SEC[1] if t1 is None else min(OCTAVE_WINDOW_SEC[1], t1 - t0)
        v = y[max(0, int(round((t0 + OCTAVE_WINDOW_SEC[0]) * B_SR))):max(0, int(round((t0 + end) * B_SR)))]
        if len(v) < OCTAVE_MIN_SEC * B_SR or float(np.mean(v * v)) < 1e-6:
            out.append(row)
            continue
        v = v - v.mean()
        lag = B_SR / (440 * 2 ** ((p - 69) / 12))
        row["win_end"] = round(t0 + end, 4)

        def sim(k):
            return float(2 * v[k:] @ v[:-k] / (v[k:] @ v[k:] + v[:-k] @ v[:-k] + 1e-12))

        (a, a_top), (b, b_top) = refined_peak(sim, lag), refined_peak(sim, 2 * lag)
        lower = bool(not high and b > .7 and b - a > OCTAVE_MARGIN)
        lean = bool(not high and not lower and b_top > .7 and b_top - a_top > LEAN_MARGIN)
        row.update(ac1=round(a, 3), ac2=round(b, 3), lower=lower, lean=lean, lean_late=False, third=False,
                   both=bool(not high and a > b > .7))
        if not lower and p - THIRD_SEMITONES >= 23:
            c_top = refined_peak(sim, 3 * lag)[1]
            row["ac3"] = round(c_top, 3)
            if c_top > .7 and c_top - a_top > THIRD_MARGIN and c_top - b_top > THIRD_MARGIN:
                h_top = refined_peak(sim, 1.5 * lag)[1]
                low_db, fifth_db = _low_partials_db(v, B_SR / lag)
                row.update(ac15=round(h_top, 3), low_partials_db=round(low_db, 1), fifth_partial_db=round(fifth_db, 1))
                if c_top - h_top > THIRD_MARGIN and fifth_db >= THIRD_FIFTH_DB and low_db >= THIRD_PARTIAL_DB:
                    # the clearest period is three times: not an octave
                    row.update(third=True, lean=False, both=False, higher=False, low_body=False)
                    out.append(row)
                    continue
        if not (high or lower or lean) and t1 is not None and t1 - t0 >= LATE_LEAN_SEC + OCTAVE_WINDOW_SEC[1]:
            row["lean_late"] = _leans(y, t0 + LATE_LEAN_SEC, lag)
            row["late_end"] = round(t0 + LATE_LEAN_SEC + OCTAVE_WINDOW_SEC[1], 4)
        out.append(row)
    return out


def _octave_body(y, t0, t1, p, lowest) -> dict:
    """The partials of a note written at p over its body, 6 ms after t0 to t1 (at most BODY_SEC) -> {"body_end", "third_db",
    "fifth_db", "first_db", "higher"} and, when `lowest` (the note may be lowered) and the body holds BODY_PERIODS of
    the lower octave, "third_low_db", "stands_db", "own_third_db", "low_refuted" and "low_body"; {} for a shorter body
    than that of the written pitch, or a silent one.
    third_db: the third partial over the weaker of the second and the fourth (dB); third_low_db: the same for the pitch
    an octave lower; first_db: the first partial over the second; fifth_db: the fifth over the weaker of the fourth and
    the sixth; sixth_db: the sixth over the stronger of the fifth and the seventh; stands_db: the lower octave's third
    partial over the stronger of the places halfway to its second and fourth.
    higher: the second and the fourth partial, the upper octave's own first two, stand clear over the third, and the first
    is not the stronger one. Up to FIRST_OVER_DB over the second it may be the wave of another sound an octave lower;
    then the sixth, the upper octave's third, has to stand clear too. A first partial stronger than that is the note's
    own, whatever else is missing.
    low_refuted: the lower octave's third partial is missing (third_low_db) although the written pitch's own third is
    there (own_third_db, over the stronger of the places halfway to its second and fourth).
    A partial is the peak within half a semitone (at least 3 Hz) of its place, Hann window."""
    import numpy as np

    f = 440 * 2 ** ((p - 69) / 12)
    end = min(t1 - t0, BODY_SEC)
    v = y[max(0, int(round((t0 + OCTAVE_WINDOW_SEC[0]) * B_SR))):max(0, int(round((t0 + end) * B_SR)))]
    if len(v) < max(OCTAVE_MIN_SEC, BODY_PERIODS / f) * B_SR or float(np.mean(v * v)) < 1e-6:
        return {}
    P = np.abs(np.fft.rfft((v - v.mean()) * np.hanning(len(v)), 16384)) ** 2
    fb = np.fft.rfftfreq(16384, 1 / B_SR)

    def db(c):
        w = max(c * (2 ** (.5 / 12) - 1), 3.0)
        return float(10 * np.log10(P[(fb >= c - w) & (fb <= c + w)].max() + 1e-20))

    def odd(g, k):
        return db(k * g) - min(db((k - 1) * g), db((k + 1) * g))
    up, fifth, first = odd(f, 3), odd(f, 5), db(f) - db(2 * f)
    sixth = db(6 * f) - max(db(5 * f), db(7 * f))
    out = {"body_end": round(t0 + end, 4), "third_db": round(up, 1), "fifth_db": round(fifth, 1),
           "first_db": round(first, 1), "sixth_db": round(sixth, 1),
           "higher": bool(up < -REFUTED_DB and fifth <= FIFTH_DB
                          and (first <= 0 or first <= FIRST_OVER_DB and sixth >= REFUTED_DB))}
    if lowest and len(v) >= BODY_PERIODS / (f / 2) * B_SR:
        low, stands = odd(f / 2, 3), db(1.5 * f) - max(db(1.25 * f), db(1.75 * f))
        own = db(3 * f) - max(db(2.5 * f), db(3.5 * f))
        out.update(third_low_db=round(low, 1), stands_db=round(stands, 1), own_third_db=round(own, 1),
                   low_refuted=bool(low < -REFUTED_DB and own >= OWN_THIRD_DB),
                   low_body=bool(low >= -REFUTED_DB and stands > STANDS_DB and first > LOST_FIRST_DB))
    return out


def _low_partials_db(v, f) -> tuple[float, float]:
    """v: the test window (mean removed, 4410 Hz), f: the written pitch (Hz) -> (the stronger of the partials at 2/3 f
    and 4/3 f, the partial at 5/3 f), each in dB re the partial at f (Hann window, peak power within +-0.6 semitone). A
    note sounding at f/3 has its 2nd, 4th and 5th partials there (its fundamental is often nearly gone in a bass
    stem). A double stop of the written note with a fifth under it or a fourth over it fills 2/3 f or 4/3 f, and so
    does a note a fifth under it alone, but none of them reaches 5/3 f."""
    import numpy as np

    P = np.abs(np.fft.rfft(v * np.hanning(len(v)), 8192)) ** 2
    fb = np.fft.rfftfreq(8192, 1 / B_SR)

    def band(k):
        sel = (fb >= k * f * 2 ** (-.6 / 12)) & (fb <= k * f * 2 ** (.6 / 12))
        return float(10 * np.log10(P[sel].max() + 1e-20))
    b1 = band(1)
    return max(band(2 / 3), band(4 / 3)) - b1, band(5 / 3) - b1


def _leans(y, t0, lag) -> bool:
    """The lean test (refined peaks, LEAN_MARGIN) on the 6-128 ms window after t0."""
    import numpy as np

    v = y[max(0, int(round((t0 + .006) * B_SR))):int(round((t0 + .128) * B_SR))]
    if len(v) < 480 or float(np.mean(v * v)) < 1e-6:
        return False
    v = v - v.mean()

    def sim(k):
        return float(2 * v[k:] @ v[:-k] / (v[k:] @ v[k:] + v[:-k] @ v[:-k] + 1e-12))

    a_top, b_top = refined_peak(sim, lag)[1], refined_peak(sim, 2 * lag)[1]
    return bool(b_top > .7 and b_top - a_top > LEAN_MARGIN)


def follow_lowered(notes, lower, lean, eligible) -> list[bool]:
    """notes: [(t0, t1, pitch)] in time order; lower / lean / eligible: per note. -> per note: lower it an octave.
    A note whose test is ``lower`` and that is eligible (the consumer's voiced-bar and range tests) is lowered; then an
    eligible ``lean`` note next to a lowered note of the same written pitch (the gap between them at most
    NEIGHBOUR_GAP_SEC) is lowered too, repeated along the run: one re-struck note in one phrase has one octave, and
    the test was only inconclusive there. The consumers pass ``lean or lean_late`` as lean: a note whose window at
    the onset was taken by the attack follows when the later window leans. A note whose test points up (twice the
    period less clear) in both windows never follows."""
    out = [bool(lw and el) for lw, el in zip(lower, eligible)]
    changed = True
    while changed:
        changed = False
        for i, (t0, t1, p) in enumerate(notes):
            if out[i] or not (lean[i] and eligible[i]):
                continue
            for j in (i - 1, i + 1):
                if 0 <= j < len(notes) and out[j] and notes[j][2] == p:
                    a, b = (j, i) if j < i else (i, j)
                    if notes[b][0] - notes[a][1] <= NEIGHBOUR_GAP_SEC:
                        out[i] = changed = True
                        break
    return out


def beside_lowered(notes, lowered, both, room) -> list[bool]:
    """notes: [(start, end, written pitch)], the finished line in time order (an attack the bass detector added has no
    written pitch: None); lowered: per note, moved an octave down; both: per note, the ``both`` test of an eligible
    note; room: per note the length of its grid cell, in the unit of start and end. -> per note: list it for review. A
    note left as written whose predecessor was lowered from the same written pitch, at most one cell before it. Read
    once from the lowered notes: a listed note does not pass the mark on."""
    out = [False] * len(notes)
    for i in range(1, len(notes)):
        (_, end, before), (start, _, pitch) = notes[i - 1], notes[i]
        out[i] = bool(both[i] and not lowered[i] and lowered[i - 1] and pitch == before and start - end <= room[i])
    return out


def band_power_db(col, fb, fc) -> float:
    """Power (dB) of the +-0.6 semitone band around fc in one spectrum column; when no bin falls inside (low notes at
    a coarse resolution) the power is interpolated at fc and scaled to the band's width in bins."""
    import numpy as np

    lo, hi = fc * 2 ** (-0.6 / 12), fc * 2 ** (0.6 / 12)
    sel = (fb >= lo) & (fb <= hi)
    if sel.any():
        return float(10 * np.log10(col[sel].sum() + 1e-12))
    if fc <= fb[0] or fc >= fb[-1]:
        return -120.0
    df = float(fb[1] - fb[0])
    return float(10 * np.log10(np.interp(fc, fb, col) * max(1.0, (hi - lo) / df) + 1e-12))
