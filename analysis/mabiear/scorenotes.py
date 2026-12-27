"""Score notes (from a note list JSON) and the map from score ticks to seconds of the original recording.

Used by ``lead_check`` and ``vocal_agreement``. Notes come from a file the caller writes, usually the bridge's
``score_notes`` response saved as JSON. Accepted shapes (all ticks absolute, quarter = 96):

- a list of notes ``[{"tick", "len", "pitch", ...}, ...]``;
- one ``score_notes`` response ``{"notes": [...]}`` or ``{"parts": {"melody": [...], "song": [...]}}`` (all parts);
- a list of such responses (several tracks), or ``{"tracks": [<response>, ...]}``.

A note needs ``tick`` and ``len`` (ticks) and ``pitch``; ``sounding_pitch`` is used when present and
``pitch_mode`` is "sounding" (default). ``vel`` is optional (needed for the ``velocities`` filter). A note that makes no
sound - ``vel`` 0 (the end padding of a finished score, a spacer) or marked ``silent: true`` - is never judged: it is left
out and counted in ``skipped.silent``. Overlapping notes are allowed (the lead may be split over two tracks).

``role`` (written by ``score_notes`` for the notes it recognises by their shape): ``opening_cue`` and ``tuning_mark`` sound but
are no music of the song. They are left out only in the lead-in, see lead_in(). Elsewhere they are notes of the song that carry a
mark and are compared; the reply names a cue there, because the song then holds a figure of that shape. ``end_padding`` makes no
sound, so the rule above leaves it out; the mark only gives it its name in the reply. ``keep_marked`` reads the file as if it had
no marks.

Time map (one of):

- grid: ``bpm`` + ``first_downbeat_sec`` (+ ``time_signature``, ``measure_offset``): the stem-tool convention,
  tool measure ``measure_offset`` starts at ``first_downbeat_sec`` of the original, one constant tempo;
- ``render_meta`` + ``align_json``: the score tick of each render measure (meta ``measures[].tick``) and its
  original-time beats from the align result (``measures[].beats_orig``, ``orig_end_sec``), piecewise linear between
  beats (so a path mapping of ``align`` is followed), linear extrapolation outside. An align made with ``segments`` is
  several such maps (``align.map_pieces``): at a cut the recording jumps, and a note belongs to the piece it starts in.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import io
from .io import EarError, r
from .stems import TIME_LIMIT_SEC

TPQ = 96
CUE, TUNING, PADDING = "opening_cue", "tuning_mark", "end_padding"
MARK_KO = {CUE: "시그니처(신호음)로 표시된 음", TUNING: "조율음으로 표시된 음", PADDING: "끝 여백"}
PLACES_SHOWN = 8         # figures inside the music that the reply names one by one


def _note_rows(obj: Any) -> list[dict]:
    if isinstance(obj, list):
        if all(isinstance(x, dict) and "tick" in x for x in obj):
            return list(obj)
        out = []
        for x in obj:
            out += _note_rows(x)
        return out
    if isinstance(obj, dict):
        if isinstance(obj.get("tracks"), list) and "notes" not in obj and "parts" not in obj:
            return _note_rows(obj["tracks"])
        rows = []
        if isinstance(obj.get("notes"), list):
            rows += [dict(n, track=n.get("track", obj.get("track")), part=n.get("part", obj.get("part")))
                     for n in obj["notes"] if isinstance(n, dict)]
        if isinstance(obj.get("parts"), dict):
            for part, ns in obj["parts"].items():
                if isinstance(ns, list):
                    rows += [dict(n, track=n.get("track", obj.get("track")), part=n.get("part", part))
                             for n in ns if isinstance(n, dict)]
        return rows
    return []


def lead_in(marked: list[tuple], music: float, bar_of) -> set[int]:
    """Which marked notes are no music: the opening cue and the tuning notes beside it. marked: (key, role, tick in the score, len,
    source) of every sounding marked note of the file; music: the tick of its first sounding note without a mark; bar_of: tick ->
    measure. Returns the keys.

    A finished score has its cue in the first bar, before all music. A file may hold one part only, which can enter much later with
    a figure of that shape: so a figure (up to four notes of one source, each beginning where the last one ends) is left out only
    when it begins in the first bar and ends its attacks before the music, and always as a whole. A tuning note is left out in the
    bar of such a cue, and before the music in the bars of the lead-in or the bar after them, which was the first one before the
    score was finished. Without a cue: before the music in the first bar."""
    first, figures = bar_of(0), []
    for key, role, t, ln, src in sorted(marked, key=lambda x: x[2]):
        if role != CUE:
            continue
        f = next((f for f in figures if f["end"] == t and f["src"] == src and len(f["keys"]) < 4), None)
        if f is None:
            figures.append(f := {"src": src, "from": t, "keys": [], "ticks": []})
        f["keys"].append(key)
        f["ticks"].append(t)
        f["end"] = t + ln
    cues = [f for f in figures if bar_of(f["from"]) == first and f["ticks"][-1] < music]
    bars = {bar_of(t) for f in cues for t in f["ticks"]}
    last = max((bar_of(f["end"] + TPQ - 1) + 1 for f in cues), default=first)      # whole bars that hold the figure and a quarter
    return {k for f in cues for k in f["keys"]} | {
        key for key, role, t, *_ in marked if role == TUNING and (bar_of(t) in bars or (t < music and bar_of(t) <= last))}


def load_notes(path: Path, arg: str = "notes_json", pitch_mode: str = "sounding", velocities=None,
               tick_shift: int = 0, from_tick: int | None = None, to_tick: int | None = None, keep_marked: bool = False,
               bar_of=None) -> tuple[list[dict], dict]:
    """Notes sorted by tick: {tick, len, pitch, vel, track, part, name}. Returns (notes, info).

    bar_of: tick -> measure, for the bar of a cue; bars of 4/4 without it. info["marks"] (only when there are any): the marked notes among those asked
    for, {role, tick, kept}, for marked_block."""
    import json

    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise EarError("BAD_ARGUMENT", f"음 목록 JSON을 읽지 못했습니다: {path}", {"arg": arg, "reason": str(e)})
    rows = _note_rows(data)
    if not rows:
        raise EarError("BAD_ARGUMENT", "음 목록 JSON에 음이 없습니다(notes 목록, score_notes 응답, 또는 그 목록).",
                       {"arg": arg, "path": str(path)})
    vset = None if velocities is None else set(velocities)
    out, skipped = [], {"silent": 0, "velocity": 0, "range": 0, "no_pitch": 0}
    marks, marked, music = [], [], float("inf")
    for i, n in enumerate(rows):
        try:
            tick = int(n["tick"]) + int(tick_shift)
            ln = int(n["len"])
        except (KeyError, TypeError, ValueError):
            raise EarError("BAD_ARGUMENT", f"음 {i}에 tick/len이 없습니다.", {"arg": arg, "index": i})
        role = None if keep_marked else n.get("role")
        if n.get("silent") is True or n.get("vel") == 0:
            skipped["silent"] += 1
            if role == PADDING:
                marks.append({"role": PADDING, "tick": tick, "kept": False})
            continue
        at = tick - int(tick_shift)                          # its place in the score, where the first bar is
        if role in (CUE, TUNING):
            marked.append((i, role, at, ln, (n.get("track"), n.get("part"))))
        else:
            role, music = None, min(music, at)
        p = n.get("sounding_pitch") if pitch_mode == "sounding" and n.get("sounding_pitch") is not None else n.get("pitch")
        if isinstance(p, bool) or not isinstance(p, (int, float)):
            skipped["no_pitch"] += 1
            continue
        if vset is not None and n.get("vel") not in vset:
            skipped["velocity"] += 1
            continue
        if (from_tick is not None and tick < from_tick) or (to_tick is not None and tick >= to_tick):
            skipped["range"] += 1
            continue
        p = int(round(p))
        out.append({"tick": tick, "len": max(1, ln), "pitch": p, "vel": n.get("vel"), "track": n.get("track"),
                    "part": n.get("part"), "name": io.PITCH_NAMES[p % 12] + str(p // 12 - 1),
                    "written_pos": n.get("pos"), "role": role, "row": i})
    # the lead-in is a fact of the whole file, whichever of its notes were asked for
    gone = lead_in(marked, music, bar_of or (lambda t: t // (4 * TPQ))) if marked else set()
    marks += [{"role": x["role"], "tick": x["tick"], "kept": x["row"] not in gone} for x in out if x["role"]]
    left = [x for x in out if x["row"] in gone]
    out = [{k: v for k, v in x.items() if k not in ("role", "row")} for x in out if x["row"] not in gone]
    if left:
        skipped["marked"] = len(left)
    out.sort(key=lambda x: (x["tick"], x["pitch"]))
    if not out:
        raise EarError("BAD_ARGUMENT", "고른 조건에 맞는 음이 없습니다(velocities·범위·pitch_mode를 확인)."
                       + (f" 소리 없는 음 {skipped['silent']}개는 판정하지 않습니다." if skipped["silent"] else "")
                       + (only_marked_text(len(left)) if left else ""),
                       {"arg": arg, "skipped": skipped})
    return out, {"notes_in_file": len(rows), "notes_used": len(out), "skipped": skipped, "pitch_mode": pitch_mode,
                 "velocities": None if vset is None else sorted(vset), "tick_shift": int(tick_shift),
                 **({"marks": marks} if marks else {})}


def only_marked_text(n: int) -> str:
    return f" 시그니처나 조율음으로 표시된 음 {n}개는 견주지 않습니다(keep_marked: true면 견줌)."


def marked_block(marks: list[dict], pos_of) -> dict | None:
    """What was left out of the comparison because of its mark, for the result: per role how many notes and where the first and
    the last of them are (pos_of: tick -> position), the marked notes that were compared, and the sentence that says so. A cue
    inside the music also has its places, one [first, last] for each bar. None when nothing was left out and no cue stands
    inside the music."""
    def count(kept):
        got = {}
        for role in MARK_KO:
            ticks = sorted(m["tick"] for m in marks if m["role"] == role and m["kept"] is kept)
            if ticks:
                got[role] = {"notes": len(ticks), "first": pos_of(ticks[0]), "last": pos_of(ticks[-1])}
        return got

    def span(a, b):
        return a if a == b else f"{a}–{b}"

    def said(x):
        at = [span(*p) for p in x.get("places", [[x["first"], x["last"]]])]
        return f"{x['notes']}개({', '.join(at[:PLACES_SHOWN])}" + (f" 외 {len(at) - PLACES_SHOWN}곳" if len(at) > PLACES_SHOWN else "") + ")"

    out, kept = count(False), count(True)
    if CUE in kept:
        bars: dict[str, list[str]] = {}
        for p in (pos_of(t) for t in sorted(m["tick"] for m in marks if m["role"] == CUE and m["kept"])):
            bars.setdefault(p.split(":")[0], []).append(p)
        kept[CUE]["places"] = [[p[0], p[-1]] for p in bars.values()]
    if not out and CUE not in kept:
        return None
    say = [", ".join(f"{MARK_KO[k]} {said(x)}" for k, x in out.items()) + "는 녹음과 견주지 않았다"] if out else []
    if TUNING in kept:
        say.append(f"곡 안에 있는 조율음 {said(kept[TUNING])}는 견주었다")
    if CUE in kept:
        say.append(f"곡 안에 있는 {MARK_KO[CUE]} {said(kept[CUE])}는 곡의 음으로 보고 견주었다")
    if CUE in out or TUNING in out or CUE in kept:
        say.append("표시는 음의 모양을 보고 붙인 것이라 곡의 음이 섞일 수 있다")
    if CUE in out or TUNING in out:
        say.append("keep_marked: true면 모두 견준다")
    return {"left_out": out, "kept": kept, "text": ". ".join(say)}


class TickMap:
    """Score tick -> original seconds, and tick -> (pos, measure). One continuous map, or several pieces (align.Piece with
    x = ticks) when the align result has segments: the recording jumps where a piece starts."""

    def __init__(self, pieces: list, measures: list[tuple[int, int, int, int]], kind: str, info: dict):
        self.pieces = pieces
        self.measures = measures  # (measure, tick0, tpm, beat_ticks) sorted
        self.kind = kind
        self.info = info
        self.align = None  # the align result it was made from (its doubts are passed on by the tools)

    def sec(self, tick):
        """Original second at which something that starts at this tick starts (at a cut: the piece that begins there)."""
        from .align import pieces_orig

        return pieces_orig(self.pieces, tick)

    def span(self, tick: int, length: int) -> tuple[float, float]:
        """(start, end) of a note in the recording. A note held over a cut ends at the cut: what follows there in the
        recording is other music."""
        from .align import piece_at, piece_orig

        k = int(piece_at(self.pieces, tick))
        t0, end = float(piece_orig(self.pieces[k], tick)), tick + length
        while k + 1 < len(self.pieces) and end > self.pieces[k + 1].x[0] and self.pieces[k + 1].linked:
            k += 1
        if k + 1 < len(self.pieces):
            end = min(end, self.pieces[k + 1].x[0])
        return t0, float(piece_orig(self.pieces[k], end))

    def part(self, tick: int) -> int:
        """Number of real cuts before this tick: two notes with the same number are in unbroken music."""
        from .align import piece_at

        return self._part_of(int(piece_at(self.pieces, tick)))

    def _part_of(self, i: int) -> int:
        return sum(not p.linked for p in self.pieces[1:i + 1])

    def ticks(self, sec: float, early: float) -> tuple[list[tuple[float, int]], list[tuple[float, int]], bool]:
        """Inverse map (align.places), each place as (tick, part). First the places at which the score plays this moment
        of the recording: none when the arrangement leaves it out, two when it uses the passage twice. Then the starts of
        later passages whose first note this could be, sung up to ``early`` ticks ahead. Last, whether the arrangement
        leaves the recording (``leaves``) at one of the first places."""
        from .align import places

        ps = self.pieces
        main, near = places(ps, float(sec), early)
        whole = all(p.linked for p in ps[1:])
        at = lambda i, x: (x if whole else max(x, ps[i].x[0]), self._part_of(i))  # noqa: E731
        first = [at(i, x) for i, x in main]
        return first, [at(i, x) for i, x in near], any(self.leaves(k, early) for k, _ in first)

    def leaves(self, tick: float, early: float) -> bool:
        """Whether the arrangement leaves the recording within ``early`` ticks after this tick (a cut, or the end of a map
        with cuts): what is sung there may already belong to the music that is left out."""
        from .align import broken_after, piece_at

        i = int(piece_at(self.pieces, tick))
        return bool(tick >= self.pieces[i].x[-1] - early and broken_after(self.pieces, i))

    def sung_at(self, on: float, off: float, early: float) -> list[tuple[float, int, bool]]:
        """Where the score plays a note sung from ``on`` to ``off``: (tick, part, leaves), one entry per passage that plays
        it, each to be judged by its own notes.

        A note that starts up to ``early`` ticks ahead of a passage is that passage's first note when it sounds mostly after
        the start. Then every passage that starts there plays it, and so does one that runs on through that moment, but not
        one that ends there. Which passage plays the note is decided by the times alone, never by which one has it."""
        at, near, _ = self.ticks(on, early)
        first = [q for q in near if on + off > 2 * float(self.sec(q[0]))]
        if first:
            at = [q for q in at if not self.leaves(q[0], early)] + first
        return [(k, part, not near and self.leaves(k, early)) for k, part in at]

    def _measure_row(self, tick: int):
        rows = self.measures
        best = rows[0]
        for row in rows:
            if row[1] <= tick:
                best = row
            else:
                break
        m, t0, tpm, bt = best
        if tick < t0:  # before the table: count back with the first measure's length
            k = (t0 - tick + tpm - 1) // tpm
            return m - k, t0 - k * tpm, tpm, bt
        if tick >= t0 + tpm and best is rows[-1]:
            k = (tick - t0) // tpm
            return m + k, t0 + k * tpm, tpm, bt
        return best

    def pos(self, tick: int) -> tuple[str, int, int]:
        """("m:b:t", measure, beat)."""
        m, t0, tpm, bt = self._measure_row(int(tick))
        rr = int(tick) - t0
        return f"{m}:{rr // bt + 1}:{rr % bt}", m, rr // bt + 1

    def ticks_per_beat(self, tick: int) -> int:
        return self._measure_row(int(tick))[3]


def grid_map(bpm: float, first: float, num: int, den: int, measure_offset: int) -> TickMap:
    beat_ticks = 4 * TPQ // den
    tpm = num * beat_ticks
    tick0 = (measure_offset - 1) * tpm
    import numpy as np

    from .align import Piece

    q = 60.0 / bpm
    line = Piece(np.array([tick0, tick0 + 1000 * tpm], dtype=float),
                 np.array([first, first + 1000 * tpm / TPQ * q], dtype=float), 0.0)
    return TickMap([line], [(measure_offset, tick0, tpm, beat_ticks)], "grid",
                   {"bpm": bpm, "first_downbeat_sec": first, "time_signature": f"{num}/{den}",
                    "measure_offset": measure_offset})


def _sig_ticks(sig: str | None) -> tuple[int, int]:
    try:
        a, b = str(sig or "4/4").split("/")
        num, den = int(a), int(b)
        bt = 4 * TPQ // den
        return num * bt, bt
    except (ValueError, ZeroDivisionError):
        return 4 * TPQ, TPQ


def tempo_events(meta: dict) -> list[tuple[int, float]]:
    """The usable entries of a render meta's tempo_map, in order: (tick, bpm)."""
    return sorted((int(x["tick"]), float(x["bpm"])) for x in meta.get("tempo_map") or []
                  if isinstance(x, dict) and all(isinstance(x.get(k), (int, float)) and not isinstance(x[k], bool) for k in ("tick", "bpm"))
                  and x["bpm"] > 0)


