"""align along a path when the render has bars without music at its ends: the lead-in bar of a finished score, empty or with
its signature, and silence after the last note. The path follows the music only; those bars are named and not measured."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import synth

from mabiear import align, io, server

CHORDS = [["C4", "E4", "G4"], ["A3", "C4", "E4"], ["F3", "A3", "C4"], ["G2", "B3", "D4"]]
OTHER = [["D4", "A4"], ["E2", "B3"], ["D4", "A4"], ["B3", "D4"]]
BAR = 2.0                                                       # of the render: 4/4 at 120
SIGNATURE = ((493.88, 0, 1), (587.33, 1, 1), (783.99, 2, 1), (1318.51, 3, 5))    # B D G and a long E, in sixteenths


def signature_bar(notes=SIGNATURE, bar=BAR, unit=BAR / 16, sound="sine") -> np.ndarray:
    """One bar with the notes (hz, start, length in units) and a rest. sound: sine, or a tone with overtones that dies away
    (pluck), or one that swells and wavers (bowed)."""
    y = synth.silence(bar)
    for hz, at, long in notes:
        t = np.arange(int(long * unit * synth.SR)) / synth.SR
        a = int(at * unit * synth.SR)
        tone = np.sin(2 * np.pi * hz * t)
        if sound != "sine":
            waver = 0.004 * np.sin(2 * np.pi * 5.5 * t) / 5.5 if sound == "bowed" else 0
            tone = sum(np.sin(2 * np.pi * hz * k * (t + waver)) / k for k in range(1, 6) if hz * k < synth.SR / 2)
            tone *= np.exp(-t / 0.35) if sound == "pluck" else np.minimum(1, t / 0.04)
        y[a:a + t.size] += (0.25 * tone).astype(np.float32)
    return y


def run(tmp_path, head="none", pad=0, bars=8, slower=0.0, lead=6.0, tail=5.0, around=OTHER, mapping="path", music=None, name="r",
        says=None, record=None, **kw):
    """Aligns a render (head bar, bars of music, silent bars) to a recording of the music at 126, each bar slower by a share
    of the first; other music before and after it, or silence. says: lead_in_measures of the meta (None: it does not say).
    record: what the recording holds before the music. Returns (reply, file, errors of all bar lines in ms)."""
    song = [CHORDS[i % 4] for i in range(bars)]
    given = not isinstance(head, str)                            # a bar of one's own
    first = head if given else {"none": synth.silence(0), "empty": synth.silence(BAR), "signature": signature_bar()}[head]
    head = "given" if given else head
    rend = np.concatenate([first, synth.song(song, 120) if music is None else music, synth.silence(pad * BAR + 0.5)])
    long = 240 / 126 * (1 + slower * np.arange(bars))
    part = lambda sec, end: (synth.song(around * 2, 126)[-int(sec * synth.SR):] if end else              # noqa: E731
                             synth.song(around * 2, 126)[:int(sec * synth.SR)]) if around else synth.silence(sec)
    body = np.concatenate([synth.silence(0) if record is None else record, *(synth.chord_beats(c, 4, x / 4) for c, x in zip(song, long))])
    d = tmp_path / name
    wav = synth.write_wav(d / "in" / "r.wav", rend)
    orig = synth.write_wav(d / "in" / "o.wav", np.concatenate([part(lead, True), body, part(tail, False)]))
    n = (head != "none") + bars + pad
    meta = synth.write_json(d / "in" / "r.json", {**synth.meta_for(120, n, wav=str(wav)), **({} if says is None else {"lead_in_measures": says})})
    res = server.tool_align(str(wav), str(meta), str(orig), mapping=mapping, out_dir=str(d / "out"), **kw)
    doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
    lines = lead + np.concatenate([[0.0], np.cumsum(long)])
    if head != "none":
        lines = np.concatenate([[lines[0] - long[0]], lines])
    lines = np.concatenate([lines, lines[-1] + long[-1] * np.arange(1, pad + 1)])
    got = [m["orig_start_sec"] for m in doc["measures"]] + [doc["measures"][-1]["orig_end_sec"]]
    return res, doc, np.abs(1000 * (np.array(got) - lines))


@pytest.mark.parametrize("ratio", [(0.9, 1.1), None], ids=["range", "free"])
@pytest.mark.parametrize("around,lead,tail", [(None, 3.0, 3.0), (None, 0.5, 0.3), (OTHER, 6.0, 5.0)], ids=["silence", "cut_close", "other_music"])
@pytest.mark.parametrize("head,pad", [("empty", 0), ("empty", 1), ("signature", 1), ("signature", 3), ("none", 2)])
def test_the_path_begins_and_ends_with_the_music(tmp_path, head, pad, around, lead, tail, ratio):
    """Or it runs through the signature, when the music lies nearer to the line that way: the bar has no time of its own then."""
    res, doc, off = run(tmp_path, head, pad, lead=lead, tail=tail, around=around, tempo_ratio_range=ratio)
    through = int(head == "signature" and doc["path"][0][0] == 0)
    assert off[through:].max() < 60, off.round()
    k = int(head != "none")
    gone = doc["not_placed"]
    assert (gone["before"], gone["after"]) == ([1] * k, list(range(k + 9, k + 9 + pad)))
    assert (through or doc["path"][0][0] >= BAR * k - 1e-6) and (not pad or doc["path"][-1][0] <= BAR * (k + 8) + 1e-6)
    assert res["summary"]["not_placed"] == gone and gone["text"] in res["summary_text"]
    assert res["summary_text"].startswith(f"{k + 1}마디 시작 = 원곡") and f", {k + 8}마디 끝 = 원곡" in res["summary_text"].splitlines()[0]
    assert doc["confidence"]["level"] != "낮음" and doc["confidence"]["mean_path_cost"] < 0.05


@pytest.mark.parametrize("head", ["empty", "signature"])
def test_a_recording_that_slows_down(tmp_path, head):
    """The bars beside the music go on with its pace there, not with the mean of the song."""
    _, doc, off = run(tmp_path, head, 1, bars=16, slower=0.012, tempo_ratio_range=(0.8, 1.2))
    assert off.max() < 110 and off[1:-1].max() < 60, off.round()
    assert doc["mapping_used"] == "path"


def test_auto_judges_the_music_only(tmp_path):
    """One tempo throughout: the lead-in and the padding are no reason for a path; auto takes the line as it does without them."""
    res, doc, off = run(tmp_path, "signature", 3, bars=8, around=None, lead=3.0, tail=0.3, mapping="auto")
    assert doc["mapping_used"] == "linear" and off.max() < 20
    assert doc["mapping_decision"]["path_deviation_beats"]["max_raw"] < 0.1
    gone = doc["not_placed"]                                     # the bars without music are named whichever map it takes
    assert (gone["before"], gone["after"]) == ([1], [10, 11, 12]) and "직선을 그대로 이은" in gone["text"]
    assert res["summary"]["not_placed"] == gone and gone["text"] in res["summary_text"]
    assert res["summary_text"].startswith("2마디 시작 = 원곡") and ", 9마디 끝 = 원곡" in res["summary_text"].splitlines()[0]


def test_a_rest_at_the_end_of_the_last_bar(tmp_path):
    """The last bar has music, so it has its place; its end is where the bar ends and not where the path was pulled."""
    song = synth.song([CHORDS[i % 4] for i in range(8)], 120)
    song[int((7 * BAR + 0.5) * synth.SR):] = 0
    _, doc, off = run(tmp_path, music=song)
    assert "not_placed" not in doc and off.max() < 60, off.round()


def test_a_first_bar_of_music_is_no_lead_in(tmp_path):
    """Music that differs from the recording in its first bar, sounding to the bar line, and a matching bar that ends in a rest."""
    song = synth.song([["D4", "A4"], *(CHORDS[i % 4] for i in range(1, 8))], 120)
    _, doc, _ = run(tmp_path, music=song, name="other_chord")
    assert "not_placed" not in doc and doc["path"][0][0] == 0
    song = synth.song([CHORDS[i % 4] for i in range(8)], 120)
    song[int(1.4 * synth.SR):int(BAR * synth.SR)] = 0
    _, doc, _ = run(tmp_path, music=song, name="rest")
    assert "not_placed" not in doc and doc["path"][0][0] == 0


@pytest.mark.parametrize("held", [["E4"], ["E2", "E4"], ["E2", "B3", "E4"]], ids=["one", "octave", "fifth"])
def test_a_signature_that_fits_the_recording_by_chance(tmp_path, held):
    """What the recording plays before the song goes with the long note, or a little with every note: still a lead-in."""
    _, doc, off = run(tmp_path, "signature", 1, around=[held, held], tempo_ratio_range=(0.9, 1.1))
    assert doc["not_placed"]["before"] == [1] and doc["path"][0][0] >= BAR - 1e-6 and off.max() < 60, off.round()


FIRST_BARS = {"figure": ((440.0, 0, 1), (523.25, 1, 1), (659.26, 2, 1), (440.0, 3, 5)),
              "eighths": ((440.0, 0, 2), (523.25, 2, 2), (659.26, 4, 4))}


@pytest.mark.parametrize("under", [False, True], ids=["same", "over_a_chord"])
@pytest.mark.parametrize("notes", list(FIRST_BARS))
def test_a_first_bar_with_a_short_figure_and_a_rest_is_music(tmp_path, notes, under):
    """A real first bar like the signature: in its very rhythm or another, alone in the recording or over a chord."""
    first, song = signature_bar(FIRST_BARS[notes]), synth.song([CHORDS[i % 4] for i in range(8)], 120)
    chord = 0.5 * synth.song([["A3", "C4", "E4"]], 120)
    d = tmp_path / "in"
    wav = synth.write_wav(d / "r.wav", np.concatenate([first, song]))
    orig = synth.write_wav(d / "o.wav", np.concatenate([synth.song(OTHER[2:], 120), first + under * chord, song, synth.silence(3)]))
    meta = synth.write_json(d / "r.json", synth.meta_for(120, 9, wav=str(wav)))
    res = server.tool_align(str(wav), str(meta), str(orig), mapping="path", out_dir=str(tmp_path / "out"))
    doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
    assert "not_placed" not in doc and doc["path"][0][0] == 0
    assert under or abs(doc["measures"][0]["orig_start_sec"] - 4.0) < 0.1


@pytest.mark.parametrize("sound", ["sine", "pluck", "bowed"])
@pytest.mark.parametrize("bpm", [60, 84, 100, 160, 200])
def test_the_figure_is_heard_in_the_render(tmp_path, bpm, sound):
    """Four onsets in the rhythm of score_finalize, in any sound and at any pitch; one more note, or another rhythm, is music."""
    unit = (12 if bpm < 85 else 24 if bpm < 170 else 48) / 96 * 60 / bpm
    meta = synth.meta_for(bpm, 4)
    n = align.lead_in_bars(meta)
    bar = meta["measures"][n]["start_sec"]

    def heard(notes, pitch=1.0):
        y = signature_bar([(hz * pitch, *x) for hz, *x in notes], bar, unit, sound)
        wav = tmp_path / f"{len(list(tmp_path.iterdir()))}.wav"
        return align.is_figure(synth.write_wav(wav, np.concatenate([y, synth.chord_beats(["C4", "E4"], 4, 0.4)])), meta, n)

    # two octaves lower a pure tone of this length has nothing left to tell its notes apart by; the others have overtones
    assert heard(SIGNATURE) and heard(SIGNATURE, 0.5 if sound == "sine" else 0.25) and heard(FIRST_BARS["figure"])
    b, d, g, e = SIGNATURE
    for other in (FIRST_BARS["eighths"], (b, d, g, (440.0, 3, 1), (587.33, 4, 4)), (b, d, g, (440.0, 3, 2), (587.33, 5, 3)),
                  ((440.0, 0, 3), (587.33, 3, 1), (659.26, 4, 4)), ((440.0, 0, 8),), (d, g, (1318.51, 3, 5)),
                  tuple((hz, i, 1) for i, hz in enumerate((440.0, 493.88, 587.33, 659.26, 440.0))),    # five even notes
                  (b, d, g, e, (440.0, 8, 1)), (b, d, g, e, (587.33, 8, 2))):                          # a fifth where the long one ends
        assert not heard(other), other


@pytest.mark.parametrize("late", [0.01, 0.04, 0.08])
@pytest.mark.parametrize("bpm", [32, 60, 70, 84, 85, 100, 120, 140, 169, 170, 200, 255, 400])
def test_the_figure_as_an_instrument_plays_it(tmp_path, bpm, late):
    """At every tempo a score can have: the sound comes some time after the written note, the first note out of silence is by far
    the clearest, the others are weaker and begin while the ones before still ring."""
    unit = (12 if bpm < 85 else 24 if bpm < 170 else 48) / 96 * 60 / bpm
    meta = synth.meta_for(bpm, 4)
    n = align.lead_in_bars(meta)
    y = synth.silence(meta["measures"][n + 1]["start_sec"])

    def heard(notes):
        x = y.copy()
        for k, (hz, at, long) in enumerate(notes):
            a = int((at * unit + late) * synth.SR)
            t = np.arange(x.size - a) / synth.SR
            x[a:] += (0.3 * (1 if k == 0 else 0.5) * sum(np.sin(2 * np.pi * hz * h * t) / h for h in range(1, 6)) * np.exp(-t / (0.35 if long > 1 else 0.12))
                      * np.minimum(1, t / 0.005)).astype(np.float32)
        x[int((meta["measures"][n]["start_sec"] + late) * synth.SR):] += 0.2
        return align.not_the_figure(synth.write_wav(tmp_path / f"{len(notes)}_{notes[-1][1]}.wav", x), meta, n)

    assert heard(SIGNATURE) is None
    assert "네 음 가운데" in heard((SIGNATURE[0], SIGNATURE[1], SIGNATURE[3]))
    assert "없는 음이 더" in heard((*SIGNATURE, (587.33, 8, 1))) and "없는 음이 더" in heard((*SIGNATURE, (587.33, 5, 3)))


@pytest.mark.parametrize("gain", [1.0, 0.001], ids=["loud", "quiet_mix"])
def test_four_short_notes_are_music(tmp_path, gain):
    """The last note of the figure is held. Four short ones, or five with a weak fifth, are not it, however well the rhythm fits;
    and the figure is it in a mix as quiet as it may be."""
    meta = synth.meta_for(120, 4)

    def heard(notes, extra=0.0):
        y = signature_bar(notes, sound="pluck")
        y[int(7 * BAR / 16 * synth.SR):] += extra * signature_bar(((587.33, 0, 1),), sound="pluck")[:y.size - int(7 * BAR / 16 * synth.SR)]
        return align.not_the_figure(synth.write_wav(tmp_path / f"{len(list(tmp_path.iterdir()))}.wav", gain * np.concatenate([y, synth.silence(2)])), meta, 1)

    short = tuple((hz, i, 1) for i, (hz, _, _) in enumerate(SIGNATURE))
    assert heard(SIGNATURE) is None
    assert "길게 이어지지 않는다" in heard(short) and "길게 이어지지 않는다" in heard(short, 0.065)


def test_four_short_notes_stay_in_the_song(tmp_path):
    """They match the recording badly, where another sound covers them: a first bar of music all the same."""
    res, doc, _ = run(tmp_path, signature_bar(tuple((hz, i, 1) for i, (hz, _, _) in enumerate(SIGNATURE))), 1)
    assert doc["not_placed"]["before"] == [] and doc["path"][0][0] == 0 and doc["lead_in"]["set_aside"] is False
    assert "길게 이어지지 않는다" in doc["lead_in"]["text"]


def test_a_tempo_too_fast_to_tell_the_notes_apart(tmp_path):
    meta = synth.meta_for(450, 4)
    wav = synth.write_wav(tmp_path / "r.wav", np.concatenate([signature_bar(bar=meta["measures"][2]["start_sec"], unit=30 / 450), synth.silence(1)]))
    assert "너무 짧아" in align.not_the_figure(wav, meta, align.lead_in_bars(meta))


LENGTHS = (1, 4, 6, 10)


@pytest.mark.parametrize("before,mapping", [("nothing", "auto"), ("a_little", "path"), ("same_notes", "path")])
def test_the_length_of_the_song_decides_nothing(tmp_path, before, mapping):
    """One head of the score and one of the recording, before 1, 4, 6 and 10 minutes of music, which goes on in another order
    each minute. The recording begins with the song itself, with a third of the lead-in bar, or with a bar that holds two notes of
    the signature. The whole call each time."""
    order = np.r_[np.arange(30) % 4, np.random.default_rng(5).integers(0, 4, 270)]
    bars = [synth.chord_beats(c, 4, BAR / 4) for c in CHORDS]
    front = {"nothing": synth.silence(0), "a_little": synth.song(OTHER, 120)[-int(0.675 * synth.SR):],
             "same_notes": np.concatenate([synth.song(OTHER, 120)[-int(3 * synth.SR):], signature_bar(((587.33, 0, 3), (1318.51, 3, 5)))])}[before]
    got = {}
    for minutes in LENGTHS:
        song = np.concatenate([bars[i] for i in order[:30 * minutes]])
        d = tmp_path / str(minutes)
        wav, orig = synth.write_wav(d / "r.wav", np.concatenate([signature_bar(), song])), synth.write_wav(d / "o.wav", np.concatenate([front, song]))
        meta = synth.write_json(d / "r.json", synth.meta_for(120, 30 * minutes + 1, wav=str(wav)))
        res = server.tool_align(str(wav), str(meta), str(orig), mapping=mapping, out_dir=str(tmp_path / "out"), name=f"m{minutes}")
        doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
        note = doc.get("lead_in", {})
        got[minutes] = (doc.get("not_placed", {}).get("before") == [1], note.get("set_aside"), note.get("text"))
        io.KEPT.clear()                                      # ten minutes of features each
    assert set(got.values()) == {got[1]} and got[1][0] == (before != "same_notes"), got


@pytest.mark.parametrize("mapping", ["auto", "path", "linear"])
def test_what_the_meta_says_of_the_signature_is_believed(tmp_path, monkeypatch, mapping):
    """Named there: set aside, whatever it sounds like and however it matches. Named as none: music, nothing is asked. In
    neither case is the bar listened to."""
    monkeypatch.setattr(align, "not_the_figure", lambda *a: pytest.fail("the bar was listened to"))
    chord = synth.chord_beats(CHORDS[0], 4, BAR / 4)                    # a bar like any other of the song
    res, doc, off = run(tmp_path, chord, 1, mapping=mapping, says=[1], name="yes")
    note = doc["lead_in"]
    assert doc["not_placed"]["before"] == [1] == note["measures"] and note["set_aside"] is True and note["source"] == "meta"
    assert note["text"].startswith("1마디는 렌더 메타가 시그니처 마디로 표시해 원곡에 놓지 않았다. 비교는 from_measure: 2부터 한다. 곡의 마디로") and "keep_lead_in: true" in note["text"]
    assert note["text"] in res["summary_text"] and res["summary"]["lead_in"] == note and res["summary_text"].startswith("2마디 시작 = 원곡")
    assert off[1:9].max() < 60, off.round()
    res, doc, _ = run(tmp_path, "signature", 1, mapping=mapping, says=[], name="none")
    assert "lead_in" not in doc and doc.get("not_placed", {}).get("before", []) == [] and doc["path"][0][0] == 0
    res, doc, _ = run(tmp_path, "signature", 1, mapping=mapping, says=[1], name="kept", keep_lead_in=True)
    assert doc.get("not_placed", {}).get("before", []) == [] and doc["path"][0][0] == 0 and doc["lead_in"]["set_aside"] is False
    assert "keep_lead_in: true라 곡의 마디로 놓았다" in res["summary_text"] and res["summary_text"].startswith("1마디 시작 = 원곡")


def test_a_lead_in_of_two_bars(tmp_path):
    """At 170 or more the lead-in takes two bars. The list of the meta is taken as it is: both bars, or only the first when the
    song has a pickup in the second, whatever a count by the tempo would say."""
    bar = 240 / 170
    song = np.concatenate([synth.chord_beats(CHORDS[i % 4], 4, bar / 4) for i in range(10)])
    head = np.concatenate([signature_bar(bar=2 * bar, unit=bar / 8)])
    pickup = head.copy()
    pickup[-int(bar / 4 * synth.SR):] += synth.chord_beats(CHORDS[3], 1, bar / 4)[:int(bar / 4 * synth.SR)]
    orig = np.concatenate([synth.song(OTHER, 120)[-int(4 * synth.SR):], synth.chord_beats(CHORDS[3], 1, bar / 4), song, synth.silence(1)])
    for name, first, says, want in (("both", head, [1, 2], [1, 2]), ("pickup", pickup, [1], [1]), ("does_not_say", head, None, [1, 2])):
        d = tmp_path / name
        wav, rec = synth.write_wav(d / "r.wav", np.concatenate([first, song])), synth.write_wav(d / "o.wav", orig)
        meta = synth.meta_for(170, 12, wav=str(wav))
        assert align.lead_in_bars(meta) == 2
        meta = synth.write_json(d / "r.json", {**meta, **({} if says is None else {"lead_in_measures": says})})
        for mapping in ("path", "linear") if says else ("path",):
            res = server.tool_align(str(wav), str(meta), str(rec), mapping=mapping, out_dir=str(tmp_path / "out"), name=f"{name}_{mapping}")
            doc = json.loads(Path(res["out_path"]).read_text(encoding="utf-8"))
            assert doc["not_placed"]["before"] == want == doc["lead_in"]["measures"], (name, mapping)
            assert f"from_measure: {want[-1] + 1}부터" in doc["lead_in"]["text"], (name, mapping)
            assert res["summary_text"].startswith(f"{want[-1] + 1}마디 시작 = 원곡")
            assert abs(doc["measures"][3]["orig_start_sec"] - 4 - 5 * bar / 4) < 0.1, (name, mapping)


def test_a_meta_that_does_not_say(tmp_path):
    """As one of an older version: the bar is listened to, and the reply says so and that a new render would tell."""
    res, doc, _ = run(tmp_path, "signature", 1)
    assert doc["lead_in"]["source"] == "render" and "소리로 판단했다" in doc["lead_in"]["text"] and "메타가 알려 준다" in res["summary_text"]
    ms = [{"measure": i} for i in range(1, 5)]
    says = lambda v: align.declared_lead_in({"measures": ms, "lead_in_measures": v})                                              # noqa: E731
    assert align.declared_lead_in({"measures": ms}) is None and says([]) == 0 and says([1]) == 1 and says([1, 2]) == 2
    assert says([3]) == 0 and says([1, 3]) == 1 and says([1, 2, 3, 4]) == 4             # only bars at the start
    assert says("1") is None and says([True]) is None and says(["1"]) is None and says(None) is None


@pytest.mark.parametrize("mapping", ["auto", "path", "linear"])
def test_signature_bars_that_are_compared_all_the_same(tmp_path, mapping):
    """The meta names them, but the render has no other bars, or the caller named the segment they lie in: they have their place,
    and the reply says why. A silent bar at the start is no signature, and falls out without one being named."""
    part = [{"render_from_sec": 0.0, "render_to_sec": 10.0}]
    whole = {"head": "none", "says": list(range(1, 9))}
    for name, kw, bars, why in (("whole", whole, list(range(1, 9)), "렌더에 다른 마디가 없어"),
                                ("segment", {"head": "signature", "says": [1], "segments": part}, [1], "segments로 지정한 구간에 들어 있어")):
        res, doc, _ = run(tmp_path, mapping=mapping, name=name, **kw)
        note = doc["lead_in"]
        assert (note["measures"], note["set_aside"], note["source"]) == (bars, False, "meta") and doc.get("not_placed", {}).get("before", []) == [], name
        assert f"시그니처 마디로 표시했지만 {why} 곡의 마디로 놓았다" in note["text"] and note["text"] in res["summary_text"], name
        assert res["summary_text"].startswith("1마디 시작 = 원곡"), name
    late = [{"render_from_sec": BAR, "render_to_sec": 10.0}]              # of two bars, the segment holds the second
    _, doc, _ = run(tmp_path, "signature", mapping=mapping, says=[1, 2], segments=late, name="half")
    assert doc["lead_in"]["measures"] == [2] and doc["not_placed"]["before"] == [1]
    res, doc, _ = run(tmp_path, "empty", mapping=mapping, says=[], name="silent")
    assert "lead_in" not in doc and "표시" not in res["summary_text"].split("비교")[0]
    if mapping != "linear":
        assert doc["not_placed"]["before"] == [1] and "앞의 시그니처나 앞뒤의 쉼" in doc["not_placed"]["text"]


def test_a_recording_that_has_nothing_there(tmp_path):
    """It begins with the song, or with silence: no notes to match are not notes that match."""
    for name, kw in (("begins", {"lead": 0.0}), ("silence", {"lead": 3.0})):
        _, doc, off = run(tmp_path, "signature", 1, around=None, name=name, **kw)
        assert doc["not_placed"]["before"] == [1] and "견줄 소리가 없어" in doc["lead_in"]["text"], name
        assert off[1:9].max() < 60, off.round()


def test_a_signature_that_matches_the_recording_stays(tmp_path):
    song = synth.song([CHORDS[i % 4] for i in range(8)], 120)
    res, doc, off = run(tmp_path, music=song, head="signature", around=None, lead=3.0, tail=0.0, record=signature_bar())
    assert doc["lead_in"]["set_aside"] is False and "만큼 원곡과 맞는다" in doc["lead_in"]["text"] and "from_measure: 2" in doc["lead_in"]["text"]
    assert doc["path"][0][0] == 0


MS = 0.001
#             how far (ms) the first bars of the music lie off the line, by the path through the signature and by the one without
FITS = {"nearer_by_a_hair": ([0, 40, -40], [0, 40, -41], "full"), "as_near": ([0, 40, -40], [0, 40, -40], "alone"),
        "further": ([120, 90, 0], [20, 10, 0], "alone"),
        "late_on_a_held_chord": ([151, 344, 60, 60], [451, 30, 30, 30], "full"),       # nearer on average, not at the worst
        "a_little_further_at_the_worst": ([0, 90, 90], [0, 95, 0], "full"),
        "moved_for_less_than_a_frame": ([78, 8, 9], [-62, 8, 9], "full"), "a_small_move": ([50, 8, 9], [30, 8, 9], "alone"),
        "moved_for_the_same_worst": ([98, 129, 20], [17, 129, 20], "full"),
        "further_at_the_first": ([216, 391, 60], [324, 0, 0], "full")}


@pytest.mark.parametrize("lead", [0.675, 6.0], ids=["begins_within", "begins_before"])
@pytest.mark.parametrize("fit", FITS)
def test_the_path_without_the_signature_has_to_be_the_better_one(tmp_path, monkeypatch, lead, fit):
    """Not further from the line on average nor at the worst of the first bars, and clearly nearer when it moves one of them
    far; else the path that runs through the signature stays. The bar is set aside and named in both."""
    full, alone, want = FITS[fit]
    monkeypatch.setattr(align, "off_the_line", lambda res, n, line: MS * np.array(full if res["path"][0][0] < BAR / 2 else alone))
    for says in (None, [1]):
        res, doc, _ = run(tmp_path, "signature", 1, lead=lead, says=says, name=f"r{bool(says)}")
        assert (doc["path"][0][0] < BAR / 2) == (want == "full") and doc["not_placed"]["before"] == [1] and doc["lead_in"]["set_aside"] is True


@pytest.mark.parametrize("fell,want", [((False, True), True), ((True, False), False), ((True, True), False), ((False, False), False)])
def test_a_map_that_fell_back_to_the_line_is_no_path(fell, want):
    """By the line it is perfect: that says nothing. The path stays, whichever of the two it is; of two maps alike, the one without."""
    def res(off, back):
        return {"offset_sec": 1.0, "tempo_ratio": 1.0, "mapping_decision": {"path_refused": {"confidence": "낮음"} if back else None},
                "measures": [{"render_start_sec": 2.0 * i, "orig_start_sec": 1 + 2.0 * i + off} for i in range(10)]}
    assert align.through_the_lead_in(res(0.0 if fell[0] else 0.3, fell[0]), res(0.0, fell[1]), 2) is want


def test_a_path_is_not_given_up_for_the_line(tmp_path, monkeypatch):
    """The whole call: without the signature auto trusts no path and falls back to the line; the path that it trusts stays."""
    ask = align.repair_report
    seen = []

    def report(ms, where, t, raw, v):                                 # the second run finds its beats heaped up, and distrusts its path
        seen.append(1)
        return {**ask(ms, where, t, raw, v), **({"share": 1.0} if len(seen) > 1 else {})}
    monkeypatch.setattr(align, "repair_report", report)
    monkeypatch.setattr(align, "lower", lambda level: "낮음" if len(seen) > 1 else level)
    res, doc, _ = run(tmp_path, "signature", 1, bars=16, slower=0.012, mapping="auto", says=[1], tempo_ratio_range=(0.8, 1.2), auto_median_beats=0.01)
    assert len(seen) > 2 and doc["mapping_used"] == "path" and doc["mapping_decision"]["path_refused"] is None
    assert doc["lead_in"]["set_aside"] is True and doc["not_placed"]["before"] == [1]


def test_the_distance_from_the_line():
    ms = [{"render_start_sec": 2.0 * i, "orig_start_sec": 2.0 * i + x} for i, x in enumerate([9, .1, -.3, *[0.0] * 6, 5])]
    assert align.off_the_line({"measures": ms}, 1, {"offset_sec": 0.0, "tempo_ratio": 1.0}) == pytest.approx([.1, -.3, *[0] * 6])


@pytest.mark.parametrize("mapping", ["path", "auto"])
def test_a_bar_set_aside_is_named_and_can_be_kept(tmp_path, mapping):
    res, doc, _ = run(tmp_path, "signature", 1, mapping=mapping)
    note = doc["lead_in"]
    assert note["measures"] == [1] == doc["not_placed"]["before"] and note["set_aside"] is True
    assert note["text"].startswith("1마디는 시그니처 리듬이 들리고 뒤따르는 마디들보다 원곡과 덜 맞아 원곡에 놓지 않았다. 비교는 from_measure: 2부터 한다. 곡의 일부라면")
    assert "keep_lead_in: true로 다시 정렬한다(시그니처 판정만 끈다. 끝마디 처리는 바뀌지 않는다)" in note["text"] and res["summary_text"].count(note["text"]) == 1
    assert res["summary"]["lead_in"] == note and "keep_lead_in" not in doc["inputs"]
    res, doc, _ = run(tmp_path, "signature", 1, mapping=mapping, name="kept", keep_lead_in=True)
    assert "lead_in" not in doc and doc["not_placed"]["before"] == [] and doc["path"][0][0] == 0
    assert res["summary_text"].startswith("1마디 시작 = 원곡") and doc["inputs"]["keep_lead_in"] is True
    assert doc["not_placed"]["after"] == [10] and "시그니처 판정만 끈다. 끝마디 처리는 바뀌지 않는다" in res["summary_text"]
    with pytest.raises(server.EarError) as e:
        run(tmp_path, "signature", 1, name="wrong", keep_lead_in="yes")
    assert e.value.code == "BAD_ARGUMENT" and "keep_lead_in" in e.value.message


def test_only_a_bar_set_aside_by_its_shape_is_named(tmp_path):
    """Not a silent bar, not one that a given segment placed, and nothing with a line asked for."""
    for name, head, kw in (("silent", "empty", {}), ("line", "signature", {"mapping": "linear"}),
                           ("segment", "signature", {"segments": [{"render_from_sec": 0.0, "render_to_sec": 10.0}]})):
        res, doc, _ = run(tmp_path, head, 1, name=name, **kw)
        assert "lead_in" not in doc and "keep_lead_in" not in res["summary_text"], name


@pytest.mark.parametrize("notes,why", [((SIGNATURE[0], (587.33, 1, 2), SIGNATURE[3]), "네 음 가운데 3개만 들린다"),
                                       ((*SIGNATURE, (440.0, 8, 2)), "시그니처에 없는 음이 더 들린다")], ids=["a_note_short", "a_note_more"])
def test_why_a_doubtful_bar_stays(tmp_path, notes, why):
    """It ends in a rest and matches the recording as badly as a signature, but the render does not show one: it stays, and the reply says why."""
    res, doc, _ = run(tmp_path, signature_bar(notes), 1)
    assert doc["not_placed"]["before"] == [] and doc["path"][0][0] == 0
    assert doc["lead_in"]["set_aside"] is False and doc["lead_in"]["measures"] == [1]
    assert why in doc["lead_in"]["text"] and "시그니처로 확인되지 않아 곡에 포함했다" in doc["lead_in"]["text"] and doc["lead_in"]["text"] in res["summary_text"]


def test_the_length_of_a_lead_in():
    """The rule of score_finalize: whole bars, at least the signature and a quarter; its unit follows the first tempo."""
    def bars(bpm, tpm=384, first=1):
        return align.lead_in_bars({"tempo_map": [{"tick": 0, "bpm": bpm}],
                                   "measures": [{"measure": first + i, "tick": i * tpm} for i in range(8)]})

    assert [bars(b) for b in (60, 84, 85, 120, 169)] == [1] * 5 and bars(170) == bars(200) == 2
    assert [bars(60, 144), bars(120, 144), bars(170, 144), bars(120, 288)] == [2, 2, 4, 1]
    assert bars(120, first=5) == 0
    assert align.lead_in_bars({"measures": [{"measure": 1, "start_sec": 0.0}]}) == 0


def test_the_line_is_as_before(tmp_path):
    res, doc, off = run(tmp_path, "signature", 1, mapping="linear")
    assert off.max() < 20 and "not_placed" not in doc and doc["path"][0][0] == 0 and "놓지 않았다" not in res["summary_text"]


def test_a_bar_in_a_given_segment_has_its_place(tmp_path):
    _, doc, _ = run(tmp_path, "empty", 1, segments=[{"render_from_sec": 0.0, "render_to_sec": 10.0}])
    assert doc["mapping_used"] == "segments" and (doc["not_placed"]["before"], doc["not_placed"]["after"]) == ([], [10])


def test_tools_that_read_the_table_are_told(tmp_path):
    res, doc, _ = run(tmp_path, "signature", 1)
    d = tmp_path / "r" / "in"
    args = (str(d / "r.wav"), str(d / "r.json"), str(d / "o.wav"), res["out_path"])
    whole = server.tool_chroma_compare(*args, out_dir=str(tmp_path / "a"))
    music = server.tool_chroma_compare(*args, from_measure=2, to_measure=9, out_dir=str(tmp_path / "b"))
    assert "1, 10마디는 정렬이 원곡에 놓지 않았다" in whole["summary_text"] and "놓지 않았다" not in music["summary_text"]
    assert align.align_doubts(doc, [1, 2, 3])["not_placed"] == [1] and "not_placed" not in align.align_doubts(doc, [2, 3])
