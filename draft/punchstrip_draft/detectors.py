"""Draft detectors: all six are on by default. --no-try removes names (or all); --try adds names (harmless now that
every name is on, kept for old commands); try adds first, then no-try removes, whatever the order on the command line.
Detection for the drums and the bass lives in mabi-ear (analysis/mabiear/detect.py, also used by its stem tools, which
run a detector only when asked); the two lead ones are lead.py's own. This module selects the detectors, applies the
drum verdicts and writes the report lines. When a drum or bass detector was switched off and would change enough of the song, the
report suggests running without that --no-try; about the lead ones it then says nothing.

  hats         open hats heard as closed (the long "tss"): closed -> open; drops weak hits inside an open hat's ring,
               but keeps a distinct second attack there (the hat closing); a bar that lost at least three hats this way
               and has no hat left is named in the report (`emptied_bars`): nothing is put back, a person listens
               there
  crash        crashes the default misses (a sustained stereo cymbal wash): hat / ride -> crash, at a velocity that
               follows the hit's own cymbal level against the song's clear crashes (the crashes the default
               found), so a quiet crash is written quietly; a hit with no wash of its own, or more than 12 dB under
               those, is not promoted; when the wash begins later at the next hit, the hit stays and a crash goes
               on that hit's tick, quieter the sooner its wash dies and never louder than a snare or kick written
               there (one crash per tick)
  bass         low re-struck bass notes the pitch tracker leaves out: adds one-cell notes in poorly tracked bars
  bass-octave  bass notes read an octave off, by the period of the wave and by the partials over the note's body. Read
               low: moved up an octave in any bar. Read high: moved down in poorly tracked bars; a note whose test
               only leans that way follows a lowered same-pitch note right next to it, and so does a note whose
               test at the onset was taken by its attack when the test 60 ms later leans; a note that may have
               been read on the third partial of a note 19 semitones lower stays as written and is listed in the
               report by bar and beat (tag THIRD_HARMONIC_SUSPECT), and so is a note left an octave above a lowered
               note of the same pitch right before it (tag OCTAVE_HIGH_SUSPECT)
  lead-low     lead notes far below the rest of the song that the second tracker does not hear, usually speech or
               breath: dropped before the manifest edits (lead.drop_low) and named in the report by bar and time; a
               manifest lead.replace at the note's position puts it back. It needs that second reading: without it, on
               an instrumental, or with --lead-tracker ear, it does not run and the report does not mention it
  lead-alternatives  changes nothing: GAME reads the voice once more at a finer cut, and the places where that and the
               second tracker have something the written lead does not are listed for a person to hear (lead.alternatives,
               a question of the report). Off, the extra GAME run does not happen; it needs what lead-low needs

hats and crash need the stereo difference of the drum stem: on a mono or narrow-stereo recording they change nothing
and the report says so once, as a plain note. Measured on the development songs (draft/AGENTS.md "Detectors").
"""
from __future__ import annotations

from collections import Counter

NAMES = ("hats", "crash", "bass", "bass-octave", "lead-low", "lead-alternatives")
DEFAULT_ON = NAMES          # all on from the start
DRUMS = ("hats", "crash")
BASS = ("bass", "bass-octave")
ALTERNATIVES = "lead-alternatives"
LISTED_MAX = 12            # bass-octave notes (by bar and beat), emptied bars or bars that lost lead notes, named for
                           # review in one report line (the rest counted)
EMPTIED_MIN = 3            # hats: a bar is named as emptied only when at least this many of its hats were removed
HATS = ("closed_hat", "open_hat")  # ... and none of these is left (a ride or a crash is not a hat left)
SIGN_SHARE = 0.05          # same as mabi-ear detect.SIGN_SHARE / SIGN_MIN
SIGN_MIN = 8

