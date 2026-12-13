"""Configuration loader for HookBrake (Python 3.10+ zero-dependency)."""

from __future__ import annotations

import os
import re
import shutil
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

_TOMLI_BROKEN = None
try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover - Python 3.10
    try:
        import tomli as tomllib  # type: ignore[no-redef]  # optional full TOML parser for 3.10
    except ImportError:
        tomllib = None  # type: ignore[assignment]  # not installed: the built-in simple parser is used
    except Exception as _exc:  # installed but broken: do not guess, config reads fail closed (see _read_toml_file)
        tomllib = None  # type: ignore[assignment]
        _TOMLI_BROKEN = f"{_exc.__class__.__name__}: {_exc}"


# Where HookBrake keeps its state. The old default was ~/.hookbrake: a directory named after the
# product, at the top of the agent's own home, which is exactly what an agent poking around its
# environment reads first (on 2026-12-13 one arm of our own benchmark ran `cat ~/.hookbrake/*` and
# swallowed 64 KB of artifact files). The default is now a state directory the agent has no reason to
# look in: $XDG_STATE_HOME/hookbrake, else ~/.local/state/hookbrake, else /var/tmp/hookbrake-<uid>
# at 0700 when the home is not writable. HOOKBRAKE_HOME still overrides everything.
#
# Same-user readability is inherent and cannot be fixed here: the agent runs as the same user as
# HookBrake, so any file HookBrake can read, the agent can read too. A different location only stops
# the agent from tripping over the state by accident.
_LEGACY_HOME_NAME = ".hookbrake"
_MIGRATE_MAX_BYTES = 200 * 1024 * 1024


def _legacy_home() -> Path:
    """The pre-0.6 default: ~/.hookbrake, inside the agent's home."""
    return Path.home() / _LEGACY_HOME_NAME


def _preferred_state_dir() -> Path:
    xdg = os.environ.get("XDG_STATE_HOME")
    if xdg:
        return Path(xdg) / "hookbrake"
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local) / "hookbrake"
    return Path.home() / ".local" / "state" / "hookbrake"


def _fallback_state_dir() -> Path | None:
    """Outside the home entirely, for when the home is not writable (some sandboxes). Not on Windows."""
    if os.name == "nt":
        return None
    uid = os.getuid() if hasattr(os, "getuid") else "user"
    return Path("/var/tmp") / f"hookbrake-{uid}"


def ensure_home(home: Path) -> Path:
    """Create the state directory owner-only (0700) and tighten it if it is already looser."""
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        if home.stat().st_mode & 0o077:
            os.chmod(home, 0o700)
    except OSError:
        pass
    return home


def _dir_size(path: Path, cap: int) -> int:
    """Bytes under path, stopping once cap is exceeded (so a huge tree is never walked twice)."""
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                continue
        if total > cap:
            return total
    return total


def _migrate_legacy_state(target: Path) -> Path | None:
    """Move an existing ~/.hookbrake to the new default once, so an upgrade keeps its state.

    Returns the directory to use: target after a successful move, the legacy directory when the move
    is refused or fails (never a split where the old config is silently ignored), or None when there
    is nothing to migrate.
    """
    legacy = _legacy_home()
    if target.exists() or not legacy.is_dir():
        return None
    try:
        if legacy.resolve() == target.resolve():
            return None
    except OSError:
        pass
    size = _dir_size(legacy, _MIGRATE_MAX_BYTES)
    if size > _MIGRATE_MAX_BYTES:
        _warn(f"state in {legacy} is over {_MIGRATE_MAX_BYTES // (1024 * 1024)} MB, too large to move during a "
              f"hook call, so it is still used from there. Move it to {target} when convenient: "
              f"mv {legacy} {target}")
        return legacy
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(legacy), str(target))
    except OSError as exc:
        _warn(f"could not move state from {legacy} to {target} ({exc}); still using {legacy}.")
        return legacy
    _warn(f"moved state from {legacy} to {target}. Set HOOKBRAKE_HOME to keep it somewhere else.")
    return target


