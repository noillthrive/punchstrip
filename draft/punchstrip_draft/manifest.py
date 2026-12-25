"""Corrections manifest (optional JSON input), like the sheet-music route where a reviewer with eyes or ears supplies
corrections.

Which bar numbers:
- grid.tempo_fold and grid.bar1_shift_beats refer to the AUTOMATIC grid (the report of a run without a manifest).
  bar1_shift_beats moves every barline by N beats; when that puts a new barline before the old bar 1, a new bar 1 is
  added and every later bar number grows by one (read the new report before writing note edits).
- grid.meter_changes are counted from bar 1 of the corrected grid and applied in ascending bar order (whatever their
  order in the list): "bar 107 is 2/4" means the 107th bar of the song with the changes at lower bars already applied. With meter_changes, automatic re-phasing is off
  unless "auto_rephase": true (the reviewer owns the meter map). Where two entries overlap, the later one has the bars
  it names. An entry the grid cannot hold is refused (exit 3) with what to give instead.
- lead/bass edits and "reviewed" refer to the corrected grid (the report of the run with this manifest's grid part).
  Without grid edits the corrected grid is the automatic grid.

{
  "schema": "punchstrip-draft/manifest-1",
  "grid": {
    "meter": "6/8",                                   # base meter instead of the detected one
    "tempo_bpm": 97,                                  # the song's quarter-note tempo: picks the beat level (the detected
                                                      # beat x2, x3, x1/2, x1/3 when that matches); the MIDI tempo stays
                                                      # the measured one, a difference of 1 BPM or more is an event
    "tempo_fold": [{"bars": [33, 48], "factor": 2}],   # in a bar range (no bars = all): x2, x3, x0.5, x0.333 the detected
                                                      # beat, or 1 = keep the detected beat (no automatic folding there)
    "bar1_shift_beats": 1,                            # move every barline by N beats (+ later, - earlier)
    "meter_changes": [{"bar": 107, "ts": "2/4", "bars": 1}],
    "auto_rephase": true
  },
  "lead": {
    "octave": [{"bars": [17, 24], "shift": -12}],
    "voice":  [{"bars": [17, 20], "use": "lower"}],   # upper | lower (second pitch of the two-pitch test) | mute
    "drop":   [{"pos": "33:2:0", "pitch": 64}],        # pitch optional
    "replace": [{"pos": "33:2:0", "pitch": 66}]
  },
  "bass": {"octave": [...], "drop": [...], "replace": [...],
           "repeats": [{"bars": [9, 16], "mode": "merge"}]},   # same-pitch repeats: split | merge | none in a bar range
  "reviewed": [{"bars": [1, 40], "by": "listening agent"}]   # bars where a reviewer answered every question
}
Headline 'checked' needs `reviewed` ranges that together cover EVERY bar of the song (every section's questions,
including the standing ones), not only the red sections.
Grid keys change the grid stage and everything placed on it; lead/bass keys change only the final assembly.

Validation happens in two steps, both before anything is computed or written: `validate` checks the shape and types
of the whole file, `check_ranges` checks bar numbers and positions against the song once its grid is known. Every
problem is reported (one line each) and nothing of the manifest is applied.
"""
from __future__ import annotations

import json
from pathlib import Path

from .cache import key_of
from .grid import Grid
from .notes import PITCH_GIVEN, Note

SCHEMA = "punchstrip-draft/manifest-1"
NL = chr(10)
FACTORS = (2.0, 3.0, 0.5, 1 / 3, 1.0)
REPEAT_MODES = ("split", "merge", "none")


class ManifestError(ValueError):
    """One line per problem in the message."""


