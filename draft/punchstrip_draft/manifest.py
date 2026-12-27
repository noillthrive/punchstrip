"""Corrections manifest (optional JSON input), like the sheet-music route where a reviewer with eyes or ears supplies
corrections.

Which bar numbers:
- grid.tempo_fold and grid.meter_holds count the bars of the AUTOMATIC grid (the report of a run without a manifest).
  meter_holds needs two bars or more; ranges side by side are one range.
  grid.bar1_shift_beats is a number of beats: it moves every barline of that grid; when that puts a new barline before the old bar 1, a new bar 1 is
  added and every later bar number grows by one (read the new report before writing note edits).
  Where the recording has no automatic grid (the run without a manifest stops at the tempo or the bars), the entries that
  name no bars and say what the beat is - grid.meter, grid.tempo_bpm, a tempo_fold without bars - replace that reading,
  and the grid of these alone is the one those bar numbers refer to. The report (manifest.base_grid) and the refusals
  name it by these entries.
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
    "tempo_fold": [{"bars": [17, 32], "factor": 2}],   # in a bar range (no bars = all): x2, x3, x0.5, x0.333 the detected
                                                      # beat, or 1 = keep the detected beat (no automatic folding there)
    "meter_holds": [{"bars": [41, 52]}],              # no short or long bar from bar 41 to bar 52: the song's meter holds
                                                      # and the barlines follow the detected downbeats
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
from itertools import combinations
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
        P.append(f"{what}: 박자를 읽지 못했습니다: {json.dumps(s, ensure_ascii=False)}(예: \"2/4\", \"6/8\").")
        return None
    if not (1 <= n <= 32 and d in (2, 4, 8, 16)):
        P.append(f"{what}: '{s}' 박자는 쓸 수 없습니다(분자 1–32, 분모 2·4·8·16).")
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
        P.append(f"{what}: 위치는 '마디:박:틱'(틱은 4분음표 = 96) 형식이어야 합니다: {json.dumps(s, ensure_ascii=False)}")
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
            P.append(f"{what}[{i}], {what}[{j}]의 마디 범위가 겹칩니다({a0}-{a1}, {b0}-{b1}). 한 마디에는 설정 하나만 "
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
                                   "meter_holds", "auto_rephase"}, "grid", P):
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
        holds = _list(g, "meter_holds", "grid.meter_holds", P)
        for i, h in enumerate(holds):
            w = f"grid.meter_holds[{i}]"
            b = _bars(h, w, P) if _keys(h, {"bars"}, w, P) else None
            if b and b[0] == b[1]:
                P.append(f"{w}: 마디 하나({_n(b[0])})만으로는 박자가 어디로 이어지는지 알 수 없습니다. 그 마디의 앞뒤로 네 마디쯤 "
                         "넓힌 범위를 적어 주세요.")
            for j, f in enumerate(folds):
                fb = f.get("bars") if isinstance(f, dict) else None
                if (b and isinstance(fb, list) and len(fb) == 2 and all(_isint(v) for v in fb)
                        and b[0] <= fb[1] and fb[0] <= b[1]):
                    P.append(f"{w}: 마디 {_n(b[0])}-{_n(b[1])} 범위가 grid.tempo_fold[{j}]의 범위({_n(fb[0])}-{_n(fb[1])})와 "
                             "겹칩니다. 겹치는 마디를 한쪽에서 빼 주세요.")
        _overlaps(holds, "grid.meter_holds", P)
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
                    P.append(f"grid.meter_changes[{seen[c['bar']]}], [{i}] 항목이 모두 {c['bar']}마디를 바꿉니다. 한 마디에는 "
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


def _past_the_end(x: dict, what: str, n: int, which: str) -> list[str]:
    """The problem of a bar range that ends after bar `n`, the last one of the grid it refers to."""
    b = x.get("bars")
    return [f"{what}: 마디 {_n(b[0])}-{_n(b[1])} 범위가 곡 길이({which} {n}마디)를 넘습니다."] if b and b[1] > n else []


def _automatic_ranges(m: dict, base: Grid) -> list[str]:
    """The problems of the ranges that name bars of the automatic grid. They are read before the corrected grid is built."""
    return [p for key in ("tempo_fold", "meter_holds") for i, x in enumerate(grid_part(m).get(key) or [])
            for p in _past_the_end(x, f"grid.{key}[{i}]", len(base.bars), base_name(base))]


def check_ranges(m: dict, base: Grid, grid: Grid) -> None:
    """Bar numbers and positions against the song (base = automatic grid, grid = corrected grid). Raises
    ManifestError listing every problem; called before any output is written."""
    P, ng = _automatic_ranges(m, base), len(grid.bars)
    for role in ("lead", "bass"):
        r = m.get(role) or {}
        for kind in ("octave", "voice", "repeats"):
            for i, x in enumerate(r.get(kind) or []):
                P += _past_the_end(x, f"{role}.{kind}[{i}]", ng, "고친 격자")
        for kind in ("drop", "replace"):
            for i, d in enumerate(r.get(kind) or []):
                bar, beat, tick = (int(v) for v in d["pos"].split(":"))
                if bar > ng:
                    P.append(f"{role}.{kind}[{i}]: 위치 {d['pos'][:40]}의 {_n(bar)}마디가 곡 길이(고친 격자 {ng}마디)를 넘습니다.")
                    continue
                nbeat, bt = _beats_in(grid.bars[bar - 1].ts)
                if beat > nbeat or tick >= bt:
                    P.append(f"{role}.{kind}[{i}]: 적은 위치({d['pos']})가 {bar}마디({grid.bars[bar - 1].ts} 박자) 안에 없습니다 "
                             f"(박 1–{nbeat}, 틱 0–{bt - 1}).")
    for i, r in enumerate(m.get("reviewed") or []):
        P += _past_the_end(r, f"reviewed[{i}]", ng, "고친 격자")
    if P:
        raise ManifestError("\n".join(P))


def grid_part(m: dict) -> dict:
    return m.get("grid") or {}


def grid_key(m: dict) -> str:
    return key_of(grid_part(m))


def grid_args(m: dict, base: Grid, beats, downbeats):
    """-> (beats, kwargs for build_grid). tempo_fold and meter_holds ranges are read on the automatic grid (the reviewer's
    beat level wins over the automatic folding in a tempo_fold range); meter changes are placed by corrected_grid."""
    g = grid_part(m)
    overrides = []
    for f in g.get("tempo_fold") or []:
        b = f.get("bars")
        t0, t1 = (base.bar_span(*b) if b else (-1e9, 1e9))
        overrides.append((t0, t1, float(f["factor"])))
    has_mc = bool(g.get("meter_changes"))
    kw = {"forced_ts": g.get("meter"), "downbeat_shift_beats": int(g.get("bar1_shift_beats", 0)),
          "meter_changes": [], "auto_rephase": bool(g.get("auto_rephase", not has_mc)), "tempo_bpm": g.get("tempo_bpm"),
          "fold_overrides": overrides, "meter_holds": [base.bar_span(*h["bars"]) for h in g.get("meter_holds") or []]}
    return beats, kw


def _fact(e) -> str:
    """The first sentence of a refusal: what is wrong, without the advice."""
    s = str(e).split("다. ")[0].rstrip(".")
    return s + ("." if s.endswith("다") else "다.")


def _entries(g: dict) -> list[str]:
    """The grid entries of a manifest, each as the report names it."""
    def text(k, x):
        if not isinstance(x, dict):
            return (x if isinstance(x, str) else f"{x:+d} beats" if k == "bar1_shift_beats" else f"{x:g} BPM" if k == "tempo_bpm"
                    else json.dumps(x))
        where = f"bars {x['bars'][0]}-{x['bars'][1]}" if isinstance(x.get("bars"), list) else \
            f"bar {x['bar']}" + (f"-{x['bar'] + x['bars'] - 1}" if x.get("bars", 1) > 1 else "") if "bar" in x else ""
        return " ".join(filter(None, [where, x.get("ts"), f"x{x['factor']:.3g}" if "factor" in x else ""]))
    return [f"grid.{k} {text(k, x)}" for k, v in g.items() for x in (v if isinstance(v, list) else [v])]


def in_effect(m: dict, grid: Grid) -> dict:
    """The manifest without the tempo_fold entries that change no bar (Grid.idle): `grid` is the one of this manifest too."""
    return _grid_with(m, tempo_fold=[f for i, f in enumerate(grid_part(m).get("tempo_fold") or []) if i not in grid.idle]) \
        if grid.idle else m


def no_effect(m: dict, grid: Grid) -> list[dict]:
    """The tempo_fold entries that change no bar, and why, for the report."""
    out = []
    for i in grid.idle:
        f = grid_part(m)["tempo_fold"][i]
        x, b = f["factor"], f.get("bars")
        where = f"마디 {b[0]}-{b[1]}" if b else "곡 전체"
        why = ("새 마디가 들어가지 않아", "no new bar fits in") if x > 1 else ("합쳐지는 마디가 없어", "no bars are joined in") \
            if x < 1 else ("달라지는 마디가 없어", "no bar changes in")
        out.append({"entry": f"grid.tempo_fold[{i}]", "bars": b, "factor": x,
                    "detail": f"{why[1]} {'this range' if b else 'the song'}: the bars were kept as they are without this entry",
                    "ko": f"grid.tempo_fold[{i}]({where}, 배율 {x:.3g}): 이 {'범위' if b else '곡'}에는 {why[0]} 기존 마디를 유지했습니다."})
    return out


def applied(m: dict) -> list[str]:
    """What the report lists as applied before the edits of notes: the grid entries and the reviewed ranges."""
    return _entries(grid_part(m)) + [f"reviewed bars {r['bars'][0]}-{r['bars'][1]}" for r in m.get("reviewed") or []]


def base_name(base: Grid) -> str:
    """What a message calls the grid that ranges count their bars on."""
    if not base.made_from:
        return "자동 격자"
    said = {"meter": "{} 박자", "tempo_bpm": "{:g} BPM", "tempo_fold": "{:.3g}배"}
    return ", ".join(f"grid.{k} {said[k].format(v[0]['factor'] if k == 'tempo_fold' else v)}" for k, v in base.made_from.items()) + \
        "만으로 만든 격자"


def base_name_en(base: Grid) -> str:
    return f"the grid of {', '.join(_entries(base.made_from))} alone" if base.made_from else "the automatic grid"


METERS = ("2/4", "3/4", "4/4", "6/8")        # tried when a refusal looks for a meter that gives a grid


GLOBAL = ("meter", "tempo_bpm", "tempo_fold")         # the grid entries that say what the beat is of the whole song


def _whole_song(m: dict) -> dict:
    """The grid entries of `m` that say what the beat is and name no bars."""
    g = grid_part(m)
    return {k: g[k] for k in GLOBAL if g.get(k) and not (k == "tempo_fold" and any(f.get("bars") for f in g[k]))}


def _naming_bars(m: dict) -> tuple[list, list]:
    """The entries of `m` that name bars, as a message names them: (of the grid, of the notes and the reviewer)."""
    g = grid_part(m)
    ranges = [k for k in ("tempo_fold", "meter_holds", "meter_changes") if g.get(k) and k not in _whole_song(m)]
    return [f"grid.{k}" for k in ranges], [f"{r}.{k}" for r in ("lead", "bass") for k in m.get(r) or {} if m[r][k]] + (
        ["reviewed"] if m.get("reviewed") else [])


def _without(m: dict, names) -> dict:
    """The manifest without the entries `names` (as _naming_bars names them)."""
    out = {k: dict(v) if isinstance(v, dict) else v for k, v in m.items()}
    for name in names:
        section, _, key = name.partition(".")
        if key:
            out[section].pop(key, None)
        else:
            out.pop(section, None)
    return out


def _grid_with(m: dict, **entries) -> dict:
    """The manifest with these grid entries in the place of its own; an empty one is left out."""
    return {**m, "grid": {k: v for k, v in {**grid_part(m), **entries}.items() if v not in ([], None)}}


class _ChangeProblem(Exception):
    """An entry of grid.meter_changes that the grid cannot hold. change: the entry; why: what build_grid said; folded: the grid
    has tempo_fold ranges."""

    def __init__(self, text: str, change: dict, why: Exception | None = None, folded: bool = False):
        super().__init__(text)
        self.change, self.why, self.folded = change, why, folded


class _Trials:
    """Whole manifests tried on one song, as a run with each of them would go: the ranges count on the grid that manifest
    has. A trial gives no advice, so none starts another. `own`: the automatic grid, or the error in its place."""

    def __init__(self, song, own):
        self.song, self.own, self._seen, self._grids = song, own, {}, {}

    def _reference(self, m: dict) -> Grid:
        key = json.dumps(_whole_song(m), sort_keys=True)
        if key not in self._grids:
            self._grids[key] = _reference(m, self.song, self.own)
        return self._grids[key]

    def __call__(self, m: dict) -> tuple:
        """-> (the corrected grid, None) or (None, the error)."""
        from .grid import GridError, GridManifestProblem
        key = json.dumps(m, sort_keys=True)
        if key not in self._seen:
            try:
                m = validate(json.loads(key))
                self._seen[key] = _corrected(m, self._reference(m), self.song), None
            except (GridError, GridManifestProblem, ManifestError, _ChangeProblem) as e:
                self._seen[key] = None, e
        return self._seen[key]

    def grid(self, m: dict) -> Grid | None:
        return self(m)[0]

    def error(self, m: dict) -> Exception | None:
        return self(m)[1]

    def offer(self, text: str, whole: dict, near: dict | None = None, fold: int | None = None) -> str:
        """`text`, which tells to make `whole` of the manifest, when that gives a grid. When only `near` does, the part of it
        the refusal is about, the text says what is still wrong then. Otherwise nothing. fold: the tempo_fold entry whose
        range the text changes; a range that changes no bar is not offered."""
        left, g = self.error(whole), self.grid(whole) or near is not None and self.grid(near) or None
        if g and fold is not None and fold in g.idle:
            return ""
        if left is None:
            return text
        return f"{text} 이렇게 고친 뒤에도 남는 문제가 있습니다. {_fact(left)}" if near is not None and self.grid(near) else ""


METERS = ("2/4", "3/4", "4/4", "6/8")        # tried when a refusal looks for a meter that gives a grid


def _ways(m: dict, tries: _Trials) -> str:
    """The sentences that say which values of grid.tempo_bpm and grid.meter give a grid on this recording where the manifest
    `m` gives none: added to it, or else in the place of one it has, or of all it says of the whole song. Each value was
    tried in the whole manifest, changed just as its sentence says. Where none works beside the entries that name bars, it
    was tried without these, and the sentence says to take them out. When there is none, that is said (without a manifest
    the refusal itself is all there is to say)."""
    from .grid import TEMPO_LEVEL_TOL, tempos_to_try
    tempos, looked = [], []

    def good(keep, k):
        """The values of grid.`k` that give a grid in the manifest `keep`."""
        if k == "meter":
            return [ts for ts in METERS if tries.grid(_grid_with(keep, meter=ts))]
        looked.append(k)
        if not tempos:
            seen = [tries.own, *(tries.grid({"grid": {"meter": ts}}) for ts in METERS)]
            tempos.extend(tempos_to_try(*tries.song[:2], [g.quarter_bpm for g in seen if isinstance(g, Grid)]))
        out = []

        def new(t):
            return all(abs(t / x - 1) >= TEMPO_LEVEL_TOL for x in out)
        for t in filter(new, tempos):
            g = tries.grid(_grid_with(keep, tempo_bpm=t))
            if not g:
                continue
            if abs(g.tempo_bpm / t - 1) < TEMPO_LEVEL_TOL and tries.grid(_grid_with(keep, tempo_bpm=g.tempo_bpm)):
                t = g.tempo_bpm                                      # what the recording has, not what comes near it
            if new(t):
                out.append(t)
        return sorted(out)

    def said(found, verbs, also=False):
        """"grid.tempo_bpm을 … BPM으로 적거나 grid.meter를 … 박자로 적으면". The units keep the particles right for any number."""
        out = []
        for k, v in found.items():
            v = " 또는 ".join(filter(None, [", ".join(map(str, v[:-1])), str(v[-1])]))
            out.append(f"grid.tempo_bpm{'도' if also else '을'} 4분음표 기준 {v} BPM으로" if k == "tempo_bpm" else
                       f"grid.meter{'도' if also else '를'} {v} 박자로")
        return " ".join(f"{x} {verbs[i == len(out) - 1]}" for i, x in enumerate(out))

    def look(keep, keys):
        return {k: v for k in keys for v in [good(keep, k)] if v}

    def out_of(names):
        return f"{', '.join(names)} 항목을 빼고 " if names else ""

    def kept(instead):
        """The tempo of the manifest is right where another meter is all it takes."""
        return f"grid.tempo_bpm {part['tempo_bpm']:g} BPM은 그대로 두고 " if "tempo_bpm" in part and [*instead] == ["meter"] else ""
    keys, can, here = ("tempo_bpm", "meter"), "격자를 만들 수 있습니다.", " 이 녹음에서는 "
    part, (ranges, notes) = _whole_song(m), _naming_bars(m)
    given = [f"grid.{k}" for k in part]
    for drop in dict.fromkeys([(), tuple(ranges), tuple(notes), (*ranges, *notes)]):
        rest = _without(m, drop)
        if drop and tries.grid(rest):
            return f"{here}{', '.join(drop)} 항목을 빼면 {can}"
        found = [look(rest, [k for k in keys if k not in part])]
        if found[0]:
            has = bool(grid_part(rest))
            text = f"{here}{out_of(drop)}{'' if has or drop else '매니페스트에 '}{said(found[0], ('적거나', '적으면'), has)} {can}"
            break
        instead = look(rest, [k for k in keys if k in part])
        text = f"{here}{out_of(drop)}{kept(instead)}{said(instead, ('바꾸거나', '바꾸면'))} {can}" if instead else ""
        alone = {}
        if part and (len(part) == 1 or not instead):
            alone = look(_without(rest, given), [k for k in keys if k not in instead])
        if alone:
            text += (f" {out_of([*given, *drop])}{said(alone, ('적거나', '적어도'))} 됩니다." if instead else
                     f"{here}{out_of([*given, *drop])}{said(alone, ('적거나', '적으면'))} {can}")
        found = [instead, alone]
        if text:
            break
    if not any(found):
        none = (f" 이 녹음에서 격자가 만들어지는 템포와 박자를 찾지 못했습니다({', '.join(METERS)} 박자를 시험했습니다). 다른 박자의 "
                "곡이면 grid.meter에 적어 주세요.")
        return none if grid_part(m) else ""
    if looked and not any("tempo_bpm" in f for f in found) and not kept(found[0]):
        text = f" 맞는 grid.tempo_bpm 값은 찾지 못했습니다.{text}"
    return text + (" 곡에 맞는 것을 골라 주세요." if sum(len(v) for f in found for v in f.values()) > 1 else "")


def _reference(m: dict, song, own) -> Grid:
    """The grid that the ranges of `m` count their bars on: the automatic one (`own`), or, where that is an error, the grid
    of the entries that say what the beat is. Raises what build_grid raises; without such entries, `own`."""
    from .grid import build_grid
    if isinstance(own, Grid):
        return own
    part = _whole_song(m)
    if not part:
        raise own
    beats, kw = grid_args({"grid": part}, None, *song[:2])
    g = build_grid(beats, *song[1:], **kw)
    g.made_from = grid_part(in_effect({"grid": part}, g))
    return g


def automatic_grid(m: dict, beats, downbeats, onsets, duration: float) -> Grid:
    """The automatic grid: the one the manifest's ranges count their bars on. Where the recording has none (the automatic
    reading is refused), the entries of `m` that name no bars and say what the beat is take the place of that reading:
    grid.meter, grid.tempo_bpm and a tempo_fold of the whole song. The grid of these alone is then the one that ranges
    count on. A refusal names what gives a grid."""
    from .grid import GridError, GridManifestProblem, NoBeatError, TempoProblem, build_grid
    song = (beats, downbeats, onsets, duration)
    try:
        return build_grid(*song)
    except NoBeatError:
        raise
    except GridError as e:
        own = e
    try:
        return _reference(m, song, own)
    except (GridError, GridManifestProblem) as e:
        why = e
    tries = _Trials(song, own)
    if why is own:
        raise type(own)(f"{own}{_ways(m, tries)}") from None
    if isinstance(why, TempoProblem):
        raise ManifestError(str(why) if why.meter and tries.grid(_grid_with(m, meter=why.meter)) else f"{why.plain}{_ways(m, tries)}")
    raise ManifestError(f"grid: {json.dumps(_whole_song(m), ensure_ascii=False)} 설정으로는 격자를 만들 수 없습니다. "
                        f"{_fact(why)}{_ways(m, tries)}")


def _refusal(m: dict, base: Grid, tries: _Trials, why: Exception) -> str:
    """The message when the song has a sound grid (`base`) and the manifest's other grid entries cannot be built on it
    (`why`): each entry that causes it, what goes wrong, and what to write instead. What is proposed was tried first, in the
    whole manifest. The recording is not to blame here, so the advice of `why` about the music is left out."""
    from .grid import BarOneError
    beats = tries.song[0]
    part = {k: v for k, v in grid_part(m).items() if k != "meter_changes"}
    folds = part.pop("tempo_fold", None) or []

    def with_folds(p, f):
        return {"grid": {**p, **({"tempo_fold": list(f)} if f else {})}}

    def fails(p, f=()):
        """The error of this grid part alone; None when it works."""
        return tries.error(with_folds(p, f))

    if not folds or part and fails(part) is not None:             # without either it is the grid ranges count on
        for k in part:
            rest = {x: v for x, v in part.items() if x != k}
            if fails(rest) is None:
                out = tries.offer("이 값을 고치거나 빼 주세요.", _without(m, [f"grid.{k}"]), with_folds(rest, folds))
                return (f"grid.{k}: {json.dumps(part[k], ensure_ascii=False)} 값으로는 격자를 만들 수 없습니다. {_fact(why)} "
                        f"{out or '이 값을 고쳐 주세요.'}")
        names = [k for k in ("bar1_shift_beats", "auto_rephase", "meter_holds", "tempo_fold", "meter_changes", "tempo_bpm", "meter")
                 if k in grid_part(m)]
        for n in range(1, len(names) + 1):
            for some in combinations(names, n):
                out = [f"grid.{k}" for k in some]
                if tries.grid(_without(m, out)):
                    return (f"grid: 이 설정으로는 격자를 만들 수 없습니다. {_fact(why)} {', '.join(out)} 항목을 빼면 격자를 만들 수 "
                            "있습니다.")
        return f"grid: 이 설정으로는 격자를 만들 수 없습니다. {_fact(why)}"
    if not folds[0].get("bars"):                 # the whole song: always the only entry
        out = tries.offer("factor를 고치거나 이 항목을 빼 주세요.", _without(m, ["grid.tempo_fold"]), with_folds(part, ()))
        return (f"grid.tempo_fold[0](곡 전체, factor {folds[0]['factor']:g}): 박 단위를 이렇게 바꿀 수 없습니다. "
                f"{_fact(fails(part, folds) or why)} {out or 'factor를 고쳐 주세요.'}")

    def walk(move):
        """The entries are taken up one by one, in the order of the list: one that does not work with those before it gets
        its line and goes on as that line leaves it (move: with another range, when one works). -> (the list the lines
        lead to, the lines). It works as a whole."""
        now, lines = {}, {}

        def listed(i, f):
            return [x for _, x in sorted({**now, i: f}.items(), key=lambda t: t[0])]

        def tried(i, f):
            return fails(part, listed(i, f))

        def works(i, f):
            """With this new range, and it changes bars."""
            g = tries.grid(with_folds(part, listed(i, f)))
            return g is not None and sum(j < i for j in now) not in g.idle
        for i, f in enumerate(folds):
            e = tried(i, f)
            if e is None:
                now[i] = f
                continue
            a, b = f["bars"]
            what = _fact(e)
            if isinstance(e, BarOneError):
                t0, t1 = base.bar_span(a, b)
                n = sum(t0 <= t < t1 for t in beats)
                what = "그러면 1마디가 시작하는 곳을 정할 수 없습니다" + (f"(이 범위에서 찾은 박: {n}개)." if n < 4 else ".")
            # a range that starts one bar later still folds the rest of it; one more bar brings more beats to go by
            ways = ([[a + 1, b]] if b > a else []) + ([[a, b + 1]] if b < len(base.bars) else [])
            free = [w for w in ways if move and all(w[1] < g["bars"][0] or g["bars"][1] < w[0] for g in folds[i + 1:])]
            way = next((w for w in free if works(i, dict(f, bars=w))), None)
            if way is None:
                fix = "이 항목을 빼 주세요."
            else:
                now[i] = dict(f, bars=way)
                fix = (f'"bars": {way}처럼 적으면 됩니다. 마디 {a}에는 이 항목을 적용하지 않습니다.' if way[0] > a else
                       f'범위를 한 마디 늘려 "bars": {way}처럼 적으면 됩니다.')
            lines[i] = (f"grid.tempo_fold[{i}](마디 {a}-{b}, factor {f['factor']:g}): 박 단위를 이렇게 바꿀 수 없습니다. {what} "
                        f"{fix}")
        for i in list(lines):                    # one that works after all beside the entries that came later
            if tried(i, folds[i]) is None:
                now[i] = folds[i]
                del lines[i]
        return [now[i] for i in sorted(now)], list(lines.values())

    def news(to):
        """The places in the list `to` of the ranges that a line has changed."""
        return {i for i, f in enumerate(to) if f not in folds}
    for move in (True, False):
        to, lines = walk(move)
        g = tries.grid(_grid_with(m, tempo_fold=to))
        if lines and g and not news(to) & set(g.idle):
            return NL.join(lines)
    for move in (True, False):
        to, lines = walk(move)
        g = tries.grid(_grid_with(m, tempo_fold=to))
        if not (g and news(to) & set(g.idle)):
            break
    if not lines:                                # the ranges are fine by themselves
        return f"grid: 이 설정으로는 격자를 만들 수 없습니다. {_fact(why)}"
    lines[-1] = tries.offer(lines[-1], _grid_with(m, tempo_fold=to), with_folds(part, to))      # `near` works, see walk
    return NL.join(lines)


def _change_refusal(m: dict, base: Grid, tries: _Trials, e: _ChangeProblem) -> str:
    """The message for an entry of grid.meter_changes that the grid cannot hold: what goes wrong, and what to write instead,
    each tried first in the whole manifest."""
    from .grid import NoRoomError
    g, c = grid_part(m), e.change
    changes, folds = g["meter_changes"], g.get("tempo_fold") or []
    i = next(i for i, x in enumerate(changes) if x is c or x == c)

    def offer(text, entry=c, fold=None, **grid):
        """The text, when the manifest works with `entry` in the place of this one and these grid entries."""
        to = [*changes[:i], *([entry] if entry else []), *changes[i + 1:]]
        near = [x for x in to if x is entry or x["bar"] < c["bar"]]           # the entries after it were not looked at yet
        return tries.offer(text, _grid_with(m, meter_changes=to, **grid),
                           {"grid": grid_part(_grid_with(m, meter_changes=near, **grid))}, fold)

    def moved(j, bars):
        return {"tempo_fold": [*folds[:j], dict(folds[j], bars=bars), *folds[j + 1:]], "fold": j}
    out = []
    if isinstance(e.why, NoRoomError):
        n, last = e.why.bar, c["bar"] + c["bars"] - 1
        for j, f in enumerate(folds if e.why.fraction else []):
            if f.get("bars") and abs(base.bar_span(*f["bars"])[1] - e.why.end) < 0.01:
                to = [f["bars"][0], f["bars"][1] + 1]
                out.append(offer(f'tempo_fold 범위를 뒤로 한 마디 늘려 주세요("bars": {to}).', **moved(j, to)))
        if e.why.fraction and c["bar"] < n <= last:
            out.append(offer(f'이 박자가 마디 {n - 1}에서 끝나도록 줄여 주세요("bars": {n - c["bar"]}).', dict(c, bars=n - c["bar"])))
        elif e.why.fraction and c["bar"] == n > c["bars"]:
            out.append(offer(f'이 박자가 마디 {n - 1}에서 끝나도록 앞으로 옮겨 주세요("bar": {n - c["bars"]}).', dict(c, bar=n - c["bars"])))
        if not any(out):
            fit = [ts for ts in ("3/4", "4/4") if offer("x", dict(c, ts=ts)) == "x"]
            out = [f"박이 딱 떨어지는 박자를 주세요{'(예: ' + ', '.join(fit) + ')' if fit else ''}."]
    elif e.why is None:
        if g.get("auto_rephase"):
            out.append(offer('"auto_rephase": false처럼 적어 주세요.', auto_rephase=False))
        for j, f in enumerate(folds):
            a, b = f.get("bars") or (0, 0)
            near = [[x, y] for x, y in ((a, b + 1), (a, b - 1), (a + 1, b), (a - 1, b)) if 1 <= x <= y] if a else []
            out.append(next(filter(None, (offer(f'grid.tempo_fold[{j}]의 범위를 "bars": {to}처럼 적어 주세요.', **moved(j, to))
                                          for to in near)), ""))
        if not any(out):
            out.append(offer(f"grid.meter_changes[{i}] 항목을 빼 주세요.", None))
    return f"{e}{' tempo_fold 범위의 경계에 걸린 마디입니다.' if e.folded else ''} {' 또는 '.join(filter(None, out))}".rstrip()


def _corrected(m: dict, base: Grid, song) -> Grid:
    """corrected_grid without advice: raises what build_grid raises, a _ChangeProblem, or a ManifestError that lists the
    ranges and positions outside the song."""
    from .grid import GridError, GridManifestProblem, _cells_of_ts, build_grid
    P = _automatic_ranges(m, base)
    if P:
        raise ManifestError(NL.join(P))
    beats, kw = grid_args(m, base, *song[:2])
    g = build_grid(beats, *song[1:], **kw)

    def rest(idle):
        """The same without these tempo_fold entries, which change no bar: all bars are counted as in a run without them."""
        left = [i for i in range(len(grid_part(m)["tempo_fold"])) if i not in idle]
        out = _corrected(_grid_with(m, tempo_fold=[grid_part(m)["tempo_fold"][i] for i in left]), base, song)
        out.idle = sorted([*idle, *(left[i] for i in out.idle)])
        return out
    if g.idle and grid_part(m).get("meter_changes"):
        return rest(g.idle)
    mc, asked = [], {}
    for c in sorted(grid_part(m).get("meter_changes") or [], key=lambda c: c["bar"]):
        if c["bar"] > len(g.bars):
            P.append(f"grid.meter_changes: {_n(c['bar'])}마디는 곡 길이({len(g.bars)}마디)를 넘습니다.")
            continue
        t0, before = g.bars[c["bar"] - 1].start, [x.cells for x in g.bars[:c["bar"] - 1]]
        mc.append((t0, c["ts"], c["bars"], any(a - 1e-6 <= t0 < b - 1e-6 for a, b in g.folded)))
        try:
            g = build_grid(beats, *song[1:], **dict(kw, meter_changes=list(mc)))
        except GridManifestProblem as e:
            raise _ChangeProblem(getattr(e, "plain", str(e)), c, e) from None
        except GridError as e:                         # the grid was fine before this entry
            raise _ChangeProblem(f"grid.meter_changes: 마디 {c['bar']}부터 {c['ts']} 박자로 쓰면 격자를 만들 수 없습니다. {e}", c,
                                 e) from None
        if g.idle:
            return rest(g.idle)
        # a change is never written on another bar than the one it names: refused instead
        asked.update({c["bar"] + k: c["ts"] for k in range(c["bars"])})
        wrong = [n for n, ts in asked.items() if n <= len(g.bars) and g.bars[n - 1].cells != _cells_of_ts(ts, g.meter)]
        if ([x.cells for x in g.bars[:c["bar"] - 1]] != before or len(g.bars) < c["bar"]
                or abs(g.bars[c["bar"] - 1].start - t0) > 0.01):
            wrong.insert(0, c["bar"])
        if wrong:
            raise _ChangeProblem(f"grid.meter_changes: {wrong[0]}마디를 {asked[wrong[0]]} 박자로 쓸 수 없습니다.", c, None,
                                 bool(g.folded))
    try:
        check_ranges(m, base, g)
    except ManifestError as e:
        P += str(e).splitlines()
    if P:
        raise ManifestError(NL.join(P))
    return g


def corrected_grid(m: dict, base: Grid, beats, downbeats, onsets, duration: float) -> Grid:
    """The grid with the manifest's grid part. Meter changes are counted from bar 1 in list order (bar numbers of
    the corrected grid). Then every bar number and position of the manifest is checked against the song
    (check_ranges); all problems are raised together. A refusal says what to change; each change it names was tried."""
    from .grid import GridError, GridManifestProblem, TempoProblem
    song = (beats, downbeats, onsets, duration)
    try:
        return _corrected(m, base, song)
    except (GridError, GridManifestProblem, _ChangeProblem) as e:
        why = e
    tries = _Trials(song, GridError("") if base.made_from else base)
    if isinstance(why, _ChangeProblem):
        raise ManifestError(_change_refusal(m, base, tries, why))
    ranges = [n for n in _naming_bars(m)[0] if n != "grid.meter_changes"]
    if isinstance(why, TempoProblem):
        if why.meter and tries.grid(_grid_with(m, meter=why.meter)):
            raise ManifestError(str(why))                             # it names this meter
        plain = {"grid": {k: v for k, v in grid_part(m).items() if k != "meter_changes"}}
        if not (ranges and tries.grid(_without(plain, ranges))):      # else a range is what the tempo does not go with
            raise ManifestError(f"{why.plain}{_ways(m, tries)}")
    elif isinstance(why, GridManifestProblem):                        # a meter no song has, or a fold that changes the meter
        raise ManifestError(f"{why}{_ways(m, tries)}")
    raise ManifestError(_refusal(m, base, tries, why))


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

