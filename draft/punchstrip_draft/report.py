"""draft_report.json / draft_report.md: per-section grid traffic light, unverified hints for the other roles, grid
events, the headline label, the questions a listener should answer, and the excerpts to listen to first.

Only the grid has a traffic light (green / yellow / red). On the songs with known barlines it was checked on, every green
section has all its barlines right, and yellow or red sections are never more accurate than green ones. For lead,
drums, bass and chords no truth-free signal orders the sections by accuracy on every song, so those roles get no
light: their signals are shown as unverified hints, and a section is never shown green for them.

Headline label rule (it rests only on the grid and on hard failures):
- checked   every `playable` condition holds AND a corrections manifest's `reviewed` ranges together cover EVERY bar
            of the song (a reviewer went through every section's questions, the standing ones included).
- playable  not checked, but: no red grid section, one constant tempo (no sustained tempo segment), enough grid
            evidence (or tempo and meter given in the manifest), a sung lead was found, and no stage was left out.
- draft     everything else (also: no lead found, the lead taken from an instrument because no singing was found, or
            a mabi-ear stage failed and its role was left out).
"""
from __future__ import annotations

import math
from itertools import combinations
from typing import NamedTuple

import numpy as np

from .grid import MIDI_TEMPO_RANGE, enough_digits

SCHEMA = "punchstrip-draft/report-1"


class Ask(NamedTuple):
    """One question of the report. `text` is read by the person who listens: what it states must be true of every bar
    range it is asked for, for every code in `codes` (tests/test_questions.py ties each code to the claim). The ranges
    are printed under it. What only the agent needs, such as manifest keys, goes into `agent`."""
    kind: str
    codes: tuple
    text: str
    agent: str | None = None


# The loss of a semitone band in the mean of left and right from which the report asks: about a quarter of the amplitude is
# left (25.1 %). The listener's sentences say it in words; the number is in the agents' line and in the JSON (ask.loss_db).
# mabi-ear's own limit (6 dB, about half the amplitude) is passed somewhere in most bars of an ordinary stereo recording;
# what it finds is in the JSON and is not asked about.
STEREO_ASK_DB = 12.0
STEREO_LOST = "좌우를 평균하면서 일부 음역에서 소리가 서로 크게 지워진"


def _stereo_agent(role: str) -> str:
    return ("매니페스트로 고치는 항목이 아닙니다. 모노로 합치면 그 소리가 또 지워지니 스테레오 그대로 들려줍니다(이런 마디가 든 발췌는 "
            "스테레오로 잘라 두었습니다). 빠진 음이 있다는 답이면 악보로 옮긴 뒤 적습니다. 귀로 정하기 어려우면 원곡의 왼쪽과 오른쪽 "
            "채널을 각각 모노 파일로 저장해 이 도구를 따로 돌리고 그 마디를 비교합니다. draft_report.json에서는 "
            f"roles.{role}.stereo.bars(6 dB 넘게 약해진 마디 전부, 묻지 않는 곳도 들어 있음)와 "
            f"roles.{role}.stereo.ask.unresolved_bars({STEREO_ASK_DB:g} dB 넘게 약해져 확인이 필요한 마디 전부)부터 봅니다. "
            "음높이와 dB를 적은 per_bar에는 약해진 소리가 큰 마디만 들어 있습니다.")


ASKS = (
    Ask("grid", ("GRID_REPHASED", "GRID_ODD_BAR", "GRID_DOWNBEAT_MISMATCH", "GRID_ODD_DETECTED_BAR",
                 "GRID_DOWNBEAT_EXCURSION"),
        "마디의 첫 박이 확실하지 않은 곳입니다. 조금 앞에서부터 박을 세며 들으면 첫 박이 고르게 이어지나요, 중간에 "
        "어긋나나요?",
        "짧거나 긴 마디(2/4, 3/4, 5/8)가 있다는 답이면 매니페스트 grid.meter_changes, 마디선이 처음부터 밀렸다는 답이면 "
        "grid.bar1_shift_beats, 첫 박이 고르게 이어진다는 답이고 보고서의 격자에 짧거나 긴 마디가 "
        "잡혔다면 grid.meter_holds에 그 마디를 넉넉히 포함한 범위를 적습니다. 원곡에 클릭을 얹어 들려주면 더 정확히 알 수 있습니다."),
    Ask("grid", ("GRID_TEMPO_SEGMENT",),
        "빠르기가 곡의 주된 빠르기와 다르게 잡혔습니다. 실제로 빨라지거나 느려지나요?",
        "빠르기가 그대로라는 답이고 도구가 두 배나 절반으로 잡은 것이면 매니페스트 grid.tempo_fold로 고칩니다."),
    Ask("octave", ("LEAD_OCTAVE_JUMP",),
        "멜로디가 주변 몇 마디의 보통 음높이보다 훨씬 높거나 낮게 잡혔습니다. 원곡에서도 그만큼 높거나 낮게 들리나요?",
        "lead의 옥타브를 확인하는 질문입니다. 그렇지 않다는 답이면 매니페스트 lead.octave에 그 마디와 shift(12 또는 -12)를 "
        "적습니다."),
    Ask("bass_repeat", ("BASS_REPEATS_SPLIT", "BASS_ONE_PITCH_RUN"),
        "베이스에서 같은 음이 이어지는 것으로 잡혔습니다{octave}. 그 음을 되풀이해 치나요, 한 번 치고 길게 끄나요?",
        "도구의 판단과 다르면 매니페스트 bass.repeats에 그 마디와 split(되풀이를 살림)·merge(한 음으로 합침)·none(나눈 "
        "그대로)을 적습니다. 이 판단은 측정한 네 곡 중 둘에서 되풀이를 많이 놓쳤습니다."),
    Ask("bass_low", ("BASS_UNTRACKED",),
        "베이스 소리는 나는데 음높이를 대부분 읽지 못했습니다. 베이스가 어떤 음을 치나요?",
        "빠진 음은 매니페스트로 넣을 수 없으니 악보로 옮긴 뒤 적습니다. 적힌 음의 높이만 다르면 매니페스트 bass.replace에 그 "
        "음의 pos와 맞는 pitch를 적습니다."),
    Ask("bass_low", ("BASS_LOW_NOTES",),
        "베이스에 낮은 시(B1) 이하의 음이 있습니다. 원곡의 베이스도 그렇게 낮게 들리나요?",
        "한 옥타브 위로 들린다는 답이면 매니페스트 bass.octave에 그 마디와 shift 12를 적습니다."),
    Ask("drums", ("DRUMS_BLEED",),
        "드럼만 떼어 낸 소리에 다른 악기가 섞인 듯합니다. 여기서 스네어{gloss}나 하이햇·라이드 심벌이 실제로 들리나요?",
        "매니페스트에는 드럼 항목이 없습니다. 실제로 들리지 않는 악기의 타격은 악보로 옮긴 뒤 그 마디에서 지웁니다."),
    Ask("drums", ("SNARE_DENSE",),
        "스네어{gloss}가 약하게 치는 소리와 테두리 소리까지 합쳐 한 박({beat})에 평균 한 번 넘게 잡혔습니다. 실제로 그렇게 "
        "촘촘하게 치나요?",
        "매니페스트에는 드럼 항목이 없고 옵션으로 조정합니다(곡 전체에 적용됩니다). 그렇다는 답이면 --drums-snare all(걸러 낸 "
        "타격도 살림)과 --drums-ghosts(약하게 치는 소리도 적음)를 붙여 다시 돌립니다. 아니라는 답이면 두 옵션 없이 돌리고, "
        "테두리 소리가 아니면 --drums-side-stick none을 붙입니다. 그래도 너무 많이 잡힌 타격은 악보로 옮긴 뒤 지웁니다."),
    Ask("drums", ("HAT_DENSE",),
        "하이햇·라이드 심벌 소리가 합쳐서 한 박({beat})에 평균 {per_beat}번 넘게 잡혔습니다. 실제로 그렇게 촘촘하게 치나요?",
        "매니페스트에는 드럼 항목이 없고 하이햇 수를 줄이는 옵션도 없습니다. 아니라는 답이면 악보로 옮긴 뒤 그 마디에서 "
        "솎아 냅니다."),
    Ask("chords", ("CHORDS_LOW_CONF",),
        "화음을 또렷하게 읽지 못했습니다. 기타나 피아노처럼 화음을 치는 악기가 들리나요?",
        "chord_hint의 근음이 들리는 화음과 맞는지도 함께 확인합니다."),
    Ask("stereo", ("LEAD_STEREO_CANCEL",),
        f"멜로디를 뽑을 때 {STEREO_LOST} 곳입니다. {{share}}초안에 "
        "빠지거나 약하게 잡힌 음이 있을 수 있습니다. 이어폰으로 들으면 초안에 없는 멜로디 음이 들리나요?", _stereo_agent("lead")),
    Ask("stereo", ("BASS_STEREO_CANCEL",),
        f"베이스를 뽑을 때 {STEREO_LOST} 곳입니다. {{share}}초안에 "
        "빠지거나 약하게 잡힌 음이 있을 수 있습니다. 이어폰으로 들으면 초안에 없는 베이스 음이 들리나요?", _stereo_agent("bass")),
    Ask("stereo", ("CHORDS_STEREO_CANCEL",),
        f"화음을 읽을 때 {STEREO_LOST} 곳입니다. {{share}}초안의 "
        "화음에 빠진 음이 있을 수 있습니다. 이어폰으로 들으면 초안의 화음과 다르게 들리나요?", _stereo_agent("chords")),
)
ASKED = {c for q in ASKS for c in q.codes}
# role -> the code of bars where its stem cancels between the channels (stereo_role), the start of the sentence that
# replaces the question when that is so in more than half of the song's bars, and what its share is a share of
STEREO_CODE = {"lead": "LEAD_STEREO_CANCEL", "bass": "BASS_STEREO_CANCEL", "chords": "CHORDS_STEREO_CANCEL"}
STEREO_WHOLE = {"lead": "멜로디를 뽑을 때", "bass": "베이스를 뽑을 때", "chords": "화음을 읽을 때"}
STEREO_PART = {"lead": "멜로디를 뽑은 소리", "bass": "베이스를 뽑은 소리", "chords": "화음을 읽은 소리"}
STEREO_HANDLED = ("pooled", "per_channel")     # what mabi-ear says of a role it lost nothing of: a line, no question
STEREO_OPEN_SEC = 0.05                         # of a bar without a sure pitch, from which it stays a question
GRID_EVIDENCE = Ask(
    "grid_evidence", (),
    "곡 전체: 이 곡의 빠르기를 4분음표 기준 BPM {bpm}, 박자를 {meter}박자로 잡았습니다. 이 빠르기와 박자가 맞나요?",
    "격자를 믿을 근거가 부족합니다({why}). 템포가 두 배·절반이거나 박자가 틀렸을 수 있습니다. 곡의 템포(4분음표 BPM)와 "
    "박자를 매니페스트 grid.tempo_bpm과 grid.meter에 적습니다(예: "
    "{{\"grid\": {{\"tempo_bpm\": 97, \"meter\": \"6/8\"}}}}).")
