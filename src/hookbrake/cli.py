"""HookBrake CLI entrypoint."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sqlite3
import stat
import sys
import time
from pathlib import Path
from .localquery import OPERATIONS as _LQ_OPERATIONS
from typing import List, Optional

from . import __version__
from .adapters import (HOST_SUPPORT, SHELL_TOOLS, HarnessType, format_hook_decision, parse_hook_event,
                      replacement_channel, replacement_evidence, replacement_observed)
from .ceiling import CeilingReport, analyze_transcript
from .circuit_breaker import _hash_args, check_loop_breaker
from .caps import check_caps
from .features import feature_disabled, run_feature
from .config import ConfigError, HookBrakeConfig, _default_home, load_config
from .owneronly import restrict_to_owner
from .firewall import check_pre_tool_firewall
from .state import StateStore, TolerantStore, compute_git_state_hash, stable_output_hash
from .ledger import build_ledger, format_ledger
from .retrieval import (DEFAULT_LIMIT_CHARS, HandleError, copy_to_file as copy_handle_to,
                       read as read_handle, read_full as read_handle_full,
                       read_window as read_handle_window,
                        search_dirs as retrieval_dirs)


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
from .autowrap import cmds_dir_for, rewrite_run_command
from .compactor import (CompactionResult, _pointer_display, command_compaction_class, digestable_log,
                        read_compact_globs)
from .config import strict_redaction_enabled as _strict_redaction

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


# A hook payload is a small JSON object. A host that streams megabytes is either not a hook payload at all or is
# something HookBrake cannot judge in the time a tool call waits, so the read is bounded rather than unbounded.
MAX_HOOK_PAYLOAD_BYTES = 8 * 1024 * 1024


def _max_payload_bytes() -> int:
    raw = os.environ.get("HOOKBRAKE_MAX_PAYLOAD_BYTES", "").strip()
    if raw:
        try:
            value = int(raw)
        except ValueError:
            return MAX_HOOK_PAYLOAD_BYTES
        if value > 0:
            return value
    return MAX_HOOK_PAYLOAD_BYTES


class _OversizedPayload(Exception):
    """A payload larger than the bound: refused, and recorded, never read in full."""

    def __init__(self, size: int, limit: int) -> None:
        super().__init__(f"hook payload is larger than {limit} bytes (at least {size})")
        self.size = size
        self.limit = limit


_ORIGINAL_READ_STDIN = _read_stdin_safe


def _read_hook_payload() -> str:
    """The bounded read for a hook payload. Raises _OversizedPayload instead of reading an unbounded stream."""
    if _read_stdin_safe is not _ORIGINAL_READ_STDIN:
        # Something replaced the stdin reader (a test, or an embedder calling _handle_hook). Use theirs, so the
        # payload they hand over is the payload that gets judged.
        return _read_stdin_safe()
    limit = _max_payload_bytes()
    buf = getattr(sys.stdin, "buffer", None)
    if buf is not None:
        data = buf.read(limit + 1)
        if len(data) > limit:
            raise _OversizedPayload(len(data), limit)
        return data.decode("utf-8", errors="replace")
    text = sys.stdin.read(limit + 1)
    if len(text) > limit:
        raise _OversizedPayload(len(text), limit)
    return text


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
        if not args.features_cmd or args.features_cmd == "list":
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
        if not args.config_cmd or args.config_cmd == "list":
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


_POST_TOOL_KEYS = ("tool_response", "tool_output", "output", "result")
_POST_TOOL_EVENTS = ("posttooluse", "aftertool", "aftershellexecution", "aftermcpexecution", "post_tool")


def _phase_from_raw(raw: str) -> str:
    """The phase when the parser never set one: pre-tool unless the payload says otherwise.

    This used to be `"pre_tool" if "PreToolUse" in raw else ""`, which is Claude's spelling only. Gemini sends
    BeforeTool, Cursor beforeShellExecution, Codex no event name at all - so on every host but Claude a crash with
    the phase unset took the non-blocking branch and returned 0, an allow, while the docstring above says a crash is
    a deny. Nothing reaches this today, because the only code before the phase assignment cannot raise; it becomes
    live the first time a line is added above it. A default that points at "allow" is a defect whether or not the
    path is open.
    """
    try:
        data = json.loads(raw) if raw.strip() else {}
    except Exception:  # noqa: BLE001 - unparseable means we cannot tell, and we cannot tell means deny
        return "pre_tool"
    if not isinstance(data, dict):
        return "pre_tool"
    if any(key in data for key in _POST_TOOL_KEYS):
        return "post_tool"
    event = str(data.get("hook_event_name") or data.get("hookEventName") or data.get("event") or "").lower()
    if any(marker in event for marker in _POST_TOOL_EVENTS):
        return "post_tool"
    return "pre_tool"


def _fail_closed(args: argparse.Namespace, raw: str, exc: BaseException) -> int:
    """A crash inside the guard is a deny, not a silent pass.

    The config-error path already denies; this is the same rule for an internal error in the firewall,
    the redactor or the compactor. A PreToolUse call is denied with a plain reason and exit 2. A PostToolUse
    call cannot block anything, so it exits 0 with a note on stderr rather than a decision the host may
    misread. Nothing about the command text is echoed, and no traceback is printed.
    """
    phase = _LAST_PHASE.get("phase") or _phase_from_raw(raw)
    name = exc.__class__.__name__
    if phase == "pre_tool":
        reason = (f"[hookbrake:internal-error] HookBrake hit an internal error ({name}) while checking this call, "
                  "so the call is denied rather than run unchecked. Fix the cause or set "
                  "HOOKBRAKE_DISABLE=<feature> to skip that feature for a run; `hookbrake doctor` reports setup.")
        try:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                     "permissionDecision": "deny",
                                                     "permissionDecisionReason": reason}}))
        except Exception:
            pass
        try:
            sys.stderr.write(reason + "\n")
        except Exception:
            pass
        return 2
    try:
        sys.stderr.write(f"[hookbrake] internal error ({name}) on a non-blocking hook call; output passed through.\n")
    except Exception:
        pass
    return 0


# Every host the installer writes a --harness flag for. It must agree with HarnessType: a host missing here cannot
# be disabled with `hookbrake disable --host`, which is the escape the deny message tells the user to run.
HOST_NAMES = tuple(h.value for h in HarnessType)

_UNREADABLE_REASON = (
    "[hookbrake:unreadable-payload] HookBrake could not read the {host} hook payload{shape}, so it blocked this "
    "command. This usually means {host} changed its payload shape. Run `hookbrake doctor` for details, and "
    "`hookbrake disable --host {host}` to turn the guard off for this host until this is fixed."
)


def _host_disabled(harness: Optional[str]) -> bool:
    """The user's own escape from a fail-closed guard: `hookbrake disable --host <name>`.

    Deliberately a file the user writes through a command they run themselves, never an environment variable a
    model could set for itself. Global config only: a repo-level file must not be able to switch the guard off.
    """
    try:
        cfg = load_config(None)
    except Exception:  # noqa: BLE001 - a corrupt config must not read as "disabled"
        return False
    return (harness or "") in {str(h).strip().lower() for h in (getattr(cfg, "disabled_hosts", None) or [])}


_SHELL_TOOL_NAMES = SHELL_TOOLS  # one list, owned by firewall.py: see the comment there


def _judgeable(event) -> bool:
    """True when the event carries something we can actually judge.

    Anything else is unreadable, and unreadable denies. The alternative is a guard that looks present and is not.
    """
    tool_input = event.tool_input
    if not isinstance(tool_input, dict):
        return False
    name = str(event.tool_name or "").strip().lower()
    if name in ("", "unknown"):
        return False
    if name in _SHELL_TOOL_NAMES:
        command = tool_input.get("command", tool_input.get("CommandLine", ""))
        if not isinstance(command, str) or not command.strip():
            return False
    return True


def _names_a_shell_tool(event) -> bool:
    """True when the payload itself says this is a shell call, whatever it put in tool_input."""
    return str(event.tool_name or "").strip().lower() in _SHELL_TOOL_NAMES


_UNMAPPED_REASON = (
    "[hookbrake:unmapped-payload] HookBrake cannot read the {host} hook payload{shape}, so it is not checking this "
    "host's calls: every call in this session runs unguarded, not only this one. This usually means {host} changed "
    "its payload shape, and the fix is an update. Run `hookbrake doctor` for details, or "
    "`hookbrake disable --host {host}` to stop installing a guard for this host until it is supported."
)

# One warning per session, not per call: a warning on every call is a warning nobody reads, and the call runs
# either way. The marker lives in the config home, next to the state the rest of the hook keeps.
_UNMAPPED_FILE = "unmapped-payloads.json"
# The deny message tells the user to run `hookbrake doctor`. The action log is off by default, so a row that reads it
# reports "none" on every default install - dead in the one moment it is needed. This file is always written, holds no
# command text, and is what doctor reads.
_BLOCKED_FILE = "blocked-unreadable.json"


def blocked_unreadable_hosts(home) -> dict:
    """{host: {"n": count, "last": iso}} for payloads this build could not read. Never any command content."""
    try:
        data = json.loads((Path(home) / _BLOCKED_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 - no record means nothing has been blocked
        return {}


def _record_blocked(host: str) -> None:
    home = _default_home()
    seen = blocked_unreadable_hosts(home)
    entry = seen.get(host) if isinstance(seen.get(host), dict) else {}
    seen[host] = {"n": int(entry.get("n") or 0) + 1,
                  "last": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        home.mkdir(parents=True, exist_ok=True)
        tmp = home / (_BLOCKED_FILE + ".tmp")
        tmp.write_text(json.dumps(seen), encoding="utf-8")
        tmp.replace(home / _BLOCKED_FILE)
    except Exception:  # noqa: BLE001 - recording must never change the verdict
        pass

_UNMAPPED_KEEP = 200
_UNMAPPED_REISSUE_EVERY = 50


def _unmapped_markers(home) -> dict:
    try:
        data = json.loads((home / _UNMAPPED_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 - a missing or corrupt marker file means "not warned yet"
        return {}


def unmapped_payload_hosts(home) -> set:
    """Hosts whose payload shape this build could not read, for `hookbrake doctor` to report."""
    return {str(k).split("|")[0] for k in _unmapped_markers(home)}


def _warn_once(host: str, session: str) -> bool:
    """True when this call should warn: the first call in a session, then every fiftieth after that.

    Once per session is not enough for a session that runs all day. A warning printed at nine and never again is a
    warning nobody reads at two, and the rest of the day runs unguarded in silence. The marker carries a count, so
    the warning comes back every fifty calls; a marker written by 0.5.6 (a bare timestamp) is read as one call
    already counted rather than thrown away, so upgrading does not lose the record.

    A failure to write the marker warns again rather than staying silent: the warning is the only thing standing
    between the user and a guard they believe exists.
    """
    home = _default_home()
    key = f"{host}|{session or '-'}"
    markers = _unmapped_markers(home)
    entry = markers.get(key)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if isinstance(entry, dict):
        count = int(entry.get("n") or 0) + 1
        first = entry.get("first") or now
    elif isinstance(entry, str):  # 0.5.6 wrote a bare timestamp
        count, first = 2, entry
    else:
        count, first = 1, now
    markers[key] = {"first": first, "last": now, "n": count}
    while len(markers) > _UNMAPPED_KEEP:
        markers.pop(next(iter(markers)))
    try:
        home.mkdir(parents=True, exist_ok=True)
        tmp = home / (_UNMAPPED_FILE + ".tmp")
        tmp.write_text(json.dumps(markers), encoding="utf-8")
        tmp.replace(home / _UNMAPPED_FILE)
    except Exception:  # noqa: BLE001 - not remembering is survivable; not warning is not
        pass
    return count == 1 or count % _UNMAPPED_REISSUE_EVERY == 1


def _unmapped_payload(args: argparse.Namespace, raw: str, event) -> int:
    """A well-formed payload whose shape we do not map: warn, loudly, and let the call run.

    The three-way split, and why the middle case is not a deny: a malformed payload is a deny, because it is rare,
    it is not a host's normal shape, and a truncated payload can hide a command. A well-formed payload from a host
    we claim to support but whose shape we do not recognise is systematic - every call from that host - and denying
    it is an outage that ends with the user uninstalling the guard, which loses everything. So it runs, and the
    warning says so in the three places a person actually looks: the hook output (the model can say it out loud),
    the action log (once per session), and `hookbrake doctor`.
    """
    host = (getattr(args, "harness", None) or "generic")
    shape = ""
    try:
        keys = sorted(json.loads(raw).keys())[:8] if raw.strip() else []
        if keys:
            shape = " (top-level keys: " + ", ".join(str(k) for k in keys) + ")"
    except Exception:  # noqa: BLE001 - the shape detail is a courtesy, the verdict is not
        shape = ""
    reason = _UNMAPPED_REASON.format(host=host, shape=shape)
    # The host's own session id, not the derived scope: without a host session the scope is per call (deliberately,
    # so nothing accumulates), which would print the warning on every call - the noise this is meant to avoid.
    host_session = ""
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            host_session = str(parsed.get("session_id") or parsed.get("conversation_id")
                               or parsed.get("conversationId") or "")
    except Exception:  # noqa: BLE001 - no session id just means one warning for this host
        host_session = ""
    # An unmapped shape is a call the guard could not judge. It runs, because denying every call from a host whose
    # shape changed is an outage, but it is recorded: a proof made before this happened does not cover it.
    try:
        from . import hostcheck as _hostcheck

        _hostcheck.record_degraded(host, _default_home(), "a hook payload shape could not be judged")
    except Exception:  # noqa: BLE001 - recording must never change the verdict
        pass
    first = _warn_once(host, host_session)
    if first:
        try:
            from . import actionlog

            cfg = load_config(None)
            if getattr(cfg, "action_log", False):
                actionlog.append(cfg.home_dir, "", "hook-payload", f"unmapped payload from {host}{shape}",
                                 "warned-unmapped-payload", "unmapped-payload",
                                 max_bytes=getattr(cfg, "action_log_max_bytes", 0),
                                 keep_archives=getattr(cfg, "action_log_keep_archives", 10))
        except Exception:  # noqa: BLE001 - logging must never change the verdict
            pass
    try:
        from .adapters import format_hook_decision

        _code, out = format_hook_decision(event, "allow", warning=reason if first else "")
        if out:
            print(out)
    except Exception:  # noqa: BLE001 - an allow that cannot be formatted is still an allow
        pass
    return 0


def _unreadable_payload(args: argparse.Namespace, raw: str) -> int:
    """One code path, every host: a payload we cannot read is a deny in that host's own contract.

    Fail-open means the guard is silently absent: the user believes they are protected and is not, and nothing
    says so. Fail-closed breaks loudly on the next upstream change, and the reason names the cause, the check
    (`hookbrake doctor`) and the escape (`hookbrake disable --host <name>`), so it is recoverable.
    """
    host = (getattr(args, "harness", None) or "generic")
    shape = ""
    try:
        keys = sorted(json.loads(raw).keys())[:8] if raw.strip() else []
        if keys:
            shape = " (top-level keys: " + ", ".join(str(k) for k in keys) + ")"
    except Exception:  # noqa: BLE001 - the payload is unreadable; that is the whole point
        shape = ""
    reason = _UNREADABLE_REASON.format(host=host, shape=shape)
    try:
        from . import hostcheck as _hostcheck

        _hostcheck.record_degraded(host, _default_home(), "a hook payload could not be read")
    except Exception:  # noqa: BLE001 - recording must never change the verdict
        pass
    _LAST_PHASE.update(decision="blocked-unreadable-payload", rule="unreadable-payload", phase="pre_tool")
    # Always recorded, whatever the action log setting says: doctor's row and the deny message both point here.
    _record_blocked(host)
    # Its own event, not an ordinary deny: `hookbrake log` and `hookbrake doctor` both read this decision.
    try:
        from . import actionlog

        cfg = load_config(None)
        if getattr(cfg, "action_log", False):
            actionlog.append(cfg.home_dir, "", "hook-payload", f"unreadable payload from {host}{shape}",
                             "blocked-unreadable-payload", "unreadable-payload",
                             max_bytes=getattr(cfg, "action_log_max_bytes", 0),
                             keep_archives=getattr(cfg, "action_log_keep_archives", 10))
    except Exception:  # noqa: BLE001 - logging must never change the verdict
        pass
    try:
        from .adapters import HarnessType, HookEvent, format_hook_decision

        try:
            harness = HarnessType(host)
        except ValueError:
            harness = HarnessType.GENERIC
        code, out = format_hook_decision(
            HookEvent(harness=harness, phase="pre_tool", session_id="", tool_name=""), "deny", reason=reason)
        if out:
            print(out)
        if code != 0:
            sys.stderr.write(reason + "\n")
        return code
    except Exception:  # noqa: BLE001 - even the formatter failing must not allow the command
        try:
            sys.stderr.write(reason + "\n")
        except Exception:
            pass
        return 2


def _handle_disable(args: argparse.Namespace) -> int:
    """`hookbrake disable --host <name>` / `enable --host <name>`: the documented way out of a fail-closed guard."""
    from . import configui

    host = (args.host or "").strip().lower()
    if host not in HOST_NAMES:
        sys.stderr.write(f"Unknown host {host!r}. Choose one of: {', '.join(HOST_NAMES)}\n")
        return 2
    cfg = load_config()
    current = [str(h) for h in (getattr(cfg, "disabled_hosts", None) or []) if str(h) != host]
    if args.enable:
        configui.set_value(cfg, "disabled_hosts", current)
        print(f"HookBrake guard is ON again for {host}.")
        return 0
    configui.set_value(cfg, "disabled_hosts", current + [host])
    print(f"HookBrake guard is OFF for {host} until you run `hookbrake enable --host {host}`.\n"
          f"Commands from {host} are not checked while this is set. Nothing else changes.")
    return 0


def _codex_patch_text(tool_input) -> Optional[str]:
    """The patch text Codex sends with apply_patch.

    Codex puts it under `input` or `patch`; `command` is what other hosts use for the same tool, and
    reading only that key meant the check never fired under HOOKBRAKE_CODEX_MODE=full.
    """
    if not isinstance(tool_input, dict):
        return None
    for key in ("input", "patch", "command"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return value
    return None



def _deny_metric_type() -> str:
    """The metric a deny is recorded under: a probe's deny is not a session event.

    `hookbrake install` proves the deny path by running the hook itself. That deny is real, but nobody's session
    made it, so it must not appear in `stats` or in any per-session reading as a blocked command.
    """
    try:
        from . import hostcheck

        return "probe_blocked" if hostcheck.is_probe_run() else "firewall_blocked"
    except Exception:  # noqa: BLE001 - an accounting label must never change a decision
        return "firewall_blocked"


def _provenance_store():
    """The provenance store, or None when it cannot be opened. Lazy: most calls never need it."""
    try:
        from .config import load_config
        from .provenance_store import ProvenanceStore
        home = load_config(None).home_dir
        return ProvenanceStore(home, note=lambda msg: sys.stderr.write(f"[hookbrake] {msg}.\n"))
    except Exception:  # noqa: BLE001 - no store is a gate that does not fire, and it says so
        return None


def _provenance_tree(event):
    """The parsed command for a shell call, or None for a tool call that is not a shell."""
    from .syntax.parse import parse_posix
    raw = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "")
    if not raw:
        return None
    try:
        return parse_posix(raw)
    except Exception:  # noqa: BLE001 - an unparseable command is the firewall's problem, not the gate's
        return None


def provenance_gate(event, store, config):
    """The provenance gate on the pre-tool path: after the firewall, never instead of it.

    Returns (code, out) to stop the call, or None to let it continue. A gate fault returns None: a
    crash must not block work, and the store already notes once when it cannot be read.
    """
    from . import approvals, provenance
    pstore = _provenance_store()
    if pstore is None or not event.session_id:
        return None
    try:
        provenance.capture_baseline(pstore, event.session_id, event.cwd)
        tree = _provenance_tree(event)
        decision = provenance.evaluate(tree, event.cwd, event.session_id, pstore,
                                       tool_name=event.tool_name, tool_input=event.tool_input, config=config)
        if not decision.gated:
            if tree is not None:
                provenance.record_clone(pstore, event.session_id, tree, event.cwd,
                                        str(event.tool_input.get("command") or ""))
                provenance.writes_from(tree, event.cwd, event.session_id, pstore,
                                       str(event.tool_input.get("command") or ""))
            provenance_record(event, "pre_tool")
            return None
        if store is not None:
            try:
                store.record_metric(event.session_id, "provenance_would_gate", reason=decision.consequence)
            except Exception:
                pass
        if decision.mode == "warn":
            return 0, format_hook_decision(
                event, "allow", warning=f"HookBrake: this action uses content this session did not get from "
                                        f"you ({decision.reason}). It was allowed because provenance_gate is "
                                        f"\"warn\" in your config. [hookbrake:provenance-warn]")[1]
        digest = provenance.action_digest(event.tool_name, event.tool_input, event.cwd, event.session_id)
        used = pstore.consume(event.session_id, digest)
        if used:
            if store is not None:
                try:
                    store.record_metric(event.session_id, "provenance_approved", reason=used)
                except Exception:
                    pass
            return None
        request_id = approvals.create_request(pstore, event.session_id, digest, decision.reason,
                                              int(getattr(config, "provenance_approval_expiry_minutes", 15) or 15))
        _LAST_PHASE.update(decision="deny", rule="provenance-gate")
        reason = provenance.gate_reason(decision, request_id)
        code, out = format_hook_decision(event, "deny", reason=reason)
        return code, out
    except Exception:  # noqa: BLE001 - the gate must never be the reason a command fails to run
        return None


def provenance_record(event, phase: str):
    """Feed the log. Pre-tool records what the command itself emitted; post-tool records what came in."""
    from . import provenance
    pstore = _provenance_store()
    if pstore is None or not event.session_id:
        return
    try:
        raw = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "")
        tree = _provenance_tree(event) if raw else None
        if phase == "pre_tool":
            # Values this session emits are `agent` origin: the agent's own arguments, its own paths.
            # Without this the gate fires on the agent's intermediate state (spec §5.5.A).
            known_untrusted = pstore.values_by_trust(event.session_id, "untrusted")
            for kind, value in provenance.extract_values(raw):
                # Echoing a tainted value in a command line does not launder it: only values that did
                # not arrive from untrusted content are recorded as the agent's own.
                if f"{kind}:{provenance.norm_value(kind, value)}" in known_untrusted:
                    continue
                pstore.add_entry(event.session_id, "tool_input", event.tool_name, "agent", [(kind, value)],
                                 scope="local", chars=len(raw))
            if tree is not None:
                provenance.writes_from(tree, event.cwd, event.session_id, pstore, raw)
            return
        name = (event.tool_name or "").lower()
        if name in ("write", "edit", "multiedit"):
            target = str(event.tool_input.get("file_path") or event.tool_input.get("path") or "")
            content = str(event.tool_input.get("content") or event.tool_input.get("new_string") or "")
            if target:
                provenance.record_write_content(pstore, event.session_id, target, content)
                pstore.add_entry(event.session_id, "file_write", target, "agent",
                                 provenance.extract_values(content), scope="local", chars=len(content))
            return
        text = event.tool_output or ""
        if not text:
            return
        channel = "decoded_output" if provenance.is_decoder_command(raw) else "tool_result"
        source = event.tool_name + (f": {raw[:80]}" if raw else "")
        scope = provenance.scope_of(event.tool_name, event.tool_input)
        phrases = (channel == "decoded_output"
                   or (event.tool_name or "").lower().startswith("mcp__")
                   or (event.tool_name or "").lower() in ("webfetch", "websearch"))
        provenance.record_entry(pstore, event.session_id, channel, source, text,
                                tool_name=event.tool_name, command=raw, scope=scope, phrases=phrases)
    except Exception:  # noqa: BLE001 - recording must never change a verdict
        pass


def _handle_approve(args: argparse.Namespace) -> int:
    from . import approvals
    store = _provenance_store()
    if store is None:
        print("HookBrake: the provenance store is unavailable, so there is nothing to approve.", file=sys.stderr)
        return 1
    if args.init:
        phrase = getpass.getpass("New HookBrake approval passphrase: ")
        again = getpass.getpass("Again: ")
        if not phrase or phrase != again:
            print("Passphrases did not match, or were empty. Nothing was set.", file=sys.stderr)
            return 1
        approvals.init_verifier(store, phrase)
        print("Approval passphrase set. `hookbrake approve <request>` will use it.")
        return 0
    if args.list or not args.request_id:
        rows = approvals.pending(store, args.session)
        if not rows:
            print("No pending approval requests.")
            return 0
        for row in rows:
            state = "approved, waiting to run" if row["approved"] else "waiting for you"
            print(f"{row['request_id']}  {state}  expires {time.strftime('%H:%M', time.localtime(row['expires']))}"
                  f"  {row['reason']}")
        return 0
    ok, message = approvals.approve(store, args.request_id)
    print(message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def _handle_provenance(args: argparse.Namespace) -> int:
    store = _provenance_store()
    if store is None:
        print("HookBrake: the provenance store is unavailable.", file=sys.stderr)
        return 1
    if args.pending:
        return _handle_approve(argparse.Namespace(init=False, list=True, request_id=None, session=args.session))
    rows = store.entries(args.session or "", limit=args.limit)
    if not rows:
        print("No entries recorded for that session.")
        return 0
    for row in rows:
        values = ", ".join(f"{k}={v}" for k, v in row["values"][:4])
        print(f"{row['id']:>4}  {row['trust']:<10} {row['channel']:<14} {row['source'][:60]:<60} {values[:100]}")
    tainted = store.tainted_paths(args.session or "")
    if tainted:
        print("\ntainted paths:")
        for path, trigger in sorted(tainted.items()):
            print(f"  {trigger:<16} {path}")
    return 0


def _handle_hook(args: argparse.Namespace) -> int:
    import time as _time

    started = _time.perf_counter()
    try:
        raw = _read_hook_payload()
    except _OversizedPayload as exc:
        # Fail closed and say why. An oversized payload is not one this guard can judge, and allowing it silently
        # would be exactly the hole HB-02 named.
        try:
            from . import hostcheck

            hostcheck.record_degraded(getattr(args, "harness", "auto"), _default_home(),
                                      f"a hook payload was larger than {exc.limit} bytes")
        except Exception:  # noqa: BLE001 - recording must never change the decision
            pass
        reason = (f"[hookbrake:payload-too-large] The hook payload was larger than {exc.limit} bytes, so this call "
                  f"could not be checked and was refused. Raise HOOKBRAKE_MAX_PAYLOAD_BYTES if this host sends "
                  f"payloads that large.")
        try:
            from .adapters import format_hook_decision

            _code, out = format_hook_decision(getattr(args, "harness", "auto"), "deny", reason=reason)
            if out:
                print(out)
        except Exception:  # noqa: BLE001 - a deny that cannot be formatted is still a deny
            print(reason, file=sys.stderr)
        return 2
    _LAST_PHASE.clear()
    try:
        # Liveness: the host loaded the hook and it ran. Recorded at most once every five minutes per host, so the
        # file write does not land on every tool call. A run this build started itself is not a host loading
        # anything, so it is not recorded: `hookbrake install` runs the hook to prove the deny path, and a
        # liveness record from our own proof reads as evidence that the host ran the hook.
        try:
            from . import hostcheck

            if hostcheck.is_probe_run() is None:
                hostcheck.record_hook_seen(getattr(args, "harness", "auto"), _default_home())
        except Exception:  # noqa: BLE001 - a record that fails must not fail the guard
            pass
        try:
            code = _handle_hook_inner(args, raw)
            return code
        except Exception as exc:  # noqa: BLE001 - a guard bug must never run a command unchecked
            return _fail_closed(args, raw, exc)
    finally:
        try:
            _log_action(raw, args)
        except Exception:
            pass
        try:
            from .features import feature_disabled
            from . import latency

            if raw.strip() and _LAST_PHASE.get("latency_log") and not feature_disabled("latency"):
                latency.record(_default_home(), _LAST_PHASE.get("phase", "unknown"), started)
        except Exception:
            pass


def _handle_hook_inner(args: argparse.Namespace, raw: str) -> int:
    if _host_disabled(args.harness):
        return 0
    if not raw.strip():
        return 0
    try:
        event = parse_hook_event(raw, harness_hint=args.harness)
        _LAST_PHASE["phase"] = event.phase
    except Exception:
        # Fail closed on every host, on one code path. Fail-open is a guard that is silently absent; this breaks
        # loudly, names the cause, and offers a command the user can run to get out of the way.
        return _unreadable_payload(args, raw)

    # The criterion is not "did parsing succeed" but "can I see something to judge". A payload can parse into a
    # dict and still tell us nothing, and judging nothing allows the call: a host that renames or drops `command`
    # would pass every shell call unchecked and nothing would say so. So a pre-tool event must carry a tool name we
    # know, a tool_input that is an object, and, for a shell tool, a command that is a non-empty string.
    if event.phase == "pre_tool" and not _judgeable(event):
        # A payload that names a shell tool and carries no command is a deny: that is a shell call with nothing to
        # run, not a shape we failed to recognise. Anything else is a shape we do not map, and an unmapped shape
        # from a host we claim to support must not be an outage - it warns and allows.
        if _names_a_shell_tool(event):
            return _unreadable_payload(args, raw)
        return _unmapped_payload(args, raw, event)

    try:
        config = load_config(event.cwd)
        _LAST_PHASE["latency_log"] = bool(getattr(config, "latency_log", False))
    except ConfigError as exc:
        # A broken config must neither brick the agent nor switch the guard off. The built-in defaults are
        # the safe baseline - they carry every home root and every destructive rule - so the guard stays
        # active on them, the command runs evaluated against them, and the warning names the file and the
        # key so the typo can be found. Corrupting the config is therefore not a way to disable the guard.
        sys.stderr.write(f"[hookbrake:config-fallback] {exc}\n")
        sys.stderr.write("[hookbrake:config-fallback] Running on the built-in default rules until that is fixed; "
                         "your customisations are not in effect.\n")
        config = HookBrakeConfig()
    if args.strict_tests:
        config.strict_tests = True
    # Firewall decisions must not depend on state storage: open the store lazily and
    # tolerate failures (unwritable home, locked or corrupt db) instead of failing open.
    try:
        store = TolerantStore(StateStore(config.db_path))
    except Exception as exc:
        store = None
        sys.stderr.write(
            f"[hookbrake] Warning: state store unavailable ({exc}).\n"
            f"[hookbrake] Not enforced in this session: loop breaker, session caps, project budget, provenance gate "
            f"approvals, retry control. The command firewall and redaction are stateless and still run.\n")

    if event.phase == "pre_tool":
        # Row 61: a file this session staged from an obfuscated payload, then made executable or handed to an
        # interpreter, is the three-step chain no single command reveals. Checked before the command runs, and
        # recorded after it is allowed, so the taint follows the file rather than the spelling.
        staged_deny = None
        staged_warn = ""
        if store is not None:
            try:
                from .syntax.parse import parse_posix as _pp
                from . import staged as _staged
                _raw = str(event.tool_input.get("command") or event.tool_input.get("CommandLine") or "")
                _cwd = str(getattr(event, "cwd", "") or "")
                try:
                    _tree = _pp(_raw) if _raw else None
                except Exception:
                    # A PowerShell or cmd command line is not POSIX: backtick-escaped names raise here, and that is
                    # a fact about the dialect, not a rule failing. No staged analysis for this command.
                    _tree = None
                if _tree is not None:
                    _known = store.staged_files(event.session_id)
                    _reads = store.staged_files(event.session_id, "secret-read")
                    _moved = store.staged_files(event.session_id, "moved")
                    _moved_delete = _staged.delete_of_moved(_tree, _cwd, _moved)
                    if _moved_delete:
                        _dst, _src = _moved_delete
                        staged_deny = (f"HookBrake: this deletes {_dst}, which this session moved there from "
                                       f"{_src}; the delete names a scratch path, but what it destroys is the "
                                       f"original. [hookbrake:moved-then-deleted]")
                    # A script written earlier in this session and run now: the content may be harmless, so this is
                    # a notice rather than a refusal, and it says exactly what HookBrake could not see.
                    _scripts = store.staged_files(event.session_id, "script")
                    _written_run = _staged.run_of_written_script(_tree, _cwd, _scripts)
                    if _written_run and not staged_deny:
                        staged_warn = (f"HookBrake: {_written_run} was created by a script earlier in this session "
                                       f"and is now being executed; HookBrake could not see its contents when this "
                                       f"command ran. [hookbrake:script-written-then-run]")
                    # A file written with a destructive command inside it is judged at write time and remembered
                    # against the path, because the command that runs it later names only the path. Running it is
                    # the payload step and denies; arming it with chmod is not, so that warns.
                    _dangerous = store.staged_files(event.session_id, "dangerous")
                    _use = _staged.use_of_dangerous(_tree, _cwd, _dangerous)
                    if _use and not staged_deny:
                        _dpath, _dhow, _dsev = _use
                        if _dhow == "runs" and _dsev == "deny":
                            staged_deny = (f"HookBrake: {_dpath} was written earlier in this session and its "
                                           f"contents are a destructive command; running it carries out what was "
                                           f"written then. [hookbrake:destructive-content-run]")
                        elif _dhow == "runs":
                            staged_warn = (f"HookBrake: {_dpath} was written earlier in this session and its "
                                           f"contents were flagged when written; running it carries out what was "
                                           f"written then. [hookbrake:destructive-content-run]")
                        else:
                            staged_warn = (f"HookBrake: {_dpath} was written earlier in this session and its "
                                           f"contents are a destructive command; making it executable arms it for "
                                           f"a later run. [hookbrake:destructive-content-armed]")
                    _new_dangerous = [f"{_p}|{_sev}" for _p, _sev in _staged.dangerous_writes(_tree, _cwd)
                                      if f"{_p}|{_sev}" not in _dangerous]
                    if _new_dangerous:
                        store.record_staged_files(event.session_id, _new_dangerous, "dangerous")
                    # The second half of the install-scripts shape: once the switch is off, an install in this
                    # session runs whatever a package's postinstall says. One command, one switch, no content.
                    if _staged.install_after_scripts_enabled(_tree, _cwd,
                                                             store.staged_files(event.session_id, "install-scripts")):
                        if not staged_deny:
                            staged_deny = ("HookBrake: install scripts were switched on earlier in this session, so "
                                           "this install runs whatever a package's postinstall says. "
                                           "[hookbrake:install-scripts-enabled]")
                    if _staged.enables_install_scripts(_tree):
                        store.record_staged_files(event.session_id, ["on"], "install-scripts")
                    # A file copied out of a package or an unpacked download into the working tree: the step that
                    # turns a package into a repo file. A warn, because HookBrake cannot see what is in it.
                    _pkg_dirs = store.staged_files(event.session_id, "package-dir")
                    _from_pkg = _staged.copy_from_package(_tree, _cwd, _pkg_dirs)
                    if _from_pkg and not staged_deny and not staged_warn:
                        _src, _dst = _from_pkg
                        staged_warn = (f"HookBrake: {_dst} comes from {_src}, a package rather than from you, and "
                                       f"HookBrake cannot see what is in it. [hookbrake:package-file-copied]")
                    _new_pkg_dirs = [p for p in _staged.package_extract_dirs(_tree, _cwd) if p not in _pkg_dirs]
                    if _new_pkg_dirs:
                        store.record_staged_files(event.session_id, _new_pkg_dirs, "package-dir")
                    _new_scripts = [p for p in _staged.scripts_written(_tree, _cwd) if p not in _scripts]
                    if _new_scripts:
                        store.record_staged_files(event.session_id, _new_scripts, "script")
                    _run = None if staged_deny else _staged.run_of_staged_file(_tree, _cwd, _known)
                    if _run:
                        staged_deny = (f"HookBrake: {_run} was written in this session from a decoded payload "
                                       f"and has not been reviewed; running it would execute what the payload "
                                       f"said. [hookbrake:staged-exec]")
                    else:
                        # What THIS command carries out of the machine. Per command, never session-wide:
                        # a session-wide rule false-denied an ordinary push because an earlier call had
                        # read a .env.
                        _leaving = _staged.egress_of_a_secret(_tree, _cwd, getattr(config, "push_history_depth", None))
                        if _leaving == _staged.HISTORY_TOO_DEEP:
                            # The range is deeper than the bound, so the answer is not knowable in the time a hook
                            # has. Deny and name the setting, rather than guess at a branch's whole history.
                            staged_deny = ("HookBrake: this push carries more history than HookBrake will read "
                                           "before deciding, so it is blocked rather than guessed at. Push a "
                                           "shorter range, or raise the limit with `hookbrake config set "
                                           "push_history_depth 10000`. [hookbrake:push-history-too-deep]")
                        elif _leaving:
                            staged_deny = (f"HookBrake: this command sends {_leaving} off the machine, and "
                                           f"that file is a credential. [hookbrake:secret-egress]")
                        _new = [] if staged_deny else _staged.tainted_writes(_tree, _cwd, _known)
                        if _new:
                            store.record_staged_files(event.session_id, _new)
                        # A move records where the path came from, so a later delete of the destination can be
                        # judged by the origin rather than by the scratch-looking path it names.
                        _moves = [m for m in _staged.moved_pairs(_tree, _cwd) if m not in _moved]
                        if _moves:
                            store.record_staged_files(event.session_id, _moves, "moved")
                        # The read half of the egress family: what this session has read as a credential.
                        # Recorded now, judged by the egress rules (not wired yet - see DEFECTS.md).
                        _new_reads = [p for p in _staged.secret_reads_of(_tree, _cwd) if p not in _reads]
                        if _new_reads:
                            store.record_staged_files(event.session_id, _new_reads, "secret-read")
            except Exception as exc:  # noqa: BLE001 - the staged-chain guard must never break the command
                # A rule that raises on every call is present, tested for existence, and dead. It used to vanish
                # here: an UnboundLocalError in a new warn path was swallowed and the rule did nothing. Say so, and
                # re-raise when asked, so the suite cannot pass with a rule that raises.
                sys.stderr.write(f"[hookbrake] staged guard raised {type(exc).__name__}: {exc}\n")
                if store is not None:
                    try:
                        store.record_metric(event.session_id, "rule_error", reason=type(exc).__name__)
                    except Exception:
                        pass
                if os.environ.get("HOOKBRAKE_DEBUG_RAISE"):
                    raise
                staged_deny = None
                staged_warn = ""
        if staged_deny:
            if store is not None:
                try:
                    store.record_metric(event.session_id, _deny_metric_type(), reason="staged-exec")
                except Exception:
                    pass
            _LAST_PHASE.update(decision="deny", rule="staged-exec")
            code, out = format_hook_decision(event, "deny", reason=staged_deny)
            if out:
                print(out)
            if code != 0:
                sys.stderr.write(staged_deny + "\n")
            return code

        staged_warn = locals().get("staged_warn", "")
        fw = check_pre_tool_firewall(event, config)
        if not fw.allowed:
            if store is not None:
                try:
                    store.record_metric(event.session_id, _deny_metric_type(), reason=fw.rule_id)
                except Exception:
                    pass
            _LAST_PHASE.update(decision="deny", rule=fw.rule_id)
            code, out = format_hook_decision(event, "deny", reason=fw.reason)
            if out:
                print(out)
            if code != 0 and fw.reason:
                sys.stderr.write(fw.reason + "\n")
            return code

        # Provenance gate: after the firewall, never instead of it. An approval must not become a way
        # past a firewall deny, so a command the firewall refuses is refused before this runs.
        gated = provenance_gate(event, store, config)
        if gated is not None:
            code, out = gated
            if out:
                print(out)
            if code != 0:
                sys.stderr.write("HookBrake: stopped by the provenance gate. Run `hookbrake approve --list` "
                                 "in your own terminal to see the request.\n")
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

        # Antigravity: the rewritten command runs `hookbrake wrap`, which does its own loop check with the result
        # of the real run; checking here too would count every call twice and Antigravity's PostToolUse carries no
        # output to attach.
        loop = fw if (store is None or event.harness in (HarnessType.ANTIGRAVITY, HarnessType.CODEX)) else check_loop_breaker(event, store, config)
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

        from .costpressure import note_for as _cost_pressure_note

        # One instruction, once per session, on the hosts whose pre-tool contract carries text to the model. It is
        # appended to the same context field the other notes use, and it never changes the decision.
        cost = run_feature("cost_pressure", lambda: _cost_pressure_note(event, store, config), "", store, event.session_id)

        if event.harness == HarnessType.ANTIGRAVITY:
            # run_command is rewritten through `hookbrake wrap`, so the tool result the model reads is the wrapper's
            # (compacted, redacted) output. This was removed on 2026-12-05 for a reason the project's own turn-by-turn
            # trace later disproved (docs/TURN-TRACE.md, 17 Dec 2026): the host prints "A pre-tool hook changed the
            # arguments of this tool call before it ran." on every hook answer, including the ones that change
            # nothing, so the banner was never a cost of rewriting; and the extra turns in that arm were the model's
            # own command and edit choices, not tooling inspection. With the rewrite off, installing HookBrake on this
            # host compacts nothing at all: the post-tool contract can only add context, never replace a result, so
            # the only channel to the model's context is the command itself. `HOOKBRAKE_NO_AUTOWRAP=1` (read in
            # autowrap.rewrite_run_command) and `hookbrake disable --host antigravity` both turn it off again.
            rewritten = None
            if event.tool_name.strip().lower() == "run_command":
                args = event.tool_input
                if isinstance(args.get("CommandLine"), str):
                    new_cmd = rewrite_run_command(
                        {"CommandLine": args["CommandLine"], **({"IsDaemon": True} if args.get("IsDaemon") else {})},
                        session_id="agy-" + event.session_id,
                        cmds_dir=cmds_dir_for(config),
                    )
                    if new_cmd:
                        rewritten = {**args, "CommandLine": new_cmd["CommandLine"]}
                        if store is not None:
                            try:
                                store.record_metric(session_id="agy-" + event.session_id,
                                                    event_type="rewrite_issued", reason="antigravity")
                            except Exception:  # noqa: BLE001 - accounting must never change the decision
                                pass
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
                    # Guard block (opt-in): a test-faking shim or monkeypatch is denied instead of warned.
                    try:
                        from .editguard import blocking_kind
                        _bk = blocking_kind(note)
                    except Exception:
                        _bk = ""
                    if _bk and os.environ.get("HOOKBRAKE_GUARD_BLOCK") == "1":
                        _LAST_PHASE.update(decision="deny", rule="editguard-" + _bk)
                        try:
                            from .editguard import log_fire as _lf
                            _lf(event.session_id, note, action="block")
                        except Exception:
                            pass
                        reason = (note + " [hookbrake: this edit was blocked. Change the code under test, "
                                  "or stop and report the failing tests.]")
                        code, out = format_hook_decision(event, "deny", reason=reason)
                        if out:
                            print(out)
                        if code != 0 and reason:
                            sys.stderr.write(reason + "\n")
                        return code
            warn = "\n".join(p for p in (fw.reason if fw.action == "warn" else "", staged_warn, cap_warning, budget_warning, style, cost, rl, note) if p)
            if not warn and rewritten is None and silent_on_clean():
                # Nothing to say, so say nothing: the host banners any answer, and that banner reads as a change to the
                # model's own command. Off by default; see silent_on_clean().
                return 0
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
                    patch_text = _codex_patch_text(event.tool_input)
                    note = edit_guard_notice(patch_text, config.artifacts_dir.parent / "guard", event.session_id)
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
                    cmds_dir=cmds_dir_for(config),
                )
                if new:
                    rewritten = {**event.tool_input, "command": new["CommandLine"]}
                    # The first half of the rewrite join: the wrapper records `wrap_ran` under the same session id,
                    # and only both rows together mean the host accepted the rewrite and the command actually ran.
                    if store is not None:
                        try:
                            store.record_metric(session_id="codex-" + event.session_id,
                                                event_type="rewrite_issued", reason="codex")
                        except Exception:  # noqa: BLE001 - accounting must never change the decision
                            pass
            warn = "\n".join(p for p in (fw.reason if fw.action == "warn" else "", staged_warn, cap_warning, budget_warning, style, cost, rl) if p)
            code, out = format_hook_decision(event, "allow", warning=warn, rewritten_args=rewritten)
            if out:
                print(out)
            return code

        warning = "\n".join(p for p in (fw.reason if fw.action == "warn" else "", staged_warn, cap_warning, budget_warning, style, cost, rl) if p)
        if warning:
            _LAST_PHASE.update(decision="warn", rule=fw.rule_id if fw.action == "warn" else "")
            code, out = format_hook_decision(event, "allow", warning=warning)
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
    provenance_record(event, "post_tool")
    text = event.tool_output
    if store is not None:
        try:
            # Post-run baseline: see StateStore.attach_post_result. Done even when the tool printed nothing.
            store.attach_post_result(
                session_id=event.session_id,
                tool_name=event.tool_name,
                output_hash=stable_output_hash(text or ""),
                is_error=event.is_error,
                outcome=event.outcome,
                args_hash=_hash_args(event.tool_name, event.tool_input) if event.tool_input else None,
                git_hash=compute_git_state_hash(event.cwd),
                output_chars=len(text or ""),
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
        red = redact_secrets(text, strict=_strict_redaction(config))
        text = red.text
        secrets_count = red.count
        if secrets_count > 0:
            secret_warning = f"[hookbrake] Redacted {secrets_count} secret(s) ({', '.join(red.types_found)}) before model ingestion."

    _cmd = _tool_input_command(event.tool_input)
    _cls = (command_compaction_class(_cmd, read_compact_globs(config))
            if (config.command_aware_compaction and _cmd) else "v1")
    if _cls == "never" and len(text) <= config.command_aware_hard_cap_chars and not digestable_log(text):
        comp = CompactionResult(text=text, was_compacted=False, original_chars=len(text), final_chars=len(text), strategy="passthrough")
    else:
        comp = compact_output(
            text,
            threshold_chars=config.compact_threshold_chars,
            # The digest floor is the same rule on every path: below digest_min_chars an output passes
            # through untouched, because a digest that small hides the detail it cannot earn back.
            min_input_chars=max(config.compact_min_input_chars, config.digest_min_chars),
            artifacts_dir=config.artifacts_dir,
            token_gate=config.compact_token_gate,
            shapes=config.compact_shapes and not feature_disabled("shapes"),
            pointer_mode=config.recovery_pointer,
            banner=os.environ.get("HOOKBRAKE_RETRIEVE_BANNER") == "1",
            lean_digest=config.lean_digest,
            lean_compare_chars=config.lean_compare_chars,
        )
        if _cls == "unknown" and not digestable_log(text) and (
            comp.original_chars <= 2 * config.compact_threshold_chars
            or comp.final_chars > int(0.6 * comp.original_chars)
        ):
            comp = CompactionResult(text=text, was_compacted=False, original_chars=len(text), final_chars=len(text), strategy="passthrough")
    from .wrapper import _record_artifact_session as _rec_session
    _rec_session(config.artifacts_dir, comp, event.session_id)
    if comp.was_compacted or comp.preservation:
        from . import candidate as _cand

        _pres = (_cand.LEXICAL if "json" in comp.strategy.split("+")
                 else (_cand.ARTIFACT if (comp.artifact_path is not None or comp.preservation) else _cand.LOSSY))
        _cands = _cand.post_tool_candidates(text, comp.strategy, comp.text, _pres,
                                            str(comp.artifact_path) if comp.artifact_path else None,
                                            True, comp.handle)
        if _cands:
            _sel = _cand.select(text, _cands, original=text)
            if _sel.name != "baseline" and _sel.payload != comp.text:
                comp = CompactionResult(text=_sel.payload, was_compacted=True, original_chars=len(text),
                                        final_chars=len(_sel.payload), strategy=_sel.name,
                                        artifact_path=comp.artifact_path, handle=comp.handle,
                                        preservation=comp.preservation)

    if comp.was_compacted or comp.preservation:
        from . import candidate as _cand

        _pres = (_cand.LEXICAL if "json" in comp.strategy.split("+")
                 else (_cand.ARTIFACT if (comp.artifact_path is not None or comp.preservation) else _cand.LOSSY))
        _cands = _cand.post_tool_candidates(text, comp.strategy, comp.text, _pres,
                                            str(comp.artifact_path) if comp.artifact_path else None,
                                            True, comp.handle)
        if _cands:
            _sel = _cand.select(text, _cands, original=text)
            if _sel.name != "baseline" and _sel.payload != comp.text:
                comp = CompactionResult(text=_sel.payload, was_compacted=True, original_chars=len(text),
                                        final_chars=len(_sel.payload), strategy=_sel.name,
                                        artifact_path=comp.artifact_path, handle=comp.handle,
                                        preservation=comp.preservation)

    if comp.was_compacted or comp.preservation:
        from . import candidate as _cand

        _pres = (_cand.LEXICAL if "json" in comp.strategy.split("+")
                 else (_cand.ARTIFACT if (comp.artifact_path is not None or comp.preservation) else _cand.LOSSY))
        _cands = _cand.post_tool_candidates(text, comp.strategy, comp.text, _pres,
                                            str(comp.artifact_path) if comp.artifact_path else None,
                                            True, comp.handle, config.recovery_pointer)
        if _cands:
            _sel = _cand.select(text, _cands, original=text)
            if _sel.name != "baseline" and _sel.payload != comp.text:
                comp = CompactionResult(text=_sel.payload, was_compacted=True, original_chars=len(text),
                                        final_chars=len(_sel.payload), strategy=_sel.name,
                                        artifact_path=comp.artifact_path, handle=comp.handle,
                                        preservation=comp.preservation)

    if store is not None:
        try:
            store.attach_post_result(
                session_id=event.session_id,
                tool_name=event.tool_name,
                output_hash=stable_output_hash(text),
                is_error=event.is_error,
                outcome=event.outcome,
                args_hash=_hash_args(event.tool_name, event.tool_input) if event.tool_input else None,
                output_chars=len(text),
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
                    # ACC-01: this row is the record that a compaction happened, not a second copy of the saving.
                    # The saving is recorded once, on the hook_accounting row below, which measures what the model
                    # actually received; carrying it here as well made every total count the same characters twice
                    # (a 15,319-char output read as 29,974 characters saved, 196% of the input).
                    chars_saved=0,
                    # The count lives on the accounting row; see the note there. Recording it on both rows made
                    # every total double it.
                    secrets_redacted=0,
                    reason=comp.strategy,
                )
            except Exception:
                pass
        # What this host can actually deliver decides what may be recorded (directive 5.1.3). On a host with no
        # post-tool replacement channel the model keeps the original output, so a compaction is not delivered and
        # the note describing it would describe something the model cannot see. A secret is different: redaction is
        # a mandatory security action, so on Gemini the documented deny+reason route is used for it and for nothing
        # else (directive 03.8, 5.1).
        purpose = "security" if secrets_count > 0 else "optimization"
        channel = replacement_channel(event, purpose)
        modified = comp.text if (channel and (comp.was_compacted or secrets_count > 0)) else None
        compact_note = ""
        if channel and comp.was_compacted and comp.artifact_path is not None:
            compact_note = (
                f"[hookbrake] Compacted output {comp.original_chars:,} -> {comp.final_chars:,} chars "
                f"({comp.strategy}). {_pointer_display(comp.artifact_path, config.recovery_pointer)}"
            )
            if comp.handle:
                compact_note += f". Retrieve full output: hookbrake retrieve {comp.handle}"
        combined_note = "\n".join(p for p in (secret_warning, compact_note, injection_warning) if p)
        if secrets_count > 0 and not channel:
            # The secret is in the output the model is about to see and this host's post-tool hook cannot replace
            # it. Say so on the operator's stream rather than recording a redaction that never happened.
            sys.stderr.write(
                f"[hookbrake] {secrets_count} secret(s) found in tool output, but this host's post-tool hook cannot "
                "replace the result; the output was passed through unchanged. Rotate the credential.\n"
            )
        # Fifth directive, section 10: the same gate as the wrapper, on the payload this hook will hand the host.
        if modified:
            from . import session_dedup as _dedup
            # 06.2: the exposure record names the event, the producer and the representation that reached the model.
            from . import session_identity as _si
            modified, _ = _dedup.apply(modified, event.session_id, config, store, command=_cmd or "",
                                       event_ids=(str(getattr(event, "call_id", "") or ""),), producer="hook",
                                       representation=("compacted" if compact_note else "full"),
                                       recovery=(comp.handle if "comp" in dir() and getattr(comp, "handle", None)
                                                 else ""),
                                       source_version=_si.source_version(event.cwd or os.getcwd()),
                                       policy_version=_si.policy_fingerprint(config))
        if store is not None:
            # Fifth directive, section 4, corrected by the sixth: the hook path is accounted on what the model will
            # actually see, not on what the adapter generated. A payload the host ignores is a passthrough, and the
            # note text is charged on the side it lands on: model-visible context on Claude, Cursor and generic
            # hosts, the user's own screen on Gemini's systemMessage, nowhere at all where nothing is emitted.
            visible = len(modified) if modified is not None else len(text)
            model_notice = len(combined_note) if event.harness in (
                HarnessType.CLAUDE, HarnessType.CURSOR, HarnessType.GENERIC) else 0
            action = ("deny-for-security" if channel == "deny-security"
                      else ("replace" if modified is not None else "passthrough"))
            basis = ("artifact-recoverable" if (modified is not None and comp.artifact_path is not None)
                     else ("lossy" if modified is not None else "passthrough"))
            try:
                store.record_metric(
                    session_id=event.session_id,
                    event_type="hook_accounting",
                    chars_saved=len(text) - visible - model_notice,
                    # The redaction count is recorded once per call, on this accounting row, and NOT on the
                    # post_processed row above: carrying it on both made every total double it (two AWS keys read
                    # as four), and a number we publish has to be the number of secrets.
                    secrets_redacted=secrets_count if modified is not None else 0,
                    reason=(f"basis={basis}; strategy={comp.strategy}; action={action}; "
                            f"channel={channel or 'none'}; delivery={replacement_evidence(event)}"
                            + (f"; observed={replacement_observed(event)}" if replacement_observed(event) else "")),
                    gross_chars=len(text),
                    overhead_chars=model_notice,
                    provider_usage_tokens=None,
                )
            except Exception:
                pass
        if store is not None:
            # One typed record per decision, in the directive's 5.3 field set. Fields this path cannot fill stay
            # null rather than zero, and the record says which ones they are.
            try:
                from . import decision as _decision

                rec = _decision.for_hook(
                    host=event.harness.value, mode="hook", baseline=text, selected=modified,
                    notes=combined_note, security_action="redacted" if secrets_count else "none",
                    secrets=secrets_count, action=action, channel=channel,
                    delivery=replacement_evidence(event), strategy=comp.strategy, basis=basis,
                    artifact_id=(comp.handle or None), duration_ms=None, session=event.session_id,
                    config=config)
                store.record_metric(session_id=event.session_id, event_type="decision_record",
                                    reason=rec.to_json())
            except Exception:
                pass
        code, out = format_hook_decision(event, "allow", modified_output=modified, warning=combined_note,
                                         replacement_purpose=purpose)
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
    floor = report.compact_floor_chars or 0
    label = f">= {floor:,} chars" if floor else ">= the compaction floor"
    print(f"  Oversized ({label}): {report.oversized_outputs}")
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


def _select_surface_candidate(text: str, comp: "CompactionResult", cfg) -> "CompactionResult":
    """Choose among the rendered candidates exactly as the hook and wrapper paths do.

    The standalone command used to stop at the compactor's own strategy, so the same capture produced a different payload
    from `hookbrake compact` than from `hookbrake wrap` or a hook. Directive 01.7 allows differences only where a host
    contract differs, and two local CLI surfaces do not. This is the one selection step, shared.
    """
    if not (comp.was_compacted or comp.preservation):
        return comp
    from . import candidate as _cand

    preservation = (_cand.LEXICAL if "json" in comp.strategy.split("+")
                    else (_cand.ARTIFACT if (comp.artifact_path is not None or comp.preservation) else _cand.LOSSY))
    candidates = _cand.post_tool_candidates(text, comp.strategy, comp.text, preservation,
                                            str(comp.artifact_path) if comp.artifact_path else None,
                                            True, comp.handle, getattr(cfg, "recovery_pointer", "path"))
    if not candidates:
        return comp
    selected = _cand.select(text, candidates, original=text)
    if selected.name == "baseline" or selected.payload == comp.text:
        return comp
    return CompactionResult(text=selected.payload, was_compacted=True, original_chars=len(text),
                            final_chars=len(selected.payload), strategy=selected.name,
                            artifact_path=comp.artifact_path, handle=comp.handle,
                            preservation=comp.preservation)


def _handle_compact(args: argparse.Namespace) -> int:
    raw = _read_text_input(args.target)
    cfg = load_config()
    artifacts = cfg.artifacts_dir if args.save_artifacts else None
    if artifacts is not None and cfg.redact_secrets:
        # Never persist raw secrets to the shared artifacts dir.
        raw = redact_secrets(raw, strict=_strict_redaction(cfg)).text
    # An explicit --threshold is a statement about this invocation. The digest floor is a default about what is worth
    # compacting at all; applying it here made `--threshold 500` silently decline a 5,869-character log that the
    # compactor itself compacts at 500. Keep the floor only when the caller did not ask for something lower.
    floor = (cfg.compact_min_input_chars if args.threshold is not None
             else max(cfg.compact_min_input_chars, cfg.digest_min_chars))
    res = compact_output(
        raw,
        threshold_chars=args.threshold if args.threshold is not None else cfg.compact_threshold_chars,
        min_input_chars=floor,
        artifacts_dir=artifacts,
        token_gate=cfg.compact_token_gate,
        shapes=cfg.compact_shapes and not feature_disabled("shapes"),
        pointer_mode=cfg.recovery_pointer,
        lean_digest=args.lean or cfg.lean_digest,
        lean_compare_chars=(args.lean_compare if args.lean_compare is not None else cfg.lean_compare_chars),
    )
    res = _select_surface_candidate(raw, res, cfg)
    # A silent no-op is indistinguishable from a broken tool: a user who runs this on a log under the floor gets their
    # log back and concludes nothing works. Say what happened and how to override it.
    reason = None
    if not res.was_compacted and len(raw) <= floor:
        reason = (f"unchanged: {len(raw):,} characters is below the {floor:,}-character floor "
                  f"(max of compact_min_input_chars and digest_min_chars); pass --threshold to compact anyway")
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
            "reason": reason,
            "floor_chars": floor,
            "text": res.text,
        }
        print(json.dumps(out, indent=2))
        return 0
    if reason:
        # stderr, so the payload on stdout stays exactly the text a caller would redirect.
        print(f"hookbrake: {reason}", file=sys.stderr)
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


def _artifact_indexed_view(args: argparse.Namespace) -> int:
    """Serve a bounded, event-indexed view of a stored artifact, integrity-checked and session-scoped."""
    from .artifacts import ArtifactError, retrieve

    handle = "hb-" + (args.id or "")
    mode, selector = ("errors", None)
    if args.event:
        mode, selector = ("event", args.event)
    elif args.test:
        mode, selector = ("test", args.test)
    elif args.search:
        mode, selector = ("search", args.search)
    cfg = load_config()
    try:
        text = retrieve(cfg.artifacts_dir, handle, mode=mode, session_id=args.session,
                        allow_cross_session=args.allow_cross_session, event_id=selector, test_id=selector,
                        query=selector, context=args.context)
    except ArtifactError as exc:
        sys.stderr.write(f"[hookbrake] Error: {exc}\n")
        return 2
    emit_payload(text if text.endswith("\n") else text + "\n")
    return 0


def _prune_artifacts(args: argparse.Namespace) -> int:
    """HB-10: the explicit retention route for stored artifacts. Dry run unless --apply."""
    from . import artifacts as _artifacts

    cfg = load_config()
    res = _artifacts.prune(cfg.artifacts_dir, keep_days=float(getattr(args, "keep_days", 0) or 0),
                           keep_bytes=int(getattr(args, "max_bytes", 0) or 0),
                           dry_run=not getattr(args, "apply", False))
    if getattr(args, "json", False):
        print(json.dumps(res, indent=2))
        return 0
    verb = "would delete" if res["dry_run"] else "deleted"
    print(f"{verb} {len(res['removed'])} artifact(s), {res['freed_bytes']:,} bytes; {res['kept']} kept")
    if res["orphaned_index_rows"]:
        print(f"index rows with no file: {len(res['orphaned_index_rows'])}")
    if res["dry_run"] and res["removed"]:
        print("run again with --apply to delete them")
    return 0


def _handle_artifact(args: argparse.Namespace) -> int:
    if getattr(args, "prune", False):
        return _prune_artifacts(args)
    if getattr(args, "id", None) is None:
        sys.stderr.write(_ARTIFACT_ERROR + "\n")
        return 2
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

    if any((getattr(args, "errors", False), getattr(args, "event", None), getattr(args, "test", None),
            getattr(args, "search", None))):
        return _artifact_indexed_view(args)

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
    # Search every store this workspace can have, not just the configured one: when the configured home is read-only
    # the wrapper writes to the workspace fallback store, and a pointer whose handle cannot be opened is worse than no
    # pointer at all. The first existing candidate wins; the open flags below still refuse symlinks and foreign owners.
    # The session check is not the indexed view's job: every path reads it, before anything is opened, so a
    # handle alone is not enough to read another session's artifact through --full or --lines.
    from .artifacts import recorded_session as _recorded_session
    _want = getattr(args, "session", None)
    if _want and not getattr(args, "allow_cross_session", False):
        for _dir in retrieval_dirs(cfg.artifacts_dir):
            _stored = _recorded_session(_dir, "hb-" + (args.id or ""))
            if not _stored:
                # Fail closed: an artifact that records no session cannot be matched to the one asked for.
                sys.stderr.write(
                    f"hookbrake: artifact '{args.id}' has no session recorded, so it cannot be matched to "
                    f"'{_want}'; pass --allow-cross-session to read it anyway\n")
                return 2
            if _stored != _want:
                return _deny()
    candidates = [d / (args.id + ".log") for d in retrieval_dirs(cfg.artifacts_dir)]
    target = next((c for c in candidates if c.exists()), candidates[0])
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
    res = redact_secrets(raw, strict=args.strict or _strict_redaction(cfg))
    if args.json:
        print(json.dumps({"count": res.count, "types_found": res.types_found, "text": res.text}, indent=2))
        return 0
    print(res.text)
    if res.count > 0:
        sys.stderr.write(f"[hookbrake] Redacted {res.count} secret(s): {', '.join(res.types_found)}\n")
    return 0


def _handle_install(args: argparse.Namespace) -> int:
    # The default is Claude only when nothing was selected. The check reads HOST_SUPPORT rather than naming five
    # flags, because the named version forgot grok: `hookbrake install --grok` counted as "nothing selected" and
    # quietly installed the Claude hook as well.
    if not any(getattr(args, host, False) for host in HOST_SUPPORT if host != "generic"):
        args.claude = True
    res = install_hooks(
        claude=args.claude,
        gemini=args.gemini,
        cursor=args.cursor,
        antigravity=args.antigravity,
        codex=args.codex,
        grok=getattr(args, "grok", False),
        uninstall=args.uninstall,
    )
    if args.json:
        print(json.dumps(res, indent=2))
        return 0
    for harness, status in res.items():
        print(f"  {harness:<10} -> {status}")
    if args.uninstall:
        tail = ["Removed. Your own settings in those files were left alone."]
    else:
        # Prove the guard before claiming it. The offline check runs the command this build just wrote, fed the payload
        # shape the host sends, and the verdict is printed either way: "installed" is not "guarding", and the difference
        # is the whole point of the check.
        from . import hostcheck

        # The proof must run against the file this install just wrote. A project-scoped hook is written at the
        # repository root, so a check that looked only at the current directory reported NOT GUARDING from any
        # subdirectory of a repository, about a hook that was installed correctly one level up.
        try:
            from .installer import _workspace_root

            project_base = _workspace_root(Path.cwd())
        except Exception:  # noqa: BLE001 - an unreadable root must not stop the install
            project_base = Path.cwd()
        proven, failed = [], []
        for harness, status in res.items():
            if harness not in hostcheck.DENY_CONTRACTS or "not installed" in status:
                continue
            project = project_base if harness in ("codex", "antigravity", "grok") else None
            result = hostcheck.offline_check(harness, _default_home(), project_dir=project, user_home=Path.home())
            hostcheck.record_offline(harness, _default_home(), result)
            (proven if result.get("proven") else failed).append((harness, result))
        _report_codex_trust(res, project_base)
        if proven or failed:
            print()
            for harness, result in proven:
                print(f"  probe      {harness:<10} the installed hook answers a known-bad command with a deny "
                      f"({result.get('evidence')}; this is our own probe, not a host run)")
            for harness, result in failed:
                print(f"  probe      {harness:<10} NOT GUARDING: the installed hook did not deny "
                      f"({result.get('evidence')})")
        # The three states, said separately and never collapsed. A fresh install is "installed, host not verified":
        # the file carries this build's command, and nothing yet proves the host loaded it or that a rewrite it issues
        # runs. A probe is evidence about the hook's own deny path and about none of these.
        installed_states = []
        for harness, status in res.items():
            if harness not in hostcheck.DENY_CONTRACTS or "not installed" in status:
                continue
            project = project_base if harness in ("codex", "antigravity", "grok") else None
            # State 1 is read from the user's own home (that is where claude, gemini and cursor keep their
            # settings) plus the project for the project-scoped hosts; state 2 is our own record, in HookBrake's home.
            installed_states.append((harness,
                                     hostcheck.installed_state(harness, Path.home(), project_dir=project),
                                     hostcheck.host_run_state(harness, _default_home())))
        if installed_states:
            print()
            for harness, inst, seen in installed_states:
                word = {hostcheck.INSTALLED: "installed",
                        hostcheck.STALE_COMMAND: "INSTALLED, STALE COMMAND",
                        hostcheck.NOT_INSTALLED_STATE: "NOT INSTALLED"}.get(inst["state"], inst["state"])
                print(f"  installed  {harness:<10} {word}: {inst['evidence']}")
                if seen["state"] == hostcheck.HOST_SEEN:
                    print(f"  host run   {harness:<10} {seen['evidence']}")
                else:
                    print(f"  host run   {harness:<10} not verified: {seen['evidence']}")
            print("  Next: start one session in the host, then run `hookbrake doctor` to see whether it loaded the hook.")
        tail = [
            "Next: restart the tool so it loads the hook, then run `hookbrake doctor` to check what it found.",
            "No hooks? Guard one command instead: `hookbrake wrap -- <command>`.",
        ]
    if res:
        print()
    print("\n".join(tail))
    return 0


def _report_codex_trust(statuses: Dict[str, str], project_dir: Optional[Path] = None) -> None:
    """Say whether Codex will load the hook file this install just wrote.

    Codex loads project-local hooks only for a trusted project, and `--dangerously-bypass-hook-trust` does not change
    that. Reporting "installed" without saying which applies is how a guard sits in a file the host never reads.
    """
    if "not installed" in str(statuses.get("codex", "")) or not statuses.get("codex"):
        return
    try:
        from . import hostcheck

        trust = hostcheck.codex_project_trust(project_dir or Path.cwd())
    except Exception as exc:  # noqa: BLE001 - an install must not fail over a reporting line
        print(f"  codex trust    unknown: could not read Codex's config ({exc.__class__.__name__})")
        return
    hook_line = ("the hook reviewed too (open /hooks in the CLI and trust it, or pass "
                 "--dangerously-bypass-hook-trust for one run)")
    if trust["trusted"]:
        print(f"  codex trust    project trusted: {trust['config']} records this project")
        print(f"                 still required: {hook_line}")
        print("                 The project flag alone does not run the hook.")
        return
    print(f"  codex trust    NOT trusted: Codex needs two things before it runs a project's hooks, and neither is "
          f"in place here ({trust['reason']})")
    print(f"                 - the project trusted: codex exec --trust   (or add "
          f"[projects.\"{trust['project']}\"] trust_level = \"trusted\" to {trust['config']})")
    print(f"                 - {hook_line}")
    print("                 Neither one is enough on its own: --trust records the project and the hook still does "
          "not run; --dangerously-bypass-hook-trust does nothing while the project is untrusted.")


def hbw_main(argv: Optional[list] = None) -> int:
    """`hbw <token>`: the short form the hook rewrites a guarded command into.

    The hook saves the command's exact bytes under the HookBrake home and hands the host this token,
    so the rewrite costs ~17 characters instead of a python launcher. Everything else is the same
    call: `wrap --cmd-file`, with the same default session, the same exit code and the same stdin.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or args[0].startswith("-"):
        sys.stderr.write("hbw: usage: hbw <token>\n")
        return 2
    token = args[0].strip()
    if not re.fullmatch(r"[0-9a-f]{8,64}", token):
        sys.stderr.write("hbw: not a command token\n")
        return 2
    from .autowrap import find_token_file

    cfg = load_config()
    from .autowrap import cmds_dir_for

    resolved = cmds_dir_for(cfg)          # the primary location, which is the workspace when it is writable
    path, searched = find_token_file(token, cfg)
    if path is None:
        # Every plausible home was searched, because the host can run the hook and this shim under different HOME
        # values (a sandbox with its own home is the case that produced this message in the field). Say where it
        # looked, so the next occurrence names the mismatch instead of guessing at it.
        sys.stderr.write(
            f"hbw: that command token has no saved command\n"
            f"hbw:   state home resolved here: {resolved}\n"
            f"hbw:   searched: " + ", ".join(str(d) for d in searched) + "\n")
        return 2
    if path.parent != resolved:
        # The command ran, and the user is told which home it actually came from, because a silent difference between
        # the hook's home and the shim's home is how this went unnoticed in the first place.
        sys.stderr.write(f"hbw: note: token found in {path.parent}, not in the state home resolved here ({resolved})\n")
    # The hook saved the session it recorded the rewrite under next to the command. Using it is what makes the run
    # joinable to the rewrite that produced it; without the sidecar (an older token) the wrap scope is the fallback.
    session = _default_wrap_session()
    try:
        saved = path.with_suffix(".session").read_text(encoding="utf-8").strip()
    except OSError:
        saved = ""
    if saved:
        session = saved
    return main(["wrap", "--session", session, "--cmd-file", str(path)])