def _adopt(candidate: Path) -> Path | None:
    """Use candidate as the state directory if it exists or can be created, migrating legacy state in."""
    if candidate.is_dir():
        try:
            return ensure_home(candidate)
        except OSError:
            return None
    migrated = _migrate_legacy_state(candidate)
    if migrated is not None:
        return migrated
    try:
        return ensure_home(candidate)
    except OSError:
        return None


def _default_home() -> Path:
    env_home = os.environ.get("HOOKBRAKE_HOME")
    if env_home:
        return Path(env_home)
    candidates = [_preferred_state_dir()]
    fallback = _fallback_state_dir()
    if fallback is not None:
        candidates.append(fallback)
    for candidate in candidates:
        chosen = _adopt(candidate)
        if chosen is not None:
            return chosen
    # Nothing writable: use the legacy path rather than refusing to run. It is created on demand by
    # whoever writes state, and the warning above has already said where the state is.
    return _legacy_home()


def _strip_toml_comment(line: str) -> str:
    """Remove a trailing # comment, ignoring # inside single/double-quoted strings."""
    quote = ""
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "#":
            return line[:i]
        i += 1
    if quote:
        raise ValueError(f"unterminated string: {line!r}")
    return line


_ARRAY_ITEM = re.compile(r'''\s*(?:"((?:[^"\\]|\\.)*)"|'([^']*)')\s*(,|$)''')


def _parse_array(val: str) -> List[str]:
    """Parse a single-line array of strings. Anything else raises ValueError."""
    inner = val[1:-1].strip()
    items: List[str] = []
    pos = 0
    while pos < len(inner):
        m = _ARRAY_ITEM.match(inner, pos)
        if not m or m.end() == pos:
            raise ValueError(f"unsupported TOML array: {val!r}")
        if m.group(1) is not None:
            items.append(m.group(1).replace('\\"', '"').replace("\\\\", "\\"))
        else:
            items.append(m.group(2))
        pos = m.end()
    return items


def _bracket_depth(text: str) -> int:
    """Net [ ] depth outside quoted strings."""
    depth, quote, i = 0, "", 0
    while i < len(text):
        ch = text[i]
        if quote:
            if quote == '"' and ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        i += 1
    return depth


def _join_multiline_arrays(text: str) -> str:
    """Fold `key = [` ... `]` arrays spread over several lines into one line (comments stripped)."""
    out: List[str] = []
    buf = ""
    for raw in text.splitlines():
        if buf:
            piece = _strip_toml_comment(raw).strip()
            buf += " " + piece
            if _bracket_depth(buf) <= 0:
                out.append(buf)
                buf = ""
            continue
        try:
            stripped = _strip_toml_comment(raw)
        except ValueError:
            out.append(raw)
            continue
        if re.match(r"\s*[^=\[\s][^=]*=\s*\[", stripped) and _bracket_depth(stripped) > 0:
            buf = stripped.strip()
        else:
            out.append(raw)
    if buf:
        out.append(buf)  # unterminated: let the line parser report it
    return "\n".join(out)