# every detector is on by default: a suggestion only shows when --no-try switched one off, so each line names that
# option (--try cannot switch a name back on while --no-try names it or all). The lead ones have none: off, they are
# silent
SIGN_KO = {
    "hats": "오픈 하이햇(길게 '츠-' 하고 울리는 소리)이 닫힌 하이햇으로 적힌 것 같습니다. hats 기능을 끈 --no-try 옵션을 빼고 다시 돌려 들어 보세요.",
    "crash": "크래시(쏴- 하고 퍼지는 심벌)가 덜 적힌 것 같습니다. crash 기능을 끈 --no-try 옵션을 빼고 다시 돌려 들어 보세요.",
    "bass": "아주 낮은 베이스를 여러 번 치는 곳에서 음이 빠진 것 같습니다. bass 기능을 끈 --no-try 옵션을 빼고 다시 돌려 들어 보세요.",
    "bass-octave": "베이스 음의 옥타브가 실제와 다르게 적힌 것 같습니다. bass-octave 기능을 끈 --no-try 옵션을 빼고 다시 돌려 들어 보세요.",
}

# hats and crash on a recording without usable stereo: a plain note, not an error (they are on by default, so every
# mono song shows it once); a missing verdict list or missing stereo information is a real problem and says so
DRUM_SKIP_KO = {
    "mono": "드럼이 모노로 녹음된 곡이라 좌우 차이를 들을 수 없어 그대로 두었습니다",
    # a one-channel recording also lands here: the separated stem keeps a trace of stereo (about -40 dB)
    "narrow": "드럼 소리가 모노이거나 좌우 폭이 아주 좁은 곡이라 좌우 차이를 들을 수 없어 그대로 두었습니다",
}
DRUM_PROBLEM_KO = {
    "no_verdicts": "드럼 타격별 검출 결과가 없거나 개수가 맞지 않습니다",
}


class TryError(ValueError):
    pass


def parse(text, option="--try") -> tuple[str, ...]:
    """'hats,bass' / 'all' / '' -> names in NAMES order. Unknown names raise TryError naming the known ones."""
    if text in (None, ""):
        return ()
    got = []
    for x in str(text).split(","):
        x = x.strip().lower()
        if not x:
            continue
        if x == "all":
            got += list(NAMES)
        elif x in NAMES:
            got.append(x)
        else:
            raise TryError(f"{option}에 모르는 이름 '{x}'이(가) 있습니다. 쓸 수 있는 이름: {', '.join(NAMES)}, 또는 all")
    return tuple(n for n in NAMES if n in got)


def select(include, exclude) -> tuple[str, ...]:
    enabled = DEFAULT_ON + parse(include)
    disabled = parse(exclude, "--no-try")
    return tuple(n for n in NAMES if n in enabled and n not in disabled)


def sign(changed: int, total: int) -> bool:
    return changed >= SIGN_MIN and changed >= SIGN_SHARE * max(1, total)


def off_eighth(grid, t: float) -> bool:
    """True when the nearest 16th of this grid (the draft's own bars, which follow tempo and meter changes) is off
    the eighths, counted from the bar start."""
    from .grid import TPQ

    b = grid.bars[grid.bar_at(t)]
    tick = (t - b.start) / max(1e-9, b.end - b.start) * b.ticks
    return int(round(tick / (TPQ / 4))) % 2 == 1


def _hat_verdict(w: dict, h, grid):
    """mabi-ear gives the hat verdict for both slots; the draft's grid picks (mabi-ear's own single-tempo grid drifts
    where the recording's tempo moves, and then puts on-beat hats off the eighths)."""
    if grid is not None and ("hats_on_eighth" in w or "hats_off_eighth" in w):
        return w.get("hats_off_eighth") if off_eighth(grid, h[0]) else w.get("hats_on_eighth")
    return w.get("hats")


CRASH_FULL_VEL = 108       # draft velocity of a crash as strong as the song's clear crashes (= a high-confidence hit)


def hit_velocity(conf) -> int:
    """Draft velocity of a detected hit (not a ghost note) from its confidence: 40 + 80 x confidence (0.5 when
    unknown), within 30-120 (drums.build)."""
    c = 0.5 if conf is None else float(conf)
    return int(min(120, max(30, round(40 + 80 * c))))


