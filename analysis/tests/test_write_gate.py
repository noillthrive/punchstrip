"""The write gate (PROJECT_FILE_NOT_USED) covers every tool this server registers.

While a 0.7 project file is found near the starting folder and not in use, every tool that writes a file must answer
PROJECT_FILE_NOT_USED and create nothing anywhere; tools that only read keep working. This test walks the *registered*
MCP tool list: a tool added later without a case here fails `test_every_registered_tool_has_a_case`, and a writer that
bypasses io's gate fails the gate-on run. Each case is also run with the gate off, which proves its arguments would
otherwise succeed (and, for a writer, write).

A second, static test keeps every file write of the package inside io's primitives, which call io.write_gate first.
"""
from __future__ import annotations

import ast
import asyncio
import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest

import synth
from mabiear import CACHE_DIR, io, server

PKG = Path(io.__file__).resolve().parent

CEG = ["C4", "E4", "G4"]
ACE = ["A3", "C4", "E4"]
PHRASE = [(0, 1, 67), (1, 1, 69), (2, 1, 71), (3, 1, 72), (4, 2, 71), (6, 2, 69), (8, 1, 67), (9, 1, 64),
          (10, 2, 67), (12, 4, 64)]


def _notes_json(path: Path) -> Path:
    ns = [{"tick": int(s * 96), "pos": None, "len": int(ln * 96), "pitch": p + 12, "vel": 12,
           "sounding_pitch": p + 12, "silent": False} for s, ln, p in PHRASE]
    return synth.write_json(path, {"track": 1, "part": "melody", "notes": ns})


def _tools() -> dict:
    mcp = server.build_server()
    tools = asyncio.run(_maybe_await(mcp.list_tools()))
    return mcp, sorted(t.name for t in tools)


async def _maybe_await(x):
    return await x if asyncio.iscoroutine(x) else x


def _call(mcp, name: str, args: dict) -> dict:
    res = asyncio.run(mcp.call_tool(name, args))
    return json.loads(res.content[0].text)


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """Inputs for one successful call of every tool. Prerequisite JSON (align, chroma, onset) is made with the gate
    off, in the folder `pre`."""
    base = tmp_path_factory.mktemp("gate")
    d = base / "in"
    f = {"base": base}
    f["orig"] = synth.write_wav(d / "orig.wav", synth.song([CEG, ACE], 120, lead=1.5, tail=1.0))
    f["render"] = synth.write_wav(d / "render.wav", synth.song([CEG, ACE], 126, tail=1.0))
    f["meta"] = synth.write_json(d / "render.json", synth.meta_for(126, 2, wav=str(f["render"])))
    f["b"] = synth.write_wav(d / "b.wav", synth.song([CEG, ["A3", "C4"]], 126, tail=1.0))
    f["b_meta"] = synth.write_json(d / "b.json", synth.meta_for(126, 2, wav=str(f["b"])))
    p1 = synth.write_wav(d / "part1.wav", synth.song([CEG, ACE], 120))
    p2 = synth.write_wav(d / "part2.wav", synth.song([["A4"], ["G4"]], 120) * 0.05)
    split = synth.meta_for(120, 2, files=[{"path": str(p1), "tracks": [1], "parts": "all"},
                                          {"path": str(p2), "tracks": [2], "parts": "all"}], split="track")
    split["tracks"] = [{"track": 1, "name": "Chords"}, {"track": 2, "name": "Quiet"}]
    f["split"] = synth.write_json(d / "split.json", split)
    f["drums"] = synth.write_wav(d / "drums.wav", synth.drum_stem(measures=4)[0], sr=synth.DRUM_SR)
    f["bass"] = synth.write_wav(d / "bass.wav", synth.bass_stem([(0, 2, 36), (2, 2, 43), (4, 4, 41)]))
    f["voice"] = synth.write_wav(d / "voice.wav", synth.vocal_stem(PHRASE))
    f["notes"] = _notes_json(d / "notes.json")
    rows = [(0.5 + s * 0.5 + 0.01, 0.5 + (s + ln * 0.9) * 0.5, p + 0.03) for s, ln, p in PHRASE]
    f["csv"] = d / "vocals.csv"
    f["csv"].write_text("onset,offset,pitch\n" + "".join(f"{a:.3f},{b:.3f},{p:.3f}\n" for a, b, p in rows),
                        encoding="utf-8")
    pre = base / "pre"
    al = server.tool_align(str(f["render"]), str(f["meta"]), str(f["orig"]), out_dir=str(pre))
    f["align"] = Path(al["out_path"])
    f["chroma"] = Path(server.tool_chroma_compare(str(f["render"]), str(f["meta"]), str(f["orig"]), str(f["align"]),
                                                  out_dir=str(pre))["out_path"])
    f["onset"] = Path(server.tool_onset_compare(str(f["render"]), str(f["meta"]), str(f["orig"]), str(f["align"]),
                                                out_dir=str(pre))["out_path"])
    return f


