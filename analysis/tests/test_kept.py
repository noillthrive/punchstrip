"""What was kept from earlier calls never shows: a reply and the files it writes are those of a process that has just started, whatever was
asked before, by whom and in which order; a file that was replaced is read anew; and no more is kept than the bound (synthetic audio only)."""
from __future__ import annotations

import gc
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import types
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

import synth
from mabiear import chroma, io, keep, listen, melody, server, stereo
from test_stereo_measures import BAR, SR, lines, pair, song

RATE, TIMES, BARS = 44100, 4, 32                            # the song of 16 s four times: a late bar is far from the beginning
HURT = 5.0                                                  # the second of the damaged sample, in the only format that can hold one
KINDS = {"wav": dict(format="WAV", subtype="FLOAT"), "mp3": dict(format="MP3", subtype="MPEG_LAYER_III"), "ogg": dict(format="OGG", subtype="VORBIS")}
ANALYSIS = Path(__file__).resolve().parents[1]


def write(p: Path, x, kind: str, hurt: bool = False) -> Path:
    import librosa

    y = librosa.resample(np.asarray(x, np.float32), orig_sr=SR, target_sr=RATE, axis=0)
    if hurt:
        y[int(HURT * RATE), 0] = np.nan
    p.parent.mkdir(parents=True, exist_ok=True)
    with sf.SoundFile(str(p), "w", RATE, y.shape[1], **KINDS[kind]) as f:
        for i in range(0, len(y), 8192):                    # one large write breaks the Vorbis encoder
            f.write(y[i:i + 8192])
    return p


def sound(seed: int = 3):
    """Bars 3, 5 and 7 of every eight cancel; elsewhere the channels differ."""
    y = song(seed)
    one = pair(y, (3, 5, 7), right=0.8)[:int(8 * BAR * SR)]
    return np.concatenate([one] * TIMES)


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d = tmp_path_factory.mktemp("kept")
    x = sound()
    out = {k: str(write(d / "in" / f"song.{k}", x, k, hurt=k == "wav")) for k in KINDS}
    out["mono"] = str(synth.write_wav(d / "in" / "mono.wav", x[:, 0]))
    out["meta"] = str(synth.write_json(d / "in" / "mono.json", synth.meta_for(120, BARS, wav="mono.wav")))
    split = synth.meta_for(120, BARS, files=[dict(path="mono.wav", tracks=[1], parts="all")], split="track")
    out["split"] = str(synth.write_json(d / "in" / "split.json", {**split, "tracks": [dict(track=1, name="mono")]}))
    notes = [dict(tick=96 * (4 * b + k), len=88, pitch=p, vel=12, sounding_pitch=p, silent=False) for b in range(BARS) for k, p in enumerate((60, 64, 67, 72))]
    out["notes"] = str(synth.write_json(d / "in" / "notes.json", dict(track=1, part="melody", notes=notes)))
    out["align"] = server.tool_align(out["mono"], out["meta"], out["mono"], out_dir=str(d / "a"), name="m")["out_path"]
    return out


def _bars(b):
    return dict(from_measure=b, to_measure=b)


def _json(kw):
    return dict(out_json=str(Path(kw["out_dir"]) / "r.json"), overwrite=True)


