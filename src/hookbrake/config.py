"""Configuration loader for HookBrake (Python 3.10+ zero-dependency)."""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
import re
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


def _state_home() -> Path:
    """Where HookBrake keeps its state when the user has not chosen a place.

    Not inside the home directory, because an agent's home is sometimes the project it is working
    in: a guard whose database, artifacts and session files sit in the working tree shows up in
    `git status` and in `ls`, and the agent it is guarding can read all of it. /var/tmp is outside
    every checkout and survives a reboot; the directory is created private to this user.
    """
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("PROGRAMDATA")
        if base:
            return Path(base) / "hookbrake"
        return _home_dir() / ".hookbrake"
    try:
        uid = os.getuid()
    except AttributeError:                     # pragma: no cover - non-POSIX without getuid
        return _home_dir() / ".hookbrake"
    root = Path("/var/tmp") / f"hookbrake-{uid}"
    # One state directory per home directory, so two sandboxes on one machine do not share a
    # database, and a test that invents a HOME gets its own state instead of the real one's.
    tag = hashlib.sha256(str(_home_dir()).encode("utf-8", "replace")).hexdigest()[:12]
    candidate = root / tag
    try:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        candidate.mkdir(mode=0o700, parents=True, exist_ok=True)
        if candidate.is_dir() and os.access(candidate, os.W_OK):
            return candidate
    except OSError:
        pass
    xdg = os.environ.get("XDG_STATE_HOME")
    if xdg:
        return Path(xdg) / "hookbrake"
    return _home_dir() / ".local" / "state" / "hookbrake"


def _home_dir() -> Path:
    """The user's home, or a usable stand-in when the platform cannot name one.

    _home_dir() raises RuntimeError on Windows when neither USERPROFILE nor HOMEDRIVE/HOMEPATH is set - a CI
    runner, a service account - and on Linux when HOME is unset. A guard that cannot find a home still has to
    answer, so this falls back to the environment and then to a per-user directory under the temp dir instead of
    letting the exception reach the hook. The benchmark suite caught exactly this on a Windows runner: every
    command failed with "Could not determine home directory".
    """
    try:
        return Path.home()
    except (RuntimeError, KeyError):
        pass
    for name in ("HOME", "USERPROFILE"):
        value = os.environ.get(name)
        if value:
            return Path(value)
    drive, tail = os.environ.get("HOMEDRIVE"), os.environ.get("HOMEPATH")
    if drive and tail:
        return Path(drive + tail)
    uid = getattr(os, "getuid", None)
    tag = str(uid) if uid is not None else (os.environ.get("USERNAME") or "user")
    return Path(tempfile.gettempdir()) / f"hookbrake-home-{tag}"


def _default_home() -> Path:
    env_home = os.environ.get("HOOKBRAKE_HOME")
    if env_home:
        return Path(env_home)
    legacy = _home_dir() / ".hookbrake"
    # An existing install keeps its config and history where they already are - but only a real one. A bare
    # `exists()` meant anything that ever created the directory captured the install for good: a stray mkdir, a
    # half-finished install, or a component that computed this path differently (repoindex did exactly that).
    if (legacy / "config.toml").exists() or (legacy / "state.db").exists():
        return legacy
    return _state_home()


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
        raise ConfigError(f"malformed {which} '{path}': {exc}{_path_hint(raw, exc)}") from exc


def _path_hint(text: str, exc: Exception) -> str:
    """The sentence a user needs when a path in the file is what broke the parse.

    A Windows path inside a double-quoted TOML string is invalid TOML, because a backslash starts an escape: the same
    file fails on Linux and on Windows, and the platform is not what makes it wrong. The parser is right to refuse it,
    so the fix is a hint rather than leniency - and the hint has to work in both directions, a Windows path arriving on
    a POSIX machine as much as the other way round.
    """
    line_no = getattr(exc, "lineno", None)
    lines = (text or "").splitlines()
    candidates = []
    if isinstance(line_no, int) and 0 < line_no <= len(lines):
        candidates = [lines[line_no - 1]]
    else:
        candidates = [ln for ln in lines if "\\" in ln and '"' in ln]
    for line in candidates:
        if "\\" in line and '"' in line and "'" not in line:
            return (" - a path in a double-quoted TOML string needs its backslashes escaped, or write it in single "
                    "quotes: artifacts_dir = 'C:\\Users\\me\\art'")
    return ""