def S(p) -> str:
    return str(p)


# tool -> [(case label, writes?, args(files, out) -> dict)]. `out` is a fresh folder per run (gate on / gate off).
CASES: dict[str, list] = {
    "audio_info": [
        ("read", False, lambda f, o: {"path": S(f["orig"])}),
        ("save", True, lambda f, o: {"path": S(f["orig"]), "save": True, "out_dir": S(o)}),
        ("save default folder", True, lambda f, o: {"path": S(f["render"]), "save": True, "name": "dflt_" + o.name}),
    ],
    "align": [("write", True, lambda f, o: {"render_wav": S(f["render"]), "render_meta": S(f["meta"]),
                                            "original_audio": S(f["orig"]), "out_dir": S(o)})],
    "chroma_compare": [("write", True, lambda f, o: {"render_wav": S(f["render"]), "render_meta": S(f["meta"]),
                                                     "original_audio": S(f["orig"]), "align_json": S(f["align"]),
                                                     "out_dir": S(o)})],
    "onset_compare": [("write", True, lambda f, o: {"render_wav": S(f["render"]), "render_meta": S(f["meta"]),
                                                    "original_audio": S(f["orig"]), "align_json": S(f["align"]),
                                                    "out_dir": S(o)})],
    "richness_compare": [("write", True, lambda f, o: {"render_wav": S(f["render"]), "render_meta": S(f["meta"]),
                                                       "original_audio": S(f["orig"]), "align_json": S(f["align"]),
                                                       "out_dir": S(o)})],
    "balance": [("write", True, lambda f, o: {"render_meta": S(f["split"]), "out_dir": S(o)})],
    "loudness_compare": [("write", True, lambda f, o: {
        "pairs": [{"name": "chords", "ours": [1], "original": [S(f["orig"])]},
                  {"name": "quiet", "ours": [2], "original": [S(f["b"])]}],
        "render_meta": S(f["split"]), "align_json": S(f["align"]), "out_dir": S(o)})],
    "compare_renders": [("write", True, lambda f, o: {"a_wav": S(f["render"]), "a_meta": S(f["meta"]),
                                                      "b_wav": S(f["b"]), "b_meta": S(f["b_meta"]), "out_dir": S(o)})],
    "report": [
        ("out_dir", True, lambda f, o: {"align_json": S(f["align"]), "chroma_json": S(f["chroma"]),
                                        "onset_json": S(f["onset"]), "out_dir": S(o)}),
        ("out_path", True, lambda f, o: {"chroma_json": S(f["chroma"]), "out_path": S(o / "r.md")}),
    ],
    "stem_drum_hits": [
        ("read", False, lambda f, o: {"drum_stem_path": S(f["drums"]), "bpm": 120, "first_downbeat_sec": 0.5}),
        ("out_json", True, lambda f, o: {"drum_stem_path": S(f["drums"]), "bpm": 120, "first_downbeat_sec": 0.5,
                                         "out_json": S(o / "d.json")}),
    ],
    "stem_bass_notes": [
        ("read", False, lambda f, o: {"bass_stem_path": S(f["bass"]), "bpm": 120, "first_downbeat_sec": 0.5}),
        ("out_json", True, lambda f, o: {"bass_stem_path": S(f["bass"]), "bpm": 120, "first_downbeat_sec": 0.5,
                                         "out_json": S(o / "b.json")}),
    ],
    "stem_melody_notes": [
        ("read", False, lambda f, o: {"stem_path": S(f["voice"]), "bpm": 120, "first_downbeat_sec": 0.5,
                                      "method": "salience"}),
        ("out_json", True, lambda f, o: {"stem_path": S(f["voice"]), "bpm": 120, "first_downbeat_sec": 0.5,
                                         "method": "salience", "out_json": S(o / "m.json")}),
    ],
    "stem_chords": [
        ("read", False, lambda f, o: {"paths": [S(f["orig"])], "bpm": 120, "first_downbeat_sec": 1.5}),
        ("out_json", True, lambda f, o: {"paths": [S(f["orig"])], "bpm": 120, "first_downbeat_sec": 1.5,
                                         "out_json": S(o / "c.json")}),
    ],
    "structure_repeats": [
        ("read", False, lambda f, o: {"paths": [S(f["orig"])], "bpm": 120, "first_downbeat_sec": 1.5}),
        ("out_json", True, lambda f, o: {"paths": [S(f["orig"])], "bpm": 120, "first_downbeat_sec": 1.5,
                                         "out_json": S(o / "s.json")}),
    ],
    "phone_version": [
        ("out", True, lambda f, o: {"wav": S(f["render"]), "out": S(o / "p.wav")}),
        ("default next to the input", True, lambda f, o: {"wav": S(f["b"]), "overwrite": True}),
    ],
    "excerpt_ab": [
        ("out_dir", True, lambda f, o: {"render_wav": S(f["render"]), "original_audio": S(f["orig"]),
                                        "measures": [[1, 1]], "grid": {"bpm": 120, "measure1_sec": 1.5},
                                        "out_dir": S(o)}),
        ("default next to the input", True, lambda f, o: {"render_wav": S(f["render"]), "original_audio": S(f["orig"]),
                                                          "measures": [[1, 2]], "align_json": S(f["align"]),
                                                          "overwrite": True}),
        ("joined, two versions", True, lambda f, o: {"render_wav": S(f["render"]), "render_meta": S(f["meta"]),
                                                     "b_wav": S(f["b"]), "b_meta": S(f["b_meta"]), "measures": [[1, 2]],
                                                     "join": "only", "out_dir": S(o)}),
    ],
    "downbeat_check": [
        ("read", False, lambda f, o: {"audio": S(f["orig"]), "bpm": 120, "candidates": [1.5]}),
        ("out_json", True, lambda f, o: {"audio": S(f["orig"]), "bpm": 120, "candidates": [1.5],
                                         "out_json": S(o / "db.json")}),
    ],
    "lead_check": [("write", True, lambda f, o: {"original_audio": S(f["voice"]), "notes_json": S(f["notes"]),
                                                 "source": "stem", "pyin": False, "bpm": 120.0,
                                                 "first_downbeat_sec": 0.5, "out_dir": S(o), "name": "lc"})],
    "vocal_agreement": [("write", True, lambda f, o: {"transcription_path": S(f["csv"]), "notes_json": S(f["notes"]),
                                                      "bpm": 120.0, "first_downbeat_sec": 0.5, "out_dir": S(o),
                                                      "name": "va"})],
}

