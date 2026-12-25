"""`sounding` of a report section says whether roles.mid has a note of that role there, read from the notes as written.
What was heard is a different count (an onset just before a barline is written on it, a filter or the manifest takes
notes out, a note rings on), and the report names it as such."""
import json

import mido
import pytest

from punchstrip_draft import manifest as MF
from punchstrip_draft import pipeline as PL
from test_pipeline import BASS, MEL, Q, _paths, _write_mix, mocked  # noqa: F401

TRACK = {"lead": "lead", "bass": "bass", "drums": "drums", "chords": "chord_hint"}
BAR = [0.5 + 4 * Q * i for i in range(31)]          # the recording's downbeats: report bar i + 2 starts at BAR[i]


def midi_spans(path):
    """track name -> [(start tick, end tick)] of every note in the file."""
    out = {}
    for t in mido.MidiFile(str(path)).tracks:
        name, now, on, spans = "", 0, {}, []
        for x in t:
            now += x.time
            if x.type == "track_name":
                name = x.name
            elif x.type == "note_on" and x.velocity:
                on[x.note] = now
            elif x.type in ("note_on", "note_off") and x.note in on:
                spans.append((on.pop(x.note), now))
        out[name] = spans
    return out


@pytest.fixture
def run(mocked, tmp_path, monkeypatch):  # noqa: F811
    def go(lead=None, manifest=None, opts=None, **ear):
        """lead: GAME's rows; opts: more fields of Options; ear: per mabi-ear task a function that changes its result."""
        import punchstrip_draft.game as G
        if lead is not None:
            monkeypatch.setattr(G, "run_game", lambda *a, seed=0, **k: {"seed": seed, "notes": [list(x) for x in lead]})
        inner = PL.run_ear

        def run_ear(paths, croot, d, job):
            r = inner(paths, croot, d, job)
            return ear[job["task"]](r) if job["task"] in ear else r
        monkeypatch.setattr(PL, "run_ear", run_ear)
        PL.run(_write_mix(tmp_path / "s.wav"), tmp_path / "o", _paths(tmp_path),
               PL.Options(quiet=True, manifest=MF.validate(manifest) if manifest else {}, **(opts or {})))
        J = json.loads((tmp_path / "o" / "draft_report.json").read_text(encoding="utf-8"))
        md = (tmp_path / "o" / "draft_report.md").read_text(encoding="utf-8")
        # the rule itself, against the file: every section, every role
        spans, bars, counts = midi_spans(tmp_path / "o" / "roles.mid"), J["grid"]["bars"], {}
        for s in J["sections"]:
            a, b = bars[s["bars"][0] - 1], bars[s["bars"][1] - 1]
            t0, t1 = a["tick"], b["tick"] + b["cells"] * b["cell_ticks"]
            heard = {role: [x for x in spans[track] if x[0] < t1 and x[1] > t0] for role, track in TRACK.items()}
            assert s["sounding"] == {role: bool(x) for role, x in heard.items()}, s["bars"]
            counts[tuple(s["bars"])] = {role: sum(t0 <= x[0] < t1 for x in y) for role, y in heard.items()}
        assert counts == {tuple(s["bars"]): s["notes_written"] for s in J["sections"]}
        return J, md
    return go


def section(J, bar):
    return next(s for s in J["sections"] if s["bars"][0] <= bar <= s["bars"][1])


def cell(md, s, role):
    row = next(x for x in md.splitlines() if x.startswith(f"| {s['bars'][0]}-{s['bars'][1]} |"))
    return row.split("|")[5 + list(TRACK).index(role)].strip()


def test_a_lead_note_written_on_the_first_beat_of_a_section_sounds_there(run):
    """The onset is heard 58 ms before the barline, in the section before; the note is written on the barline."""
    J, md = run(lead=[[s, s + d, float(m)] for s, d, m in MEL if s < BAR[10]] + [[BAR[15] - 0.058, BAR[15] + 0.3, 67.0]])
    s = section(J, 17)
    assert s["bars"][0] == 17 and J["grid"]["bars"][16]["start"] == pytest.approx(BAR[15], abs=0.01)
    assert s["sounding"]["lead"] and s["notes_written"]["lead"] == 1 and cell(md, s, "lead") == "–"
    before = section(J, 16)
    assert not before["sounding"]["lead"] and before["notes_written"]["lead"] == 0
    # per bar: the raw onset is in bar 16, the written note in bar 17, and each count says which it is
    p16, p17 = J["per_bar"]["lead"][15], J["per_bar"]["lead"][16]
    assert (p16["raw_onsets"], p16["notes"]) == (1, 0) and (p17["raw_onsets"], p17["notes"]) == (0, 1)