def strict_redaction_enabled(cfg) -> bool:
    """Should redaction use the strict patterns? True when either strict switch is on.

    Two switches, because they decide different things: `strict_redaction` is about generic credential assignments
    (default on), `strict_policy` is the broader firewall posture (default off). Redaction takes the union, so a user who
    turns on strict policy also gets strict redaction, and a user who turns off strict redaction but leaves strict
    policy on still gets it - the safer reading in both directions.
    """
    return bool(getattr(cfg, "strict_redaction", True) or getattr(cfg, "strict_policy", False))


def artifact_fallback_candidates() -> "list[Path]":
    """Per-user places a full output may be saved, in order, without creating anything."""
    import tempfile

    # A per-user root, not a bare name in a shared directory: the artifact index is stored beside the artifacts
    # directory (artifacts.index_path), so the parent has to be the user's too, or two users on one host share an
    # index and the second one's reads resolve against the first one's rows.
    uid = os.getuid() if hasattr(os, "getuid") else 0
    roots: list[Path] = []
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        roots.append(Path(runtime) / f"hookbrake-{uid}")
    roots.append(Path(tempfile.gettempdir()) / f"hookbrake-{uid}")
    return [root / "artifacts" for root in roots]


def artifact_fallback_dir() -> "Path | None":
    """A per-user place to save a full output when the configured artifact directory cannot be written.

    The rule it serves: the artifact must be openable by the user afterwards and must NOT be readable by the sandboxed
    process that produced it, or the model could read output it never saw. So the candidates are per-user locations
    outside any working tree, and the caller still has to be able to write them. On a host whose sandbox allows writes
    only inside the working tree, every candidate fails the write test, and the caller reports the honest failure
    instead: the full output could not be saved, with the command and the directory named.

    Returns the first candidate this process can write, or None.
    """
    for candidate in artifact_fallback_candidates():
        try:
            candidate.mkdir(mode=0o700, parents=True, exist_ok=True)
            if os.name == "posix":
                os.chmod(candidate.parent, 0o700)
                os.chmod(candidate, 0o700)
            probe = candidate / ".w"
            probe.write_text("", encoding="utf-8")
            probe.unlink()
            return candidate
        except OSError:
            continue
    return None


def workspace_root(start: "str | os.PathLike[str] | None" = None) -> Path:
    """The repository root for `start` (the nearest parent holding .git), else `start` itself."""
    base = Path(start if start is not None else os.getcwd())
    try:
        base = base.resolve()
    except OSError:
        pass
    for candidate in (base, *base.parents):
        if (candidate / ".git").exists():
            return candidate
    return base


def workspace_state_dir(cwd: "str | os.PathLike[str] | None" = None, create: bool = False) -> "Path | None":
    """The in-workspace state directory: `<repo>/.hookbrake`, the one place a sandboxed process can write.

    A host sandbox commonly makes everything outside the working tree read-only, so the token file a rewritten command
    has to read, and the record the wrapper has to append, can only live here. It is NOT where decisions live: a guard
    whose loop-breaker counters or budget records the guarded process could edit is not a guard, so the decision store
    stays in the global home, out of the model's reach.

    Git is kept out of it without touching the user's `.gitignore`: the directory carries its own `.gitignore` holding
    `*`, so `git status` stays clean and `git add -A` cannot stage it. The directory is 0700.
    """
    root = workspace_root(cwd)
    target = root / ".hookbrake"
    if not create:
        # A reader only needs the path. Creating it here would put a `.hookbrake` directory in every checkout anyone
        # merely runs a read-only command in, which is exactly the repo noise this design is trying to bound.
        return target if os.access(root, os.W_OK) else None
    try:
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            os.chmod(target, 0o700)
        ignore = target / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
        return target if os.access(target, os.W_OK) else None
    except OSError:
        return None


