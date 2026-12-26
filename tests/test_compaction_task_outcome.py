"""HB-07: does the compacted output still answer the question the task needed answered?

The audit's objection to "the failure line is preserved" is that retained lines are not the measure: the
measure is whether a reader - model or human - can still finish the task from what is left. This file makes
that testable without a model call.

Each case is a realistic output plus a task: a small set of questions whose answers exist at specific places
in the output. The questions are answered by a deterministic extractor over the compacted text, so the test
fails when a decisive fact is dropped and passes only when it survives. That is a proxy for the model
reading the digest, and it is stated as a proxy: it proves the facts are still there, not that a model
would notice them.
"""
from __future__ import annotations

import re

import pytest

from hookbrake.compactor import compact_output


def _pytest_output() -> str:
    lines = ["=== test session starts ===", "collected 320 items"]
    lines += [f"tests/test_api.py::test_route_{i:03d} PASSED [{i * 100 // 320}%]" for i in range(1, 160)]
    lines += ["tests/test_api.py::test_auth_expiry FAILED [ 50%]",
              "=================================== FAILURES ===================================",
              "___________________________ test_auth_expiry ___________________________",
              "    def test_auth_expiry():",
              "        token = make_token(expires_in=-1)",
              ">       assert client.get('/me', token=token).status_code == 200",
              "E       AssertionError: assert 401 == 200",
              "E        +  where 401 = <Response [401]>.status_code",
              "tests/test_api.py:88: AssertionError"]
    lines += [f"tests/test_api.py::test_route_{i:03d} PASSED [{i * 100 // 320}%]" for i in range(161, 320)]
    lines += ["=========================== short test summary info ============================",
              "FAILED tests/test_api.py::test_auth_expiry - AssertionError: assert 401 == 200",
              "1 failed, 319 passed in 4.12s"]
    return "\n".join(lines) + "\n"


def _go_output() -> str:
    lines = []
    for i in range(120):
        lines.append(f"=== RUN   TestBilling_{i:03d}")
        if i == 47:
            lines += ["    billing_test.go:42: expected status 200, got 500",
                      f"--- FAIL: TestBilling_{i:03d} (0.01s)"]
        else:
            lines.append(f"--- PASS: TestBilling_{i:03d} (0.00s)")
    lines += ["FAIL\texample.com/billing\t1.52s"]
    return "\n".join(lines) + "\n"


def _docker_build_output() -> str:
    lines = [f"Step {i}/40 : RUN go build -tags production -ldflags '-s -w' -o /app/bin/server ./cmd/server"
             for i in range(1, 30)]
    lines += [f" ---> Running in {i:012x}" for i in range(1, 30)]
    lines += ["Step 30/40 : RUN npm ci",
              "npm ERR! code ERESOLVE",
              "npm ERR! ERESOLVE unable to resolve dependency tree",
              "npm ERR! Found: react@18.3.1",
              "npm ERR! Could not resolve dependency: peer react@^17.0.0 from react-dom@17.0.2",
              "The command '/bin/sh -c npm ci' returned a non-zero code: 1"]
    return "\n".join(lines) + "\n"


def _mypy_output() -> str:
    lines = [f"src/module_{i:03d}.py:12: error: Incompatible return value type (got \"int\", expected \"str\")"
             for i in range(1, 40)]
    lines += ["src/core/loader.py:117: error: Cannot find implementation or library stub for module named \"yaml\"",
              "Found 40 errors in 40 files (checked 210 source files)"]
    return "\n".join(lines) + "\n"


CASES = [
    # name, output, the facts a reader needs, and a regex each fact must satisfy in the compacted text
    ("pytest-failure", _pytest_output(),
     ["test_auth_expiry", "assert 401 == 200", "tests/test_api.py:88", "1 failed"]),
    ("go-failure", _go_output(),
     ["TestBilling_047", "expected status 200, got 500", "billing_test.go:42"]),
    ("docker-npm-eresolve", _docker_build_output(),
     ["ERESOLVE", "react-dom@17.0.2", "non-zero code: 1"]),
    ("mypy-stub", _mypy_output(),
     ["Cannot find implementation or library stub for module named \"yaml\"", "loader.py:117", "Found 40 errors"]),
]


@pytest.mark.parametrize("name,output,facts", [(c[0], c[1], c[2]) for c in CASES], ids=[c[0] for c in CASES])
def test_the_compacted_output_still_answers_the_task(name, output, facts):
    res = compact_output(output, threshold_chars=2000)
    assert res.was_compacted, f"{name}: nothing was compacted, so the case tests nothing"
    missing = [fact for fact in facts if fact not in res.text]
    assert missing == [], f"{name}: the digest dropped decisive facts {missing}\n--- digest ---\n{res.text[:1500]}"


@pytest.mark.parametrize("name,output,facts", [(c[0], c[1], c[2]) for c in CASES], ids=[c[0] for c in CASES])
def test_the_digest_is_actually_smaller(name, output, facts):
    """The other half: a 'digest' that keeps everything is a passthrough wearing a digest's name."""
    res = compact_output(output, threshold_chars=2000)
    assert res.final_chars < res.original_chars * 0.6, (
        f"{name}: kept {res.final_chars} of {res.original_chars} characters, which is not a digest")


def _stack_trace_output() -> str:
    """A traceback whose decisive line sits in the middle: the frames before and after it are noise."""
    lines = ["Traceback (most recent call last):"]
    lines += [f'  File "/app/pkg/mod{i}.py", line {i}, in handler_{i}' for i in range(120)]
    lines += ['  File "/app/pkg/core/payments.py", line 412, in charge',
              "    raise InsufficientFunds(account.id)",
              "pkg.core.errors.InsufficientFunds: account 9912 has balance 0"]
    lines += [f'  File "/app/pkg/after{i}.py", line {i}, in later_{i}' for i in range(120)]
    return "\n".join(lines) + "\n"


def test_a_tracebacks_decisive_line_survives_a_fold():
    """The exception is the answer, and it sits in the middle of a long frame list, not at either end."""
    output = _stack_trace_output()
    res = compact_output(output, threshold_chars=2000)
    assert res.was_compacted, "nothing was compacted, so the case tests nothing"
    assert "InsufficientFunds: account 9912 has balance 0" in res.text, (
        "the exception line was dropped by the fold\n--- digest ---\n" + res.text[:1200])
    assert "raise InsufficientFunds(account.id)" in res.text, "the raise site was dropped"
    assert res.final_chars < res.original_chars * 0.8


def test_a_successful_run_does_not_hide_a_later_failure():
    """The task after a green run is 'run the next thing'; the failure that follows must still be visible."""
    output = _pytest_output().replace("1 failed, 319 passed", "320 passed").replace(
        "tests/test_api.py::test_auth_expiry FAILED [ 50%]", "tests/test_api.py::test_auth_expiry PASSED [ 50%]")
    output += "".join(f"tests/test_more.py::test_{i} PASSED [{i}%]\n" for i in range(200))
    output += "FAILED tests/test_more.py::test_199 - RuntimeError: disk full\n2 failed, 517 passed in 9.1s\n"
    res = compact_output(output, threshold_chars=2000)
    assert res.was_compacted
    assert "disk full" in res.text, "the failure at the end of a long green run was dropped"