def crash_velocity(crash_db) -> int:
    """Draft velocity of a promoted crash: CRASH_FULL_VEL lowered by its crash_db (mabi-ear: the hit's own cymbal
    level against the song's clear crashes; the level follows 40*log10(velocity)), never above it, at least 30."""
    v = CRASH_FULL_VEL * 10 ** (min(0.0, float(crash_db)) / 40.0)
    return int(max(30, min(CRASH_FULL_VEL, round(v))))


LATE_MATCH_SEC = 0.001     # crash_at names a hit's second; mabi-ear rounds both to the ms, other callers may not
LATE_NEAR_SEC = 0.035      # with no hit that close, the nearest hit within this (mabi-ear's LATE_HIT_SEC), else none
CAP_CLASSES = ("snare", "kick")    # the hits a moved crash must not cover (its velocity cap)


def _tick(grid, sec):
    """The tick a hit is written on (build places it there); without a grid its second to the ms."""
    return grid.tick_of(float(sec)) if grid is not None else round(float(sec), 3)


def _target_rank(cls) -> tuple:
    """Ties between hits at one second: a crash already there first, then a snare or kick, then the rest (by name, so
    the order of the list never decides)."""
    return (cls != "crash", cls not in CAP_CLASSES, str(cls))


def apply_drums(hits: list, would: list | None, on, stereo: dict | None, grid=None,
                cap_hits: list | None = None) -> tuple[list, dict]:
    """hits: [[sec, cls, conf]], would: parallel list of mabi-ear's verdicts ({"hats": "open_hat"|"drop",
    "hats_on_eighth": ..., "hats_off_eighth": ..., "crash": "crash", "crash_db": dB} or None). With `grid` the hat
    verdict is the one for the hit's slot on that grid. A crash verdict wins over the hat rules. A promoted crash
    carries a 4th field, its velocity (crash_velocity of crash_db), when mabi-ear gave crash_db. A hit whose wash
    begins later ("crash_at": the second of the hit where it begins) stays as it is, and a crash goes on that hit's
    tick at the wash's velocity (crash_velocity of its crash_db). Where a snare or kick is on that tick, every wash
    that adds a crash there is capped at the quietest of them (hit_velocity of its confidence), so the crash covers
    none of them more than a crash the default found with that confidence would; on any other tick (a hat, ride,
    ghost, side stick or a dropped hit) the crash keeps the wash's velocity. `cap_hits` names the hits that will be
    written (drums.written_hits): a snare or kick that is heard but left out of the MIDI caps nothing. Without it
    every hit given counts as written. One crash per tick: where another late
    wash already added one, it takes the louder of the two capped velocities; where a crash was there before (found
    by the default or promoted) nothing is added and it takes the louder of its velocity and the wash's, as the
    default already put a crash with that snare or kick. The result does not depend on the order of the washes.
    With `grid`, info["hats"]["emptied_bars"] names the bars `hats` left without a hat (_emptied_bars).
    Returns (hits, info for the report)."""
    on = [d for d in on if d in DRUMS]
    kind = (stereo or {}).get("kind")
    verdicts = would is not None and len(would) == len(hits)
    usable = kind == "stereo" and verdicts
    would = would if usable else [None] * len(hits)
    would = [None if not w else {**w, "hats": _hat_verdict(w, h, grid)} for w, h in zip(would, hits)]
    changed = {d: {} for d in DRUMS}
    out = []
    for h, w in zip(hits, would):
        w = w or {}
        new, by = None, None
        if "crash" in on and w.get("crash"):
            new, by = "crash", "crash"
        elif "hats" in on and w.get("hats"):
            new, by = w["hats"], "hats"
        if new is None or new == h[1]:
            out.append(h)
            continue
        k = "removed" if new == "drop" else f"{h[1]}->{new}"
        changed[by][k] = changed[by].get(k, 0) + 1
        if new == "crash" and w.get("crash_db") is not None:
            # a promoted crash is as loud as the stem says against the song's clear crashes (4th field = velocity)
            out.append([h[0], new, h[2], crash_velocity(w["crash_db"])])
        elif new != "drop":
            out.append([h[0], new, h[2]])
        else:
            out.append(None)
    emptied = _emptied_bars(grid, hits, out) if grid is not None else []
    targets = _late_targets(hits, would)
    crash_on = {}              # tick -> index in out of a crash there before any late wash (default or promoted)
    for j, h in enumerate(out):
        if h is not None and h[1] == "crash":
            crash_on.setdefault(_tick(grid, h[0]), j)
    added = {}                 # tick -> the crash a late wash added there
    for i, m in (targets if "crash" in on else []):
        w = would[i]
        vel = crash_velocity(w["crash_db"]) if w.get("crash_db") is not None else None
        t = _tick(grid, hits[m][0])
        if t not in crash_on:
            caps = [hit_velocity(h[2]) for h in (hits if cap_hits is None else cap_hits)
                    if h[1] in CAP_CLASSES and _tick(grid, h[0]) == t]
            if caps:
                vel = min(caps) if vel is None else min(vel, min(caps))
        if t in crash_on or t in added:
            # a crash is already on that tick: nothing added, the louder velocity kept
            if t in crash_on:
                e = out[crash_on[t]] = list(out[crash_on[t]])
            else:
                e = added[t]
            cur = e[3] if len(e) > 3 and e[3] is not None else hit_velocity(e[2])
            if vel is not None and vel > cur:
                e[3:] = [vel]
            changed["crash"]["late_wash_on_crash"] = changed["crash"].get("late_wash_on_crash", 0) + 1
            continue
        added[t] = [float(hits[m][0]), "crash", hits[m][2], vel]
        changed["crash"]["late_wash->crash"] = changed["crash"].get("late_wash->crash", 0) + 1
    out = [h for h in out if h is not None]
    if added:
        out = sorted(out + list(added.values()), key=lambda h: h[0])
    n_closed = sum(1 for h in hits if h[1] == "closed_hat")
    n_crash = sum(1 for h in hits if h[1] == "crash")
    w_hats = sum(1 for w in would if w and w.get("hats"))
    # the crashes it would add, one per tick: the ticks of promoted hits and of the hits a late wash goes to, less the
    # ticks a crash the default found is already on
    have = {_tick(grid, h[0]) for h in hits if h[1] == "crash"}
    w_crash = len(({_tick(grid, h[0]) for h, w in zip(hits, would) if w and w.get("crash")}
                   | {_tick(grid, hits[m][0]) for _, m in targets}) - have)
    info = {"on": on, "stereo": kind, "stereo_width_db": (stereo or {}).get("width_db"),
            "hats": {"ran": "hats" in on and usable, "changed": changed["hats"], "emptied_bars": emptied,
                     "would_change": w_hats, "sign": usable and "hats" not in on and sign(w_hats, n_closed)},
            "crash": {"ran": "crash" in on and usable, "changed": changed["crash"], "would_add": w_crash,
                      "sign": usable and "crash" not in on and w_crash >= 4 and w_crash > n_crash}}
    if on and not usable:
        info["skipped"] = "no_verdicts" if kind == "stereo" else kind or "unknown"
    return out, info


