"""User-friendly configuration: `hookbrake features` and `hookbrake config get/set/unset/list`.

Today every switch lives in ~/.hookbrake/config.toml as hand-edited TOML. These commands list the
optional features in plain language, show the effective configuration and where it comes from, and
change the global config file with validation and did-you-mean errors - no TOML editing needed.
"""

from __future__ import annotations

import difflib
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import (
    _BOOL_FIELDS,
    _ENUM_FIELDS,
    _INT_FIELDS,
    _LIST_FIELDS,
    _ZERO_OK_INTS,
    HookBrakeConfig,
    load_config,
)
from .owneronly import restrict_to_owner

# One plain-English line per optional feature, plus the switch that turns it on (None = command-only).
FEATURE_INFO: List[Tuple[str, str, Optional[str]]] = [
    ("caps", "Stop or warn when a session passes a step, time or repeat limit", "session_caps_enabled"),
    ("package", "Warn (or block) when an install command names a package that does not exist. Sends the package "
                "name and nothing else to the public registry, and is skipped when a private index is configured",
     "package_check"),
    ("mcp-cost", "Estimate the token cost of an MCP server's tool list (command: hookbrake mcp-cost)", None),
    ("latency", "Log how long each hook call takes, read with `hookbrake latency`", "latency_log"),
    ("style", "Add a short keep-replies-brief note once per session", "concise_output_note"),
    ("cost_pressure", "Add one cost-pressure instruction once per session: spend fewer tool calls, do not re-read "
                      "what you have already read. Measured on Codex, median 0.906 across five families", "cost_pressure_note"),
    ("agent-tools", "Tell the model once per session that `hookbrake ask` answers repository questions in one call",
     "agent_tools_hint"),
    ("injection", "Warn when tool output looks like instructions aimed at the model (English phrasings plus one rule covering German, French, Spanish and Italian)", "injection_scan"),
    ("mcp-vet", "Scan MCP tool text for injection-style content (English phrasings plus one rule covering German, French, Spanish and Italian; command: hookbrake mcp-vet)", None),
    ("log", "Keep a tamper-evident hash-chained log of pre-tool decisions", "action_log"),
    ("firewall-ext", "Block database and cloud deletes the default tier only warns about, plus the Windows, kubectl, Redis and Mongo destructive rules", "extended_firewall"),
    ("reasoning", "Report hidden-reasoning tokens per session (command: hookbrake reasoning)", None),
    ("project-report", "Report token use per project (command: hookbrake report --by project)", None),
    ("secret-scan", "Warn on secrets that have no known prefix", "secret_scan"),
    ("budget", "Warn at 80% and block at 100% of a project's token budget", "project_budget_enabled"),
    ("ratelimit", "Warn when a tool output says the API is rate limiting, or one call repeats fast", "rate_limit_warning"),
    ("shapes", "Shrink large JSON, diffs and aligned tables, with a line saying what was elided", "compact_shapes"),
    ("shim", "Involuntary mode: run a host through `hookbrake shim run` so the shells it spawns resolve through the "
             "guard. Covers a shell spawned by name; not an absolute path, a shebang, a container or a host that "
             "rebuilds PATH", "shim_enabled"),
    ("protected-paths", "Folders the agent may never delete or overwrite (set: hookbrake config set protected_paths /data,/backups)", None),
]

# Features that only reach the model on some hosts, and the hosts that can carry them. A switch that reads as on and
# does nothing is the failure this project spent a day on (a hook that appeared to run and never loaded), so the list
# and the enable command both refuse to imply it works where it cannot.
FEATURE_HOSTS: Dict[str, Tuple[str, ...]] = {
    "cost_pressure": ("codex", "claude"),
}

_HOST_REASONS: Dict[str, str] = {
    "cost_pressure": ("It reaches the model on Codex and Claude Code only; Gemini, Cursor, Antigravity and Grok have no "
                      "field for extra context on an allow."),
}


