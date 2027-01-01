"""Universal shell/command wrapper enforcing HookBrake guardrails for any agent or workflow."""

from __future__ import annotations

import json as _json
import os
import shlex
import subprocess
import sys
import uuid
import threading
import time
from pathlib import Path
from typing import List, Optional

from .adapters import HarnessType, HookEvent
from .circuit_breaker import check_loop_breaker
from .state import compute_git_state_hash, stable_output_hash
import re as _re
from .profit import gate as profit_gate
from . import execution
from .compactor import (CompactionResult, _pointer_display, compact_output, command_compaction_class,
                        digestable_log, read_compact_globs)

_TESTLOG_RX = _re.compile(r"test session starts|\d+ (passed|failed)|ERROR collecting|=+ (FAILURES|ERRORS) =+|short test summary|Traceback \(most recent")
from .config import ConfigError, HookBrakeConfig, load_config
from .firewall import check_pre_tool_firewall
from .redactor import redact_secrets
from . import prefetch, rerun_delta
from .state import StateStore
from .config import strict_redaction_enabled as _strict_redaction


def _probe(path: str) -> str:
    """"present", "absent" (ENOENT or ENOTDIR) or "unknown" (access blocked or any other error)."""
    try:
        os.lstat(path)
        return "present"
    except (FileNotFoundError, NotADirectoryError):
        return "absent"
    except OSError:
        return "unknown"


def _launch_failure(name: str, cwd: str, exc: OSError) -> "tuple[int, str]":
    """Exit code and one-line message for a command that could not be started. Conservative: "not found" (127)
    only when every place it could be was checked and was definitely absent; blocked access is 126."""
    cwd_state = _probe(cwd)
    if cwd_state == "absent":
        return 126, f"Error: Cannot run '{name}': working directory '{cwd}' does not exist"
    if cwd_state == "unknown":
        return 126, f"Error: Cannot run '{name}': working directory '{cwd}' is not accessible"
    if not os.path.isdir(cwd):
        return 126, f"Error: Cannot run '{name}': working directory '{cwd}' is not a directory"
    unknown = False
    existing = False
    if os.sep in name or (os.altsep and os.altsep in name):
        candidates = [name if os.path.isabs(name) else os.path.join(cwd, name)]
    else:
        candidates = []
        for d in os.environ.get("PATH", os.defpath).split(os.pathsep):
            d = d or "."
            d = d if os.path.isabs(d) else os.path.join(cwd, d)
            state = _probe(d)
            if state == "absent":
                continue
            if state == "unknown" or not os.access(d, os.X_OK):  # search permission is what a lookup by name needs
                unknown = True
                continue
            candidates.append(os.path.join(d, name))
    for c in candidates:
        state = _probe(c)
        if state == "present":
            existing = True
        elif state == "unknown":
            unknown = True
    if existing:
        if isinstance(exc, FileNotFoundError):
            return 127, f"Error: Cannot run '{name}': file, interpreter or link target not found ({exc.strerror})"
        return 126, f"Error: Cannot run '{name}': {exc.strerror or exc.__class__.__name__}"
    if unknown:
        return 126, f"Error: Cannot tell whether '{name}' exists: a directory on its path is not accessible"
    if isinstance(exc, FileNotFoundError):
        return 127, f"Error: Command not found: '{name}'"
    return 126, f"Error: Cannot run '{name}': {exc.strerror or exc.__class__.__name__}"



# v3c F3 / v3d: redirect-aware birth digest. `cmd > /tmp/log 2>&1` leaves the tool result
# nearly empty and the log is re-read later at full size; the wrap reads the redirected
# file itself. v3d size scope: only large redirected logs get the digest marker; smaller
# ones are inlined raw (small logs are cheap and their custom assertions make digests
# too thin - the measured typ/lh harm class, PREDICTION-V3D).
_REDIRECT_MAX_FILE_CHARS = 2_000_000
_REDIRECT_DIGEST_MIN_CHARS = 0  # v3c-r: no size floor (PREDICTION-V3C F3 digests any redirected log <=2MB); v3d added the 50k scope
# The bare-name alternative excludes the quote characters: `cmd /c "echo hi > out.txt"` is how a redirect is
# written in cmd, and without this the target came back as `out.txt"` - a name no file has - so the wrapper neither
# inlined the file nor said the output went to one.
_REDIRECT_RX = _re.compile(r"(?:^|\s)(?:\d+>|&>|>)\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s;|&<>\"']+))")


def _decode_redirected(data: bytes) -> str:
    """Decode a redirected file the way the platform wrote it.

    PowerShell writes a `>` redirect as UTF-16 with a byte-order mark. Reading that as UTF-8 produced replacement
    characters, so a token in a PowerShell-written log never matched a redaction pattern and was stored in the
    artifact unredacted - the SEC-02 hole, still open on Windows. A BOM decides the encoding; UTF-16 without a BOM
    is recognised by its interleaved NUL bytes, which no UTF-8 build log has.
    """
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace")
    head = data[:4096]
    if head and head.count(b"\x00") > len(head) // 4:
        return data.decode("utf-16-le", errors="replace")
    return data.decode("utf-8", errors="replace")


def _redirect_target(cmd_str: str) -> Optional[str]:
    """The file a command redirects output to (`>`, `2>`, `&>`; quoted or bare), else None."""
    m = None
    for m in _REDIRECT_RX.finditer(cmd_str or ""):
        pass
    if m is None:
        return None
    return next((g for g in m.groups() if g), None)


_WRAP_MODE_ENV = "HOOKBRAKE_WRAP_MODE"
# Overlap kept un-emitted at each streaming step so a secret split across pipe reads is
# still redacted whole (redactor patterns are far shorter than this carry).
_STREAM_CARRY_CHARS = 256


_STREAM_SWITCH_CACHE = {}


def _switch_raw(name: str, cfg, cwd: str = "") -> str:
    """Explicit operator switches (v4g): HOOKBRAKE_<NAME> env wins, then a flat key in ./hookbrake.toml
    or <home>/config.toml. Unknown/invalid values fall back to defaults in _stream_switches."""
    env_v = os.environ.get("HOOKBRAKE_" + name.upper())
    if env_v is not None:
        return env_v
    for cand in (Path(cwd or ".") / "hookbrake.toml", cfg.home_dir / "config.toml"):
        try:
            txt = cand.read_text(encoding="utf-8")
        except OSError:
            continue
        m = _re.search(r"(?m)^\s*" + _re.escape(name) + r"\s*=\s*\"?([^\"\n#]+)\"?", txt)
        if m:
            return m.group(1).strip()
    return ""


def _stream_bytes(data: bytes) -> None:
    """Write bytes to the real stdout when it has a byte stream, and fall back to a lossy decode when it does not."""
    buf = getattr(sys.stdout, "buffer", None)
    if buf is not None:
        buf.write(data)
        buf.flush()
        return
    sys.stdout.write(data.decode("utf-8", "replace"))
    sys.stdout.flush()


def _retrieve_banner() -> bool:
    """Retrieve banner switch (HOOKBRAKE_RETRIEVE_BANNER=1): state the handle at the top of a compacted output."""
    return os.environ.get("HOOKBRAKE_RETRIEVE_BANNER") == "1"


def _stream_switches(cfg, cwd: str = ""):
    """(stream_digest, digest_gate, yield_hint): the v4g explicit switch surface with fail-safe defaults."""
    key = (id(cfg), cwd)
    if key in _STREAM_SWITCH_CACHE:
        return _STREAM_SWITCH_CACHE[key]
    sd = _switch_raw("stream_digest", cfg, cwd).strip().lower()
    stream_digest = sd not in ("off", "false", "0", "no")
    gate = _switch_raw("digest_gate", cfg, cwd).strip().lower()
    if gate not in ("none", "size2x", "profit"):
        gate = "profit"
    yh = _switch_raw("yield_hint", cfg, cwd).strip().lower()
    yield_hint = yh in ("on", "true", "1", "yes")
    out = (stream_digest, gate, yield_hint)
    _STREAM_SWITCH_CACHE[key] = out
    return out


