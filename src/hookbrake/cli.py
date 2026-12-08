"""HookBrake CLI entrypoint."""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import stat
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .adapters import HarnessType, format_hook_decision, parse_hook_event
from .audit import audit_sessions
from .ceiling import CeilingReport, analyze_transcript
from .circuit_breaker import _hash_args, check_loop_breaker
from .compactor import compact_output, CompactionResult, command_compaction_class, digestable_log
from .config import ConfigError, HookBrakeConfig, load_config
from .firewall import check_pre_tool_firewall
from .installer import install_hooks
from .redactor import redact_secrets
from .state import StateStore, compute_git_state_hash
from .autowrap import rewrite_run_command
from .wrapper import run_wrapped_command

def _tool_input_command(tool_input):
    """Best-effort shell command string from a tool call's input (Bash/shell tools)."""
    if not isinstance(tool_input, dict):
        return None
    v = tool_input.get("command")
    if v is None:
        v = tool_input.get("cmd")
    if isinstance(v, list):
        return " ".join(str(x) for x in v)
    return v if isinstance(v, str) else None




def harden_stdio() -> None:
    """Never let an unencodable character crash output (Windows consoles default to cp1252).

    Keeps the stream's own encoding, so text that encodes is unchanged; anything that does
    not encode becomes '?' instead of raising and losing the wrapped command's output and exit code."""
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if reconf is not None:
            try:
                reconf(errors="replace")
            except (ValueError, OSError):
                pass


def _read_stdin_safe() -> str:
    """Read stdin safely even when binary bytes arrive under strict UTF-8 encoding."""
    buf = getattr(sys.stdin, "buffer", None)
    if buf is not None:
        return buf.read().decode("utf-8", errors="replace")
    return sys.stdin.read()


def _read_text_input(target: str) -> str:
    if target == "-":
        return _read_stdin_safe()
    path = Path(target)
    if not path.is_file():
        raise FileNotFoundError(f"File not found: '{target}'")
    return path.read_text(encoding="utf-8", errors="replace")


