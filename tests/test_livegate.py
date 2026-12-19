"""Correction 9: no host call without a live reservation, and no way to forge one."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import agy_transport, livegate, pilot  # noqa: E402
#: These drive the Antigravity host binary, which is a POSIX shell script in the tests. Windows cannot execute it
#: (WinError 193) and the real host binary is not on the runner, so the behaviour under test cannot be exercised there.
#: Declared rather than silently skipped; unchanged on a POSIX machine.
POSIX_HOST = pytest.mark.skipif(
    os.name == "nt",
    reason="drives a fake host binary written as a POSIX shell script; Windows cannot execute it and the real host "
           "binary is not present on the runner",
)

PROTOCOL, BUILD = "p", "b"


def plan():
    return pilot.Plan(PROTOCOL, BUILD, "antigravity", "m", "grant", "2099-01-01T00:00:00+00:00", 1000,
                      (("negative-canary", "canary"), ("positive-canary", "canary")))


def launch(number=1, task="negative-canary"):
    return pilot.Launch(PROTOCOL, number, task, "canary", "canary", 500, "antigravity", "m", BUILD)


def result(tokens=100):
    import json
    return json.dumps({"event": "result", "result": {"usage": {
        "input_tokens": 80, "output_tokens": 20, "cache_read_tokens": 0, "thinking_tokens": 0,
        "total_tokens": tokens}}}).encode()


def fake_host(tmp_path):
    path = tmp_path / "agy"
    path.write_text("#!/bin/sh\necho '{\"event\": \"result\", \"result\": {\"usage\": {\"input_tokens\": 80, "
                    "\"output_tokens\": 20, \"cache_read_tokens\": 0, \"thinking_tokens\": 0, \"total_tokens\": 100}}}'\n")
    path.chmod(0o755)
    return path


def test_a_host_call_outside_a_reservation_is_refused_before_the_host_starts(tmp_path):
    host = fake_host(tmp_path)
    with pytest.raises(pilot.Blocked):
        agy_transport.run_session(host, tmp_path, "hello", model="m")
    # A boolean or a made-up tuple is not a token.
    with pytest.raises(pilot.Blocked):
        agy_transport.run_session(host, tmp_path, "hello", model="m", token=True)
    with pytest.raises(pilot.Blocked):
        agy_transport.run_session(host, tmp_path, "hello", model="m", token=("x", 1))


@POSIX_HOST
def test_a_held_reservation_lets_the_call_through_and_is_dropped_afterwards(tmp_path):
    host = fake_host(tmp_path)
    with livegate.hold(tmp_path / "l.db", 1) as token:
        assert agy_transport.run_session(host, tmp_path, "hello", model="m", token=token)
    with pytest.raises(pilot.Blocked):
        agy_transport.run_session(host, tmp_path, "hello", model="m", token=token)


@POSIX_HOST
def test_the_token_is_scoped_to_one_attempt(tmp_path):
    host = fake_host(tmp_path)
    with livegate.hold(tmp_path / "l.db", 1) as token:
        with pytest.raises(pilot.Blocked):
            agy_transport.run_session(host, tmp_path, "hello", model="m", token=(str(tmp_path / "l.db"), 2))
        assert agy_transport.run_session(host, tmp_path, "hello", model="m", token=token)


@POSIX_HOST
def test_dispatch_holds_the_reservation_for_exactly_the_attempt_it_runs(tmp_path):
    tmp_path.chmod(0o700)
    host = fake_host(tmp_path)
    ledger = pilot.Ledger(tmp_path / "l.db", plan())
    seen = []

    def transport(spec, token):
        livegate.require(token)
        seen.append(spec.number)
        return agy_transport.run_session(host, tmp_path, "hello", model="m", token=token)

    livegate.dispatch(ledger, launch(), transport, lambda _s, _r: "canary_passed")
    assert seen == [1]
    # After the dispatch returns, nothing is held.
    assert livegate._ACTIVE == set()
