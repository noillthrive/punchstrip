"""Nothing but the standard library is loaded before punchstrip-draft leaves the folder it was started in.

__main__ records the starting folder and moves to the install folder before it imports cli (and through it numpy,
numba, torch ...), because some libraries read files from "the current folder" (numba's .numba_config.yaml can move
its cache of compiled, pickled code). A change that imports a library earlier would reopen that door without any
other test noticing: these tests fail then.
"""
from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

DRAFT = Path(__file__).resolve().parents[1]
PKG = DRAFT / "punchstrip_draft"


def test_the_package_and_config_load_only_the_standard_library():
    code = (
        "import sys, json\n"
        "before = set(sys.modules)\n"
        f"sys.path.insert(0, {str(DRAFT)!r})\n"
        "import punchstrip_draft, punchstrip_draft.config\n"
        "new = set(sys.modules) - before\n"
        "bad = sorted(m for m in new if m.split('.')[0] not in sys.stdlib_module_names\n"
        "             and m.split('.')[0] != 'punchstrip_draft')\n"
        "print(json.dumps(bad))\n")
    r = subprocess.run([sys.executable, "-P", "-I", "-c", code], capture_output=True, text=True, timeout=120,
                       cwd=str(PKG))
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1]) == []


# calls that load code by name at run time; none may run before __main__ leaves the starting folder.
# Deliberately left out: a name built at run time, such as getattr(__builtins__, '__imp' + 'ort__').
# This scan guards against mistakes in our own code; deliberate obfuscation in __main__.py would be caught by review
# and is outside what it needs to catch.
DYNAMIC_NAMES = {"__import__", "exec", "eval", "compile", "import_module", "run_module", "run_path", "load_module",
                 "exec_module", "spec_from_file_location", "find_spec", "reload"}
DYNAMIC_MODULES = {"importlib", "runpy", "imp", "pkgutil", "zipimport"}


def _dynamic_loads(node: ast.AST) -> list[str]:
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
            if name in DYNAMIC_NAMES:
                out.append(f"line {n.lineno}: {name}(...)")
        if isinstance(n, ast.Import) and any(a.name.split(".")[0] in DYNAMIC_MODULES for a in n.names):
            out.append(f"line {n.lineno}: import of {[a.name for a in n.names]}")
        if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] in DYNAMIC_MODULES:
            out.append(f"line {n.lineno}: from {n.module} import ...")
        if isinstance(n, ast.Name) and n.id in DYNAMIC_MODULES:
            out.append(f"line {n.lineno}: {n.id}")
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.split(".")[0] in DYNAMIC_MODULES:
            out.append(f"line {n.lineno}: {n.value!r}")
    return out


def test_main_imports_nothing_else_before_it_changes_folder():
    tree = ast.parse((PKG / "__main__.py").read_text(encoding="utf-8"))
    seen_chdir = False
    for node in tree.body:
        is_chdir = any(isinstance(n, ast.Attribute) and n.attr == "chdir" for n in ast.walk(node))
        if is_chdir:
            seen_chdir = True
            break
        assert _dynamic_loads(node) == [], "a dynamic import before the chdir: " + ", ".join(_dynamic_loads(node))
        if isinstance(node, ast.Import):
            for a in node.names:
                assert a.name.split(".")[0] in sys.stdlib_module_names, a.name
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                assert (node.module or "").split(".")[0] in sys.stdlib_module_names, node.module
            else:
                assert [a.name for a in node.names] == ["config"], ast.dump(node)
    assert seen_chdir, "__main__ no longer changes folder"


def test_the_dynamic_import_scan_sees_the_usual_spellings():
    for code in ["__import__('importlib').import_module('numpy')", "import importlib", "importlib.import_module('x')",
                 "exec('import numpy')", "runpy.run_module('numpy')", "m = __import__('numpy')",
                 "getattr(__builtins__, 'x')('importlib')"]:
        assert _dynamic_loads(ast.parse(code)), code
    for code in ["import os", "_start = os.getcwd()", "sys.path[:] = [p for p in sys.path if p]"]:
        assert _dynamic_loads(ast.parse(code)) == [], code


def test_config_imports_only_the_standard_library():
    tree = ast.parse((PKG / "config.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                assert a.name.split(".")[0] in sys.stdlib_module_names, a.name
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            assert (node.module or "").split(".")[0] in sys.stdlib_module_names or node.module == "__future__", node.module