# lead.alternatives: another reading of the sung line. The places are printed with "written→heard" (alternative_text)
ALTERNATIVES = Ask(
    "lead_alternatives", (),
    "멜로디를 다시 들어 보니 적힌 음과 다르게 들린 곳입니다. 원곡에서는 화살표 앞과 뒤 중 어느 쪽인가요?",
    "들어 본 사람이 뒤의 음이 맞다고 한 곳만 고칩니다(사람이 만든 악보가 있는 일곱 곡에서 뒤의 음이 맞은 곳은 다섯에 하나쯤). "
    "음 하나의 높이만 바꾸면 되는 곳은 매니페스트 lead.replace에 그 음의 pos와 맞는 pitch를 적습니다{example}. 음을 나누거나 "
    "쉼표에 넣거나 줄여야 하는 곳은 매니페스트로 고칠 수 없으니 악보로 옮긴 뒤 고칩니다. 모든 곳의 pos와 들은 음은 "
    "draft_report.json의 roles.lead.alternatives.entries에 있습니다. 이 목록을 끄려면 --no-try lead-alternatives를 붙입니다.")
MAX_PLACES = 12             # places of that question printed with their notes; the rest are counted
MAX_HEARD = 4               # pitches printed for one place
# the beat the drum questions count by: Meter.qfac -> name (it may be another level than the one a listener taps)
BEAT_KO = {0.5: "8분음표", 1.0: "4분음표", 1.5: "점4분음표", 2.0: "2분음표"}
SNARE_GLOSS = "(작은북)"     # once per report, at the first mention of the snare (questions: the first one that names it)
OCTAVE_APART = ". 일부는 옥타브가 다르게 적혀 있습니다"      # the bass repeats: one note of a pair was moved by octaves since
UNASKED_KO = {"BASS_REPEATS_SPLIT": "같은 음 되풀이", "BASS_ONE_PITCH_RUN": "한 음만 이어지는 곳",
              "BASS_UNTRACKED": "음높이를 대부분 읽지 못한 곳", "BASS_LOW_NOTES": "낮은 음(B1 이하)"}        # the counts of the bass line
MAX_SPANS = 3               # bar ranges printed under one question (read on a phone); the rest are counted
LIGHT = {"green": 0, "yellow": 1, "red": 2, "rest": 0}


def section_bars(grid, n_bars: int | None = None) -> list[tuple[int, int]]:
    if n_bars is None:
        bar_s = float(np.median([b.end - b.start for b in grid.bars]))
        n_bars = 4 if bar_s >= 2.0 else 8
    out = []
    i = 1
    N = len(grid.bars)
    while i <= N:
        out.append((i, min(N, i + n_bars - 1)))
        i += n_bars
    return out


def _light(codes_red, codes_yellow):
    return "red" if codes_red else ("yellow" if codes_yellow else "green")


COMMON_METERS = ("4/4", "3/4", "2/4", "6/8", "12/8")
MIN_DURATION = 60.0         # seconds
MIN_BARS = 16
BPM_RANGE = (50.0, 200.0)   # quarter-note BPM a grid is trusted in without being told


MIN_SAMPLE_RATE = 22050     # Hz of the input file
MIN_BANDWIDTH = 7000.0      # Hz of the decoded mix (-60 dB point): real recordings reach 16-22 kHz


def grid_evidence(duration: float, grid, manifest_grid: dict | None, input_info: dict | None = None) -> dict:
    """Minimum evidence for trusting the automatic tempo and meter. A short excerpt, few bars, a tempo outside the
    usual range, a rarely seen meter, or a narrow-band input (sample rate under 22.05 kHz, or a file upsampled from
    one: little above 7 kHz): the beat level and the meter may be wrong (a 6/8 song can come out in
    2/4 or 4/4 at another tempo). Then every grid light is at least yellow, the headline is draft and the report asks
    for tempo and meter. A manifest that gives both grid.tempo_bpm and grid.meter settles it. `light`: the best light this check leaves a
    section, so green when it finds nothing or is settled."""
    mg = manifest_grid or {}
    ii = input_info or {}
    why = []
    sr, bw = ii.get("sample_rate"), ii.get("bandwidth_hz")
    if sr and sr < MIN_SAMPLE_RATE:
        why.append(f"낮은 샘플레이트({sr} Hz < {MIN_SAMPLE_RATE} Hz)")
    elif bw is not None and bw < MIN_BANDWIDTH:
        why.append(f"좁은 대역(약 {bw / 1000:.1f} kHz까지, 낮은 샘플레이트에서 바꾼 파일로 보임)")
    if duration < MIN_DURATION:
        why.append(f"짧은 입력({duration:.0f}초 < {MIN_DURATION:.0f}초)")
    if len(grid.bars) < MIN_BARS:
        why.append(f"마디가 적음({len(grid.bars)} < {MIN_BARS})")
    if not BPM_RANGE[0] <= grid.quarter_bpm <= BPM_RANGE[1]:
        why.append(f"드문 템포({grid.quarter_bpm:.0f}, 보통 {BPM_RANGE[0]:.0f}–{BPM_RANGE[1]:.0f})")
    if any(e["type"] == "manifest_tempo_meter" for e in grid.events):
        why.append(f"박자({grid.meter.ts})는 매니페스트의 템포에 맞춰 고른 것")
    if grid.meter.ts not in COMMON_METERS:
        why.append(f"드문 박자({grid.meter.ts})")
    given = bool(mg.get("tempo_bpm")) and bool(mg.get("meter"))
    severe = duration < 30.0 or len(grid.bars) < 8
    uncertain = bool(why) and not given
    return {"uncertain": uncertain, "reasons": why, "settled_by_manifest": bool(why) and given,
            "light": "green" if not uncertain else "red" if severe else "yellow"}


EVENT_CODE = {"rephase": "GRID_REPHASED", "odd_bar": "GRID_ODD_BAR", "downbeat_mismatch": "GRID_DOWNBEAT_MISMATCH",
              "odd_detected_bar": "GRID_ODD_DETECTED_BAR", "downbeat_excursion": "GRID_DOWNBEAT_EXCURSION",
              "tempo_fold": "GRID_FOLDED", "tempo_segment": "GRID_TEMPO_SEGMENT", "manifest_meter": "GRID_MANIFEST"}


