"""User-friendly configuration: `hookbrake features` and `hookbrake config get/set/unset/list`.

Today every switch lives in ~/.hookbrake/config.toml as hand-edited TOML. These commands list the
optional features in plain language, show the effective configuration and where it comes from, and
change the global config file with validation and did-you-mean errors - no TOML editing needed.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import (
    _BOOL_FIELDS,
    _INT_FIELDS,
    _LIST_FIELDS,
    _ZERO_OK_INTS,
    HookBrakeConfig,
    load_config,
)

# One plain-English line per optional feature, plus the switch that turns it on (None = command-only).
FEATURE_INFO: List[Tuple[str, str, Optional[str]]] = [
    ("caps", "Stop or warn when a session passes a step, time or repeat limit", "session_caps_enabled"),
    ("package", "Warn (or block) when an install command names a package that does not exist", "package_check"),
    ("mcp-cost", "Estimate the token cost of an MCP server's tool list (command: hookbrake mcp-cost)", None),
    ("latency", "Report how long hook calls take (command: hookbrake latency)", None),
    ("style", "Add a short keep-replies-brief note once per session", "concise_output_note"),
    ("injection", "Warn when tool output looks like instructions aimed at the model", "injection_scan"),
    ("mcp-vet", "Scan MCP tool text for injection-style content (command: hookbrake mcp-vet)", None),
    ("log", "Keep a tamper-evident hash-chained log of pre-tool decisions", "action_log"),
    ("firewall-ext", "Extra destructive-command rules (Windows, cloud, databases)", "extended_firewall"),
    ("reasoning", "Report hidden-reasoning tokens per session (command: hookbrake reasoning)", None),
    ("project-report", "Report token use per project (command: hookbrake report --by project)", None),
    ("secret-scan", "Warn on secrets that have no known prefix", "secret_scan"),
    ("budget", "Warn at 80% and block at 100% of a project's token budget", "project_budget_enabled"),
    ("ratelimit", "Warn when a tool output says the API is rate limiting, or one call repeats fast", "rate_limit_warning"),
]

_KEY_RE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*=")
_BOOL_WORDS = {"true": True, "on": True, "yes": True, "1": True, "false": False, "off": False, "no": False, "0": False}


class ConfigUIError(Exception):
    """A friendly, expected error: bad key, bad value. Printed without a traceback."""


def known_keys() -> Tuple[str, ...]:
    return _BOOL_FIELDS + _INT_FIELDS + _LIST_FIELDS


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
    raise ConfigUIError(f"'{key}' is a list setting; edit {config_path(load_config())} by hand for now.")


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


def set_value(cfg: HookBrakeConfig, key: str, value: Any) -> Path:
    """Write key = value into the global config file, replacing an existing line or appending."""
    path = config_path(cfg)
    cfg.home_dir.mkdir(parents=True, exist_ok=True)
    lines = _read_lines(path)
    new_line = f"{key} = {_toml_literal(value)}"
    for i, line in enumerate(lines):
        m = _KEY_RE.match(line)
        if m and m.group(1) == key:
            lines[i] = new_line
            break
    else:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(new_line)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path


def unset_value(cfg: HookBrakeConfig, key: str) -> Tuple[Path, bool]:
    """Remove a key from the global config (the built-in default applies again)."""
    _check_key(key)
    path = config_path(cfg)
    lines = _read_lines(path)
    kept = [ln for ln in lines if not (lambda m: m and m.group(1) == key)(_KEY_RE.match(ln))]
    removed = len(kept) != len(lines)
    if removed:
        path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    return path, removed


def effective(cfg: HookBrakeConfig) -> Dict[str, Any]:
    return {k: getattr(cfg, k) for k in known_keys()}


def features_table(cfg: HookBrakeConfig) -> str:
    lines = ["Optional features and their current state (enable with `hookbrake features enable NAME`):", ""]
    for name, summary, switch in FEATURE_INFO:
        if switch is None:
            state = "command"
        else:
            state = "on " if getattr(cfg, switch, False) else "off"
        lines.append(f"  {name:<15} {state:<7} {summary}")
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


def enable_feature(cfg: HookBrakeConfig, name: str, on: bool) -> str:
    for fname, summary, switch in FEATURE_INFO:
        if fname == name:
            if switch is None:
                raise ConfigUIError(f"'{name}' is a command, not a switch: run it directly ({summary}).")
            set_value(cfg, switch, on)
            extra = ""
            if name == "caps" and on:
                extra = " Now set a limit, e.g. `hookbrake config set session_max_steps 50`."
            if name == "budget" and on:
                extra = " Now set the budget, e.g. `hookbrake config set project_token_budget 1000000`."
            return f"{name} {'enabled' if on else 'disabled'} ({switch} = {_toml_literal(on)}).{extra}"
    names = ", ".join(f[0] for f in FEATURE_INFO)
    raise ConfigUIError(f"unknown feature '{name}'. Features: {names}")
