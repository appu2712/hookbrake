"""The Antigravity transport for a live measurement, and nothing else.

This module exists so the only thing missing from a live run is a signed-in session. It builds the command, runs it in a
materialised workspace, and returns the host's raw stdout bytes for the ledger to archive and reconcile. It never reads
credentials, never prints a secret, and never decides a permission for itself: unattended tool approval is an explicit
parameter that the frozen plan must name.

The command is a list, never a shell string, so a prompt cannot become shell syntax.

Usage is read from the single terminal event the stream carries, `{"event": "result", "result": {...}}`; the reader in
`competitor_usage.antigravity_usage` takes the counters from inside that object and returns unknown - never zero - when
the terminal event is missing, duplicated or inconsistent.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Optional, Sequence


class TransportError(RuntimeError):
    """A session that did not complete. The ledger keeps its reservation, so no retry happens by accident."""


def build_command(host, prompt: str, *, model, approve_tools: bool, extra: Sequence[str] = ()) -> list:
    """The exact argv for one non-interactive session. No shell, no interpolation, no hidden defaults.

    `model=None` is only for the canary: the model id does not exist yet, so no --model is passed and the host answers
    with whatever it would use by default, which the stream then reports. Every comparison session passes an explicit
    id, because by then the canary has established it and the plan is frozen with it.
    """
    if model is not None and not str(model).strip():
        raise TransportError("a model id is required: the plan must name the model the canary reported")
    if not prompt.strip():
        raise TransportError("an empty prompt is not a session")
    cmd = [str(host), "--print", prompt, "--output-format", "stream-json"]
    if model is not None:
        cmd.extend(["--model", str(model)])
    if approve_tools:
        cmd.append("--dangerously-skip-permissions")
    cmd.extend(extra)
    return cmd


def run_session(host, workspace: Path, prompt: str, *, model=None, approve_tools: bool = False,
                timeout_s: float = 900.0, env: Optional[dict] = None, token=None,
                extra: Sequence[str] = ()) -> bytes:
    """Run one session and return its raw stdout bytes, unmodified.

    Raw bytes are the evidence: the ledger hashes them, archives them privately and reconciles usage from them. A
    non-zero exit or a timeout raises, which leaves the reservation pending and blocks the next attempt until an
    operator looks - the same discipline the offline gate already enforces.
    """
    from .livegate import require

    require(token)
    cmd = build_command(host, prompt, model=model, approve_tools=approve_tools, extra=extra)
    try:
        proc = subprocess.run(cmd, cwd=str(workspace), capture_output=True, timeout=timeout_s, env=env)
    except subprocess.TimeoutExpired as exc:
        raise TransportError(f"session timed out after {timeout_s}s; reservation retained") from exc
    except OSError as exc:
        raise TransportError(f"could not start the host: {exc.__class__.__name__}") from exc
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace")[-400:]
        raise TransportError(f"host exited {proc.returncode}: {tail}")
    return proc.stdout


def workflow_transport(host, workspace, *, approve_tools: bool = False, timeout_s: float = 900.0, env=None):
    """The documented transport in the shape the request-owning runtime expects: (attempt, wire) -> raw bytes.

    The host takes one prompt string, so the prepared request travels as that string; nothing here re-parses it, rewrites
    it or drops a message. The attempt is the ledger's own reservation, which is why the model and the arm cannot be
    chosen by the caller of this function - they are the frozen plan's, and `Ledger.dispatch` has already refused any
    attempt that does not match it.
    """
    def transport(attempt, wire, token=None):
        return run_session(host, workspace, wire, model=attempt.model, approve_tools=approve_tools,
                           timeout_s=timeout_s, env=env, token=token)
    return transport