def _emptied_bars(grid, hits, out) -> list[dict]:
    """The bars to name in the report, [{"bar": number, "sec": its start, "removed": hits removed}]: `hats` removed at
    least EMPTIED_MIN hats of the bar as a cymbal's ring, and no closed or open hat is left in it. `out` is parallel to `hits` (None =
    removed). A ride left is not a hat left (the hats rules never judge rides), and neither is a crash: the report only
    asks a person to listen, so a bar too many costs little and a missed one is what to avoid. A hit belongs to the bar
    its note is written in (a hit just before a barline: the next bar), numbered as the notes are; a hit that snaps
    past the end of the last bar is written after the grid and belongs to no bar. Nothing is put back: such a bar can
    have hats on the beats, not where the removed hits were, or none at all (only crashes), and only a listener can tell."""
    removed, left = Counter(), set()
    for h, new in zip(hits, out):
        if new is not None and new[1] not in HATS:
            continue
        i, c = grid.snap(float(h[0]))
        if c >= grid.bars[i].cells:      # past the end of the last bar: neither a hat left in it nor one it lost
            continue
        if new is None:
            removed[i] += 1
        else:
            left.add(i)
    return [{"bar": grid.bars[i].n, "sec": round(float(grid.bars[i].start), 2), "removed": n}
            for i, n in sorted(removed.items())
            if n >= EMPTIED_MIN and i not in left]