def _wrap_mode() -> str:
    """v4 wrap mode: 'hold' (default, v3 behaviour) or 'stream' (live stream with cutoff).
    Fail-safe: unset, empty or unrecognised values fall back to 'hold'."""
    mode = os.environ.get(_WRAP_MODE_ENV, "hold").strip().lower()
    return mode if mode in ("hold", "stream") else "hold"


# Both pointer forms count: the path form ("artifacts/...", "hookbrake retrieve") and the handle form
# ("recover: hookbrake artifact <id>"), which became the default in the sixth directive. Matching only the path
# form silently dropped every handle-mode session from the P(retrieval) denominator.
def _child_env() -> dict:
    """The environment a wrapped command runs in.

    It tells a nested guard - the involuntary-mode PATH shim - that an enclosing guard pass exists and owns this
    command's output, so the inner pass does not compact a second time or add a second retrieve handle.

    It never lets the inner pass skip the firewall: that decision does not read the environment at all. And the marker
    is only believed when it names a live record inside the session's own shim directory, so an agent that exports one
    by hand is guarded, not trusted.
    """
    from . import shim

    env = dict(os.environ)
    env[shim.WRAPPED_ENV] = "1"
    session = env.get(shim.SESSION_ENV) or ""
    if session:
        try:
            nonce = uuid.uuid4().hex[:12]
            if shim.write_guard_record(Path(session), nonce):
                env[shim.GUARD_ENV] = nonce
        except OSError:
            pass
    return env


_POINTER_RX = _re.compile(r"artifacts/|hookbrake retrieve|hookbrake artifact")


def _record_decision(store, session_id: str, record, mode: str, strategy: str, chars_saved: int) -> None:
    """Write the decision in the same schema the hook path uses, so the record is one shape rather than two.

    The wrapper cannot know a host, because it is not one: it is the operator's own command wrapper. So `host` says
    `wrapper`, the mode says which execution path, and provider usage stays null because a wrapper sees no provider.
    """
    try:
        from . import decision as _decision

        rec = _decision.for_candidate(record, host="wrapper", mode=mode, session=session_id,
                                      artifact_id=None, config=None,
                                      verification=str(record.get("verification") or "") or None)
        rec.strategy_id = strategy or rec.strategy_id
        rec.signed_net_bytes = chars_saved
        rec.token_count_basis = record.get("admission_basis") or "characters-only"
        store.record_metric(session_id=session_id, event_type="decision_record", reason=rec.to_json())
    except Exception:
        pass


def _record_pointer_event(store, session_id: str, payloads, verdict: str, call_id) -> None:
    """Record that a pointer was in play, whatever the decision was.

    Written for every decision, including rejections, because a denominator that only counts the sessions that went
    the happy way makes P(retrieval) look lower than it is: the sessions that went wrong are exactly the ones a
    happy-path-only recording drops.
    """
    if not any(isinstance(p, str) and _POINTER_RX.search(p) for p in payloads):
        return
    try:
        store.record_metric(session_id=session_id, event_type="pointer_emitted", decision=verdict,
                            reason=f"call_id={call_id}")
    except Exception:
        pass


def _choose_payload(base: str, candidates, same_class_ok: bool = False, original=None, security_chars: int = 0,
                    allow_character_floor: bool = False):
    """Choose the payload to emit from complete, already-built candidates (audit finding B1).

    `base` is the security-processed original, which is always admissible. Each candidate is a complete payload:
    compaction, recovery pointer, rerun-delta note, prefetch and any other optional addition are already in the
    string, so nothing can be added after this decision. Verification, admission and selection live in
    `candidate.select`, so both execution paths share one authority and every decision records its basis.

    Returns (payload, chosen_name, chosen_record, rejected_records). The records carry the five numbers:
    gross characters removed, characters of optional additions, signed net characters, conservative estimated
    token saving, and provider usage (None: wrap sees no provider accounting), plus the preservation class, the
    admission basis and the mandatory security-notice characters (which sit on both sides and cancel).
    """
    from . import candidate as _cand

    items = [c if isinstance(c, _cand.Candidate) else _cand.Candidate(c[0], c[1], c[2]) for c in candidates]
    sel = _cand.select(base, items, same_class_ok=same_class_ok, original=original, security_chars=security_chars,
                       allow_character_floor=allow_character_floor)
    return sel.payload, sel.name, sel.record, sel.rejected