def prune_workspace_tokens(directory: "Path | None", keep: int = 200) -> None:
    """Drop all but the newest `keep` token files, so another session's commands do not accumulate in the tree."""
    if directory is None:
        return
    cmds = Path(directory) / "cmds"
    try:
        files = sorted(cmds.glob("*.cmd"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return
    for stale in files[keep:]:
        try:
            stale.unlink()
            stale.with_suffix(".session").unlink()
        except OSError:
            pass


def fallback_state_dir(cwd: "str | os.PathLike[str] | None" = None) -> "Path | None":
    """A writable per-workspace state directory that is never inside the tracked working tree.

    Used when the configured home is unreachable, which is the normal case inside a host sandbox: the process gets a
    read-only home and a writable workspace. The order matters.

    1. A repository's own ``.git`` directory. Git never commits anything inside it, so state and artifacts cannot
       contaminate the repository, cannot be staged by ``git add -A``, and cannot be published by accident.
    2. A per-user runtime or temporary directory keyed by the workspace path, so two workspaces do not share state and
       a non-repository workspace still gets somewhere to write.

    It is deliberately NOT ``<cwd>/.hookbrake``. That path is inside the working tree: it can be committed, it holds
    command lines and artifact paths, and a ``git add -A`` would carry it into a repository.
    """
    base = Path(cwd if cwd is not None else os.getcwd())
    try:
        base = base.resolve()
    except OSError:
        pass
    dot_git = base / ".git"
    # A symlinked .git is refused: following it would write state wherever the link points, which on a shared or
    # attacker-controlled path is exactly the temporary-directory attack this fallback must not enable.
    if not os.path.islink(dot_git):
        if dot_git.is_dir():
            candidate = dot_git / "hookbrake"
            if _owned_by_us(candidate if candidate.exists() else dot_git):
                return candidate
        elif dot_git.is_file():  # a linked worktree: .git is a file naming the real git directory
            try:
                text = dot_git.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                text = ""
            if text.startswith("gitdir:"):
                target = Path(text.split(":", 1)[1].strip())
                if not target.is_absolute():
                    target = base / target
                try:
                    target = target.resolve()
                except OSError:
                    pass
                if not os.path.islink(target):
                    candidate = target / "hookbrake"
                    if _owned_by_us(candidate if candidate.exists() else target):
                        return candidate
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    root = Path(runtime) if runtime and Path(runtime).is_dir() else Path(tempfile.gettempdir())
    uid = os.getuid() if hasattr(os, "getuid") else 0
    key = hashlib.sha1(str(base).encode("utf-8", "replace")).hexdigest()[:12]
    candidate = root / f"hookbrake-{uid}-{key}"
    # A pre-existing path that is a symlink, is not a directory, or belongs to another user is not ours to write to.
    # The caller then runs the command unwrapped, which is the fail-open path rather than a write into someone else's
    # directory.
    if candidate.exists() or candidate.is_symlink():
        if candidate.is_symlink() or not candidate.is_dir() or not _owned_by_us(candidate):
            return None  # type: ignore[return-value]
    return candidate


def _owned_by_us(path: Path) -> bool:
    """True when this process may safely own writes under `path` (POSIX ownership, no-op elsewhere)."""
    if os.name != "posix" or not hasattr(os, "geteuid"):
        return True
    try:
        st = path.stat()
    except OSError:
        return True  # does not exist yet: the mkdir will create it as us, or fail
    return st.st_uid == os.geteuid()


@dataclass
class HookBrakeConfig:
    """Runtime policy and threshold configuration for HookBrake."""

    # Audit finding C19: send the payload once (structuredContent only) instead of twice. The default keeps the
    # duplicate until a live host shows whether it reads the structured field.
    mcp_duplicate_payload: bool = True

    # Fifth directive, section 1: a character comparison is not evidence about tokens, so character-only admission is
    # an explicitly experimental policy and off by default. Turning it on admits a lexically identical candidate whose
    # token-run sequence is unchanged, which is what JSON whitespace removal is; every such decision is recorded with
    # experimental=True so it can never be read as verified token reduction.
    admission_allow_character_floor: bool = False

    # Sixth directive P11: the unified controller. Off by default and shadow-only: even when on, it records the
    # decision it would have made and emits the baseline payload unchanged. There is no live mode to enable.
    controller_enabled: bool = False

    # Fifth directive, section 10: session deduplication. Deliveries are always recorded so the history exists, but a
    # reference is only emitted when the host holds all four conditions below. Each defaults to the conservative
    # answer, because a reference to content the model can no longer see costs a turn to discover.
    session_dedup: bool = True
    host_reference_support: bool = False
    host_recovery_verified: bool = False
    host_truncation_tolerant: bool = False
    host_retains_delivered: bool = False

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
    # Lean digest: the failure lines, the identity of every failure, the counts and the retrieve pointer, with no head
    # or tail context. Off by default. It fires only when it is smaller than `lean_compare_chars` - the size of the
    # output the agent would have produced for itself on that command, which on Codex is a redirect-and-tail of about
    # 1,600 characters. Where the lean digest would be larger than that habit, compaction does not fire at all: handing
    # the model more than its own habit would have is a cost dressed as a saving.
    lean_digest: bool = False
    lean_compare_chars: int = 1600
    # Per-output profit gate (v4h): the cost model from the counted runs decides whether compacting this
    # output is predicted to save or only to hide. Off by default; when on it replaces the fixed threshold
    # rule, with the size floor, the decisive-line keeper and the ratio guard still underneath it.
    profit_gate: bool = False
    profit_gate_run_tokens: int = 120000   # estimate of the run's total tokens (the model's T)
    profit_gate_calls_after: int = 1       # estimate of later calls that re-read the output (N_after)
    # Predicted cost ratio a compaction has to come in at or below (95 = a 5% cost saving). Named for what it is:
    # the 0.5.x name `profit_gate_min_saving_pct` said the opposite of what the number does (audit finding A4).
    profit_gate_max_cost_ratio_pct: int = 95
    # Spec section 1 shadow pass: run the uncertainty-aware net-benefit controller on the same candidate and
    # record its verdict, without changing what is emitted. Off by default, so behaviour is unchanged until the
    # controller's unbounded terms are supplied and it can take the decision itself.
    net_benefit_shadow: bool = False
    # Fail-closed gate: a replacement is used only when a local token estimate says it is smaller (tokens.py).
    compact_token_gate: bool = True
    # Content-type compaction for JSON, diffs and aligned tables, gated per shape (shapes.py).
    # Off by default like every other optional feature on this branch: no agent-level saving is measured yet.
    compact_shapes: bool = False
    # SO-D definition prefetch: append matched definitions to rg/grep output. Off by default: it can only add
    # tokens, and its benefit was never measured in the counted runs (audit finding B2). A repo config may not
    # switch it on (see _restrict_repo): a cloned repo must not be able to grow what the model reads.
    prefetch_definitions: bool = False
    command_aware_compaction: bool = True  # v2: never elide file-read/review output; compact bulk/test output only.
    command_aware_hard_cap_chars: int = 50000  # even "never"-class output is head+tail capped above this size.
    # Read-side allowlist: extra file-name globs whose content is a log/stream, so a read of one is compacted like
    # any bulk output. The built-in list is compactor.DEFAULT_READ_COMPACT_GLOBS (*.log, *.out, *.txt) plus
    # extensionless names; this list adds to it. Names only: content is never sniffed to decide.
    read_compact_globs: List[str] = field(default_factory=list)
    redact_secrets: bool = True
    block_destructive_commands: bool = True
    block_exfiltration: bool = True
    strict_tests: bool = False
    # Strict *redaction* is the default (decision 16 Dec 2026). Generic credential assignments ("password=...",
    # "secret: ...") are redacted before the model sees them and before an artifact is stored, alongside the known token
    # shapes. The cost is named: strict redaction also redacts non-secret assignments in code, so `timeout_token = 30`
    # can come back as `timeout_token = <REDACTED:...>`. That trade is chosen deliberately - a redacted non-secret is an
    # annoyance, a leaked credential in a model's context or in a stored artifact is not. Opt out with
    # `strict_redaction = false`.
    strict_redaction: bool = True
    # Strict *policy* stays off: it is the broader firewall posture (denying `git reset --hard`, `printenv`,
    # `terraform destroy` and the like), and the redaction decision above is deliberately not a decision to start
    # blocking those commands by default. `strict_redaction = true` does not imply `strict_policy = true`.
    strict_policy: bool = False
    check_test_tampering: bool = True
    # Involuntary mode (docs/audit/involuntary-mode-design.md): a session-scoped PATH shim for the shells an agent
    # spawns. Off by default, and off means nothing about an existing install changes: no directory, no PATH entry, no
    # behaviour. Turn it on with `hookbrake features enable shim`; the launcher is `hookbrake shim run -- <host>`.
    shim_enabled: bool = False
    # Model-visible recovery pointer style. "handle" (the default since the sixth directive) prints
    # `hookbrake artifact <id>`, so no local filesystem path reaches model context; "path" prints the
    # artifact's absolute path and is kept for users who set it explicitly. A repo config may tighten
    # path -> handle but never loosen it back.
    recovery_pointer: str = "handle"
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
    # Hosts whose guard the user switched off with `hookbrake disable --host <name>`. It is the documented escape
    # from a fail-closed guard that cannot read a payload, and it is deliberately a file the user edits through a
    # command they run themselves, never an environment variable a model can set for itself.
    disabled_hosts: List[str] = field(default_factory=list)
    # The provenance gate (docs/audit/INJECTION-CONTAINMENT.md). `enforce` stops a consequential action
    # whose arguments came from content the user did not write, `warn` records and allows, `off` records
    # only. Global config only: a repo-local file cannot loosen it, and HOOKBRAKE_DISABLE never reaches it,
    # because a model can put an environment variable in its own command line.
    provenance_gate: str = "enforce"
    provenance_approval_expiry_minutes: int = 15
    # How many commits a push may carry before the credential check refuses to guess. A branch deeper than this is
    # denied with the setting named, because reading it would outlast the hook's time budget.
    push_history_depth: int = 3000
    # Package-existence check for install commands (network lookup, off by default). See packagecheck.py.
    # On by default since the lookups were made concurrent under one 500ms deadline for the whole command: measured
    # at zero false denials across the 1181 benign corpus commands, 152ms typical on an uncached install and 0.4ms
    # warm. It closes nine attack cases the default rule set misses.
    package_check: bool = True
    package_check_block: bool = False
    # Ask the model once per session to keep replies short. Off by default, unproven. See stylenote.py.
    concise_output_note: bool = False
    # Add one cost-pressure instruction to the model's context, once per session. Off by default. Measured on Codex
    # (median 0.906 across five families, 40 pairs); see costpressure.py and docs/measured-results.md.
    cost_pressure_note: bool = False
    # Tell the model, once per session, that `hookbrake ask` answers repository questions in one call. Off by default:
    # it adds a line to a tool output, which is a fidelity change the user should choose.
    agent_tools_hint: bool = False
    # Warn when tool output looks like instructions aimed at the model. Warn-only. See injectscan.py.
    latency_log: bool = False  # append one timing line per hook call to latency.log; read with `hookbrake latency`
    injection_scan: bool = False
    secret_scan: bool = False
    # Hash-chained log of pre-tool decisions (stores redacted, truncated commands). See actionlog.py.
    action_log: bool = False
    # Extra destructive-command rules (Windows cmd, cloud, kubectl, SQL/Redis/Mongo wipes). See firewall_ext.py.
    # On by default since the extended rules were measured at zero false denials across the 1181 benign corpus
    # commands. It closes three attack cases the default rule set misses, needs no network and adds no latency.
    extended_firewall: bool = True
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
#
# allow_repo_policy_overrides is read only from the user's global config and is OFF unless that file says
# `allow_repo_policy_overrides = true`; it is not a field on the config object, so nothing a repo file contains can
# set it. Turning it on means a repo file may LOOSEN policy, including switching guards off, so a repository you
# clone can neuter HookBrake by shipping a hookbrake.toml. It exists for a repository you wrote and control. Leave it
# off and a cloned repo can only make things stricter, which is what tests/test_repo_policy.py pins in both
# directions: the refusal, and the fact that the refusal comes from reading the file rather than from ignoring it.
_BOOL_FIELDS = (
    "compact_shapes",
    "prefetch_definitions",
    "latency_log",
    "redact_secrets",
    "block_destructive_commands",
    "block_exfiltration",
    "strict_tests",
    "strict_policy",
    "strict_redaction",
    "check_test_tampering",
    "session_caps_enabled",
    "session_caps_warn_only",
    "project_budget_enabled",
    "project_budget_warn_only",
    "package_check",
    "package_check_block",
    "concise_output_note",
    "cost_pressure_note",
    "lean_digest",
    "agent_tools_hint",
    "injection_scan",
    "secret_scan",
    "action_log",
    "extended_firewall", "protect_agent_config",
    "rate_limit_warning",
    "compact_token_gate",
    "profit_gate",
    "command_aware_compaction",
    "controller_enabled",
    "shim_enabled",
    # Declared `bool` in the dataclass. It was listed under _INT_FIELDS, so a config that set it to `true` was
    # rejected as an invalid int and the whole file fell back to defaults - the setting could not be turned on at
    # all, and the error named the wrong type.
    "net_benefit_shadow",
)
_INT_FIELDS = (
    "push_history_depth",
    "max_checked_command_chars",
    "max_identical_retries",
    "max_unchanged_rereads",
    "max_ping_pong_cycles",
    "compact_threshold_chars",
    "compact_min_input_chars",
    "digest_min_chars",
    "lean_compare_chars",
    "profit_gate_run_tokens",
    "profit_gate_calls_after",
    "profit_gate_max_cost_ratio_pct",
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
_LIST_FIELDS = ("custom_block_patterns", "readonly_poll_commands", "protected_paths", "disabled_hosts",
                "read_compact_globs")
# Enum fields and their allowed values, ordered LEAST tightening first: a repo config may only
# move a value towards the end of the tuple (see _restrict_repo).
_ENUM_FIELDS = {"recovery_pointer": ("path", "handle"),
                # The provenance gate is policy, so it is an enum with a closed set: an unknown value is a
                # config error rather than a silent fallback to enforce, which would be the strictest reading
                # of a typo.
                "provenance_gate": ("off", "warn", "enforce")}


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
    # The settings file is not always ~/.hookbrake/config.toml: on a fresh install the state lives under
    # /var/tmp/hookbrake-<uid>/<hash>. Name the file the user actually has.
    # The consequence, not a caution: this message appears at the moment a user is most likely to flip the switch,
    # and a warning that names only the upside is an advertisement. Both halves, in one sentence.
    hint = (f"Set allow_repo_policy_overrides = true in {_default_home() / 'config.toml'} to allow this, which also "
            f"lets any repository you open switch guards off.")
    known = set(_BOOL_FIELDS) | set(_INT_FIELDS) | set(_LIST_FIELDS) | set(_ENUM_FIELDS) | {"allow_repo_policy_overrides"}
    for k, v in repo.items():
        if k == "allow_repo_policy_overrides":
            continue
        if k == "prefetch_definitions":
            _warn(f"ignoring {k} from repo config '{path}' (a cloned repo may not switch on speculative output). {hint}")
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


# The four flags that say what the host does with a payload it has already been shown. Each defaults to False because
# none of them is verified. They are deliberately absent from _BOOL_FIELDS: a repo-local hookbrake.toml may set booleans
# to True, and a cloned repository must never be able to switch on reference emission for its own sessions.
_HOST_CONTRACT_FLAGS = ("host_reference_support", "host_recovery_verified",
                        "host_truncation_tolerant", "host_retains_delivered")


def _apply_host_contract_override(cfg: HookBrakeConfig) -> HookBrakeConfig:
    """Assume the host contract for this process only, from HOOKBRAKE_HOST_CONTRACT.

    Operator-only by construction. It is read from the environment after every config file has been loaded, so no file
    can set it, and it only ever raises a flag: a value here cannot lower one that a file turned on. Unknown names are
    named in a warning rather than guessed at, and an unset or empty value changes nothing.
    """
    raw = os.environ.get("HOOKBRAKE_HOST_CONTRACT")
    if not raw:
        return cfg
    wanted = [name.strip() for name in raw.split(",") if name.strip()]
    unknown = [name for name in wanted if name not in _HOST_CONTRACT_FLAGS]
    if unknown:
        _warn("ignoring unknown name(s) in HOOKBRAKE_HOST_CONTRACT: " + ", ".join(unknown)
              + ". Known: " + ", ".join(_HOST_CONTRACT_FLAGS))
    for name in wanted:
        if name in _HOST_CONTRACT_FLAGS:
            setattr(cfg, name, True)
    return cfg


def load_config(cwd: str | Path | None = None) -> HookBrakeConfig:
    """Load configuration: global (~/.hookbrake/config.toml) plus repo-local hookbrake.toml (restricted)."""
    cfg = HookBrakeConfig()
    global_flat: Dict[str, Any] = {}
    global_cfg = cfg.home_dir / "config.toml"
    if _policy_file_exists(global_cfg, "config"):
        global_flat = _flatten_for_lookup(_read_toml_file(global_cfg, strict=True))

    baseline: Dict[str, Any] = {n: getattr(cfg, n) for n in _BOOL_FIELDS + _INT_FIELDS + _LIST_FIELDS + tuple(_ENUM_FIELDS)}
    # A key the tool does not recognise is a typo or a stale name, and silence is how a user loses a setting
    # they think they made. Warn, name the key and the file, and apply the rest of the config as normal.
    _known_global = set(baseline) | {"allow_repo_policy_overrides", "profit_gate_min_saving_pct"}
    for _k in global_flat:
        if _k not in _known_global:
            _warn(f"ignoring unknown key {_k!r} in config '{global_cfg}'")
    for name in baseline:
        if name in global_flat:
            if _valid(name, global_flat[name]):
                baseline[name] = global_flat[name]
            else:
                raise ConfigError(
                    f"invalid value for {name} in config '{global_cfg}': {global_flat[name]!r}. "
                    "Fix it; HookBrake will not guess the intended policy."
                )
    if "profit_gate_min_saving_pct" in global_flat:
        # 0.5.x key, same meaning under a misleading name: carry the value over rather than silently resetting it.
        _legacy = global_flat.pop("profit_gate_min_saving_pct")
        if _valid("profit_gate_max_cost_ratio_pct", _legacy):
            baseline["profit_gate_max_cost_ratio_pct"] = _legacy
            _warn("profit_gate_min_saving_pct is now profit_gate_max_cost_ratio_pct (same value, clearer name); "
                  "the old key still works and is being read as the new one")
        else:
            raise ConfigError(
                f"invalid value for profit_gate_min_saving_pct in config '{global_cfg}': {_legacy!r}. "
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
                             ("HOOKBRAKE_PROFIT_GATE_MAX_COST_RATIO_PCT", "profit_gate_max_cost_ratio_pct"),
                             ("HOOKBRAKE_PROFIT_GATE_MIN_SAVING_PCT", "profit_gate_max_cost_ratio_pct")):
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
    return _apply_host_contract_override(cfg)