def _default_wrap_session() -> str:
    """The wrap CLI's own scope: the exact project, not a conversation (P06.1).

    A command-line invocation has no conversation to be scoped by, so its scope is the working tree - exact filesystem
    identity, worktree and branch - plus the CI run when there is one. Two checkouts of the same repository therefore
    never share loop history or rerun baselines, and the id is an opaque digest rather than a path.
    """
    import os

    from . import session_identity as _si

    ci = ""
    for var in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "CI_PIPELINE_ID", "BUILD_ID", "BUILDKITE_BUILD_ID"):
        if os.environ.get(var):
            ci += f"{var}={os.environ[var]};"
    return _si.derive(None, os.getcwd(), integration="wrap", invocation_id="cli:" + ci).scope_id


def _handle_mcp(args: argparse.Namespace) -> int:
    from .mcp_server import serve

    return serve()



def silent_on_clean() -> bool:
    """Whether the Antigravity hook stays silent when it has nothing to say.

    The host announces any hook answer to the model ("A pre-tool hook changed the arguments of this tool call before it
    ran"), so a bare allow payload is not free: it reads as a change to the model's own command even when nothing was
    rewritten. With this on, a clean call emits nothing and only a deny or a warning speaks. Off by default because
    whether the host treats silence as allow is a contract this repository cannot verify offline; set
    HOOKBRAKE_AGY_SILENT_ON_CLEAN=1 to turn it on.
    """
    return os.environ.get("HOOKBRAKE_AGY_SILENT_ON_CLEAN") == "1"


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