GRID = (120, 0.0)
# How each tool that opens audio is asked about one bar b ...
OF_A_BAR = {
    "chroma_compare": lambda f, p, b, kw: server.tool_chroma_compare(f["mono"], f["meta"], p, f["align"], **_bars(b), **kw),
    "onset_compare": lambda f, p, b, kw: server.tool_onset_compare(f["mono"], f["meta"], p, f["align"], **_bars(b), **kw),
    "richness_compare": lambda f, p, b, kw: server.tool_richness_compare(f["mono"], f["meta"], p, f["align"], **_bars(b), **kw),
    "compare_renders": lambda f, p, b, kw: server.tool_compare_renders(f["mono"], f["meta"], p, f["meta"], **_bars(b), **kw),
    "balance": lambda f, p, b, kw: server.tool_balance(f["split"], mix_wav=p, **_bars(b), **kw),
    "loudness_compare": lambda f, p, b, kw: server.tool_loudness_compare(
        [dict(name="x", ours=[f["mono"]], original=[p])], f["meta"], f["align"], sections=[dict(name="s", **_bars(b))], **kw),
    "lead_check": lambda f, p, b, kw: server.tool_lead_check(p, f["notes"], bpm=120, first_downbeat_sec=0, **_bars(b), **kw),
    "lead_check, accompaniment": lambda f, p, b, kw: server.tool_lead_check(p, f["notes"], bpm=120, first_downbeat_sec=0, mode="accompaniment", **_bars(b), **kw),
    "stem_melody_notes, ridge": lambda f, p, b, kw: server.tool_stem_melody_notes(p, *GRID, method="ridge", from_sec=(b - 1) * BAR, to_sec=b * BAR, **_json(kw)),
    "excerpt_ab": lambda f, p, b, kw: server.tool_excerpt_ab(f["mono"], p, [b, b], align_json=f["align"], out_dir=kw["out_dir"], overwrite=True),
}
# ... or about the whole file, where b only shifts what does not depend on the file.
OF_THE_FILE = {
    "audio_info": lambda f, p, b, kw: server.tool_audio_info(p, save=True, **kw),
    "align": lambda f, p, b, kw: server.tool_align(f["mono"], f["meta"], p, search_sec=[0, 34 + b], **kw),
    "stem_drum_hits": lambda f, p, b, kw: server.tool_stem_drum_hits(p, 120, b * 0.01, **_json(kw)),
    "stem_bass_notes": lambda f, p, b, kw: server.tool_stem_bass_notes(p, 120, b * 0.01, **_json(kw)),
    "stem_melody_notes": lambda f, p, b, kw: server.tool_stem_melody_notes(p, 120, b * 0.01, **_json(kw)),
    "stem_chords": lambda f, p, b, kw: server.tool_stem_chords([p], 120, b * 0.01, **_json(kw)),
    "structure_repeats": lambda f, p, b, kw: server.tool_structure_repeats([p], 120, b * 0.01, min_run_measures=2, **_json(kw)),
    "phone_version": lambda f, p, b, kw: server.tool_phone_version(p, out=str(Path(kw["out_dir"]) / "phone.wav"), peak=b / 40, overwrite=True),
    "downbeat_check": lambda f, p, b, kw: server.tool_downbeat_check(p, 120, candidates=[0.0, b * 0.01, 0.5], **_json(kw)),
}
CALLS = {**OF_A_BAR, **OF_THE_FILE}
SLOW = {"stem_bass_notes", "stem_melody_notes"}             # pitch tracking of the whole file: their equality is asked of one lossy format


@pytest.fixture(autouse=True)
def still(monkeypatch):
    """No clock in a reply: then replies and files can be compared to the last byte."""
    monkeypatch.setattr(server, "_now", lambda: "now")
    monkeypatch.setattr(time, "perf_counter", lambda: 0.0)


def answer(tool, f, p, b, out: Path) -> list:
    return written(lambda kw: CALLS[tool](f, str(p), b, kw), out)


