"""No message prints a range of numbers with a tilde: chat programs show two of them in one line as struck-out text."""
import ast
import re
from pathlib import Path

import pytest

import punchstrip_draft
from punchstrip_draft import cli
from punchstrip_draft import grid as G
from punchstrip_draft import manifest as MF

RANGE = re.compile(r"[\d}dfgs]\s*[~∼～]\s*[-+±]?[\d{%]")      # also {a}~{b} and %d~%d of a template
SOURCES = sorted(Path(punchstrip_draft.__file__).parent.glob("*.py"))


def _texts(tree):
    """Every string of a module as printed, a number in place of what an f-string fills in; comments are not strings."""
    inside = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in ast.walk(n) if v is not n}
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            yield n.lineno, "".join(v.value if isinstance(v, ast.Constant) else "0" for v in n.values)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in inside:
            yield n.lineno, n.value


def test_the_check_sees_what_it_looks_for():
    for code in ('f"{a:.2f}~{b}초"', '"1~32"', '"(0~"  f"{b})"', '"%d~%d"', '"{}~{}".format(1, 2)', '"-16~-1"', 'f"{x}" "~3"'):
        assert any(RANGE.search(t) for _, t in _texts(ast.parse(code))), code
    for code in ('"~/x"', '"1–32"', '"%~dp0"', "x = 1  # 1~2"):
        assert not any(RANGE.search(t) for _, t in _texts(ast.parse(code))), code


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_no_message_prints_a_range_with_a_tilde(path):
    found = [f"{path.name}:{n} {t[:80]!r}" for n, t in _texts(ast.parse(path.read_text(encoding="utf-8"))) if RANGE.search(t)]
    assert not found


def test_ranges_as_they_are_printed(tmp_path, capsys):
    assert cli.main([str(tmp_path / "a.wav"), "--out", str(tmp_path / "o"), "--section-bars", "99"]) == 2
    assert "--section-bars는 1–32입니다." in capsys.readouterr().err
    with pytest.raises(MF.ManifestError) as e:
        MF.validate({"grid": {"meter": "40/4", "tempo_bpm": 999, "bar1_shift_beats": 99}})
    assert "분자 1–32" in str(e.value) and "32–255 사이" in str(e.value) and "-16에서 16 사이" in str(e.value)
    with pytest.raises(G.GridError) as e:
        G.build_grid([0.0, 5.0, 10.0, 15.0], [0.0], [0.0], 20.0)
    assert "~" not in str(e.value)


def test_the_two_refusals_a_korean_editor_worded():
    with pytest.raises(G.GridManifestProblem) as e:
        G.forced_meter(0.5, "1/16")
    assert str(e.value).startswith("grid.meter: 1/16은 곡 전체의 박자로 쓸 수 없습니다. 분모가 2, 4, 8인 박자로 적어 주세요(예: 6/8).")
    import inspect
    assert "확인해 주세요" in inspect.getsource(G.sanity) and "(0–{duration:.1f}초)" in inspect.getsource(G.sanity)