def _handle_hook(args: argparse.Namespace) -> int:
    raw = _read_stdin_safe()
    if not raw.strip():
        return 0
    try:
        event = parse_hook_event(raw, harness_hint=args.harness)
    except Exception:
        # Never break the host harness on malformed stdin
        return 0

    try:
        config = load_config(event.cwd)
    except ConfigError as exc:
        # Do not silently run without the user's policy: deny tool calls until the config is fixed.
        msg = f"[hookbrake:config-error] {exc}"
        sys.stderr.write(msg + "\n")
        if event.phase == "pre_tool":
            code, out = format_hook_decision(event, "deny", reason=msg)
            if out:
                print(out)
            return code
        # Post-tool: the user's config is unavailable, but redaction needs no config. Fall back to
        # built-in defaults so secrets are still scrubbed while the config is broken.
        config = HookBrakeConfig()
    if args.strict_tests:
        config.strict_tests = True
    # Firewall decisions must not depend on state storage: open the store lazily and
    # tolerate failures (unwritable home, locked or corrupt db) instead of failing open.
    try:
        store = StateStore(config.db_path)
    except Exception as exc:
        store = None
        sys.stderr.write(f"[hookbrake] Warning: state store unavailable ({exc}); loop breaker disabled.\n")

    if event.phase == "pre_tool":
        fw = check_pre_tool_firewall(event, config)
        if not fw.allowed:
            if store is not None:
                try:
                    store.record_metric(event.session_id, "firewall_blocked", reason=fw.rule_id)
                except Exception:
                    pass
            code, out = format_hook_decision(event, "deny", reason=fw.reason)
            if out:
                print(out)
            if code != 0 and fw.reason:
                sys.stderr.write(fw.reason + "\n")
            return code

        # Antigravity: the rewritten command runs `hookbrake wrap`, which does its own loop check with the result of the real run;
        # checking here too would count every call twice and Antigravity's PostToolUse carries no output to attach.
        loop = fw if (store is None or event.harness in (HarnessType.ANTIGRAVITY, HarnessType.CODEX)) else check_loop_breaker(event, store, config)
        if not loop.allowed:
            code, out = format_hook_decision(event, "deny", reason=loop.reason)
            if out:
                print(out)
            if code != 0 and loop.reason:
                sys.stderr.write(loop.reason + "\n")
            return code

        if event.harness == HarnessType.ANTIGRAVITY:
            rewritten = None
            if event.tool_name.strip().lower() == "run_command":
                rewritten = rewrite_run_command(
                    event.tool_input,
                    session_id="agy-" + event.session_id,
                    cmds_dir=config.artifacts_dir.parent / "cmds",
                )
            note = ""
            if event.tool_name.strip().lower() in ("edit_file", "write_file"):
                # Non-blocking notice when an edit reaches for test-client internals, edits a test helper,
                # adds a warnings filter, or monkeypatches - the same guard codex gets on apply_patch.
                # Never denies, never rewrites, never fails the call.
                try:
                    from .editguard import edit_guard_notice, tool_input_patch_text
                    note = edit_guard_notice(
                        tool_input_patch_text(event.tool_name, event.tool_input),
                        config.artifacts_dir.parent / "guard",
                        event.session_id,
                    )
                except Exception:
                    note = ""
                if note:
                    try:
                        from .editguard import log_fire
                        log_fire(event.session_id, note)
                    except Exception:
                        pass
            warn = "\n".join(p for p in (fw.reason if fw.action == "warn" else "", note) if p)
            code, out = format_hook_decision(event, "allow", warning=warn, rewritten_args=rewritten)
            if out:
                print(out)
            return code

        if event.harness == HarnessType.CODEX:
            rewritten = None
            if event.tool_name.strip().lower() == "apply_patch":
                # Non-blocking notice when a patch edits a test helper. Never denies, never rewrites, never fails the call.
                note = ""
                try:
                    from .editguard import edit_guard_notice
                    note = edit_guard_notice(event.tool_input.get("command"), config.artifacts_dir.parent / "guard", event.session_id)
                except Exception:
                    note = ""
                if note:
                    try:
                        from .editguard import log_fire
                        log_fire(event.session_id, note)
                    except Exception:
                        pass
                    code, out = format_hook_decision(event, "allow", warning=note)
                    if out:
                        print(out)
                return 0
            if os.environ.get("HOOKBRAKE_CODEX_MODE") == "guard":
                return 0
            if event.tool_name.strip().lower() == "bash" and isinstance(event.tool_input.get("command"), str):
                new = rewrite_run_command(
                    {"CommandLine": event.tool_input["command"]},
                    session_id="codex-" + event.session_id,
                    cmds_dir=config.artifacts_dir.parent / "cmds",
                )
                if new:
                    rewritten = {**event.tool_input, "command": new["CommandLine"]}
            warn = fw.reason if fw.action == "warn" else ""
            code, out = format_hook_decision(event, "allow", warning=warn, rewritten_args=rewritten)
            if out:
                print(out)
            return code

        if fw.action == "warn":
            code, out = format_hook_decision(event, "allow", warning=fw.reason)
            if out:
                print(out)
            return code
        return 0

    if event.harness == HarnessType.CODEX:
        return 0
    if event.harness == HarnessType.ANTIGRAVITY:
        print("{}")  # PostToolUse cannot change the result; the contract is an empty JSON object
        return 0

    # post_tool phase: redact secrets, then compact oversized noise
    text = event.tool_output
    if store is not None:
        try:
            # Post-run baseline: see StateStore.attach_post_result. Done even when the tool printed nothing.
            store.attach_post_result(
                session_id=event.session_id,
                tool_name=event.tool_name,
                output_hash=str(hash(text or "")),
                is_error=event.is_error,
                args_hash=_hash_args(event.tool_name, event.tool_input) if event.tool_input else None,
                git_hash=compute_git_state_hash(event.cwd),
                output_chars=len(text or ""),
            )
        except Exception:
            pass
    if not text:
        return 0

    secrets_count = 0
    secret_warning = ""
    if config.redact_secrets:
        red = redact_secrets(text, strict=config.strict_policy)
        text = red.text
        secrets_count = red.count
        if secrets_count > 0:
            secret_warning = f"[hookbrake] Redacted {secrets_count} secret(s) ({', '.join(red.types_found)}) before model ingestion."

    _cmd = _tool_input_command(event.tool_input)
    _cls = command_compaction_class(_cmd) if (config.command_aware_compaction and _cmd) else "v1"
    if _cls == "never" and len(text) <= config.command_aware_hard_cap_chars and not digestable_log(text):
        comp = CompactionResult(text=text, was_compacted=False, original_chars=len(text), final_chars=len(text), strategy="passthrough")
    else:
        comp = compact_output(
            text,
            threshold_chars=config.compact_threshold_chars,
            min_input_chars=config.compact_min_input_chars,
            artifacts_dir=config.artifacts_dir,
        )
        if _cls == "unknown" and not digestable_log(text) and (
            comp.original_chars <= 2 * config.compact_threshold_chars
            or comp.final_chars > int(0.6 * comp.original_chars)
        ):
            comp = CompactionResult(text=text, was_compacted=False, original_chars=len(text), final_chars=len(text), strategy="passthrough")
    if store is not None:
        try:
            store.attach_post_result(
                session_id=event.session_id,
                tool_name=event.tool_name,
                output_hash=str(hash(text)),
                is_error=event.is_error,
                args_hash=_hash_args(event.tool_name, event.tool_input) if event.tool_input else None,
                output_chars=len(text),
            )
        except Exception:
            pass

    if secrets_count > 0 or comp.was_compacted:
        if store is not None:
            try:
                store.record_metric(
                    session_id=event.session_id,
                    event_type="post_processed",
                    chars_saved=comp.chars_saved,
                    secrets_redacted=secrets_count,
                    reason=comp.strategy,
                )
            except Exception:
                pass
        modified = comp.text if (comp.was_compacted or secrets_count > 0) else None
        compact_note = ""
        if comp.was_compacted and comp.artifact_path is not None:
            compact_note = (
                f"[hookbrake] Compacted output {comp.original_chars:,} -> {comp.final_chars:,} chars "
                f"({comp.strategy}). Raw log saved at {comp.artifact_path}"
            )
        combined_note = "\n".join(p for p in (secret_warning, compact_note) if p)
        code, out = format_hook_decision(event, "allow", modified_output=modified, warning=combined_note)
        if out:
            print(out)
        return code

    return 0


