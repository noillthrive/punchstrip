"""Manifest validation and application, and the roles.mid writer."""
import json

import mido
import pytest

from conftest import steady_beats
from punchstrip_draft import manifest as MF
from punchstrip_draft import midi_out
from punchstrip_draft.grid import TPQ, build_grid
from punchstrip_draft.notes import place


def _grid():
    beats, downbeats = steady_beats(bpm=120.0, n=200)
    return beats, downbeats, build_grid(beats, downbeats, [], 102.0)


def test_validate_rejects_bad_input():
    with pytest.raises(MF.ManifestError):
        MF.validate({"grid": {"meter_changes": [{"bar": 0, "ts": "2/4"}]}})
    with pytest.raises(MF.ManifestError):
        MF.validate({"lead": {"octave": [{"bars": [5, 3], "shift": 12}]}})
    with pytest.raises(MF.ManifestError):
        MF.validate({"lead": {"voice": [{"bars": [1, 2], "use": "middle"}]}})
    with pytest.raises(MF.ManifestError):
        MF.validate({"grid": {"tempo_fold": [{"factor": 1.5}]}})
    with pytest.raises(MF.ManifestError):
        MF.validate({"bass": {"voice": [{"bars": [1, 2], "use": "upper"}]}})
    with pytest.raises(MF.ManifestError):
        MF.validate({"extra": 1})
    ok = MF.validate({"schema": MF.SCHEMA, "grid": {"meter_changes": [{"bar": 107, "ts": "2/4"}]},
                      "lead": {"drop": [{"pos": "3:2:0"}]}, "reviewed": [{"bars": [1, 8]}]})
    assert ok["grid"]["meter_changes"][0]["bars"] == 1


def test_load_from_file(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"grid": {"bar1_shift_beats": 1}}), encoding="utf-8")
    assert MF.load(p)["grid"]["bar1_shift_beats"] == 1
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(MF.ManifestError):
        MF.load(p)


def test_grid_args_and_meter_changes_counted_from_bar_one():
    beats, downbeats, base = _grid()
    m = MF.validate({"grid": {"tempo_fold": [{"bars": [10, 12], "factor": 2}]}})
    b2, kw = MF.grid_args(m, base, beats, downbeats)
    t0, t1 = base.bar_span(10, 12)
    assert kw["fold_overrides"] == [(t0, t1, 2.0)]
    assert kw["auto_rephase"] is True
    # two meter changes: bar numbers count the corrected grid in order
    m2 = MF.validate({"grid": {"meter_changes": [{"bar": 21, "ts": "2/4"}, {"bar": 30, "ts": "3/4", "bars": 2}]}})
    assert MF.grid_args(m2, base, beats, downbeats)[1]["auto_rephase"] is False
    g = MF.corrected_grid(m2, base, beats, downbeats, [], 102.0)
    assert g.bars[20].ts == "2/4" and g.bars[29].ts == "3/4" and g.bars[30].ts == "3/4" and g.bars[31].ts == "4/4"
    assert g.bars[20].start == pytest.approx(base.bars[20].start, abs=0.01)
    assert g.bars[21].start == pytest.approx(base.bars[20].start + 1.0, abs=0.01)
    with pytest.raises(MF.ManifestError):
        MF.corrected_grid(MF.validate({"grid": {"meter_changes": [{"bar": 999, "ts": "2/4"}]}}), base, beats,
                          downbeats, [], 102.0)


