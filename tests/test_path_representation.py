"""One representation for a path that is compared, stored or printed: the POSIX form.

Five defects today were the same shape - a native path compared against, or stored beside, a POSIX literal - and each
cost a CI cycle to find. This is the sweep that stops it being six: a static rule over every module, so a new
`str(...relative_to(...))` fails here rather than on a Windows runner.

The rule is narrow on purpose. Building a filesystem path with os.path.join is correct and stays; only stringifying a
relative path is refused, because that string is what gets compared against an index key or printed into output a test
then matches.
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "hookbrake"
TOOLS = ROOT / "tools"


def _modules():
    # The generators under tools/ write the documents the suite compares, so they are in the rule too: the p08 report
    # differed on Windows in exactly one line, and that line was a relative path interpolated into text.
    return sorted(p for p in SRC.glob("*.py")) + sorted(p for p in TOOLS.glob("*.py"))


def test_no_relative_path_is_interpolated_into_text():
    """An f-string calls str() implicitly, which the rule below cannot see.

    `f"{p.relative_to(root)}"` is the same defect as `str(p.relative_to(root))`: native separators on Windows, POSIX
    everywhere else. The first version of this file only caught the explicit str() call, so the p08 generator kept the
    native form and the committed report mismatched on the Windows legs while every POSIX leg stayed green.
    """
    offenders = []
    for path in _modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FormattedValue):
                continue
            inner = node.value
            if (isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute)
                    and inner.func.attr == "relative_to"):
                offenders.append(f"{path.name}:{node.lineno}")
    assert not offenders, (
        "a relative path is interpolated into text instead of .as_posix(): " + ", ".join(offenders) +
        " - the native form differs on Windows, so a committed document or a printed path stops matching")


def test_no_relative_path_is_stringified():
    """`str(p.relative_to(root))` is native on Windows and POSIX elsewhere; `.as_posix()` is one thing everywhere."""
    offenders = []
    for path in _modules():
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if not (isinstance(node.func, ast.Name) and node.func.id == "str" and len(node.args) == 1):
                continue
            inner = node.args[0]
            if (isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute)
                    and inner.func.attr == "relative_to"):
                offenders.append(f"{path.name}:{node.lineno}")
    assert not offenders, (
        "a relative path is stringified instead of .as_posix(): " + ", ".join(offenders) +
        " - the native form is compared against POSIX index keys on Windows")


def test_the_index_and_its_readers_all_use_the_posix_form():
    """The consumers are named, because fixing the index alone left deps and repotools comparing native paths."""
    for name, needle in (("repoindex.py", "path.relative_to(root).as_posix()"),
                         ("deps.py", "Path(path).relative_to(root).as_posix()"),
                         ("repotools.py", "path.relative_to(root).as_posix()")):
        source = (SRC / name).read_text(encoding="utf-8")
        assert needle in source, f"{name} does not build its relative paths in the POSIX form"


def test_os_path_join_is_still_allowed_where_it_builds_a_path_to_open():
    """The rule must not push anyone into hand-building a filesystem path: os.path.join stays correct for I/O."""
    joined = sum(p.read_text(encoding="utf-8").count("os.path.join(") for p in _modules())
    assert joined > 0, "os.path.join disappeared from the tree; the rule above should not have caused that"
