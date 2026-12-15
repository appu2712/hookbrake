"""Execution contract: what a wrapped command produced, on which stream, and what that means about its outcome.

The fourth-directive wrapper merged the child's stderr into its stdout and emitted one payload. That is a host
convention, not a property of the command, and it made three things impossible to state: which stream a line came
from, whether a run succeeded, and whether a payload that was not valid UTF-8 had been through secret protection.

This module states all three:

* streams are captured and emitted separately, and a surface that can only carry one string merges them through a
  named adapter, so the merge is a decision with a name rather than a universal assumption;
* the outcome is `success`, `failure` or `unknown`, decided from how the process ended, never from what it printed;
* binary and invalid-UTF-8 output keeps its bytes but is still scanned for secrets, because "we could not decode it"
  is not a reason to hand a credential to a model.

Nothing here reaches the network or imports an optional package.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

SUCCESS = "success"
FAILURE = "failure"
UNKNOWN = "unknown"

# Surfaces that can only carry one string. Each names the reason, so a merged payload is attributable to a host
# contract instead of being the wrapper's default behaviour.
MERGED_HOSTS: Dict[str, str] = {
    "hook-json": "the hook contract replaces one tool-output string",
    "mcp-tool-result": "an MCP tool result carries one payload",
    # "terminal-stream" was here and is gone: the streaming wrapper now gives the child separate pipes and writes
    # each stream to its own descriptor, so the terminal interleaves them the way it would for an unwrapped command.
    # A merge is only ever a named host contract, and this one no longer exists.
    "wrap-merged": "the operator asked for the historical merged behaviour",
}


def outcome_state(returncode: Optional[int], *, launched: bool = True, timed_out: bool = False,
                  killed_by_signal: Optional[int] = None) -> str:
    """The outcome of a run: success, failure, or unknown when the process state does not say.

    A signal death is `unknown` rather than `failure`. The shell's 128+N convention is a convention about a shell's
    exit status, not evidence that the command failed, and the directive is explicit that stderr content is not
    evidence either: a command that writes to stderr and exits zero succeeded.
    """
    if not launched:
        return UNKNOWN
    if timed_out or killed_by_signal:
        return UNKNOWN
    if returncode is None:
        return UNKNOWN
    return SUCCESS if returncode == 0 else FAILURE


def shell_exit_status(returncode: Optional[int]) -> int:
    """The status a shell would report for this child, which is what a caller can act on."""
    if returncode is None:
        return 127
    if os.name == "posix" and returncode < 0:
        return 128 - returncode
    return returncode


@dataclass
class Streams:
    """A decoded run. `binary` means the bytes are not valid UTF-8; `lossy_*` is what a decoder could make of them."""

    stdout_text: str
    stderr_text: str
    binary: bool = False
    note: str = ""
    raw_stdout: bytes = b""
    raw_stderr: bytes = b""


def decode_streams(raw_out: bytes, raw_err: bytes) -> Streams:
    """Decode both streams strictly. On failure, keep the bytes and a lossy view for scanning, never a rewrite."""
    try:
        return Streams(raw_out.decode("utf-8"), raw_err.decode("utf-8"), False, "", raw_out, raw_err)
    except UnicodeDecodeError:
        return Streams(raw_out.decode("utf-8", "replace"), raw_err.decode("utf-8", "replace"), True,
                       "output is not valid utf-8", raw_out, raw_err)


def merge_streams(stdout_text: str, stderr_text: str, host: str) -> str:
    """One payload for a host that requires one. The host must be a named surface in MERGED_HOSTS."""
    if host not in MERGED_HOSTS:
        raise ValueError(f"unknown merged-stream host '{host}'; a merge needs a named contract")
    parts = [p for p in (stdout_text, stderr_text) if p]
    return "\n".join(parts)


def emit_bytes(data: bytes, stream: str = "stdout") -> None:
    """Write raw bytes to a stream without decoding them, so nothing is rewritten on the way out."""
    target = sys.stdout if stream == "stdout" else sys.stderr
    buf = getattr(target, "buffer", None)
    if buf is not None:
        buf.write(data)
        buf.flush()
    else:  # a replaced stream in a test or a host without a binary buffer
        target.write(data.decode("utf-8", "replace"))
        target.flush()


def emit_text(text: str, stream: str = "stdout") -> None:
    target = sys.stdout if stream == "stdout" else sys.stderr
    target.write(text)
    target.flush()


def binary_passthrough_allowed(lossy_text: str, redact: Callable[[str], Tuple[str, int]]) -> Tuple[bool, int]:
    """Whether an undecodable payload can be passed through untouched, and how many secrets were found.

    The scan runs on the lossy view, which is a superset of the decodable text: a secret that spans invalid bytes may
    be missed, but a secret in the decodable part cannot be. If anything is found the caller must emit the redacted
    lossy text instead of the original bytes, because keeping fidelity is worth less than not leaking a credential.
    """
    redacted, count = redact(lossy_text)
    return count == 0, count


@dataclass
class RunContract:
    """What the wrapper knows about a finished run, and how it will report it."""

    streams: Streams
    returncode: Optional[int]
    launched: bool = True
    timed_out: bool = False
    killed_by_signal: Optional[int] = None
    merged_for: Optional[str] = None
    notes: List[str] = field(default_factory=list)

    @property
    def outcome(self) -> str:
        return outcome_state(self.returncode, launched=self.launched, timed_out=self.timed_out,
                             killed_by_signal=self.killed_by_signal)

    @property
    def exit_status(self) -> int:
        return shell_exit_status(self.returncode)


def run_native(cmd: Sequence[str], *, cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None,
               timeout: Optional[float] = None) -> RunContract:
    """Run a command the way a shell would: both streams captured separately, outcome from the exit state.

    This is the native-equivalent primitive the wrapper's contract tests exercise. It never merges, so a caller that
    needs one string asks `merge_streams` for it by host name.
    """
    try:
        proc = subprocess.run(list(cmd), cwd=cwd, env=env, capture_output=True, text=False, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        streams = decode_streams(exc.stdout or b"", exc.stderr or b"")
        return RunContract(streams, None, launched=True, timed_out=True, notes=["the command timed out"])
    except OSError as exc:
        return RunContract(Streams("", "", False, "", b"", b""), None, launched=False,
                           notes=[f"could not start the command: {exc.__class__.__name__}"])
    killed = -proc.returncode if (os.name == "posix" and proc.returncode < 0) else None
    return RunContract(decode_streams(proc.stdout or b"", proc.stderr or b""), proc.returncode,
                       killed_by_signal=killed)
