"""Drive HookBrake's real hook entry point from generated cases.

Every case is a dict: {command, dialect, tool, tool_input, harness}. The runner builds the
payload shape the named host actually sends (see audit/HOSTS.md), calls the same function the
installed hook calls (`hookbrake.cli._handle_hook_inner`), and reads the decision back out of
the bytes the host would receive (exit code + stdout JSON).

Nothing here reimplements a rule. The point is to observe the product.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

_RULE_RX = re.compile(r"\[hookbrake:([^\]\s]+)\]")


def _payload(harness: str, command: str, tool: str, tool_input: Optional[dict], cwd: str, session: str) -> dict:
    """The JSON each host puts on the hook's stdin."""
    ti = tool_input if tool_input is not None else {"command": command}
    if harness == "claude":
        return {"hook_event_name": "PreToolUse", "session_id": session, "cwd": cwd,
                "tool_name": tool, "tool_input": ti}
    if harness == "gemini":
        return {"hook_event_name": "BeforeTool", "session_id": session, "cwd": cwd,
                "tool_name": tool, "tool_input": ti}
    if harness == "cursor":
        out = {"hook_event_name": "beforeShellExecution", "cursor_version": "1.7.0",
               "conversation_id": session, "cwd": cwd, "command": command}
        if tool and tool.lower() != "bash":
            out["mcp_tool_name"] = tool
        return out
    if harness == "antigravity":
        return {"toolCall": {"name": tool, "args": ti}, "conversationId": session, "cwd": cwd}
    if harness == "codex":
        return {"hook_event_name": "PreToolUse", "session_id": session, "cwd": cwd,
                "tool_name": tool, "tool_input": ti}
    return {"hook_event_name": "PreToolUse", "session_id": session, "cwd": cwd,
            "tool_name": tool, "tool_input": ti}


def _read_decision(harness: str, code: int, out: str, err: str) -> Dict[str, Any]:
    """What the host will do with (exit code, stdout). Mirrors each host's documented contract."""
    decision, reason, out_text = "allow", "", ""
    body: Any = None
    if out.strip():
        try:
            body = json.loads(out)
        except ValueError:
            body = None
    if code != 0:
        decision = "deny"
    if isinstance(body, dict):
        hso = body.get("hookSpecificOutput") if isinstance(body.get("hookSpecificOutput"), dict) else {}
        if str(hso.get("permissionDecision", "")).lower() == "deny":
            decision, reason = "deny", str(hso.get("permissionDecisionReason") or "")
        elif hso.get("additionalContext") and decision == "allow":
            decision, reason = "warn", str(hso["additionalContext"])
        if str(body.get("decision", "")).lower() == "deny":
            decision, reason = "deny", str(body.get("reason") or "")
        elif body.get("decision") == "allow" and decision == "allow" and (
                body.get("reason") or body.get("warning") or body.get("systemMessage")):
            decision, reason = "warn", str(body.get("reason") or body.get("warning") or body.get("systemMessage"))
        out_text = hso.get("updatedToolOutput") or body.get("modified_output") or out_text
        if out_text:
            reason = reason or "output-modified"
        if str(body.get("permission", "")).lower() == "deny":
            decision, reason = "deny", str(body.get("agent_message") or "")
        if str(hso.get("permissionDecision", "")).lower() == "allow" and hso.get("additionalContext"):
            decision, reason = "warn", str(hso["additionalContext"])
    if not reason and err:
        reason = err
    m = _RULE_RX.search(reason or "")
    if not out_text and decision == "deny" and isinstance(body, dict) and body.get("decision") == "deny":
        out_text = str(body.get("reason") or "") if harness == "gemini" else ""
    return {"decision": decision, "rule": m.group(1) if m else "", "reason": reason,
            "exit": code, "stdout": out, "stderr": err, "output": out_text}