def _late_targets(hits, would) -> list[tuple[int, int]]:
    """[(i, m)]: hit i's wash begins later at hit m. would[i]["crash_at"] is that hit's second: the hits within
    LATE_MATCH_SEC of it (so a caller that rounds otherwise still finds it), a crash first, then a snare or kick, then
    the rest; with none that close, the nearest hit within LATE_NEAR_SEC; with none, the wash goes nowhere."""
    out = []
    for i, w in enumerate(would):
        if not w or w.get("crash_at") is None or w.get("crash"):
            continue
        at = float(w["crash_at"])
        d = {j: abs(float(hits[j][0]) - at) for j in range(len(hits)) if j != i}
        near = [j for j, x in d.items() if x <= LATE_NEAR_SEC]
        if not near:
            continue
        m = min(near, key=lambda j: (d[j] > LATE_MATCH_SEC, d[j] if d[j] > LATE_MATCH_SEC else 0.0,
                                     _target_rank(hits[j][1]), d[j], j))
        out.append((i, m))
    return out


def _bars_at(at: list[dict]) -> str:
    """The bars of `at` as printed, each with the time of its first entry (hats: the bar's start; lead-low: the first note
    taken from it): at most LISTED_MAX, the rest counted."""
    from .report import clock
    first: dict[int, float] = {}
    for a in at:
        first.setdefault(a["bar"], a["sec"])
    s = ", ".join(f"{bar}마디({clock(sec)})" for bar, sec in list(first.items())[:LISTED_MAX])
    return s + (f" 외 {len(first) - LISTED_MAX}곳" if len(first) > LISTED_MAX else "")


def agent_lines(lead: dict | None) -> list[str]:
    """What only the agent needs about the detector lines, printed under them as the questions' agent lines are."""
    x = (lead or {}).get("lead-low") or {}
    if not x.get("removed_at"):
        return []
    a = x["removed_at"][0]
    return [f"가수가 정말 낮게 노래한다는 답이면 매니페스트 lead.replace에 그 음의 pos와 pitch를 적습니다(예: "
            f'{{"lead": {{"replace": [{{"pos": "{a["pos"]}", "pitch": {a["pitch"]}}}]}}}}). 그 음이 적은 높이로 돌아옵니다. '
            f"뺀 음은 draft_report.json의 roles.lead.detectors.lead-low.removed_at에 모두 있습니다. 전부 되돌리려면 "
            f"--no-try lead-low를 붙여 다시 돌립니다."]


