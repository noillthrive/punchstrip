"""Whether the recording holds the pitch of a written note at its attack (``lead_check`` with ``mode: "accompaniment"``).

The voice mode asks which single pitch class leads while a note sounds. In a chord several pitches sound together, so here
every written note is asked about on its own: is there a separate spectral peak at exactly this pitch in the first part of the
note? The other peaks of that moment are listed beside it. The answer is evidence and never an instruction.

Measurement, per window (the first ``WINDOW_TICKS`` of the note by the time map, or the whole note when it is shorter):

1. Hann-windowed projection of each channel on the exact frequency of every semitone in range (A4 = 440 Hz). A level is the
   peak amplitude of a sine that would give this value, in dBFS, never written below ``FLOOR_DB``.
2. ``pooled`` = mean of the channels' powers, which no phase between the channels can lower; ``mean`` = power of the channel
   average, which is what the voice mode reads. ``mean_loss_db`` = pooled - mean: 0 for in-phase sound, 3 for a sound in one
   channel only, 6 at 120 degrees, 11.7 at 150 degrees.
3. ``local_peak`` (on ``pooled``): at most ``MAX_BELOW_FILE_DB`` below the sample peak of the whole file, and at least
   ``MIN_ABOVE_DB`` above both neighbouring semitones. It says that a separate sound is at this pitch, however loud the others are.
4. A peak: a local peak at most ``MAX_BELOW_DB`` below the strongest searched pitch. The range searched is ``SEARCH``, for a note
   outside it as far as its own neighbour: it depends on the note alone, so the other notes of the list never change an answer.

The level a sound needs follows the file, so a quiet stem is answered like the same stem at full level. A file whose sample peak
is under ``NEAR_SILENT_DB`` holds nothing to answer with: every pitch in it is ``no_sound``.

Dispositions: ``supported`` = a peak at the written pitch; ``inconclusive`` = measured, no such peak (``reasons``; with
``under_stronger`` alone there is a local peak); ``not_measured`` = the question could not be put (``reasons``). Neither of the
last two says that the note is not played. ``cancellation`` marks a supported note whose channel average loses ``LOSS_DB`` or more.

Two sounds a semitone apart and within ``MIN_ABOVE_DB`` of each other hide each other: neither is a peak.

Two semitones are apart in a window of T seconds only when they differ by 1 / T Hz or more: at that distance a pure tone stands
exactly 6 dB above its neighbour in a Hann window. Below it the test cannot be passed: with a sixteenth at 120 BPM everything under
D3. That holds for a tone that is steady from the start of the window; a real attack takes part of it, so a pitch somewhat above that
line can still miss its peak. Both can be measured once more in a ``lengthened`` window: ``LENGTHEN`` times the shortest one that
separates the pitch, but not past the end of the written note nor past the next attack of the same part.

- The first window cannot separate the pitch: when the longer one cannot either, the note stays ``not_measured`` (``window_too_short``).
- The first window was read and ``no_separate_peak`` is the only thing missing: only when the pitch is louder there than both
  neighbouring semitones, by however little, and the longer window really is longer. A pitch that is not louder than its neighbours
  gave nothing for a second look to confirm. For a pitch high enough the length above is under a sixteenth, and a short note has no
  room. All of these keep their first answer.

A note that is ``supported`` at first, or inconclusive for another reason, is not asked again. The answer of the longer window is the
one reported, and it is about that window: a sound of another part that begins inside it counts. The record says which window gave the
answer (``window``, ``window_sec``) and keeps the result of the first (``first_window``).

A record that is not asked again is what it would be without any second look, in every field. The one thing a record takes from the
other windows is whether its ``channels`` are one value (every window had two equal channels): the first windows decide that for the
answers they gave, all windows for the answers of a second look and for the coverage record.

A supported pitch can be the 2nd, 3rd or 4th harmonic of a lower sound. A lower peak that would explain it is named in
``possible_sources``; one that has energy but lies too low to be told apart in this window in ``sources_not_checked``.
"""
from __future__ import annotations

import bisect
import math
import time
from pathlib import Path

from . import io
from .io import EarError, r
from .leadcheck import load_stereo, midi_hz, outside_error, outside_notes_text
from .stereo import LOSS_DB, ranges

SCHEMA_SUPPORT = "mabiear.note_support/1"
MODES = ("voice", "accompaniment")

