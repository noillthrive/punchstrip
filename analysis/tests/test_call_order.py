"""Tool calls run in the order they were received, whatever the worker threads do: a client that sends calls together, one
reading what the one before it writes, gets what a client that waits for each reply gets."""
from __future__ import annotations

import asyncio
import json
import os
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import synth
import test_stdio
from mabiear import server

CEG, ACE = ["C4", "E4", "G4"], ["A3", "C4", "E4"]
ANALYSIS = Path(__file__).resolve().parents[1]

# the server with worker threads that come late: the first one pauses just before it asks for the tool lock, as a busy PC
# can make it do; the calls after it are at the lock first
LATE = '''import runpy, sys, time
sys.path.insert(0, {root!r})
import mabiear.server as S
class Late:
    def __init__(self, lock): self.lock, self.waited = lock, False
    def __enter__(self):
        if not self.waited:
            self.waited = True; time.sleep({sec})
        return self.lock.__enter__()
    def __exit__(self, *e): return self.lock.__exit__(*e)
S._tool_lock = Late(S._tool_lock)
sys.argv[0] = {run!r}
runpy.run_path(sys.argv[0], run_name="__main__")
'''


@pytest.fixture
def late_threads(tmp_path, monkeypatch):
    start = tmp_path / "late.py"
    start.write_text(LATE.format(root=str(ANALYSIS), sec=0.3, run=str(ANALYSIS / "run_ear.py")), encoding="utf-8")
    monkeypatch.setattr(test_stdio, "RUN_EAR", start)


def test_a_call_that_reads_what_the_call_before_it_writes(tmp_path, late_threads):
    """The chain a client sends at once: every link reads a file of the link before."""
    wav = synth.write_wav(tmp_path / "in" / "a.wav", synth.song([CEG, ACE], 120))
    one, two = tmp_path / "out" / "one.wav", tmp_path / "out" / "two.wav"
    res = test_stdio._serve(tmp_path, [
        {"name": "phone_version", "arguments": {"wav": str(wav), "out": str(one)}},
        {"name": "phone_version", "arguments": {"wav": str(one), "out": str(two)}},
        {"name": "audio_info", "arguments": {"path": str(two)}}])
    assert [res[i][1].get("error") for i in (1, 2, 3)] == [None] * 3, res


def test_align_and_its_readers_sent_together(tmp_path, late_threads):
    orig = synth.write_wav(tmp_path / "in" / "orig.wav", synth.song([CEG, ACE], 120, lead=1.5, tail=1.0))
    rend = synth.write_wav(tmp_path / "in" / "render.wav", synth.song([CEG, ACE], 126, tail=1.0))
    meta = synth.write_json(tmp_path / "in" / "render.json", synth.meta_for(126, 2, wav=str(rend)))
    base = {"render_wav": str(rend), "render_meta": str(meta), "original_audio": str(orig)}
    read = {**base, "align_json": str(tmp_path / "out" / "render_align.json")}
    res = test_stdio._serve(tmp_path, [{"name": "align", "arguments": base}, {"name": "chroma_compare", "arguments": read},
                                       {"name": "report", "arguments": {"chroma_json": str(tmp_path / "out" / "render_chroma.json")}}])
    assert [res[i][1].get("error") for i in (1, 2, 3)] == [None] * 3, res


class _Jitter:
    """A tool lock that every thread reaches after a pause of its own."""

    def __init__(self):
        self.lock, self.rng = threading.Lock(), random.Random(1)

    def __enter__(self):
        time.sleep(self.rng.random() * 0.01)
        return self.lock.__enter__()

    def __exit__(self, *e):
        return self.lock.__exit__(*e)


@pytest.fixture
def seen(monkeypatch):
    """The names of the audio_info calls that ran, in the order they ran; "bad" fails, "slow" takes a while."""
    ran = []

    def fake(path, save=False, out_dir=None, name=None, overwrite=False):
        ran.append(name)
        if name == "slow":
            time.sleep(0.3)
        if name == "bad":
            raise RuntimeError("made to fail")
        return {"summary": {"name": name}}

    monkeypatch.setattr(server, "tool_audio_info", fake)
    monkeypatch.setattr(server, "_tool_lock", _Jitter())
    return ran


def _gather(names, act=None):
    async def go():
        srv = server.build_server()
        tasks = [asyncio.ensure_future(srv.call_tool("audio_info", {"path": "C:/x.wav", "name": n})) for n in names]
        if act:
            await act(tasks)
        return await asyncio.gather(*tasks, return_exceptions=True)

    return asyncio.run(asyncio.wait_for(go(), 60))


def test_more_calls_than_worker_threads_keep_their_order(seen):
    names = [f"n{i}" for i in range(60)]
    res = _gather(names)
    assert seen == names
    assert [json.loads(x.content[0].text)["summary"]["name"] for x in res] == names


def test_a_failed_call_gives_its_turn_up(seen):
    res = _gather(["a", "bad", "b", "bad", "c"])
    assert seen == ["a", "bad", "b", "bad", "c"]
    assert [x.is_error for x in res] == [False, True, False, True, False]


def test_cancelled_calls_give_their_turn_up(seen):
    """One is cancelled while it runs, two while they wait: the rest run, in order, and the running one is not overtaken."""
    async def act(tasks):
        while not seen:
            await asyncio.sleep(0.005)
        for i in (0, 1, 3):
            tasks[i].cancel()

    res = _gather(["slow", "gone1", "b", "gone2", "c"], act)
    assert seen == ["slow", "b", "c"]
    assert [isinstance(x, asyncio.CancelledError) for x in res] == [True, True, False, True, False]


def test_a_client_that_cancels_is_not_waited_for(tmp_path, late_threads):
    """Over the pipe: the running call and a waiting one are cancelled, an unknown tool and a refused argument stand in the
    queue; every other call is answered and the process ends by itself."""
    wav = synth.write_wav(tmp_path / "in" / "a.wav", synth.song([CEG, ACE], 120))
    proc = subprocess.Popen([sys.executable, "-I", "-X", "utf8", str(test_stdio.RUN_EAR), "--out-dir", str(tmp_path / "out"),
                             "--log", str(tmp_path / "ear.log")],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=dict(os.environ))
    call = lambda i, tool, **a: {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": tool, "arguments": a}}  # noqa: E731
    cancel = lambda i: {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": i}}                     # noqa: E731
    msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            call(1, "audio_info", path=str(wav)), call(2, "audio_info", path=str(wav), save=True, name="never"),
            call(3, "no_such_tool"), call(4, "audio_info", path=5), call(5, "audio_info", path=str(wav), save=True, name="kept"),
            cancel(1), cancel(2), call(6, "audio_info", path=str(tmp_path / "out" / "kept_info.json"))]
    try:
        rest, err = proc.communicate(b"".join((json.dumps(m) + "\n").encode() for m in msgs), timeout=60)
    finally:
        proc.kill()
    got = {m["id"]: json.loads(m["result"]["content"][0]["text"]).get("error") for m in map(json.loads, rest.splitlines()) if m.get("id")}
    # call 6 finds the file call 5 wrote (and says that it is not sound)
    assert {i: got.get(i) for i in (3, 4, 5, 6)} == {3: "BAD_ARGUMENT", 4: "BAD_ARGUMENT", 5: None, 6: "AUDIO_READ_FAILED"}, (got, err[-500:])
    assert proc.returncode == 0 and [p.name for p in (tmp_path / "out").iterdir()] == ["kept_info.json"]