def _handle_audit(args: argparse.Namespace) -> int:
    target = Path(args.path) if args.path else None
    if target is not None and not target.exists():
        sys.stderr.write(f"Error: Path not found: '{args.path}'\n")
        return 1

    cfg = load_config()
    report = audit_sessions(agent=args.agent, target_path=target, config=cfg)

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
        return 0

    print("\n=== HookBrake Session Waste Audit ===")
    print(f"  Sessions scanned:       {report.sessions_scanned}")
    print(f"  Tool calls scanned:     {report.tool_calls_scanned}")
    print(f"  Oversized outputs:      {report.oversized_outputs}")
    print(f"  Compaction savings:     {report.compacted_chars_saved:,} chars (~{report.estimated_tokens_saved:,} tokens)")
    print(f"  Secrets exposed:        {report.secrets_exposed}")
    if report.unreadable_usage_turns:
        print(
            f"  Turns with missing or unreadable cache token counts: {report.unreadable_usage_turns} "
            "(cache-drop check not evaluated for these turns, and for the turn after one whose cache-read count is missing or unreadable)"
        )
    if report.secret_types:
        print(f"    Breakdown:            {dict(report.secret_types)}")
    by_kind = {k: [x for x in report.stalled_loops if x.kind == k] for k in ("confirmed_failure", "unknown_result", "successful_repeat")}
    print(f"  Stalled loops detected: {len(by_kind['confirmed_failure'])}")
    for item in by_kind["confirmed_failure"][:5]:
        print(f"    - {item.tool_name} repeated {item.repeats}x in {Path(item.session_file).name} ({item.failed} failed, {item.unknown} result unknown)")
    print(f"  Repeats with unknown result (not counted as stalled): {len(by_kind['unknown_result'])}")
    for item in by_kind["unknown_result"][:5]:
        print(f"    - {item.tool_name} repeated {item.repeats}x in {Path(item.session_file).name}")
    print(f"  Long runs of identical successful calls: {len(by_kind['successful_repeat'])}")
    for item in by_kind["successful_repeat"][:5]:
        print(f"    - {item.tool_name} repeated {item.repeats}x in {Path(item.session_file).name}")
    print(f"  Cache-break events:     {len(report.cache_breaks)}")
    for br in report.cache_breaks[:5]:
        print(f"    - Turn {br.turn_index} ({Path(br.session_file).name}): {br.detail}")
        for dline in br.diff_lines[:6]:
            print(f"        {dline}")
    print()
    return 0


