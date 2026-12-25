"""Rules of the bass detectors on the draft's own grid that a mutation run could remove without any test noticing: each
test puts one note on either side of the rule and asserts what is written."""
import pytest

from conftest import steady_beats
from punchstrip_draft import bass as BASS
from punchstrip_draft.grid import build_grid
from punchstrip_draft.notes import place

BPM = 120.0
CELL = 60 / BPM / 4                                             # a 16th: 0.125 s


def _run(spans, tests=(), attacks=(), on=("bass", "bass-octave")):
    """spans: [(first cell, end cell, written pitch)] in a poorly tracked bar 1; tests: the octave test of each note;
    attacks: {cell: pitch} the signal tests found. -> ([(first cell, cells, pitch)], info)."""
    beats, downbeats = steady_beats(bpm=BPM, n=24, bpb=4)
    g = build_grid(beats, downbeats, [], 13.0, auto_rephase=False)
    b = g.bars[0]
    notes = [place(g, b.start + a * CELL, b.start + e * CELL - 0.001, p, vel=90, tags=[]) for a, e, p in spans]
    raw = {"notes": [{"t0": n.raw_sec, "t1": n.sec_end, "pitch": n.pitch, "octave_reasons": []} for n in notes]}
    tests = [*tests, *[{}] * (len(spans) - len(tests))]
    det = {"attacks": [{"t": t, "pitch": dict(attacks).get(i)} for i, (t, _) in enumerate(BASS.cells_of(g))],
           "octave": [dict({"lower": False, "lean": False}, **t) for t in tests], "octave_reasons_interp": [[]] * len(spans)}
    out, info = BASS.apply_detectors(g, notes, raw, det, [0.2] * len(g.bars), on)
    return sorted(((n.tick - b.tick) // b.cell_ticks, (n.end - n.tick) // b.cell_ticks, n.pitch) for n in out), info


@pytest.mark.parametrize("length", [1, 2, 4])
def test_an_attack_where_a_note_already_starts_adds_nothing(length):
    """The detector looks for attacks the tracker missed. Where a note already starts, short or long, that note is the
    attack: nothing is written over it or counted. In the empty cell after its start the same attack is a new note."""
    spans = [(0, 4, 31), (4, 4 + length, 40)]
    out, info = _run(spans, attacks={4: 28})
    assert out == [(0, 4, 31), (4, length, 40)]
    assert (info["bass"]["added"], info["bass"]["would_add"]) == (0, 0)
    out, info = _run(spans, attacks={5: 28})
    assert out == [(0, 4, 31), (4, 1, 40), (5, 1, 28)] and info["bass"]["added"] == 1


@pytest.mark.parametrize("pitch,written", [(34, 34), (35, 23), (47, 35), (48, 48), (55, 55)])
def test_only_a_note_from_b1_to_b2_moves_down_an_octave(pitch, written):
    """Below B1 an octave down leaves the bass (its lowest string is B0); above B2 the tracker does not lose the octave
    this way. The two ends of the range still move."""
    out, info = _run([(0, 4, pitch)], [{"lower": True}])
    assert out == [(0, 4, written)]
    assert info["bass-octave"]["lowered"] == info["bass-octave"]["would_lower"] == (pitch != written)


@pytest.mark.parametrize("rest,follows", [(0, True), (3, True), (5, False), (8, False)])
def test_a_leaning_note_follows_only_a_near_neighbour(rest, follows):
    """A note whose octave test only leans takes the octave of a lowered note of the same pitch in the same phrase. After
    a rest of more than half a second it is another phrase, and the note stays as written. On either side."""
    low, lean = {"lower": True}, {"lean": True}
    second = 2 + rest
    want = 28 if follows else 40
    assert _run([(0, 2, 40), (second, second + 2, 40)], [low, lean])[0] == [(0, 2, 28), (second, 2, want)]
    assert _run([(0, 2, 40), (second, second + 2, 40)], [lean, low])[0] == [(0, 2, want), (second, 2, 28)]