def grid_light(grid, a: int, b: int, evidence: dict | None = None):
    red, yel = [], []
    res_all = (grid.evidence.get("beat_residual_ms") or [])[a - 1:b]
    if not any(x is not None for x in res_all):
        yel.append("GRID_NO_EVIDENCE")        # no detected beat in the section: the grid there is extrapolated
    if evidence and evidence.get("uncertain"):
        (red if evidence["light"] == "red" else yel).append("GRID_LOW_EVIDENCE")
    for e in grid.events:
        e0 = e.get("bar")
        e1 = e.get("bar_end", e0)
        if e0 is None or e1 < a or e0 > b:
            continue
        if e["type"] in EVENT_CODE:
            # a downbeat mismatch is yellow, not red: the barlines are usually right there (Beat This downbeats are
            # unreliable in sparse intros and around slips); real barline errors come with odd bars
            (red if e["type"] in ("rephase", "odd_bar") else yel).append(EVENT_CODE[e["type"]])
    res = [x for x in (grid.evidence.get("beat_residual_ms") or [])[a - 1:b] if x is not None]
    if res and float(np.mean(res)) > 30:
        yel.append("GRID_BEAT_RESIDUAL")
    return _light(red, yel), sorted(set(red + yel))


ROLE_TRACK = {"lead": "lead", "bass": "bass", "drums": "drums", "chords": "chord_hint"}   # role -> track of roles.mid


def written_notes(grid, rows, a: int, b: int) -> tuple[bool, int]:
    """Does a track of roles.mid sound in bars a..b, and how many of its notes start there? `rows`: the track as
    written ((tick, end, pitch, velocity), midi_out.clean_notes). Only this says that a role rests: what was heard
    there can snap to the next bar, be filtered or muted, or ring on from the bars before."""
    t0, t1 = grid.bars[a - 1].tick, grid.bars[b - 1].tick + grid.bars[b - 1].ticks
    return any(r[0] < t1 and r[1] > t0 for r in rows), sum(t0 <= r[0] < t1 for r in rows)


def lead_light(sig, flags, jumps, a, b, instrumental: bool):
    """flags: the experimental two-voice flags (only with --salience; None otherwise: no harmony hint at all)."""
    s = [d for d in sig[a - 1:b] if d.get("raw_onsets")]
    if not s:
        return "rest", []
    red, yel = [], []
    fl = [flags[d["bar"] - 1] for d in s] if flags is not None else []
    if any(fl):
        yel.append("LEAD_TWO_VOICES_EXPERIMENTAL")
    if any(a <= j <= b for j in jumps):
        yel.append("LEAD_OCTAVE_JUMP")
    off = [d["offpitch"] for d in s if "offpitch" in d]
    if off and np.mean(off) > 22:
        yel.append("LEAD_OFFPITCH")
    sd = [d["seed_disagree"] for d in s if "seed_disagree" in d]
    if sd and np.mean(sd) > 0.4:
        yel.append("LEAD_SEED_UNSTABLE")
    td = [d["tracker_disagree"] for d in s if "tracker_disagree" in d]
    if td and np.mean(td) > 0.7:
        yel.append("LEAD_TRACKERS_DISAGREE")
    if instrumental:
        yel.append("LEAD_FROM_INSTRUMENT")
    return _light(red, yel), red + yel


def bass_light(bf, a, b):
    s = bf[a - 1:b]
    if not any(d["notes"] for d in s) and not any(d["untracked"] for d in s):
        return "rest", []
    red, yel = [], []
    if sum(d["untracked"] for d in s) >= 2:
        red.append("BASS_UNTRACKED")
    n = sum(d["notes"] for d in s)
    if n:
        if sum(d["repeats"] for d in s) >= 2:
            yel.append("BASS_REPEATS_SPLIT")
        if any(d.get("one_pitch") for d in s):
            yel.append("BASS_ONE_PITCH_RUN")
        # a share, not a single note: E1 to B1 is the ordinary bottom of a four-string bass and most songs go there now
        # and then. The summary names fewer notes than that (unasked) without a question; a low note that the signal
        # itself puts in doubt is on the bass-octave lists, and what the game cannot sound has its own line
        if sum(d["low"] for d in s) / n >= 0.3:
            yel.append("BASS_LOW_NOTES")
        # a note that the octave detector moved is on the count; the warning is for what is still open
        if sum(d["amb"] - d.get("amb_moved", 0) for d in s) / n >= 0.4:
            yel.append("BASS_OCTAVE_AMBIGUOUS")
    return _light(red, yel), red + yel


def drums_light(lab):
    if not sum(lab["kept_hits"].values()):
        return "rest", []
    codes = lab["codes"]
    red = [c for c in codes if c == "DRUMS_BLEED"]
    yel = [c for c in codes if c != "DRUMS_BLEED"]
    return _light(red, yel), codes


def chords_light(lab):
    if not lab["beats"]:
        return "rest", []
    return ("yellow" if lab["codes"] else "green"), lab["codes"]


class Reason(str):
    """A headline reason: the English text (JSON `reasons`, stable), a stable code and the Korean text for the md."""

    def __new__(cls, code: str, en: str, ko: str):
        r = super().__new__(cls, en)
        r.code, r.ko = code, ko
        return r


def headline(sections, grid, has_lead: bool, reviewed_bars: set, tempo_segments: int, evidence: dict | None = None,
             instrumental: bool = False, skipped=()):
    """See the module docstring. reviewed_bars: the bar numbers inside the manifest's `reviewed` ranges. skipped:
    stages that failed and were left out (their role is missing: a hard failure). Returns (label, [Reason])."""
    reasons = []
    for s in skipped:
        reasons.append(Reason("ROLE_SKIPPED", f"{s['role']} left out: {s['reason']}",
                              f"{s['role']} 빠짐: {s['reason']}"))
    if evidence and evidence.get("uncertain"):
        reasons.append(Reason("GRID_LOW_EVIDENCE",
                              "grid uncertain (" + "; ".join(evidence["reasons"]) + "): give tempo and meter in the manifest",
                              "격자를 믿을 근거가 부족함(" + "; ".join(evidence["reasons"]) + "): 매니페스트에 템포와 박자를 "
                              "알려 주세요"))
    grid_red = [s for s in sections if s["lights"]["grid"] == "red"]
    if grid_red:
        reasons.append(Reason("GRID_RED", f"grid: {len(grid_red)} section(s) red (meter change / barline shift to confirm)",
                              f"격자: 빨간 구간 {len(grid_red)}개(박자 바뀜이나 밀린 마디선을 확인할 곳)"))
    if tempo_segments:
        reasons.append(Reason("TEMPO_SEGMENTS", f"tempo: {tempo_segments} sustained tempo segment(s) besides the main tempo",
                              f"템포: 주 템포 말고 이어지는 템포 구간 {tempo_segments}개"))
    if not has_lead:
        reasons.append(Reason("NO_LEAD", "no lead line found", "lead 선율을 찾지 못함"))
    elif instrumental:
        reasons.append(Reason("LEAD_FROM_INSTRUMENT", "no singing found: the lead was taken from an instrument stem",
                              "노래를 찾지 못함: lead를 악기 스템에서 가져옴"))
    n_bars = len(grid.bars)
    every = bool(reviewed_bars) and all(n in reviewed_bars for n in range(1, n_bars + 1))
    if every and not reasons:
        return "checked", [Reason("REVIEWED_ALL", "the manifest's reviewed ranges cover every bar, and the grid has no "
                                  "red section", "매니페스트의 reviewed가 모든 마디를 덮고, 격자에 빨간 구간이 없음")]
    if reasons:
        return "draft", reasons
    why = [Reason("GRID_STEADY", "grid steady (the only role with a validated light); lead, bass, drums and chords are "
                  "unverified: answer the standing questions and listen before arranging",
                  "격자가 안정적임(검증된 신호등은 격자뿐). lead·bass·drums·chords는 확인되지 않았으니 고정 질문에 답하고 "
                  "들어 본 뒤 편곡하세요")]
    if reviewed_bars:
        k = len([n for n in reviewed_bars if n <= n_bars])
        why.append(Reason("REVIEWED_PART", f"reviewed {k} of {n_bars} bars; 'checked' needs all",
                          f"{n_bars}마디 중 {k}마디 확인됨. 'checked'는 모든 마디가 필요"))
    return "playable", why


def measured_ko(e: dict) -> str:
    """The measured tempo of an event and the whole number the MIDI has for it."""
    bpm = e.get("measured_bpm", 0)
    written = int(round(bpm))                                     # as midi_tempo rounds
    return f"녹음에서 잰 템포는 {enough_digits(bpm, written)} BPM이고, MIDI에는 {written} BPM으로 썼습니다."