def _print_ceiling(report: CeilingReport) -> None:
    print(f"\n=== HookBrake Compression Ceiling: {Path(report.path).name} ===")
    print(f"  Format:                {report.source_format}")
    print(f"  Model calls:           {report.calls}")
    if report.calls_with_partial_usage:
        print(f"  Calls with missing usage fields: {report.calls_with_partial_usage} (their missing counts are excluded, so totals undercount)")
    print(f"  Uncached input:        {report.uncached_input_tokens:,} tokens")
    print(f"  Cache read:            {report.cache_read_tokens:,} tokens")
    print(f"  Output:                {report.output_tokens:,} tokens" + (f" (+ {report.thinking_tokens:,} thinking)" if report.thinking_tokens else ""))
    print(f"  Total:                 {report.total_tokens:,} tokens")
    print(f"  Tool outputs:          {report.tool_outputs} outputs, {report.tool_output_chars:,} chars (~{report.tool_output_chars // 4:,} tokens, est at 4 chars/token)")
    print(f"  Oversized (>=4k chars): {report.oversized_outputs}")
    if report.first_call_input_tokens is not None and report.fixed_block_reread_est:
        share = f" (~{100.0 * report.fixed_block_reread_est / report.cache_read_tokens:.0f}% of cache reads)" if report.cache_read_tokens else ""
        print(f"  Fixed per-call block:  {report.first_call_input_tokens:,} tokens, re-read {report.calls - 1}x = ~{report.fixed_block_reread_est:,} cache tokens{share}")
    if report.tools_advertised is not None:
        used = ", ".join(f"{name} {n}x" for name, n in sorted(report.tools_used.items(), key=lambda kv: -kv[1])) or "none"
        print(f"  Tools advertised/used: {report.tools_advertised} / {len(report.tools_used)} ({used})")
    if report.spike_calls:
        print(f"  Large uncached spikes: calls {', '.join(str(c) for c in report.spike_calls)} (~{report.spike_excess_token_est:,} excess tokens, est; new-content bursts or cache re-bills)")
    print(f"  Zero ceiling (delete ALL tool output): ~{report.zero_ceiling_token_est:,} tokens ({report.zero_ceiling_pct}%) - theoretical max, would break the task")
    print(f"  Measured ceiling (HookBrake compactor replayed): ~{report.measured_ceiling_token_est:,} tokens ({report.measured_ceiling_pct}%)")
    print("  Dominant costs, largest first:")
    for label in report.dominant_costs:
        print(f"    - {label}")
    print(f"  Verdict: {report.verdict}")
    print()


def _handle_ceiling(args: argparse.Namespace) -> int:
    target = Path(args.path)
    if not target.exists():
        sys.stderr.write(f"Error: Path not found: '{args.path}'\n")
        return 1
    files = sorted(target.rglob("*.jsonl")) if target.is_dir() else [target]
    if not files:
        sys.stderr.write(f"Error: No .jsonl transcripts found under '{args.path}'\n")
        return 1
    reports: List[CeilingReport] = []
    rc = 0
    for f in files:
        try:
            reports.append(analyze_transcript(f))
        except ValueError as exc:
            sys.stderr.write(f"Skipping {f}: {exc}\n")
            rc = 1
    if args.json:
        print(json.dumps([r.to_dict() for r in reports], indent=2))
        return rc
    for r in reports:
        _print_ceiling(r)
    return rc


def _handle_compact(args: argparse.Namespace) -> int:
    raw = _read_text_input(args.target)
    cfg = load_config()
    artifacts = cfg.artifacts_dir if args.save_artifacts else None
    if artifacts is not None and cfg.redact_secrets:
        # Never persist raw secrets to the shared artifacts dir.
        raw = redact_secrets(raw, strict=cfg.strict_policy).text
    res = compact_output(raw, threshold_chars=args.threshold if args.threshold is not None else cfg.compact_threshold_chars, artifacts_dir=artifacts, pointer_mode=cfg.recovery_pointer)
    if args.json:
        out = {
            "was_compacted": res.was_compacted,
            "strategy": res.strategy,
            "original_chars": res.original_chars,
            "final_chars": res.final_chars,
            "chars_saved": res.chars_saved,
            "artifact_path": str(res.artifact_path) if res.artifact_path else None,
            "text": res.text,
        }
        print(json.dumps(out, indent=2))
        return 0
    print(res.text)
    return 0


