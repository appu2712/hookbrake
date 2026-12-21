"""Directive 325 negative controls that sit on the host contract: an unsupported event and a missing artifact.

A hook runs inside somebody else's session. An event shape it does not recognise must produce the host's no-op, not a
traceback and not an invented decision, and a retrieval handle that no longer resolves must fail loudly with a reason
instead of printing nothing or a partial payload.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "noisy_pytest_1fail59pass.txt"
PY_EXE = sys.executable


def _env(tmp_path: Path) -> dict:
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text("compact_threshold_chars = 500\ndigest_min_chars = 0\n")
    return {**os.environ, "PYTHONPATH": str(ROOT / "src"), "HOOKBRAKE_HOME": str(home)}


def _hook(env: dict, payload: str) -> subprocess.CompletedProcess:
    return subprocess.run([PY_EXE, "-m", "hookbrake.cli", "hook"], env=env, input=payload,
                          capture_output=True, text=True, timeout=120)


@pytest.mark.parametrize("payload", [
    '{"totally": "unrelated"}',
    "not json at all",
], ids=["unrelated", "not-json"])
def test_an_event_the_hook_does_not_understand_is_denied_not_ignored(tmp_path, payload):
    """CONTRACT CHANGE, 21 Dec, ordered by the user: fail closed on a payload we cannot read.

    This test used to assert a noop. Fail-open means the guard is silently absent - the user believes they are
    protected and is not - so an unreadable payload now denies, and the reason names the cause, `hookbrake doctor`
    and the escape (`hookbrake disable --host <name>`). What does not change: the hook must never fail the host
    session with a traceback, and it must never invent a decision for an event it cannot read.
    """
    out = _hook(_env(tmp_path), payload)
    assert "Traceback" not in out.stderr, "a traceback in a hook breaks the host's turn"
    assert out.returncode == 2, f"an unreadable payload must deny ({out.stderr[:200]})"
    assert "[hookbrake:unreadable-payload]" in (out.stdout + out.stderr)
    assert "hookbrake disable --host" in (out.stdout + out.stderr)


@pytest.mark.parametrize("payload", ["", '{"hook_event_name": "PostToolUse"}'],
                         ids=["empty", "post-tool-with-nothing-in-it"])
def test_a_payload_with_nothing_to_judge_stays_a_noop(tmp_path, payload):
    """Nothing to read is not the same as something we cannot read.

    An empty stdin is not a tool call, and a post-tool event carries no command to judge and cannot block anything.
    Neither is evidence that the host changed its shape, so neither denies.
    """
    out = _hook(_env(tmp_path), payload)
    assert out.returncode == 0, f"a hook must not fail the host session ({out.stderr[:200]})"
    assert "Traceback" not in out.stderr
    assert out.stdout.strip() == ""


def test_a_handle_that_does_not_resolve_fails_loudly_with_a_reason(tmp_path):
    env = _env(tmp_path)
    out = subprocess.run([PY_EXE, "-m", "hookbrake.cli", "retrieve", "hb-000000000000"], env=env,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode != 0, "a missing artifact is a failure, not an empty success"
    assert out.stdout.strip() == "", "nothing may be printed as if it were the recovered payload"
    assert "No stored output" in out.stderr and "hb-000000000000" in out.stderr
    assert "Traceback" not in out.stderr


def test_two_different_payloads_never_share_a_recovery_handle(tmp_path):
    env = _env(tmp_path)
    base = FIXTURE.read_text(encoding='utf-8')
    handles = []
    for name, failing in (("a", "test_alpha_case"), ("b", "test_beta_case")):
        target = tmp_path / f"{name}.log"
        target.write_text(base.replace("test_empty_name_not_allowed", failing), encoding="utf-8")
        out = subprocess.run([PY_EXE, "-m", "hookbrake.cli", "compact", str(target), "--save-artifacts", "--json"],
                             env=env, capture_output=True, text=True, timeout=120)
        assert out.returncode == 0, out.stderr
        handles.append(json.loads(out.stdout)["handle"])
    assert all(handles), handles
    assert handles[0] != handles[1], "different payloads must not share a recovery handle"
