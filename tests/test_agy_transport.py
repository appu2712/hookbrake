"""The live transport, tested against a fake host so the wiring is proven before a signed-in session exists.

What is asserted here is everything that is not the provider: the exact argv, no shell, the model id being required, a
non-zero exit and a timeout raising rather than returning partial bytes, and the whole path through the durable ledger -
reserve, send once, archive, reconcile - with a fake stream the real usage reader accepts.
"""
from __future__ import annotations

import os

import json
import stat
import sys
from pathlib import Path

import pytest

from hookbrake import agy_transport, livegate, competitor_usage, pilot

FAKE = """#!{python}
import json, sys
args = sys.argv[1:]
if args[:1] == ["--print"] and "--model" in args:
    usage = {{"input_tokens": 1200, "output_tokens": 40, "thinking_tokens": 10,
              "cache_read_tokens": 300, "total_tokens": 1240}}
    print(json.dumps({{"event": "step", "text": "working"}}))
    print(json.dumps({{"event": "result", "result": {{"model": "{model}", "usage": usage}}}}))
    raise SystemExit(0)
print("unexpected argv", args, file=sys.stderr)
raise SystemExit(2)
"""


#: These tests drive a fake host binary, which is a POSIX shell script. Windows cannot execute it (WinError 193) and the
#: real host binary is not on the runner, so the behaviour under test cannot be exercised there. Declared, not silently
#: skipped: on a POSIX machine nothing changes, and on Windows the reason is printed with the skip.
pytestmark = pytest.mark.skipif(
    os.name == "nt",
    reason="drives a fake host binary written as a POSIX shell script; Windows cannot execute it and the real host "
           "binary is not present on the runner",
)

def call(*args, **kwargs):
    """A live call inside a real reservation, which is the only way the transport allows one."""
    with livegate.hold("test-ledger", 1) as token:
        return agy_transport.run_session(*args, token=token, **kwargs)


def _executable(path: Path, body: str) -> Path:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


@pytest.fixture
def fake_host(tmp_path):
    return _executable(tmp_path / "agy", FAKE.format(python=sys.executable, model="gemini-test-1"))


def test_the_command_is_an_argv_list_with_no_shell_and_requires_a_model(fake_host):
    cmd = agy_transport.build_command(fake_host, "fix the failing test", model="gemini-test-1", approve_tools=False)
    assert cmd[0] == str(fake_host) and "--print" in cmd and "--output-format" in cmd
    assert "fix the failing test" in cmd, "the prompt is one argv element, so it cannot become shell syntax"
    assert "--dangerously-skip-permissions" not in cmd, "unattended approval must be asked for explicitly"
    with pytest.raises(agy_transport.TransportError):
        agy_transport.build_command(fake_host, "x", model="", approve_tools=False)
    with pytest.raises(agy_transport.TransportError):
        agy_transport.build_command(fake_host, "   ", model="gemini-test-1", approve_tools=False)


def test_a_session_returns_raw_bytes_the_usage_reader_accepts(fake_host, tmp_path):
    raw = call(fake_host, tmp_path, "do the task", model="gemini-test-1")
    assert isinstance(raw, bytes) and raw
    events = [json.loads(line) for line in raw.splitlines() if line.strip()]
    usage = competitor_usage.antigravity_usage(events)
    assert usage and usage["total_tokens"] == 1240 and usage["provider_requests"] is None


def test_a_failed_session_raises_rather_than_returning_partial_bytes(tmp_path):
    broken = _executable(tmp_path / "agy-broken",
                         f"#!{sys.executable}\nimport sys\nprint('partial')\nsys.stderr.write('boom')\nsys.exit(3)\n")
    with pytest.raises(agy_transport.TransportError, match="exited 3"):
        call(broken, tmp_path, "x", model="gemini-test-1")


def test_a_timeout_raises(tmp_path):
    slow = _executable(tmp_path / "agy-slow", f"#!{sys.executable}\nimport time\ntime.sleep(5)\n")
    with pytest.raises(agy_transport.TransportError, match="timed out"):
        call(slow, tmp_path, "x", model="gemini-test-1", timeout_s=0.2)


def test_the_transport_plugs_into_the_durable_ledger(fake_host, tmp_path):
    tmp_path.chmod(0o700)
    plan = pilot.Plan("protocol-sha", "build-sha", "antigravity", "gemini-test-1", "grant-ref",
                      "2099-01-01T00:00:00+00:00", 60_000,
                      (("negative-canary", "A"), ("positive-canary", "B")))
    ledger = pilot.Ledger(tmp_path / "stage.db", plan)
    launch = pilot.Launch("protocol-sha", 1, "negative-canary", "A", "canary", 5_000,
                          "antigravity", "gemini-test-1", "build-sha", "adoption")
    seen = []

    def transport(spec):
        seen.append(spec.number)
        return call(fake_host, tmp_path, "canary", model=spec.model)

    outcome = ledger.dispatch(launch, transport, lambda _spec, _raw: "canary_passed")
    assert seen == [1], "the transport is reached exactly once"
    assert outcome["usage"]["total_tokens"] == 1240 and outcome["status"] == "canary_passed"
    assert (tmp_path / "stage.db.attempt-1.ndjson").exists(), "the raw stream is archived"