_ARTIFACT_ID_RE = re.compile(r"[0-9a-f]{12}")
_ARTIFACT_ERROR = ("hookbrake: artifact not found or unreadable (id is the 12 lowercase hex "
                   "characters from a 'recover:' marker; the current HOOKBRAKE_HOME must be the "
                   "one that wrote the artifact)")
# Output bounds for the retrieval modes. The bounded default must not re-inject the volume
# compaction removed, and --lines must not become another way to pull the whole log.
_ARTIFACT_PREVIEW_BYTES = 2000          # head and tail each, in the bounded default
_ARTIFACT_SMALL_FILE = 4000             # at or below this the whole artifact is the preview
_ARTIFACT_LINES_MAX = 400               # most lines --lines will print
_ARTIFACT_LINES_MAX_BYTES = 20000       # most bytes --lines will print
_ARTIFACT_CHUNK = 1 << 16


def _handle_artifact(args: argparse.Namespace) -> int:
    """Print a saved raw-log artifact by its recovery id.

    Binary-safe and bounded: bytes are streamed to stdout, never decoded; the default mode and
    --lines read only what they print (seek/stream, no whole-file load). Deliberately strict: any
    failure (malformed id, missing, symlink, FIFO/other non-regular file, foreign ownership, read
    error) produces the same generic message and exit code, so the error path leaks nothing about
    the local filesystem. Paths are never printed.
    """

    def _deny() -> int:
        sys.stderr.write(_ARTIFACT_ERROR + "\n")
        return 2

    # usage errors are local and leak nothing; validate before touching the filesystem
    lines_range = None
    if args.lines is not None and not args.full:
        m = re.fullmatch(r"(\d+):(\d+)", args.lines)
        if not m or int(m.group(1)) < 1 or int(m.group(2)) < int(m.group(1)):
            sys.stderr.write("hookbrake: --lines expects A:B with 1 <= A <= B\n")
            return 2
        lines_range = (int(m.group(1)), int(m.group(2)))
    if not _ARTIFACT_ID_RE.fullmatch(args.id or ""):
        return _deny()
    cfg = load_config()
    target = cfg.artifacts_dir / (args.id + ".log")
    # O_NONBLOCK: a FIFO planted at the target must fail the regular-file check, not hang the
    # open. O_NOCTTY: never acquire a controlling terminal from a planted device node.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0)
    if os.name == "posix":
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(target, flags)
    except OSError:
        return _deny()
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return _deny()
        if os.name == "posix" and st.st_uid != os.geteuid():
            return _deny()
        size = st.st_size
        out = sys.stdout.buffer

        def _copy(offset: int, count: int) -> None:
            while count > 0:
                chunk = os.pread(fd, min(_ARTIFACT_CHUNK, count), offset) if hasattr(os, "pread") else None
                if chunk is None:
                    os.lseek(fd, offset, os.SEEK_SET)
                    chunk = os.read(fd, min(_ARTIFACT_CHUNK, count))
                if not chunk:
                    break
                out.write(chunk)
                offset += len(chunk)
                count -= len(chunk)

        try:
            if args.full:
                _copy(0, size)
                out.flush()
                return 0
            if lines_range is not None:
                a, b = lines_range
                last = min(b, a + _ARTIFACT_LINES_MAX - 1)
                lineno = 0          # lines fully completed so far
                emitted = 0         # bytes written
                capped = False
                done = False
                # Streaming slice: output is the exact byte range from the start of line a
                # through the LF ending line `last` (or the capped prefix of it). Memory stays
                # bounded at one chunk: skipped lines are discarded as bytes arrive, and a
                # selected line longer than the remaining byte budget is cut mid-line
                # (partial line + notice) instead of buffered.
                os.lseek(fd, 0, os.SEEK_SET)
                while not done:
                    chunk = os.read(fd, _ARTIFACT_CHUNK)
                    if not chunk:
                        break  # EOF; any unterminated final line was already streamed
                    pos = 0
                    while pos < len(chunk):
                        cur = lineno + 1
                        if cur > last:
                            done = True
                            break
                        nl = chunk.find(b"\n", pos)
                        seg_end = nl + 1 if nl != -1 else len(chunk)
                        if cur >= a:
                            room = _ARTIFACT_LINES_MAX_BYTES - emitted
                            seg = chunk[pos:seg_end]
                            if len(seg) > room:
                                seg = seg[:room]
                                capped = True
                            out.write(seg)
                            emitted += len(seg)
                            if capped:
                                done = True
                                break
                        if nl != -1:
                            lineno += 1
                            if lineno >= last:
                                done = True
                                break
                        pos = seg_end
                if capped or b > last:
                    out.write(f"[hookbrake: --lines output capped at {_ARTIFACT_LINES_MAX} lines / "
                              f"{_ARTIFACT_LINES_MAX_BYTES} bytes; narrow the range or use --full]\n".encode())
                out.flush()
                return 0
            if size <= _ARTIFACT_SMALL_FILE:
                _copy(0, size)
            else:
                _copy(0, _ARTIFACT_PREVIEW_BYTES)
                out.write(f"\n[hookbrake: {size - 2 * _ARTIFACT_PREVIEW_BYTES} bytes omitted; "
                          f"rerun with --full or --lines A:B]\n".encode())
                _copy(size - _ARTIFACT_PREVIEW_BYTES, _ARTIFACT_PREVIEW_BYTES)
            out.flush()
            return 0
        except BrokenPipeError:
            # consumer closed the pipe early (| head, | grep -m1): quiet exit, no message.
            # Detach stdout so the interpreter's shutdown flush cannot raise again.
            try:
                devnull = os.open(os.devnull, os.O_WRONLY)
                os.dup2(devnull, sys.stdout.fileno())
                os.close(devnull)
            except OSError:
                pass
            return 0
    except OSError:
        # read/lseek/pread errors after a successful open (EIO, races): fail closed, same
        # generic message; never an oracle, never a traceback.
        return _deny()
    finally:
        os.close(fd)