def event_ko(e: dict) -> str:
    """Korean text of a grid event for the md report (the JSON keeps the English `detail` and the `type` code)."""
    t = e.get("type")
    f = e.get("factor")
    if t == "tempo_fold":
        return f"Beat This가 이 구간을 주 박의 {f:.3g}배로 잡아서 다시 접었습니다."
    if t == "tempo_segment":
        return (f"주 템포와 다른 템포({e.get('bpm_quarter', 0):.1f} BPM)가 이어집니다. MIDI는 주 템포 하나로 쓰고 마디는 녹음을 "
                "따릅니다.")
    if t == "segment_boundary":
        return (f"템포 구간이 여기서 시작합니다. 이 마디는 녹음에서 {e.get('cells_in_audio', 0):.1f}칸이고 "
                f"{e.get('ts') or '제 박자의'} 한 마디로 썼습니다.")
    if t == "odd_bar" and e.get("cause") == "fold_override_edge":
        return f"매니페스트 tempo_fold 범위의 끝을 {e.get('ts', '')} 한 마디로 맞췄습니다. 들어서 확인하세요."
    if t == "odd_bar":
        return (f"템포 구간이 여기서 시작합니다. 앞 마디가 {e.get('ts', '')} 박자(녹음에서 {e.get('cells_in_audio', 0):.1f}칸)라 "
                "박자 바뀜이 의심됩니다.")
    if t == "rephase":
        return (f"Beat This의 첫박이 여기서부터 옮겨 갑니다. {e.get('ts', '')} 한 마디로 마디선을 다시 맞췄습니다(박자 바뀜 "
                "의심, 들어서 확인).")
    if t == "downbeat_excursion":
        return ("Beat This의 첫박이 몇 마디 동안 옮겨 갔다가 같은 마디선으로 돌아왔습니다. 마디선은 그대로 두었습니다(첫박 "
                "추적 실수, 또는 서로 상쇄하는 짧은 마디와 긴 마디). 들어서 확인하세요.")
    if t == "manifest_meter":
        return f"매니페스트의 박자 바꿈({e.get('ts', '')})."
    if t == "downbeat_mismatch":
        return (f"{e.get('bar')}-{e.get('bar_end')}마디에서 Beat This의 첫박이 마디선에 오지 않습니다. 박자 바뀜이나 밀린 "
                "마디선이 의심됩니다. 들어서 확인하세요.")
    if t == "odd_detected_bar":
        return f"Beat This가 {e.get('bar')}마디 근처의 한 마디에서 {e.get('beats')}박을 셌습니다. 짧거나 긴 마디가 의심됩니다."
    if t == "manifest_tempo_level":
        return f"매니페스트 템포 {e.get('given_bpm', 0):g} BPM에 맞춰 박 단위를 {f:.3g}배로 바꿨습니다. {measured_ko(e)}"
    if t == "manifest_tempo_meter":
        return (f"자동으로 찾은 템포(4분음표 기준 {e.get('found_bpm', 0):.0f} BPM)가 게임의 템포 "
                f"범위({MIDI_TEMPO_RANGE[0]}–{MIDI_TEMPO_RANGE[1]} BPM)를 벗어나, 매니페스트 템포 "
                f"{e.get('given_bpm', 0):g} BPM에 맞춰 {e.get('ts', '')} 박자로 읽었습니다. 박자가 다르면 매니페스트 grid.meter에 "
                "적어 주세요.")
    if t == "manifest_tempo":
        return (f"매니페스트에 적은 템포는 {e.get('given_bpm', 0):g} BPM입니다. {measured_ko(e)} 마디 길이가 녹음과 맞도록 잰 템포를 "
                "씁니다.")
    if t == "manifest_tempo_fold":
        return f"이 구간에 매니페스트 tempo_fold를 적용했습니다(배율 {f:.3g})."
    if t == "manifest_hold":
        return (f"매니페스트 meter_holds 범위({e.get('bar')}-{e.get('bar_end')}마디)에서 Beat This의 첫박 {e.get('downbeats_off')}개가 "
                "잇달아 마디선을 벗어납니다. 이 범위의 마디 수가 맞는지 들어서 확인하세요.")
    return str(e.get("detail", ""))


STANDING = [
    {"kind": "two_voices_standing", "bars": None, "times": None, "codes": [],
     "text": "곡 전체: 두 사람이 서로 다른 음으로 함께 부르는 곳(화음)이 있나요? 있으면 몇 분 몇 초쯤인지 알려 주세요.",
     "agent": "이 도구는 그런 구간을 찾지 못합니다. 있다는 답이면 그 마디 범위를 매니페스트 lead.voice에 적습니다(upper 또는 "
              "lower로 한 목소리를 고르거나 mute). 그곳의 lead는 훨씬 덜 정확합니다(한 듀엣 곡에서 첫째 목소리 재현율이 혼자 "
              "부르는 곳 0.95, 화음 구간 0.56)."},
]


def _bars_in(spans) -> int:
    return sum(b - a + 1 for a, b in spans)