def _run_stream(
    cmd: List[str],
    cmd_str: str,
    session_id: str,
    resolved_cwd: str,
    compact: bool,
    redact: bool,
    cfg: HookBrakeConfig,
    store: StateStore,
    loop,
) -> int:
    """v4 stream-cutoff execution (PREDICTION-V4-STREAM).

    Streams child output live (flushed per pipe read, each stream on its own file descriptor)
    up to cfg.compact_threshold_chars, teeing everything into memory. Past the cutoff the
    remainder is held and the compacted digest (or the held remainder itself, when the
    command-aware rules pass it through) is emitted at command end. Under the cutoff the
    model-visible stream is byte-identical to the unwrapped command: no hold-back, no
    digest, no artifact pointer. Fail-safe: launch/IO errors degrade to the same messages
    and exit codes as hold mode, and a mid-stream failure emits what it has.
    """
    cutoff = max(0, cfg.compact_threshold_chars)
    _stream_started = time.time()
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=resolved_cwd,
            stdout=subprocess.PIPE,
            # Separate pipes, not STDOUT: a command's stderr is not its stdout, and merging them made the wrapper
            # assert that it was (directive 5.1.1). stderr keeps its own stream, redacted in place, unoptimised.
            stderr=subprocess.PIPE,
            text=False,
            env=_child_env(),
        )
    except OSError as exc:
        code, message = _launch_failure(cmd[0], resolved_cwd, exc)
        sys.stderr.write(message + "\n")
        return code

    secrets_count = 0
    _security_notice = ""
    err_secrets = 0
    err_carry = ""
    err_byte_mode = False

    def _drain_stderr() -> None:
        """Copy the child's stderr to ours as it arrives, redacted, on the stream it belongs to.

        No digest, no hold and no accounting: stderr is passed through so nothing is claimed for it. The carry is the
        same one the stdout path uses, so a secret split across two pipe reads is still seen whole.
        """
        nonlocal err_secrets, err_carry, err_byte_mode
        stream = proc.stderr
        if stream is None:
            return
        while True:
            try:
                chunk = stream.read1(65536) if hasattr(stream, "read1") else stream.read(65536)
            except (OSError, ValueError):
                break
            if not chunk:
                break
            if err_byte_mode:
                execution.emit_bytes(chunk, "stderr")
                continue
            try:
                text = chunk.decode("utf-8")
            except UnicodeDecodeError:
                if err_carry:
                    # emit_exact, not emit_text: `sys.stderr` is a text stream, and on Windows a text stream turns
                    # every "\n" into "\r\n" on write, so the child's stderr would leave us rewritten.
                    execution.emit_exact(err_carry, "stderr")
                    err_carry = ""
                execution.emit_bytes(chunk, "stderr")
                err_byte_mode = True
                continue
            pending = err_carry + text
            if redact and cfg.redact_secrets:
                red = redact_secrets(pending, strict=_strict_redaction(cfg))
                pending = red.text
                err_secrets += red.count
            if len(pending) <= _STREAM_CARRY_CHARS:
                err_carry = pending
                continue
            emit, err_carry = pending[:-_STREAM_CARRY_CHARS], pending[-_STREAM_CARRY_CHARS:]
            execution.emit_exact(emit, "stderr")
        if err_carry:
            execution.emit_exact(err_carry, "stderr")
            err_carry = ""

    err_thread = threading.Thread(target=_drain_stderr, name="hookbrake-stderr", daemon=True)
    err_thread.start()

    all_parts: List[str] = []
    carry = ""
    streamed = 0
    crossed = False
    # v4g: with the digest switched off there is nothing to hold for; stream everything
    # through (byte-identical passthrough) instead of crossing into hold-and-emit.
    digest_enabled = _stream_switches(cfg, resolved_cwd)[0] and _stream_switches(cfg, resolved_cwd)[1] != "none"
    byte_mode = False

    # The cutoff note says the rest is held and its digest follows. Whether a digest follows is decided at command
    # end, so the note is built here and attached to the digest it describes - never flushed ahead of the decision.
    # Flushed early, a refused digest left the note on the wire over a pass-through: the output then ended 166 chars
    # longer than the raw log and the note promised a digest that never came.
    marker_prefix = ""
    marker_chars = 0

    def _cutoff_marker() -> str:
        return (
            f"\n[hookbrake: output exceeded {cutoff:,} chars; the rest is held and its "
            f"digest follows when the command ends. The full raw output is saved under "
            f".hookbrake/artifacts/.]\n"
        )

    try:
        raw = proc.stdout
        assert raw is not None
        while True:
            chunk_b = raw.read1(65536) if hasattr(raw, "read1") else raw.read(65536)
            if not chunk_b:
                break
            if byte_mode:
                _stream_bytes(chunk_b)
                continue
            try:
                chunk = chunk_b.decode("utf-8")
            except UnicodeDecodeError:
                # Not valid UTF-8: the text pipeline cannot reproduce these bytes, so everything after this point
                # is written through untouched (fourth directive, section 4). What is already on the wire was valid.
                if carry:
                    _stream_bytes(carry.encode("utf-8"))
                    carry = ""
                _stream_bytes(chunk_b)
                byte_mode = True
                continue
            all_parts.append(chunk)
            if crossed:
                continue  # held; redaction and emission happen at command end
            pending = carry + chunk
            if redact and cfg.redact_secrets:
                red = redact_secrets(pending, strict=_strict_redaction(cfg))
                pending = red.text
                secrets_count += red.count
            if len(pending) <= _STREAM_CARRY_CHARS:
                carry = pending
                continue
            emit, carry = pending[:-_STREAM_CARRY_CHARS], pending[-_STREAM_CARRY_CHARS:]
            if streamed + len(emit) <= cutoff or not digest_enabled or not compact:
                execution.emit_exact(emit)
                streamed += len(emit)
            else:
                crossed = True
        rc = proc.wait()
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass
        rc = proc.wait()
    finally:
        err_thread.join(timeout=10)
        if err_secrets:
            sys.stderr.write(f"[hookbrake] Redacted {err_secrets} secret(s) from stderr.\n")

    if byte_mode:
        # Byte passthrough: no digest, no accounting to invent, and the exit status is the child's.
        store.record_metric(session_id, "binary_passthrough", reason="stream output is not valid utf-8")
        if os.name == "posix" and rc < 0:
            return 128 - rc
        return rc

    if not crossed and carry:
        if streamed + len(carry) <= cutoff or not digest_enabled or not compact:
            execution.emit_exact(carry)
            streamed += len(carry)
        else:
            crossed = True
        carry = ""

    combined_raw = "".join(all_parts)
    combined = combined_raw
    if redact and cfg.redact_secrets and combined:
        red = redact_secrets(combined, strict=_strict_redaction(cfg))
        combined = red.text
        if red.count:
            # Mandatory security notice: emitted whatever the decision, and its cost is charged to both sides of
            # the comparison rather than being invisible to the accounting.
            _security_notice = (f"[hookbrake] Redacted {red.count} secret(s) "
                                f"({', '.join(red.types_found)}) from wrapped output.\n")

    chars_saved = 0
    strategy = "stream-passthrough"
    tail_emit = ""

    # F3 redirect digest: additive marker + content at command end (same semantics as hold).
    if len(combined) < 1500:
        _rt = _redirect_target(cmd_str)
        if _rt:
            _rp = _rt if os.path.isabs(_rt) else os.path.join(resolved_cwd, _rt)
            try:
                # Only a file this run wrote is this command's output. A file that was already there when the
                # command started is somebody else's content, and inlining it would hand the model a document the
                # command never produced.
                _rok = (os.path.isfile(_rp) and not os.path.islink(_rp)
                        and os.path.getsize(_rp) <= _REDIRECT_MAX_FILE_CHARS
                        and os.path.getmtime(_rp) >= _stream_started - 1.0)
            except OSError:
                _rok = False
            if _rok:
                with open(_rp, "rb") as _fh:
                    _rc = _decode_redirected(_fh.read())
                if _rc:
                    # SEC-02: a redirected file is tool output too. Its raw text was compacted and written to
                    # artifacts before anything redacted it, so a token in a redirected log landed on disk and in
                    # the model's context. The file's text is redacted first, and everything built from it after
                    # that - the inline copy, the digest, the artifact behind the pointer - is the redacted text.
                    if redact and cfg.redact_secrets:
                        _red_file = redact_secrets(_rc, strict=_strict_redaction(cfg))
                        if _red_file.count:
                            _rc = _red_file.text
                            secrets_count += _red_file.count
                            sys.stderr.write(f"[hookbrake] Redacted {_red_file.count} secret(s) "
                                             f"({', '.join(_red_file.types_found)}) from redirected output.\n")
                    _red_min = max(cfg.compact_threshold_chars, 1)
                    _how = "digesting" if len(_rc) > _red_min else "showing"
                    tail_emit += (f"[hookbrake: output was redirected to {_rt} ({len(_rc):,} chars); "
                                  f"{_how} it here so it does not need to be re-read. The raw file stays on disk.]" + "\n")
                    if _how == "showing":
                        tail_emit += _rc
                        compact_redirect = False
                    else:
                        compact_redirect = True
                    if compact_redirect:
                        from .compactor import compact_output as _co
                        _comp = _co(_rc, threshold_chars=cfg.compact_threshold_chars,
                                    min_input_chars=cfg.compact_min_input_chars,
                                    artifacts_dir=cfg.artifacts_dir, pointer_mode=cfg.recovery_pointer,
                                    banner=_retrieve_banner())
                        if _comp.was_compacted:
                            tail_emit = tail_emit[:tail_emit.index("\n") + 1] + _comp.text
                            chars_saved += _comp.chars_saved
                            strategy += "+redirect-digest"
                        else:
                            # The digest declined (nothing to shrink), so the content itself is what the model needs.
                            # Without this the marker was the whole emission and the redirected output was lost.
                            tail_emit += _rc
                            strategy += "+redirect-inline"

    # Rerun-delta state tracks every run of this command, compacted or not.
    state_dir = cfg.db_path.parent / "rerun"
    cur_sigs = rerun_delta.failure_signatures(combined) if rc != 0 else None
    prev_sigs = rerun_delta.load_previous(state_dir, session_id, resolved_cwd, cmd_str)

    emit_text = ""
    _tail_comp = None
    if crossed and not compact:
        # Crossing the cutoff is a property of the output, not of the compaction setting. With compaction off the
        # held remainder is emitted verbatim, so the model still sees exactly what the command produced.
        emit_text = combined[streamed:]
        strategy += "+no-compact-passthrough"
    elif crossed and combined:
        stream_digest, digest_gate, yield_hint = _stream_switches(cfg, resolved_cwd)
        # Only the held remainder is digested. The bytes already on the wire are visible to the model, so a digest
        # of the whole buffer would re-emit them and would charge the tail for a saving it does not produce.
        tail_raw = combined[streamed:]
        comp = compact_output(
            tail_raw,
            threshold_chars=cutoff,
            min_input_chars=cfg.compact_min_input_chars,
            artifacts_dir=cfg.artifacts_dir,
            pointer_mode=cfg.recovery_pointer,
            banner=_retrieve_banner(),
            command=cmd_str,
            exit_code=rc,
            lean_digest=cfg.lean_digest,
            lean_compare_chars=cfg.lean_compare_chars,
        )
        v2_class = command_compaction_class(cmd_str, read_compact_globs(cfg))
        if v2_class == "never" and len(tail_raw) <= cfg.command_aware_hard_cap_chars and not digestable_log(tail_raw):
            comp = CompactionResult(text=tail_raw, was_compacted=False, original_chars=len(tail_raw),
                                    final_chars=len(tail_raw), strategy="passthrough")
        # v4f/v4g gates on the digest of the held tail (zero model cost: compact-then-compare).
        if not stream_digest or digest_gate == "none":
            comp = CompactionResult(text=tail_raw, was_compacted=False, original_chars=len(tail_raw),
                                    final_chars=len(tail_raw), strategy="passthrough-digest-off")
        elif digest_gate == "size2x" and len(tail_raw) < 2 * cutoff:
            comp = CompactionResult(text=tail_raw, was_compacted=False, original_chars=len(tail_raw),
                                    final_chars=len(tail_raw), strategy="passthrough-size2x")
        elif digest_gate == "profit" and comp.was_compacted and len(comp.text) >= len(tail_raw):
            comp = CompactionResult(text=tail_raw, was_compacted=False, original_chars=len(tail_raw),
                                    final_chars=len(tail_raw), strategy="passthrough-profit")
        if comp.was_compacted:
            emit_text = comp.text
            marker_prefix = _cutoff_marker()
            _tail_comp = comp
            strategy = comp.strategy + "+stream"
            if cur_sigs and prev_sigs and comp.artifact_path is not None:
                delta = rerun_delta.describe(prev_sigs, cur_sigs)
                if delta is None:
                    pointer = "[hookbrake: " + _pointer_display(comp.artifact_path, cfg.recovery_pointer) + "]"
                    reps = rerun_delta.bump_repeats(state_dir, session_id, resolved_cwd, cmd_str)
                    emit_text = rerun_delta.same_failures_note(cur_sigs, pointer, repeats=reps)
                    strategy += "+rerun-same"
                else:
                    rerun_delta.reset_repeats(state_dir, session_id, resolved_cwd, cmd_str)
                    emit_text = delta + "\n" + emit_text
                    strategy += "+rerun-delta"
        else:
            # Rules pass the full output through: emit the held remainder so the model
            # ends up with exactly the raw output, same as unwrapped.
            emit_text = combined[streamed:]
            strategy += "+held-passthrough"
    if state_dir is not None:
        rerun_delta.save_current(state_dir, session_id, resolved_cwd, cmd_str, cur_sigs)

    # Optional additions are collected, never appended: each one goes inside a candidate below, so the controller
    # can charge it against the saving and reject a candidate an addition made unprofitable (fourth directive,
    # section 2, steps 5 and 9).
    additions: List[str] = []
    # v3b identical-retrieval nudge: a byte-identical read of an artifact log already returned its answer once.
    if state_dir is not None and ".hookbrake/artifacts/" in cmd_str and _re.match(
            r"\s*(rg|grep|sed|cat|head|tail|awk|less|find|strings)\b", cmd_str):
        seenp = state_dir / (session_id + ".retrieval-seen")
        try:
            seen = seenp.read_text().splitlines()
        except OSError:
            seen = []
        if cmd_str in seen:
            additions.append("\n[hookbrake: this exact retrieval already ran above and its output is in context; "
                             "scroll up instead of re-running it]")
        else:
            try:
                with seenp.open("a") as fh:
                    fh.write(cmd_str + "\n")
            except OSError:
                pass
    # SO-D definition prefetch (opt-in only, finding B2), inside the candidate like every other addition.
    if cfg.prefetch_definitions:
        _pf = prefetch.prefetch_block(cmd_str, combined, resolved_cwd)
        if _pf:
            additions.append(_pf)

    # ---- steps 5 to 9 for the held tail, on the same authority as the buffered path ----
    # The redirect inlining in `tail_emit` is information the agent could not otherwise see, so it is mandatory and
    # sits in the baseline as well as in every candidate. What is optional is the digest and the additions.
    from . import candidate as _cand
    _mandatory_tail = tail_emit
    _raw_remainder = combined[streamed:] if crossed else ""
    _tail_base = _mandatory_tail + _raw_remainder
    _tail_cands = []
    if emit_text:
        _pres = _cand.ARTIFACT if getattr(_tail_comp, "artifact_path", None) is not None else _cand.LOSSY
        _art = str(_tail_comp.artifact_path) if getattr(_tail_comp, "artifact_path", None) is not None else None
        # The note rides with the digest, inside the candidate, so it is charged against the saving it announces and
        # a candidate that loses the selection takes the note with it.
        _digest_prefix = _mandatory_tail + marker_prefix
        if additions:
            _tail_cands.append(_cand.Candidate(strategy + "+additions", _digest_prefix + emit_text + "".join(additions),
                                               len(emit_text) + len(marker_prefix), _pres, _art))
        _tail_cands.append(_cand.Candidate(strategy, _digest_prefix + emit_text,
                                           len(emit_text) + len(marker_prefix), _pres, _art))
    if additions:
        _tail_cands.append(_cand.Candidate("additions", _tail_base + "".join(additions), len(_tail_base)))
    if not _mandatory_tail:
        # The renderer competes on the streamed tail too, under the same rules as the buffered path. Only when there is
        # no mandatory prefix: a redirect marker is information the model could not otherwise see, and a candidate that
        # dropped it would not be comparable.
        _tail_cands.extend(_cand.diagnostics_candidates(
            _raw_remainder or combined,
            artifact_path=str(_tail_comp.artifact_path) if getattr(_tail_comp, "artifact_path", None) is not None else None,
            handle=getattr(_tail_comp, "handle", None), pointer_mode=cfg.recovery_pointer))
    # The same narrow-comparison rule as the buffered path: it is only sound when every part of the payload sits in
    # the baseline's content class, so the per-character factor cancels. Otherwise the wide bound comes back.
    from . import tokens as _tokens_tail
    _tail_class = _tokens_tail.content_class(_raw_remainder or combined)
    _tail_same_class = all(_tokens_tail.content_class(c.payload) == _tail_class for c in _tail_cands)
    _sel = _cand.select(_tail_base, _tail_cands, same_class_ok=_tail_same_class,
                        original=_raw_remainder or combined, security_chars=len(_security_notice))
    tail_emit = _sel.payload
    _tail_record = _sel.record
    _rej_tail = _sel.rejected
    _tail_choice = _sel.name
    # A stream cannot retract what it already flushed, so the tail decision is verified against the whole emission:
    # if the selected tail does not make the total smaller than the raw output, the raw remainder is emitted.
    _lead = 1 if (streamed and tail_emit and not tail_emit.startswith("\n")) else 0
    _trail = 1 if (tail_emit and not tail_emit.endswith("\n")) else 0
    marker_chars = len(marker_prefix) if marker_prefix and tail_emit.startswith(marker_prefix) else 0
    _lead = 1 if (streamed and tail_emit and not tail_emit.startswith("\n")) else 0
    _trail = 1 if (tail_emit and not tail_emit.endswith("\n")) else 0
    emitted_chars = streamed + _lead + len(tail_emit) + _trail
    chars_saved = len(combined) - emitted_chars
    if _tail_choice != "baseline" and chars_saved <= 0:
        tail_emit = _mandatory_tail + _raw_remainder
        _tail_choice = "baseline-stream-overhead"
        marker_chars = 0
        _lead = 1 if (streamed and tail_emit and not tail_emit.startswith("\n")) else 0
        _trail = 1 if (tail_emit and not tail_emit.endswith("\n")) else 0
        emitted_chars = streamed + _lead + len(tail_emit) + _trail
        chars_saved = len(combined) - emitted_chars

    if tail_emit:
        # Nothing cut, nothing added: when the tail is exactly the child's remaining bytes and no marker or notice
        # was inserted, they go out verbatim. A guard with nothing to cut must not change the byte stream it guards.
        if (not marker_chars and not _mandatory_tail and _tail_choice == "baseline"
                and tail_emit == _raw_remainder):
            execution.emit_exact(tail_emit)
        else:
            execution.emit_exact(("\n" if streamed and not tail_emit.startswith("\n") else "") + tail_emit)
            if not tail_emit.endswith("\n"):
                execution.emit_exact("\n")

    if crossed:
        try:
            _sd, _dg, _yh = _stream_switches(cfg, resolved_cwd)
            _swp = cfg.home_dir / f"switches-{session_id}.json"
            _swp.parent.mkdir(parents=True, exist_ok=True)
            if not _swp.exists():
                _swp.write_text(_json.dumps({
                    "stream_digest": _sd,
                    "digest_gate": _dg,
                    "yield_hint": _yh,
                    "compact_threshold_chars": cutoff,
                    "command_aware_compaction": bool(cfg.command_aware_compaction),
                    "wrap_mode": _wrap_mode(),
                    "session_id": session_id,
                }, indent=2))
        except OSError:
            pass
    store.attach_post_result(
        session_id=session_id,
        tool_name="Bash",
        output_hash=stable_output_hash(combined),
        is_error=(rc != 0),
        git_hash=compute_git_state_hash(resolved_cwd),
        outcome="success" if rc == 0 else "failure",
        call_id=loop.call_id,
        output_chars=len(combined),
    )
    # The streaming path's record comes from the same selection that chose the tail; `net_chars` is re-stated over
    # the whole emission, because the prefix is already on the wire and cannot be taken back.
    rejected_records = list(_rej_tail)
    decision_record = dict(_tail_record)
    decision_record["candidate"] = _tail_choice
    decision_record["net_chars"] = chars_saved
    if secrets_count > 0 or decision_record["candidate"] != "baseline":
        store.record_metric(
            session_id=session_id,
            event_type="post_processed",
            chars_saved=chars_saved,
            secrets_redacted=secrets_count,
            gross_chars=decision_record["gross_chars"],
            overhead_chars=decision_record["overhead_chars"],
            est_tokens_saved=decision_record["est_tokens"],
            provider_usage_tokens=decision_record["provider_usage_tokens"],
            decision="accepted:" + decision_record["candidate"],
            reason=strategy,
        )
        _record_decision(store, session_id, decision_record, "stream", strategy, chars_saved)

    if os.name == "posix" and rc < 0:
        return 128 - rc
    return rc


