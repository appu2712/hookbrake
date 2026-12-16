"""B3, B4, B5: the failure fingerprint, the two streams, and session identity.

B3 was: two runs whose failure messages matched but whose assertion values differed fingerprinted equal, so the
rerun delta said "same failures" exactly when the change mattered. Both directions are tested here, because a
fingerprint that is too strict silently disables the delta and that failure is invisible.

B4 was: stderr was joined into the text and any stderr marked the call an error. The new fields are additive; the
old merged `tool_output` and `is_error` are unchanged so existing callers keep working, and the outcome is
tri-state with "unknown" never defaulted to success.

B5 was: no host session id became the literal "default", so every such session shared one bucket and one
workspace's repeats blocked another's calls. With no host identity the stateful checks are declined for the call
and the refusal is recorded.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import adapters, rerun_delta  # noqa: E402


# ------------------------------------------------------------------ B3: the fingerprint

def _log(assert_line: str, frame: str = "tests/test_mod.py:12: in test_alpha", counts: str = "1 failed, 149 passed") -> str:
    return "\n".join([
        "=== test session starts ===",
        "FAILURES",
        "__________________ test_alpha __________________",
        frame,
        "    assert value == 2",
        assert_line,
        "short test summary info",
        "FAILED tests/test_mod.py::test_alpha - AssertionError: assert 1 == 2",
        f"= {counts} in 1.20s =",
    ]) + "\n"


def test_b3_identical_reruns_fingerprint_equal():
    """The too-strict direction: if this fails, the delta never fires and the feature is off."""
    a = rerun_delta.failure_signatures(_log("E   assert 1 == 2"))
    b = rerun_delta.failure_signatures(_log("E   assert 1 == 2"))
    assert a is not None and a == b


def test_b3_changed_assertion_value_fingerprints_differently():
    a = rerun_delta.failure_signatures(_log("E   assert 1 == 2"))
    b = rerun_delta.failure_signatures(_log("E   assert 1 == 3"))
    assert a["tests/test_mod.py::test_alpha"] != b["tests/test_mod.py::test_alpha"]


def test_b3_changed_frame_with_identical_messages_fingerprints_differently():
    a = rerun_delta.failure_signatures(_log("E   assert 1 == 2", frame="tests/test_mod.py:12: in test_alpha"))
    b = rerun_delta.failure_signatures(_log("E   assert 1 == 2", frame="tests/test_mod.py:31: in test_alpha"))
    assert a["tests/test_mod.py::test_alpha"] != b["tests/test_mod.py::test_alpha"]


def test_b3_non_pytest_output_still_declines():
    assert rerun_delta.failure_signatures("just some log\n") is None


# ------------------------------------------------------------------ B4: the streams

def _parse(response, **extra):
    payload = {"hook_event_name": "PostToolUse", "session_id": "s1", "tool_name": "Bash",
               "tool_response": response, "cwd": "/tmp/w", **extra}
    return adapters.parse_hook_event(json.dumps(payload))


def test_b4_stderr_is_separate_and_does_not_imply_failure():
    ev = _parse({"stdout": "a.txt", "stderr": "warning: deprecated"})
    assert ev.stdout == "a.txt"
    assert ev.stderr == "warning: deprecated"
    assert ev.outcome == "unknown"      # no exit status, no host flag: unknown, not success and not failure
    assert ev.is_error is False         # the old field is unchanged
    assert ev.tool_output == "a.txt\nwarning: deprecated"  # the old merged form still works for old callers


def test_b4_exit_status_decides_the_outcome():
    ok = _parse({"stdout": "done", "stderr": "warning: deprecated", "exit_code": 0})
    assert ok.outcome == "success" and ok.is_error is False and ok.exit_code == 0
    bad = _parse({"stdout": "", "stderr": "boom", "exitCode": 2})
    assert bad.outcome == "failure" and bad.exit_code == 2


def test_b4_host_flags_are_honoured_and_missing_evidence_is_unknown():
    assert _parse({"stdout": "x", "isError": True}).outcome == "failure"
    assert _parse({"stdout": "x", "success": True}).outcome == "success"
    ev = _parse("plain string output")
    assert ev.outcome == "unknown" and ev.stdout == "plain string output"


# ------------------------------------------------------------------ B5: session identity

def _post(extra):
    return adapters.parse_hook_event(json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Bash", **extra}))


def test_b5_no_host_identity_declines_stateful_checks_and_does_not_collide():
    a = _post({"cwd": "/tmp/one", "tool_response": {"stdout": "x"}})
    b = _post({"cwd": "/tmp/two", "tool_response": {"stdout": "x"}})
    assert a.session_id != b.session_id          # no shared "default" bucket
    assert a.session_identity == "none" and b.session_identity == "none"
    assert a.stateful_allowed is False and b.stateful_allowed is False
    assert "declined" in a.stateful_reason       # the refusal is recorded, not silent


def test_b5_host_identity_is_namespaced_not_used_raw():
    """P06.1: the host id is one component of the scope, never the scope itself.

    A host conversation id alone conflates two checkouts on one machine and one id used from two integrations. The
    scope is an opaque digest over the host id plus the exact project identity, worktree, branch, integration and
    policy generation, so it is stable for one session in one checkout and different everywhere else. The raw host id
    is not what state is keyed on and not what reaches model-visible text.
    """
    a = _post({"cwd": "/tmp/one", "session_id": "abc123", "tool_response": {"stdout": "x"}})
    b = _post({"cwd": "/tmp/one", "session_id": "abc123", "tool_response": {"stdout": "x"}})
    c = _post({"cwd": "/tmp/two", "session_id": "abc123", "tool_response": {"stdout": "x"}})
    assert a.session_id.startswith("hb-s-") and "abc123" not in a.session_id
    assert a.session_id == b.session_id, "one session in one checkout is one scope"
    assert a.session_id != c.session_id, "the same host id in another directory is another scope"
    assert a.session_identity == "host"
    assert a.stateful_allowed is True
    assert a.stateful_reason == ""