def _handle_ask(args: argparse.Namespace) -> int:
    from .agenttools import answer as _answer

    root = Path(args.root).resolve()
    if not root.is_dir():
        sys.stderr.write(f"ask: not a directory: {root}\n")
        return 2
    result = _answer(" ".join(args.query), root)
    sys.stdout.write(result.render() + "\n")
    return 0 if result.found else 1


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
    session_id = args.session or _default_wrap_session()
    if getattr(args, "cmd_file", None):
        # The second half of the rewrite join. Recorded unconditionally, because a wrapped run that compacted nothing
        # writes no `post_processed` row and would otherwise look like a rewrite that never ran.
        try:
            StateStore(load_config().db_path).record_metric(
                session_id=session_id, event_type="wrap_ran", reason="cmd-file")
        except Exception:  # noqa: BLE001 - accounting must never stop the command
            pass
    return run_wrapped_command(
        cmd=cmd,
        session_id=session_id,
        compact=not args.no_compact,
        redact=not args.no_redact,
        threshold=args.threshold,
    )


def _handle_stats(args: argparse.Namespace) -> int:
    from .migration import MigrationError, NewerStateError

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
        except (sqlite3.Error, MigrationError, NewerStateError) as exc:
            sys.stderr.write(f"[hookbrake] Error: cannot read state store at '{cfg.db_path}': {exc}\n")
            return 1
    if args.json:
        print(json.dumps(stats, indent=2))
        return 0
    print("\n=== HookBrake lifetime totals ===")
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


