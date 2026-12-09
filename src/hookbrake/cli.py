"""HookBrake CLI entrypoint."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .adapters import format_hook_decision, parse_hook_event
from .circuit_breaker import _hash_args, check_loop_breaker
from .caps import check_caps
from .features import feature_disabled, run_feature
from .config import ConfigError, HookBrakeConfig, _default_home, load_config
from .firewall import check_pre_tool_firewall
from .state import StateStore, compute_git_state_hash
from .ledger import build_ledger, format_ledger
from .retrieval import HandleError, read as read_handle, search_dirs as retrieval_dirs


def audit_sessions(*a, **k):
    from .audit import audit_sessions as f

    return f(*a, **k)


def compact_output(*a, **k):
    from .compactor import compact_output as f

    return f(*a, **k)


def install_hooks(*a, **k):
    from .installer import install_hooks as f

    return f(*a, **k)


def redact_secrets(*a, **k):
    from .redactor import redact_secrets as f

    return f(*a, **k)


def run_wrapped_command(*a, **k):
    from .wrapper import run_wrapped_command as f

    return f(*a, **k)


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


_LAST_PHASE: dict = {}


def _log_action(raw: str, args: argparse.Namespace) -> None:
    """Append the pre-tool decision to the tamper-evident log when action_log is on. Errors are ignored."""
    from .features import feature_disabled

    if _LAST_PHASE.get("phase") != "pre_tool" or feature_disabled("log"):
        return
    ev = parse_hook_event(raw, harness_hint=args.harness)
    cfg = load_config(ev.cwd)
    if not cfg.action_log:
        return
    from . import actionlog

    cmd = ev.tool_input.get("command") or ev.tool_input.get("CommandLine") or ev.tool_input.get("file_path") or ev.tool_input.get("path") or ""
    actionlog.append(cfg.home_dir, ev.session_id, ev.tool_name, str(cmd), _LAST_PHASE.get("decision", "allow"), _LAST_PHASE.get("rule", ""), max_bytes=getattr(cfg, "action_log_max_bytes", 0), keep_archives=getattr(cfg, "action_log_keep_archives", 10))



def _handle_features(args: argparse.Namespace) -> int:
    from . import configui

    cfg = load_config()
    try:
        if args.features_cmd == "list":
            print(configui.features_table(cfg))
        elif args.features_cmd == "enable":
            print(configui.enable_feature(cfg, args.name, True))
        elif args.features_cmd == "disable":
            print(configui.enable_feature(cfg, args.name, False))
    except configui.ConfigUIError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1
    return 0


def _handle_config(args: argparse.Namespace) -> int:
    from . import configui

    cfg = load_config()
    try:
        if args.config_cmd == "list":
            print(configui.config_table_helped(cfg))
        elif args.config_cmd == "get":
            print(configui.describe_setting(cfg, args.key))
        elif args.config_cmd == "set":
            value = configui.parse_value(args.key, args.value)
            path = configui.set_value(cfg, args.key, value)
            print(f"{args.key} = {configui._toml_literal(value)}  (saved to {path})")
        elif args.config_cmd == "unset":
            path, removed = configui.unset_value(cfg, args.key)
            print(f"{args.key} removed from {path}; the built-in default applies." if removed else f"{args.key} was not set in {path}; nothing changed.")
    except configui.ConfigUIError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1
    return 0


def _handle_setup(args: argparse.Namespace) -> int:
    from . import configui

    cfg = load_config()
    try:
        return configui.run_setup(cfg, preset=args.preset)
    except configui.ConfigUIError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1
    except EOFError:
        sys.stderr.write("No input available; run `hookbrake setup --preset minimal|balanced|strict` instead.\n")
        return 1


def _handle_hook(args: argparse.Namespace) -> int:
    import time as _time

    started = _time.perf_counter()
    raw = _read_stdin_safe()
    _LAST_PHASE.clear()
    try:
        code = _handle_hook_inner(args, raw)
        return code
    finally:
        try:
            _log_action(raw, args)
        except Exception:
            pass
        try:
            from .features import feature_disabled
            from . import latency

            if raw.strip() and not feature_disabled("latency"):
                latency.record(_default_home(), _LAST_PHASE.get("phase", "unknown"), started)
        except Exception:
            pass


def _handle_hook_inner(args: argparse.Namespace, raw: str) -> int:
    if not raw.strip():
        return 0
    try:
        event = parse_hook_event(raw, harness_hint=args.harness)
        _LAST_PHASE["phase"] = event.phase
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
            _LAST_PHASE.update(decision="deny", rule=fw.rule_id)
            code, out = format_hook_decision(event, "deny", reason=fw.reason)
            if out:
                print(out)
            if code != 0 and fw.reason:
                sys.stderr.write(fw.reason + "\n")
            return code

        cap = run_feature("caps", lambda: check_caps(event, store, config), None, store, event.session_id)
        cap_warning = ""
        if cap is not None and cap.deny:
            if store is not None:
                try:
                    store.record_metric(event.session_id, "cap_blocked", reason=cap.reason)
                except Exception:
                    pass
            _LAST_PHASE.update(decision="deny", rule=cap.reason)
            code, out = format_hook_decision(event, "deny", reason=cap.reason)
            if out:
                print(out)
            if code != 0 and cap.reason:
                sys.stderr.write(cap.reason + "\n")
            return code
        if cap is not None and cap.warn:
            cap_warning = cap.warn

        from .budgets import check_budget

        bud = run_feature("budget", lambda: check_budget(event, store, config), None, store, event.session_id)
        budget_warning = ""
        if bud is not None and bud.deny:
            if store is not None:
                try:
                    store.record_metric(event.session_id, "budget_blocked", reason=bud.reason)
                except Exception:
                    pass
            _LAST_PHASE.update(decision="deny", rule="project-budget")
            code, out = format_hook_decision(event, "deny", reason=bud.reason)
            if out:
                print(out)
            if code != 0 and bud.reason:
                sys.stderr.write(bud.reason + "\n")
            return code
        if bud is not None and bud.warn:
            budget_warning = bud.warn

        from .ratelimit import repeat_warning

        rl = run_feature("ratelimit", lambda: repeat_warning(event, store, config), "", store, event.session_id)

        loop = check_loop_breaker(event, store, config) if store is not None else fw
        if not loop.allowed:
            reason = "\n".join(p for p in (rl, loop.reason) if p)
            _LAST_PHASE.update(decision="deny", rule=getattr(loop, "loop_type", "") or "loop")
            code, out = format_hook_decision(event, "deny", reason=reason)
            if out:
                print(out)
            if code != 0 and reason:
                sys.stderr.write(reason + "\n")
            return code

        from .stylenote import style_note_for

        style = run_feature("style", lambda: style_note_for(event, store, config), "", store, event.session_id)
        warning = "\n".join(p for p in (fw.reason if fw.action == "warn" else "", cap_warning, budget_warning, style, rl) if p)
        if warning:
            _LAST_PHASE.update(decision="warn", rule=fw.rule_id if fw.action == "warn" else "")
            code, out = format_hook_decision(event, "allow", warning=warning)
            if out:
                print(out)
            return code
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
            )
        except Exception:
            pass
    if not text:
        return 0

    def _scan_injection() -> str:
        if not config.injection_scan:
            return ""
        from .injectscan import scan_text, warning_for

        res = scan_text(event.tool_output)
        return warning_for(res, "tool output") if res.flagged else ""

    injection_warning = run_feature("injection", _scan_injection, "", store, event.session_id)

    def _scan_secrets() -> str:
        if not config.secret_scan:
            return ""
        from .secretscan import scan_text as _sscan, warning_for as _swarn

        r = _sscan(event.tool_output)
        return _swarn(r, "tool output") if r.flagged else ""

    secretscan_warning = run_feature("secret-scan", _scan_secrets, "", store, event.session_id)
    if secretscan_warning:
        injection_warning = (injection_warning + " " + secretscan_warning).strip()

    from .ratelimit import output_warning as _rl_output

    ratelimit_warning = run_feature("ratelimit", lambda: _rl_output(event, store, config), "", store, event.session_id)
    if ratelimit_warning:
        injection_warning = (injection_warning + " " + ratelimit_warning).strip()

    secrets_count = 0
    secret_warning = ""
    if config.redact_secrets:
        red = redact_secrets(text, strict=config.strict_policy)
        text = red.text
        secrets_count = red.count
        if secrets_count > 0:
            secret_warning = f"[hookbrake] Redacted {secrets_count} secret(s) ({', '.join(red.types_found)}) before model ingestion."

    comp = compact_output(
        text,
        threshold_chars=config.compact_threshold_chars,
        min_input_chars=config.compact_min_input_chars,
        artifacts_dir=config.artifacts_dir,
        token_gate=config.compact_token_gate,
        shapes=config.compact_shapes and not feature_disabled("shapes"),
    )
    if store is not None:
        try:
            store.attach_post_result(
                session_id=event.session_id,
                tool_name=event.tool_name,
                output_hash=str(hash(text)),
                is_error=event.is_error,
                args_hash=_hash_args(event.tool_name, event.tool_input) if event.tool_input else None,
            )
        except Exception:
            pass

    if injection_warning and not (secrets_count > 0 or comp.was_compacted):
        code, out = format_hook_decision(event, "allow", warning=injection_warning)
        if out:
            print(out)
        return code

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
            if comp.handle:
                compact_note += f". Retrieve full output: hookbrake retrieve {comp.handle}"
        combined_note = "\n".join(p for p in (secret_warning, compact_note, injection_warning) if p)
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


def _handle_compact(args: argparse.Namespace) -> int:
    raw = _read_text_input(args.target)
    cfg = load_config()
    artifacts = cfg.artifacts_dir if args.save_artifacts else None
    if artifacts is not None and cfg.redact_secrets:
        # Never persist raw secrets to the shared artifacts dir.
        raw = redact_secrets(raw).text
    res = compact_output(
        raw,
        threshold_chars=args.threshold if args.threshold is not None else cfg.compact_threshold_chars,
        artifacts_dir=artifacts,
        token_gate=cfg.compact_token_gate,
        shapes=cfg.compact_shapes and not feature_disabled("shapes"),
    )
    if args.json:
        out = {
            "was_compacted": res.was_compacted,
            "strategy": res.strategy,
            "original_chars": res.original_chars,
            "final_chars": res.final_chars,
            "chars_saved": res.chars_saved,
            "artifact_path": str(res.artifact_path) if res.artifact_path else None,
            "handle": res.handle,
            "original_tokens": res.original_tokens,
            "final_tokens": res.final_tokens,
            "text": res.text,
        }
        print(json.dumps(out, indent=2))
        return 0
    print(res.text)
    return 0


def _handle_redact(args: argparse.Namespace) -> int:
    raw = _read_text_input(args.target)
    res = redact_secrets(raw)
    if args.json:
        print(json.dumps({"count": res.count, "types_found": res.types_found, "text": res.text}, indent=2))
        return 0
    print(res.text)
    if res.count > 0:
        sys.stderr.write(f"[hookbrake] Redacted {res.count} secret(s): {', '.join(res.types_found)}\n")
    return 0


def _handle_install(args: argparse.Namespace) -> int:
    if not (args.claude or args.gemini or args.cursor):
        args.claude = True
    res = install_hooks(
        claude=args.claude,
        gemini=args.gemini,
        cursor=args.cursor,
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


def _handle_wrap(args: argparse.Namespace) -> int:
    cmd = list(args.cmd or [])
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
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
    return 0


def _handle_retrieve(args: argparse.Namespace) -> int:
    """Print the stored original for a retrieve handle, byte-exact."""
    cfg = load_config()
    dirs = retrieval_dirs(cfg.artifacts_dir)
    try:
        text = read_handle(args.handle, dirs)
    except HandleError as exc:
        sys.stderr.write(f"[hookbrake] Error: {exc}\n")
        return 2
    if text is None:
        sys.stderr.write(
            f"[hookbrake] No stored output for handle '{args.handle}'. Looked in {cfg.artifacts_dir}. "
            "A handle is printed on every compacted output as 'retrieve full output: hookbrake retrieve hb-...'. "
            "If the output was never compacted, or the store was cleared, the original is gone.\n"
        )
        return 1
    if args.out:
        target = Path(args.out)
        try:
            fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
        except OSError as exc:
            sys.stderr.write(f"[hookbrake] Error: cannot write '{target}': {exc}\n")
            return 1
        print(str(target))
        return 0
    if args.json:
        print(json.dumps({"handle": args.handle, "chars": len(text), "text": text}, indent=2))
        return 0
    sys.stdout.write(text)
    return 0


def _handle_ledger(args: argparse.Namespace) -> int:
    cfg = load_config()
    store = StateStore(cfg.db_path) if cfg.db_path.exists() else None
    report = build_ledger(store, days=args.days, price_per_mtok=args.price_per_mtok)
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    print(format_ledger(report))
    return 0


def _handle_doctor(args: argparse.Namespace) -> int:
    from .doctor import format_report, run_doctor

    rows = run_doctor(Path.home(), load_config())
    print(json.dumps(rows, indent=2) if args.json else format_report(rows))
    return 0


def _handle_reasoning(args: argparse.Namespace) -> int:
    from .features import feature_disabled
    from . import reasoning

    if feature_disabled("reasoning"):
        return 0
    paths = [Path(p) for p in args.paths] or [Path.home() / ".codex" / "sessions", Path.home() / ".claude" / "projects"]
    rep = reasoning.scan([p for p in paths if p.exists()])
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print(reasoning.format_report(rep))
    return 0


def _handle_report(args: argparse.Namespace) -> int:
    from .features import feature_disabled
    from . import project_report

    if feature_disabled("project-report"):
        return 0
    paths = [Path(p) for p in args.paths] or [Path.home() / ".codex" / "sessions", Path.home() / ".claude" / "projects"]
    rep = project_report.build([p for p in paths if p.exists()], full_path=args.full_path, price_in=args.price_in,
                               price_cached=args.price_cached, price_out=args.price_out)
    print(json.dumps(rep, indent=2) if args.json else project_report.format_report(rep))
    return 0


def _handle_log(args: argparse.Namespace) -> int:
    from . import actionlog

    home = load_config().home_dir
    if args.log_cmd == "rotate":
        res = actionlog.rotate(home, keep_archives=getattr(load_config(), "action_log_keep_archives", 10))
        print(json.dumps(res, indent=2) if args.json else (f"rotated to {res['archived']} (pruned {res['pruned']} old archives)" if res["rotated"] else f"not rotated: {res['reason']}"))
        return 0 if res["rotated"] or res["reason"] == "no log yet" else 1
    if args.log_cmd == "verify":
        res = actionlog.verify(home, expect_head=args.expect_head or "")
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(("OK: " if res["ok"] else "PROBLEM: ") + (f"{res['records']} records, chain intact." if res["ok"] else res["problem"]))
            print(f"head hash: {res['head']}  (save this somewhere else to detect lines cut off the end)")
        return 0 if res["ok"] else 1
    rows = actionlog.export_rows(home)
    print(actionlog.to_csv(rows) if args.csv else json.dumps(rows, indent=2))
    return 0


def _handle_style_note(args: argparse.Namespace) -> int:
    """SessionStart hook for Codex/Claude: print the concise-output note as model-visible context. Never fails the session."""
    try:
        from .features import feature_disabled
        from .stylenote import NOTE

        if feature_disabled("style"):
            return 0
        _read_stdin_safe()  # drain the hook payload
        cfg = load_config()
        if not cfg.concise_output_note:
            return 0
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": NOTE}}))
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"[hookbrake] feature 'style' skipped after an internal error ({exc.__class__.__name__}: {exc}).\n")
    return 0


def _handle_mcp_vet(args: argparse.Namespace) -> int:
    from .features import feature_disabled
    from . import mcpcost
    from .injectscan import scan_text

    if feature_disabled("mcp-vet"):
        sys.stderr.write("mcp-vet is switched off (HOOKBRAKE_DISABLE).\n")
        return 0
    servers: dict = {}
    notes: List[str] = []
    for path in args.tools_json or []:
        servers.update(mcpcost.load_tools_json(path))
    if args.config and args.probe:
        got, notes = mcpcost.probe_servers(mcpcost.load_server_config(args.config), timeout=args.timeout)
        servers.update(got)
    if not servers:
        sys.stderr.write("Nothing to check. Give --tools-json FILE or --config FILE --probe.\n")
        return 1
    flagged = []
    for sname, tools in servers.items():
        for t in tools:
            blob = json.dumps(mcpcost._tool_payload(t), ensure_ascii=False)
            res = scan_text(blob)
            if res.flagged:
                flagged.append({"server": sname, "tool": t.get("name", ""), "findings": res.findings})
    out = {"servers": len(servers), "tools": sum(len(v) for v in servers.values()), "flagged": flagged, "notes": notes,
           "limit": "pattern heuristics only; a clean result proves nothing"}
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        print(f"Checked {out['tools']} tools on {out['servers']} server(s): {len(flagged)} flagged.")
        for f in flagged:
            print(f"  {f['server']}/{f['tool']}: " + ", ".join(f"{k} x{v}" for k, v in f["findings"].items()))
        print("  (pattern heuristics only; a clean result proves nothing)")
        for n in notes:
            print(f"  note: {n}")
    return 0


def _handle_latency(args: argparse.Namespace) -> int:
    from . import latency

    rep = latency.summarize(_default_home())
    if args.json:
        print(json.dumps(rep, indent=2))
        return 0
    if not rep:
        print("No hook calls logged yet.")
        return 0
    print("\n=== HookBrake hook latency (inside the process; excludes Python start-up and imports) ===")
    for ph, r in sorted(rep.items()):
        print(f"  {ph:<10} calls {r['calls']:>6}  p50 {r['p50_ms']:>7} ms  p95 {r['p95_ms']:>7} ms  max {r['max_ms']:>7} ms  total {r['total_ms']/1000:.1f} s")
    print()
    return 0


def _handle_mcp_cost(args: argparse.Namespace) -> int:
    from .features import feature_disabled
    from . import mcpcost

    if feature_disabled("mcp-cost"):
        sys.stderr.write("mcp-cost is switched off (HOOKBRAKE_DISABLE).\n")
        return 0
    servers: dict = {}
    notes: List[str] = []
    for path in args.tools_json or []:
        servers.update(mcpcost.load_tools_json(path))
    cfg_path = args.config
    if cfg_path is None and not args.tools_json and Path(".mcp.json").is_file():
        cfg_path = ".mcp.json"
    if cfg_path:
        cfg = mcpcost.load_server_config(cfg_path)
        if args.probe:
            got, notes = mcpcost.probe_servers(cfg, timeout=args.timeout)
            servers.update(got)
        else:
            notes.append(
                f"{len(cfg)} server(s) in {cfg_path} found but not measured. --probe starts each stdio server "
                "from that file to read its tool list (it runs the commands in the file); or pass --tools-json."
            )
    if not servers:
        for n in notes:
            sys.stderr.write(n + "\n")
        sys.stderr.write("Nothing to measure. Give --tools-json FILE or --config FILE --probe.\n")
        return 1
    rep = mcpcost.measure_servers(servers)
    rep["notes"] = notes
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print(mcpcost.format_report(rep, top=args.top))
        for n in notes:
            print(f"  note: {n}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hookbrake",
        description="Runtime circuit-breaker, secret vault, and output compactor for AI coding agents.",
    )
    parser.add_argument("-v", "--version", action="version", version=f"hookbrake {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_hook = sub.add_parser("hook", help="Process PreToolUse / PostToolUse JSON hook event from stdin.")
    p_hook.add_argument("--harness", default="auto", choices=["auto", "claude", "gemini", "cursor", "generic"])
    p_hook.add_argument("--strict-tests", action="store_true", help="Hard-block suspected test-skip/assertion tampering.")

    p_audit = sub.add_parser("audit", help="Scan historical Claude/Codex/Gemini JSONL logs for waste, loops, secrets, and cache breaks.")
    p_audit.add_argument("path", nargs="?", help="Optional session file or directory.")
    p_audit.add_argument("--agent", default="all", choices=["all", "claude", "codex", "gemini"])
    p_audit.add_argument("--json", action="store_true")

    p_compact = sub.add_parser("compact", help="Compact a noisy test log or diff file.")
    p_compact.add_argument("target", help="File path or '-' for stdin.")
    p_compact.add_argument("--threshold", type=int, default=None, help="Compaction character threshold (default: compact_threshold_chars from config).")
    p_compact.add_argument("--save-artifacts", action="store_true")
    p_compact.add_argument("--json", action="store_true")

    p_redact = sub.add_parser("redact", help="Scan and scrub secrets from a log file or stdin.")
    p_redact.add_argument("target", help="File path or '-' for stdin.")
    p_redact.add_argument("--json", action="store_true")

    p_inst = sub.add_parser("install", help="Install HookBrake hooks into Claude Code, Gemini CLI, or Cursor.")
    p_inst.add_argument("--claude", action="store_true")
    p_inst.add_argument("--gemini", action="store_true")
    p_inst.add_argument("--cursor", action="store_true")
    p_inst.add_argument("--uninstall", action="store_true")
    p_inst.add_argument("--json", action="store_true")

    p_doc = sub.add_parser("doctor", help="Read-only setup report. Reports unknown for anything it cannot verify.")
    p_doc.add_argument("--json", action="store_true")

    sub.add_parser("mcp", help="Run the advisory MCP server over stdio (check a command, redact text). Not enforcement.")

    p_stats = sub.add_parser("stats", help="Display cumulative tokens saved, secrets redacted, and loops blocked.")
    p_stats.add_argument("--json", action="store_true")

    p_ret = sub.add_parser("retrieve", help="Print the full original of a compacted output from its retrieve handle.")
    p_ret.add_argument("handle", help="Handle printed by a compacted output (hb-...).")
    p_ret.add_argument("--out", default=None, help="Write the original to this file (mode 0600) instead of stdout.")
    p_ret.add_argument("--json", action="store_true")

    p_led = sub.add_parser("ledger", help="What HookBrake trimmed per day and per session, from local counters only.")
    p_led.add_argument("--days", type=int, default=7, help="Window in days (default 7).")
    p_led.add_argument("--price-per-mtok", type=float, default=None, help="Your own list price per million input tokens, for an estimated saving figure. Omit for tokens only.")
    p_led.add_argument("--json", action="store_true")

    p_wrap = sub.add_parser("wrap", help="Run any command with HookBrake firewall, loop breaker, redactor, and compactor.")
    p_wrap.add_argument("--session", default=None, help="Session ID for stateful loop tracking (default: derived from the working directory and CI run id, if any).")
    p_wrap.add_argument("--threshold", type=int, default=None, help="Compaction character threshold override.")
    p_wrap.add_argument("--no-compact", action="store_true", help="Disable output compaction.")
    p_wrap.add_argument("--no-redact", action="store_true", help="Disable secret redaction.")
    p_wrap.add_argument("cmd", nargs=argparse.REMAINDER, help="Command to execute (use '--' before command flags).")

    p_rs = sub.add_parser("reasoning", help="Report hidden-reasoning tokens per session from Codex/Claude logs (measure only).")
    p_rs.add_argument("paths", nargs="*", help="Session files or folders (default: ~/.codex/sessions and ~/.claude/projects).")
    p_rs.add_argument("--json", action="store_true")

    p_rp = sub.add_parser("report", help="Token use per project from local session logs (local only, no network).")
    p_rp.add_argument("--by", choices=["project"], default="project")
    p_rp.add_argument("paths", nargs="*")
    p_rp.add_argument("--json", action="store_true")
    p_rp.add_argument("--full-path", action="store_true")
    p_rp.add_argument("--price-in", type=float, help="Your price per million input tokens.")
    p_rp.add_argument("--price-cached", type=float, help="Your price per million cached input tokens.")
    p_rp.add_argument("--price-out", type=float, help="Your price per million output tokens.")

    p_log = sub.add_parser("log", help="Tamper-evident action log (needs action_log = true): verify the hash chain or export it.")
    log_sub = p_log.add_subparsers(dest="log_cmd", required=True)
    p_lv = log_sub.add_parser("verify")
    p_lv.add_argument("--expect-head", default="", help="Head hash you saved earlier; a mismatch means lines were cut off the end.")
    p_lv.add_argument("--json", action="store_true")
    p_lr = log_sub.add_parser("rotate", help="Archive the current log and start a fresh chain anchored to the archive's head hash; prunes archives past action_log_keep_archives.")
    p_lr.add_argument("--json", action="store_true")
    p_le = log_sub.add_parser("export")
    p_le.add_argument("--csv", action="store_true")

    sub.add_parser("style-note", help="SessionStart hook: add the concise-output note as model context (Codex, Claude Code). Needs concise_output_note = true.")

    p_mv = sub.add_parser("mcp-vet", help="Scan MCP tool names/descriptions/schemas for injection-style text (heuristic, warn only).")
    p_mv.add_argument("--tools-json", action="append")
    p_mv.add_argument("--config", default=None)
    p_mv.add_argument("--probe", action="store_true")
    p_mv.add_argument("--timeout", type=float, default=15.0)
    p_mv.add_argument("--json", action="store_true")

    p_lat = sub.add_parser("latency", help="Summarise how long HookBrake hook calls took (p50/p95 per phase).")
    p_lat.add_argument("--json", action="store_true")

    p_mc = sub.add_parser("mcp-cost", help="Estimate the token cost of MCP tool lists (name, description, schema) per server and tool.")
    p_mc.add_argument("--tools-json", action="append", help="Saved tools/list JSON ({'tools': [...]} or {server: ...}); '-' for stdin. Repeatable.")
    p_mc.add_argument("--config", default=None, help="MCP config file with mcpServers (default: ./.mcp.json if present).")
    p_mc.add_argument("--probe", action="store_true", help="Start each stdio server in --config and read its tool list (runs those commands).")
    p_mc.add_argument("--timeout", type=float, default=15.0, help="Seconds to wait per server reply when probing.")
    p_mc.add_argument("--top", type=int, default=5, help="Tools to list per server.")
    p_mc.add_argument("--json", action="store_true")

    p_feat = sub.add_parser("features", help="List the optional features in plain language and turn them on or off.")
    feat_sub = p_feat.add_subparsers(dest="features_cmd", required=True)
    feat_sub.add_parser("list", help="Show every optional feature, its state and what it does.")
    p_fe = feat_sub.add_parser("enable", help="Turn one feature on (writes the global config).")
    p_fe.add_argument("name")
    p_fd = feat_sub.add_parser("disable", help="Turn one feature off.")
    p_fd.add_argument("name")

    p_cfg = sub.add_parser("config", help="View and change settings without editing TOML by hand.")
    cfg_sub = p_cfg.add_subparsers(dest="config_cmd", required=True)
    cfg_sub.add_parser("list", help="Show every setting and its current value.")
    p_cg = cfg_sub.add_parser("get", help="Show one setting.")
    p_cg.add_argument("key")
    p_cs = cfg_sub.add_parser("set", help="Set KEY to VALUE (validated; saved to the global config).")
    p_cs.add_argument("key")
    p_cs.add_argument("value")
    p_cu = cfg_sub.add_parser("unset", help="Remove KEY from the global config; the default applies.")
    p_cu.add_argument("key")

    p_setup = sub.add_parser("setup", help="Guided setup: pick a preset (minimal / balanced / strict) and set protected paths.")
    p_setup.add_argument("--preset", choices=["minimal", "balanced", "strict"], default=None,
                         help="Apply a preset without the interactive prompts.")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    handlers = {
        "hook": _handle_hook,
        "audit": _handle_audit,
        "compact": _handle_compact,
        "redact": _handle_redact,
        "install": _handle_install,
        "stats": _handle_stats,
        "retrieve": _handle_retrieve,
        "ledger": _handle_ledger,
        "wrap": _handle_wrap,
        "mcp": _handle_mcp,
        "doctor": _handle_doctor,
        "mcp-cost": _handle_mcp_cost,
        "latency": _handle_latency,
        "mcp-vet": _handle_mcp_vet,
        "style-note": _handle_style_note,
        "log": _handle_log,
        "reasoning": _handle_reasoning,
        "report": _handle_report,
        "features": _handle_features,
        "config": _handle_config,
        "setup": _handle_setup,
    }
    try:
        return handlers[args.command](args)
    except (FileNotFoundError, ValueError) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