def _parse_toml_fallback(text: str, errors: List[str] | None = None) -> Dict[str, Any]:
    """Minimal key=value / section TOML subset parser for Python 3.10 compatibility."""
    root: Dict[str, Any] = {}
    current = root
    for raw_line in _join_multiline_arrays(text).splitlines():
        try:
            line = _strip_toml_comment(raw_line).strip()
            if not line:
                continue
            if line.startswith("[[") :
                raise ValueError(f"array-of-tables unsupported: {line!r}")
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip()
                target = root
                for part in section.split("."):
                    target = target.setdefault(part.strip(), {})
                current = target
                continue
            if line.startswith("["):
                raise ValueError(f"invalid TOML section header: {line!r}")
            if "=" not in line:
                raise ValueError(f"invalid TOML line (no '='): {line!r}")
            k, v = line.split("=", 1)
            key = k.strip()
            if len(key) >= 2 and key[0] == key[-1] and key[0] in ('"', "'"):
                key = key[1:-1]
            val = v.strip()
            if not key or not val:
                raise ValueError(f"invalid TOML key/value: {line!r}")
            if val.lower() == "true":
                current[key] = True
            elif val.lower() == "false":
                current[key] = False
            elif val.startswith("[") and val.endswith("]"):
                current[key] = _parse_array(val)
            elif (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
                if val.startswith('"""') or val.startswith("'''"):
                    raise ValueError(f"multi-line strings unsupported for {key!r}")
                body = val[1:-1]
                if val[0] == '"':
                    if re.search(r'(?<!\\)"', body):
                        raise ValueError(f"unexpected characters after string for {key!r}: {val!r}")
                    _esc = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}
                    body = re.sub(r"\\(.)", lambda m: _esc.get(m.group(1), m.group(0)), body)
                elif "'" in body:
                    raise ValueError(f"unexpected characters after string for {key!r}: {val!r}")
                current[key] = body
            else:
                try:
                    current[key] = int(val)
                except ValueError:
                    try:
                        current[key] = float(val)
                    except ValueError:
                        raise ValueError(f"unsupported TOML value for {key!r}: {val!r}")
        except ValueError as exc:
            if errors is None:
                raise
            errors.append(str(exc))
    return root


class ConfigError(ValueError):
    """The user's own (global) config cannot be read safely. Hooks answer this with a deliberate deny."""


def _policy_file_exists(path: Path, label: str) -> bool:
    """True if a regular config file is there, False only if it is definitely absent (ENOENT or ENOTDIR on the
    path itself). Anything else (access denied, symlink loop, dangling symlink, not a regular file) means the
    policy cannot be known, so it raises ConfigError instead of being treated as "no config"."""
    try:
        st = os.stat(path)
    except (FileNotFoundError, NotADirectoryError) as exc:
        try:
            os.lstat(path)
        except OSError:
            return False
        raise ConfigError(f"{label} '{path}' is a link whose target is missing; refusing to continue without knowing the policy") from exc
    except OSError as exc:
        raise ConfigError(
            f"cannot check for {label} '{path}' ({exc.strerror or exc.__class__.__name__}); "
            "refusing to continue without knowing the policy. Fix the permissions or the link."
        ) from exc
    if not stat.S_ISREG(st.st_mode):
        raise ConfigError(f"{label} '{path}' is not a regular file; refusing to continue without knowing the policy")
    return True


def _read_toml_file(path: Path, strict: bool = False) -> Dict[str, Any]:
    """Read a TOML file. A missing file is normal ({}). Any other problem (unreadable, not valid TOML, a
    construct the Python 3.10 fallback parser cannot read) raises ConfigError, for the global config and for a
    repo config alike, so a policy is never silently dropped. strict only selects the wording."""
    if not _policy_file_exists(path, "config" if strict else "repo config"):
        return {}
    which = "config" if strict else "repo config"
    if tomllib is None and _TOMLI_BROKEN:
        raise ConfigError(
            f"cannot read {which} '{path}': the optional 'tomli' package is installed but failed to import "
            f"({_TOMLI_BROKEN}); refusing to continue without knowing the policy. Reinstall or uninstall tomli."
        )
    try:
        raw = path.read_bytes().decode("utf-8", errors="replace")
    except OSError as exc:
        raise ConfigError(f"cannot read {which} '{path}' ({exc.strerror or exc.__class__.__name__})") from exc
    try:
        if tomllib is not None:
            return tomllib.loads(raw)
        errs: List[str] = []
        data = _parse_toml_fallback(raw, errs)
        if errs:
            raise ConfigError(
                f"unsupported TOML in {which} '{path}' on Python {sys.version_info.major}.{sys.version_info.minor} "
                f"(no tomllib): {errs[0]}. Fix or simplify that line, or use Python 3.11+."
            )
        return data
    except ConfigError:
        raise
    except Exception as exc:
        raise ConfigError(f"malformed {which} '{path}': {exc}") from exc