def _record_degraded_run(cfg, cwd: str, session_id: str, reason: str) -> None:
    """Leave a record of a run that could not be guarded by state, in the one place this process can write.

    The decision store stays out of the workspace on purpose: a guarded process must not be able to edit what the
    guard remembers. This is not a decision record - it is the note that a decision could not be made - so it is safe
    to keep where the sandboxed process can write, and `hookbrake doctor` reads it back.
    """
    import json as _json
    import time as _time

    from .config import workspace_state_dir

    # Best effort, and never the reason a run fails: if the workspace has no state directory yet (nothing has been
    # rewritten in it), there is nothing to append to and the loud message above is the whole record.
    directory = workspace_state_dir(cwd, create=False)
    if directory is None or not directory.is_dir():
        return
    try:
        with open(Path(directory) / "degraded.jsonl", "a", encoding="utf-8") as fh:
            fh.write(_json.dumps({"ts": _time.strftime("%Y-%m-%dT%H:%M:%S"), "session": session_id,
                                  "reason": reason}) + "\n")
    except OSError:
        pass


def _open_state_store(cfg, cwd: str):
    """The state store, or None. Tries the configured path, then a workspace-local one, and gives up loudly.

    A host sandbox commonly gives a process a read-only home and a writable workspace, so the configured path can be
    unreachable while a perfectly good location exists next to the command being run.
    """
    from .state import StateStore

    configured = Path(cfg.db_path)
    try:
        configured.parent.mkdir(parents=True, exist_ok=True)
        return StateStore(configured)
    except Exception:
        pass
    # The configured home is unreachable, which is the normal case inside a host sandbox. Fall back to a writable
    # location that is NOT inside the working tree: a repository's .git directory, or a per-user temp directory keyed
    # by the workspace. Writing <cwd>/.hookbrake would put command lines and artifact paths in a path that `git add -A`
    # can stage. Moving cfg.home_dir as well keeps the artifact store and the recovery pointer pointing at the store
    # that actually holds the output, so nothing points at a file that was never written.
    # The workspace store: a sandbox makes the global home read-only and often the temp directory too, and the
    # workspace is the one place it can write. It is session state only - metrics, compaction records, the run's own
    # bookkeeping - and never a decision: decisions stay in the global store the hook opens, out of the model's reach.
    from .config import workspace_state_dir

    workspace = workspace_state_dir(cwd, create=True)
    if workspace is not None:
        try:
            return StateStore(Path(workspace) / "state.db")
        except Exception:
            pass

    from .config import fallback_state_dir

    fallback = fallback_state_dir(cwd)
    if fallback is None:
        return None
    try:
        fallback.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            os.chmod(fallback, 0o700)
        store = StateStore(fallback / "state.db")
        cfg.home_dir = fallback
        sys.stderr.write(f"[hookbrake] configured state location '{configured}' is not writable; "
                         f"using '{fallback}'\n")
        return store
    except Exception:
        return None