_REGISTERED = _tools()[1]
_ALL = [(t, i) for t in _REGISTERED for i in range(len(CASES.get(t, [])))]


def test_every_registered_tool_has_a_case():
    missing = [t for t in _REGISTERED if not CASES.get(t)]
    assert not missing, f"registered tools without a write-gate case in {Path(__file__).name}: {missing}"
    stale = sorted(set(CASES) - set(_REGISTERED))
    assert not stale, f"cases for tools that are not registered: {stale}"


def _snapshot(*roots: Path) -> set[str]:
    out = set()
    for r in roots:
        if r.exists():
            for dp, dn, fn in os.walk(r):
                out.add(dp)
                out.update(os.path.join(dp, x) for x in fn)
    return out


class _Audit:
    """Python-level file creation anywhere (open for writing, mkdir, rename/replace/link, copy), outside the
    install's cache folder. soundfile writes from C and is caught by the folder snapshot instead."""
    on = False
    seen: list = []

    @classmethod
    def hook(cls, event, args):
        if not cls.on:
            return
        path = None
        if event == "open":
            path, mode, flags = (list(args) + [None, None, None])[:3]
            writing = (isinstance(mode, str) and any(c in mode for c in "wxa+")) or (
                mode is None and isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT))
            if not writing:
                return
        elif event in ("os.mkdir", "os.rename", "os.replace", "os.link", "os.symlink", "shutil.copyfile",
                       "shutil.copytree", "shutil.move"):
            path = args[1] if event in ("os.rename", "os.replace", "os.link", "os.symlink", "shutil.copyfile",
                                        "shutil.move") and len(args) > 1 else args[0]
        else:
            return
        if isinstance(path, int):
            return
        try:
            if path is not None and io.is_within(os.fsdecode(path), CACHE_DIR):
                return
        except Exception:
            pass
        cls.seen.append((event, str(path)))