def installed_hosts() -> List[str]:
    """Hosts whose own settings carry a HookBrake entry, read from those files."""
    from . import hostcheck

    found: List[str] = []
    for host in hostcheck.VERIFIABLE_HOSTS:
        try:
            state = hostcheck.installed_state(host, Path.home(), project_dir=Path.cwd())
        except Exception:  # noqa: BLE001 - a settings file we cannot read is not an installed host
            continue
        if state["state"] != hostcheck.NOT_INSTALLED_STATE:
            found.append(host)
    return found


def unreachable_reason(name: str, hosts: Optional[List[str]] = None) -> str:
    """Why this feature cannot reach the model on this machine, or "" when it can (or when that is not knowable yet)."""
    allowed = FEATURE_HOSTS.get(name)
    if not allowed:
        return ""
    present = installed_hosts() if hosts is None else hosts
    if not present:
        return ""      # nothing installed yet: nothing to contradict, and the enable message names the hosts
    if any(h in allowed for h in present):
        return ""
    return (f"unavailable on this machine: the hosts installed here ({', '.join(sorted(present))}) cannot carry it. "
            f"{_HOST_REASONS[name]}")


_KEY_RE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*=")
_BOOL_WORDS = {"true": True, "on": True, "yes": True, "1": True, "false": False, "off": False, "no": False, "0": False}


class ConfigUIError(Exception):
    """A friendly, expected error: bad key, bad value. Printed without a traceback."""


def known_keys() -> Tuple[str, ...]:
    return _BOOL_FIELDS + _INT_FIELDS + _LIST_FIELDS + tuple(_ENUM_FIELDS)


def config_path(cfg: HookBrakeConfig) -> Path:
    return cfg.home_dir / "config.toml"


def _check_key(key: str) -> str:
    if key in known_keys():
        return key
    near = difflib.get_close_matches(key, known_keys(), n=3, cutoff=0.6)
    hint = f" Did you mean: {', '.join(near)}?" if near else ""
    raise ConfigUIError(f"unknown setting '{key}'.{hint} Run `hookbrake config list` to see every setting.")


def parse_value(key: str, raw: str) -> Any:
    """Validate and convert a command-line value for a known key."""
    _check_key(key)
    if key in _BOOL_FIELDS:
        v = _BOOL_WORDS.get(raw.strip().lower())
        if v is None:
            raise ConfigUIError(f"'{key}' is on/off. Use one of: on, off (or true/false). Got '{raw}'.")
        return v
    if key in _INT_FIELDS:
        try:
            v = int(raw.strip())
        except ValueError:
            raise ConfigUIError(f"'{key}' is a whole number. Got '{raw}'.")
        floor = 0 if key in _ZERO_OK_INTS else 1
        if v < floor:
            raise ConfigUIError(f"'{key}' must be at least {floor}. Got {v}.")
        return v
    if key in _LIST_FIELDS:
        items = [x.strip() for x in raw.split(",") if x.strip()]
        if not items:
            raise ConfigUIError(f"'{key}' needs at least one value. Separate several with commas.")
        return items
    if key in _ENUM_FIELDS:
        v = raw.strip().lower()
        if v not in _ENUM_FIELDS[key]:
            raise ConfigUIError(f"'{key}' must be one of: {', '.join(_ENUM_FIELDS[key])}. Got '{raw}'.")
        return v
    raise ConfigUIError(f"'{key}' is not a known setting.")