def test_apply_notes_octave_voice_drop_replace():
    _, _, g = _grid()
    lead = [place(g, g.bars[k].start, g.bars[k].start + 0.4, 60) for k in range(1, 9)]
    alt = [place(g, g.bars[k].start, g.bars[k].start + 0.4, 55) for k in range(1, 9)]
    m = MF.validate({"lead": {"octave": [{"bars": [2, 3], "shift": -12}],
                              "voice": [{"bars": [4, 5], "use": "lower"}, {"bars": [8, 8], "use": "mute"}],
                              "drop": [{"pos": "7:1:0"}], "replace": [{"pos": "6:1:0", "pitch": 64}]}})
    out, log = MF.apply_notes(m, "lead", lead, g, alt)
    by_bar = {n.bar: n.pitch for n in out}
    assert by_bar[2] == 48 and by_bar[3] == 48
    assert by_bar[4] == 55 and by_bar[5] == 55
    assert 7 not in by_bar and 8 not in by_bar
    assert by_bar[6] == 64 and by_bar[9] == 60
    assert len(log) == 5


def test_roles_mid_tracks_tempo_meter(tmp_path):
    beats, downbeats, base = _grid()
    g = build_grid(beats, downbeats, [], 102.0, meter_changes=[(base.bars[10].start, "2/4", 1)], auto_rephase=False)
    tracks = {"lead": [place(g, g.bars[11].start + 0.25, g.bars[11].start + 0.5, 72)],
              "lead_alt": [], "bass": [place(g, g.bars[12].start, g.bars[12].start + 1, 40)],
              "drums": [place(g, g.bars[12].start, g.bars[12].start + 0.05, 36)],
              "chord_hint": [place(g, g.bars[12].start, g.bars[12].start + 0.5, 48)]}
    info = midi_out.write(tmp_path / "roles.mid", g, tracks)
    m = mido.MidiFile(str(tmp_path / "roles.mid"))
    names = [next((x.name for x in t if x.type == "track_name"), None) for t in m.tracks]
    assert names[1:] == ["lead", "lead_alt", "bass", "drums", "chord_hint"]
    assert m.ticks_per_beat == TPQ
    tempos = [x for x in m.tracks[0] if x.type == "set_tempo"]
    assert len(tempos) == 1 and round(mido.tempo2bpm(tempos[0].tempo)) == g.tempo_bpm
    ts = [(x.numerator, x.denominator) for x in m.tracks[0] if x.type == "time_signature"]
    assert ts == [(4, 4), (2, 4), (4, 4)]
    assert [c["bar"] for c in info["time_signatures"]] == [1, 11, 12]
    # the lead note sits an eighth into bar 12 (bar 11 is 2/4): tick = 10 * 1920 + 960 + 240
    t = 0
    for msg in m.tracks[1]:
        t += msg.time
        if msg.type == "note_on" and msg.velocity:
            assert t == 10 * 4 * TPQ + 2 * TPQ + TPQ // 2
    drum = [x for x in m.tracks[4] if x.type == "note_on"]
    assert drum[0].channel == 9


def _pairing_ok(track):
    """Every note-on is followed by its own note-off before the same pitch starts again."""
    sounding = set()
    for msg in track:
        if msg.type == "note_on" and msg.velocity > 0:
            if msg.note in sounding:
                return False                    # re-trigger while sounding
            sounding.add(msg.note)
        elif msg.type in ("note_off", "note_on"):
            if msg.note not in sounding:
                return False                    # orphan note-off
            sounding.discard(msg.note)
    return not sounding


def test_writer_never_overlaps_same_pitch(tmp_path):
    from punchstrip_draft.notes import Note
    _, _, g = _grid()
    # chord-hint-like triads per beat whose snapped ends run past the next beat's start (a segment boundary)
    notes = []
    for k in range(8):
        for p in (48, 52, 55):
            notes.append(Note(tick=k * 480, end=k * 480 + 600, pitch=p, sec=0, sec_end=0, raw_sec=0))
    notes.append(Note(tick=960, end=1200, pitch=48, sec=0, sec_end=0, raw_sec=0))       # same onset, shorter
    midi_out.write(tmp_path / "r.mid", g, {"chord_hint": notes})
    tr = mido.MidiFile(str(tmp_path / "r.mid")).tracks[1]
    assert _pairing_ok(tr)
    ons = sum(1 for m in tr if m.type == "note_on" and m.velocity > 0)
    assert ons == 24