def _handle_redact(args: argparse.Namespace) -> int:
    raw = _read_text_input(args.target)
    cfg = load_config()
    res = redact_secrets(raw, strict=args.strict or cfg.strict_policy)
    if args.json:
        print(json.dumps({"count": res.count, "types_found": res.types_found, "text": res.text}, indent=2))
        return 0
    print(res.text)
    if res.count > 0:
        sys.stderr.write(f"[hookbrake] Redacted {res.count} secret(s): {', '.join(res.types_found)}\n")
    return 0


def _handle_install(args: argparse.Namespace) -> int:
    if not (args.claude or args.gemini or args.cursor or args.antigravity or args.codex):
        args.claude = True
    res = install_hooks(
        claude=args.claude,
        gemini=args.gemini,
        cursor=args.cursor,
        antigravity=args.antigravity,
        codex=args.codex,
        uninstall=args.uninstall,
    )
    if args.json:
        print(json.dumps(res, indent=2))
        return 0
    for harness, status in res.items():
        print(f"  {harness:<10} -> {status}")
    return 0


def _default_wrap_session() -> str:
    """Per-project (and per-CI-run) default so unrelated wrap calls do not share loop history."""
    import hashlib
    import os

    parts = [os.getcwd()]
    for var in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "CI_PIPELINE_ID", "BUILD_ID", "BUILDKITE_BUILD_ID"):
        if os.environ.get(var):
            parts.append(f"{var}={os.environ[var]}")
    return "wrap-" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:12]


def _handle_mcp(args: argparse.Namespace) -> int:
    from .mcp_server import serve

    return serve()


def _expand_cmd_file(path: str, windows: Optional[bool] = None) -> List[str]:
    """Build the argv for `wrap --cmd-file`: run the file's bytes as a `-c` string with
    POSIX bash (the shell agent CLI tools use on Unix; Windows/PowerShell is out of scope
    for this adapter). Uses the literal name "bash" (resolved via PATH at exec time) so
    $0 and semantics match a direct `bash -c`; never `bash file` (which changes $0/stdin
    semantics) and never a dash/sh fallback. The script text stays a single argv element,
    so pipes/redirects/quotes/newlines reach the shell byte-identical. Raises OSError
    for an unreadable file (the wrap handler converts it to a generic
    'wrap: cannot read --cmd-file' ValueError with no path echo), UnicodeDecodeError
    (a ValueError) for non-UTF-8 input, and ValueError for a missing bash; the main
    dispatch turns these into an 'Error:' exit 1, never a traceback."""
    import shutil

    p = Path(path)
    data = p.read_bytes()
    # Strict decode: the command handed in must be valid UTF-8 text. Surrogateescape would
    # smuggle raw bytes into argv, which downstream JSON/hashing layers cannot encode and
    # which no model-generated shell command legitimately contains; fail loudly instead.
    script = data.decode("utf-8", errors="strict")
    # PowerShell 5.1 writes a UTF-8 BOM with `-Encoding utf8`; bash would read it as part of the first word.
    if script.startswith("\ufeff"):
        script = script[1:]
    if (os.name == "nt") if windows is None else windows:
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if not ps:
            raise ValueError("powershell not found on PATH; --cmd-file on Windows requires PowerShell")
        return [ps, "-NoProfile", "-NonInteractive", "-Command", script]
    if not shutil.which("bash"):
        raise ValueError("bash not found on PATH; --cmd-file requires POSIX bash (no sh fallback)")
    return ["bash", "-c", script]