def _isint(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _isnum(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _bars(x, what, P, required=True):
    if "bars" not in x:
        if required:
            P.append(f"{what}: 'bars'(마디 범위 [시작, 끝])가 필요합니다.")
        return None
    b = x["bars"]
    if not (isinstance(b, list) and len(b) == 2 and all(_isint(v) for v in b) and b[0] >= 1 and b[1] >= b[0]):
        P.append(f"{what}: 'bars'는 [시작 마디, 끝 마디] 정수 두 개(1 이상, 시작 <= 끝)여야 합니다: {json.dumps(b, ensure_ascii=False)}")
        return None
    return b


def _ts(s, what, P):
    try:
        if not isinstance(s, str):
            raise ValueError
        n, d = (int(v) for v in s.split("/"))
    except ValueError:
        P.append(f"{what}: 박자 {json.dumps(s, ensure_ascii=False)}를 읽지 못했습니다(예: \"2/4\", \"6/8\").")
        return None
    if not (1 <= n <= 32 and d in (2, 4, 8, 16)):
        P.append(f"{what}: 박자 '{s}'는 쓸 수 없습니다(분자 1–32, 분모 2·4·8·16).")
        return None
    return f"{n}/{d}"


def _pos(s, what, P):
    try:
        if not isinstance(s, str):
            raise ValueError
        m, b, t = (int(v) for v in s.split(":"))
        if m < 1 or b < 1 or t < 0:
            raise ValueError
    except ValueError:
        P.append(f"{what}: 위치 {json.dumps(s, ensure_ascii=False)}는 '마디:박:틱'(틱은 4분음표 = 96) 형식이어야 합니다.")
        return None
    return f"{m}:{b}:{t}"


def _keys(x, allowed, what, P) -> bool:
    if not isinstance(x, dict):
        P.append(f"{what}: JSON 객체 {{...}}여야 합니다: {json.dumps(x, ensure_ascii=False)[:80]}")
        return False
    extra = sorted(set(x) - set(allowed))
    if extra:
        P.append(f"{what}: 모르는 항목 {extra} (쓸 수 있는 것: {sorted(allowed)})")
    return True


def _list(parent: dict, key: str, what, P) -> list:
    """parent[key] as a list: absent = []; present it must be a list (null, an object, a string are problems)."""
    if key not in parent:
        return []
    x = parent[key]
    if not isinstance(x, list):
        P.append(f"{what}: 목록 [...]이어야 합니다: {json.dumps(x, ensure_ascii=False)[:80]}")
        return []
    return x


def _section(m: dict, key: str, P) -> dict | None:
    """A top-level section (grid, lead, bass): absent = {}; present it must be an object ([], 0, false, null, "" are
    problems, not 'nothing')."""
    if key not in m:
        return {}
    if not isinstance(m[key], dict):
        P.append(f"{key}: JSON 객체 {{...}}여야 합니다: {json.dumps(m[key], ensure_ascii=False)[:80]}")
        return None
    return m[key]


def _overlaps(items, what, P) -> None:
    """Bar ranges of one list must not overlap (two settings for the same bar contradict each other)."""
    rs = sorted((x["bars"][0], x["bars"][1], i) for i, x in enumerate(items)
                if isinstance(x, dict) and isinstance(x.get("bars"), list) and len(x["bars"]) == 2
                and all(_isint(v) for v in x["bars"]))
    for (a0, a1, i), (b0, b1, j) in zip(rs, rs[1:]):
        if b0 <= a1:
            P.append(f"{what}[{i}]과 {what}[{j}]의 마디 범위 {a0}-{a1}, {b0}-{b1}이(가) 겹칩니다. 한 마디에는 설정 하나만 "
                     "줄 수 있습니다.")


MAX_BYTES = 1 << 20          # 1 MiB: a hand-written or agent-written manifest is a few KB


def load(path: Path | None) -> dict:
    if path is None:
        return {}
    path = Path(path)
    if path.is_dir():
        raise ManifestError(f"매니페스트 경로가 파일이 아니라 폴더입니다: {path}")
    if not path.is_file():
        raise ManifestError(f"매니페스트 파일이 없습니다: {path}")
    try:
        size = path.stat().st_size
        if size > MAX_BYTES:
            raise ManifestError(f"매니페스트가 너무 큽니다({size / 2**20:.1f} MB, 최대 {MAX_BYTES // 2**20} MB). 손으로 "
                                "적는 고칠 거리 목록이라 보통 몇 KB입니다. 파일이 맞는지 확인하세요.")
        text = path.read_text(encoding="utf-8-sig")
    except OSError as e:
        raise ManifestError(f"매니페스트를 읽지 못했습니다: {type(e).__name__}") from e
    except UnicodeDecodeError:
        raise ManifestError("매니페스트를 읽지 못했습니다: UTF-8 텍스트가 아닙니다.") from None
    try:
        m = json.loads(text)
    except RecursionError:
        raise ManifestError("매니페스트의 괄호가 너무 깊게 겹쳐 있습니다. JSON 구조를 확인하세요.") from None
    except ValueError as e:
        raise ManifestError(f"매니페스트를 JSON으로 읽지 못했습니다: {e}") from e
    try:
        return validate(m)
    except RecursionError:
        raise ManifestError("매니페스트의 괄호가 너무 깊게 겹쳐 있습니다. JSON 구조를 확인하세요.") from None


def validate(m: dict) -> dict:
    """Check the shape and types of the whole manifest. Raises ManifestError listing every problem."""
    P: list[str] = []
    if not isinstance(m, dict):
        raise ManifestError("매니페스트는 JSON 객체 {...}여야 합니다.")
    if m.get("schema", SCHEMA) != SCHEMA:
        P.append(f"schema는 '{SCHEMA}'여야 합니다.")
    _keys(m, {"schema", "note", "grid", "lead", "bass", "reviewed"}, "매니페스트", P)
    g = _section(m, "grid", P)
    if g is not None and _keys(g, {"meter", "tempo_fold", "tempo_bpm", "bar1_shift_beats", "meter_changes",
                                   "auto_rephase"}, "grid", P):
        if "meter" in g:
            ts = _ts(g["meter"], "grid.meter", P)
            if ts:
                g["meter"] = ts
        folds = _list(g, "tempo_fold", "grid.tempo_fold", P)
        for i, f in enumerate(folds):
            w = f"grid.tempo_fold[{i}]"
            if _keys(f, {"bars", "factor"}, w, P):
                _bars(f, w, P, required=False)
                fac = f.get("factor")
                if not _isnum(fac) or not any(abs(float(fac) - x) < 0.01 for x in FACTORS):
                    P.append(f"{w}: factor는 숫자 2, 3, 0.5, 0.333 또는 1(접지 않음)입니다: {json.dumps(fac, ensure_ascii=False)}")
        if len(folds) > 1 and any(isinstance(f, dict) and "bars" not in f for f in folds):
            P.append("grid.tempo_fold: 'bars'가 없는 항목(곡 전체)은 다른 항목과 함께 쓸 수 없습니다(범위가 겹칩니다).")
        _overlaps(folds, "grid.tempo_fold", P)
        if "tempo_bpm" in g and not (_isnum(g["tempo_bpm"]) and 32 <= float(g["tempo_bpm"]) <= 255):
            P.append(f"grid.tempo_bpm은 32–255 사이의 숫자입니다(게임의 템포 범위): {json.dumps(g['tempo_bpm'], ensure_ascii=False)}")
        if "bar1_shift_beats" in g and not (_isint(g["bar1_shift_beats"]) and abs(g["bar1_shift_beats"]) <= 16):
            P.append("grid.bar1_shift_beats는 -16에서 16 사이의 정수(박 수)입니다.")
        if "auto_rephase" in g and not isinstance(g["auto_rephase"], bool):
            P.append("grid.auto_rephase는 true 또는 false입니다.")
        changes = _list(g, "meter_changes", "grid.meter_changes", P)
        seen = {}
        for i, c in enumerate(changes):
            if isinstance(c, dict) and _isint(c.get("bar")):
                if c["bar"] in seen:
                    P.append(f"grid.meter_changes[{seen[c['bar']]}]과 [{i}]가 같은 마디 {c['bar']}를 바꿉니다. 한 마디에는 "
                             "박자 하나만 줄 수 있습니다.")
                seen.setdefault(c["bar"], i)
        for i, c in enumerate(changes):
            w = f"grid.meter_changes[{i}]"
            if not _keys(c, {"bar", "ts", "bars"}, w, P):
                continue
            if not _isint(c.get("bar")) or c["bar"] < 1:
                P.append(f"{w}: 'bar'(1 이상의 정수 마디 번호)가 필요합니다.")
            ts = _ts(c.get("ts"), w, P)
            if ts:
                c["ts"] = ts
            nb = c.get("bars", 1)
            if not _isint(nb) or not 1 <= nb <= 64:
                P.append(f"{w}: 'bars'(그 박자로 쓸 마디 수)는 1–64의 정수입니다: {json.dumps(nb, ensure_ascii=False)}")
            else:
                c["bars"] = nb
    for role in ("lead", "bass"):
        r = _section(m, role, P)
        allowed = {"octave", "voice", "drop", "replace"} if role == "lead" else {"octave", "drop", "replace", "repeats"}
        if r is None or not _keys(r, allowed, role, P):
            continue
        for kind in ("octave", "voice", "repeats"):
            if kind in allowed:
                _overlaps(_list(r, kind, f"{role}.{kind}", []), f"{role}.{kind}", P)
        for i, o in enumerate(_list(r, "octave", f"{role}.octave", P)):
            w = f"{role}.octave[{i}]"
            if _keys(o, {"bars", "shift"}, w, P):
                _bars(o, w, P)
                sh = o.get("shift")
                if not (_isint(sh) and sh % 12 == 0 and sh != 0 and abs(sh) <= 36):
                    P.append(f"{w}: 'shift'는 12의 배수(±12, ±24, ±36)입니다: {json.dumps(sh, ensure_ascii=False)}")
        for i, v in enumerate(_list(r, "voice", f"{role}.voice", P)):
            w = f"{role}.voice[{i}]"
            if _keys(v, {"bars", "use"}, w, P):
                _bars(v, w, P)
                if v.get("use") not in ("upper", "lower", "mute"):
                    P.append(f"{w}: 'use'는 upper, lower, mute 중 하나입니다.")
        for kind in ("drop", "replace"):
            for i, d in enumerate(_list(r, kind, f"{role}.{kind}", P)):
                w = f"{role}.{kind}[{i}]"
                if not _keys(d, {"pos", "pitch"}, w, P):
                    continue
                pos = _pos(d.get("pos"), w, P)
                if pos:
                    d["pos"] = pos
                pitch = d.get("pitch")
                if kind == "replace" and pitch is None:
                    P.append(f"{w}: 새 'pitch'(MIDI 번호 0–127)가 필요합니다.")
                elif pitch is not None and not (_isint(pitch) and 0 <= pitch <= 127):
                    P.append(f"{w}: 'pitch'는 MIDI 번호(0–127 정수)입니다: {json.dumps(pitch, ensure_ascii=False)}")
        for i, x in enumerate(_list(r, "repeats", f"{role}.repeats", P)):
            w = f"{role}.repeats[{i}]"
            if _keys(x, {"bars", "mode"}, w, P):
                _bars(x, w, P)
                if x.get("mode") not in REPEAT_MODES:
                    P.append(f"{w}: 'mode'는 split, merge, none 중 하나입니다.")
    for i, r in enumerate(_list(m, "reviewed", "reviewed", P)):
        w = f"reviewed[{i}]"
        if _keys(r, {"bars", "by", "note"}, w, P):
            _bars(r, w, P)
    if P:
        raise ManifestError("\n".join(P))
    return m


def _n(v: int) -> str:
    """A bar number for a message: huge numbers shortened (a 31-digit bar number is a typo)."""
    t = str(v)
    return t if len(t) <= 9 else f"{t[:3]}…({len(t)}자리 수)"


def _beats_in(ts: str) -> tuple[int, int]:
    """(beats in the bar as the bridge counts them, ticks at 96 per quarter per beat)."""
    n, d = (int(x) for x in ts.split("/"))
    return n, 96 * 4 // d


def check_ranges(m: dict, base: Grid, grid: Grid) -> None:
    """Bar numbers and positions against the song (base = automatic grid, grid = corrected grid). Raises
    ManifestError listing every problem; called before any output is written."""
    P: list[str] = []
    nb, ng = len(base.bars), len(grid.bars)

    def rng(x, what, n, which):
        b = x.get("bars")
        if b and b[1] > n:
            P.append(f"{what}: 마디 {b[0]}-{_n(b[1])}이(가) 곡 길이({which} {n}마디)를 넘습니다.")

    g = grid_part(m)
    for i, f in enumerate(g.get("tempo_fold") or []):
        rng(f, f"grid.tempo_fold[{i}]", nb, "자동 격자")
    for role in ("lead", "bass"):
        r = m.get(role) or {}
        for kind in ("octave", "voice", "repeats"):
            for i, x in enumerate(r.get(kind) or []):
                rng(x, f"{role}.{kind}[{i}]", ng, "고친 격자")
        for kind in ("drop", "replace"):
            for i, d in enumerate(r.get(kind) or []):
                bar, beat, tick = (int(v) for v in d["pos"].split(":"))
                if bar > ng:
                    P.append(f"{role}.{kind}[{i}]: 위치 {d['pos'][:40]}의 마디 {_n(bar)}가 곡 길이(고친 격자 {ng}마디)를 넘습니다.")
                    continue
                nbeat, bt = _beats_in(grid.bars[bar - 1].ts)
                if beat > nbeat or tick >= bt:
                    P.append(f"{role}.{kind}[{i}]: 위치 {d['pos']}가 마디 {bar}({grid.bars[bar - 1].ts}) 안에 없습니다 "
                             f"(박 1–{nbeat}, 틱 0–{bt - 1}).")
    for i, r in enumerate(m.get("reviewed") or []):
        rng(r, f"reviewed[{i}]", ng, "고친 격자")
    if P:
        raise ManifestError("\n".join(P))


def grid_part(m: dict) -> dict:
    return m.get("grid") or {}


def grid_key(m: dict) -> str:
    return key_of(grid_part(m))


def grid_args(m: dict, base: Grid, beats, downbeats):
    """-> (beats, kwargs for build_grid). tempo_fold ranges are read on the automatic grid and passed as overrides
    (the reviewer's beat level wins over the automatic folding in that range); meter changes are placed by
    corrected_grid."""
    g = grid_part(m)
    overrides = []
    for f in g.get("tempo_fold") or []:
        b = f.get("bars")
        t0, t1 = (base.bar_span(*b) if b else (-1e9, 1e9))
        overrides.append((t0, t1, float(f["factor"])))
    has_mc = bool(g.get("meter_changes"))
    kw = {"forced_ts": g.get("meter"), "downbeat_shift_beats": int(g.get("bar1_shift_beats", 0)),
          "meter_changes": [], "auto_rephase": bool(g.get("auto_rephase", not has_mc)), "tempo_bpm": g.get("tempo_bpm"),
          "fold_overrides": overrides}
    return beats, kw


def _refusal(m: dict, base: Grid, beats, downbeats, onsets, duration: float, why: Exception) -> str:
    """The message when the recording's own grid is fine and the one with the manifest's grid part cannot be built
    (`why`): each entry that causes it, what goes wrong, and what to write instead. What is proposed was tried first, in
    its place among the other entries: it is a valid manifest and its grid can be built. The recording is not to blame
    here, so the advice of `why` about the music is left out."""
    from .grid import BarOneError, GridError, GridManifestProblem, build_grid
    part = {k: v for k, v in grid_part(m).items() if k != "meter_changes"}
    folds = part.pop("tempo_fold", None) or []

    def fails(p, f=()):
        """The error of this grid part, as a manifest or as a grid; None when it works."""
        try:
            whole = validate({"grid": {**p, **({"tempo_fold": list(f)} if f else {})}})
            beats2, kw = grid_args(whole, base, beats, downbeats)
            build_grid(beats2, downbeats, onsets, duration, **kw)
        except (ManifestError, GridError, GridManifestProblem) as e:
            return e
        return None

    def fact(e):
        s = str(e).split("다. ")[0].rstrip(".")
        return s + ("." if s.endswith("다") else "다.")
    if not folds or part and fails(part) is not None:             # without either it is the automatic grid
        for k in part:
            rest = {x: v for x, v in part.items() if x != k}
            if fails(rest) is None:
                return (f"grid.{k}: {json.dumps(part[k], ensure_ascii=False)}(으)로는 격자를 만들 수 없습니다. {fact(why)} "
                        f"이 값을 {'고치거나 빼' if fails(rest, folds) is None else '고쳐'} 주세요.")
        return f"grid: 이 설정으로는 격자를 만들 수 없습니다. {fact(why)} 값을 하나씩 빼면서 다시 해 보세요."
    # The entries are taken up one by one, in the order of the list: one that does not work with those before it gets its
    # line and goes on as that line leaves it. So the list the lines lead to works as a whole.
    now, lines = {}, {}

    def tried(i, f):
        return fails(part, [x for _, x in sorted({**now, i: f}.items(), key=lambda t: t[0])])
    for i, f in enumerate(folds):
        e = tried(i, f)
        if e is None:
            now[i] = f
            continue
        name = f"grid.tempo_fold[{i}]"
        if not f.get("bars"):                    # always the only entry
            return (f"{name}(곡 전체, factor {f['factor']:g}): 박 단위를 이렇게 바꿀 수 없습니다. {fact(e)} factor를 고치거나 이 "
                    "항목을 빼 주세요.")
        a, b = f["bars"]
        what = fact(e)
        if isinstance(e, BarOneError):
            t0, t1 = base.bar_span(a, b)
            n = sum(t0 <= t < t1 for t in beats)
            what = "그러면 1마디가 시작하는 곳을 정할 수 없습니다" + (f"(이 범위에서 찾은 박: {n}개)." if n < 4 else ".")
        # a range that starts one bar later still folds the rest of it; one more bar brings more beats to go by
        ways = ([[a + 1, b]] if b > a else []) + ([[a, b + 1]] if b < len(base.bars) else [])
        free = [w for w in ways if all(w[1] < g["bars"][0] or g["bars"][1] < w[0] for g in folds[i + 1:])]
        way = next((w for w in free if tried(i, dict(f, bars=w)) is None), None)
        if way is None:
            fix = "이 항목을 빼 주세요. 그 마디에는 자동 격자를 그대로 씁니다."
        else:
            now[i] = dict(f, bars=way)
            fix = (f'"bars": {way}처럼 적으면 됩니다. 마디 {a}에는 자동 격자를 그대로 씁니다.' if way[0] > a else
                   f'범위를 한 마디 늘려 "bars": {way}처럼 적으면 됩니다.')
        lines[i] = f"{name}(마디 {a}-{b}, factor {f['factor']:g}): 박 단위를 이렇게 바꿀 수 없습니다. {what} {fix}"
    for i in list(lines):                        # one that works after all beside the entries that came later
        if tried(i, folds[i]) is None:
            now[i] = folds[i]
            del lines[i]
    return NL.join(lines.values())


def corrected_grid(m: dict, base: Grid, beats, downbeats, onsets, duration: float) -> Grid:
    """The grid with the manifest's grid part. Meter changes are counted from bar 1 in list order (bar numbers of
    the corrected grid). Then every bar number and position of the manifest is checked against the song
    (check_ranges); all problems are raised together."""
    from .grid import GridError, GridManifestProblem, _cells_of_ts, build_grid
    P = []
    for i, f in enumerate(grid_part(m).get("tempo_fold") or []):     # on the automatic grid, before anything is built
        b = f.get("bars")
        if b and b[1] > len(base.bars):
            P.append(f"grid.tempo_fold[{i}]: 마디 {b[0]}-{_n(b[1])}이(가) 곡 길이(자동 격자 {len(base.bars)}마디)를 넘습니다.")
    if P:
        raise ManifestError(NL.join(P))
    beats2, kw = grid_args(m, base, beats, downbeats)
    mc, asked = [], {}
    try:
        try:
            g = build_grid(beats2, downbeats, onsets, duration, **kw)
        except GridManifestProblem:
            raise
        except GridError as e:                         # `base` was built from the same beats: the manifest is the reason
            raise GridManifestProblem(_refusal(m, base, beats, downbeats, onsets, duration, e)) from None
        for i, c in enumerate(sorted(grid_part(m).get("meter_changes") or [], key=lambda c: c["bar"])):
            if c["bar"] > len(g.bars):
                P.append(f"grid.meter_changes: 마디 {_n(c['bar'])}는 곡 길이({len(g.bars)}마디)를 넘습니다.")
                continue
            t0, before = g.bars[c["bar"] - 1].start, [x.cells for x in g.bars[:c["bar"] - 1]]
            mc.append((t0, c["ts"], c["bars"], any(a - 1e-6 <= t0 < b - 1e-6 for a, b in g.folded)))
            try:
                g = build_grid(beats2, downbeats, onsets, duration, **dict(kw, meter_changes=list(mc)))
            except GridManifestProblem:
                raise
            except GridError as e:                     # the grid was fine before this entry
                raise GridManifestProblem(f"grid.meter_changes: 마디 {c['bar']}부터 {c['ts']}로 쓰면 격자를 만들 수 "
                                          f"없습니다. {e}") from None
            # a change is never written on another bar than the one it names: refused instead
            asked.update({c["bar"] + k: c["ts"] for k in range(c["bars"])})
            wrong = [n for n, ts in asked.items() if n <= len(g.bars) and g.bars[n - 1].cells != _cells_of_ts(ts, g.meter)]
            if ([x.cells for x in g.bars[:c["bar"] - 1]] != before or len(g.bars) < c["bar"]
                    or abs(g.bars[c["bar"] - 1].start - t0) > 0.01):
                wrong.insert(0, c["bar"])
            if wrong:
                raise GridManifestProblem(
                    f"grid.meter_changes: 마디 {wrong[0]}를 {asked[wrong[0]]}로 쓸 수 없습니다. "
                    + ("tempo_fold 범위의 경계에 걸린 마디입니다. 범위의 끝을 옮기거나, 박자 바꿈을 범위 안과 밖의 항목으로 "
                       "나누어 주세요." if g.folded else "auto_rephase를 켰다면 끄고 다시 해 보세요."))
    except GridManifestProblem as e:
        raise ManifestError(str(e)) from None
    try:
        check_ranges(m, base, g)
    except ManifestError as e:
        P += str(e).splitlines()
    if P:
        raise ManifestError("\n".join(P))
    return g


def _span(base: Grid, bars):
    return base.bar_span(bars[0], bars[1])


def _find(notes: list[Note], t: float, tol: float, pitch=None):
    best = None
    for k, n in enumerate(notes):
        if pitch is not None and n.pitch != pitch:
            continue
        d = abs(n.sec - t)
        if d <= tol and (best is None or d < best[0]):
            best = (d, k)
    return None if best is None else best[1]


def apply_notes(m: dict, role: str, notes: list[Note], base: Grid, alt: list[Note] | None = None) -> tuple[list[Note], list[str]]:
    """Apply the manifest's edits for one role; `base` = the grid the bar numbers refer to (the corrected grid).
    Returns (notes, log lines)."""
    r = m.get(role) or {}
    log = []
    if not r:
        return notes, log
    notes = list(notes)
    for v in r.get("voice") or []:
        t0, t1 = _span(base, v["bars"])
        inside = [n for n in notes if t0 <= n.sec < t1]
        if v["use"] == "mute":
            notes = [n for n in notes if not (t0 <= n.sec < t1)]
            log.append(f"{role} bars {v['bars'][0]}-{v['bars'][1]}: muted {len(inside)} notes")
            continue
        alt_by = {a.tick: a for a in (alt or [])}
        k = 0
        for n in inside:
            a = alt_by.get(n.tick)
            if a is None:
                continue
            if (v["use"] == "upper" and a.pitch > n.pitch) or (v["use"] == "lower" and a.pitch < n.pitch):
                n.pitch, k = a.pitch, k + 1
                n.tags = n.tags + ["voice_swapped"]
        log.append(f"{role} bars {v['bars'][0]}-{v['bars'][1]}: use {v['use']} voice ({k} notes changed)")
    for o in r.get("octave") or []:
        t0, t1 = _span(base, o["bars"])
        k = 0
        for n in notes:
            if t0 <= n.sec < t1:
                n.pitch += o["shift"]
                n.tags = n.tags + [PITCH_GIVEN]
                k += 1
        log.append(f"{role} bars {o['bars'][0]}-{o['bars'][1]}: octave {o['shift']:+d} ({k} notes)")
    for d in r.get("drop") or []:
        t = base.time_of_pos(d["pos"])
        tol = 0.5 * (base.bars[base.bar_at(t)].end - base.bars[base.bar_at(t)].start) / base.bars[base.bar_at(t)].cells
        k = _find(notes, t, tol, d.get("pitch"))
        if k is None:
            log.append(f"{role} drop {d['pos']}: no note there (skipped)")
        else:
            log.append(f"{role} drop {d['pos']}: removed {notes[k].pitch}")
            notes.pop(k)
    for d in r.get("replace") or []:
        t = base.time_of_pos(d["pos"])
        tol = 0.5 * (base.bars[base.bar_at(t)].end - base.bars[base.bar_at(t)].start) / base.bars[base.bar_at(t)].cells
        k = _find(notes, t, tol)
        if k is None:
            log.append(f"{role} replace {d['pos']}: no note there (skipped)")
        else:
            log.append(f"{role} replace {d['pos']}: {notes[k].pitch} -> {d['pitch']}")
            notes[k].pitch = d["pitch"]
            notes[k].tags = notes[k].tags + [PITCH_GIVEN]
    return notes, log


def muted_bars(m: dict) -> set:
    """Bar numbers (corrected grid) that a lead.voice entry leaves without a lead."""
    return {n for v in (m.get("lead") or {}).get("voice") or [] if v["use"] == "mute"
            for n in range(v["bars"][0], v["bars"][1] + 1)}


def voice_bar_flags(m: dict, grid: Grid) -> list[bool]:
    """Per bar of `grid`: does a lead.voice entry with use upper/lower name this bar?"""
    flags = [False] * len(grid.bars)
    for v in (m.get("lead") or {}).get("voice") or []:
        if v.get("use") in ("upper", "lower"):
            for n in range(max(1, v["bars"][0]), min(len(flags), v["bars"][1]) + 1):
                flags[n - 1] = True
    return flags


def reviewed_bars(m: dict) -> set:
    """Bar numbers (corrected grid) inside the `reviewed` ranges."""
    out = set()
    for r in m.get("reviewed") or []:
        out |= set(range(r["bars"][0], r["bars"][1] + 1))
    return out


def reviewed_spans(m: dict, base: Grid) -> list[tuple[float, float]]:
    return [_span(base, r["bars"]) for r in m.get("reviewed") or []]

