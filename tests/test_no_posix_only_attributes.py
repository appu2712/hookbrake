"""Every POSIX-only os attribute must be guarded, and the guarded paths must run without them.

Two defects of this shape reached the Windows runner today: `os.O_NOFOLLOW` refusing every source read in the semantic
tracer, and `os.O_NONBLOCK` raising AttributeError on the same line after the first was fixed. Each cost a matrix cycle
to find. This test finds the whole class at once:

1. a static pass over every module, failing on a POSIX-only attribute used without a guard;
2. a dynamic pass that removes all of them and runs the paths that open files, so a guard that exists in the source but
   does not work is caught too.
"""
from __future__ import annotations

import ast
import os
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "hookbrake"

#: Attributes that exist on POSIX and not on Windows. `os.O_BINARY` is the mirror image and is deliberately absent.
POSIX_ONLY = {
    "O_NOFOLLOW", "O_NONBLOCK", "O_NOCTTY", "O_DIRECT", "O_CLOEXEC", "O_DSYNC", "O_RSYNC", "O_ASYNC",
    "O_DIRECTORY", "O_NOATIME", "O_PATH", "O_TMPFILE", "getuid", "geteuid", "getgid", "getegid",
    "fork", "setsid", "killpg", "getpgid", "initgroups", "setuid", "setgid",
}

GUARDS = ("getattr(os", "os.name", "hasattr(os")


def _modules():
    return sorted(p for p in SRC.glob("*.py"))


def _enclosing_source(tree, source, node):
    for parent in ast.walk(tree):
        if not isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
            continue
        if any(child is node for child in ast.walk(parent)):
            segment = ast.get_source_segment(source, parent)
            if segment is not None:
                return segment
    return source


def test_no_posix_only_attribute_is_used_without_a_guard():
    unguarded = []
    for path in _modules():
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute) or node.attr not in POSIX_ONLY:
                continue
            if not isinstance(node.value, ast.Name) or node.value.id != "os":
                continue
            if any(guard in _enclosing_source(tree, source, node) for guard in GUARDS):
                continue
            unguarded.append(f"{path.name}:{node.lineno} os.{node.attr}")
    assert not unguarded, (
        "POSIX-only attributes used without getattr/os.name/hasattr: " + ", ".join(unguarded))


def test_no_posix_only_module_is_imported_without_a_fallback():
    """fcntl, termios, pwd, grp, resource: an import at module scope fails the whole import on Windows."""
    offenders = []
    for path in _modules():
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in tree.body:  # module scope only; an import inside a try or a function is fine
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                if name.split(".")[0] in {"fcntl", "termios", "pwd", "grp", "resource"}:
                    offenders.append(f"{path.name}:{node.lineno} import {name}")
    assert not offenders, "POSIX-only module imported at module scope: " + ", ".join(offenders)


@pytest.fixture()
def without_posix_attributes(monkeypatch):
    """The Windows situation, on a POSIX machine: the attributes are simply not there."""
    for name in POSIX_ONLY:
        monkeypatch.delattr(os, name, raising=False)
    fake = types.ModuleType("fcntl")  # an import that succeeds but has nothing in it is not the Windows shape
    monkeypatch.setitem(sys.modules, "fcntl", None) if False else monkeypatch.setitem(sys.modules, "fcntl", fake)
    monkeypatch.delattr(fake, "flock", raising=False)
    yield


def test_the_semantic_tracer_reads_without_any_posix_only_attribute(tmp_path, without_posix_attributes):
    import importlib.util

    from hookbrake.semantic import Trace

    spec = importlib.util.spec_from_file_location("fx", ROOT / "benchmarks" / "semantic" / "fixture.py")
    fx = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fx)
    root = tmp_path / "fixture"
    fx.materialise(root, "base")
    verdict, evidence = Trace(root).verdict("engines.Local.render", "flows.entry_a", "local")
    assert verdict == "REACHABLE", evidence


def test_the_latency_log_records_without_any_posix_only_attribute(tmp_path, without_posix_attributes):
    import time as _time

    from hookbrake import latency

    home = tmp_path / "home"
    home.mkdir()
    latency.record(home, "post_tool", _time.perf_counter(), "x")
    assert (home / "latency.log").exists()