@dataclass
class HookBrakeConfig:
    """Runtime policy and threshold configuration for HookBrake."""

    # Longest shell command the firewall will inspect. Above this the call is denied rather than skipped, because
    # the checks are what make the guard; the cost is a linear regex scan (about 0.9 ms per 1,000 characters on one
    # Linux machine), so the cap bounds hook latency. Raise it in the global config, up to MAX_CHECKED_COMMAND_CEILING.
    max_checked_command_chars: int = 32768
    max_identical_retries: int = 3
    max_unchanged_rereads: int = 3
    max_ping_pong_cycles: int = 4
    compact_threshold_chars: int = 2500
    compact_min_input_chars: int = 0  # 0 = off. Outputs up to this many chars pass through unchanged.
    # Size floor for the digest (v3f): below this many characters of captured output the digest
    # passes the output through untouched. The recorded runs put the digest's losses at 5,486 and
    # 6,254 chars of output (tsr 1.336 tokens / 1.264 cost, rbf 1.232 / 1.098: the digest hid which
    # assertion failed, so the agent re-ran) and its wins at 13,483 and above (ci8 0.806, dep7 0.822,
    # gtf 0.736). 10,000 sits in that gap. 0 disables the floor.
    digest_min_chars: int = 10000
    # Per-output profit gate (v4h): the cost model from the counted runs decides whether compacting this
    # output is predicted to save or only to hide. Off by default; when on it replaces the fixed threshold
    # rule, with the size floor, the decisive-line keeper and the ratio guard still underneath it.
    profit_gate: bool = False
    profit_gate_run_tokens: int = 120000   # estimate of the run's total tokens (the model's T)
    profit_gate_calls_after: int = 1       # estimate of later calls that re-read the output (N_after)
    profit_gate_min_saving_pct: int = 95   # predicted cost ratio a compaction has to reach to be worth it
    # Fail-closed gate: a replacement is used only when a local token estimate says it is smaller (tokens.py).
    compact_token_gate: bool = True
    # Content-type compaction for JSON, diffs and aligned tables, gated per shape (shapes.py).
    # Off by default like every other optional feature on this branch: no agent-level saving is measured yet.
    compact_shapes: bool = False
    command_aware_compaction: bool = True  # v2: never elide file-read/review output; compact bulk/test output only.
    command_aware_hard_cap_chars: int = 50000  # even "never"-class output is head+tail capped above this size.
    redact_secrets: bool = True
    block_destructive_commands: bool = True
    block_exfiltration: bool = True
    strict_tests: bool = False
    strict_policy: bool = False
    check_test_tampering: bool = True
    # Model-visible recovery pointer style: "path" prints the artifact's absolute path (today's
    # behavior); "handle" prints `hookbrake artifact <id>` instead (no local path disclosure).
    recovery_pointer: str = "path"
    home_dir: Path = field(default_factory=_default_home)
    custom_block_patterns: List[str] = field(default_factory=list)
    # Paths and data stores the agent may never delete or overwrite (fs prefixes, ~ ok, or glob/URI patterns).
    protected_paths: List[str] = field(default_factory=list)
    protect_agent_config: bool = True  # v3: curated guard for AI-agent/MCP config files (warn; strict blocks).
    readonly_poll_commands: List[str] = field(default_factory=list)
    # Session caps (0 = off). See caps.py. Off by default like every other optional feature; the
    # limits below also default to 0, so turning the switch on without setting a limit still caps nothing.
    session_caps_enabled: bool = False
    session_caps_warn_only: bool = False
    session_max_steps: int = 0
    session_max_minutes: int = 0
    session_max_same_command: int = 0
    project_budget_enabled: bool = False
    project_budget_warn_only: bool = True
    project_token_budget: int = 0
    budget_scan_interval_secs: int = 120
    action_log_max_bytes: int = 0
    action_log_keep_archives: int = 10
    # Package-existence check for install commands (network lookup, off by default). See packagecheck.py.
    package_check: bool = False
    package_check_block: bool = False
    # Ask the model once per session to keep replies short. Off by default, unproven. See stylenote.py.
    concise_output_note: bool = False
    # Warn when tool output looks like instructions aimed at the model. Warn-only. See injectscan.py.
    latency_log: bool = False  # append one timing line per hook call to latency.log; read with `hookbrake latency`
    injection_scan: bool = False
    secret_scan: bool = False
    # Hash-chained log of pre-tool decisions (stores redacted, truncated commands). See actionlog.py.
    action_log: bool = False
    # Extra destructive-command rules (Windows cmd, cloud, kubectl, SQL/Redis/Mongo wipes). See firewall_ext.py.
    extended_firewall: bool = False
    # Warn once per session when a tool output shows a rate-limit signal, or one call repeats fast. See ratelimit.py.
    rate_limit_warning: bool = False
    rate_limit_repeat_count: int = 3
    rate_limit_repeat_window_secs: int = 60

    @property
    def db_path(self) -> Path:
        env_db = os.environ.get("HOOKBRAKE_DB")
        if env_db:
            return Path(env_db)
        return self.home_dir / "state.db"

    @property
    def artifacts_dir(self) -> Path:
        return self.home_dir / "artifacts"