def score_line(bars: list[dict], events: list[tuple[int, float]], from_tick: int | None = None):
    """The render's clock as a broken line (score ticks, render seconds), both arrays rising.

    bars: {tick, end_tick, start_sec, end_sec, beats (seconds), sig}, in score order. The knots are the bar lines, the beats and
    every tempo change in between: a tempo that changes inside a bar and comes out even at the bar line does not show at the bar
    lines. The tempo map only divides the time between two knots the bar table gives; from_tick before the first bar (a render
    that starts in the middle) is counted back with it, and is left out when there is no tempo map.
    """
    import numpy as np

    known: dict[int, float] = {}
    for b in bars:
        beats, length = b.get("beats") or [], b["end_tick"] - b["tick"]
        unit = next((u for u in (_sig_ticks(b.get("sig"))[1], TPQ) if len(beats) > 1 and -(-length // u) == len(beats)), None)
        known[b["tick"]] = float(b["start_sec"])
        if unit:
            known.update({b["tick"] + k * unit: float(s) for k, s in enumerate(beats) if k})
        known[b["end_tick"]] = float(b["end_sec"])
    t = np.array(sorted(known), dtype=float)
    s = np.maximum.accumulate([known[int(k)] for k in t])
    if not events:
        return t, s
    at, bpm = (np.array(z, dtype=float) for z in zip(*events))
    lo = t[0] if from_tick is None else min(float(from_tick), t[0])
    knots = np.unique([lo, *t, *at[(at > lo) & (at < t[-1])]])
    # quarters / bpm grows with time by the tempo map; between two known knots the known seconds are divided in its proportion
    edge = np.unique([lo, *at[at > lo], max(t[-1], at[-1]) + 1.0])
    pace = 1.0 / bpm[np.clip(np.searchsorted(at, edge[:-1], side="right") - 1, 0, None)]
    clock = lambda k: np.interp(k, edge, np.concatenate([[0.0], np.cumsum(np.diff(edge) * pace)]))  # noqa: E731
    sec = np.interp(clock(knots), clock(t), s)
    return knots, np.where(knots < t[0], s[0] - (clock(t[0]) - clock(knots)) / TPQ * 60.0, sec)


def meta_align_map(meta_path: Path, align_path: Path) -> TickMap:
    import numpy as np

    from .align import KNOT_TOL, Piece, map_pieces, repair_loaded

    raw = io.read_json(meta_path, "render_meta")
    if raw.get("schema") != io.META_SCHEMA:
        raise EarError("META_INVALID", f"메타 스키마가 '{io.META_SCHEMA}'가 아닙니다.", {"path": str(meta_path)})
    al = io.read_json(align_path, "align_json")
    if not isinstance(al.get("measures"), list) or not al["measures"]:
        raise EarError("BAD_ARGUMENT", "align_json에 measures가 없습니다.", {"path": str(align_path)})
    al = repair_loaded(al)
    am = {m["measure"]: m for m in al["measures"] if isinstance(m, dict) and "measure" in m}
    ms = [m for m in raw.get("measures") or [] if isinstance(m, dict) and "tick" in m and m.get("measure") in am]
    ms.sort(key=lambda m: int(m["tick"]))
    rows, table, rt, tt = [], [], [], []  # rt -> tt: render seconds of the align table -> score ticks
    events = tempo_events(raw)
    for i, m in enumerate(ms):
        tpm, bt = _sig_ticks(m.get("sig"))
        t0, a = int(m["tick"]), dict(am[m["measure"]])
        t1 = t0 + tpm
        if i + 1 < len(ms) and ms[i + 1]["measure"] == m["measure"] + 1:
            t1 = int(ms[i + 1]["tick"])
        a["render_start_sec"] = r0 = float(a.get("render_start_sec", m["start_sec"]))
        a["render_end_sec"] = r1 = float(a.get("render_end_sec", m["end_sec"]))
        a["beats_orig"] = a.get("beats_orig") or [a["orig_start_sec"]]
        # the render's own clock inside this bar, laid between the bar lines of the align table
        lt, ls = score_line([{**m, "tick": t0, "end_tick": max(t0 + 1, t1), "start_sec": r0, "end_sec": r1, "beats": [
            r0 + (float(x) - float(m["start_sec"])) * (r1 - r0) / max(1e-9, float(m["end_sec"]) - float(m["start_sec"]))
            for x in m.get("beats") or []]}], events)
        if len(a.get("beats_render") or []) != len(a["beats_orig"]):
            a["beats_render"] = np.interp([t0 + k * bt for k in range(len(a["beats_orig"]))], lt, ls).tolist()
        table.append(a)
        clock = {t0 + k * bt: float(x) for k, x in enumerate(a["beats_render"])}
        clock = {**dict(zip(lt.astype(int).tolist(), ls.tolist())), **clock, t0: r0, t1: r1}
        ks = sorted(clock)
        rt += np.maximum.accumulate([clock[k] for k in ks]).tolist()
        tt += ks
        rows.append((int(m["measure"]), t0, tpm, bt))
    if not rows:
        raise EarError("BAD_ARGUMENT", "render_meta와 align_json의 마디가 맞지 않습니다(같은 렌더의 결과인지 확인).",
                       {"render_meta": str(meta_path), "align_json": str(align_path)})
    pieces = []
    for p in map_pieces({**al, "measures": table}):  # with the render's knots between the beats of the align table
        x = np.array(rt)
        x = np.unique([*p.x, *x[np.abs(x[:, None] - p.x[None, :]).min(axis=1) > KNOT_TOL]])
        x = x[(x >= p.x[0]) & (x <= p.x[-1])]
        pieces.append(Piece(np.interp(x, rt, tt), np.interp(x, p.x, p.y), p.jump))
    tmap = TickMap(pieces, rows, "render_meta+align_json",
                   {"render_meta": str(meta_path), "align_json": str(align_path),
                    "mapping_used": al.get("mapping_used"), "offset_sec": al.get("offset_sec"),
                    "tempo_ratio": al.get("tempo_ratio")})
    tmap.align = al
    return tmap


def build_map(bpm, first_downbeat_sec, time_signature, measure_offset, render_meta, align_json) -> TickMap:
    """Server-side argument check for the two time-map forms (exactly one)."""
    from .stems import parse_time_signature

    grid_given = bpm is not None or first_downbeat_sec is not None
    meta_given = render_meta is not None or align_json is not None
    if grid_given == meta_given:
        raise EarError("BAD_ARGUMENT", "시간 지도는 bpm + first_downbeat_sec(격자) 또는 render_meta + align_json 중 "
                       "하나만 줍니다.", {"bpm": bpm, "first_downbeat_sec": first_downbeat_sec,
                                          "render_meta": render_meta, "align_json": align_json})
    if grid_given:
        if bpm is None or first_downbeat_sec is None:
            raise EarError("BAD_ARGUMENT", "격자 시간 지도는 bpm과 first_downbeat_sec가 모두 필요합니다.", {})
        for k, v in (("bpm", bpm), ("first_downbeat_sec", first_downbeat_sec)):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) == float("inf"):
                raise EarError("BAD_ARGUMENT", f"'{k}'는 유한한 숫자여야 합니다.", {k: str(v)})
        if abs(first_downbeat_sec) > TIME_LIMIT_SEC:
            raise EarError("BAD_ARGUMENT", f"'first_downbeat_sec'가 범위(±{TIME_LIMIT_SEC:.0f}초) 밖입니다.",
                           {"first_downbeat_sec": str(first_downbeat_sec)[:40]})
        if not 20 <= bpm <= 400:
            raise EarError("BAD_ARGUMENT", "'bpm'이 범위(20~400) 밖입니다.", {"bpm": bpm})
        mo = 1 if measure_offset is None else measure_offset
        if isinstance(mo, bool) or not isinstance(mo, int) or not 1 <= mo <= 100000:
            raise EarError("BAD_ARGUMENT", "'measure_offset'은 1 이상 정수입니다.", {"measure_offset": measure_offset})
        num, den = parse_time_signature(time_signature or "4/4")
        return grid_map(float(bpm), float(first_downbeat_sec), num, den, mo)
    if render_meta is None or align_json is None:
        raise EarError("BAD_ARGUMENT", "render_meta와 align_json을 함께 줍니다.", {})
    return meta_align_map(io.input_file(render_meta, "render_meta"), io.input_file(align_json, "align_json"))


def check_velocities(v) -> list[int] | None:
    if v is None:
        return None
    if not isinstance(v, list) or not v or not all(isinstance(x, int) and not isinstance(x, bool) for x in v):
        raise EarError("BAD_ARGUMENT", "'velocities'는 정수 목록입니다(예: [12]).", {"velocities": v})
    return v


def key_profile_pcs(key: str | None) -> set[int] | None:
    """Scale pitch classes of "D major" / "F#m" / "C" (None for None/"none")."""
    if key in (None, "none"):
        return None
    from .chords import parse_key

    root, mode = parse_key(key)
    steps = (0, 2, 3, 5, 7, 8, 10) if mode == "minor" else (0, 2, 4, 5, 7, 9, 11)
    return {(root + s) % 12 for s in steps}


def estimate_key(notes: list[dict]) -> tuple[str, set[int], float]:
    """Krumhansl key of the score notes weighted by length. Returns (name, scale pcs, r)."""
    import numpy as np

    major = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
    minor = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
    h = np.zeros(12)
    for n in notes:
        h[n["pitch"] % 12] += n["len"]
    best = (-2.0, 0, False)
    for root in range(12):
        for prof, mn in ((major, False), (minor, True)):
            c = float(np.corrcoef(h, np.roll(prof, root))[0, 1]) if h.std() > 0 else 0.0
            if c > best[0]:
                best = (c, root, mn)
    c, root, mn = best
    steps = (0, 2, 3, 5, 7, 8, 10) if mn else (0, 2, 4, 5, 7, 9, 11)
    return f"{io.PITCH_NAMES[root]} {'minor' if mn else 'major'}", {(root + s) % 12 for s in steps}, r(c, 3)
