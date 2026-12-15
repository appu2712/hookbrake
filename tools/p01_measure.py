"""P01 measurement: what the hook path does per host, before and after the sixth directive's 5.1.3 corrections.

Run it against any checkout, the same way the other measurement scripts in this directory run:

    HB_SRC=/path/to/tree/src python3 tools/p01_measure.py

It prints, for each host, the post-tool response the adapter produces and the accounting row the hook records, plus
the model-visible recovery note. Nothing here is a token measurement: these are local characters and record fields,
which is exactly what the finding is about.
"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SRC = os.environ.get("HB_SRC")
if SRC:
    sys.path.insert(0, SRC)

from hookbrake import cli  # noqa: E402
from hookbrake.config import HookBrakeConfig  # noqa: E402

SECRET = "AKIAIOSFODNN7EXAMPLE"


def big_log() -> str:
    lines = ["============================= test session starts ============================="]
    for i in range(400):
        lines += [f"tests/test_mod.py::test_case_{i} ____", f"E   assert {i} == {i + 1}",
                  f"tests/test_mod.py:{100 + i}: AssertionError"]
    lines += [f"FAILED tests/test_mod.py::test_case_{i}" for i in range(400)]
    return "\n".join(lines) + "\n"


def envelope(harness: str, body: str) -> dict:
    base = {"session_id": "probe", "tool_name": "Bash", "tool_input": {"command": "pytest -q"},
            "tool_response": {"stdout": body, "exitCode": 1}, "cwd": "."}
    if harness == "claude":
        base["hook_event_name"] = "PostToolUse"
    elif harness == "gemini":
        base["hook_event_name"] = "AfterTool"
    elif harness == "cursor":
        base["hook_event_name"] = "afterShellExecution"
        base["cursor_version"] = "2026.12.10-bbb5732"
    elif harness == "antigravity":
        base.pop("tool_name")
        base["toolCall"] = {"name": "run_command", "args": {"CommandLine": "pytest -q"}}
    return base


def run(harness: str, body: str):
    home = Path(tempfile.mkdtemp(prefix=f"p01-{harness}-"))
    out, err = io.StringIO(), io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(envelope(harness, body)).encode()), encoding="utf-8")
    with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home), "HOOKBRAKE_DISABLE": ""}), \
            mock.patch.object(sys, "stdin", stdin), redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["hook", "--harness", harness])
    rows = []
    db = home / "state.db"
    if db.exists():
        with sqlite3.connect(db) as conn:
            rows = conn.execute("SELECT event_type, chars_saved, reason FROM metrics ORDER BY rowid").fetchall()
    return code, out.getvalue(), err.getvalue(), rows, home


def main() -> int:
    print(f"src: {SRC or 'installed package'}")
    print(f"recovery_pointer default: {HookBrakeConfig().recovery_pointer!r}")
    print()
    for harness in ("claude", "gemini", "cursor", "codex", "antigravity"):
        code, out, err, rows, home = run(harness, big_log())
        print(f"== {harness} (exit {code})")
        payload = {}
        try:
            payload = json.loads(out) if out.strip() else {}
        except json.JSONDecodeError:
            payload = {"<unparsed>": out[:80]}
        replacement = []
        if "hookSpecificOutput" in payload and "updatedToolOutput" in payload["hookSpecificOutput"]:
            replacement.append(f"updatedToolOutput={len(payload['hookSpecificOutput']['updatedToolOutput'])} chars")
        if "modified_output" in payload:
            replacement.append(f"modified_output={len(payload['modified_output'])} chars")
        if payload.get("decision") == "deny":
            replacement.append(f"deny+reason={len(payload.get('reason', ''))} chars")
        print(f"   response: {replacement or 'no replacement'}")
        note = ""
        if "hookSpecificOutput" in payload:
            note = payload["hookSpecificOutput"].get("additionalContext", "")
        note = note or payload.get("warning", "") or payload.get("systemMessage", "")
        if note:
            leaks = str(home) in note
            print(f"   note: {len(note)} chars, absolute path present: {leaks}")
        acc = [r for r in rows if r[0] == "hook_accounting"]
        print(f"   hook_accounting: {acc or 'none'}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
