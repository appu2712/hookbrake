"""Replay recorded tool calls through the current hook, to see what the hook would do now.

This is the offline half of the turn-count fix: it proves the hook's behaviour changed (no argument rewriting, so no
notice), not that a model would take fewer turns. A turn count needs a model, and live sessions are stopped.

    python tools/replay_hook.py --stream ~/hb-adaptive/run3/compare.db.attempt-4.ndjson
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake.cli import main  # noqa: E402


def commands(stream: Path):
    for line in stream.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        step = event.get("step_update") or {}
        if step.get("step_type") != "tool" or step.get("state") != "DONE":
            continue
        if step.get("tool_name") != "run_command":
            continue
        params = (step.get("tool_info") or {}).get("parameters") or {}
        command = params.get("CommandLine")
        if isinstance(command, str) and command.strip():
            yield command, str((step.get("tool_info") or {}).get("output", ""))


def decide(command: str, home: Path):
    raw = json.dumps({"hookEventName": "PreToolUse", "toolCall": {"id": "replay", "name": "run_command",
                                                                "args": {"CommandLine": command}},
                      "conversationId": "replay", "cwd": os.getcwd()})
    old_stdin, old_home = sys.stdin, os.environ.get("HOOKBRAKE_HOME")
    os.environ["HOOKBRAKE_HOME"] = str(home)
    sys.stdin = io.StringIO(raw)
    buffer = io.StringIO()
    try:
        with redirect_stdout(buffer):
            code = main(["hook", "--harness", "antigravity"])
    finally:
        sys.stdin = old_stdin
        if old_home is None:
            os.environ.pop("HOOKBRAKE_HOME", None)
        else:
            os.environ["HOOKBRAKE_HOME"] = old_home
    out = buffer.getvalue().strip()
    payload = json.loads(out) if out else {}
    return code, payload


def main_replay(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stream", required=True)
    parser.add_argument("--home", default=None)
    args = parser.parse_args(argv)
    home = Path(args.home) if args.home else Path(os.environ.get("TMPDIR", "/tmp")) / "hb-replay-home"
    rewrites = denied = noticed = 0
    total = 0
    for command, recorded_output in commands(Path(args.stream)):
        total += 1
        code, payload = decide(command, home)
        if payload.get("overwrite"):
            rewrites += 1
        if payload.get("decision") == "deny":
            denied += 1
        if "pre-tool hook changed the arguments" in recorded_output:
            noticed += 1
    print(json.dumps({"run_commands_replayed": total, "rewrites_now": rewrites, "denials_now": denied,
                      "outputs_that_carried_the_notice_when_recorded": noticed,
                      "notice_would_appear_now": rewrites > 0}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main_replay())
