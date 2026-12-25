"""onset_compare: 정렬이 허용 오차보다 작게 밀려도 마디 첫 박을 잃지 않는다."""
from __future__ import annotations

import itertools
import json
from pathlib import Path

import numpy as np
import pytest
import synth

from mabiear import onset, server

CH = [["C4", "E4", "G4"], ["A3", "C4", "E4"], ["F3", "A3", "C4"], ["G4", "B3", "D4"]]
BEAT, N = 0.5, 6


def _doc(res):
    return json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))


def _files(tmp_path, render, orig, bars=N, start=0.0):
    d = tmp_path / "in"
    r = synth.write_wav(d / "r.wav", render)
    o = synth.write_wav(d / "o.wav", orig)
    return str(r), str(synth.write_json(d / "r.json", synth.meta_for(120, bars, start=start, wav=str(r)))), str(o)


def _run(tool, tmp_path, three, offset, **kw):
    out = dict(out_dir=str(tmp_path / "out"), name="x", overwrite=True)
    al = server.tool_align(*three, offset_sec=offset, tempo_ratio=1.0, **out)
    return tool(*three, al["out_path"], **out, **kw)


@pytest.mark.parametrize("ms", [-49, -40, -30, -20, 20, 30, 40, 49])
def test_downbeats_survive_a_shift_inside_the_tolerance(tmp_path, ms):
    """같은 음악, 정렬만 ms 만큼 어긋남(허용 50ms). 원곡 앞 여백을 6ms 씩 바꾸면 23ms 틀에서 읽은 시각이 제각각 달라진다.
    렌더가 0초에서 바로 시작해도 1마디 첫 박을 잃지 않는다."""
    song = synth.song([CH[i % 4] for i in range(N)], 120, tail=1.0)
    for start, lead in ((0.0, 1.0), (0.7, 1.006), (0.0, 1.012), (0.7, 1.018)):
        y = np.concatenate([synth.silence(start), song])
        three = _files(tmp_path, y, np.concatenate([synth.silence(lead), y]), start=start)
        on = _doc(_run(server.tool_onset_compare, tmp_path, three, lead + ms / 1000))
        assert [(m["render_onsets"], m["orig_onsets"], m["matched"]) for m in on["measures"]] == [(4, 4, 4)] * N, (lead, on["measures"])
        assert on["mean_f"] == 1.0 and on["mismatched_beats"] == []


@pytest.mark.parametrize("ms", [-30, 30])
def test_the_ends_of_the_chosen_range_are_bar_lines_too(tmp_path, ms):
    """고른 범위의 첫 박은 범위 밖으로 밀려나도 짝이 있고, 범위 바로 뒤 마디의 첫 박은 마지막 마디의 남는 온셋이 아니다."""
    y = synth.song([CH[i % 4] for i in range(N)], 120, tail=1.0)
    three = _files(tmp_path, y, np.concatenate([synth.silence(1.0), y]))
    on = _doc(_run(server.tool_onset_compare, tmp_path, three, 1.0 + ms / 1000, from_measure=3, to_measure=4))
    assert [(m["measure"], m["render_onsets"], m["orig_onsets"], m["f"]) for m in on["measures"]] == [(3, 4, 4, 1.0), (4, 4, 4, 1.0)]


def test_a_downbeat_outside_the_tolerance_is_still_a_fault_of_its_own_bar(tmp_path):
    """4마디 첫 박이 80ms 늦은 렌더: 그 마디 1박에 양쪽 온셋이 하나씩 남고 다른 마디는 그대로다."""
    beat = [synth.chord_beats(CH[i % 4], 1, BEAT) for i in range(N) for _ in range(4)]
    late, k = [*beat], 3 * 4
    late[k - 1] = synth.chord_beats(CH[2], 1, BEAT + 0.08)  # 앞 박이 그만큼 더 울린다(끊기는 소리도 온셋으로 잡힌다)
    late[k] = beat[k][:-int(0.08 * synth.SR)]
    three = _files(tmp_path, np.concatenate([*late, synth.silence(1.0)]),
                   np.concatenate([synth.silence(1.0), *beat, synth.silence(1.0)]))
    on = _doc(_run(server.tool_onset_compare, tmp_path, three, 1.0))
    assert [m["f"] for m in on["measures"]] == [1.0, 1.0, 1.0, 0.75, 1.0, 1.0]
    (b,) = on["mismatched_beats"]
    assert (b["measure"], b["beat"], len(b["render_only_sec"]), len(b["orig_only_render_sec"])) == (4, 1, 1, 1)


@pytest.mark.parametrize("tol", [0, 0.0, 1e-12])
def test_match_without_tolerance_pairs_equal_times(tol):
    """허용 오차 0(또는 0 이나 다름없는 값)은 시각이 같은 온셋끼리만 짝짓는다. 겹친 온셋도 하나씩만 쓴다."""
    def match(a, b):
        return onset.match(np.array(a), np.array(b), tol)
    assert match([0.0, 0.5], [0.0, 0.5]) == [(0, 0), (1, 1)]
    assert match([0.0, 0.25, 0.5, 1.0], [0.25, 0.5000001, 1.0]) == [(1, 0), (3, 2)]
    assert [len(match(*x)) for x in (([0.5, 0.5], [0.5]), ([0.5], [0.5, 0.5]), ([0.5, 0.5], [0.5, 0.5]))] == [1, 1, 2]
    assert match([0.0], [0.1]) == [] == match([], [0.0])


def test_match_finds_the_most_pairs_then_the_closest():
    """가까운 쌍부터 고르면 빠른 음의 첫 음과 끝 음을 잃는다. 모든 짝짓기를 다 해 본 답과 같다."""
    assert onset.match(np.array([0.0, 0.06]), np.array([0.04, 0.10]), 0.05) == [(0, 0), (1, 1)]
    assert onset.match(np.array([0.0, 0.04]), np.array([0.045]), 0.05) == [(1, 0)]
    assert onset.match(np.array([]), np.array([1.0]), 0.05) == [] == onset.match(np.array([1.0]), np.array([]), 0.05)
    rng = np.random.default_rng(5)

    def value(a, b, pairs):
        return len(pairs), -round(sum(abs(a[i] - b[j]) for i, j in pairs), 9)

    for _ in range(150):
        a, b = (np.sort(rng.uniform(0, 0.25, rng.integers(1, 5))) for _ in range(2))
        got = onset.match(a, b, 0.05)
        assert all(abs(a[i] - b[j]) <= 0.05 for i, j in got)
        assert len({i for i, _ in got}) == len({j for _, j in got}) == len(got)
        small, big = (a, b) if len(a) <= len(b) else (b, a)
        best = max(value(small, big, [(i, j) for i, j in enumerate(p) if j is not None and abs(small[i] - big[j]) <= 0.05])
                   for p in itertools.permutations([*range(len(big)), *[None] * len(small)], len(small)))
        assert value(a, b, got) == best, (a, b, got)