WINDOW_TICKS = 24           # a sixteenth (quarter = 96)
LENGTHEN = 1.5              # times the shortest window that separates a low pitch from its neighbour
MAX_BELOW_FILE_DB = 50.0    # a sine below the sample peak of the whole file
NEAR_SILENT_DB = -60.0      # sample peak in dBFS: a file under it holds no sound to ask about
MAX_BELOW_DB = 20.0         # below the strongest searched pitch
MIN_ABOVE_DB = 6.0          # above both neighbouring semitones
SEARCH = (45, 85)           # MIDI, both ends included
SOURCES_BELOW = {2: 12, 3: 19, 4: 24}      # harmonic -> semitones from its fundamental
FLOOR_DB = -120.0
BLOCK_SEC = 30.0            # of the file read at once

# why a note is inconclusive, and why it is not measured
INCONCLUSIVE = ("no_sound", "quiet", "under_stronger", "no_separate_peak")
NOT_MEASURED = ("outside_recording", "cut_by_edge", "above_sample_rate", "window_too_short", "bad_samples")

METHOD = ("Hann-windowed projection of each channel on the exact pitch in the first sixteenth of the note, once more in a lengthened "
          "window for a low pitch that this cannot separate from its neighbours, or that is louder than both there without standing apart; "
          "level = mean of the channels' powers")