def _read_lines(path: Path) -> List[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def _toml_literal(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_literal(v) for v in value) + "]"
    return '"' + str(value).replace('"', '\\"') + '"'


def _section_start(lines: List[str]) -> int:
    """Index of the first `[section]` header, or len(lines) when the file has none.

    Everything before it is the top-level block. A key written after a header belongs to that section, and the
    loader reads settings from the top level only, so a key appended at the end of a file that happens to end
    with a header is silently not set at all.
    """
    for i, line in enumerate(lines):
        if line.lstrip().startswith("["):
            return i
    return len(lines)


def _write_atomic(path: Path, lines: List[str]) -> None:
    """Replace the config through a temporary file in the same directory, owner-only.

    The config decides what the firewall does. A crash midway through a direct write leaves a truncated file,
    which is a policy the user never chose, and the settings file is read on every hook call.
    """
    body = ("\n".join(lines) + "\n") if lines else ""
    tmp = path.with_name(f".{path.name}.{os.urandom(4).hex()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(body)
            fh.flush()
            os.fsync(fh.fileno())
        # Owner-only before the rename, through the one helper that knows how: on Windows `chmod` only
        # toggles read-only, and this file names paths and switches that are nobody else's business.
        restrict_to_owner(tmp)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def set_value(cfg: HookBrakeConfig, key: str, value: Any) -> Path:
    """Write key = value into the top-level block of the global config, replacing or inserting."""
    _check_key(key)
    path = config_path(cfg)
    cfg.home_dir.mkdir(parents=True, exist_ok=True)
    lines = _read_lines(path)
    new_line = f"{key} = {_toml_literal(value)}"
    top = _section_start(lines)
    for i in range(top):
        m = _KEY_RE.match(lines[i])
        if m and m.group(1) == key:
            lines[i] = new_line
            break
    else:
        # Insert before the first section header, never after it. A key that already exists inside a section is
        # left alone: it is not this key, whatever it is called.
        at = top
        while at > 0 and not lines[at - 1].strip():
            at -= 1
        if at == 0:
            lines[0:0] = [new_line, ""] if top else [new_line]
        else:
            lines[at:at] = ["", new_line]
    _write_atomic(path, lines)
    return path


def unset_value(cfg: HookBrakeConfig, key: str) -> Tuple[Path, bool]:
    """Remove a key from the global config (the built-in default applies again)."""
    _check_key(key)
    path = config_path(cfg)
    lines = _read_lines(path)
    top = _section_start(lines)
    kept = [ln for i, ln in enumerate(lines)
            if not (i < top and (lambda m: m and m.group(1) == key)(_KEY_RE.match(ln)))]
    removed = len(kept) != len(lines)
    if removed:
        _write_atomic(path, kept)
    return path, removed


def effective(cfg: HookBrakeConfig) -> Dict[str, Any]:
    return {k: getattr(cfg, k) for k in known_keys()}


def _feature_summary(cfg: HookBrakeConfig, name: str, summary: str) -> str:
    """The line as the effective settings make it, so the table cannot promise blocking that is off."""
    if name == "budget":
        if getattr(cfg, "project_budget_warn_only", True):
            return ("Warn at 80% and at 100% of a project's token budget (blocking off: "
                    "project_budget_warn_only = true)")
        return "Warn at 80% and block at 100% of a project's token budget"
    return summary


def features_table(cfg: HookBrakeConfig, hosts: Optional[List[str]] = None) -> str:
    """The list. `hosts` overrides the installed-host detection, so a caller (or a test) can pin the machine."""
    lines = ["Optional features and their current state (enable with `hookbrake features enable NAME`):", ""]
    for name, summary, switch in FEATURE_INFO:
        if switch is None:
            # No switch: either a command you run, or (protected-paths) a setting you fill in.
            state = "config" if name == "protected-paths" else "command"
        else:
            state = "on " if getattr(cfg, switch, False) else "off"
        summary_line = _feature_summary(cfg, name, summary)
        reason = unreachable_reason(name, hosts)
        if reason:
            state = "n/a"
            summary_line = f"{summary_line} ({reason})"
        lines.append(f"  {name:<15} {state:<7} {summary_line}")
    lines += [
        "",
        "  Change one feature without touching the rest: hookbrake features enable caps",
        "  Temporary off-switch for a run: HOOKBRAKE_DISABLE=caps,budget <command>",
        f"  Settings file: {config_path(cfg)} (or use `hookbrake config set ...`)",
    ]
    return "\n".join(lines)


def config_table(cfg: HookBrakeConfig) -> str:
    vals = effective(cfg)
    lines = [f"Settings ({config_path(cfg)}; change with `hookbrake config set KEY VALUE`):", ""]
    for k in sorted(vals):
        lines.append(f"  {k:<32} {_toml_literal(vals[k])}")
    lines += ["", "  `hookbrake config unset KEY` restores the built-in default."]
    return "\n".join(lines)


def enable_feature(cfg: HookBrakeConfig, name: str, on: bool, hosts: Optional[List[str]] = None) -> str:
    for fname, summary, switch in FEATURE_INFO:
        if fname == name:
            if switch is None:
                if name == "protected-paths":
                    raise ConfigUIError("'protected-paths' is a setting, not a switch: set it with "
                                        "`hookbrake config set protected_paths /data,/backups`.")
                raise ConfigUIError(f"'{name}' is a command, not a switch: run it directly ({summary}).")
            if on:
                reason = unreachable_reason(name, hosts)
                if reason:
                    raise ConfigUIError(f"'{name}' was not enabled: {reason} "
                                        f"Leaving it off is the honest state; nothing was written.")
            set_value(cfg, switch, on)
            extra = ""
            if name == "caps" and on:
                extra = " Now set a limit, e.g. `hookbrake config set session_max_steps 50`."
            if name == "budget" and on:
                extra = " Now set the budget, e.g. `hookbrake config set project_token_budget 1000000`."
            return f"{name} {'enabled' if on else 'disabled'} ({switch} = {_toml_literal(on)}).{extra}"
    names = ", ".join(f[0] for f in FEATURE_INFO)
    raise ConfigUIError(f"unknown feature '{name}'. Features: {names}")


# One plain-English line per setting, shown by `config list` / `config get` / `setup`.
SETTING_INFO: Dict[str, str] = {
    "controller_enabled": ("Turn on the unified controller in shadow mode: it records which safe strategy it would "
                           "pick and emits nothing different"),
    "redact_secrets": "Hide API keys and tokens before tool output reaches the model",
    "provenance_gate": ("Where content came from: off, warn (report what would be stopped), or enforce "
                        "(stop the command and ask for an approval from your own terminal). Default enforce"),
    "block_destructive_commands": "Block destructive shell commands (rm -rf of system paths, dd, fork bombs)",
    "block_exfiltration": "Block commands that would send credential files to the network",
    "strict_tests": "Block (not just warn) when a change weakens test assertions",
    "strict_policy": "Also block routine-but-risky commands: git reset --hard, DROP TABLE, cloud deletes, env dumps",
    "strict_redaction": "Redact generic credential assignments (password=..., secret: ...) as well as known token shapes (default on; strict also redacts non-secret assignments in code)",
    "check_test_tampering": "Warn when a test file edit removes assertions",
    "session_caps_enabled": "Stop or warn when a session passes the step/time/repeat limits below",
    "session_caps_warn_only": "Only warn at session limits instead of stopping the session",
    "project_budget_enabled": "Warn at 80% and block at 100% of project_token_budget",
    "project_budget_warn_only": "Only warn at the budget instead of blocking",
    "push_history_depth": ("How many commits a push may carry before the credential check refuses to guess: past "
                           "this, the push is denied with this setting named rather than read for minutes"),
    "disabled_hosts": ("Hosts whose guard you switched off with `hookbrake disable --host <name>`; the documented "
                       "escape from a fail-closed deny when a host changes its hook payload"),
    "package_check": "Check install commands against the real package registry",
    "package_check_block": "Block installs of nonexistent packages instead of only warning",
    "concise_output_note": "Add a short keep-replies-brief note once per session",
    "cost_pressure_note": "Add one cost-pressure instruction once per session (measured on Codex, median 0.906)",
    "agent_tools_hint": "Tell the model once per session that hookbrake ask answers repository questions in one call",
    "injection_scan": "Warn when tool output looks like instructions aimed at the model. It matches English phrasings plus one rule covering German, French, Spanish and Italian; other languages are not matched",
    "secret_scan": "Warn on secrets that have no known prefix (random-looking tokens)",
    "action_log": "Keep a tamper-evident hash-chained log of pre-tool decisions",
    "extended_firewall": "Block database and cloud deletes that warn by default, plus the Windows, kubectl, Redis and Mongo destructive rules",
    "rate_limit_warning": "Warn when a tool output shows API rate limiting or one call repeats fast",
    "max_checked_command_chars": "Longest command the firewall inspects; above it the call is denied (32768 to 131072)",
    "max_identical_retries": "Stop after this many identical calls with no state change",
    "max_unchanged_rereads": "Stop after this many re-reads of unchanged data",
    "max_ping_pong_cycles": "Stop after this many back-and-forth cycles between two tools",
    "compact_threshold_chars": "Summarize tool outputs longer than this many characters",
    "compact_min_input_chars": "Never summarize outputs shorter than this many characters",
    "digest_min_chars": "Never digest outputs shorter than this many characters (the digest hides detail it cannot earn back below this size; 0 = no floor)",
    "profit_gate": "Decide per output whether compacting it is predicted to save, from the counted-run cost model (off: the size threshold decides)",
    "profit_gate_run_tokens": "The run's total tokens, for the profit model's share-of-run estimate",
    "profit_gate_calls_after": "How many later calls re-read this output, for the profit model",
    "profit_gate_max_cost_ratio_pct": "Predicted cost ratio a compaction has to come in at or below (95 = a 5% cost saving)",
    "net_benefit_shadow": "Record the uncertainty-aware net-benefit verdict for each candidate without changing what is emitted (off until its unbounded terms carry values)",
    "compact_token_gate": "Keep the original when the local token estimate says the replacement is not smaller",
    "compact_shapes": "Also shrink large JSON, diffs and aligned tables (each gated on the token estimate)",
    "prefetch_definitions": "Append matched definitions to rg/grep output (adds tokens; off until measured)",
    "command_aware_compaction": "Never elide file-read/review output; compact bulk and test output only",
    "command_aware_hard_cap_chars": "Even never-elide output is head+tail capped above this many characters",
    "read_compact_globs": "Extra file-name globs whose content is a log, so a read of one is compacted like any output "
                          "(the built-in list is *.log, *.out, *.txt and extensionless names; names only, never content)",
    "latency_log": "Log how long each hook call takes to ~/.hookbrake/latency.log (read with `hookbrake latency`); off by default",
    "recovery_pointer": "How compacted output points back to the original: 'handle' prints the retrieve command (default; no local path), 'path' prints the raw-log path",
    "session_max_steps": "Session cap: maximum tool calls (0 = no cap)",
    "session_max_minutes": "Session cap: maximum minutes (0 = no cap)",
    "session_max_same_command": "Session cap: maximum repeats of one command (0 = no cap)",
    "project_token_budget": "Token budget per project (0 = no budget); warn at 80%, block at 100%",
    "budget_scan_interval_secs": "How often the budget check reads token usage, in seconds",
    "action_log_max_bytes": "Rotate the action log when it grows past this many bytes (0 = never)",
    "action_log_keep_archives": "How many rotated action-log archives to keep",
    "rate_limit_repeat_count": "Warn when the same call repeats this many times inside the window",
    "rate_limit_repeat_window_secs": "Size of the repeat-detection window, in seconds",
    "custom_block_patterns": "Your own regexes; any matching command is blocked",
    "readonly_poll_commands": "Read-only commands allowed to repeat past the loop limit (e.g. sleep)",
    "protected_paths": "Folders or data stores the agent may never delete or overwrite (prefixes, ~ ok, or glob/URI patterns)",
    "protect_agent_config": "Warn when a command writes or deletes AI-agent/MCP config files (.claude, mcp.json, etc.); strict blocks",
    "shim_enabled": ("Involuntary mode: run a host through `hookbrake shim run` so the shells it spawns resolve through "
                      "the guard. Covers a shell spawned by name; not an absolute path, a shebang, a container or a host "
                      "that rebuilds PATH"),
}

_PRESET_FEATURES: Dict[str, Dict[str, bool]] = {
    # strict-only switches are not in FEATURE_INFO, so a preset has to name them or `minimal` would
    # leave them on and the always-on core would still deny printenv and git reset --hard
    "minimal": {**{switch: False for _, _, switch in FEATURE_INFO if switch},
                "strict_policy": False, "package_check_block": False},
    "balanced": {
        "extended_firewall": True, "injection_scan": True, "secret_scan": True, "action_log": True,
        "rate_limit_warning": True, "concise_output_note": True, "package_check": True,
        "strict_policy": False, "package_check_block": False,
    },
    "strict": {switch: True for _, _, switch in FEATURE_INFO if switch},
}
_PRESET_FEATURES["strict"].update({"strict_policy": True, "package_check_block": True})
_PRESET_DEFAULT_LIMITS: Dict[str, Dict[str, int]] = {
    "strict": {"session_max_steps": 100, "session_max_minutes": 120, "session_max_same_command": 3,
               "project_token_budget": 1000000},
}
PRESET_INFO: Dict[str, str] = {
    "minimal": "Just the always-on core (secret redaction, destructive-command and exfiltration blocks).",
    "balanced": "Core plus the low-noise guards: extra firewall, injection and secret scans, action log, rate-limit and style notes, package check.",
    "strict": "Everything on, plus strict policy (git reset --hard, DROP TABLE, cloud deletes), package blocking, session caps and a token budget.",
}


def default_value(key: str) -> Any:
    return getattr(HookBrakeConfig(), key)


def setting_help(key: str) -> str:
    return SETTING_INFO.get(key, "")


def describe_setting(cfg: HookBrakeConfig, key: str) -> str:
    key = _check_key(key)
    cur = _toml_literal(getattr(cfg, key))
    dflt = _toml_literal(default_value(key))
    lines = [f"{key} = {cur}  (default: {dflt})"]
    info = setting_help(key)
    if info:
        lines.append(f"  {info}")
    if key in _LIST_FIELDS:
        lines.append("  List setting: separate values with commas, e.g. hookbrake config set "
                     f"{key} value1,value2")
    return "\n".join(lines)


def apply_preset(cfg: HookBrakeConfig, name: str) -> List[str]:
    """Write a preset's feature switches (and strict-mode default limits where unset). Returns change lines."""
    if name not in _PRESET_FEATURES:
        raise ConfigUIError(f"unknown preset '{name}'. Presets: {', '.join(PRESET_INFO)}")
    changes: List[str] = []
    for key, val in sorted(_PRESET_FEATURES[name].items()):
        if getattr(cfg, key) != val:
            set_value(cfg, key, val)
            changes.append(f"  {key} = {_toml_literal(val)}")
    if name in _PRESET_DEFAULT_LIMITS:
        fresh = load_config()
        for key, val in _PRESET_DEFAULT_LIMITS[name].items():
            if getattr(fresh, key) == default_value(key):
                set_value(cfg, key, val)
                changes.append(f"  {key} = {val} (starter value; change with `hookbrake config set {key} N`)")
    return changes


def run_setup(cfg: HookBrakeConfig, preset: Optional[str] = None, input_fn=input, out=print) -> int:
    """Guided setup: pick a preset, optionally name protected paths. Non-interactive when preset is given."""
    interactive = preset is None
    if preset is None:
        out("HookBrake setup. Three starting points:\n")
        for name in ("minimal", "balanced", "strict"):
            out(f"  {name:<9} {PRESET_INFO[name]}")
        out("")
        choice = input_fn("Pick minimal, balanced or strict [balanced]: ").strip().lower() or "balanced"
        if choice not in PRESET_INFO:
            out(f"'{choice}' is not a preset; keeping balanced.")
            choice = "balanced"
        preset = choice
    changes = apply_preset(cfg, preset)
    out(f"Applied the '{preset}' preset:" if changes else f"The '{preset}' preset was already in effect.")
    for line in changes:
        out(line)
    fresh = load_config()
    if not fresh.protected_paths:
        if interactive:
            raw = input_fn("Folders the agent may never delete or overwrite, comma-separated (blank to skip): ").strip()
            if raw:
                set_value(cfg, "protected_paths", [x.strip() for x in raw.split(",") if x.strip()])
                out(f"  protected_paths saved.")
    out("\nRun `hookbrake features list` to see the switches, `hookbrake config list` for every setting.")
    return 0


def config_table_helped(cfg: HookBrakeConfig) -> str:
    vals = effective(cfg)
    lines = [f"Settings ({config_path(cfg)}; change with `hookbrake config set KEY VALUE`):", ""]
    for k in sorted(vals):
        lines.append(f"  {k:<32} {_toml_literal(vals[k]):<10} {setting_help(k)}")
    lines += ["", "  `hookbrake config get KEY` shows the default and accepted values.",
              "  `hookbrake config unset KEY` restores the built-in default.",
              "  `hookbrake setup` walks through the common choices."]
    return "\n".join(lines)