_AGENT_TOOLS_HINT = (
    "[hookbrake] tip: repository questions can be answered in one call - "
    "`hookbrake ask \"where is X defined\"`, `\"callers of X\"` or `\"what breaks if X changes\"`. "
    "It reads the local index, so it replaces a grep-then-cat chain rather than shrinking one."
)


def _record_artifact_session(artifacts_dir, comp, session_id: str) -> None:
    """An artifact indexed without its session cannot refuse a cross-session read: fill it in."""
    handle = getattr(comp, "handle", None)
    if not handle or not session_id or artifacts_dir is None:
        return
    try:
        from .artifacts import set_session
        set_session(artifacts_dir, handle, session_id)
    except Exception:  # noqa: BLE001 - an unrecorded session must not cost the output
        pass


def _agent_tools_hint(cfg, store, session_id: str, execution) -> None:
    """Tell the model once per session that the ask tool exists.

    Off by default (`agent_tools_hint`): it adds a line to a tool output, which is a fidelity change the user chooses.
    Once per session, tracked in the state store, so a long session pays for it once and never again.
    """
    try:
        if not getattr(cfg, "agent_tools_hint", False) or store is None:
            return
        if store.has_metric(session_id, "agent_tools_hint_sent"):
            return
        store.record_metric(session_id, "agent_tools_hint_sent", reason="sent")
        execution.emit_text("\n" + _AGENT_TOOLS_HINT + "\n", "stdout")
    except Exception:  # noqa: BLE001 - a hint must never break a command
        return


_STATELESS_STREAM_LIMIT = 1024 * 1024


