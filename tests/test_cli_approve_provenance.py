"""The two commands the gate adds, driven the way a user drives them.

`hookbrake approve` and `hookbrake provenance` are the whole user-facing surface of the provenance gate, and until now
nothing named either command: the approval rules were tested at the `approvals` module level and the log at the store
level, so the command layer - argument handling, what it prints, what it exits with - was untested. The acceptance
matrix lists every command with the test files that name it, and both of these were in the table without one.

`hookbrake selfcheck` remains NO TEST in that matrix on purpose: proving a host enforces a decision needs a host, and
no host exists in this environment, so a test here would be testing a fake.
"""
from __future__ import annotations

import io
import json
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import pytest

from hookbrake import approvals, cli
from hookbrake.provenance_store import ProvenanceStore


@pytest.fixture()
def home(tmp_path, monkeypatch):
    h = tmp_path / "hb"
    h.mkdir()
    monkeypatch.setenv("HOOKBRAKE_HOME", str(h))
    return h


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as exc:  # a parser-level refusal exits rather than returning
            code = int(exc.code or 0)
    return code, out.getvalue(), err.getvalue()


def _pending(home: Path, reason: str = "a credential is leaving the machine") -> str:
    store = ProvenanceStore(home)
    return approvals.create_request(store, "s1", "digest-1", reason)


def test_provenance_prints_the_entries_of_a_session(home):
    store = ProvenanceStore(home)
    store.add_entry("s1", "tool_input", "Bash", "agent", [("literal", "release-2026-12-26")])

    code, out, _err = _run(["provenance", "--session", "s1"])

    assert code == 0
    assert "release-2026-12-26" in out


def test_provenance_says_so_when_a_session_has_no_entries(home):
    code, out, _err = _run(["provenance", "--session", "nothing-here"])

    assert code == 0
    assert "No entries recorded" in out


def test_approve_list_shows_a_pending_request(home):
    request_id = _pending(home)

    code, out, _err = _run(["approve", "--list"])

    assert code == 0
    assert request_id in out


def test_approve_without_a_passphrase_set_approves_nothing(home):
    request_id = _pending(home)

    with mock.patch.object(sys, "stdin", io.StringIO("anything\n")):
        code, out, err = _run(["approve", request_id])

    assert code != 0
    assert "No approval passphrase is set" in (out + err)


def test_approve_with_the_right_passphrase_marks_the_request(home):
    request_id = _pending(home)
    approvals.init_verifier(ProvenanceStore(home), "correct horse battery")

    with mock.patch("getpass.getpass", return_value="correct horse battery"):
        code, out, err = _run(["approve", request_id])

    assert code == 0, out + err
    record = ProvenanceStore(home).approval(request_id)
    assert record["approved"] in (1, True)


def test_approve_with_the_wrong_passphrase_approves_nothing(home):
    request_id = _pending(home)
    approvals.init_verifier(ProvenanceStore(home), "correct horse battery")

    with mock.patch("getpass.getpass", return_value="wrong horse battery"):
        code, out, err = _run(["approve", request_id])

    assert code != 0
    assert "does not match" in (out + err)
    assert ProvenanceStore(home).approval(request_id)["approved"] in (0, False)


def test_approve_a_request_that_does_not_exist_is_refused(home):
    code, out, err = _run(["approve", "no-such-request"])

    assert code != 0
    assert "No approval request" in (out + err)


def test_the_two_commands_are_in_the_parser_the_matrix_reads(home):
    # The matrix is generated from the parser, so a command that is reachable only by accident is not covered.
    from hookbrake.cli import build_parser

    parser = build_parser()
    subcommands = set()
    for action in parser._actions:
        if hasattr(action, "choices") and action.choices:
            subcommands.update(action.choices)
    assert {"approve", "provenance"} <= subcommands
    assert json.dumps(sorted(subcommands))
