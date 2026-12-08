"""Tests for the optional rate-limit warning (ratelimit.py)."""
from __future__ import annotations

import time

import pytest

from hookbrake.adapters import HarnessType, HookEvent
from hookbrake.config import HookBrakeConfig
from hookbrake.ratelimit import output_warning, repeat_warning, scan_output
from hookbrake.state import StateStore


def ev(output="", cmd=None):
    return HookEvent(
        harness=HarnessType.CLAUDE,
        phase="post_tool" if output else "pre_tool",
        tool_name="Bash",
        tool_input={"command": cmd} if cmd else {},
        tool_output=output,
        session_id="s1",
        cwd="/tmp",
    )


@pytest.fixture()
def store(tmp_path):
    return StateStore(tmp_path / "state.db")


def cfg(on=True):
    c = HookBrakeConfig()
    c.rate_limit_warning = on
    return c


def test_off_by_default(store):
    assert output_warning(ev(output="HTTP 429 too many requests"), store, cfg(on=False)) == ""


@pytest.mark.parametrize("text,label", [
    ("Error: HTTP 429 from api.example", "429"),
    ("rate limit exceeded, slow down", "rate"),
    ("Too Many Requests", "too many"),
    ("quota exceeded for this model", "quota"),
    ("Retry-After: 30", "retry-after"),
    ("Request throttled by upstream", "throttl"),
])
def test_output_signals_detected(text, label):
    assert label.lower() in scan_output(text).lower()


def test_clean_output_quiet(store):
    assert scan_output("all tests passed") == ""
    assert output_warning(ev(output="all tests passed"), store, cfg()) == ""


def test_output_warning_once_per_session(store):
    e = ev(output="HTTP 429 too many requests")
    assert "rate limiting" in output_warning(e, store, cfg())
    assert output_warning(e, store, cfg()) == ""  # second time: quiet


def test_repeat_warning_fires_after_n_fast_repeats(store):
    c = cfg()
    e = ev(cmd="curl https://api.example/x")
    now = time.time()
    for i in range(4):  # 4 prior identical calls inside the window; the 5th is happening now
        store.record_call(session_id="s1", tool_name="Bash", args_hash=__import__("hookbrake.circuit_breaker", fromlist=["_hash_args"])._hash_args("Bash", {"command": "curl https://api.example/x"}), git_hash="", output_hash="", is_error=False, target_key="")
    w = repeat_warning(e, store, c)
    assert "rate limits" in w
    assert repeat_warning(e, store, c) == ""  # once per session


def test_repeat_quiet_below_threshold(store):
    c = cfg()
    e = ev(cmd="curl https://api.example/x")
    w = repeat_warning(e, store, c)
    assert w == ""


def test_repeat_ignores_old_calls(store, monkeypatch):
    c = cfg()
    c.rate_limit_repeat_window_secs = 60
    h = __import__("hookbrake.circuit_breaker", fromlist=["_hash_args"])._hash_args("Bash", {"command": "x"})
    for i in range(6):
        store.record_call(session_id="s1", tool_name="Bash", args_hash=h, git_hash="", output_hash="", is_error=False, target_key="")
    # backdate the recorded calls outside the window
    conn = store._connect()
    with store._connect() as cn:
        cn.execute("UPDATE tool_calls SET ts = ? WHERE session_id = 's1'", (time.time() - 3600,))
    assert repeat_warning(ev(cmd="x"), store, c) == ""


def test_feature_disabled_env(store, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_DISABLE", "ratelimit")
    from hookbrake.features import run_feature
    assert run_feature("ratelimit", lambda: "ran", "", store, "s1") == ""


def test_failsafe_on_store_error():
    c = cfg()
    assert output_warning(ev(output="HTTP 429"), None, c) == ""  # no store: quiet, never raises
    assert repeat_warning(ev(cmd="x"), None, c) == ""
