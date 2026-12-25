"""What a client receives from tools/list: nothing in it that says nothing, no manual, and no argument lost by that."""
from __future__ import annotations

import asyncio
import json

import pytest

from mabiear import server

MAX_LIST = 27_000                                           # characters of the list as compact JSON
MAX_DESCRIPTION = 1_200
# the only arguments whose null is no "left out" (their default is something else), so the schema has to show it
NULL_SAYS_SOMETHING = {("align", "tempo_ratio_range"), ("structure_repeats", "thresholds")}

SERVER = server.build_server()
TOOLS = [t.model_dump(by_alias=True, exclude_none=True, mode="json") for t in asyncio.run(SERVER.list_tools())]
MODELS = {t.name: t.parameters for t in SERVER._tool_manager.list_tools()}      # as pydantic writes them


def size(x) -> int:
    return len(json.dumps(x, ensure_ascii=False, separators=(",", ":")))


def schemas(node: dict):
    """The schema and every schema inside it."""
    yield node
    for x in [*node.get("properties", {}).values(), *node.get("$defs", {}).values(), *node.get("anyOf", []),
              *(node[k] for k in ("items", "additionalProperties") if isinstance(node.get(k), dict))]:
        yield from schemas(x)


def nullable(tool: str) -> list[str]:
    return [k for k, v in MODELS[tool]["properties"].items() if {"type": "null"} in v.get("anyOf", [])]


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t["name"])
def test_no_schema_carries_a_title_or_a_null_wrapper(tool):
    for name, prop in tool["inputSchema"]["properties"].items():
        for s in schemas(prop):
            assert "title" not in s, (name, s)
            if (tool["name"], name) not in NULL_SAYS_SOMETHING:
                assert {"type": "null"} not in s.get("anyOf", []) and s.get("default", 0) is not None, (name, s)
    assert "title" not in tool["inputSchema"]


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t["name"])
def test_the_lean_schema_says_the_same_about_every_argument(tool):
    """Names, order, required and defaults are pydantic's; types too, but for the null that only means 'left out'."""
    lean, full = tool["inputSchema"], MODELS[tool["name"]]
    assert list(lean["properties"]) == list(full["properties"]) and lean.get("required") == full.get("required")
    for name, f in full["properties"].items():
        got = lean["properties"][name]
        assert got.get("default") == f.get("default"), name
        kinds = lambda s: [x for x in s.get("anyOf", [s]) if x != {"type": "null"}]                     # noqa: E731
        bare = lambda x: {k: v for k, v in x.items() if k not in ("title", "default")}                  # noqa: E731
        assert [bare(x) for x in kinds(got)] == [bare(x) for x in kinds(f)], name
        assert (name in lean.get("required", [])) or "default" in got or name in nullable(tool["name"]), name


def test_null_still_means_left_out_for_every_optional_argument():
    """The schema no longer shows the null; a client that sends it must be served as before."""
    for t in TOOLS:
        args = {k: ([{}] if v.get("items", {}).get("type") == "object" else ["x"] if v["type"] == "array"
                    else 1 if v["type"] in ("number", "integer") else "C:/none/x.wav")
                for k, v in t["inputSchema"]["properties"].items() if k in t["inputSchema"].get("required", [])}
        args |= dict.fromkeys(nullable(t["name"]))
        server.check_raw_args(t["name"], args)
        SERVER._tool_manager.get_tool(t["name"]).fn_metadata.arg_model.model_validate(args)


def test_an_argument_may_be_called_title():
    report = next(t for t in TOOLS if t["name"] == "report")
    assert report["inputSchema"]["properties"]["title"] == {"type": "string"}


def test_a_new_tool_is_cleaned_too():
    mcp = server.build_server()

    @mcp.tool(description="x")
    def fresh(a: int, b: list[dict] | None = None, c: int | str | None = None, d: int | None = 3) -> str:
        return ""

    got = next(t for t in asyncio.run(mcp.list_tools()) if t.name == "fresh").input_schema["properties"]
    assert got == {"a": {"type": "integer"}, "b": {"type": "array", "items": {"type": "object", "additionalProperties": True}},
                   "c": {"anyOf": [{"type": "integer"}, {"type": "string"}]},
                   "d": {"anyOf": [{"type": "integer"}, {"type": "null"}], "default": 3}}


def test_the_list_stays_small():
    assert size(TOOLS) <= MAX_LIST, (size(TOOLS), {t["name"]: size(t) for t in TOOLS})
    long = {t["name"]: len(t["description"]) for t in TOOLS if len(t["description"]) > MAX_DESCRIPTION}
    assert not long, long


def test_a_tool_that_writes_names_its_refusals():
    for t in TOOLS:
        if "overwrite" in t["inputSchema"]["properties"]:
            assert "EXISTS" in t["description"] and "PROTECTED_PATH" in t["description"], t["name"]