sys.addaudithook(_Audit.hook)


@pytest.mark.parametrize("tool,i", _ALL, ids=[f"{t}-{CASES[t][i][0]}" for t, i in _ALL])
def test_gate_on_refuses_every_write_and_gate_off_succeeds(tool, i, files, monkeypatch, tmp_path):
    label, writes, make = CASES[tool][i]
    mcp = server.build_server()
    monkeypatch.setattr(io.CONFIG, "out_dir", files["base"] / "default_out")
    monkeypatch.setattr(io.CONFIG, "extra_protect", [])
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    planted = tmp_path / "start" / io.PROJECT_FILE
    planted.parent.mkdir()
    planted.write_text(f"protect.1 = {files['base']}\n", encoding="utf-8")

    # gate on
    monkeypatch.setattr(io.CONFIG, "unused_project", planted)
    roots = (files["base"], tmp_path, io.REPO_ROOT / "output")
    before = _snapshot(*roots)
    _Audit.seen = []
    _Audit.on = True
    try:
        res = _call(mcp, tool, make(files, tmp_path / "on"))
    finally:
        _Audit.on = False
    created = sorted(_snapshot(*roots) - before)
    assert created == [] and _Audit.seen == [], f"{tool} ({label}) wrote with the gate on: {created} {_Audit.seen}"
    if writes:
        assert res["ok"] is False and res["error"] == "PROJECT_FILE_NOT_USED", (tool, label, res)
        assert str(planted) in res["message"]
    else:
        assert res["ok"] is True, (tool, label, res)

    # gate off: the same arguments succeed (and a writer writes)
    monkeypatch.setattr(io.CONFIG, "unused_project", None)
    before = _snapshot(*roots)
    res = _call(mcp, tool, make(files, tmp_path / "off"))
    assert res["ok"] is True, (tool, label, res)
    created = _snapshot(*roots) - before
    assert bool([c for c in created if os.path.isfile(c)]) == writes, (tool, label, sorted(created))


def _with_inputs(args, change):
    """The arguments with every path of an existing file changed."""
    if isinstance(args, dict):
        return {k: _with_inputs(v, change) for k, v in args.items()}
    if isinstance(args, list):
        return [_with_inputs(x, change) for x in args]
    return change(args) if isinstance(args, str) and os.path.isfile(args) else args