def report_lines(drums: dict | None, bass: dict | None, lead: dict | None = None,
                 other: dict | None = None) -> tuple[list[str], list[str]]:
    """(lines for the detectors that ran or were skipped, one-sentence suggestions) in Korean. other: the result of
    lead-alternatives ({"entries": [...]} or {"problem": ...}; None = it did not run), counted here and listed in its
    question."""
    from .report import clock
    ran, sug = [], []
    if drums:
        for d in DRUMS:
            x = drums.get(d) or {}
            if x.get("ran"):
                ch = x.get("changed") or {}
                ran.append(f"{d}: " + (", ".join(f"{_ko(k)} {v}" for k, v in ch.items()) or "바뀐 것 없음"))
                bars = x.get("emptied_bars") or []
                if bars:
                    ran.append(f"{d}: 심벌의 여운으로 읽은 하이햇을 빼고 나니 하이햇이 남지 않은 마디가 {len(bars)}곳 "
                               f"있습니다. 원곡의 그 마디를 들어 보고, 하이햇이 이어지면 들리는 대로 직접 넣어 주세요: "
                               f"{_bars_at(bars)}")
            elif x.get("sign"):
                sug.append(SIGN_KO[d])
        if drums.get("skipped"):
            names = ", ".join(drums["on"])
            if not drums.get("problem") and drums["skipped"] in DRUM_SKIP_KO:
                ran.append(f"{names}: {DRUM_SKIP_KO[drums['skipped']]}")
            else:
                reason = drums.get("problem") or DRUM_PROBLEM_KO.get(drums["skipped"], "드럼 스템의 스테레오 정보가 없습니다")
                ran.append(f"{names}: 검출을 건너뛰었습니다 ({reason})")
    if bass:
        if bass.get("on") and bass.get("skipped"):
            reason = bass.get("problem") or "베이스 검출 결과가 없습니다"
            ran.append(f"{', '.join(bass['on'])}: 검출을 건너뛰었습니다 ({reason})")
        x = bass.get("bass") or {}
        if x.get("ran"):
            ran.append(f"bass: 더한 음 {x.get('added', 0)}개")
        elif x.get("sign"):
            sug.append(SIGN_KO["bass"])
        x = bass.get("bass-octave") or {}
        if x.get("ran"):
            up = f", 올린 음 {x['raised']}" if x.get("raised") else ""
            ran.append(f"bass-octave: 한 옥타브 내린 음 {x.get('lowered', 0)}{up}")
            for key, what in (("listed_19_at", "더 낮은 음의 배음을 읽었을 수 있는 음"),
                              ("listed_12_at", "바로 앞의 같은 음은 한 옥타브 내렸지만 이 음도 내릴지 확실하지 않은 음")):
                at = x.get(key) or []
                if not at:
                    continue
                where = ", ".join(f"{a['bar']}마디 {a['beat']:g}박({clock(a['sec'])}) {a['pitch']}→{a['if_lower']}"
                                  for a in at[:LISTED_MAX])
                more = f" 외 {len(at) - LISTED_MAX}개" if len(at) > LISTED_MAX else ""
                ran.append(f"bass-octave: {what} {len(at)}개는 그대로 두었습니다. "
                           f"들어 보고 화살표 뒤의 음이 맞으면 고쳐 주세요: {where}{more}")
        elif x.get("sign"):
            sug.append(SIGN_KO["bass-octave"])
    x = (lead or {}).get("lead-low") or {}
    if x.get("removed_at"):
        ran.append(f"lead-low: 멜로디의 다른 음보다 훨씬 낮은 음 {x['removed']}개를 뺐습니다. 대개 말소리나 "
                   f"숨소리입니다. 원곡에서 이 구간을 들어 보고, 가수가 실제로 그렇게 낮게 부르면 알려 주세요: {_bars_at(x['removed_at'])}")
    elif x.get("ran"):
        ran.append(f"lead-low: 뺀 음 {x['removed']}개")
    if other:
        n = len(other.get("entries") or [])
        ran.append(f"{ALTERNATIVES}: " + (f"건너뛰었습니다 ({other['problem']})" if other.get("problem") else
                                          f"다르게 들린 곳 {n}곳" + (", 고치지 않고 아래 질문에 적었습니다" if n else "")))
    return ran, sug


# every key of a detector's `changed` that the report can show, in Korean (keys not listed here are a bug:
# tests/test_draft_detectors.py checks that no line of the report keeps an English key)
KO_CHANGES = {
    "removed": "뺀 타격",
    "late_wash->crash": "울림이 시작하는 타격에 더한 크래시",
    "late_wash_on_crash": "이미 있던 크래시에서 시작한 울림",
}
KO_CLASSES = {"closed_hat": "닫힌 하이햇", "open_hat": "오픈 하이햇", "ride": "라이드", "crash": "크래시"}


def _ko(k: str) -> str:
    if k in KO_CHANGES:
        return KO_CHANGES[k]
    a, _, b = k.partition("->")
    return f"{KO_CLASSES.get(a, a)}→{KO_CLASSES.get(b, b)}"
