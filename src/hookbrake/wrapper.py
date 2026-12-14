"""Universal shell/command wrapper enforcing HookBrake guardrails for any agent or workflow."""

from __future__ import annotations

import json as _json
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from .adapters import HarnessType, HookEvent
from .circuit_breaker import check_loop_breaker
from .state import compute_git_state_hash, stable_output_hash
import re as _re
from .profit import gate as profit_gate
from .compactor import CompactionResult, _pointer_display, compact_output, command_compaction_class, digestable_log

_TESTLOG_RX = _re.compile(r"test session starts|\d+ (passed|failed)|ERROR collecting|=+ (FAILURES|ERRORS) =+|short test summary|Traceback \(most recent")
from .config import ConfigError, HookBrakeConfig, load_config
from .firewall import check_pre_tool_firewall
from .redactor import redact_secrets
from . import prefetch, rerun_delta
from .state import StateStore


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
_REDIRECT_RX = _re.compile(r"(?:^|\s)(?:\d+>|&>|>)\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s;|&<>]+))")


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

    Streams child output live (flushed per pipe read, stdout+stderr merged like a terminal)
    up to cfg.compact_threshold_chars, teeing everything into memory. Past the cutoff the
    remainder is held and the compacted digest (or the held remainder itself, when the
    command-aware rules pass it through) is emitted at command end. Under the cutoff the
    model-visible stream is byte-identical to the unwrapped command: no hold-back, no
    digest, no artifact pointer. Fail-safe: launch/IO errors degrade to the same messages
    and exit codes as hold mode, and a mid-stream failure emits what it has.
    """
    cutoff = max(0, cfg.compact_threshold_chars)
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=resolved_cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=False,
        )
    except OSError as exc:
        code, message = _launch_failure(cmd[0], resolved_cwd, exc)
        sys.stderr.write(message + "\n")
        return code

    secrets_count = 0
    all_parts: List[str] = []
    carry = ""
    streamed = 0
    crossed = False
    # v4g: with the digest switched off there is nothing to hold for; stream everything
    # through (byte-identical passthrough) instead of crossing into hold-and-emit.
    digest_enabled = _stream_switches(cfg, resolved_cwd)[0] and _stream_switches(cfg, resolved_cwd)[1] != "none"

    def _marker() -> None:
        sys.stdout.write(
            f"\n[hookbrake: output exceeded {cutoff:,} chars; the rest is held and its "
            f"digest follows when the command ends. The full raw output is saved under "
            f".hookbrake/artifacts/.]\n"
        )
        sys.stdout.flush()

    try:
        raw = proc.stdout
        assert raw is not None
        while True:
            chunk_b = raw.read1(65536) if hasattr(raw, "read1") else raw.read(65536)
            if not chunk_b:
                break
            chunk = chunk_b.decode("utf-8", "replace")
            all_parts.append(chunk)
            if crossed:
                continue  # held; redaction and emission happen at command end
            pending = carry + chunk
            if redact and cfg.redact_secrets:
                red = redact_secrets(pending, strict=cfg.strict_policy)
                pending = red.text
                secrets_count += red.count
            if len(pending) <= _STREAM_CARRY_CHARS:
                carry = pending
                continue
            emit, carry = pending[:-_STREAM_CARRY_CHARS], pending[-_STREAM_CARRY_CHARS:]
            if streamed + len(emit) <= cutoff or not digest_enabled:
                sys.stdout.write(emit)
                sys.stdout.flush()
                streamed += len(emit)
            else:
                crossed = True
                _marker()
        rc = proc.wait()
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass
        rc = proc.wait()

    if not crossed and carry:
        if streamed + len(carry) <= cutoff or not digest_enabled:
            sys.stdout.write(carry)
            sys.stdout.flush()
            streamed += len(carry)
        else:
            crossed = True
            _marker()
        carry = ""

    combined_raw = "".join(all_parts)
    combined = combined_raw
    if redact and cfg.redact_secrets and combined:
        red = redact_secrets(combined, strict=cfg.strict_policy)
        combined = red.text

    chars_saved = 0
    strategy = "stream-passthrough"
    tail_emit = ""

    # F3 redirect digest: additive marker + content at command end (same semantics as hold).
    if len(combined) < 1500:
        _rt = _redirect_target(cmd_str)
        if _rt:
            _rp = _rt if os.path.isabs(_rt) else os.path.join(resolved_cwd, _rt)
            try:
                _rok = (os.path.isfile(_rp) and not os.path.islink(_rp)
                        and os.path.getsize(_rp) <= _REDIRECT_MAX_FILE_CHARS)
            except OSError:
                _rok = False
            if _rok:
                with open(_rp, encoding="utf-8", errors="replace") as _fh:
                    _rc = _fh.read()
                # Only a redirect whose content crosses the digest floor is worth a word. Below it
                # the guarded arm must show exactly what the bare arm showed - nothing - because the
                # notice and the file body are tokens the unwrapped command never spent.
                _red_min = max(cfg.compact_threshold_chars, 1)
                if _rc and len(_rc) > _red_min:
                    tail_emit += (f"[hookbrake: output was redirected to {_rt} ({len(_rc):,} chars); "
                                  f"digesting it here so it does not need to be re-read. The raw file stays on disk.]" + "\n")
                    compact_redirect = True
                    if redact and cfg.redact_secrets:
                        red = redact_secrets(tail_emit, strict=cfg.strict_policy)
                        tail_emit = red.text
                        secrets_count += red.count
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

    # Rerun-delta state tracks every run of this command, compacted or not.
    state_dir = cfg.db_path.parent / "rerun"
    cur_sigs = rerun_delta.failure_signatures(combined) if rc != 0 else None
    prev_sigs = rerun_delta.load_previous(state_dir, session_id, resolved_cwd, cmd_str)

    if crossed and compact and combined:
        stream_digest, digest_gate, yield_hint = _stream_switches(cfg, resolved_cwd)
        comp = compact_output(
            combined,
            threshold_chars=cutoff,
            min_input_chars=cfg.compact_min_input_chars,
            artifacts_dir=cfg.artifacts_dir,
            pointer_mode=cfg.recovery_pointer,
            banner=_retrieve_banner(),
            command=cmd_str,
            exit_code=rc,
        )
        v2_class = command_compaction_class(cmd_str)
        if v2_class == "never" and len(combined) <= cfg.command_aware_hard_cap_chars and not digestable_log(combined):
            comp = CompactionResult(text=combined, was_compacted=False, original_chars=len(combined),
                                    final_chars=len(combined), strategy="passthrough")
        # v4f/v4g gates on the digest of the held tail (zero model cost: compact-then-compare).
        if not stream_digest or digest_gate == "none":
            comp = CompactionResult(text=combined, was_compacted=False, original_chars=len(combined),
                                    final_chars=len(combined), strategy="passthrough-digest-off")
        elif digest_gate == "size2x" and len(combined) < 2 * cutoff:
            comp = CompactionResult(text=combined, was_compacted=False, original_chars=len(combined),
                                    final_chars=len(combined), strategy="passthrough-size2x")
        elif digest_gate == "profit" and comp.was_compacted and len(comp.text) >= len(combined):
            comp = CompactionResult(text=combined, was_compacted=False, original_chars=len(combined),
                                    final_chars=len(combined), strategy="passthrough-profit")
        if comp.was_compacted:
            emit_text = comp.text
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
            tail_emit += emit_text
            chars_saved += max(0, len(combined) - streamed - len(emit_text))
        else:
            # Rules pass the full output through: emit the held remainder so the model
            # ends up with exactly the raw output, same as unwrapped.
            tail_emit += combined[streamed:]
            strategy += "+held-passthrough"
    if state_dir is not None:
        rerun_delta.save_current(state_dir, session_id, resolved_cwd, cmd_str, cur_sigs)

    # v3b identical-retrieval nudge (additive trailing note, same as hold).
    if state_dir is not None and ".hookbrake/artifacts/" in cmd_str and _re.match(
            r"\s*(rg|grep|sed|cat|head|tail|awk|less|find|strings)\b", cmd_str):
        seenp = state_dir / (session_id + ".retrieval-seen")
        try:
            seen = seenp.read_text().splitlines()
        except OSError:
            seen = []
        if cmd_str in seen:
            tail_emit += ("\n[hookbrake: this exact retrieval already ran above and its output is in context; "
                          "scroll up instead of re-running it]")
        else:
            try:
                with seenp.open("a") as fh:
                    fh.write(cmd_str + "\n")
            except OSError:
                pass

    # SO-D definition prefetch (additive trailing block, same as hold). Off by default: it is text
    # the bare arm never printed, so it only earns its tokens when the operator asks for it.
    if getattr(cfg, "prefetch_definitions", False):
        tail_emit += prefetch.prefetch_block(cmd_str, combined, resolved_cwd)

    if tail_emit:
        if tail_emit == combined_raw:
            # Nothing was rewritten: these are the child's own bytes, and the guarded arm has to be
            # indistinguishable from the bare one - including whether the output ends in a newline.
            sys.stdout.write(tail_emit)
        else:
            sys.stdout.write(("\n" if streamed and not tail_emit.startswith("\n") else "") + tail_emit)
            if not tail_emit.endswith("\n"):
                sys.stdout.write("\n")
        sys.stdout.flush()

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
    if secrets_count > 0 or chars_saved > 0:
        store.record_metric(
            session_id=session_id,
            event_type="post_processed",
            chars_saved=chars_saved,
            secrets_redacted=secrets_count,
            reason=strategy,
        )

    if os.name == "posix" and rc < 0:
        return 128 - rc
    return rc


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
        sys.stderr.write(f"[hookbrake:config-error] {exc}\n")
        return 126
    if threshold is not None:
        cfg.compact_threshold_chars = threshold
    try:
        store = StateStore(cfg.db_path)
    except Exception as exc:
        sys.stderr.write(f"[hookbrake] Error: cannot open state store at '{cfg.db_path}': {exc}\n")
        return 1

    cmd_str = subprocess.list2cmdline(cmd) if os.name == "nt" else " ".join(cmd)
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
        store.record_metric(session_id, "firewall_blocked", reason=fw.rule_id)
        sys.stderr.write(fw.reason + "\n")
        return 2

    if fw.action == "warn" and fw.rule_id == "package-not-found":
        sys.stderr.write(fw.reason + "\n")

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

    try:
        proc = subprocess.run(
            cmd,
            cwd=resolved_cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        code, message = _launch_failure(cmd[0], resolved_cwd, exc)
        sys.stderr.write(message + "\n")
        return code

    parts = [p for p in (proc.stdout, proc.stderr) if p]
    # Merge the two streams the way a terminal shows them: a separator only when the previous
    # stream did not end its own line. Joining with "\n" unconditionally added a blank line that the
    # bare command never printed.
    combined = ""
    for part in parts:
        if combined and not combined.endswith("\n"):
            combined += "\n"
        combined += part
    combined_raw = combined

    secrets_count = 0
    if redact and cfg.redact_secrets and combined:
        red = redact_secrets(combined, strict=cfg.strict_policy)
        combined = red.text
        secrets_count = red.count
        if secrets_count > 0:
            sys.stderr.write(
                f"[hookbrake] Redacted {secrets_count} secret(s) ({', '.join(red.types_found)}) from wrapped output.\n"
            )

    if len(combined) < 1500:
        _rt = _redirect_target(cmd_str)
        if _rt:
            _rp = _rt if os.path.isabs(_rt) else os.path.join(resolved_cwd, _rt)
            try:
                _rok = (os.path.isfile(_rp) and not os.path.islink(_rp)
                        and os.path.getsize(_rp) <= _REDIRECT_MAX_FILE_CHARS)
            except OSError:
                _rok = False
            if _rok:
                with open(_rp, encoding="utf-8", errors="replace") as _fh:
                    _rc = _fh.read()
                # Only a redirect whose content crosses the digest floor earns a word. Below it the
                # guarded arm must show exactly what the bare arm showed - nothing - because the
                # notice and the file body are tokens the unwrapped command never spent.
                _red_min = max(cfg.compact_threshold_chars, 1)
                if _rc and len(_rc) > _red_min:
                    _marker = (f"[hookbrake: output was redirected to {_rt} ({len(_rc):,} chars); "
                               f"digesting it here so it does not need to be re-read. The raw file stays on disk.]" + "\n")
                    # Recorded v3c firings all had empty captured output (cmd > log 2>&1);
                    # keep any real captured output ahead of the digest instead of dropping it.
                    combined = (combined + "\n" + _marker + _rc) if combined else (_marker + _rc)
                    if redact and cfg.redact_secrets:
                        red = redact_secrets(combined, strict=cfg.strict_policy)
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
    state_dir = cfg.db_path.parent / "rerun"
    cur_sigs = rerun_delta.failure_signatures(redact_input) if proc.returncode != 0 else None
    prev_sigs = rerun_delta.load_previous(state_dir, session_id, resolved_cwd, cmd_str)
    if compact and combined and cfg.command_aware_compaction:
        v2_class = command_compaction_class(cmd_str)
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
                exit_code=proc.returncode,
            )
            decision = profit_gate(len(combined), len(probe.text), cfg.profit_gate_calls_after,
                                   cfg.profit_gate_run_tokens, cfg.profit_gate_min_saving_pct)
            if not decision.compact:
                eff_threshold = max(eff_threshold, len(combined) + 1)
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
            exit_code=proc.returncode,
        )
        if v2_unknown and (comp.original_chars <= 2 * cfg.compact_threshold_chars or comp.final_chars > int(0.6 * comp.original_chars)):
            comp = CompactionResult(text=combined, was_compacted=False, original_chars=len(combined), final_chars=len(combined), strategy="passthrough")
        combined = comp.text
        chars_saved = comp.chars_saved
        strategy = comp.strategy
        if cur_sigs and prev_sigs and comp.was_compacted and comp.artifact_path is not None:
            delta = rerun_delta.describe(prev_sigs, cur_sigs)
            if delta is None:
                pointer = "[hookbrake: " + _pointer_display(comp.artifact_path, cfg.recovery_pointer) + "]"
                reps = rerun_delta.bump_repeats(state_dir, session_id, resolved_cwd, cmd_str)
                new_text = rerun_delta.same_failures_note(cur_sigs, pointer, repeats=reps)
                chars_saved += max(0, len(combined) - len(new_text))
                combined = new_text
                strategy = strategy + "+rerun-same"
            else:
                rerun_delta.reset_repeats(state_dir, session_id, resolved_cwd, cmd_str)
                combined = delta + "\n" + combined
                strategy = strategy + "+rerun-delta"
    # Rerun-delta state tracks every run of this command, compacted or not: a passing
    # run must reset the previous-failure baseline even when v2 passed it through whole.
    if state_dir is not None:
        rerun_delta.save_current(state_dir, session_id, resolved_cwd, cmd_str, cur_sigs)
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
            combined += ("\n[hookbrake: this exact retrieval already ran above and its output is in context; "
                         "scroll up instead of re-running it]")
        else:
            try:
                with seenp.open("a") as fh:
                    fh.write(cmd_str + "\n")
            except OSError:
                pass

    # SO-D (v3e/v3f): definition prefetch - append matched definitions' source
    # blocks to rg/grep definition-search results (append-only, capped; PREDICTION-SO1 S4).
    if getattr(cfg, "prefetch_definitions", False):
        combined += prefetch.prefetch_block(cmd_str, combined, resolved_cwd)

    # True when nothing on this path changed the child's bytes: the pass-through case, where the
    # guarded arm has to be indistinguishable from the bare one.
    untouched = combined.rstrip("\n") == combined_raw.rstrip("\n")
    if untouched:
        combined = combined_raw       # the child's own bytes, exactly: no re-added line ending

    store.attach_post_result(
        session_id=session_id,
        tool_name="Bash",
        output_hash=stable_output_hash(combined),
        is_error=(proc.returncode != 0),
        git_hash=compute_git_state_hash(resolved_cwd),
        outcome="success" if proc.returncode == 0 else "failure",
        call_id=loop.call_id,
        output_chars=len(combined),
    )
    if secrets_count > 0 or chars_saved > 0:
        store.record_metric(
            session_id=session_id,
            event_type="post_processed",
            chars_saved=chars_saved,
            secrets_redacted=secrets_count,
            reason=strategy,
        )

    if combined:
        # A trailing newline is output the bare arm did not produce. Add one only when this path
        # rewrote the text (a digest or a compaction needs its own line ending), never on a
        # pass-through: `untouched` means these are the child's own bytes, emitted exactly.
        if combined.endswith("\n") or untouched:
            sys.stdout.write(combined)
        else:
            sys.stdout.write(combined + "\n")

    # POSIX: a signal-killed child has a negative code; report it as a shell does (128 + signal number).
    if os.name == "posix" and proc.returncode < 0:
        return 128 - proc.returncode
    return proc.returncode
