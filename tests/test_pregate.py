"""The gate exists, it is one command, and it cannot pass by skipping work.

The pre-push hook cannot fire in this environment (git runs with `-c core.hooksPath=/dev/null`), so the control is
`tools/push.sh`: gate first, push only if it passes. These tests keep the gate honest rather than trusting it.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "pregate.py"


def _tool():
    spec = importlib.util.spec_from_file_location("pregate", TOOL)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["pregate"] = module
    spec.loader.exec_module(module)
    return module


def test_every_python_file_in_the_tree_compiles():
    pregate = _tool()
    failures, count = pregate.compile_everything()
    assert failures == [], failures[:5]
    assert count > 300, f"the gate compiled only {count} files; it should cover the whole tree"


def test_the_gate_covers_the_whole_tree_not_a_sample():
    pregate = _tool()
    _failures, count = pregate.compile_everything()
    on_disk = sum(1 for d in ("src", "tests", "tools") for _ in (ROOT / d).rglob("*.py"))
    assert count == on_disk


def test_the_suite_is_run_in_chunks_that_cover_every_test_file():
    pregate = _tool()
    chunks = pregate._chunks()
    covered = " ".join(chunks).split()
    assert sorted(covered) == sorted(str(p) for p in (ROOT / "tests").glob("test_*.py"))


def test_the_push_wrapper_refuses_to_push_when_the_gate_fails():
    wrapper = (ROOT / "tools" / "push.sh").read_text()
    assert "tools/pregate.py" in wrapper
    assert "refused" in wrapper
    assert wrapper.index("pregate.py") < wrapper.index("git push"), "the gate must run before the push"


def test_the_hook_is_committed_even_though_this_environment_disables_it():
    hook = ROOT / ".githooks" / "pre-push"
    assert hook.is_file()
    assert "tools/pregate.py" in hook.read_text()