def _run_without_store(cmd, cwd: str, *, redact: bool, strict: bool) -> int:
    """Run a firewall-allowed command without optimization or persistence.

    Entire output streams are checked before emission. Never spool to a file or send a
    truncated prefix: redaction patterns (e.g. multiline secrets) can cross read chunks.
    Withhold an oversize, unreadable or non-UTF-8 stream when redaction is enabled.
    """
    try:
        if not redact:
            return execution.shell_exit_status(subprocess.run(list(cmd), cwd=cwd).returncode)
        proc = subprocess.Popen(list(cmd), cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        rc, message = _launch_failure(cmd[0], cwd, exc)
        execution.emit_text(message + "\n", "stderr")
        return rc

    results = {}

    def drain(pipe, channel):
        raw = bytearray()
        failure = None
        try:
            with pipe:
                while True:
                    chunk = pipe.read(65536)
                    if not chunk:
                        break
                    if failure:
                        continue  # allow the child to finish without retaining this stream
                    if len(raw) + len(chunk) > _STATELESS_STREAM_LIMIT:
                        failure = "in-memory redaction limit exceeded"
                        raw.clear()
                    else:
                        raw.extend(chunk)
            if not failure and raw:
                text = bytes(raw).decode("utf-8")
                scrubbed = redact_secrets(text, strict=strict)
                results[channel] = (scrubbed.text.encode("utf-8") if scrubbed.count else bytes(raw), None)
                return
        except Exception:  # an unreadable stream or unavailable redactor is not a reason to expose its bytes
            failure = "cannot verify redaction"
        results[channel] = (b"", failure)

    with proc:
        readers = [threading.Thread(target=drain, args=(proc.stdout, "stdout")),
                   threading.Thread(target=drain, args=(proc.stderr, "stderr"))]
        for reader in readers:
            reader.start()
        for reader in readers:
            reader.join()
        rc = proc.wait()
    for channel in ("stdout", "stderr"):
        blob, failure = results.get(channel, (b"", "cannot verify redaction"))
        if failure:
            execution.emit_text(f"[hookbrake] {channel} withheld: {failure}.\n", "stderr")
        elif blob:
            execution.emit_bytes(blob, channel)
    return execution.shell_exit_status(rc)


def command_line_for_firewall(cmd) -> str:
    """The command line the firewall reads, built from the argv the wrapper is about to execute.

    The wrapper passes argv straight to the child (no shell), so the text has to be one the POSIX reader accepts while
    still naming the same arguments. Joining with spaces drops the quoting: `python -c open(x).write(y)` reached the
    parser as bare parentheses and was refused as unreadable. Windows' own list2cmdline was no better - it quotes only
    when a space is present, so `print('hello')` arrived unquoted - which is why the join is shlex on every platform
    and why the property can be tested anywhere.
    """
    return shlex.join([str(part) for part in cmd])


def run_wrapped_command(
    cmd: List[str],
    session_id: str = "wrap",
    cwd: Optional[str] = None,
    compact: bool = True,
    redact: bool = True,
    threshold: Optional[int] = None,
    config: Optional[HookBrakeConfig] = None,
) -> int:
    """
    Execute an arbitrary command guarded by PreToolUse firewall + loop breaker
    and PostToolUse secret redactor + failure-preserving output compactor.
    """
    if not cmd:
        sys.stderr.write("Error: No command specified. Usage: hookbrake wrap -- <command> [args...]\n")
        return 1

    resolved_cwd = cwd or os.getcwd()
    try:
        cfg = config or load_config(resolved_cwd)
    except ConfigError as exc:
        # Same rule as the hook: the guard stays on the built-in defaults, the wrapped command still runs,
        # and the warning names the file and the key.
        sys.stderr.write(f"[hookbrake:config-fallback] {exc}\n")
        sys.stderr.write("[hookbrake:config-fallback] Running on the built-in default rules until that is fixed; "
                         "your customisations are not in effect.\n")
        cfg = HookBrakeConfig()
    if threshold is not None:
        cfg.compact_threshold_chars = threshold
    store = _open_state_store(cfg, resolved_cwd)
    cmd_str = command_line_for_firewall(cmd)
    event = HookEvent(
        harness=HarnessType.GENERIC,
        phase="pre_tool",
        session_id=session_id,
        tool_name="Bash",
        tool_input={"command": cmd_str},
        cwd=resolved_cwd,
    )

    fw = check_pre_tool_firewall(event, cfg)
    if not fw.allowed:
        if store is not None:
            store.record_metric(session_id, "firewall_blocked", reason=fw.rule_id)
        sys.stderr.write(fw.reason + "\n")
        return 2

    if fw.action == "warn" and fw.rule_id == "package-not-found":
        sys.stderr.write(fw.reason + "\n")

    # Only stateful optimization/accounting fail open. The stateless firewall has already run.
    if store is None:
        enabled = bool(redact and cfg.redact_secrets)
        reason = f"no writable state store (configured: {cfg.db_path})"
        sys.stderr.write(
            "[hookbrake] " + reason + "; this command runs unguarded by state and uncompacted.\n"
            "[hookbrake] not enforced in this session: loop breaker, session caps, project budget, provenance gate "
            "approvals, retry control.\n"
            + ("[hookbrake] stateless redaction remains active.\n" if enabled else "[hookbrake] redaction is disabled.\n"))
        _record_degraded_run(cfg, resolved_cwd, session_id, reason)
        return _run_without_store(cmd, resolved_cwd, redact=enabled, strict=_strict_redaction(cfg))

    from .caps import check_caps
    from .features import run_feature

    cap = run_feature("caps", lambda: check_caps(event, store, cfg), None, store, session_id)
    if cap is not None and cap.deny:
        store.record_metric(session_id, "cap_blocked", reason=cap.reason)
        sys.stderr.write(cap.reason + "\n")
        return 2
    if cap is not None and cap.warn:
        sys.stderr.write(cap.warn + "\n")

    from .budgets import check_budget

    bud = run_feature("budget", lambda: check_budget(event, store, cfg), None, store, session_id)
    if bud is not None and bud.deny:
        store.record_metric(session_id, "budget_blocked", reason=bud.reason)
        sys.stderr.write(bud.reason + "\n")
        return 2
    if bud is not None and bud.warn:
        sys.stderr.write(bud.warn + "\n")

    from .ratelimit import repeat_warning

    rl = run_feature("ratelimit", lambda: repeat_warning(event, store, cfg), "", store, session_id)
    if rl:
        sys.stderr.write(rl + "\n")

    loop = check_loop_breaker(event, store, cfg)
    if not loop.allowed:
        sys.stderr.write(loop.reason + "\n")
        return 2

    # v4: stream-cutoff mode is opt-in via HOOKBRAKE_WRAP_MODE=stream; default 'hold'
    # (and any unrecognised value) keeps the v3 behaviour below untouched.
    if _wrap_mode() == "stream":
        return _run_stream(cmd, cmd_str, session_id, resolved_cwd, compact, redact, cfg, store, loop)

    _run_started = time.time()
    try:
        proc = subprocess.run(
            cmd,
            cwd=resolved_cwd,
            capture_output=True,
            text=False,
            env=_child_env(),
        )
    except OSError as exc:
        code, message = _launch_failure(cmd[0], resolved_cwd, exc)
        sys.stderr.write(message + "\n")
        return code

    # Bytes in, not text: decoding with errors="replace" rewrote output that was not valid UTF-8, and a text-mode
    # capture translated CRLF to LF on the way in (fourth directive, section 4). Both are fidelity losses the
    # wrapper cannot undo after the fact, so it reads bytes and decides.
    _raw_out = proc.stdout or b""
    _raw_err = proc.stderr or b""
    _streams = execution.decode_streams(_raw_out, _raw_err)
    if _streams.binary:
        # Not valid UTF-8. Secret protection still runs, on the lossy view, because "we could not decode it" is not a
        # reason to hand a credential to a model. Only when nothing is found do the child's own bytes go out.
        _bin_secrets = 0
        _redacted = _streams.stdout_text + _streams.stderr_text
        if redact and cfg.redact_secrets:
            _scan = redact_secrets(_redacted, strict=_strict_redaction(cfg))
            _redacted, _bin_secrets = _scan.text, _scan.count
        if _bin_secrets:
            # emit_exact for the payload, for the same reason: a text stream rewrites its newlines on Windows. The
            # notice below it is our own line and stays on the text stream.
            execution.emit_exact(_redacted, "stdout")
            execution.emit_text(
                f"[hookbrake] Redacted {_bin_secrets} secret(s) from output that was not valid UTF-8; it is shown "
                "decoded lossily because the original bytes could not be protected.\n", "stderr")
            store.record_metric(session_id, "binary_redacted", secrets_redacted=_bin_secrets,
                                reason="output is not valid utf-8")
        else:
            execution.emit_bytes(_raw_out, "stdout")
            execution.emit_bytes(_raw_err, "stderr")
            store.record_metric(session_id, "binary_passthrough", reason="output is not valid utf-8")
        return execution.shell_exit_status(proc.returncode)

    def _process_stream(combined: str, emit, allow_redirect: bool, compact: bool, primary: bool) -> None:
        """Redact, inline, compact and account one stream, then hand the payload to `emit`.

        One call per stream: the pipeline is the same authority on both, and each payload goes out on the
        stream it arrived on, so the wrapper stops asserting that a command's stderr is its stdout.
        """
        # `compact` arrives as a parameter because it is rebound inside (a "showing" redirect turns it off for this
        # stream only): one stream's decision must not silently change the other stream's.
        secrets_count = 0
        _security_notice = ""
        if redact and cfg.redact_secrets and combined:
            red = redact_secrets(combined, strict=_strict_redaction(cfg))
            combined = red.text
            secrets_count = red.count
            if secrets_count > 0:
                _security_notice = (
                    f"[hookbrake] Redacted {secrets_count} secret(s) ({', '.join(red.types_found)}) from wrapped output.\n"
                )
                sys.stderr.write(_security_notice)

        if len(combined) < 1500:
            _rt = _redirect_target(cmd_str) if allow_redirect else None
            if _rt:
                _rp = _rt if os.path.isabs(_rt) else os.path.join(resolved_cwd, _rt)
                try:
                    # Only a file this run wrote is this command's output: a file that was already there when the
                    # command started is somebody else's content, and inlining it would hand the model a document
                    # the command never produced.
                    _rok = (os.path.isfile(_rp) and not os.path.islink(_rp)
                            and os.path.getsize(_rp) <= _REDIRECT_MAX_FILE_CHARS
                            and os.path.getmtime(_rp) >= _run_started - 1.0)
                except OSError:
                    _rok = False
                if _rok:
                    with open(_rp, encoding="utf-8", errors="replace") as _fh:
                        _rc = _fh.read()
                    if _rc:
                        # v3e: when the operator raises the compaction threshold, the redirect digest
                        # follows it (small redirected logs are merely pointed to, not inlined).
                        _red_min = max(cfg.compact_threshold_chars, 1)
                        _how = "digesting" if len(_rc) > _red_min else "showing"
                        _marker = (f"[hookbrake: output was redirected to {_rt} ({len(_rc):,} chars); "
                                   f"{_how} it here so it does not need to be re-read. The raw file stays on disk.]" + "\n")
                        # Recorded v3c firings all had empty captured output (cmd > log 2>&1);
                        # keep any real captured output ahead of the digest instead of dropping it.
                        combined = (combined + "\n" + _marker + _rc) if combined else (_marker + _rc)
                        if _how == "showing":
                            compact = False
                        if redact and cfg.redact_secrets:
                            red = redact_secrets(combined, strict=_strict_redaction(cfg))
                            combined = red.text
                            secrets_count += red.count

        redact_input = combined
        chars_saved = 0
        strategy = "passthrough"
        # Test variant (env HOOKBRAKE_SOURCE_PASSTHROUGH=1): output that is not a test log (source reads, rg, listings, git output)
        # and is at most 30,000 chars passes through uncut, because a cut source read makes the agent read the same file again.
        # Test logs and anything larger are compacted as before.
        if compact and combined and os.environ.get("HOOKBRAKE_SOURCE_PASSTHROUGH") == "1" and len(combined) <= 30000 and not _TESTLOG_RX.search(combined):
            compact = False
        # v2 command-aware compaction (default on): file-read/review commands pass byte-identical
        # (eliding them forces re-reads; measured LV2 ratio 1.181). Content that is a test log still
        # compacts under any command (e.g. `cat run.log`). Unknown commands compact only when it pays.
        v2_unknown = False
        # Rerun delta (wrapper only): compare per-test failure signatures with the previous run
        # of this same command; failure details are only collapsed when they are identical.
        # Rerun state is per command, so only the primary stream updates it: a second stream's empty signature set
        # would overwrite the baseline and turn every rerun into a first run.
        state_dir = cfg.db_path.parent / "rerun" if primary else None
        cur_sigs = rerun_delta.failure_signatures(redact_input) if (proc.returncode != 0 and primary) else None
        prev_sigs = rerun_delta.load_previous(state_dir, session_id, resolved_cwd, cmd_str) if primary else None
        if compact and combined and cfg.command_aware_compaction:
            v2_class = command_compaction_class(cmd_str, read_compact_globs(cfg))
            if v2_class == "never" and len(combined) <= cfg.command_aware_hard_cap_chars and not digestable_log(combined):
                compact = False
            elif v2_class == "unknown" and not digestable_log(combined):
                v2_unknown = True
        if compact and combined:
            # v3 mask-at-birth: replayable bulk logs (test/build/install output) digest from a lower band
            # (1,500 chars) whatever the command, because their content is reproducible and the digest keeps
            # every failure id inline. File reads/searches/git output keep the full threshold.
            eff_threshold = cfg.compact_threshold_chars
            # The 1500-char low band exists only at the default threshold; when the operator raises the
            # threshold (v3e HOOKBRAKE_COMPACT_THRESHOLD_CHARS) small digestable logs pass through too.
            if cfg.compact_threshold_chars <= 2500 and 1500 <= len(combined) <= cfg.compact_threshold_chars and digestable_log(combined):
                eff_threshold = 1500
            # v3f digest size floor: below the floor the digest hides more than it saves. The recorded
            # runs lose at 5,486 and 6,254 chars (tsr 1.336 tokens / 1.264 cost, rbf 1.232 / 1.098: the
            # agent re-ran because the digest hid the failing assertion) and win from 13,483 chars
            # (ci8 0.806, dep7 0.822, gtf 0.736), so anything smaller passes through untouched.
            # The redirected-file digest below is exempt: it inlines output the agent could not see.
            # v4h per-output profit gate: the counted-run cost model decides whether compacting THIS output is
            # predicted to save. The probe runs the compactor offline (no artifact, no quota) to learn what it
            # would leave, then the gate compares the predicted cost ratio with the bar. Not a real saving means
            # the output passes through untouched, which is what the model says is cheaper.
            if cfg.profit_gate:
                probe = compact_output(
                    combined,
                    threshold_chars=eff_threshold,
                    min_input_chars=cfg.compact_min_input_chars,
                    artifacts_dir=None,
                    token_gate=False,
                    shapes=cfg.compact_shapes,
                    pointer_mode=cfg.recovery_pointer,
                    banner=False,
                    command=cmd_str,
                    exit_code=None,
                )
                decision = profit_gate(len(combined), len(probe.text), cfg.profit_gate_calls_after,
                                       cfg.profit_gate_run_tokens, cfg.profit_gate_max_cost_ratio_pct)
                if not decision.compact:
                    eff_threshold = max(eff_threshold, len(combined) + 1)
                if cfg.net_benefit_shadow:
                    # Shadow only: the controller's verdict is recorded, never acted on, until its unbounded terms
                    # (extra calls, polling, host capability, calibration) carry values. Its reason names them.
                    from . import netbenefit as _nb
                    _nb_decision = _nb.decide(
                        original_tokens=max(1, len(combined) // 4),
                        optimized_tokens=max(0, len(probe.text) // 4),
                        recovery=_nb.Recovery(0.0 if probe.artifact_path is None else _nb.UNKNOWN, 0, 0.0, 0),
                        estimation_uncertainty=0.5,
                        information_loss=False,
                        calibration="heuristic-wide",
                    )
                    # The divergence window starts here: every row records what the controller would have done AND what
                    # the live gate did, so the flip commit can summarise agreements and disagreements from data rather
                    # than from memory. A row where the controller admits and the live gate passed the payload through
                    # is a permissive disagreement, which the definition of done requires to be zero.
                    _live = "compact" if decision.compact else "passthrough"
                    store.record_metric(
                        session_id=session_id,
                        event_type="netbenefit_shadow",
                        decision="admitted" if _nb_decision.admitted else "rejected",
                        reason=f"live_gate={_live}; " + _nb_decision.reason[:380],
                        gross_chars=int(_nb_decision.benefit_lower_tokens or 0),
                        est_tokens_saved=int(_nb_decision.margin_tokens or 0),
                    )
            if cfg.digest_min_chars > 0 and len(combined) < cfg.digest_min_chars:
                eff_threshold = max(eff_threshold, len(combined) + 1)
            comp = compact_output(
                combined,
                threshold_chars=eff_threshold,
                min_input_chars=cfg.compact_min_input_chars,
                artifacts_dir=cfg.artifacts_dir,
                token_gate=cfg.compact_token_gate,
                shapes=cfg.compact_shapes,
                pointer_mode=cfg.recovery_pointer,
                banner=_retrieve_banner(),
                command=cmd_str,
                exit_code=None,
                lean_digest=cfg.lean_digest,
                lean_compare_chars=cfg.lean_compare_chars,
            )
            _record_artifact_session(cfg.artifacts_dir, comp, session_id)
            if v2_unknown and (comp.original_chars <= 2 * cfg.compact_threshold_chars or comp.final_chars > int(0.6 * comp.original_chars)):
                comp = CompactionResult(text=combined, was_compacted=False, original_chars=len(combined), final_chars=len(combined), strategy="passthrough")
            compacted = comp.text
            strategy = comp.strategy
            if cur_sigs and prev_sigs and comp.was_compacted and comp.artifact_path is not None:
                delta = rerun_delta.describe(prev_sigs, cur_sigs)
                if delta is None:
                    pointer = "[hookbrake: " + _pointer_display(comp.artifact_path, cfg.recovery_pointer) + "]"
                    reps = rerun_delta.bump_repeats(state_dir, session_id, resolved_cwd, cmd_str)
                    compacted = rerun_delta.same_failures_note(cur_sigs, pointer, repeats=reps)
                    strategy = strategy + "+rerun-same"
                else:
                    rerun_delta.reset_repeats(state_dir, session_id, resolved_cwd, cmd_str)
                    compacted = delta + "\n" + compacted
                    strategy = strategy + "+rerun-delta"
        # Rerun-delta state tracks every run of this command, compacted or not: a passing
        # run must reset the previous-failure baseline even when v2 passed it through whole.
        if state_dir is not None:
            rerun_delta.save_current(state_dir, session_id, resolved_cwd, cmd_str, cur_sigs)
        # ---- candidate construction: every optional addition happens here, before any decision (finding B1) ----
        additions = []
        # v3b identical-retrieval nudge: a byte-identical read of an artifact log already returned its
        # answer once; repeating it wastes a whole agent turn (~35k cached tokens measured on LV3-typ).
        if state_dir is not None and ".hookbrake/artifacts/" in cmd_str and _re.match(
                r"\s*(rg|grep|sed|cat|head|tail|awk|less|find|strings)\b", cmd_str):
            seenp = state_dir / (session_id + ".retrieval-seen")
            try:
                seen = seenp.read_text().splitlines()
            except OSError:
                seen = []
            if cmd_str in seen:
                additions.append("\n[hookbrake: this exact retrieval already ran above and its output is in context; "
                                 "scroll up instead of re-running it]")
            else:
                try:
                    with seenp.open("a") as fh:
                        fh.write(cmd_str + "\n")
                except OSError:
                    pass
        # SO-D definition prefetch: opt-in only (finding B2), and part of the candidate, never appended afterwards.
        if cfg.prefetch_definitions:
            _pf = prefetch.prefetch_block(cmd_str, redact_input, resolved_cwd)
            if _pf:
                additions.append(_pf)

        _compacted = compacted if "compacted" in dir() else combined
        # What the compaction step provably kept, so verification can check it rather than trust the strategy name.
        from . import candidate as _cand
        _comp_obj = comp if "comp" in dir() else None
        _artifact = getattr(_comp_obj, "artifact_path", None)
        _pres = (_cand.LEXICAL if "json" in strategy.split("+")
                 else (_cand.ARTIFACT if _artifact is not None else _cand.LOSSY))
        _art_path = str(_artifact) if _artifact is not None else None
        _body = _compacted if _pres == _cand.LEXICAL else None
        candidates = []  # most-featured first: the decision takes the first admissible one
        if _compacted != redact_input:
            if additions:
                candidates.append(_cand.Candidate(strategy + "+additions", _compacted + "".join(additions),
                                                  len(_compacted), _pres, _art_path, _body))
            candidates.append(_cand.Candidate(strategy, _compacted, len(_compacted), _pres, _art_path, _body))
        elif additions:
            candidates.append(_cand.Candidate("additions", redact_input + "".join(additions), len(redact_input)))
        # The verified event renderer competes here on the same terms as the hook path: the same coverage gate, the
        # same eligibility rule (a render with no recovery route is never offered), and the same pointer mode the user
        # configured. It is offered, not appended, so the independent verifier decides whether it may win.
        if "+rerun-delta" not in strategy:
            # Not offered when the view carries a rerun delta: the delta says what changed since the last run and the
            # model could not otherwise see it, so a candidate without it is not comparable to the baseline.
            candidates.extend(_cand.diagnostics_candidates(
                redact_input, artifact_path=_art_path, handle=getattr(_comp_obj, "handle", None),
                pointer_mode=cfg.recovery_pointer))
        # The narrow bound is only sound when the whole emitted payload sits in the baseline's content class, so the
        # per-character factor cancels. A pointer, a warning line or an addition in another script changes the mix, and
        # then the wide bound comes back (a bound that is wrong in the permissive direction would look like a saving).
        from . import tokens as _tokens_mod
        _base_class = _tokens_mod.content_class(redact_input)
        _same_class = (_tokens_mod.content_class(_compacted) == _base_class
                       and all(_tokens_mod.content_class(a) == _base_class for a in additions))
        combined, chosen, decision_record, rejected_records = _choose_payload(
            redact_input, candidates, same_class_ok=_same_class, original=redact_input,
            security_chars=len(_security_notice),
            allow_character_floor=getattr(cfg, "admission_allow_character_floor", False))
        # Signed net, measured on the bytes the model receives: the emit below adds a newline when the payload does not
        # end with one, and that newline is part of what is printed.
        # Signed net character savings measured against the final rendered payload. The emitter must not append
        # additional formatting after selection, so there is no extra character to account for.
        chars_saved = decision_record["net_chars"]
        strategy = chosen if chosen != "baseline" else strategy
        _record_pointer_event(store, session_id, [combined] + [c.payload for c in candidates], chosen, loop.call_id)

        if primary:
            # One post-result row per call, taken from the stream that carries the tool result (stdout unless the
            # command wrote only to stderr). The outcome is the process's state, not an inference from the text.
            _outcome = execution.outcome_state(proc.returncode)
            store.attach_post_result(
                session_id=session_id,
                tool_name="Bash",
                output_hash=stable_output_hash(combined),
                is_error=(_outcome == execution.FAILURE),
                git_hash=compute_git_state_hash(resolved_cwd),
                outcome=_outcome,
                call_id=loop.call_id,
                output_chars=len(combined),
            )
        for _rej in rejected_records:
            # A built-and-rejected candidate is recorded too, so "an addition turned a profitable candidate into an
            # unprofitable one" is visible rather than silent. Its net is signed: negative means the payload grew.
            store.record_metric(
                session_id=session_id,
                event_type="optimization_rejected",
                chars_saved=_rej["net_chars"],
                reason=_rej["candidate"],
                gross_chars=_rej["gross_chars"],
                overhead_chars=_rej["overhead_chars"],
                est_tokens_saved=_rej["est_tokens"],
                provider_usage_tokens=_rej["provider_usage_tokens"],
                decision="rejected:" + _rej["candidate"],
            )
        if secrets_count > 0 or decision_record["candidate"] != "baseline":
            store.record_metric(
                session_id=session_id,
                event_type="post_processed",
                chars_saved=chars_saved,
                secrets_redacted=secrets_count,
                gross_chars=decision_record["gross_chars"],
                overhead_chars=decision_record["overhead_chars"],
                est_tokens_saved=decision_record["est_tokens"],
                provider_usage_tokens=decision_record["provider_usage_tokens"],
                decision="accepted:" + decision_record["candidate"],
                reason=strategy,
            )
            _record_decision(store, session_id, decision_record, "hold", strategy, chars_saved)

        # Fifth directive, section 10: a payload already delivered to this session can be replaced by a reference,
        # but only when the host contract makes a reference safe. Otherwise the original goes out, unchanged.
        from . import session_dedup as _dedup
        # 06.2: the exposure record says what reached the model, not merely that a command ran - the event that
        # produced it, the producer, the representation, and the recovery route when the compaction stored one.
        _exp_recovery = (getattr(_comp_obj, "handle", None) or "") if "_comp_obj" in dir() else ""
        from . import session_identity as _si
        combined, _dedup_decision = _dedup.apply(
            combined, session_id, cfg, store, command=cmd_str,
            event_ids=(str(getattr(loop, "call_id", "") or ""),), producer="wrapper",
            representation=("compacted" if strategy not in ("", "passthrough") else "full"),
            recovery=_exp_recovery, source_version=_si.source_version(resolved_cwd),
            policy_version=_si.policy_fingerprint(cfg))
        emit(combined)

    _primary = "stdout" if _streams.stdout_text else "stderr"
    # emit_exact, not emit_text: `sys.stdout` is a text stream, and on Windows a text stream turns every
    # "\n" into "\r\n" on write. A child that emitted LF came back through the wrapper as CRLF, so the
    # payload differed from the same command run without the wrapper - the one thing a wrapper may not do.
    _process_stream(_streams.stdout_text, lambda t: execution.emit_exact(t, "stdout"), True, compact,
                    _primary == "stdout")
    _process_stream(_streams.stderr_text, lambda t: execution.emit_exact(t, "stderr"), False, compact,
                    _primary == "stderr")

    _agent_tools_hint(cfg, store, session_id, execution)
    # POSIX: a signal-killed child has a negative code; report it as a shell does (128 + signal number).
    return execution.shell_exit_status(proc.returncode)