def _merged(spans) -> list[list[int]]:
    """Bar ranges in order, those that touch or overlap joined."""
    out: list[list[int]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _open_sec(grid, n: int, spans) -> float:
    """How much of bar n lies in these spans of seconds."""
    t0, t1 = grid.bar_span(n, n)
    return sum(max(0.0, min(t1, b) - max(t0, a)) for a, b in spans or [])


def _named_bars(grid, spans) -> list[list[int]]:
    """The bars in which mabi-ear names these open seconds (unresolved_sec). It counts them in steps of
    STEREO_OPEN_SEC, so they reach up to that far past a bar line: a bar needs twice as much."""
    return _merged([b.n, b.n] for b in grid.bars if spans and _open_sec(grid, b.n, spans) >= 2 * STEREO_OPEN_SEC - 1e-6)


def _open_bars(bars, grid, block: dict) -> list[list[int]]:
    """Of these bar ranges the bars that a tool did not settle, by the seconds in its `stereo` block: it read the two
    channels nowhere in the bar (read_sec), or STEREO_OPEN_SEC of the bar have no pitch they agree on (unresolved_sec)."""
    return _merged([n, n] for a, b in bars for n in range(a, b + 1) if _open_sec(grid, n, block.get("read_sec")) <= 0
                   or _open_sec(grid, n, block.get("unresolved_sec")) >= STEREO_OPEN_SEC)


def stereo_role(found: dict, role: str, stem: str, grid, duration: float | None = None, left_out: bool = False,
                handled: str | None = None, block: dict | None = None) -> dict:
    """`roles.<role>.stereo`: the bars where the average of left and right, which the role's trackers listen to, loses
    part of the stem. found: the result of the `stereo` stage. It is told twice in the same words: at mabi-ear's own limit
    (the detail), and in `ask` at STEREO_ASK_DB, which alone decides what the report says and asks.
    A role that a limit says nothing about was not measured at it, which is not the same as nothing cancelling (`bars`
    empty). whole_song: more than half of the song's bars (of `ask`: told in one sentence under the role instead of a
    question). left_out: the role itself is missing, so nothing is said.
    unresolved_bars: those of `bars` in which the role was read from that average only. All of them, unless the tool that
    gave the role's notes says otherwise in `handled` ("pooled" and "per_channel": it read both channels and lost nothing;
    "warned", or None from a tool that does not say: it read the average) or in the seconds of its own `stereo` block.
    Everything is measured on the stem and on this grid, never on notes: what splits, merges or removes notes later
    changes none of it."""
    end, who = math.inf if duration is None else duration, {"stem": stem, **({"role_left_out": True} if left_out else {})}
    why, ask = found.get("problem"), found.get("ask") or {}
    out = _stereo_at(found.get("roles") or {}, role, who, why, grid, end, handled, block, (block or {}).get("unresolved_sec"))
    if out.get("bars"):
        out["code"] = STEREO_CODE[role]
    return {**out, "ask": _stereo_at(ask.get("roles") or {}, role, {"loss_db": -STEREO_ASK_DB}, why, grid, end, handled, block,
                                     (ask.get("unresolved_sec") or {}).get(role), (ask.get("whole") or {}).get(role) or {})}


def _stereo_at(roles: dict, role: str, who: dict, problem: str | None, grid, end: float, handled: str | None,
               block: dict | None, named, whole: dict | None = None) -> dict:
    """What one limit found of a role (see stereo_role). named: the seconds the role's tool leaves open at this limit. How
    the tool read its stem (handled, block) does not depend on the limit.
    whole (of `ask`): what the reading that gave `named` says of the stem from its beginning to its end. When it names a bar
    that the reading of the bars does not have, the share and the strongest notes are its own, so that they are of all the
    places named; affected_pct_of says which ("bars": of all energy in the song's bars, "stem": in the whole stem)."""
    named = _named_bars(grid, named)
    if role not in roles and not named:
        return {"measured": False, **who, "reason": problem or "no result for this role"}
    x = roles.get(role) or {}
    bars = _merged((x.get("measures_at") or []) + named)
    of = whole if whole and bars != _merged(x.get("measures_at") or []) else x
    if block and ("read_sec" in block or "unresolved_sec" in block):
        left = _open_bars(bars, grid, block)
        handled = "warned" if left else "per_channel"
    else:
        left = [] if handled in STEREO_HANDLED else bars
    out = {"measured": True, **who, "bars": bars, "bars_total": _bars_in(bars),
           "whole_song": 2 * _bars_in(left or bars) > len(grid.bars)}
    if bars:
        out |= {**({"handled": handled} if handled else {}), **({"unresolved_bars": left} if left else {})}
        out |= {"times": _times(grid, bars, end), "affected_pct": of.get("affected_pct_exact", of.get("affected_pct")),
                **({} if whole is None else {"affected_pct_of": "bars" if of is x else "stem"}), "strongest": of.get("strongest"),
                "per_bar": [{"bar": m["measure"], **{k: v for k, v in m.items() if k != "measure"}}
                            for m in x.get("measures") or []]}
    return out


def stereo_asked(stereo: dict | None, role: str) -> list[list[int]]:
    """The bars the stereo question of a role names, those that lose STEREO_ASK_DB and that its tool left open: none when
    they are most of the song or the role is missing."""
    x = (stereo or {}).get(role) or {}
    ask = x.get("ask") or {}
    return [] if ask.get("whole_song") or x.get("role_left_out") else ask.get("unresolved_bars") or []


def stereo_share(x: dict | None, role: str) -> str:
    """The sentence on how much of the role's sound its question is about, with a space after it: the energy that the bands
    and moments that lose STEREO_ASK_DB hold before the channels are averaged, of all that was measured for the role. It is
    not the energy lost. One below 0.1 % is still said; the JSON has it in full. "" when there is nothing to ask about."""
    ask = (x or {}).get("ask") or {}
    pct = ask.get("affected_pct")
    return "" if pct is None else (
        f"좌우를 합치기 전 {STEREO_PART[role]}에서 잰 전체 에너지 중, 상쇄가 일어난 시간대와 음역에 해당하는 비율은 "
        + (f"{round(pct, 1):g}%" if pct >= 0.1 else "0.1% 미만") + "입니다. "
        + ("마디로 나누지 않고 소리 파일 전체에서 잰 비율입니다. " if ask.get("affected_pct_of") == "stem" else ""))


def cancels_in(stereo: dict, a: int, b: int) -> bool:
    """Does any role's stem cancel in bars a to b, at either limit? A mono cut of them would lose that sound."""
    return any(x <= b and y >= a for s in stereo.values() for at in (s, s["ask"]) for x, y in at.get("bars") or [])


def stereo_codes(stereo: dict | None, role: str, a: int, b: int) -> list[str]:
    return [STEREO_CODE[role]] if any(x <= b and y >= a for x, y in stereo_asked(stereo, role)) else []


def stereo_lines(x: dict | None, role: str, n_bars: int) -> list[str]:
    """Under the role's line in the md: when its stem loses STEREO_ASK_DB in most of the song, and where its tool read the
    channels separately, which needs no answer."""
    share, x = stereo_share(x, role), {} if not x or x.get("role_left_out") else x["ask"]
    if not x.get("bars"):
        return []
    n, left = x["bars_total"], _bars_in(x.get("unresolved_bars") or [])
    if not left:
        return ["   - 좌우 상쇄: 왼쪽과 오른쪽을 합치면 소리가 서로 크게 지워지는 " + (
            f"마디가 전체의 절반을 넘어({n_bars}마디 중 {n}마디) 좌우를 따로 읽었습니다." if x["whole_song"]
            else f"곳은 좌우를 따로 읽었습니다: {where_text(x['bars'], x['times'])}")]
    calm = [f"   - 좌우 상쇄: 왼쪽과 오른쪽을 합치면 소리가 서로 크게 지워지는 {n}마디 중 {n - left}마디는 좌우를 따로 읽었습니다."]
    calm = calm if left < n else []
    if not x["whole_song"]:                                   # the bars left open are the question
        return calm
    return calm + [
            f"   - 곡 전체: {STEREO_WHOLE[role]} {STEREO_LOST} 마디가 "
            f"전체의 절반을 넘습니다({n_bars}마디 중 {left}마디). {share}"
            + ("초안의 화음에 빠진 음이" if role == "chords" else "초안에 빠지거나 약하게 잡힌 음이")
            + " 있을 수 있으니 이어폰으로 원곡과 초안을 비교해 주세요.",
            f"   - 에이전트용: {_stereo_agent(role)}"]


def exact_bars(grid, jumps, bflags, stereo: dict | None = None) -> dict[str, list]:
    """Code -> the bar ranges it was raised for, for the codes that rest on single bars or on grid events. The other
    codes (drums, chords) are measured over a whole section and have no entry."""
    out = {c: [] for c in EVENT_CODE.values()}
    for e in grid.events:
        if e["type"] in EVENT_CODE and e.get("bar") is not None:
            out[EVENT_CODE[e["type"]]].append((e["bar"], max(e["bar"], e.get("bar_end", e["bar"]))))
    out["LEAD_OCTAVE_JUMP"] = [(n, n) for n in jumps]
    for code, key in (("BASS_REPEATS_SPLIT", "repeat_pair"), ("BASS_ONE_PITCH_RUN", "one_pitch"),
                      ("BASS_UNTRACKED", "untracked"), ("BASS_LOW_NOTES", "low")):
        out[code] = [(d["bar"], d["bar"]) for d in bflags if d[key]]
    for role, code in STEREO_CODE.items():
        out[code] = stereo_asked(stereo, role)
    return {c: _merged(v) for c, v in out.items()}


def _borne_out(code: str, s: dict, grid) -> bool:
    """Do the section's own numbers bear out what the question for `code` says? The drum codes count beats by the
    song's meter and any kind of hit; the question speaks of beats that are there and of snare and hat."""
    if code not in ("DRUMS_BLEED", "SNARE_DENSE", "HAT_DENSE"):
        return True
    hits = s["drums"]["kept_hits"]
    cells = sum(b.cells for b in grid.bars[s["bars"][0] - 1:s["bars"][1]])
    return {"DRUMS_BLEED": hits["snare"] + hits["hat"] > 0, "SNARE_DENSE": hits["snare"] * grid.meter.k > cells,
            "HAT_DENSE": hits["hat"] > cells}[code]


def asked_spans(ask: Ask, sections, grid, exact: dict) -> tuple[list[list[int]], list[str]]:
    """The bar ranges a question names, and the codes they come from. A section's code only decides whether the question is asked at all (some codes
    need a share or a number of such bars in one section). Once asked, it names every bar the sentence is true of,
    inside those sections or not: the exact bars of its codes where they are known, otherwise the sections with the code
    whose own numbers bear the question out."""
    if not any(c in s["codes"] for c in ask.codes for s in sections):
        return [], []
    by = {c: exact[c] if c in exact else [s["bars"] for s in sections if c in s["codes"] and _borne_out(c, s, grid)]
          for c in ask.codes}
    return _merged([x for v in by.values() for x in v]), [c for c, v in by.items() if v]


def bars_with_times(grid, numbers, duration: float | None = None) -> dict:
    """Bar numbers as a question has them: {bars: ranges, times: in the recording}."""
    bars = _merged([(n, n) for n in set(numbers)])
    return {"bars": bars, "times": _times(grid, bars, math.inf if duration is None else duration)}


def _times(grid, spans, end: float) -> list[list[float]]:
    return [[round(max(0.0, t0), 2), round(min(t1, end), 2)] for t0, t1 in (grid.bar_span(a, b) for a, b in spans)]


def unasked(sections, grid, exact: dict, duration: float | None = None) -> list[dict]:
    """The bass bars the summary counts and no question names, because no section has enough of them for its hint:
    [{code, bars, times}]. The summary says where they are."""
    return [{"code": c, "bars": exact[c], "times": _times(grid, exact[c], math.inf if duration is None else duration)}
            for q in ASKS if q.kind in ("bass_repeat", "bass_low") and not asked_spans(q, sections, grid, exact)[0]
            for c in q.codes if exact.get(c)]


def clock(sec: float, up: bool = False) -> str:
    """m:ss as an audio player shows it, rounded down, or up for the end of a range."""
    n = max(0, (math.ceil if up else math.floor)(round(sec, 2)))
    return f"{n // 60}:{n % 60:02d}"


def where_text(spans, times, most: int | None = MAX_SPANS) -> str:
    """Bar ranges as printed, each with its time in the recording: of a question at most MAX_SPANS, then how many
    ranges are not printed and how many bars all of them hold together (the JSON has every range). most=None: all."""
    one = [f"{a}마디" if a == b else f"{a}–{b}마디" for a, b in spans]
    s = ", ".join(f"{x}({clock(t0)}부터 {clock(t1, up=True)})" for x, (t0, t1) in list(zip(one, times))[:most])
    bars = sum(b - a + 1 for a, b in spans)
    return s + (f" 외 {len(spans) - most}곳(전체 {bars}마디)" if most is not None and len(spans) > most else "")


def alternative_text(e: dict) -> str:
    """One place of lead.alternatives as printed: bar, time, the written note and what was heard there instead."""
    at = f"{e['bar']}마디({clock(e['sec'])}) "
    if e["kinds"] == ["end"]:
        return at + f"{e['written']['name']}→더 짧은 {e['written']['name']}"
    names: list[str] = []                    # the tracker's pitches in the order sung, a repeated one once
    for h in e["heard"]:
        if h["source"] == "tracker" and names[-1:] != [h["name"]]:
            names.append(h["name"])
    more = "…" if len(names) > MAX_HEARD else ""
    return at + (e["written"]["name"] if e["written"] else "쉼표") + "→" + "·".join(names[:MAX_HEARD]) + more


def alternatives_question(entries) -> dict | None:
    """The question for lead.alternatives: the steps, rests and early ends first, then the places where only the pitch
    of a note is in doubt; both in time order. None without an entry."""
    if not entries:
        return None
    E = sorted(entries, key=lambda e: (e["kinds"] == ["reading"], e["sec"]))
    ends = [e["sec"] + (e["written"] or e["heard"][-1])["length_sec"] for e in E]
    # the example is an entry that lead.replace can carry out: one note, one other pitch
    ex = next((f'(예: {{"lead": {{"replace": [{{"pos": "{e["pos"]}", "pitch": {p[0]}}}]}}}})' for e in E
               for p in [[h["pitch"] for h in e["heard"] if h["source"] == "tracker"]]
               if e["kinds"] == ["reading"] and len(set(p)) == 1), "")
    where = ", ".join(alternative_text(e) for e in E[:MAX_PLACES])
    return {"kind": ALTERNATIVES.kind, "bars": [[e["bar"], e["bar"]] for e in E],
            "times": [[max(0.0, e["sec"]), round(max(0.0, t), 2)] for e, t in zip(E, ends)], "codes": [],
            "text": ALTERNATIVES.text, "agent": ALTERNATIVES.agent.format(example=ex),
            "where": where + (f" 외 {len(E) - MAX_PLACES}곳" if len(E) > MAX_PLACES else "")}


def questions(sections, evidence: dict | None = None, *, grid, exact: dict | None = None, duration: float | None = None,
              alternatives=None, octave_apart: bool = False, stereo: dict | None = None):
    """The standing questions first, then one question per entry of ASKS with all the bar ranges that call for it and their
    times on `grid` (`exact`: see exact_bars; `duration`: the recording's length, where the last bar may end later), then
    the one about `alternatives` (lead.alternatives), whose `where` is the line of places as printed. `octave_apart`: some
    kept bass repeat is written with its two notes octaves apart. `stereo`: role -> stereo_role, for the share it names.
    The per-section LEAD_TWO_VOICES flag is not asked (it does not find harmony bars reliably); the standing question is."""
    out = [dict(q) for q in STANDING]
    if evidence and evidence.get("uncertain"):
        out.append({"kind": GRID_EVIDENCE.kind, "bars": None, "times": None, "codes": ["GRID_LOW_EVIDENCE"],
                    "text": GRID_EVIDENCE.text.format(bpm=grid.tempo_bpm, meter=grid.meter.ts),
                    "agent": GRID_EVIDENCE.agent.format(why="; ".join(evidence["reasons"]))})
    end = math.inf if duration is None else duration
    gloss = SNARE_GLOSS
    share = {STEREO_CODE[r]: stereo_share(x, r) for r, x in (stereo or {}).items()}
    for q in ASKS:
        spans, codes = asked_spans(q, sections, grid, exact or {})
        if not spans:
            continue
        out.append({"kind": q.kind, "bars": spans, "times": _times(grid, spans, end), "codes": codes,
                    "text": q.text.format(gloss=gloss, octave=OCTAVE_APART if octave_apart else "", beat=BEAT_KO[grid.meter.qfac], per_beat=grid.meter.k,
                                           share=share.get(q.codes[0], "")),
                    "agent": q.agent})
        if "{gloss}" in q.text:
            gloss = ""
    q = alternatives_question(alternatives)
    return out + [q] if q else out


def question_lines(i: int, q: dict) -> list[str]:
    """Question number `i` in the md: the sentence, then where to listen, then the agent's line."""
    head = f"{i}. "
    under = " " * len(head) + "- "              # as deep as the sentence starts, or Markdown ends the item there
    where = q.get("where") or (where_text(q["bars"], q["times"]) if q["bars"] else None)
    return ([head + q["text"]] + ([f"{under}구간: {where}"] if where else [])
            + ([f"{under}에이전트용: {q['agent']}"] if q["agent"] else []))


# Grid codes in the order they matter, as measured on songs with known barlines: barline errors lie in red
# sections (re-phased / odd bars) and where the grid changes tempo (sustained tempo segments, refolds); at the
# downbeat alarms (mismatch, excursion, an odd detected bar) the barlines are usually right; a beat residual or
# missing evidence is the weakest sign.
GRID_TIER = {"GRID_REPHASED": 0, "GRID_ODD_BAR": 0,
             "GRID_TEMPO_SEGMENT": 1, "GRID_FOLDED": 1, "GRID_MANIFEST": 1,
             "GRID_DOWNBEAT_MISMATCH": 2, "GRID_DOWNBEAT_EXCURSION": 2, "GRID_ODD_DETECTED_BAR": 2,
             "GRID_BEAT_RESIDUAL": 3, "GRID_NO_EVIDENCE": 3, "GRID_LOW_EVIDENCE": 3}


def barline_confidence(grid, a: int, b: int) -> dict:
    """Truth-free barline evidence of bars a..b: the share of bars whose barline has a Beat This downbeat within
    70 ms (bars without a nearby downbeat do not count), and the mean beat residual."""
    per = [x for x in (grid.evidence.get("downbeat_on_barline") or [])[a - 1:b] if x is not None]
    res = [x for x in (grid.evidence.get("beat_residual_ms") or [])[a - 1:b] if x is not None]
    return {"downbeat_share": round(float(np.mean(per)), 3) if per else None, "bars_with_downbeat": len(per),
            "beat_residual_ms": round(float(np.mean(res)), 1) if res else None}


def excerpt_rank(s) -> tuple:
    """Sort key, smallest first: grid light (red, yellow, green), then the strongest grid code's tier (grid events
    before weak evidence), then barline confidence (lower first), then, only as tie-breakers, the number of grid codes
    and of unverified hints that come with a question."""
    light = s["lights"]["grid"]
    tiers = [GRID_TIER.get(c, 3) for c in s["codes"] if c.startswith("GRID_")]
    conf = (s.get("grid_evidence") or {}).get("downbeat_share")
    return (-LIGHT[light], min(tiers) if tiers else 9, 0.0 if conf is None else conf,
            -len(tiers), -sum(1 for c in s["codes"] if c in ASKED and not c.startswith("GRID_")), s["bars"][0])


def pick_excerpts(sections, k: int = 4):
    """The k sections to listen to first (see excerpt_rank). A green section without any hint is never picked."""
    cand = [s for s in sections if s["lights"]["grid"] != "green" or any(c in ASKED for c in s["codes"])]
    return sorted(cand, key=excerpt_rank)[:k]


EXCERPT_SEC = 14.0          # the longest excerpt, its margins included
EXCERPT_MARGIN = 0.3        # seconds before its first bar and after its last


def _fits(grid, a: int, b: int) -> bool:
    t0, t1 = grid.bar_span(a, b)
    return t1 - t0 + 2 * EXCERPT_MARGIN <= EXCERPT_SEC


def _widen(grid, a: int, b: int, size: int, lo: int, hi: int) -> tuple[int, int]:
    """Bars a..b with bars around them, one before and one after in turn, up to `size` bars inside lo..hi and as long as
    they fit in an excerpt."""
    before = True
    while b - a + 1 < size:
        ways = [(x, y) for x, y in ((a - 1, b), (a, b + 1)) if lo <= x and y <= hi and _fits(grid, x, y)]
        if not ways:
            break
        x, y = ways[0 if before else -1]
        before = x == a                                  # the other side next
        a, b = x, y
    return a, b


def plan_excerpts(asked, sections, grid, exact: dict, k: int) -> list[dict]:
    """At most k excerpts of whole bars, each at most EXCERPT_SEC long: {bars, questions, questions_in_part, codes}.

    First the first bar range of every question that names bars (`asked`: the questions as printed, numbered from 1).
    One excerpt can hold several; the choice leaves the fewest questions without one (with k too small, the earlier
    questions win), then takes the fewest excerpts. `questions` are those whose first range is all in the excerpt,
    `questions_in_part` those whose first range is longer than an excerpt: it holds the beginning. The rest of k goes to
    the sections of pick_excerpts that are not in an excerpt yet."""
    first = {}                                           # question -> first bar, last bar that fits, is that all of it?
    for i, q in enumerate(asked, 1):
        if q["bars"]:
            a, end = q["bars"][0]
            end = b = max(end, grid.bars[grid.bar_at(q["times"][0][1] - EXCERPT_MARGIN)].n)    # a note may ring on
            while b > a and not _fits(grid, a, b):
                b -= 1
            first[i] = (a, b, b == end)
    # an excerpt that holds a range may as well begin with the earliest range it holds
    holds = {s: {i for i, (a, b, _) in first.items() if a >= s and (b == s or _fits(grid, s, b))}
             for s in sorted({a for a, _, _ in first.values()})}
    best, rank = (), (0, [])
    for n in range(1, min(k, len(holds)) + 1):
        for starts in combinations(holds, n):
            got = set().union(*(holds[s] for s in starts))
            r = (len(got), [i in got for i in first])
            if r > rank:
                best, rank = starts, r
    size = max((s["bars"][1] - s["bars"][0] + 1 for s in sections), default=1)
    spans = [_widen(grid, s, max(first[i][1] for i in holds[s]), size, 1, len(grid.bars)) for s in best]
    spans.sort(key=lambda x: min(i for i, (a, b, _) in first.items() if x[0] <= a and b <= x[1]))
    for s in pick_excerpts(sections, len(sections)):
        if len(spans) >= k:
            break
        lo, hi = s["bars"]
        at = [max(a, lo) for c in s["codes"] if c in GRID_TIER for a, b in exact.get(c, ()) if a <= hi and b >= lo]
        a, b = _widen(grid, min(at, default=lo), min(at, default=lo), hi - lo + 1, lo, hi)
        if 2 * sum(any(x <= n <= y for x, y in spans) for n in range(a, b + 1)) <= b - a + 1:
            spans.append((a, b))
    out = []
    for a, b in spans:
        here = {i: whole for i, (x, y, whole) in first.items() if a <= x and y <= b}
        codes = [c for s in sections if s["bars"][0] <= b and s["bars"][1] >= a for c in s["codes"]
                 if c not in exact] + [c for q in [*sections, *asked] for c in q["codes"]
                                       if any(x <= b and y >= a for x, y in exact.get(c, ()))]
        out.append({"bars": [a, b], "questions": [i for i, w in here.items() if w],
                    "questions_in_part": [i for i, w in here.items() if not w], "codes": list(dict.fromkeys(codes))})
    return out


def excerpt_lines(excerpts, asked) -> list[str]:
    """The excerpts in the md, each with the questions it is for, then the questions that name bars and have none."""
    out = []
    if any(e["questions"] or e["questions_in_part"] for e in excerpts):
        out.append("질문 번호가 붙은 발췌에는 그 질문의 맨 앞 구간이 담겨 있습니다. 나머지 구간은 질문에 적힌 시각으로 원곡에서 "
                   "들어 주세요.")
        out.append("")
    for e in excerpts:
        nos = sorted([(i, "") for i in e["questions"]] + [(i, "(앞부분만)") for i in e["questions_in_part"]])
        what = (["질문 " + ", ".join(f"{i}{x}" for i, x in nos)] if nos else []) + ([" ".join(e["codes"])] if e["codes"] else [])
        out.append(f"- `{e['file']}`: 마디 {e['bars'][0]}-{e['bars'][1]} ({e['start_sec']:.1f}-{e['end_sec']:.1f}초)"
                   + (" — " + "; ".join(what) if what else ""))
    have = {i for e in excerpts for i in e["questions"] + e["questions_in_part"]}
    none = [str(i) for i, q in enumerate(asked, 1) if q["bars"] and i not in have]
    if none:
        out.append(f"- 발췌가 없는 질문: {', '.join(none)}. 질문에 적힌 시각으로 원곡에서 들어 주세요.")
        out.append("   - 에이전트용: 발췌를 더 자르려면 --excerpts 값(기본 4, 최대 12)을 늘려 다시 돌립니다.")
    return out


def drum_line(d: dict) -> str:
    """The drums line of the md: the notes of the drums track of roles.mid by class, as the lead and bass lines count
    written notes. After it, the classes heard a different number of times (a detector relabelled or added some, the
    filter or the tick merge left some out), as heard -> written, and how many sounds mabi-ear left out before that."""
    heard, written = d["counts"], d["written"]
    s = f"- drums: {sum(written.values())}음"
    if written:
        s += " (" + ", ".join(f"{k} {v}" for k, v in written.items()) + ")"
    diff = [f"{k} {heard.get(k, 0)}→{written.get(k, 0)}" for k in dict.fromkeys([*heard, *written])
            if heard.get(k, 0) != written.get(k, 0)]
    if diff:
        s += "; 들은 수→쓴 수: " + ", ".join(diff)
        if heard.get("ghost") and not d.get("ghosts_written", True):
            s += " (ghost는 MIDI에 쓰지 않음, --drums-ghosts)"
    left = sum((d.get("ear_dropped") or {}).values())
    if left:
        s += f"; 분석에서 뺀 소리 {left} (번짐, 겹침 등)"
    if d["check"]:
        s += f"; 확인 필요 클래스: {', '.join(d['check'])}"
    return s


def failed_segments(grid, errors) -> list[dict]:
    """The tempo segments the chord stage failed on ({start, end, error} from the worker), with their bars."""
    return [{"bars": [grid.bars[grid.bar_at(e["start"] + 1e-3)].n, grid.bars[grid.bar_at(e["end"] - 1e-3)].n],
             "start_sec": round(e["start"], 2), "end_sec": round(e["end"], 2), "error": e["error"]}
            for e in errors or []]


def chord_line(c: dict, skipped) -> str:
    """The chord_hint line of the md; it names the segments without chords because the analysis failed there."""
    if any(s["stage"] == "chords" for s in skipped or []):
        return "- chord_hint: 없음 (화음 분석이 실패해 건너뜀)"
    s = f"- chord_hint: {c['beats']}박, 평균 신뢰도 {c['mean_conf']}"
    bad = c.get("errors") or []
    if bad:
        s += "; 화음 분석이 실패해 비어 있는 곳: " + ", ".join(
            f"{e['bars'][0]}-{e['bars'][1]}마디({e['start_sec']:.1f}-{e['end_sec']:.1f}초, {e['error'].split(':', 1)[0]})"
            for e in bad[:8]) + (f" 외 {len(bad) - 8}곳" if len(bad) > 8 else "")
    return s


def mean_lines(db: float | None) -> list[str]:
    """One line when the channels cancel strongly over the whole recording (audio.CANCEL_DB) and the run went on. It says
    what audio.cancel_note says of a run that stopped."""
    if db is None:
        return []
    left = 100 * 10 ** (db / 20)
    return ["- 좌우 상쇄: 이 녹음은 왼쪽과 오른쪽 소리가 서로 지워져서, 둘을 합치면 "
            + (f"크기가 원래의 {left:.0f}% 정도로 줄어듭니다" if left >= 1 else "거의 아무 소리도 남지 않습니다")
            + ". 이 도구는 좌우를 합쳐서 분석하므로 초안 전체에 빠지거나 약하게 잡힌 음이 있을 수 있습니다. 오디오 편집 프로그램에서 "
              "왼쪽이나 오른쪽 한쪽 소리만 모노 파일로 저장하거나, 한쪽 채널의 위상을 반전(Invert)해 저장한 뒤 그 파일로 다시 "
              "실행해 주세요."]


def render_md(R: dict) -> str:
    g = R["grid"]
    L = []
    gloss = SNARE_GLOSS

    def snare(text: str) -> str:
        """The gloss at the first mention in the md: the filter's suggestion comes before the question that carries it."""
        nonlocal gloss
        if "스네어" in text:
            text = text.replace("스네어" + SNARE_GLOSS, "스네어").replace("스네어", "스네어" + gloss, 1)
            gloss = ""
        return text
    L.append("# punchstrip-draft 보고서")
    L.append("")
    L.append(f"**판정: {R['headline']['label']}** — " + "; ".join(R["headline"].get("reasons_ko") or R["headline"]["reasons"]))
    L.append("")
    L.append(f"- 입력: `{R['input']['name']}` ({R['input']['duration_sec']:.1f}초)")
    L += mean_lines(R["input"].get("mean_loss_db"))
    L.append(f"- 템포 {g['tempo_bpm']} (측정 {enough_digits(g['quarter_bpm'], g['tempo_bpm'], 2)}), "
             f"박자 {g['meter']}, 1마디 시작 {g['bar1_sec']:+.3f}초, "
             f"{g['n_bars']}마디, 격자 칸 = {'16분음표' if g['cell_ticks'] == 120 else '8분음표'}")
    roles = R["roles"]
    lead = roles["lead"]
    alt = roles.get("lead_alt") or {}
    L.append(f"- lead: {lead['notes']}음 ({lead['source']})"
             + (f"; lead_alt_experimental {alt['notes']}음 (실험 --salience, 측정에서 쓸 만하지 않았음)"
                if alt.get("written") else ""))
    L += stereo_lines(lead.get("stereo"), "lead", g["n_bars"])
    b = roles["bass"]
    apart = b.get("repeats_octave_apart")
    L.append(f"- bass: {b['notes']}음 (같은 음 되풀이 살림 {b['repeats_kept']}"
             + (f", 그중 옥타브가 다른 {apart} 포함" if apart else "") + f", 합침 {b['merged_same_pitch']}), "
             f"낮은 음(B1 이하) {b['low_notes']}, 소리는 나는데 음높이를 대부분 읽지 못한 마디 {b['untracked_bars']}")
    x = b.get("below_game") or {}
    if x.get("notes"):
        L.append(f"   - 마비노기의 베이스는 레(D1)보다 낮은 소리를 내지 못합니다. 초안에는 그보다 낮은 음이 {x['notes']}개 "
                 "들어 있으니, 편곡할 때 레(D1)나 그 위로 올라올 때까지 한 옥타브씩 올려 주세요: "
                 + where_text(x["bars"], x["times"], most=None))        # each of them needs a change: none is left out
    if b.get("not_asked"):
        L.append("   - 아래에서 따로 묻지 않은 곳: " + "; ".join(
            f"{UNASKED_KO[x['code']]} {where_text(x['bars'], x['times'])}" for x in b["not_asked"]))
    L += stereo_lines(b.get("stereo"), "bass", g["n_bars"])
    d = roles["drums"]
    L.append(drum_line(d))
    for suggestion in d.get("filter", {}).get("suggestions_ko", []):
        L.append(f"- {snare(suggestion)}")
    L.append(chord_line(roles["chords"], R.get("skipped")))
    L += stereo_lines(roles["chords"].get("stereo"), "chords", g["n_bars"])
    blind = [ROLE_TRACK[r] for r in STEREO_CODE for x in [roles[r].get("stereo") or {}]
             if (x.get("ask") or {}).get("measured") is False and not x.get("role_left_out")]
    if blind:
        L.append(f"- 좌우 소리가 서로 지워지는 곳이 있는지 확인하지 못했습니다({', '.join(blind)}). 그런 곳이 없다는 뜻은 아닙니다.")
    tr = R.get("try") or {}
    if tr.get("on"):
        # the default detectors are named once here, with the option that switches one off
        dflt = [x for x in tr["on"] if x in (tr.get("default_on") or [])]
        head = "- 켠 검출기" + (" (처음부터 켜짐, 끄려면 --no-try 이름)" if dflt else "") + ": "
        L.append(head + ("; ".join(tr.get("lines_ko") or []) or "바뀐 것 없음"))
        for x in tr.get("agent_ko") or []:
            L.append(f"   - 에이전트용: {x}")
    for x in tr.get("suggestions_ko") or []:
        L.append(f"- 제안: {x}")
    if R.get("manifest", {}).get("applied"):
        x = R["manifest"]
        L.append("- 매니페스트 적용: " + ("; ".join(x["log"]) or "없음"))
        L += [f"   - 효과가 없는 항목: {e['ko']}" for e in x.get("no_effect") or []]
        if x.get("tempo"):
            t = x["tempo"]
            L.append(f"   - 템포: 매니페스트에 적은 값 {t['given_bpm']:g} BPM, 녹음에서 잰 값 "
                     f"{enough_digits(t['measured_bpm'], t['midi_bpm'])} BPM, MIDI에 쓴 값 {t['midi_bpm']} BPM")
        if x.get("base_grid"):
            L.append("   - 이 녹음에는 자동 격자가 없습니다. 매니페스트 grid.tempo_fold와 grid.meter_holds의 마디 번호는 "
                     f"{x['base_grid']['name_ko']}({x['base_grid']['bars']}마디)를 기준으로 셉니다. grid.bar1_shift_beats에는 "
                     "마디선을 옮길 박 수를 적습니다.")
    L.append("")
    L.append("## 격자 사건")
    if not g["events"]:
        L.append("없음")
    for e in g["events"]:
        bars = f"{e.get('bar')}" + (f"-{e['bar_end']}" if e.get("bar_end") and e.get("bar_end") != e.get("bar") else "")
        L.append(f"- `{e['type']}` 마디 {bars}: {event_ko(e)}")
    L.append("")
    L.append("## 구간별 격자 신호등과 확인 안 된 힌트")
    L.append("")
    L.append("신호등은 격자(마디선·박)에만 있습니다. 정답이 있는 다섯 곡에서 초록 구간의 마디선은 모두 맞았습니다. "
             "lead·bass·drums·chords 칸은 확인 안 된 힌트입니다. 이 신호들은 우리 시험에서 구간의 정확도를 예측하지 못했으므로, "
             "힌트가 없는 구간도 맞는다는 뜻이 아닙니다.")
    L.append("")
    L.append("| 마디 | 초 | 격자 | 격자 이유 | lead 힌트 | bass 힌트 | drums 힌트 | chords 힌트 |")
    L.append("|---|---|---|---|---|---|---|---|")
    sym = {"green": "🟢", "yellow": "🟡", "red": "🔴"}

    def hint(s, r):
        codes = " ".join(s.get("hints", {}).get(r) or [])
        if not s.get("sounding", {}).get(r, True):
            return f"· {codes}".strip()
        return codes or "–"
    for s in R["sections"]:
        gcodes = [c for c in s["codes"] if c.startswith("GRID_")]
        L.append(f"| {s['bars'][0]}-{s['bars'][1]} | {max(0.0, s['start_sec']):.0f}-{s['end_sec']:.0f} | {sym[s['lights']['grid']]} | "
                 f"{' '.join(gcodes)} | {hint(s, 'lead')} | {hint(s, 'bass')} | {hint(s, 'drums')} | {hint(s, 'chords')} |")
    L.append("")
    L.append("(· = roles.mid에 그 역할의 소리가 없는 구간, – = 힌트 없음)")
    L.append("")
    L.append("## 들어 볼 사람에게 묻기")
    L.append("‘구간’ 줄의 괄호 안은 원곡 녹음의 분:초입니다. ‘에이전트용’ 줄은 답을 옮겨 적는 방법이니 읽지 않아도 됩니다.")
    L.append("")
    for i, q in enumerate(R["questions"], 1):
        L += question_lines(i, {**q, "text": snare(q["text"])})
    if not R["questions"]:
        L.append("물을 것 없음")
    L.append("")
    L.append("## 먼저 들을 구간 (원곡 발췌)")
    L += excerpt_lines(R["excerpts"], R["questions"])
    L.append("")
    L.append("## 이 초안이 하지 못하는 것")
    for x in R["limits"]:
        L.append(f"- {snare(x)}")
    L.append("")
    L.append("## 단계별 시간")
    L.append("| 단계 | 상태 | 초 | 장치 |")
    L.append("|---|---|---|---|")
    for t in R["timing"]:
        L.append(f"| {t['stage']} | {t['status']} | {t.get('seconds')} | {t.get('device', '')} |")
    L.append("")
    L.append("## 다음 단계 (punchstrip)")
    L.append("`roles.mid`를 브리지 `reference_load`로 불러온 뒤 `reference_regrid` 없이(이미 마디에 맞음) `reference_cleanup` → "
             "편곡 → `lead_check`·`vocal_agreement`로 원곡과 대조합니다. 고칠 곳은 매니페스트로 적어 다시 돌리면 바뀐 단계만 다시 계산합니다.")
    return "\n".join(L) + "\n"


LIMITS = [
    "반주를 음 그대로 옮기지 않습니다. chord_hint는 박마다 근음과 화음 종류의 힌트입니다(측정 근음 정확도 55–79 %).",
    "곡 중간의 박자 바뀜(5/8, 3/4 마디 등)은 박이 통째로 밀리는 경우만 자동으로 따라갑니다. 나머지는 격자 사건으로 알리고, 매니페스트 meter_changes로 고칩니다.",
    "두 사람이 서로 다른 음으로 부르는 화음 구간을 찾지 못합니다(한 듀엣 곡에서 재현율 0). 그런 곳에서 lead는 두 목소리 사이를 오가고 "
    "훨씬 덜 정확합니다(첫째 목소리 재현율: 혼자 부르는 곳 0.95, 화음 구간 0.56). 맨 앞의 고정 질문에 답해 매니페스트로 알려 주세요. "
    "다른 목소리 후보(lead_alt_experimental)는 실험 옵션 --salience를 켰을 때만 쓰고, 측정에서 쓸 만하지 않았습니다.",
    "템포는 하나로 씁니다. 녹음의 템포가 움직이면 마디는 녹음을 따르고 MIDI 템포는 주 템포 하나입니다.",
    "드럼 클래스(스네어·하이햇)는 번짐에 약합니다(측정 F 0.4–0.75). 타격 위치는 대체로 맞고, 클래스는 들어서 확인합니다.",
    "신호등은 격자에만 있습니다. lead·bass·drums·chords의 구간별 정확도를 미리 알려 주는 신호는 시험에서 찾지 못했습니다(정답이 있는 곡 4–5곡, 한 곡씩 빼고 맞춰 보는 시험). 그 역할들의 표시는 확인 안 된 힌트입니다.",
]