def note_name(p: int) -> str:
    return io.PITCH_NAMES[p % 12] + str(p // 12 - 1)


def shortest(pitch: int) -> float:
    """Seconds of the shortest window that tells the pitch from the semitone below it (the nearer one in Hz)."""
    return 1.0 / (midi_hz(pitch) - midi_hz(pitch - 1))


def separable(pitch: int, sec: float) -> bool:
    return sec >= shortest(pitch)


def file_peak_db(path: Path) -> float:
    """The sample peak (dBFS) of the channels that are read, over the whole file; broken samples left out."""
    return io.kept([path], ("peak",), lambda: _file_peak_db(path))


def _file_peak_db(path: Path) -> float:
    import numpy as np

    peak = 0.0
    try:
        for x, _ in io.audio_pieces(path):
            peak = max(peak, float(np.abs(np.nan_to_num(x[:, :2], nan=0.0, posinf=0.0, neginf=0.0)).max(initial=0.0)))
    except Exception as e:
        raise EarError("AUDIO_READ_FAILED", f"오디오를 읽지 못했습니다: {path}", {"path": str(path), "reason": str(e)})
    return io.db(peak, FLOOR_DB)


class Projector:
    """Levels of the semitones lo..hi in windows of one recording. The sines are made once for the longest window; a shorter
    window uses their beginning, so its length costs nothing."""

    def __init__(self, sr: int, lo: int, hi: int, longest: int):
        import numpy as np

        self.lo, self.hi = lo, hi
        phase = 2 * np.pi * midi_hz(np.arange(lo, hi + 1, dtype=float))[:, None] * (np.arange(longest) / sr)[None, :]
        self.cos, self.sin = np.cos(phase), np.sin(phase)
        self.windows: dict[int, object] = {}

    def levels(self, x):
        """x (n, 1 or 2) -> {pooled, mean: dB per semitone; channels: dB (semitones, channels); same: one signal}. None when a
        sample is not a finite number."""
        import numpy as np

        if not np.isfinite(x).all():
            return None
        same = x.shape[1] == 1 or bool(np.array_equal(x[:, 0], x[:, 1]))
        n = len(x)
        if n not in self.windows:
            w = np.hanning(n)
            self.windows[n] = w * (2 / w.sum())
        y = (x[:, :1] if same else x) * self.windows[n][:, None]
        re, im = self.cos[:, :n] @ y, self.sin[:, :n] @ y
        db = lambda p: np.maximum(10 * np.log10(np.maximum(p, 1e-30)), FLOOR_DB)                        # noqa: E731
        each = re ** 2 + im ** 2
        return {"pooled": db(each.mean(axis=1)), "mean": db(re.mean(axis=1) ** 2 + im.mean(axis=1) ** 2),
                "channels": np.repeat(db(each), 2, axis=1) if same else db(each), "same": same}


def above(level, i: int) -> float:
    """How far semitone i stands above the louder of its two neighbours (dB); negative = below it."""
    return level[i] - max(level[i - 1], level[i + 1])


def misses(level, i: int, strongest: float, least: float) -> list[str]:
    """What keeps semitone i from being a peak; nothing = it is one. least = the level a sound needs in this file."""
    if strongest < least:
        return ["no_sound"]
    return [k for k, bad in (("quiet", level[i] < least), ("under_stronger", strongest - level[i] > MAX_BELOW_DB),
                             ("no_separate_peak", above(level, i) < MIN_ABOVE_DB)) if bad]


def observe(lev: dict, lo: int, hi: int, pitch: int, sec: float, least: float) -> dict:
    """The record of one pitch from the levels of its window (lo..hi = the semitones they cover, one more on each side than are
    searched where the sample rate allows it, so that the ends of the range can be peaks too)."""
    level = lev["pooled"]
    i = pitch - lo
    first, last = min(SEARCH[0], pitch - 1), min(hi, max(SEARCH[1], pitch + 1))
    strongest = float(level[first - lo:last - lo + 1].max())
    is_peak = lambda p: not misses(level, p - lo, strongest, least)                                     # noqa: E731
    why = misses(level, i, strongest, least)
    at = lambda p: {"pitch": p, "name": note_name(p), "level_dbfs": r(level[p - lo], 2)}                # noqa: E731
    others = [p for p in range(max(first, lo + 1), min(last, hi - 1) + 1) if p != pitch and is_peak(p)]
    sources, unchecked = [], []
    for h, below in SOURCES_BELOW.items() if not why else ():
        p = pitch - below
        if p <= lo:
            continue
        if separable(p, sec):
            if is_peak(p):
                sources.append({**at(p), "harmonic": h})
        elif level[p - lo] >= max(least, strongest - MAX_BELOW_DB):
            unchecked.append(note_name(p))
    loss = float(level[i] - lev["mean"][i])
    return {"disposition": "inconclusive" if why else "supported", "reasons": why, "local_peak": set(why) <= {"under_stronger"},
            "level_dbfs": {"pooled": r(level[i], 2), "mean": r(lev["mean"][i], 2), "channels": [r(v, 2) for v in lev["channels"][i]]},
            "mean_loss_db": r(loss, 2), "cancellation": bool(not why and loss >= LOSS_DB),
            "below_strongest_db": r(strongest - level[i], 2),
            "above_neighbours_db": r(above(level, i), 2),
            "other_peaks": [at(p) for p in sorted(others, key=lambda p: -level[p - lo])],
            "possible_sources": sources, "sources_not_checked": unchecked}


def unmeasured(reason: str) -> dict:
    return {"disposition": "not_measured", "reasons": [reason], "local_peak": None, "level_dbfs": None, "mean_loss_db": None, "cancellation": False,
            "below_strongest_db": None, "above_neighbours_db": None, "other_peaks": [], "possible_sources": [],
            "sources_not_checked": []}


def read_levels(path: Path, sr: int, windows: set[tuple[int, int]], lo: int, hi: int) -> dict[tuple[int, int], dict | None | str]:
    """(start sample, length) -> its levels, each window measured once however many notes share it; the file is read in
    blocks. A window the file turns out to be too short for gives "cut_by_edge"."""
    out: dict = {}
    if not windows:
        return out
    pr = Projector(sr, lo, hi, max(n for _, n in windows))
    todo = sorted(windows)
    while todo:
        begin = todo[0][0]
        now = [w for w in todo if w[0] < begin + BLOCK_SEC * sr]
        todo = todo[len(now):]
        x, start = load_stereo(path, begin / sr, max(s + n for s, n in now) / sr, sr)
        off = round(start * sr)
        for s, n in now:
            cell = x[s - off:s - off + n, :2]
            out[s, n] = pr.levels(cell) if len(cell) == n else "cut_by_edge"
    return out


def counts(rows: list[dict]) -> dict:
    """What the recording answered. A note outside it is no answer and no failure to measure: it stands in no count."""
    rows = [x for x in rows if "outside_recording" not in x["reasons"]]
    c = {k: sum(x["disposition"] == k for x in rows) for k in ("supported", "inconclusive", "not_measured")}
    return {"notes": len(rows), **c, "cancellation": sum(x["cancellation"] for x in rows),
            "possible_overtone": sum(bool(x["possible_sources"]) for x in rows),
            "inconclusive_with_local_peak": sum(x["disposition"] == "inconclusive" and x["local_peak"] for x in rows),
            "lengthened_window": sum(x["window"] == "lengthened" for x in rows),
            "supported_in_lengthened_window": sum(x["window"] == "lengthened" and x["disposition"] == "supported" for x in rows)}


def gaps(rows: list[dict]) -> list[dict]:
    """Where the recording gave nothing to answer with: the notes that could not be measured and those with a
    silent range, by reason."""
    out = []
    for k in (*NOT_MEASURED, "no_sound"):
        xs = [x for x in rows if k in x["reasons"]]
        if xs:
            out.append({"reason": k, "notes": len(xs), "measures": ranges(sorted({x["measure"] for x in xs})),
                        "interval_sec": [min(x["window_sec"][0] for x in xs), max(x["window_sec"][1] for x in xs)],
                        "pitches": [note_name(p) for p in sorted({x["pitch"] for x in xs})]})
    return out


def attack_ticks(notes: list[dict]) -> dict[tuple[str, str], list[int]]:
    """Where each part starts a note, in order."""
    out: dict[tuple[str, str], set[int]] = {}
    for n in notes:
        out.setdefault((str(n.get("track")), str(n.get("part"))), set()).add(n["tick"])
    return {k: sorted(v) for k, v in out.items()}


def lengthened(n: dict, tmap, attacks: dict, start: int, sr: int, frames: int) -> tuple[int, int] | None:
    """The longer window of a low note (start sample, length); None when the note, its part or the file leaves no room for one that
    separates the pitch. For a high pitch it is shorter than a sixteenth: the caller compares."""
    ticks = attacks.get((str(n.get("track")), str(n.get("part"))), [])
    after = bisect.bisect_right(ticks, n["tick"])
    room = min([n["len"]] + [t - n["tick"] for t in ticks[after:after + 1]])
    a, b = tmap.span(n["tick"], room)
    k = min(math.ceil(LENGTHEN * shortest(n["pitch"]) * sr), math.floor((b - a) * sr), frames - start)
    return (start, k) if separable(n["pitch"], k / sr) else None


def look_again(n: dict, first: dict, lev, w: tuple[int, int], lo: int, tmap, attacks: dict, sr: int, frames: int) -> tuple[int, int] | None:
    """The longer window for a note whose first window w gave the answer ``first`` from the levels lev; None = that answer stands."""
    if first["reasons"] != ["no_separate_peak"] or not above(lev["pooled"], n["pitch"] - lo) > 0:
        return None
    longer = lengthened(n, tmap, attacks, w[0], sr, frames)
    return longer if longer is not None and longer[1] > w[1] else None


def readable(cells: dict) -> dict:
    return {w: c for w, c in cells.items() if isinstance(c, dict)}


def one_signal(cells: dict) -> bool | None:
    """Whether every window that was read has two equal channels (or the file has one); None when none was read."""
    done = readable(cells)
    return all(c["same"] for c in done.values()) if done else None


def run_support(path: Path, notes: list[dict], tmap, source: str, every: list[dict] | None = None) -> dict:
    """The records of the notes, the counts and the coverage record: what was read apart from what was found. every = all notes
    of the list the asked ones were chosen from: a part's next attack counts whether or not it is asked about."""
    t_start = time.perf_counter()
    info = io.probe(path)
    sr, frames = info["sample_rate"], info["frames"]
    peak = file_peak_db(path)
    least = peak - MAX_BELOW_FILE_DB if peak >= NEAR_SILENT_DB else math.inf
    attacks = attack_ticks(notes if every is None else every)
    lo = max(0, min(SEARCH[0] - 1, min(n["pitch"] for n in notes) - max(SOURCES_BELOW.values()) - 1))
    hi = max(SEARCH[1] + 1, max(n["pitch"] for n in notes) + 2)
    while hi > lo and midi_hz(hi) >= sr / 2:
        hi -= 1
    asked = []
    for n in notes:
        a = tmap.span(n["tick"], n["len"])[0]
        b = tmap.span(n["tick"], min(n["len"], WINDOW_TICKS))[1]
        s, k = round(a * sr), round((b - a) * sr)
        why = ("outside_recording" if s + k <= 0 or s >= frames else "cut_by_edge" if s < 0 or s + k > frames
               else "above_sample_rate" if n["pitch"] >= hi else None if separable(n["pitch"], k / sr) else "window_too_short")
        asked.append((a, b, (s, k), why, lengthened(n, tmap, attacks, s, sr, frames) if why == "window_too_short" else None))
    if all(why == "outside_recording" for *_, why, _ in asked):
        raise outside_error([x[0] for x in asked], [x[1] for x in asked], frames / sr, "음 첫머리")
    cells = read_levels(path, sr, {w for *_, w, why, _ in asked if why is None} | {x for *_, x in asked if x}, lo, hi)

    def answer(n, w, why):
        lev = None if why else cells[w]
        if not why and not isinstance(lev, dict):
            why = lev or "bad_samples"
        return unmeasured(why) if why else observe(lev, lo, hi, n["pitch"], w[1] / sr, least)

    firsts = [{"window_sec": [r(a, 3), r(b, 3)], **answer(n, w, why)} for n, (a, b, w, why, _) in zip(notes, asked)]
    again = [look_again(n, x, cells.get(w), w, lo, tmap, attacks, sr, frames) for n, (_, _, w, _, _), x in zip(notes, asked, firsts)]
    one_at_first = one_signal(cells)
    cells |= read_levels(path, sr, {x for x in again if x} - set(cells), lo, hi)
    done, one = readable(cells), one_signal(cells)                        # known for the measured windows only
    # a second window that cannot be read (broken samples) takes nothing from the answer of the first
    again = [x if x in done else None for x in again]

    rows = []
    for i, (n, (a, _, _, _, low), first, second) in enumerate(zip(notes, asked, firsts, again)):
        pos, measure, _ = tmap.pos(n["tick"])
        longer = low or second
        x = {"index": i + 1, "pos": pos, "measure": measure, "tick": n["tick"], "len": n["len"], "track": n.get("track"),
             "part": n.get("part"), "pitch": n["pitch"], "name": n["name"], "window": "lengthened" if longer else "sixteenth",
             **({"window_sec": [r(a, 3), r(a + longer[1] / sr, 3)], **answer(n, longer, None),
                 "first_window": {k: first[k] for k in ("window_sec", "disposition", "reasons")}} if longer
                else {**first, "first_window": None})}
        if x["level_dbfs"] and (one if second else one_at_first):         # a mono file and two equal channels are the same recording
            x["level_dbfs"]["channels"] = x["level_dbfs"]["channels"][:1]
        rows.append(x)
    c = counts(rows)
    read = {"role": "original", "source": source, "sample_rate": sr, "peak_dbfs": r(peak, 2), "different_channels": None if one is None else 1 if one else 2,
            "channels_not_read": max(0, info["channels"] - 2), "windows": len(done), "window_ticks": WINDOW_TICKS,
            "lengthened_windows": len({x for x in (*again, *(low for *_, low in asked)) if x} & set(done)),
            "interval_sec": [r(min(s for s, _ in done) / sr, 3), r(max(s + k for s, k in done) / sr, 3)] if done else None,
            "seconds_in_windows": r(sum(k for _, k in done) / sr, 2)}
    found = {**c, "inconclusive_reasons": {k: v for k in INCONCLUSIVE
                                           if (v := sum(k in x["reasons"] for x in rows if x["disposition"] == "inconclusive"))}}
    return {"counts": c, "coverage": {"read": read, "method": METHOD, "found": found, "gaps": gaps(rows)}, "notes": rows,
            "thresholds": {"min_level_dbfs": r(least, 2), "max_below_file_peak_db": MAX_BELOW_FILE_DB,
                           "near_silent_peak_dbfs": NEAR_SILENT_DB, "max_below_strongest_db": MAX_BELOW_DB, "lengthen": LENGTHEN,
                           "min_above_neighbours_db": MIN_ABOVE_DB, "cancellation_loss_db": LOSS_DB, "search_midi": list(SEARCH),
                           "level_floor_dbfs": FLOOR_DB},
            "timing_sec": {"total": r(time.perf_counter() - t_start, 2)}}


# ---------------------------------------------------------------- what the reader sees

EVIDENCE_TEXT = "그 높이의 소리가 녹음의 스펙트럼에 있는지를 보여 주는 근거이고, 악보는 편곡자가 정한다."
OPEN_TEXT = "보류와 재지 못함은 답을 얻지 못했다는 뜻이고, 그 음이 연주되지 않았다는 근거가 되지 않는다."
CAUTION_TEXT = ("읽는 법: 있음은 더 낮은 음의 배음이거나 다른 파트에서 새어 든 소리일 수도 있다. 보류와 재지 못함은 그 음이 연주되지 않았다는 근거가 "
                "아니다. 잰 창은 시간 지도가 놓은 음의 시작부터 16분음표까지(낮은 음 일부는 이웃 반음과 가르려고 더 길게)라, 지도가 "
                "수십 ms 어긋나면 답이 달라진다. 지도는 align 결과나 first_downbeat_sec로 확인한다.")
DISPOSITION_KO = {"supported": "있음", "inconclusive": "보류", "not_measured": "재지 못함"}
REASON_KO = {
    "no_sound": "그 순간 재는 음역이 조용함", "quiet": "그 높이의 소리가 작음", "under_stronger": f"같은 순간의 가장 센 소리보다 {MAX_BELOW_DB:g} dB 넘게 작음",
    "no_separate_peak": "이웃 반음과 뚜렷이 갈리지 않음", "outside_recording": "녹음 밖", "cut_by_edge": "녹음의 처음이나 끝에 걸림",
    "above_sample_rate": "녹음의 샘플레이트가 담지 못하는 높이", "window_too_short": "재는 시간이 짧아 이웃 반음과 가를 수 없는 높이",
    "bad_samples": "녹음의 값이 깨짐"}
LIMITS = [
    "있음은 그 높이에 따로 솟은 소리가 있다는 뜻이다. 어느 악기의 소리인지, 더 낮은 음의 배음인지, 다른 스템에서 새어 든 소리인지는 "
    "가르지 못한다. possible_sources는 2·3·4번째 배음이 이 음에 놓이는 낮은 소리만 찾는다.",
    OPEN_TEXT,
    "답은 시간 지도가 놓은 음의 시작에 대한 것이다. 창은 그 시작부터 16분음표까지(더 짧은 음은 그 끝까지)이고, 낮은 음은 더 길 수 있다. 음마다 "
    "window_sec에 있다. "
    "지도가 수십 ms만 어긋나도 답이 달라지고, 소리가 창보다 30–50 ms 늦게 시작해도 보류가 될 수 있다. 보류가 많으면 align 결과나 "
    "first_downbeat_sec부터 확인한다.",
    f"같은 순간의 가장 센 소리보다 {MAX_BELOW_DB:g} dB 넘게 작은 높이는, 따로 솟은 소리가 있어도 있음으로 적지 않고 보류로 적는다. 따로 솟은 소리가 "
    "있는지는 local_peak에 있다.",
    f"녹음에서 가장 큰 값보다 {MAX_BELOW_FILE_DB:g} dB 넘게 작은 소리는 세지 않는다. 가장 큰 값이 {NEAR_SILENT_DB:g} dBFS보다 작은 녹음은 거의 무음이라 "
    "있음을 적지 않는다.",
    "낮은 음은 늘린 창으로 한 번 더 잴 때가 있다. 16분음표 창으로 이웃 반음과 가를 수 없는 음(120 BPM에서는 D3 아래, 180 BPM에서는 A3 아래)과, "
    "그 창에서 양쪽 이웃 반음보다 크지만 뚜렷이 갈리지 않는다는 이유 하나로 보류가 된 음(120 BPM에서는 D3–G#3, 180 BPM에서는 A3–D#4)이다. 늘린 창은 "
    f"가르는 데 필요한 길이의 {LENGTHEN:g}배이고, 음의 끝과 같은 파트의 다음 음을 넘지 않는다. 앞의 음은 늘려도 가를 수 없으면 재지 못함으로 남는다. "
    "16분음표 창에서 이웃 반음보다 크지 않은 음과, 늘린 창이 16분음표보다 길어지지 않는 음은 처음 답을 그대로 둔다.",
    "늘린 창에서 얻은 답은 window에 lengthened로 적히고, 음의 시작 순간이 아니라 window_sec에 적힌 시간 전체에 대한 것이다. 그 답이 있음이면 그 시간 "
    "안에 그 높이가 울렸다는 뜻이고, 음의 시작보다 늦게 다른 파트에서 난 소리일 수도 있다. 16분음표 창의 답은 first_window에 있다.",
    "반음 간격으로 함께 울리는 두 음은 비슷한 크기이면 서로를 가려 둘 다 보류가 된다.",
    "A4 = 440 Hz로 조율한 높이만 잰다. 조율이 10–30센트 넘게 다른 녹음에서는 보류가 늘고, 창이 겨우 가르는 낮은 음이 먼저 그렇다.",
]


def pick(rows: list[dict], each: int) -> list[dict]:
    """At most three times ``each`` notes, in score order: all when they fit, else the first of those that need a look
    (inconclusive, cancelling, a possible overtone), filled up with the first of the others."""
    if len(rows) <= 3 * each:
        return rows
    out: dict[int, dict] = {}
    for want in (lambda x: x["disposition"] == "inconclusive", lambda x: x["cancellation"], lambda x: x["possible_sources"]):
        out.update({x["index"]: x for x in [x for x in rows if want(x) and x["index"] not in out][:each]})
    out.update({x["index"]: x for x in [x for x in rows if x["index"] not in out][:3 * each - len(out)]})
    return [out[k] for k in sorted(out)]


def _bars(ms: list[list[int]], most: int = 6) -> str:
    return ", ".join(f"{a}" if a == b else f"{a}–{b}" for a, b in ms[:most]) + (" …" if len(ms) > most else "") + "마디"


def gap_text(g: dict) -> str:
    return (f"{REASON_KO[g['reason']]} {g['notes']}음({_bars(g['measures'])}"
            + (f"; {g['pitches'][0]}–{g['pitches'][-1]}" if g["reason"] == "window_too_short" and len(g["pitches"]) > 1
               else f"; {g['pitches'][0]}" if g["reason"] == "window_too_short" else "") + ")")


def local_text(c: dict) -> str:
    return (f"따로 솟은 소리는 있지만 같은 순간의 가장 센 소리보다 {MAX_BELOW_DB:g} dB 넘게 작아 있음으로 적지 않은 음 "
            f"{c['inconclusive_with_local_peak']}")


def longer_text(c: dict) -> str:
    return (f"16분음표 창으로는 이웃 반음과 갈리지 않아 늘린 창으로 다시 잰 낮은 음 {c['lengthened_window']}(그 가운데 있음 "
            f"{c['supported_in_lengthened_window']}). 늘린 창의 있음은 시작 순간이 아니라 늘린 창 안에서 울렸다는 뜻이다")


def reply_text(res: dict) -> str:
    c, cov = res["counts"], res["coverage"]
    open_ = [x for x in res["notes"] if x["disposition"] == "inconclusive"]
    lines = [f"반주 {c['notes']}음을 음마다 쟀다: 있음 {c['supported']} · 보류 {c['inconclusive']} · 재지 못함 {c['not_measured']}. " + EVIDENCE_TEXT]
    extra = [f"좌우 평균에서 {LOSS_DB:g} dB 이상 작아지는 음 {c['cancellation']}"] if c["cancellation"] else []
    extra += [f"더 낮은 소리의 배음일 수도 있는 음 {c['possible_overtone']}"] if c["possible_overtone"] else []
    if extra:
        lines.append("있음 가운데 " + ", ".join(extra))
    if c["inconclusive_with_local_peak"]:
        lines.append("보류 가운데 " + local_text(c))
    if c["lengthened_window"]:
        lines.append(longer_text(c))
    if open_:
        lines.append("보류: " + ", ".join(f"{x['pos']} {x['name']}" for x in open_[:20]) + (" …" if len(open_) > 20 else ""))
    if here := [g for g in cov["gaps"] if g["reason"] != "outside_recording"]:
        lines.append("답이 없는 곳: " + ", ".join(gap_text(g) for g in here))
    lines += [outside_notes_text(g) for g in cov["gaps"] if g["reason"] == "outside_recording"]
    return "\n".join([*lines, CAUTION_TEXT, f"{res['timing_sec']['total']:.1f}초 걸림"])


def warnings(res: dict) -> list[str]:
    read = res["coverage"]["read"]
    n, peak = read["channels_not_read"], read["peak_dbfs"]
    return ([f"채널이 {n + 2}개인 녹음에서 앞의 두 채널만 쟀다. 나머지 {n}개에만 있는 소리는 이 결과에 없다"] if n else []) + (
        [f"녹음 전체에서 가장 큰 값이 {peak:.0f} dBFS라 거의 무음이다. 이 녹음으로는 답할 수 없다"] if res["thresholds"]["min_level_dbfs"] is None else [])


def _row(x: dict) -> str:
    lev = x["level_dbfs"]
    where = " ".join(str(v) for v in (x["track"], x["part"]) if v is not None)
    why = [REASON_KO[k] for k in x["reasons"]] + (["따로 솟은 소리는 있음"] if x["reasons"] and x["local_peak"] else [])
    why = f" ({', '.join(why)})" if why else ""
    others = [f"{p['name']} {p['level_dbfs']:.0f}" for p in x["other_peaks"][:5]] + (["…"] if len(x["other_peaks"]) > 5 else [])
    under = [f"{p['name']}의 {p['harmonic']}번째" for p in x["possible_sources"]] + [f"{p}는 가르지 못함" for p in x["sources_not_checked"]]
    return (f"| {x['index']} | {x['pos']} | {where} | {x['window_sec'][0]:.3f}–{x['window_sec'][1]:.3f}{' (늘린 창)' if x['window'] == 'lengthened' else ''} | {x['name']} | "
            f"{DISPOSITION_KO[x['disposition']]}{why} | " + (f"{lev['pooled']:.1f} | {x['mean_loss_db']:.1f}" if lev else "- | -")
            + (" (상쇄)" if x["cancellation"] else "") + f" | {', '.join(others)} | {', '.join(under)} |")


def markdown(doc: dict) -> str:
    c, read = doc["counts"], doc["coverage"]["read"]
    shown = pick(doc["notes"], 15)
    lines = ["# 반주 음의 근거 (lead_check, mode accompaniment)", "",
             f"원곡: `{Path(doc['inputs']['original_audio']).name}` ({read['source']}), 음 {c['notes']}개: **있음 {c['supported']} · "
             f"보류 {c['inconclusive']} · 재지 못함 {c['not_measured']}**. {doc['timing_sec']['total']:.1f}초 걸림.", "",
             f"> {EVIDENCE_TEXT}", ""]
    lines += [doc["marked"]["text"] + ".", ""] if doc.get("marked") else []
    lines += [f"- 경고: {w}" for w in doc["warnings"]] + ([""] if doc["warnings"] else [])
    lines += [CAUTION_TEXT, "", "## 무엇을 쟀나", "",
              "- " + {2: "왼쪽과 오른쪽을 따로 재고 세기를 합쳤다. 좌우에서 서로 지워지는 소리도 남는다.",
                      1: "잰 창에서는 채널이 하나이거나 좌우가 같다.",
                      None: "잰 창이 없어 좌우가 같은지 다른지 알 수 없다."}[read["different_channels"]],
              f"- 창 {read['windows']}개, 모두 {read['seconds_in_windows']:g}초"
              + (f"({read['interval_sec'][0]:g}초부터 {read['interval_sec'][1]:g}초 사이)" if read["interval_sec"] else "") + "."]
    lines += [f"- {longer_text(c)}."] if c["lengthened_window"] else []
    lines += [f"- 보류 가운데 {local_text(c)}."] if c["inconclusive_with_local_peak"] else []
    lines += [f"- {outside_notes_text(g)}." if g["reason"] == "outside_recording" else f"- 답이 없는 곳: {gap_text(g)}."
              for g in doc["coverage"]["gaps"]]
    lines += ["", "## 음마다", ""]
    if len(shown) < len(doc["notes"]):
        lines += [f"보류, 상쇄, 배음일 수 있는 음을 먼저 골라 {len(shown)}개만 적었다. 모든 음은 JSON의 notes에 있다.", ""]
    lines += ["| # | 위치 | 트랙·파트 | 잰 창(초) | 악보 음 | 결과 | 크기 dBFS | 좌우 평균에서 작아짐 dB | 같은 순간의 다른 소리 | 배음이라면 |",
              "|---:|---|---|---|---|---|---:|---:|---|---|"] + [_row(x) for x in shown]
    return "\n".join([*lines, "", "## 한계", "", *(f"- {t}" for t in LIMITS)]) + "\n"