def test_a_note_that_rings_into_a_section_sounds_there(run):
    J, _ = run(lead=[[BAR[2], BAR[2] + 0.4, 64.0], [BAR[14], BAR[15] + 1.0, 67.0]])
    s = section(J, 17)
    assert s["sounding"]["lead"] and s["notes_written"]["lead"] == 0
    assert not section(J, 21)["sounding"]["lead"]


def test_notes_the_manifest_takes_out_do_not_sound(run):
    J, md = run(manifest={"lead": {"voice": [{"bars": [5, 8], "use": "mute"}]}})
    s = section(J, 5)
    assert s["bars"] == [5, 8] and not s["sounding"]["lead"] and cell(md, s, "lead").startswith("·")
    assert J["per_bar"]["lead"][5]["raw_onsets"] > 0 and J["per_bar"]["lead"][5]["notes"] == 0


def test_every_other_role_is_read_from_its_written_notes(run):
    """Bars 9-12: only ghost hits (not written by default), chord beats without a chord, a loud bass without a pitch."""
    t0, t1 = BAR[7], BAR[11]

    def bass(r):
        hop = r["frames"]["hop_s"]
        voiced = [0 if t0 <= i * hop < t1 else 1 for i in range(len(r["frames"]["voiced"]))]
        return {"notes": [n for n in r["notes"] if not t0 - 0.2 <= n["t0"] < t1], "frames": {"hop_s": hop, "voiced": voiced}}

    def drums(r):
        far = [h for h in r["hits"] if not t0 - 0.2 <= h[0] < t1 - 0.01]
        return dict(r, hits=far + [[t0 + Q * i, "ghost", 0.4] for i in range(1, 15)])

    def chords(r):
        return dict(r, chords=[[a, b, None, None, None] if t0 <= a + 0.01 < t1 else [a, b, root, q, c]
                               for a, b, root, q, c in r["chords"]])
    J, md = run(bass_raw=bass, drums=drums, chords=chords)
    s = section(J, 9)
    assert s["bars"] == [9, 12] and len(BASS) > 100
    assert {r: s["sounding"][r] for r in ("bass", "drums", "chords")} == {"bass": False, "drums": False, "chords": False}
    # a hint about what was heard stays visible next to the rest sign
    assert "BASS_UNTRACKED" in s["hints"]["bass"] and cell(md, s, "bass") == "· BASS_UNTRACKED"
    assert s["drums"]["raw_hits"]["snare"] == 14 and "hits" not in s["drums"]
    assert all(section(J, 13)["sounding"].values())


def test_raw_hits_are_the_hits_as_heard_and_kept_hits_those_the_filter_left(run):
    """Snares on 2 and 4, a stray one in every second bar and a weak one on every kick: the filter takes out both."""
    def drums(r):
        stray = [[BAR[i] + 1.25 * Q, "snare", 0.9] for i in range(4, 28, 2)]
        weak = [[h[0] + 0.01, "snare", 0.3] for h in r["hits"] if h[1] == "kick"]
        return dict(r, hits=sorted(r["hits"] + stray + weak + [[BAR[5] + 0.1, "ghost", 0.4]]))
    J, _ = run(drums=drums)
    d, S = J["roles"]["drums"], [s["drums"] for s in J["sections"]]
    raw, kept = ({k: sum(x[f][k] for x in S) for k in ("kick", "snare", "hat")} for f in ("raw_hits", "kept_hits"))
    c, dropped = d["counts"], sum(d["filter"]["dropped"].values())
    assert raw == {"kick": c["kick"], "snare": c["snare"] + c["ghost"], "hat": c["closed_hat"]} and dropped > 20
    assert kept == dict(raw, snare=raw["snare"] - dropped)
    assert d["written"]["snare"] == kept["snare"] - d["not_written"]["ghost"]