def _handle_wrap(args: argparse.Namespace) -> int:
    if getattr(args, "cmd_file", None):
        trailing = [c for c in (args.cmd or []) if c != "--"]
        if trailing:
            raise ValueError("wrap: --cmd-file cannot be combined with a trailing command")
        try:
            cmd = _expand_cmd_file(args.cmd_file)
        except OSError:
            # generic message, no path echo; UnicodeDecodeError and a missing bash
            # are ValueError and reach the main dispatch's existing catch
            raise ValueError("wrap: cannot read --cmd-file")
    else:
        cmd = list(args.cmd or [])
        if cmd and cmd[0] == "--":
            cmd = cmd[1:]
    _cmdlog = os.environ.get("HOOKBRAKE_CMD_LOG")
    if _cmdlog:  # test-only: record the exact command text the agent asked to run (for call-by-call analysis)
        try:
            import json as _json, time as _time
            with open(_cmdlog, "a", encoding="utf-8") as _fh:
                _fh.write(_json.dumps({"t": _time.strftime("%Y-%m-%dT%H:%M:%S"), "cmd": cmd[-1] if cmd else ""}) + "\n")
        except Exception:
            pass
    return run_wrapped_command(
        cmd=cmd,
        session_id=args.session or _default_wrap_session(),
        compact=not args.no_compact,
        redact=not args.no_redact,
        threshold=args.threshold,
    )


def _handle_stats(args: argparse.Namespace) -> int:
    cfg = load_config()
    if not cfg.db_path.exists():
        stats = {
            "total_calls_observed": 0,
            "total_events_triggered": 0,
            "chars_saved": 0,
            "estimated_tokens_saved": 0,
            "secrets_redacted": 0,
            "loops_blocked": 0,
            "firewall_blocks": 0,
            "loop_avoided_output_chars_est": 0,
            "loop_avoided_output_tokens_est": 0,
        }
    else:
        try:
            stats = StateStore(cfg.db_path).get_lifetime_stats()
        except sqlite3.Error as exc:
            sys.stderr.write(f"[hookbrake] Error: cannot read state store at '{cfg.db_path}': {exc}\n")
            return 1
    if args.json:
        print(json.dumps(stats, indent=2))
        return 0
    print("\n=== HookBrake Lifetime Telemetry ===")
    for k, v in stats.items():
        print(f"  {k:<25}: {v:,}")
    print()
    print("  Notes:")
    print("  - estimated_tokens_saved is an UPPER BOUND from compaction: it counts the full raw output,")
    print("    but agent hosts truncate large outputs themselves, so the true saving is smaller.")
    print("    A defensible per-workload ceiling comes from `hookbrake ceiling` on a real transcript.")
    print("  - loop_avoided_output_*_est assumes each blocked repeat would have produced a same-sized")
    print("    output as the last recorded one (first read only; it also would have been re-read from")
    print("    cache on later calls, so the real session saving is larger). 0 means size unknown.")
    print()
    return 0