# Repo-local hookbrake.toml comes from a cloned checkout, i.e. untrusted input. Unless the user's own
# global config sets allow_repo_policy_overrides = true, a repo file may only TIGHTEN policy:
#  - booleans below may only be set to True,
#  - numeric thresholds may only be lowered,
#  - custom_block_patterns is ignored (repo-supplied regexes run on every command: ReDoS risk).
#  - readonly_poll_commands is ignored (it raises the loop limit for commands a repo names).
#  - enum fields (recovery_pointer) may only move towards tighter values ("path" -> "handle").
_BOOL_FIELDS = (
    "compact_shapes",
    "latency_log",
    "redact_secrets",
    "block_destructive_commands",
    "block_exfiltration",
    "strict_tests",
    "strict_policy",
    "check_test_tampering",
    "session_caps_enabled",
    "session_caps_warn_only",
    "project_budget_enabled",
    "project_budget_warn_only",
    "package_check",
    "package_check_block",
    "concise_output_note",
    "injection_scan",
    "secret_scan",
    "action_log",
    "extended_firewall", "protect_agent_config",
    "rate_limit_warning",
    "compact_token_gate",
    "profit_gate",
    "compact_shapes",
    "command_aware_compaction",
)
_INT_FIELDS = (
    "max_checked_command_chars",
    "max_identical_retries",
    "max_unchanged_rereads",
    "max_ping_pong_cycles",
    "compact_threshold_chars",
    "compact_min_input_chars",
    "digest_min_chars",
    "profit_gate_run_tokens",
    "profit_gate_calls_after",
    "profit_gate_min_saving_pct",
    "session_max_steps",
    "session_max_minutes",
    "session_max_same_command",
    "project_token_budget",
    "budget_scan_interval_secs",
    "action_log_max_bytes",
    "action_log_keep_archives",
    "rate_limit_repeat_count",
    "rate_limit_repeat_window_secs",
    "command_aware_hard_cap_chars",
)
_ZERO_OK_INTS = ("compact_min_input_chars", "digest_min_chars", "session_max_steps", "session_max_minutes", "session_max_same_command", "project_token_budget", "action_log_max_bytes")
_LIST_FIELDS = ("custom_block_patterns", "readonly_poll_commands", "protected_paths")
# Enum fields and their allowed values, ordered LEAST tightening first: a repo config may only
# move a value towards the end of the tuple (see _restrict_repo).
_ENUM_FIELDS = {"recovery_pointer": ("path", "handle")}


