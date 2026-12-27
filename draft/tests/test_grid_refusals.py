"""A manifest whose grid part cannot be built on a recording that has a sound grid of its own: the message names the
entry, says what goes wrong and what to write, never blames the recording and ends with exit code 3."""
import json
import re

import pytest

from punchstrip_draft import cli
from punchstrip_draft import manifest as MF
from punchstrip_draft.grid import build_grid


def _song(bpm=100, first=0.5, pickup=0, sec=45):
    ibi = 60 / bpm
    beats = [first + i * ibi for i in range(int(sec / ibi))]
    down, dur = beats[pickup::4], beats[-1] + 1.0
    return build_grid(beats, down, beats, dur), beats, down, beats, dur


def _build(song, grid):
    return MF.corrected_grid(MF.validate({"grid": grid}), *song)


def _refused(song, grid, capsys):
    """The message on the command line."""
    assert cli._guard(lambda: _build(song, grid), False) == 3
    text = capsys.readouterr().err
    assert text.startswith("매니페스트 오류") and "100000" not in text and "박을 제대로" not in text and "음악인지" not in text
    return text


# bars, factor, the range the message proposes (None: to leave the entry out)
@pytest.mark.parametrize("kw,bars,factor,use", [
    ({}, [1, 1], 0.5, None),                                    # bar 1 is only silence; [1, 2] can be built and joins no bars
    ({"bpm": 140, "first": 1.9}, [1, 1], 2, None),               # one bar more fails as well
    ({"bpm": 140, "first": 1.9}, [2, 2], 2, [2, 3]),
    ({"bpm": 100}, [1, 2], 2, [2, 2]),
    ({"bpm": 100, "first": 1.9, "pickup": 1}, [1, 8], 2, [2, 8]),
    ({"bpm": 180, "first": 0.5}, [5, 5], 0.333, None),            # three slow beats a bar: 270 quarters a minute
])
def test_a_tempo_fold_that_cannot_be_built_names_its_entry_and_a_range_that_can(kw, bars, factor, use, capsys):
    song = _song(**kw)
    assert len(song[0].bars) > 10                               # the recording itself is fine
    text = _refused(song, {"tempo_fold": [{"bars": bars, "factor": factor}]}, capsys)
    assert f"grid.tempo_fold[0](마디 {bars[0]}-{bars[1]}, factor {factor:g})" in text
    said = re.findall(r'"bars": (\[\d+, \d+\])처럼', text)
    assert said == ([json.dumps(use)] if use else [])
    if use:
        _build(song, {"tempo_fold": [{"bars": use, "factor": factor}]})
    else:
        assert "이 항목을 빼 주세요" in text
        for near in [[bars[0], bars[1] + 1]] + ([[bars[0] + 1, bars[1]]] if bars[1] > bars[0] else []):
            try:
                assert _build(song, {"tempo_fold": [{"bars": near, "factor": factor}]}).idle == [0]        # changes no bar
            except MF.ManifestError:
                pass


def test_the_entry_at_fault_is_found_among_several(capsys):
    text = _refused(_song(), {"tempo_fold": [{"bars": [5, 6], "factor": 1}, {"bars": [1, 1], "factor": 0.5}]}, capsys)
    assert "grid.tempo_fold[1](마디 1-1" in text and "tempo_fold[0]" not in text


@pytest.mark.parametrize("meter,word", [("32/4", "마디 길이"), ("1/16", "분모")])
@pytest.mark.parametrize("more", [{}, {"tempo_fold": [{"bars": [5, 6], "factor": 1}]}])
def test_a_meter_that_cannot_be_built_is_named(meter, word, more, capsys):
    text = _refused(_song(sec=30), {"meter": meter, **more}, capsys)
    assert "grid.meter: " in text and meter in text and word in text and "tempo_fold" not in text


def _follow(folds, text):
    """The list of entries after doing what each line of the message says."""
    out = dict(enumerate(folds))
    for line in re.findall(r"^- (.+)$", text, re.M):
        i = int(re.search(r"grid\.tempo_fold\[(\d+)\]\(", line)[1])
        use = re.search(r'"bars": (\[\d+, \d+\])처럼', line)
        if use:
            out[i] = dict(out[i], bars=json.loads(use[1]))
        else:
            assert "이 항목을 빼 주세요" in line
            del out[i]
    return [out[i] for i in sorted(out)]


# song, (first bar, last bar, factor) of each entry, the entries the message names
@pytest.mark.parametrize("kw,folds,named", [
    ({}, [(1, 1, 0.5), (2, 3, 1)], [0]),                          # one more bar would run into the next entry
    ({}, [(1, 1, 0.5), (4, 5, 1)], [0]),                          # here there is room for it
    ({"bpm": 140, "first": 1.9}, [(1, 1, 1), (2, 3, 0.333), (5, 6, 0.333), (8, 8, 0.333)], None),
    ({"bpm": 75, "first": 0.2}, [(1, 1, 1), (2, 2, 0.5), (3, 5, 1), (7, 8, 3)], None),
    ({}, [(1, 1, 0.5), (2, 2, 2), (5, 5, 0.333)], [0, 2]),        # two at fault: both are named at once
    ({"first": 1.9, "pickup": 1, "sec": 30}, [(2, 3, 3), (4, 6, 3), (7, 9, 0.333)], None),     # the first two only clash
])
def test_doing_what_the_message_says_gives_a_manifest_that_works(kw, folds, named, capsys):
    song, folds = _song(**kw), [{"bars": [a, b], "factor": f} for a, b, f in folds]
    text = _refused(song, {"tempo_fold": folds}, capsys)
    if named is not None:
        assert [int(i) for i in re.findall(r"tempo_fold\[(\d+)\]\(", text)] == named
    to = _follow(folds, text)
    assert to != folds
    _build(song, {"tempo_fold": to} if to else {})


def test_a_range_with_room_is_still_proposed(capsys):
    folds = [{"bars": [2, 2], "factor": 2}, {"bars": [5, 6], "factor": 2}]
    assert '"bars": [2, 3]처럼' in _refused(_song(bpm=140, first=1.9), {"tempo_fold": folds}, capsys)


def test_leaving_a_value_out_is_only_advised_when_the_rest_works(capsys):
    fold = {"tempo_fold": [{"bars": [1, 1], "factor": 0.5}]}
    assert "이 값을 고쳐 주세요" in _refused(_song(), {"meter": "32/4", **fold}, capsys)
    assert "이 값을 고치거나 빼 주세요" in _refused(_song(), {"meter": "32/4"}, capsys)