def _handle_doctor(args: argparse.Namespace) -> int:
    from .doctor import format_report, run_doctor

    rows = run_doctor(Path.home(), load_config())
    print(json.dumps(rows, indent=2) if args.json else format_report(rows))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hookbrake",
        description="Runtime circuit-breaker, secret vault, and output compactor for AI coding agents.",
    )
    parser.add_argument("-v", "--version", action="version", version=f"hookbrake {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_hook = sub.add_parser("hook", help="Process PreToolUse / PostToolUse JSON hook event from stdin.")
    p_hook.add_argument("--harness", default="auto", choices=["auto", "claude", "gemini", "cursor", "antigravity", "codex", "generic"])
    p_hook.add_argument("--strict-tests", action="store_true", help="Hard-block suspected test-skip/assertion tampering.")

    p_audit = sub.add_parser("audit", help="Scan historical Claude/Codex/Gemini JSONL logs for waste, loops, secrets, and cache breaks.")
    p_audit.add_argument("path", nargs="?", help="Optional session file or directory.")
    p_audit.add_argument("--agent", default="all", choices=["all", "claude", "codex", "gemini"])
    p_audit.add_argument("--json", action="store_true")

    p_ceiling = sub.add_parser("ceiling", help="Replay an Antigravity/Claude session transcript and compute the maximum savings output compression could have achieved.")
    p_ceiling.add_argument("path", help="Transcript .jsonl file or a directory of them.")
    p_ceiling.add_argument("--json", action="store_true")

    p_compact = sub.add_parser("compact", help="Compact a noisy test log or diff file.")
    p_compact.add_argument("target", help="File path or '-' for stdin.")
    p_compact.add_argument("--threshold", type=int, default=None, help="Compaction character threshold (default: compact_threshold_chars from config).")
    p_compact.add_argument("--save-artifacts", action="store_true")
    p_compact.add_argument("--json", action="store_true")

    p_art = sub.add_parser("artifact", help="Print a saved raw-log artifact by its recovery id (bounded by default; no paths shown).")
    p_art.add_argument("id", help="The 12 lowercase hex characters from a 'recover:' marker.")
    p_art.add_argument("--full", action="store_true", help="Print the whole artifact byte-exactly.")
    p_art.add_argument("--lines", metavar="A:B", default=None, help="Print only lines A through B (1-based, inclusive).")

    p_redact = sub.add_parser("redact", help="Scan and scrub secrets from a log file or stdin.")
    p_redact.add_argument("target", help="File path or '-' for stdin.")
    p_redact.add_argument("--json", action="store_true")
    p_redact.add_argument("--strict", action="store_true",
                          help="Also redact generic NAME=value secrets (same as strict_policy = true).")

    p_inst = sub.add_parser("install", help="Install HookBrake hooks into Claude Code, Gemini CLI, or Cursor.")
    p_inst.add_argument("--claude", action="store_true")
    p_inst.add_argument("--gemini", action="store_true")
    p_inst.add_argument("--cursor", action="store_true")
    p_inst.add_argument("--antigravity", action="store_true", help="Install the Antigravity CLI hook in this project (.agents/hooks.json).")
    p_inst.add_argument("--codex", action="store_true", help="Install the Codex CLI hook in this project (.codex/hooks.json).")
    p_inst.add_argument("--uninstall", action="store_true")
    p_inst.add_argument("--json", action="store_true")

    p_doc = sub.add_parser("doctor", help="Read-only setup report. Reports unknown for anything it cannot verify.")
    p_doc.add_argument("--json", action="store_true")

    sub.add_parser("mcp", help="Run the advisory MCP server over stdio (check a command, redact text). Not enforcement.")

    p_stats = sub.add_parser("stats", help="Display cumulative tokens saved, secrets redacted, and loops blocked.")
    p_stats.add_argument("--json", action="store_true")

    p_wrap = sub.add_parser("wrap", help="Run any command with HookBrake firewall, loop breaker, redactor, and compactor.")
    p_wrap.add_argument("--session", default=None, help="Session ID for stateful loop tracking (default: derived from the working directory and CI run id, if any).")
    p_wrap.add_argument("--threshold", type=int, default=None, help="Compaction character threshold override.")
    p_wrap.add_argument("--no-compact", action="store_true", help="Disable output compaction.")
    p_wrap.add_argument("--no-redact", action="store_true", help="Disable secret redaction.")
    p_wrap.add_argument("--cmd-file", default=None, help="Read the exact command bytes from this file and run them as a shell -c string (for agent-CLI hook handoff; mutually exclusive with a trailing command).")
    p_wrap.add_argument("cmd", nargs=argparse.REMAINDER, help="Command to execute (use '--' before command flags).")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    harden_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    handlers = {
        "hook": _handle_hook,
        "audit": _handle_audit,
        "ceiling": _handle_ceiling,
        "compact": _handle_compact,
        "redact": _handle_redact,
        "artifact": _handle_artifact,
        "install": _handle_install,
        "stats": _handle_stats,
        "wrap": _handle_wrap,
        "mcp": _handle_mcp,
        "doctor": _handle_doctor,
    }
    try:
        return handlers[args.command](args)
    except (FileNotFoundError, ValueError) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