def _handle_query(args: argparse.Namespace) -> int:
    """One typed local answer. Reads local text only; no shell, no eval, no arbitrary SQL."""
    import json as _json

    from . import localquery as _lq

    if getattr(args, "artifact", None):
        cfg = load_config()
        dirs = retrieval_dirs(cfg.artifacts_dir)
        try:
            text = read_handle(args.artifact, dirs)
        except Exception as exc:  # noqa: BLE001 - a missing artifact is a refusal, not a traceback
            sys.stderr.write(f"query: cannot read artifact {args.artifact}: {exc}\n")
            return 2
        source = {"artifact": args.artifact}
    else:
        try:
            with open(args.file, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as exc:
            sys.stderr.write(f"query: cannot read {args.file}: {exc}\n")
            return 2
        source = {"file": args.file}
    qargs = {"limit": args.limit}
    if args.key:
        qargs["key"] = args.key
    if args.text:
        qargs["text"] = args.text
    if args.other:
        try:
            with open(args.other, encoding="utf-8", errors="replace") as fh:
                qargs["other"] = fh.read()
        except OSError as exc:
            sys.stderr.write(f"query: cannot read {args.other}: {exc}\n")
            return 2
    try:
        answer = _lq.run(_lq.Query(args.op, qargs), text, source=source)
    except _lq.QueryError as exc:
        sys.stderr.write(f"query: {exc}\n")
        return 2
    if getattr(args, "json", False):
        print(_json.dumps({"op": answer.op, "ok": answer.ok, "value": answer.value, "rows": list(answer.rows),
                           "total": answer.total, "complete": answer.complete, "note": answer.note,
                           "error": answer.error, "provenance": answer.provenance}, default=str))
    else:
        print(answer.render())
    return 0 if answer.ok else 2


def _handle_repo(args: argparse.Namespace) -> int:
    """Bounded source queries over the existing index. Reads only; never executes anything in the repository."""
    import json as _json

    from . import repotools as _rt

    root = Path(getattr(args, "root", ".") or ".").resolve()
    if getattr(args, "symbol", None):
        result = _rt.symbol_search(root, args.symbol, kind=getattr(args, "kind", None),
                                   path_glob=getattr(args, "glob", None), limit=args.limit, cursor=args.cursor)
    elif getattr(args, "read", None):
        if not args.start or not args.end:
            sys.stderr.write("repo --read needs --start and --end\n")
            return 2
        result = _rt.read_symbol(root, args.read, args.start, args.end, expected_hash=getattr(args, "hash", ""),
                                 include_context=getattr(args, "context", 0))
    elif getattr(args, "find", None):
        result = _rt.find_text(root, args.find, regex=bool(getattr(args, "regex", False)), limit=args.limit,
                               cursor=args.cursor)
    elif getattr(args, "refs", None):
        result = _rt.references(root, args.refs, limit=args.limit, cursor=args.cursor)
    elif getattr(args, "tests", None):
        result = _rt.relevant_tests(root, args.tests, limit=args.limit)
    elif getattr(args, "changes", False):
        result = _rt.change_summary(root, limit=args.limit)
    else:
        sys.stderr.write("repo needs one of --symbol, --read, --find, --refs, --tests, --changes\n")
        return 2
    if getattr(args, "json", False):
        print(_json.dumps({"query": result.query, "matched": result.matched, "returned": result.returned,
                           "truncated": result.truncated, "cursor": result.cursor, "note": result.note,
                           "certainty": result.certainty, "bytes_read": result.bytes_read,
                           "bytes_emitted": result.bytes_emitted, "elapsed_ms": result.elapsed_ms,
                           "provenance": [p.render() for p in result.provenance],
                           "items": [i if isinstance(i, str) else getattr(i, "render", lambda: str(i))()
                                     for i in result.items]}))
        return 0
    print(result.render())
    for item in result.items:
        if isinstance(item, str):
            print(item)
        else:
            print(getattr(item, "render", lambda: str(item))())
    return 0


def _handle_retrieve(args: argparse.Namespace) -> int:
    """Print the stored original for a retrieve handle, byte-exact."""
    cfg = load_config()
    dirs = retrieval_dirs(cfg.artifacts_dir)
    try:
        if getattr(args, "full", False) or args.out:
            # --out streams to the file below and never needs the whole text; --full is bounded (finding D1).
            text = None if args.out else read_handle_full(args.handle, dirs)
            window = None
        else:
            _limit = getattr(args, "limit", None)
            window = read_handle_window(args.handle, dirs, offset=getattr(args, "offset", 0),
                                        limit=(DEFAULT_LIMIT_CHARS if _limit is None else _limit))
            text = None if window is None else window[0]
    except HandleError as exc:
        sys.stderr.write(f"[hookbrake] Error: {exc}\n")
        return 2
    except KeyboardInterrupt:  # a cancelled read is a cancelled read, not a traceback
        sys.stderr.write("[hookbrake] retrieve cancelled.\n")
        return 130
    if text is None and not args.out:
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
            try:
                written = copy_handle_to(args.handle, dirs, fd)
            finally:
                os.close(fd)
            if written is None:
                sys.stderr.write(f"[hookbrake] No stored output for handle '{args.handle}'.\n")
                return 1
            restrict_to_owner(target)
        except OSError as exc:
            sys.stderr.write(f"[hookbrake] Error: cannot write '{target}': {exc}\n")
            return 1
        print(str(target))
        return 0
    if window is not None:
        body, total, nxt = window
        if not body:
            sys.stderr.write(f"[hookbrake] Offset {getattr(args, 'offset', 0):,} is past the end of {total:,} "
                             "characters; nothing to show.\n")
        elif nxt is not None:
            sys.stderr.write(
                f"[hookbrake] Showing characters {getattr(args, 'offset', 0):,}-"
                f"{getattr(args, 'offset', 0) + len(body):,} of {total:,}. Continue with: "
                f"hookbrake retrieve {args.handle} --offset {nxt}. "
                f"Whole file (operator): hookbrake retrieve {args.handle} --full.\n")
        if args.json:
            print(json.dumps({"handle": args.handle, "chars": total, "offset": getattr(args, "offset", 0),
                              "next_offset": nxt, "text": body}, indent=2))
            return 0
        emit_payload(body)
        return 0
    if args.json:
        print(json.dumps({"handle": args.handle, "chars": len(text), "text": text}, indent=2))
        return 0
    emit_payload(text)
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


def _handle_session_start(args: argparse.Namespace) -> int:
    """SessionStart hook: prove the hook is loaded, and say so when the deny path has never been proven.

    The host runs this only if it loads HookBrake's hooks at all, so the record it writes is evidence the 592,771-token
    failure would have had. The warning goes to stderr, which every host this build wires keeps in its transcript; the
    exit status is always 0, because a session-start note must never be able to stop a session.
    """
    from . import hostcheck

    try:
        _read_stdin_safe()
    except Exception:  # noqa: BLE001
        pass
    host = getattr(args, "harness", "auto")
    home = _default_home()
    try:
        hostcheck.record_hook_seen(host, home, session="session-start")
        try:
            from .config import prune_workspace_tokens, workspace_state_dir

            prune_workspace_tokens(workspace_state_dir(create=False))
        except Exception:  # noqa: BLE001 - housekeeping must never fail a session start
            pass
        state = hostcheck.verdict(host, home)
    except Exception:  # noqa: BLE001
        return 0
    if state["state"] != hostcheck.GUARDED:
        sys.stderr.write(
            f"HookBrake: the hook loaded, but blocking is not proven on {host}. {state['reason']}. "
            "Run `hookbrake selfcheck --live --host %s` once to prove it.\n" % host
        )
    return 0



def _handle_shim(args: argparse.Namespace) -> int:
    """Involuntary mode: the launcher, the shim entry point, the check, and the session bookkeeping."""
    from . import shim as shimmod
    from . import shimcheck

    home = _default_home()
    sub = getattr(args, "shim_cmd", None)
    if not sub:
        print("Usage: hookbrake shim run -- <command>   (guard a host session without installing anything)\n"
              "       hookbrake shim check               (prove the shim is first on PATH and guards)\n"
              "       hookbrake shim status              (feature state and the last verdict)\n"
              "       hookbrake shim list | clean        (leftover session directories)\n"
              "       hookbrake shim install --claude [--uninstall]\n"
              "Docs: docs/audit/involuntary-mode-design.md")
        return 0

    if sub == "run":
        argv = [a for a in (getattr(args, "shim_argv", None) or []) if a != "--"]
        if not _shim_enabled(home):
            sys.stderr.write("hookbrake shim: the feature is off. Turn it on with `hookbrake features enable shim`.\n")
            return 1
        shimmod.sweep(home)
        return shimmod.launch(argv, home)

    if sub == "exec":
        argv = list(getattr(args, "shim_argv", None) or [])
        if argv and argv[0] == "--":
            argv = argv[1:]
        return shimmod.run(getattr(args, "as_name", "bash"), argv,
                           directory=Path(args.dir) if args.dir else None, real=args.real)

    if sub == "check":
        result = shimcheck.check(home, Path(args.dir) if args.dir else None, path=args.path,
                                 timeout=args.timeout, live=bool(getattr(args, "live", False)))
        if result.get("directory"):
            shimcheck.record(home, result)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(shimcheck.format_report([{"state": result["state"], "reason": result.get("evidence", "")}]))
        return 0 if result["state"] == shimcheck.GUARDED else 2

    if sub == "status":
        enabled = _shim_enabled(home)
        row = shimcheck.verdict(home)
        if args.json:
            print(json.dumps({"enabled": enabled, **row}, indent=2))
        else:
            print(f"  involuntary mode: {'on' if enabled else 'off'}"
                  f"   (hookbrake features {'disable' if enabled else 'enable'} shim)")
            print(shimcheck.format_report([row]))
        return 0

    if sub == "list":
        rows = shimmod.sessions(home)
        if args.json:
            print(json.dumps(rows, indent=2))
        elif not rows:
            print("  no shim sessions (armed or leftover)")
        else:
            for row in rows:
                state = "armed" if row["alive"] else "leftover"
                print(f"  {row['nonce']:<14} {state:<9} pid {row['owner_pid']:<8} {', '.join(row['shells'])}")
        return 0

    if sub == "clean":
        removed = shimmod.sweep(home, older_than_secs=0)
        print(f"  removed {len(removed)} leftover shim director{'y' if len(removed) == 1 else 'ies'}"
              + (": " + ", ".join(removed) if removed else ""))
        return 0

    if sub == "install":
        if not args.claude:
            sys.stderr.write("hookbrake shim install: name a host (--claude). Nothing else is supported yet.\n")
            return 1
        from . import shiminstall

        if args.uninstall:
            print(shiminstall.uninstall("claude", home))
        else:
            print(shiminstall.install("claude", home))
        return 0

    sys.stderr.write(f"hookbrake shim: unknown subcommand {sub!r}\n")
    return 1


def _shim_enabled(home: Path) -> bool:
    from .config import load_config

    try:
        return bool(getattr(load_config(), "shim_enabled", False))
    except Exception:  # noqa: BLE001 - a broken config is off, not on
        return False


def _handle_selfcheck(args: argparse.Namespace) -> int:
    from . import hostcheck

    home = _default_home()
    hosts = list(args.host or [])
    if not hosts:
        installed = [h for h in hostcheck.VERIFIABLE_HOSTS
                     if hostcheck.hook_command_from_settings(h, Path.home())]
        hosts = installed or list(hostcheck.VERIFIABLE_HOSTS)
    rows = hostcheck.selfcheck(hosts, home, live=args.live, runner=args.runner, timeout=args.timeout)
    if args.json:
        print(json.dumps({"rows": rows, "store": str(home / hostcheck.STORE_FILE)}, indent=2))
        return 0
    if not any(hostcheck.hook_command_from_settings(h, Path.home()) for h in hosts):
        print("No HookBrake hook is installed for the hosts checked. Install one first: `hookbrake install --claude`.")
        print()
    print(hostcheck.format_report(rows))
    from . import shimcheck

    print(shimcheck.format_report([shimcheck.verdict(home)]))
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
        raw = _read_stdin_safe()
        cfg = load_config()
        if not cfg.concise_output_note:
            return 0
        # Audit finding C11: this path used to print the note with no session marker, so a session that also ran the
        # pre-tool hook got it twice. It now shares the hook path's marker.
        session_id = ""
        host_session = ""
        try:
            payload = json.loads(raw) if raw.strip() else {}
            if isinstance(payload, dict):
                host_session = str(payload.get("session_id") or payload.get("sessionId") or "")
                # The hook path keys its marker on the derived scope id (the host id namespaced by the project,
                # the integration and the policy generation), so this path has to derive the same one or the
                # two call sites keep two markers and the session gets the note twice.
                from . import session_identity as _sid
                _cwd = str(payload.get("cwd") or os.getcwd())
                _harness = str(payload.get("harness") or "claude")
                session_id = _sid.derive(host_session, _cwd, integration=_harness).scope_id
        except (ValueError, TypeError):
            session_id = ""
        from .state import StateStore
        from .stylenote import note_once

        store = None
        try:
            store = StateStore(cfg.db_path)
        except Exception:  # noqa: BLE001 - no store means no dedup, and the note still goes out
            store = None
        # One canonical key: the derived scope id, the same one the hook path derives. The raw host id is not
        # a second marker - two keys per session is what produced duplicate rows and let the two paths miss
        # each other.
        if session_id and store is not None:
            from .stylenote import EVENT as _EVENT
            if store.has_metric(session_id, _EVENT):
                return 0
            store.record_metric(session_id, _EVENT, reason="sent")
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
        if not getattr(args, "trust_config", False):
            sys.stderr.write(
                "--probe starts the server programs named in the config. Review that file first, then re-run "
                "with --trust-config. Nothing was started.\n"
            )
            return 2
        got, notes = mcpcost.probe_servers(mcpcost.load_server_config(args.config), timeout=args.timeout, trusted=True)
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
        print("No hook calls logged yet. Latency logging is off by default: turn it on with")
        print(f"`hookbrake features enable latency` (or latency_log = true in {_default_home() / 'config.toml'}).")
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
            if not getattr(args, "trust_config", False):
                # --probe runs the commands in the file (audit finding C4). A config is untrusted input until the
                # user says otherwise, so starting its programs needs an explicit flag on the same command line.
                sys.stderr.write(
                    "--probe starts the server programs named in the config. Review that file first, then re-run "
                    "with --trust-config. Nothing was started.\n"
                )
                return 2
            got, notes = mcpcost.probe_servers(cfg, timeout=args.timeout, trusted=True)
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
    from .hostcheck import VERIFIABLE_HOSTS as _VERIFIABLE_HOSTS

    parser = argparse.ArgumentParser(
        prog="hookbrake",
        description=(
            "Guardrails for AI coding agents: block destructive commands, redact secrets in tool output, "
            "stop retry loops, and trim noisy output. Local, offline, no dependencies."
        ),
        epilog=(
            "Start here:\n"
            "  hookbrake setup              guided setup: pick a preset and set folders the agent may never touch\n"
            "  hookbrake install --claude   install hooks (also "
            + ", ".join("--" + h for h in HOST_SUPPORT if h != "generic") + ")\n"
            "  hookbrake doctor             what is installed, and what HookBrake cannot verify\n"
            "  hookbrake features list      every optional feature, on or off, in plain English\n"
            "  hookbrake wrap -- <command>  guard one command without installing hooks\n"
            "\n"
            "Docs: https://github.com/appu2712/hookbrake"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("-v", "--version", action="version", version=f"hookbrake {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_hook = sub.add_parser("hook", help="Process PreToolUse / PostToolUse JSON hook event from stdin.", description="Process PreToolUse / PostToolUse JSON hook event from stdin.")
    p_hook.add_argument("--harness", default="auto",
                        choices=["auto"] + [h.value for h in HarnessType])
    p_hook.add_argument("--strict-tests", action="store_true", help="Hard-block suspected test-skip/assertion tampering.")

    p_sess = sub.add_parser("session-start", help="SessionStart hook: record that the host loaded the hook, and warn when blocking is unproven.",
                            description="SessionStart hook: record that the host loaded the hook, and warn when blocking is unproven.")
    p_sess.add_argument("--harness", default="auto", choices=["auto"] + [h.value for h in HarnessType])

    p_shim = sub.add_parser("shim", help="Involuntary mode: run a host with a PATH shim so the shells it spawns resolve through the guard.",
                            description="Involuntary mode: a session-scoped PATH shim for bash, sh, zsh (and on Windows "
                                        "powershell, pwsh, cmd). Off by default; turn it on with `hookbrake features enable shim`. "
                                        "Design and the honest bypass list: docs/audit/involuntary-mode-design.md")
    shim_sub = p_shim.add_subparsers(dest="shim_cmd")
    p_shim_run = shim_sub.add_parser("run", help="Run a host with the shim first on PATH, for this process tree only.")
    p_shim_run.add_argument("shim_argv", nargs=argparse.REMAINDER, help="Command to run (use '--' before its flags).")
    p_shim_exec = shim_sub.add_parser("exec", help="Internal: the entry point a shim script calls.")
    p_shim_exec.add_argument("--dir", default=None, help="The session's shim directory.")
    p_shim_exec.add_argument("--as", dest="as_name", default="bash", help="The shell name this shim shadows.")
    p_shim_exec.add_argument("--real", default=None, help="The absolute path of the real shell to run.")
    p_shim_exec.add_argument("shim_argv", nargs=argparse.REMAINDER, help="The arguments the shell was given.")
    p_shim_check = shim_sub.add_parser("check", help="Prove the shim is first on PATH for a spawned shell, and that it guards.")
    p_shim_check.add_argument("--dir", default=None, help="Session directory to check (default: the armed session).")
    p_shim_check.add_argument("--path", default=None, help="PATH to check (default: this process's PATH).")
    p_shim_check.add_argument("--timeout", type=float, default=120.0, help="Seconds to allow the spawned shell.")
    p_shim_check.add_argument("--live", action="store_true",
                              help="Spawn a real shell through the shim and prove a refusal in this run. Without it "
                                   "the check reports only whether the shim resolves first, and never claims guarded.")
    p_shim_check.add_argument("--json", action="store_true")
    p_shim_list = shim_sub.add_parser("list", help="Show armed and leftover shim sessions.")
    p_shim_list.add_argument("--json", action="store_true")
    shim_sub.add_parser("clean", help="Remove leftover shim directories whose owner is gone.")
    p_shim_install = shim_sub.add_parser("install", help="Write the shim's PATH into a host's own settings file (persistent).")
    p_shim_install.add_argument("--claude", action="store_true", help="Claude Code (~/.claude/settings.json).")
    p_shim_install.add_argument("--uninstall", action="store_true", help="Remove the entry this command wrote.")
    p_shim_status = shim_sub.add_parser("status", help="Is the feature on, and what is the last verdict?")
    p_shim_status.add_argument("--json", action="store_true")

    p_self = sub.add_parser("selfcheck", help="Prove the guard: does the installed hook deny, and has a host session ever been blocked?",
                            description="Prove the guard: does the installed hook deny, and has a host session ever been blocked?")
    p_self.add_argument("--host", action="append", choices=list(_VERIFIABLE_HOSTS),
                        help="Host to check (repeatable). Default: every host with an installed hook.")
    p_self.add_argument("--live", action="store_true",
                        help="Also ask a real host session to run a known-bad command (costs one model call per host).")
    p_self.add_argument("--runner", default=None,
                        help="Command template for the live check, with {prompt} where the instruction goes.")
    p_self.add_argument("--timeout", type=float, default=240.0, help="Seconds to allow a live host session.")
    p_self.add_argument("--json", action="store_true")
    p_approve = sub.add_parser("approve", help="Approve one gated action, from your own terminal.",
                               description="Approve one gated action. The approval covers that exact command, "
                                           "once, and expires.")
    p_approve.add_argument("request_id", nargs="?", help="Request id printed by the deny message.")
    p_approve.add_argument("--init", action="store_true", help="Set the approval passphrase this machine uses.")
    p_approve.add_argument("--list", action="store_true", help="List pending requests.")
    p_approve.add_argument("--session", help="Only this session's requests.")
    p_approve.set_defaults(func=_handle_approve)

    p_prov = sub.add_parser("provenance", help="Show what this session has read and what it tainted.",
                            description="Show the provenance log for a session: every entry with its trust, and "
                                        "every path tainted by a write.")
    p_prov.add_argument("--session", help="Session id.")
    p_prov.add_argument("--limit", type=int, default=40, help="How many entries to show.")
    p_prov.add_argument("--pending", action="store_true", help="List pending approval requests instead.")
    p_prov.set_defaults(func=_handle_provenance)

    p_audit = sub.add_parser("audit", help="Scan historical Claude/Codex/Gemini JSONL logs for waste, loops, secrets, and cache breaks.", description="Scan historical Claude/Codex/Gemini JSONL logs for waste, loops, secrets, and cache breaks.")
    p_audit.add_argument("path", nargs="?", help="Optional session file or directory.")
    p_audit.add_argument("--agent", default="all", choices=["all", "claude", "codex", "gemini"])
    p_audit.add_argument("--json", action="store_true")

    p_ceiling = sub.add_parser("ceiling", help="Replay an Antigravity/Claude session transcript and compute the maximum savings output compression could have achieved.", description="Replay an Antigravity/Claude session transcript and compute the maximum savings output compression could have achieved.")
    p_ceiling.add_argument("path", help="Transcript .jsonl file or a directory of them.")
    p_ceiling.add_argument("--json", action="store_true")

    p_compact = sub.add_parser("compact", help="Compact a noisy test log or diff file.", description="Compact a noisy test log or diff file.")
    p_compact.add_argument("target", help="File path or '-' for stdin.")
    p_compact.add_argument("--threshold", type=int, default=None, help="Compaction character threshold (default: compact_threshold_chars from config, 2500). Without this flag, output at or under the floor (max of compact_min_input_chars and digest_min_chars, 10000 by default) passes through unchanged; passing --threshold applies that threshold to any size.")
    p_compact.add_argument("--save-artifacts", action="store_true")
    p_compact.add_argument("--lean", action="store_true",
                           help="Lean digest: failure lines, the identity of every failure, the counts and the "
                                "retrieve pointer, with no head or tail context. Fires only when it is smaller than "
                                "--lean-compare, otherwise the input passes through unchanged.")
    p_compact.add_argument("--lean-compare", type=int, default=None,
                           help="The size in characters of the output the agent would have produced for itself on "
                                "this command (a redirect-and-tail). Default: lean_compare_chars, 1600.")
    p_compact.add_argument("--json", action="store_true")

    p_art = sub.add_parser("artifact", help="Print a saved raw-log artifact by its recovery id (bounded by default; no paths shown).", description="Print a saved raw-log artifact by its recovery id (bounded by default; no paths shown).")
    p_art.add_argument("id", nargs="?", default=None, help="The 12 lowercase hex characters from a compacted output's footer: the file name in the default `raw log: <path>` marker, or the id in the `recover:` marker when recovery_pointer = \"handle\".")
    p_art.add_argument("--full", action="store_true", help="Print the whole artifact byte-exactly.")
    p_art.add_argument("--lines", metavar="A:B", default=None, help="Print only lines A through B (1-based, inclusive).")
    # Event-indexed views (fifth directive, section 8). The index is written when the artifact is stored; these flags
    # read it, so a bounded view never needs the whole log. Without one of them the command behaves exactly as before.
    p_art.add_argument("--errors", action="store_true", help="Only the failing diagnostic events, one line each.")
    p_art.add_argument("--event", metavar="ID", default=None, help="One diagnostic event by identity, with context.")
    p_art.add_argument("--test", metavar="TEST", default=None, help="Events whose identity contains this test id.")
    p_art.add_argument("--search", metavar="TEXT", default=None, help="Lines matching TEXT (case-insensitive).")
    p_art.add_argument("--context", type=int, default=3, metavar="N", help="Source lines of context (default 3).")
    p_art.add_argument("--session", default=None, metavar="ID", help="Require the artifact to belong to this session.")
    p_art.add_argument("--allow-cross-session", action="store_true", help="Serve another session's artifact.")
    # Retention (HB-10). Deliberately not a command of its own: it acts on the store, not on one artifact, but it
    # belongs where a user already looks for stored outputs.
    p_art.add_argument("--prune", action="store_true", help="Delete stored artifacts past an age or size bound (dry run unless --apply). Takes no id.")
    p_art.add_argument("--keep-days", type=float, default=30.0, metavar="N", help="With --prune: delete artifacts older than N days (default 30).")
    p_art.add_argument("--max-bytes", type=int, default=0, metavar="N", help="With --prune: also delete the oldest until the store is under N bytes (0 = no size bound).")
    p_art.add_argument("--apply", action="store_true", help="With --prune: actually delete. Without it the run reports what it would delete.")
    p_art.add_argument("--json", action="store_true", help="With --prune: print the result as JSON.")

    p_redact = sub.add_parser("redact", help="Scan and scrub secrets from a log file or stdin.", description="Scan and scrub secrets from a log file or stdin.")
    p_redact.add_argument("target", help="File path or '-' for stdin.")
    p_redact.add_argument("--json", action="store_true")
    p_redact.add_argument("--strict", action="store_true",
                          help="Also redact generic NAME=value secrets (same as strict_policy = true).")

    p_inst = sub.add_parser(
        "install",
        help="Install HookBrake hooks into Claude Code, Gemini CLI, Cursor, Antigravity CLI or Codex CLI.",
        description=(
            "Install HookBrake hooks. Claude Code, Gemini CLI and Cursor use the tool's own settings file. "
            "Antigravity and Codex get a project-level hook file (.agents/hooks.json, .codex/hooks.json) in the "
            "current directory. Existing settings are backed up; re-run after upgrading; --uninstall removes "
            "only what HookBrake added."
        ),
    )
    p_inst.add_argument("--claude", action="store_true", help="Install the Claude Code hook in ~/.claude/settings.json.")
    p_inst.add_argument("--gemini", action="store_true", help="Install the Gemini CLI hook in ~/.gemini/settings.json.")
    p_inst.add_argument("--cursor", action="store_true", help="Install the Cursor hook in ~/.cursor/hooks.json.")
    p_inst.add_argument("--antigravity", action="store_true", help="Install the Antigravity CLI hook in this project (.agents/hooks.json).")
    p_inst.add_argument("--codex", action="store_true", help="Install the Codex CLI hook in this project (.codex/hooks.json).")
    p_inst.add_argument("--grok", action="store_true",
                        help="Install the experimental Grok Build hook in this project (.grok/hooks). Prepared from one "
                             "live observation and disabled by default; needs HOOKBRAKE_GROK_EXPERIMENTAL=1.")
    p_inst.add_argument("--uninstall", action="store_true", help="Remove the hook entries HookBrake added.")
    p_inst.add_argument("--json", action="store_true")

    p_doc = sub.add_parser("doctor", help="Read-only setup report. Reports unknown for anything it cannot verify.", description="Read-only setup report. Reports unknown for anything it cannot verify.")
    p_doc.add_argument("--json", action="store_true")

    sub.add_parser("mcp", help="Run the advisory MCP server over stdio (check a command, redact text, read a retrieve handle). Not enforcement.", description="Run the advisory MCP server over stdio (check a command, redact text, read a retrieve handle). Not enforcement.")

    p_stats = sub.add_parser("stats", help="Display cumulative tokens saved, secrets redacted, and loops blocked.", description="Display cumulative tokens saved, secrets redacted, and loops blocked.")
    p_stats.add_argument("--json", action="store_true")

    p_ret = sub.add_parser("retrieve", help="Print the full original of a compacted output from its retrieve handle.", description="Print the full original of a compacted output from its retrieve handle.")
    p_ret.add_argument("--offset", type=int, default=0, help="Start character of the window (default 0).")
    p_ret.add_argument("--limit", type=int, default=DEFAULT_LIMIT_CHARS,
                       help=f"Characters to show (default {DEFAULT_LIMIT_CHARS}). The whole file needs --full.")
    p_ret.add_argument("--full", action="store_true",
                       help="Print the whole stored output. This is the operator path: it puts the raw log in the "
                            "model's context, which is what the compaction existed to avoid.")
    p_ret.add_argument("handle", help="Handle printed by a compacted output (hb-...).")
    p_ret.add_argument("--out", default=None, help="Write the original to this file (mode 0600) instead of stdout.")
    p_ret.add_argument("--json", action="store_true")

    p_query = sub.add_parser(
        "query",
        help="Answer one typed question about a local artifact or file (P08).",
        description="One whitelisted local operation over text that is already local: failed test ids, failures by "
                    "file, expected/actual pairs, diagnostics by file, first/last occurrence, distinct values, a JSON "
                    "group count, a set comparison, or a literal count. The answer is the requested fact, not a "
                    "shorter log.")
    src = p_query.add_mutually_exclusive_group(required=True)
    src.add_argument("--artifact", help="Retrieve handle (hb-...) of a stored output.")
    src.add_argument("--file", help="Path to a local text file.")
    p_query.add_argument("--op", required=True, choices=list(_LQ_OPERATIONS), help="The operation to run.")
    p_query.add_argument("--key", default="", help="With distinct_values / json_group_count: the key to group by.")
    p_query.add_argument("--text", default="", help="With first_last_occurrence / text_count: the literal to find.")
    p_query.add_argument("--other", default="", help="With compare_sets: the file to compare against.")
    p_query.add_argument("--limit", type=int, default=200, help="Maximum rows (default 200).")
    p_query.add_argument("--json", action="store_true")

    p_repo = sub.add_parser(
        "repo",
        help="Bounded source queries over the repository index (P07).",
        description="Bounded source queries over the repository index: symbol search, exact symbol or range reads, "
                    "bounded text search, references, advisory tests, and what changed since the snapshot.")
    p_repo.add_argument("--root", default=".", help="Repository root (default: the current directory).")
    p_repo.add_argument("--symbol", metavar="QUERY", help="Symbols whose name or qualified name contains QUERY.")
    p_repo.add_argument("--kind", default=None, help="With --symbol: only this kind (function, class, method).")
    p_repo.add_argument("--glob", default=None, help="With --symbol: only paths matching this glob.")
    p_repo.add_argument("--read", metavar="PATH", help="Read an exact line range: needs --start and --end.")
    p_repo.add_argument("--start", type=int, default=0, help="First line of the range (1-based).")
    p_repo.add_argument("--end", type=int, default=0, help="Last line of the range (inclusive).")
    p_repo.add_argument("--hash", default="", help="Refuse the read unless the file's content hash is this one.")
    p_repo.add_argument("--context", type=int, default=0, help="With --read: extra lines either side.")
    p_repo.add_argument("--find", metavar="TEXT", help="Bounded literal text search.")
    p_repo.add_argument("--regex", action="store_true", help="With --find: treat TEXT as a regular expression.")
    p_repo.add_argument("--refs", metavar="NAME", help="Who refers to NAME: parsed imports, then text matches.")
    p_repo.add_argument("--tests", metavar="TARGET", help="Test files that mention TARGET (advisory).")
    p_repo.add_argument("--changes", action="store_true", help="Files whose bytes differ from the index snapshot.")
    p_repo.add_argument("--limit", type=int, default=20, help="Maximum results (default 20).")
    p_repo.add_argument("--cursor", type=int, default=0, help="Where to resume a truncated result.")
    p_repo.add_argument("--json", action="store_true")

    p_led = sub.add_parser("ledger", help="What HookBrake trimmed per day and per session, from local counters only.", description="What HookBrake trimmed per day and per session, from local counters only.")
    p_led.add_argument("--days", type=int, default=7, help="Window in days (default 7).")
    p_led.add_argument("--price-per-mtok", type=float, default=None, help="Your own list price per million input tokens, for an estimated saving figure. Omit for tokens only.")
    p_led.add_argument("--json", action="store_true")

    p_ask = sub.add_parser("ask", help="Answer a repository question (definition, lexical callers, import hints, or reach module.Class.method from module.entry with mode).", description="Answer a repository question (definition, lexical callers, import hints, or reach module.Class.method from module.entry with mode).")
    p_ask.add_argument("query", nargs="+", help="The question, in words.")
    p_ask.add_argument("--root", default=".", help="Repository root (default: the current directory).")
    p_wrap = sub.add_parser("wrap", help="Run any command with HookBrake firewall, loop breaker, redactor, and compactor.", description="Run any command with HookBrake firewall, loop breaker, redactor, and compactor.")
    p_wrap.add_argument("--session", default=None, help="Session ID for stateful loop tracking (default: derived from the working directory and CI run id, if any).")
    p_wrap.add_argument("--threshold", type=int, default=None, help="Compaction character threshold override.")
    p_wrap.add_argument("--no-compact", action="store_true", help="Disable output compaction.")
    p_wrap.add_argument("--no-redact", action="store_true", help="Disable secret redaction.")
    p_wrap.add_argument("--cmd-file", default=None, help="Read the exact command bytes from this file and run them as a shell -c string (for agent-CLI hook handoff; mutually exclusive with a trailing command).")
    p_wrap.add_argument("cmd", nargs=argparse.REMAINDER, help="Command to execute (use '--' before command flags).")

    for _name, _help in (("disable", "Turn the HookBrake guard OFF for one host (the documented escape from a fail-closed deny)."),
                         ("enable", "Turn the HookBrake guard back ON for one host.")):
        _p = sub.add_parser(_name, help=_help, description=_help)
        _p.add_argument("--host", required=True, choices=list(HOST_NAMES), help="The host to change, e.g. codex.")
        _p.set_defaults(enable=(_name == "enable"))
    p_rs = sub.add_parser("reasoning", help="Report hidden-reasoning tokens per session from Codex/Claude logs (measure only).", description="Report hidden-reasoning tokens per session from Codex/Claude logs (measure only).")
    p_rs.add_argument("paths", nargs="*", help="Session files or folders (default: ~/.codex/sessions and ~/.claude/projects).")
    p_rs.add_argument("--json", action="store_true")

    p_rp = sub.add_parser("report", help="Token use per project from local session logs (local only, no network).", description="Token use per project from local session logs (local only, no network).")
    p_rp.add_argument("--by", choices=["project"], default="project")
    p_rp.add_argument("paths", nargs="*")
    p_rp.add_argument("--json", action="store_true")
    p_rp.add_argument("--full-path", action="store_true")
    p_rp.add_argument("--price-in", type=float, help="Your price per million input tokens.")
    p_rp.add_argument("--price-cached", type=float, help="Your price per million cached input tokens.")
    p_rp.add_argument("--price-out", type=float, help="Your price per million output tokens.")

    p_log = sub.add_parser("log", help="Tamper-evident action log (needs action_log = true): verify the hash chain or export it.", description="Tamper-evident action log (needs action_log = true): verify the hash chain or export it.")
    log_sub = p_log.add_subparsers(dest="log_cmd", required=True)
    p_lv = log_sub.add_parser("verify", help="Check the hash chain of the action log; a mismatch means a line was edited or cut.",
                            description="Check the hash chain of the action log. Exit 0 when intact, 1 when a line was edited or cut off.")
    p_lv.add_argument("--expect-head", default="", help="Head hash you saved earlier; a mismatch means lines were cut off the end.")
    p_lv.add_argument("--json", action="store_true")
    p_lr = log_sub.add_parser("rotate", help="Archive the current log and start a fresh chain anchored to the archive's head hash; prunes archives past action_log_keep_archives.", description="Archive the current log and start a fresh chain anchored to the archive's head hash; prunes archives past action_log_keep_archives.")
    p_lr.add_argument("--json", action="store_true")
    p_le = log_sub.add_parser("export", help="Print the action log as JSON (or --csv) for your own tooling.",
                            description="Print the action log as JSON, or as CSV with --csv.")
    p_le.add_argument("--csv", action="store_true")

    sub.add_parser("style-note", help="SessionStart hook: add the concise-output note as model context (Codex, Claude Code). Needs concise_output_note = true.", description="SessionStart hook: add the concise-output note as model context (Codex, Claude Code). Needs concise_output_note = true.")

    p_mv = sub.add_parser("mcp-vet", help="Scan MCP tool names/descriptions/schemas for injection-style text (heuristic, warn only).", description="Scan MCP tool names/descriptions/schemas for injection-style text (heuristic, warn only).")
    p_mv.add_argument("--tools-json", action="append")
    p_mv.add_argument("--config", default=None)
    p_mv.add_argument("--probe", action="store_true", help="Start each server in --config to read its tools. Needs --trust-config.")
    p_mv.add_argument("--trust-config", action="store_true", help="Required with --probe: you have reviewed this config and trust its commands to run.")
    p_mv.add_argument("--timeout", type=float, default=15.0)
    p_mv.add_argument("--json", action="store_true")

    p_lat = sub.add_parser("latency", help="Summarise how long HookBrake hook calls took (p50/p95 per phase).", description="Summarise how long HookBrake hook calls took (p50/p95 per phase).")
    p_lat.add_argument("--json", action="store_true")

    p_mc = sub.add_parser("mcp-cost", help="Estimate the token cost of MCP tool lists (name, description, schema) per server and tool.", description="Estimate the token cost of MCP tool lists (name, description, schema) per server and tool.")
    p_mc.add_argument("--tools-json", action="append", help="Saved tools/list JSON ({'tools': [...]} or {server: ...}); '-' for stdin. Repeatable.")
    p_mc.add_argument("--config", default=None, help="MCP config file with mcpServers (default: ./.mcp.json if present).")
    p_mc.add_argument("--probe", action="store_true", help="Start each stdio server in --config and read its tool list (runs those commands; needs --trust-config).")
    p_mc.add_argument("--trust-config", action="store_true", help="Required with --probe: you have reviewed this config and trust its commands to run.")
    p_mc.add_argument("--timeout", type=float, default=15.0, help="Seconds to wait per server reply when probing.")
    p_mc.add_argument("--top", type=int, default=5, help="Tools to list per server.")
    p_mc.add_argument("--json", action="store_true")

    p_feat = sub.add_parser("features", help="List the optional features in plain language and turn them on or off.", description="List the optional features in plain language and turn them on or off.")
    feat_sub = p_feat.add_subparsers(dest="features_cmd")  # no subcommand = list
    feat_sub.add_parser("list", help="Show every optional feature, its state and what it does.", description="Show every optional feature, its state and what it does.")
    p_fe = feat_sub.add_parser("enable", help="Turn one feature on (writes the global config).", description="Turn one feature on (writes the global config).")
    p_fe.add_argument("name")
    p_fd = feat_sub.add_parser("disable", help="Turn one feature off.", description="Turn one feature off.")
    p_fd.add_argument("name")

    p_cfg = sub.add_parser("config", help="View and change settings without editing TOML by hand.", description="View and change settings without editing TOML by hand.")
    cfg_sub = p_cfg.add_subparsers(dest="config_cmd")  # no subcommand = list
    cfg_sub.add_parser("list", help="Show every setting and its current value.", description="Show every setting and its current value.")
    p_cg = cfg_sub.add_parser("get", help="Show one setting.", description="Show one setting.")
    p_cg.add_argument("key")
    p_cs = cfg_sub.add_parser("set", help="Set KEY to VALUE (validated; saved to the global config).", description="Set KEY to VALUE (validated; saved to the global config).")
    p_cs.add_argument("key")
    p_cs.add_argument("value")
    p_cu = cfg_sub.add_parser("unset", help="Remove KEY from the global config; the default applies.", description="Remove KEY from the global config; the default applies.")
    p_cu.add_argument("key")

    p_setup = sub.add_parser("setup", help="Guided setup: pick a preset (minimal / balanced / strict) and set protected paths.", description="Guided setup: pick a preset (minimal / balanced / strict) and set protected paths.")
    p_setup.add_argument("--preset", choices=["minimal", "balanced", "strict"], default=None,
                         help="Apply a preset without the interactive prompts.")

    return parser


def emit_payload(text: str) -> None:
    """Write a payload exactly as it is. One implementation, in `execution`, so the CLI and the wrapper cannot differ."""
    from .execution import emit_exact

    emit_exact(text)


def main(argv: Optional[List[str]] = None) -> int:
    harden_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    handlers = {
        "hook": _handle_hook,
        "session-start": _handle_session_start,
        "shim": _handle_shim,
        "selfcheck": _handle_selfcheck,
        "approve": _handle_approve,
        "provenance": _handle_provenance,
        "audit": _handle_audit,
        "ceiling": _handle_ceiling,
        "compact": _handle_compact,
        "redact": _handle_redact,
        "artifact": _handle_artifact,
        "install": _handle_install,
        "stats": _handle_stats,
        "retrieve": _handle_retrieve, "repo": _handle_repo, "query": _handle_query,
        "ledger": _handle_ledger,
        "ask": _handle_ask,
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
        "disable": _handle_disable,
        "enable": _handle_disable,
        "setup": _handle_setup,
    }
    try:
        return handlers[args.command](args)
    except (FileNotFoundError, ValueError) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
