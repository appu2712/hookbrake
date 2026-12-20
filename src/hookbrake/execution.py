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


#: Byte-order marks for the encodings a Windows console command actually emits. A child on Windows writes UTF-16LE
#: (with or without a BOM) or the ANSI code page; treating that as "not utf-8" made the whole stream binary and handed
#: the model NUL-separated mojibake. HookBrake runs on Windows for a real user, so this is a product path, not a test
#: artefact.
_UTF16_LE_BOM = b"\xff\xfe"
_UTF16_BE_BOM = b"\xfe\xff"
_UTF8_BOM = b"\xef\xbb\xbf"


def _looks_like_utf16(raw: bytes) -> bool:
    """True for the NUL-interleaved pattern a BOM-less Windows command produces, in either byte order."""
    if len(raw) < 8 or len(raw) % 2:
        return False
    odd_zero = sum(1 for i in range(1, len(raw), 2) if raw[i] == 0)
    even_zero = sum(1 for i in range(0, len(raw), 2) if raw[i] == 0)
    half = len(raw) // 2
    return odd_zero == half or even_zero == half


def _decode_one(raw: bytes) -> Tuple[str, bool]:
    """(text, binary) for one stream. `binary` means we could not decode it as text at all."""
    if not raw:
        return "", False
    # A BOM alone is not enough to call a stream text: a binary payload can begin with one, and the contract for an
    # undecodable payload is byte-for-byte passthrough. UTF-16 is recognised by the NUL interleave a Windows console
    # command produces, with the BOM only choosing the byte order when it is there.
    if _looks_like_utf16(raw):
        if raw.startswith(_UTF16_LE_BOM):
            return raw.decode("utf-16", "replace"), False
        if raw.startswith(_UTF16_BE_BOM):
            return raw.decode("utf-16", "replace"), False
        order = "utf-16-le" if raw[1] == 0 else "utf-16-be"
        return raw.decode(order, "replace"), False
    if raw.startswith(_UTF8_BOM):
        return raw[len(_UTF8_BOM):].decode("utf-8", "replace"), False
    try:
        return raw.decode("utf-8"), False
    except UnicodeDecodeError:
        return raw.decode("utf-8", "replace"), True


def decode_streams(raw_out: bytes, raw_err: bytes) -> Streams:
    """Decode both streams. On a stream we cannot read as text, keep the bytes and a lossy view, never a rewrite.

    The strict-UTF-8-first order is kept for text: a stream that decodes cleanly is not touched. What changed is that
    UTF-16, which Windows writes for a text stream, is recognised as text rather than being called binary.
    """
    out_text, out_binary = _decode_one(raw_out)
    err_text, err_binary = _decode_one(raw_err)
    binary = out_binary or err_binary
    note = "" if not binary else "output is not valid utf-8"
    return Streams(out_text, err_text, binary, note, raw_out, raw_err)


def merge_streams(stdout_text: str, stderr_text: str, host: str) -> str:
    """One payload for a host that requires one. The host must be a named surface in MERGED_HOSTS."""
    if host not in MERGED_HOSTS:
        raise ValueError(f"unknown merged-stream host '{host}'; a merge needs a named contract")
    parts = [p for p in (stdout_text, stderr_text) if p]
    return "\n".join(parts)


def emit_exact(text: str, stream: str = "stdout") -> None:
    """Write text to a stream byte for byte, without newline translation.

    `sys.stdout` is a text stream, and on Windows a text stream turns every "\n" into "\r\n" on write. A payload that
    crossed the cutoff at 1,800 lines therefore left the process 1,800 characters longer than it arrived, and the
    character counts recorded beside it described the platform's line endings rather than the payload. Writing bytes to
    the buffer leaves a POSIX user's output identical, because the POSIX text stream never translated in the first place.
    """
    data = text.encode("utf-8")
    target = sys.stdout if stream == "stdout" else sys.stderr
    buf = getattr(target, "buffer", None)
    if buf is not None:
        buf.write(data)
        buf.flush()
    else:  # a replaced stream in a test, or a host without a binary buffer
        target.write(text)
        target.flush()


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