@pytest.mark.parametrize("tool", _REGISTERED)
def test_a_description_names_every_refusal_over_a_path(tool, files, monkeypatch, tmp_path):
    """A client may show an agent nothing but the tool list: what a tool really refuses for a path, for the output folder
    or for the project file stands in its own description, with the rule for the paths."""
    make = next(m for _, writes, m in CASES[tool] if writes)
    mcp = server.build_server()
    text = next(t.description for t in asyncio.run(mcp.list_tools()) if t.name == tool)
    monkeypatch.setattr(io.CONFIG, "out_dir", tmp_path / "default_out")
    monkeypatch.setattr(io.CONFIG, "extra_protect", [])
    monkeypatch.setattr(io.CONFIG, "allow_network", False)
    monkeypatch.setattr(io.CONFIG, "unused_project", None)
    args = make(files, tmp_path / "o")
    said = [_call(mcp, tool, _with_inputs(args, lambda p: p + ".gone")),
            _call(mcp, tool, _with_inputs(args, lambda p: "\\\\host.invalid\\share\\" + Path(p).name))]
    monkeypatch.setattr(io.CONFIG, "extra_protect", [tmp_path])
    said.append(_call(mcp, tool, args))
    monkeypatch.setattr(io.CONFIG, "extra_protect", [])
    monkeypatch.setattr(io.CONFIG, "unused_project", tmp_path / io.PROJECT_FILE)
    said.append(_call(mcp, tool, args))
    monkeypatch.setattr(io.CONFIG, "unused_project", None)
    assert _call(mcp, tool, args)["ok"] is True
    said.append(_call(mcp, tool, args))
    codes = [x["error"] for x in said]
    assert codes == ["FILE_NOT_FOUND", "NETWORK_PATH", "PROTECTED_PATH", "PROJECT_FILE_NOT_USED", "EXISTS"]
    assert [c for c in codes if c not in text] == [] and "로컬 절대 경로" in text


# ---------------------------------------------------------------- static: every write lives in io's primitives

# Functions allowed to create files or folders. Each io primitive calls io._prepare_write (the write gate) first;
# server.setup_logging opens the server's own log (the install's .cache or the trusted --log option).
ALLOWED = {("io.py", "_prepare_write"), ("io.py", "write_output"), ("io.py", "write_audio"), ("io.py", "publish"),
           ("server.py", "setup_logging")}
GATED = {"write_output", "write_audio"}
WRITE_ATTRS = {"mkdir", "makedirs", "write_text", "write_bytes", "rename", "symlink_to", "hardlink_to", "touch",
               "savez", "savez_compressed", "savetxt", "tofile", "FileHandler", "NamedTemporaryFile", "mkstemp",
               "mkdtemp", "TemporaryDirectory"}
BY_MODULE = {"os": {"replace", "rename", "link", "symlink", "makedirs", "mkdir", "open"},
             "shutil": {"copy", "copy2", "copyfile", "copyfileobj", "copytree", "move"},
             "np": {"save"}, "numpy": {"save"}, "sf": {"write"}, "soundfile": {"write"}, "wavfile": {"write"}}


# Classes that open a file with a mode argument second (positional or mode=...): a writing mode creates a file
# (SoundFile(p, "w"), ZipFile(p, "w")).
MODE_CLASSES = {"SoundFile", "ZipFile", "GzipFile", "BZ2File", "LZMAFile", "TarFile"}
# Module functions whose open() takes the path first and the mode second, like the built-in open()
PATH_FIRST_OPEN = {"io", "codecs", "gzip", "bz2", "lzma", "tarfile", "builtins"}


def _open_mode(call: ast.Call, index: int = 1):
    """The mode of an open-like call (the positional argument at `index`, or mode=...): 'r' when not given, None when
    not a constant."""
    m = call.args[index] if len(call.args) > index else next((k.value for k in call.keywords if k.arg == "mode"), None)
    if m is None:
        return "r"
    return m.value if isinstance(m, ast.Constant) and isinstance(m.value, str) else None