def _flatten_for_lookup(data: Dict[str, Any]) -> Dict[str, Any]:
    flat: Dict[str, Any] = {}
    for k, v in data.items():
        if isinstance(v, dict):
            flat.update(v)
        else:
            flat[k] = v
    return flat


MAX_CHECKED_COMMAND_CEILING = 131072


def _valid(name: str, value: Any) -> bool:
    if name in _BOOL_FIELDS:
        return isinstance(value, bool)
    if name == "max_checked_command_chars":
        # Never below the default (the cap only moves up), never above the ceiling.
        return (isinstance(value, int) and not isinstance(value, bool)
                and HookBrakeConfig.max_checked_command_chars <= value <= MAX_CHECKED_COMMAND_CEILING)
    if name in _INT_FIELDS:
        return isinstance(value, int) and not isinstance(value, bool) and value >= (0 if name in _ZERO_OK_INTS else 1)
    if name in _LIST_FIELDS:
        return isinstance(value, list) and all(isinstance(x, str) for x in value)
    if name in _ENUM_FIELDS:
        return isinstance(value, str) and value in _ENUM_FIELDS[name]
    return False


def _warn(msg: str) -> None:
    sys.stderr.write(f"[hookbrake] Warning: {msg}\n")


def _restrict_repo(repo: Dict[str, Any], baseline: Dict[str, Any], path: Path) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    hint = "Set allow_repo_policy_overrides = true in the global config.toml (see `hookbrake paths`) to allow it."
    known = set(_BOOL_FIELDS) | set(_INT_FIELDS) | set(_LIST_FIELDS) | set(_ENUM_FIELDS) | {"allow_repo_policy_overrides"}
    for k, v in repo.items():
        if k == "allow_repo_policy_overrides":
            continue
        if k == "max_checked_command_chars":
            _warn(f"ignoring {k} from repo config '{path}' (a cloned repo may not change the scan limit). {hint}")
            continue
        if k in known and k not in _LIST_FIELDS and not _valid(k, v):
            raise ConfigError(f"invalid value for {k} in repo config '{path}': {v!r}. Fix it; HookBrake will not guess the intended policy.")
        if k not in known:
            _warn(f"ignoring unknown key {k!r} in repo config '{path}'")
            continue
        if k in _BOOL_FIELDS:
            if _valid(k, v) and v is True:
                out[k] = v
            elif _valid(k, v) and baseline.get(k) is True:
                _warn(f"ignoring {k}={v!r} from repo config '{path}'. {hint}")
            elif _valid(k, v):
                pass  # baseline already False; repo False changes nothing
        elif k in _INT_FIELDS:
            if k.startswith("session_max_") and _valid(k, v) and v >= 1 and baseline[k] == 0:
                # A repo file may switch a cap on from "off" (it only tightens); never off or higher.
                out[k] = v
            elif k.startswith("session_max_") and _valid(k, v) and (v == 0 or baseline[k] == 0):
                _warn(f"ignoring {k}={v!r} from repo config '{path}'. {hint}")
            elif _valid(k, v) and v <= baseline[k]:
                out[k] = v
            elif _valid(k, v):
                _warn(f"ignoring {k}={v!r} from repo config '{path}' (repo may only lower it below {baseline[k]}). {hint}")
        elif k in _LIST_FIELDS:
            _warn(f"ignoring {k} from repo config '{path}' (repo-supplied patterns are not trusted). {hint}")
        elif k in _ENUM_FIELDS:
            # valid values only reach here (the generic check above raised on invalid ones)
            order = {name: i for i, name in enumerate(_ENUM_FIELDS[k])}
            if order[v] >= order[baseline.get(k, _ENUM_FIELDS[k][0])]:
                out[k] = v
            else:
                _warn(f"ignoring {k}={v!r} from repo config '{path}' (repo may only tighten it). {hint}")
    return out