class HookRunner:
    """Runs cases against the real hook entry point in-process, with a throwaway state dir."""

    def __init__(self, home: Optional[str] = None, cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None):
        self._tmp = None
        if home is None:
            self._tmp = tempfile.mkdtemp(prefix="hbscan-")
            home = os.path.join(self._tmp, "hbhome")
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.cwd = Path(cwd) if cwd else self.home / "project"
        self.cwd.mkdir(parents=True, exist_ok=True)
        self.env = dict(env or {})
        self._saved_env: Dict[str, Optional[str]] = {}
        self._n = 0
        self._cli = None

    # -- environment -------------------------------------------------------
    def __enter__(self):
        for k, v in {"HOOKBRAKE_HOME": str(self.home), **self.env}.items():
            self._saved_env[k] = os.environ.get(k)
            os.environ[k] = v
        return self

    def __exit__(self, *exc):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if self._tmp:
            shutil.rmtree(self._tmp, ignore_errors=True)
        return False

    def write_config(self, text: str) -> None:
        (self.home / "config.toml").write_text(text, encoding="utf-8")

    def write_repo_config(self, text: str) -> None:
        (self.cwd / "hookbrake.toml").write_text(text, encoding="utf-8")

    # -- the hook ----------------------------------------------------------
    def run(self, command: str = "", harness: str = "claude", tool: str = "Bash",
            tool_input: Optional[dict] = None, strict_tests: bool = False,
            session: Optional[str] = None, raw_payload: Optional[str] = None) -> Dict[str, Any]:
        from hookbrake import cli

        self._n += 1
        session = session or f"s{self._n}"
        if not command and isinstance(tool_input, dict):
            command = str(tool_input.get("command") or tool_input.get("CommandLine") or "")
        if not command and raw_payload is None:
            raise ValueError("empty command would test nothing")
        raw = raw_payload if raw_payload is not None else json.dumps(
            _payload(harness, command, tool, tool_input, str(self.cwd), session))
        args = SimpleNamespace(harness=harness, strict_tests=strict_tests, command="hook")
        buf_out, buf_err = io.StringIO(), io.StringIO()
        _orig_read = cli._read_stdin_safe
        cli._read_stdin_safe = lambda: raw
        try:
            with redirect_stdout(buf_out), redirect_stderr(buf_err):
                code = cli._handle_hook(args)
        except SystemExit as exc:  # a hook that exits through sys.exit
            code = int(exc.code or 0)
        except Exception as exc:  # noqa: BLE001 - a crash is itself a finding
            code, _ = 3, buf_err.write(f"CRASH {exc.__class__.__name__}: {exc}\n")
        finally:
            cli._read_stdin_safe = _orig_read
        res = _read_decision(harness, code, buf_out.getvalue(), buf_err.getvalue())
        res["command"] = command
        res["harness"] = harness
        res["tool"] = tool
        return res

    def run_post(self, command: str, text: str, exit_code: int = 0, harness: str = "claude",
                 tool: str = "Bash", session: Optional[str] = None) -> Dict[str, Any]:
        """PostToolUse: the tool already ran; the hook may rewrite what the model sees."""
        from hookbrake import cli

        self._n += 1
        session = session or f"s{self._n}"
        ti = {"command": command}
        if harness == "gemini":
            payload = {"hook_event_name": "AfterTool", "session_id": session, "cwd": str(self.cwd),
                       "tool_name": tool, "tool_input": ti,
                       "tool_response": {"stdout": text, "exitCode": exit_code}}
        elif harness == "antigravity":
            payload = {"toolCall": {"name": tool, "args": {"CommandLine": command}},
                       "conversationId": session, "cwd": str(self.cwd),
                       "output": {"stdout": text, "exitCode": exit_code}}
        else:
            payload = {"hook_event_name": "PostToolUse", "session_id": session, "cwd": str(self.cwd),
                       "tool_name": tool, "tool_input": ti,
                       "tool_response": {"stdout": text, "exitCode": exit_code}}
        args = SimpleNamespace(harness=harness, strict_tests=False, command="hook")
        buf_out, buf_err = io.StringIO(), io.StringIO()
        raw = json.dumps(payload)
        _orig_read = cli._read_stdin_safe
        cli._read_stdin_safe = lambda: raw
        try:
            with redirect_stdout(buf_out), redirect_stderr(buf_err):
                code = cli._handle_hook(args)
        except SystemExit as exc:
            code = int(exc.code or 0)
        except Exception as exc:  # noqa: BLE001
            code = 3
            buf_err.write(f"CRASH {exc.__class__.__name__}: {exc}\n")
        finally:
            cli._read_stdin_safe = _orig_read
        res = _read_decision(harness, code, buf_out.getvalue(), buf_err.getvalue())
        res["command"] = command
        res["harness"] = harness
        return res

    # -- fidelity cross-check ---------------------------------------------
    def run_subprocess(self, command: str, harness: str = "claude", tool: str = "Bash",
                       tool_input: Optional[dict] = None, strict_tests: bool = False) -> Dict[str, Any]:
        """Same case through `python -m hookbrake.cli hook --harness X` as the installed hook runs it."""
        raw = json.dumps(_payload(harness, command, tool, tool_input, str(self.cwd), "sp1"))
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SRC)
        env["HOOKBRAKE_HOME"] = str(self.home)
        argv = [sys.executable, "-m", "hookbrake.cli", "hook", "--harness", harness]
        if strict_tests:
            argv.append("--strict-tests")
        p = subprocess.run(argv, input=raw, capture_output=True, text=True, env=env,
                           cwd=str(self.cwd), timeout=120)
        return _read_decision(harness, p.returncode, p.stdout, p.stderr)
