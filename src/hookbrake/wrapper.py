"""Universal shell/command wrapper enforcing HookBrake guardrails for any agent or workflow."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from .adapters import HarnessType, HookEvent
from .circuit_breaker import check_loop_breaker
from .state import compute_git_state_hash
import re as _re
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

    loop = check_loop_breaker(event, store, cfg)
    if not loop.allowed:
        sys.stderr.write(loop.reason + "\n")
        return 2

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
    combined = "\n".join(parts)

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
                if _rc:
                    # v3e: when the operator raises the compaction threshold, the redirect digest
                    # follows it (small redirected logs are merely pointed to, not inlined).
                    _red_min = 0 if cfg.compact_threshold_chars <= 2500 else cfg.compact_threshold_chars
                    _how = "digesting" if len(_rc) > _red_min else "showing"
                    _marker = (f"[hookbrake: output was redirected to {_rt} ({len(_rc):,} chars); "
                               f"{_how} it here so it does not need to be re-read. The raw file stays on disk.]" + "\n")
                    # Recorded v3c firings all had empty captured output (cmd > log 2>&1);
                    # keep any real captured output ahead of the digest instead of dropping it.
                    combined = (combined + "\n" + _marker + _rc) if combined else (_marker + _rc)
                    if _how == "showing":
                        compact = False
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
        comp = compact_output(
            combined,
            threshold_chars=eff_threshold,
            min_input_chars=cfg.compact_min_input_chars,
            artifacts_dir=cfg.artifacts_dir,
            pointer_mode=cfg.recovery_pointer,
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
    combined += prefetch.prefetch_block(cmd_str, combined, resolved_cwd)

    store.attach_post_result(
        session_id=session_id,
        tool_name="Bash",
        output_hash=str(hash(combined)),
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
        sys.stdout.write(combined if combined.endswith("\n") else combined + "\n")

    # POSIX: a signal-killed child has a negative code; report it as a shell does (128 + signal number).
    if os.name == "posix" and proc.returncode < 0:
        return 128 - proc.returncode
    return proc.returncode