def written(call, out: Path) -> list:
    """[the reply, {file written: digest}]; the folder is emptied."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    res = call(dict(out_dir=str(out), name="r", overwrite=True))
    made = {q.name: hashlib.sha256(q.read_bytes()).hexdigest() for q in sorted(out.iterdir())}
    assert made
    return [json.loads(json.dumps(res).replace(json.dumps(str(out))[1:-1], "<out>")), made]


def anew(*args) -> list:
    """The answer when nothing was kept."""
    io.KEPT.clear()
    return answer(*args)


def no_store(paths, what, make):
    """In place of ``io.kept``: everything is worked out where it is needed. What the replies are measured against."""
    return make()


def test_every_tool_that_opens_audio_is_asked_here():
    names = {n[5:] for n in dir(server) if n.startswith("tool_")}
    assert {t.split(",")[0] for t in CALLS} == names - {"report", "vocal_agreement"}


# ---------------------------------------------------------------- the same reply

FRESH = """import json, sys, time
sys.path[:0] = [{tests!r}, {analysis!r}]
import test_kept as K
K.server._now = lambda: "now"; time.perf_counter = lambda: 0.0; K.io.kept = K.no_store
f, out, asks = json.loads(sys.stdin.read())
print("@@" + json.dumps([K.anew(t, f, p, b, K.Path(out)) for t, p, b in asks]))
"""


@pytest.mark.parametrize("kind", KINDS)
def test_replies_do_not_depend_on_what_was_asked_before(files, tmp_path, kind):
    tools = [t for t in CALLS if t not in SLOW or kind == "mp3"]
    asks = [[t, files[kind], b] for t in tools for b in ((29,) if t in OF_THE_FILE else (29, 5))]
    out = tmp_path / "out"
    code = FRESH.format(tests=str(ANALYSIS / "tests"), analysis=str(ANALYSIS))
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([sys.executable, "-B", "-W", "ignore", "-c", code], input=json.dumps([files, str(out), asks]), capture_output=True, text=True,
                       encoding="utf-8", cwd=tmp_path, env=env)
    assert p.returncode == 0, p.stderr[-2000:]
    fresh = json.loads(p.stdout.split("@@")[1])
    order = np.random.default_rng(7).permutation(len(asks)).tolist()
    io.KEPT.clear()
    for name, one in (("in another order, nothing kept before", order), ("the other way round, all of it asked before", order[::-1])):
        for i in one:
            t, q, b = asks[i]
            assert answer(t, files, q, b, out) == fresh[i], (name, t, b)
    warned = [str(a[0]) for (t, _, b), a in zip(asks, fresh) if t == "chroma_compare" and b == 29]
    assert "좌우 상쇄" in warned[0] and ("손상된 샘플" in warned[0]) == (kind == "wav")


TIGHT, NONE = (6 << 20, 100 << 10, 50 << 10), (0, 0, 1 << 10)


@pytest.mark.parametrize("kind, room", [("wav", TIGHT), ("mp3", TIGHT), ("mp3", NONE)],
                         ids=["wav, too small for all", "mp3, too small for all", "mp3, nothing fits"])
def test_replies_are_the_same_when_not_everything_fits(files, tmp_path, monkeypatch, kind, room):
    asks = [(t, files[kind], 29) for t in OF_A_BAR]
    want = [anew(t, files, p, b, tmp_path / "out") for t, p, b in asks]
    io.KEPT.clear()
    small = keep.Kept(*room)
    monkeypatch.setattr(io, "KEPT", small)
    for _ in range(2):
        for (t, p, b), w in zip(asks, want):
            assert answer(t, files, p, b, tmp_path / "out") == w, (t, b)
            assert small.bytes() <= sum(room[:2])


@pytest.mark.parametrize("same", [True, False], ids=["one file", "several files"])
def test_calls_at_once(files, tmp_path, same):
    tools = ["chroma_compare", "richness_compare", "lead_check, accompaniment", "excerpt_ab", "downbeat_check", "audio_info", "loudness_compare"]
    asks = [(t, files["mp3" if same else list(KINDS)[i % 3]], 29 - i % 2) for i, t in enumerate(tools * 2)]
    want = [anew(t, files, p, b, tmp_path / "out") for t, p, b in asks]
    for _ in range(2):
        io.KEPT.clear()
        with ThreadPoolExecutor(4) as ex:
            got = list(ex.map(lambda x: answer(x[1][0], files, *x[1][1:], tmp_path / f"o{x[0]}"), enumerate(asks)))
        assert [g == w for g, w in zip(got, want)] == [True] * len(asks)


@pytest.mark.parametrize("tool", ["chroma_compare", "phone_version"])
def test_the_warnings_name_the_file_as_the_caller_does(files, tmp_path, tool):
    """The second call is given another spelling of the path; what was kept was noted under the first."""
    if os.name != "nt":
        pytest.skip("names in other letters are other files here")
    p = Path(files["wav"])
    anew(tool, files, p, 29, tmp_path / "out")
    q = p.with_name("SONG.WAV")
    second = answer(tool, files, q, 29, tmp_path / "out")
    assert second == anew(tool, files, q, 29, tmp_path / "out")
    assert any("SONG.WAV" in x for x in lines(second[0], "손상된 샘플")) and "song.wav" not in json.dumps(second)


# One file in two places of a call, p and q being two spellings of its path.
IN_TWO_PLACES = {
    "loudness_compare, original": lambda f, p, q, kw: server.tool_loudness_compare(
        [dict(name="x", ours=[f["mono"]], original=[p])], f["meta"], f["align"], original_mix=q, sections=[dict(name="s", **_bars(5))], **kw),
    "loudness_compare, ours": lambda f, p, q, kw: server.tool_loudness_compare(
        [dict(name="x", ours=[p], original=[f["mono"]])], f["meta"], f["align"], ours_mix=q, sections=[dict(name="s", **_bars(5))], **kw),
    "chroma_compare": lambda f, p, q, kw: server.tool_chroma_compare(p, f["meta"], q, f["align"], **_bars(5), **kw),
    "onset_compare": lambda f, p, q, kw: server.tool_onset_compare(p, f["meta"], q, f["align"], **_bars(5), **kw),
    "richness_compare": lambda f, p, q, kw: server.tool_richness_compare(p, f["meta"], q, f["align"], **_bars(5), **kw),
    "compare_renders": lambda f, p, q, kw: server.tool_compare_renders(p, f["meta"], q, f["meta"], **_bars(5), **kw),
    "excerpt_ab": lambda f, p, q, kw: server.tool_excerpt_ab(p, q, [5, 5], align_json=f["align"], out_dir=kw["out_dir"], overwrite=True),
    "stem_chords, bass": lambda f, p, q, kw: server.tool_stem_chords([p], 120, 0.0, bass_stem_path=q, **_json(kw)),
    "stem_chords, twice": lambda f, p, q, kw: server.tool_stem_chords([p, q], 120, 0.0, **_json(kw)),
    "structure_repeats": lambda f, p, q, kw: server.tool_structure_repeats([p, q], 120, 0.0, min_run_measures=2, **_json(kw)),
}


@pytest.mark.parametrize("tool", IN_TWO_PLACES)
def test_a_file_under_two_spellings_is_named_as_without_a_store(files, tmp_path, monkeypatch, tool):
    """The first call, the second one and one after the same call with the spellings changed over."""
    if os.name != "nt":
        pytest.skip("names in other letters are other files here")
    one, two = files["wav"], str(Path(files["wav"]).with_name("SONG.WAV"))

    def ask(p, q):
        try:
            return written(lambda kw: IN_TWO_PLACES[tool](files, p, q, kw), tmp_path / "out")
        except io.EarError as e:
            return [e.code, str(e)]
    with monkeypatch.context() as m:
        m.setattr(io, "kept", no_store)
        want = {(p, q): ask(p, q) for p, q in ((one, two), (two, one))}
    for p, q in want:
        io.KEPT.clear()
        assert [ask(p, q) == want[p, q], ask(p, q) == want[p, q], ask(q, p) == want[q, p], ask(p, q) == want[p, q]] == [True] * 4
        if tool.startswith("loudness"):
            hurt = [x for x in lines(want[p, q][0], "손상된 샘플") if Path(p).name in x or Path(q).name in x]
            assert hurt and all(Path(p).name in x and Path(q).name not in x for x in hurt)                     # by the first of the two


# ---------------------------------------------------------------- the file as it is now

def _longer(p, kind):
    write(p, np.concatenate([sound(4), pair(song(5))]), kind)


def _new_time(p, kind):
    write(p, sound(4), kind)


def _moved_there(p, kind):
    write(p.with_name(f"new.{kind}"), sound(4), kind)
    os.replace(p.with_name(f"new.{kind}"), p)


def _same_size_and_time(p, kind):
    """As a copy that keeps the time of its source leaves it."""
    old, new = p.stat(), write(p.with_name(f"new.{kind}"), sound(4), kind)
    assert new.stat().st_size == old.st_size
    os.utime(new, ns=(old.st_atime_ns, old.st_mtime_ns))
    shutil.copy2(new, p)
    now = p.stat()
    assert (now.st_size, now.st_mtime_ns) == (old.st_size, old.st_mtime_ns)
    if io._change_time(str(p)) == 0:
        pytest.skip("this drive keeps no time of change")


@pytest.mark.parametrize("kind, change", [("wav", _longer), ("mp3", _longer), ("wav", _new_time), ("ogg", _new_time), ("mp3", _moved_there),
                                          ("wav", _same_size_and_time)])
def test_a_replaced_file_is_read_anew(files, tmp_path, kind, change):
    tools = ["audio_info", "chroma_compare", "lead_check, accompaniment", "excerpt_ab", "downbeat_check", "loudness_compare", "phone_version", "stem_drum_hits"]
    p = write(tmp_path / "in" / f"x.{kind}", sound(), kind)
    before = [anew(t, files, p, 29, tmp_path / "out") for t in tools]
    [answer(t, files, p, 29, tmp_path / "out") for t in tools]
    change(p, kind)
    after = [answer(t, files, p, 29, tmp_path / "out") for t in tools]
    assert after == [anew(t, files, p, 29, tmp_path / "out") for t in tools]
    assert all(a != b for a, b in zip(after, before))


@pytest.mark.parametrize("load", [lambda p, a: io.load_mono(p, RATE, a, 0.5)[0], lambda p, a: io.load_mono(p, SR, a, 0.5)[0],
                                  lambda p, a: chroma.for_file(p, a, 0.5).times], ids=["samples", "resampled", "chroma"])
def test_ranges_less_than_a_tenth_of_a_millisecond_apart(files, load):
    p = Path(files["mp3"])
    at = [1.0, 1.00004, 1.00002, 1.0]
    io.KEPT.clear()
    got = [load(p, a) for a in at]
    for a, x in zip(at, got):
        io.KEPT.clear()
        assert np.array_equal(load(p, a), x), a
    assert not np.array_equal(got[0], got[1]) and np.array_equal(got[0], got[3])


# ---------------------------------------------------------------- what is paid once

class Reads:
    """What is read of one file while it is patched in: how many frames, how often from the beginning, and the first frame of all; and how
    often the two-channel measure surveys a whole file."""

    def __init__(self, monkeypatch, name: str):
        self.clear()
        read, seek, survey, at = sf.SoundFile.read, sf.SoundFile.seek, stereo._Frames.survey, {}

        def count_seek(f, frames, whence=0):
            if whence == 0:                                 # otherwise it only asks where it is
                at[id(f)] = frames
            return seek(f, frames, whence)

        def count_read(f, *a, **kw):
            here = at.get(id(f), 0)
            x = read(f, *a, **kw)
            if Path(f.name).name == name and len(x):
                self.begun += here == 0
                self.first = min(self.first, here)
                self.frames += len(x)
            at[id(f)] = here + len(x)
            return x

        def count_survey(*a):
            self.surveys += 1
            return survey(*a)

        monkeypatch.setattr(sf.SoundFile, "seek", count_seek)
        monkeypatch.setattr(sf.SoundFile, "read", count_read)
        monkeypatch.setattr(stereo._Frames, "survey", count_survey)
        init = sf.SoundFile.__init__
        monkeypatch.setattr(sf.SoundFile, "__init__", lambda f, *a, **kw: (at.pop(id(f), None), init(f, *a, **kw))[1])

    def clear(self):
        self.frames = self.begun = self.surveys = 0
        self.first = 1 << 62


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("tool", OF_A_BAR)
def test_another_bar_of_the_same_file_is_not_the_whole_file_again(files, tmp_path, monkeypatch, tool, kind):
    count, frames = Reads(monkeypatch, f"song.{kind}"), io.probe(Path(files[kind]))["frames"]
    anew(tool, files, files[kind], 5, tmp_path / "out")
    assert count.frames >= frames and count.begun                                       # the counters see the first call
    count.clear()
    answer(tool, files, files[kind], 29, tmp_path / "out")
    assert (count.surveys, count.begun) == (0, 0) and count.first > frames / 4           # what it reads lies around bar 29 of 32


def test_the_header_of_a_file_is_read_once(files, monkeypatch):
    read, was = [], sf.info
    monkeypatch.setattr(sf, "info", lambda *a, **kw: read.append(a) or was(*a, **kw))
    io.KEPT.clear()
    p = Path(files["ogg"])
    first = io.probe(p)
    first["frames"] = 0                                     # what a caller does with its answer is not seen by the next one
    assert io.probe(p)["frames"] > 0 and len(read) == 1


@pytest.mark.parametrize("measure", [listen.phone_loss, lambda p: stereo.open_block(p, 45, 98)], ids=["phone version", "seconds of a stem"])
@pytest.mark.parametrize("kind", KINDS)
def test_what_a_whole_file_loses_in_the_average_is_measured_once(files, monkeypatch, measure, kind):
    p = Path(files[kind])
    io.KEPT.clear()
    first = measure(p)
    want = json.dumps(first)
    first["signals"].clear()                                # what a caller does with its block is not seen by the next one
    count = Reads(monkeypatch, p.name)
    assert json.dumps(measure(p)) == want and "signals" in want and count.frames == 0


@pytest.mark.parametrize("kind", KINDS)
def test_the_power_of_a_measure_is_taken_once(files, monkeypatch, kind):
    p, bars = Path(files[kind]), [(b + 1, b * BAR, (b + 1) * BAR) for b in range(BARS)]
    io.KEPT.clear()
    first = stereo.level([p], bars)
    count = Reads(monkeypatch, p.name)
    assert stereo.level([p], bars) == first and first["measures_total"] >= 11 and count.frames == 0
    shifted = [(m, a + 0.25, b + 0.25) for m, a, b in bars[:-1]]
    got = stereo.level([p], shifted)
    io.KEPT.clear()
    assert count.frames > 0 and got == stereo.level([p], shifted) != first


def test_the_spectrum_of_a_stem_is_worked_out_once(files, tmp_path, monkeypatch):
    ridge, made, cqt = "stem_melody_notes, ridge", [], melody._cqt
    monkeypatch.setattr(melody, "_cqt", lambda y, sr: made.append(1) or cqt(y, sr))
    first = anew(ridge, files, files["mp3"], 5, tmp_path / "out")
    answer(ridge, files, files["mp3"], 29, tmp_path / "out")
    assert made == [1] and answer(ridge, files, files["mp3"], 5, tmp_path / "out") == first and made == [1]
    p = Path(files["mp3"])
    y = io.load_mono(p, sr=melody.SR)[0]
    one, other = (melody.track(y, melody.SR, 45, 86, "salience", {"whiten": w}, p)["band"] for w in (0.5, 1.0))
    assert made == [1, 1] and not np.array_equal(one, other)                            # whitened in another way it is another one


@pytest.mark.parametrize("kind", ["mp3", "ogg"])
def test_later_and_later_parts_do_not_each_cost_a_decode_from_the_beginning(files, monkeypatch, kind):
    p = Path(files[kind])
    whole = sf.read(str(p), dtype="float32", always_2d=True)[0]
    io.KEPT.clear()
    count = Reads(monkeypatch, p.name)
    io.read_part(p, 0, 10)
    assert count.begun == 1 and count.frames < len(whole) / 4                            # the first one reads no further than it has to
    for a in range(io.BLOCK, len(whole), io.BLOCK):
        assert np.array_equal(io.read_part(p, a, a + 10), whole[a:a + 10]), a
    assert len(whole) > 10 * io.BLOCK and count.begun <= 4


@pytest.mark.parametrize("kind", ["mp3", "ogg"])
def test_a_seek_counts_only_where_it_gives_the_samples_of_one_decode(files, monkeypatch, kind):
    p = Path(files[kind])
    whole = sf.read(str(p), dtype="float32", always_2d=True)[0]
    n, late = len(whole), [(7 * io.BLOCK + 50, 8 * io.BLOCK + 90), (len(whole) - 700, len(whole)), (4 * io.BLOCK, 4 * io.BLOCK + 1)]
    monkeypatch.setattr(io, "KEPT", keep.Kept())

    def right():
        for a, b in late:
            assert np.array_equal(io.read_part(p, a, b), whole[a:b])
        with io.parts_kept():
            for a, b in [*late, (0, 10), *late[::-1], (n - 10, n + 10)]:
                assert np.array_equal(io.read_part(p, a, b), whole[a:b]), (a, b)

    right()                                                 # leaves the fingerprints
    count = Reads(monkeypatch, p.name)
    io.read_part(p, *late[0])
    assert count.begun == 0
    key = "prints", io.identity(p)
    prints = io.KEPT.get(key)[1]
    assert len(prints) == -(-n // io.BLOCK)
    io.KEPT.put(key, (*prints[:7], b"something else", *prints[8:]))
    right()                                                 # one piece is not what it was: from the beginning again
    count.clear()
    io.read_part(p, *late[2])
    assert count.begun == 1 and io.KEPT.get(("no seeking", io.identity(p)))[0]


def test_a_decoder_without_a_run_up_is_found_out(tmp_path, monkeypatch):
    """Quiet clean tones in an MP3: the first samples after a seek are others."""
    p = write(tmp_path / "in" / "x.mp3", np.concatenate([pair(song())] * 3), "mp3")
    whole = sf.read(str(p), dtype="float32", always_2d=True)[0]
    monkeypatch.setattr(io, "RUN_UP", 0)
    io.read_audio(p)
    for a in range(io.BLOCK, len(whole) - 5000, io.BLOCK):
        assert np.array_equal(io.read_part(p, a, a + 5000), whole[a:a + 5000]), a


# ---------------------------------------------------------------- the bound

def taken(store) -> int:
    """The bytes of every object that is in memory because of the store, found by walking from it; nothing of what the store says of itself."""
    seen, todo, total = set(), [vars(store)], 0
    while todo:
        x = todo.pop()
        if id(x) in seen or isinstance(x, (type, types.ModuleType)):
            continue
        seen.add(id(x))
        total += sys.getsizeof(x)                           # of an array its data too, unless they are another one's
        todo += [x.base] if isinstance(x, np.ndarray) and x.base is not None else gc.get_referents(x)
    return total


def long_key(i: int) -> tuple:
    """As ``io.kept`` makes them for a file deep in the folders, its path a string of its own every time. One letter such as the
    clef makes Python take four bytes for every letter of a string."""
    path = "c:\\𝄞" + "\\가나다라마바사아자" * 90 + f"\\{i}.wav"
    how = RATE, 10 ** 7 + i, ((None, False, 2, 1.0), (10 ** 6 + i, True, 2, -1.0))
    return "survey", 45.0 + i, 98.0, 6.0, how, (path, 10 ** 9 + i, 10 ** 18 + i, 10 ** 16 + i, 10 ** 17 + i)


@pytest.mark.parametrize("key", [long_key, lambda i: ("x", i)], ids=["long keys", "short keys"])
def test_what_the_store_holds_never_takes_more_than_the_bound(key):
    room, small_room = 1 << 20, 1 << 18
    kept, rng = keep.Kept(room=room, small_room=small_room, small=1 << 14), np.random.default_rng(1)
    big = np.zeros(1 << 20, np.float32)
    make = [lambda n: 1.5, lambda n: np.zeros(n % 90, np.float32), lambda n: (np.zeros(n, np.float32), big[:n // 8]),
            lambda n: tuple((k, float(k)) for k in range(n % 200)), lambda n: chroma.Silence(np.zeros(n, np.float32), SR), lambda n: "x" * (n % 9000)]
    most = 0
    for i in range(1500):
        kept.put(key(int(rng.integers(0, 900))), make[int(rng.integers(0, len(make)))](int(rng.integers(1, 1 << 15))))
        if i % 5 == 0:
            most = max(most, taken(kept))
            assert most <= room + small_room and kept.bytes() <= room + small_room
    assert most > 0.6 * (room + small_room) and min(map(len, kept.rows.values())) > 2      # the rooms were full


def test_an_order_that_had_grown_does_not_stay_in_memory():
    small_room = 1 << 20
    kept = keep.Kept(room=0, small_room=small_room, small=1 << 18)
    for i in range(4000):
        kept.put(("t", i), 1.5)
    many = len(kept.rows[True])
    for i in range(8):                                      # four of these fill the room
        kept.put(("a", i), np.zeros(260_000, np.uint8))
        assert taken(kept) <= small_room
    assert many > 1000 and len(kept.rows[True]) == 4


def test_many_short_ranges_of_a_file_deep_in_the_folders_stay_within_the_bound(files, monkeypatch):
    real, room, small_room = io._norm, 2 << 20, 1 << 20
    monkeypatch.setattr(io, "_norm", lambda p: real(p) + "\\𝄞가나" * 220)
    store = keep.Kept(room=room, small_room=small_room, small=1 << 17)
    monkeypatch.setattr(io, "KEPT", store)
    p = Path(files["wav"])
    for i in range(1200):
        io.load_mono(p, RATE, i * 0.01, 1.0 if i % 40 == 0 else 0.002)
        if i % 100 == 99:
            assert taken(store) <= room + small_room
    assert len(store.rows[True]) > 100 and len(store.rows[False]) > 5


def test_the_one_not_used_for_longest_goes_first_and_a_large_one_pushes_out_no_small_ones():
    kept = keep.Kept(room=30000, small_room=30000, small=5000)
    a = np.zeros(8000, np.uint8)
    for k in "abc":
        kept.put((k,), a.copy())
    kept.put(("little",), 1.5)
    assert kept.get(("a",))[0]
    kept.put(("d",), a.copy())
    assert [kept.get((k,))[0] for k in ("a", "b", "c", "d", "little")] == [True, False, True, True, True]
    whole = np.zeros(40000, np.uint8)
    assert kept.put(("a",), whole) is whole                 # does not fit: given back, not kept, and the old value is gone
    assert not kept.get(("a",))[0] and kept.get(("c",))[0]


def test_what_is_kept_cannot_be_changed():
    kept = keep.Kept()
    got = kept.put(("x",), (np.arange(5), chroma.Silence(np.ones(5000, np.float32), SR)))
    for x in (got[0], got[1].silent, got[1].times):
        with pytest.raises(ValueError):
            x[0] = 1
    for x in ([1], {"a": 1}, (1, [2])):
        with pytest.raises(TypeError):
            kept.put(("y",), x)
    io.KEPT.clear()


def test_the_store_of_the_server_is_bounded():
    assert type(io.KEPT) is keep.Kept and io.KEPT.room == {False: 224 << 20, True: 32 << 20}