def _write_calls(tree: ast.AST):
    """(function name, line, what) for every call that can create a file or folder."""
    found = []

    def visit(node, fn):
        for child in ast.iter_child_nodes(node):
            name = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
            if isinstance(child, ast.Call):
                f = child.func
                attr = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else None)
                base = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else None
                if attr == "open" and base != "os":
                    # open(p, mode) and io.open(p, mode); a method such as Path.open(mode) takes the mode first
                    method = isinstance(f, ast.Attribute) and base not in PATH_FIRST_OPEN
                    mode = _open_mode(child, 0 if method else 1)
                    if mode is None or not set(mode) <= set("rbtU"):
                        found.append((name, child.lineno, f"open({mode!r})"))
                elif attr in MODE_CLASSES:
                    mode = _open_mode(child)
                    if mode is None or not set(mode) <= set("rbtU"):
                        found.append((name, child.lineno, f"{attr}({mode!r})"))
                elif base in BY_MODULE and attr in BY_MODULE[base]:
                    found.append((name, child.lineno, f"{base}.{attr}"))
                elif attr in WRITE_ATTRS:
                    found.append((name, child.lineno, attr))
            visit(child, name)

    visit(tree, "<module>")
    return found


def test_every_file_write_goes_through_io():
    bad = []
    for py in sorted(PKG.glob("*.py")):
        for fn, line, what in _write_calls(ast.parse(py.read_text(encoding="utf-8"))):
            if (py.name, fn) not in ALLOWED:
                bad.append(f"{py.name}:{line} {fn}: {what}")
    assert not bad, "file writes outside io's gated primitives:\n" + "\n".join(bad)
    src = ast.parse((PKG / "io.py").read_text(encoding="utf-8"))
    for node in ast.walk(src):
        if isinstance(node, ast.FunctionDef) and node.name in GATED | {"_prepare_write"}:
            calls = {c.func.id for c in ast.walk(node) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
            need = "check_write_dir" if node.name == "_prepare_write" else "_prepare_write"
            assert need in calls, f"io.{node.name} must call {need}"


def test_the_static_scan_sees_a_write_outside_io():
    code = ("def f(p):\n    p.parent.mkdir()\n    open(p, 'w').write('x')\n    sf.write(str(p), y, 1)\n"
            "    p.write_text('x')\n    os.replace(a, b)\n    np.save(p, y)\n    open(p, mode='rb').read()\n"
            "    open(p).read()\n    open(p, encoding='utf-8').read()\n    open(p, m)\n    y.copy()\n"
            "    s.replace('a', 'b')\n")
    found = {(fn, what) for fn, _, what in _write_calls(ast.parse(code))}
    assert found == {("f", "mkdir"), ("f", "open('w')"), ("f", "sf.write"), ("f", "write_text"), ("f", "os.replace"),
                     ("f", "np.save"), ("f", "open(None)")}
    # a path's own open() with a writing mode, and classes that open with a mode
    code = ("def g(p):\n    p.open('w')\n    p.open(mode='a')\n    p.open()\n    p.open('rb')\n"
            "    sf.SoundFile(p, 'w', 22050, 1)\n    soundfile.SoundFile(str(p), mode='x')\n    sf.SoundFile(p)\n"
            "    zipfile.ZipFile(p, 'w')\n    ZipFile(p)\n    io.open(p, 'w')\n    io.open(p)\n")
    found = sorted(what for _, _, what in _write_calls(ast.parse(code)))
    assert found == sorted(["open('w')", "open('a')", "SoundFile('w')", "SoundFile('x')", "ZipFile('w')", "open('w')"])


def test_write_gate_blocks_the_primitives_directly(tmp_path, monkeypatch):
    """A writer that skipped the path check still writes nothing."""
    monkeypatch.setattr(io.CONFIG, "unused_project", tmp_path / io.PROJECT_FILE)
    for fn in (lambda: io.write_output(tmp_path / "o" / "x.json", "{}", False),
               lambda: io.write_audio(tmp_path / "o" / "x.wav", np.zeros(10, np.float32), 22050, "PCM_16", False)):
        with pytest.raises(io.EarError) as e:
            fn()
        assert e.value.code == "PROJECT_FILE_NOT_USED"
    assert not (tmp_path / "o").exists()
