"""What one hook call leaves behind in the interpreter that ran it.

Why this file exists. Seven module-level carriers and a handful of environment reads mean one hook call can change how
the next one behaves, in the same process. That is invisible in a suite that runs each file in its own interpreter and
invisible again in CI, where the only symptom is a test that passes alone and fails in company. `config._TOMLI_BROKEN`
is the clearest case: it is a one-shot detection result, so if any call ever sets it, every later config read in that
process fails closed and nothing says why.

So each carrier is named here with the rule it has to obey, and the rules are not all "restored". A cache keyed by what
it caches is allowed to keep its entry. A dict that carries the last call's decision is allowed to hold that decision.
What none of them may do is grow without a key, or hold a value that outlives the thing it describes.

The environment is asserted the same way: after three calls, every HOOKBRAKE_* variable the process had before is
still there with the same value, and no new one appeared.
"""
from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import candidate, cli, config, diagnostics, evidence, livegate, wrapper  # noqa: E402

CARRIERS = {
    "wrapper._STREAM_SWITCH_CACHE": lambda: wrapper._STREAM_SWITCH_CACHE,
    "config._TOMLI_BROKEN": lambda: config._TOMLI_BROKEN,
    "diagnostics.TEMPLATES_ENABLED": lambda: diagnostics.TEMPLATES_ENABLED,
    "livegate._ACTIVE": lambda: livegate._ACTIVE,
    "candidate._COVERAGE_REJECTIONS": lambda: candidate._COVERAGE_REJECTIONS,
    "evidence.POLICIES": lambda: evidence.POLICIES,
}

PRE = {"hook_event_name": "PreToolUse", "session_id": "state-1", "tool_name": "Bash",
       "tool_input": {"command": "ls -la"}, "cwd": "."}
DENY = {"hook_event_name": "PreToolUse", "session_id": "state-1", "tool_name": "Bash",
        "tool_input": {"command": "rm -rf /"}, "cwd": "."}
POST = {"hook_event_name": "PostToolUse", "session_id": "state-1", "tool_name": "Bash",
        "tool_input": {"command": "pytest -q"},
        "tool_response": {"stdout": "".join(f"E   assert {i} == {i + 1}\n" for i in range(4000)), "exitCode": 1},
        "cwd": "."}


def _call(home: Path, payload: dict, harness: str = "claude"):
    """One hook call in this interpreter, the way an in-process test makes it."""
    out, err = io.StringIO(), io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode()), encoding="utf-8")
    with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home), "HOOKBRAKE_DISABLE": ""}), \
            mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", out), \
            mock.patch.object(sys, "stderr", err):
        code = cli.main(["hook", "--harness", harness])
    return code, out.getvalue(), err.getvalue()


def _snapshot() -> dict:
    snap = {}
    for name, get in CARRIERS.items():
        value = get()
        snap[name] = dict(value) if isinstance(value, dict) else (set(value) if isinstance(value, set) else value)
    return snap


def test_no_carrier_changes_across_three_hook_calls(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text("compact_threshold_chars = 500\ndigest_min_chars = 0\n", encoding="utf-8")

    before = _snapshot()
    allow_code, _, _ = _call(home, PRE)
    deny_code, _, _ = _call(home, DENY)
    _call(home, POST)
    after = _snapshot()

    assert allow_code == 0, "the allow call did not run, so this test would prove nothing"
    assert deny_code == 2, "the deny call did not run, so this test would prove nothing"

    changed = {name: (before[name], after[name]) for name in before if before[name] != after[name]}
    assert not changed, (
        "a hook call changed module state that outlives it, so the next call in this process starts from a different "
        f"place: {changed}")


def test_the_switch_cache_is_keyed_so_a_repeated_call_does_not_grow_it(tmp_path):
    """A cache is allowed to keep an entry. What it may not do is add one per call."""
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text("compact_threshold_chars = 500\ndigest_min_chars = 0\n", encoding="utf-8")

    wrapper._STREAM_SWITCH_CACHE.clear()
    _call(home, PRE)
    first = dict(wrapper._STREAM_SWITCH_CACHE)
    for _ in range(3):
        _call(home, PRE)
    assert wrapper._STREAM_SWITCH_CACHE == first, (
        "the same call against the same config added entries to the switch cache, which is how a long-lived process "
        f"grows: {len(first)} entries became {len(wrapper._STREAM_SWITCH_CACHE)}")


def test_the_last_phase_carrier_only_holds_the_last_decision(tmp_path):
    """`cli._LAST_PHASE` is written by the pre-tool path and read by the action log. It may hold that, and only that."""
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text("action_log = true\n", encoding="utf-8")

    # The fields cli.py writes into it, and nothing else: `phase` and `latency_log` are set once per call, `decision`
    # and `rule` by whichever guard made the call. A new key here means a new thing riding on a dict that the next
    # call reads before it writes.
    documented = {"phase", "decision", "rule", "latency_log"}

    cli._LAST_PHASE.clear()
    _call(home, DENY)
    assert set(cli._LAST_PHASE) <= documented, (
        f"the last-phase carrier holds fields cli.py does not write: {sorted(set(cli._LAST_PHASE) - documented)}")
    after_deny = dict(cli._LAST_PHASE)

    _call(home, PRE)
    assert set(cli._LAST_PHASE) <= documented, sorted(cli._LAST_PHASE)
    assert len(cli._LAST_PHASE) <= len(documented), f"the last-phase carrier grew: {cli._LAST_PHASE}"
    assert after_deny.get("decision") == "deny", f"the deny call did not record its decision: {after_deny}"
    assert cli._LAST_PHASE.get("decision") != "deny", (
        "the previous call's decision survived into the next call, so an action-log row would name a guard that did "
        f"not fire: {cli._LAST_PHASE}")


def test_no_hookbrake_environment_variable_is_left_behind(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text("compact_threshold_chars = 500\ndigest_min_chars = 0\n", encoding="utf-8")

    before = {k: v for k, v in os.environ.items() if k.startswith("HOOKBRAKE_")}
    _call(home, PRE)
    _call(home, DENY)
    _call(home, POST)
    after = {k: v for k, v in os.environ.items() if k.startswith("HOOKBRAKE_")}

    assert after == before, (
        "a hook call changed the HOOKBRAKE_* environment of the process that ran it, so the next call inherits a "
        f"different configuration: added/changed={ {k: after.get(k) for k in set(after) - set(before)} } "
        f"removed={sorted(set(before) - set(after))}")


@pytest.mark.parametrize("name", sorted(CARRIERS))
def test_every_named_carrier_still_exists(name):
    """The list above is only a guard while every name on it is real; a renamed carrier must fail here, not vanish."""
    CARRIERS[name]()  # AttributeError if the carrier was renamed or removed