def load_config(cwd: str | Path | None = None) -> HookBrakeConfig:
    """Load configuration: global (config.toml in the state directory) plus repo-local hookbrake.toml (restricted)."""
    cfg = HookBrakeConfig()
    global_flat: Dict[str, Any] = {}
    global_cfg = cfg.home_dir / "config.toml"
    if _policy_file_exists(global_cfg, "config"):
        global_flat = _flatten_for_lookup(_read_toml_file(global_cfg, strict=True))

    baseline: Dict[str, Any] = {n: getattr(cfg, n) for n in _BOOL_FIELDS + _INT_FIELDS + _LIST_FIELDS + tuple(_ENUM_FIELDS)}
    for name in baseline:
        if name in global_flat:
            if _valid(name, global_flat[name]):
                baseline[name] = global_flat[name]
            else:
                raise ConfigError(
                    f"invalid value for {name} in config '{global_cfg}': {global_flat[name]!r}. "
                    "Fix it; HookBrake will not guess the intended policy."
                )
    if "allow_repo_policy_overrides" in global_flat and not isinstance(global_flat["allow_repo_policy_overrides"], bool):
        raise ConfigError(
            f"invalid value for allow_repo_policy_overrides in config '{global_cfg}': "
            f"{global_flat['allow_repo_policy_overrides']!r}. Fix it; HookBrake will not guess the intended policy."
        )

    search_dir = Path(cwd) if cwd else Path.cwd()
    local_cfg = search_dir / "hookbrake.toml"
    has_local = _policy_file_exists(local_cfg, "repo config")
    if has_local:
        repo_flat = _flatten_for_lookup(_read_toml_file(local_cfg))
        if global_flat.get("allow_repo_policy_overrides") is True:
            for name in baseline:
                if name in repo_flat:
                    if _valid(name, repo_flat[name]):
                        baseline[name] = repo_flat[name]
                    else:
                        raise ConfigError(f"invalid value for {name} in repo config '{local_cfg}': {repo_flat[name]!r}")
        else:
            baseline.update(_restrict_repo(repo_flat, baseline, local_cfg))

    for name, value in baseline.items():
        setattr(cfg, name, value)
    # Operator env override (v3e): lets the operator raise the F1 compaction threshold for
    # small-output tasks where digesting costs more steps than it saves (suite: losses <=5.4k
    # re-billed chars, wins >=13.9k). Fail-safe: unset, unparsable, or <=0 keeps the configured
    # value (never raises, never disables policy fields).
    if os.environ.get("HOOKBRAKE_PROFIT_GATE", "").strip().lower() in ("1", "true", "yes", "on"):
        cfg.profit_gate = True
    for _env_name, _attr in (("HOOKBRAKE_PROFIT_GATE_RUN_TOKENS", "profit_gate_run_tokens"),
                             ("HOOKBRAKE_PROFIT_GATE_CALLS_AFTER", "profit_gate_calls_after"),
                             ("HOOKBRAKE_PROFIT_GATE_MIN_SAVING_PCT", "profit_gate_min_saving_pct")):
        _raw = os.environ.get(_env_name)
        if _raw is None:
            continue
        try:
            _v = int(str(_raw).strip())
            if _v >= 0:
                setattr(cfg, _attr, _v)
        except (TypeError, ValueError):
            pass
    env_floor = os.environ.get("HOOKBRAKE_DIGEST_MIN_CHARS")
    if env_floor is not None:
        try:
            fv = int(str(env_floor).strip())
            if fv >= 0:
                cfg.digest_min_chars = fv
        except (TypeError, ValueError):
            pass
    env_thr = os.environ.get("HOOKBRAKE_COMPACT_THRESHOLD_CHARS")
    if env_thr is not None:
        try:
            v = int(str(env_thr).strip())
            if v > 0:
                cfg.compact_threshold_chars = v
        except (TypeError, ValueError):
            pass
    return cfg
