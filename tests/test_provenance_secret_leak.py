"""provenance.db must not be the one place a credential is kept in the clear.

The store records what a session read and what it touched, and the values it records are the
arguments of commands and the content of writes. A token pasted into a command line arrives here as
an extracted value - `git clone https://ghp_...@github.com/...` yields the URL, the host and a
package spec, all carrying the token - so without redaction on the way in, the token is written to a
file that outlives the session and that `hookbrake provenance` prints.

The shape is the canary test used elsewhere in the tree: put a recognizable secret through the
recording path the hook uses, then look for it in what the product stored. A control value that is
not a secret is checked too, so a pass cannot come from nothing being recorded.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from hookbrake import provenance
from hookbrake.provenance_store import ProvenanceStore, redact_values

GITHUB_PAT = "ghp_0123456789abcdefghijABCDEFGHIJ012345"
AWS_KEY = "AKIAIOSFODNN7EXAMPLE"
NOT_A_SECRET = "acme/repo.git"


def _record(home: Path, command: str, session: str = "s1") -> ProvenanceStore:
    """What the hook does with a command: the recording function, then the store it writes to."""
    store = ProvenanceStore(home)
    provenance.record_entry(store, session, "tool_input", "Bash", command, tool_name="Bash", command=command)
    return store


def test_a_token_typed_on_a_command_line_is_not_stored_verbatim(tmp_path):
    command = f"git clone https://{GITHUB_PAT}@github.com/{NOT_A_SECRET}"

    store = _record(tmp_path, command)

    entries = store.entries("s1")
    assert entries, "nothing was recorded, so this proves nothing"
    stored = [value for entry in entries for _kind, value in entry["values"]]
    assert stored, "the command yielded no values, so this proves nothing"
    assert not any(GITHUB_PAT in value for value in stored), "the token reached the store verbatim"
    assert any("REDACTED" in value for value in stored), "nothing was redacted"
    # The control: the rest of the value survives, so redaction is not blanking everything.
    assert any(NOT_A_SECRET in value for value in stored)


def test_the_bytes_on_disk_do_not_hold_the_token(tmp_path):
    _record(tmp_path, f"git clone https://{GITHUB_PAT}@github.com/{NOT_A_SECRET}")

    for name in ("provenance.db", "provenance.db-wal"):
        path = tmp_path / name
        if path.exists():
            assert GITHUB_PAT.encode() not in path.read_bytes(), f"the token is in {name}"


def test_a_secret_in_a_tool_result_is_redacted_too(tmp_path):
    store = ProvenanceStore(tmp_path)
    provenance.record_entry(store, "s1", "tool_result", "Bash",
                            f"AWS_SECRET_ACCESS_KEY={AWS_KEY}", tool_name="Bash")

    stored = [value for entry in store.entries("s1") for _kind, value in entry["values"]]

    assert stored, "nothing was recorded, so this proves nothing"
    assert not any(AWS_KEY in value for value in stored)


def test_redaction_is_strict_enough_for_an_assignment_on_a_command_line():
    # The generic assignment patterns are off by default and are the exact shape a secret takes in a
    # command line, which is why the store turns strict on.
    redacted = dict(redact_values([("literal", f"export GITHUB_TOKEN={AWS_KEY}")]))

    assert AWS_KEY not in redacted["literal"]


def test_the_stored_rows_themselves_are_redacted(tmp_path):
    store = ProvenanceStore(tmp_path)
    store.add_entry("s1", "tool_input", "Bash", "agent", [("url", f"https://{GITHUB_PAT}@github.com/x")])

    with sqlite3.connect(str(tmp_path / "provenance.db")) as conn:
        rows = conn.execute("SELECT values_json FROM entries").fetchall()

    assert rows, "the entry was not written, so this proves nothing"
    assert all(GITHUB_PAT not in row[0] for row in rows)


def test_an_approval_request_does_not_keep_the_secret_it_names(tmp_path):
    # The reason names the value that tripped the gate, and `hookbrake approve --list` prints it.
    store = ProvenanceStore(tmp_path)
    store.create_approval("req1", "s1", "digest", 0.0, f"a credential is leaving the machine ({GITHUB_PAT})")

    assert GITHUB_PAT not in store.approval("req1")["reason"]
    assert "REDACTED" in store.approval("req1")["reason"]


def test_a_baseline_value_is_redacted(tmp_path):
    store = ProvenanceStore(tmp_path)
    store.save_baseline("s1", [("file", f"https://{GITHUB_PAT}@github.com/acme/repo.git")])

    assert GITHUB_PAT not in store.baseline("s1")["file"].pop()


def test_every_value_bearing_column_is_covered():
    """The audit behind the fix: the only value-bearing writes are entries, baseline and an approval reason.

    The other two statements write a path, a trigger, a digest, a hash or a salt. If a sixth INSERT ever
    lands in this store, this list is what it has to answer to.
    """
    source = (Path(__file__).resolve().parents[1] / "src" / "hookbrake" / "provenance_store.py").read_text(
        encoding="utf-8")
    inserts = [line.strip() for line in source.splitlines() if "INSERT INTO" in line or "INSERT OR" in line]

    assert len(inserts) == 5, inserts
    assert any("INTO entries" in line for line in inserts)
    assert any("INTO baseline" in line for line in inserts)
    assert any("INTO approvals" in line for line in inserts)
    assert any("INTO writes" in line for line in inserts)
    assert any("INTO verifier" in line for line in inserts)
    # The three that carry a value redact it at the call site; this is the grep, made executable.
    assert source.count("redact_value(") >= 3
