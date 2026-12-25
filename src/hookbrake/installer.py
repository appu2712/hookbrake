"""Idempotent hook configuration installer for Claude Code, Gemini CLI, and Cursor."""

from __future__ import annotations

import json
import re
import shutil
import os
import sys
from pathlib import Path
from typing import Any, Dict, List


# `python -m ...` and `python -c ...` put the current directory first on the import path (as an empty entry), and a
# hook runs in the project directory, so a project file such as json.py or tomli.py could be imported before any
# policy is read. This launcher drops only the empty entries Python adds for the current directory, then imports
# HookBrake. It does not touch explicit entries (PYTHONPATH, site-packages, user site, editable installs), so an
# explicit PYTHONPATH that points at the project directory, or at '.', still lets that directory be imported. It
# uses no quote characters so the command survives JSON and shell quoting, and no getcwd call, so a deleted
# working directory does not matter.
_LAUNCH_CODE = "import sys;sys.path[:]=[p for p in sys.path if p];from hookbrake.cli import main;sys.exit(main())"

#: The subcommands the installer wires. Both are HookBrake's own entry points and both must be recognised when a
#: settings file is rewritten, or a second install appends a duplicate and an uninstall leaves one behind.
_ENTRY_SUBCOMMANDS = ("hook", "session-start")


def _hook_command(harness: str) -> str:
    exe = sys.executable or "python"
    return f'"{exe}" -c "{_LAUNCH_CODE}" hook --harness {harness}'


def _session_command(harness: str) -> str:
    """The SessionStart entry point.

    A separate command because it does a different job: it records that the host loaded the hook at all, and says one
    plain line when the deny path has never been proven on this host. That is the half of the 592,771-token failure a
    pre-tool check cannot catch: a hook that never loads never denies, and never looks wrong.
    """
    exe = sys.executable or "python"
    return f'"{exe}" -c "{_LAUNCH_CODE}" session-start --harness {harness}'


def _is_hookbrake_command(command: object) -> bool:
    """True only for commands that ARE HookBrake's own entry points:
    `<python> -m hookbrake[.cli] <hook|session-start> ...` or `hookbrake[.exe] <hook|session-start> ...`.
    Not `hookbrake audit/stats`, not other programs or text that merely mention hookbrake."""
    import os
    import shlex

    text = str(command).strip()
    try:
        tokens = shlex.split(text, posix=(os.name != "nt"))
    except ValueError:
        return False
    tokens = [t.strip('"\'') for t in tokens]
    if len(tokens) >= 4 and tokens[1] == "-m" and tokens[2] in ("hookbrake", "hookbrake.cli") and tokens[3] in _ENTRY_SUBCOMMANDS:
        return True
    if len(tokens) >= 4 and tokens[1] == "-c" and "from hookbrake.cli import main" in tokens[2] and tokens[3] in _ENTRY_SUBCOMMANDS:
        return True
    if len(tokens) >= 2:
        base = re.split(r"[\\/]", tokens[0])[-1].lower()
        if base in ("hookbrake", "hookbrake.exe") and tokens[1] in _ENTRY_SUBCOMMANDS:
            return True
    return False


def _backup_file(path: Path) -> None:
    if path.is_file():
        bak = path.with_suffix(path.suffix + ".hookbrake.bak")
        if not bak.exists():
            shutil.copy2(path, bak)


def _strip_jsonc_and_trailing_commas(text: str) -> str:
    """Best-effort normalization for human-edited settings.json with // comments or trailing commas."""
    lines = []
    for ln in text.splitlines():
        # Strip full-line or simple trailing // comments outside URLs
        stripped = re.sub(r"(^|\s)//.*$", "", ln)
        lines.append(stripped)
    cleaned = "\n".join(lines)
    # Remove trailing commas before } or ]
    return re.sub(r",(\s*[}\]])", r"\1", cleaned)


def _read_json(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    raw_bytes = path.read_bytes()
    if not raw_bytes.strip():
        return {}
    try:
        raw = raw_bytes.decode("utf-8-sig").strip()
    except UnicodeDecodeError as exc:
        # Rewriting would turn the bad bytes into U+FFFD and change the user's settings.
        raise ValueError(f"'{path}' is not valid UTF-8 ({exc.reason} at byte {exc.start}). File not changed; fix it first.") from exc
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        try:
            parsed = json.loads(_strip_jsonc_and_trailing_commas(raw))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in '{path}': {exc}. Backup untouched; fix JSON syntax first.") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object in '{path}', got {type(parsed).__name__}.")
    return parsed


def _hooks_object(data: Dict[str, Any], path: Path) -> Dict[str, Any]:
    """Return data["hooks"], creating it when absent; a value that is not an object is an error, not a crash."""
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError(f"Expected 'hooks' in '{path}' to be a JSON object, got {type(hooks).__name__}. File not changed; fix it first.")
    return hooks


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


# Units differ per vendor: Claude Code hook timeout is seconds; Gemini CLI hook timeout is milliseconds
# (https://geminicli.com/docs/hooks/reference/). Both mean a 5 second budget.
_HOOK_TIMEOUT = {"claude": 5, "gemini": 5000}


def _upsert_claude_or_gemini(
    settings_path: Path,
    harness: str,
    event_names: List[str],
    uninstall: bool = False,
) -> str:
    _backup_file(settings_path)
    data = _read_json(settings_path)
    hooks = _hooks_object(data, settings_path)
    cmd = _hook_command(harness)

    for ev in event_names:
        entries = hooks.get(ev, [])
        if not isinstance(entries, list):
            raise ValueError(f"Expected hooks.{ev} in '%s' to be a JSON list, got {type(entries).__name__}. File not changed; fix it first." % settings_path)
        cleaned = []
        for entry in entries:
            inner = entry.get("hooks", []) if isinstance(entry, dict) else []
            if isinstance(entry, dict) and isinstance(inner, list) and any(
                isinstance(h, dict) and _is_hookbrake_command(h.get("command", "")) for h in inner
            ):
                # Remove only HookBrake's own hook; keep any foreign hooks sharing the entry.
                kept = [h for h in inner if not (isinstance(h, dict) and _is_hookbrake_command(h.get("command", "")))]
                if kept:
                    new_entry = dict(entry)
                    new_entry["hooks"] = kept
                    cleaned.append(new_entry)
                continue
            cleaned.append(entry)

        if not uninstall:
            ev_cmd = _session_command(harness) if ev == "SessionStart" else cmd
            cleaned.append(
                {
                    "matcher": ".*",
                    "hooks": [{"type": "command", "command": ev_cmd, "timeout": _HOOK_TIMEOUT[harness]}],
                }
            )
        if cleaned:
            hooks[ev] = cleaned
        elif ev in hooks:
            del hooks[ev]

    if not hooks and "hooks" in data:
        del data["hooks"]

    _write_json(settings_path, data)
    return "uninstalled" if uninstall else "installed"


def _upsert_cursor(hooks_path: Path, uninstall: bool = False) -> str:
    _backup_file(hooks_path)
    data = _read_json(hooks_path)
    if "version" not in data:
        data["version"] = 1
    hooks = _hooks_object(data, hooks_path)
    cmd = _hook_command("cursor")

    for ev in ("beforeShellExecution", "afterShellExecution", "beforeMCPExecution", "afterMCPExecution"):
        entries = hooks.get(ev, [])
        if not isinstance(entries, list):
            raise ValueError(f"Expected hooks.{ev} in '%s' to be a JSON list, got {type(entries).__name__}. File not changed; fix it first." % hooks_path)
        cleaned = [e for e in entries if not (isinstance(e, dict) and _is_hookbrake_command(e.get("command", "")))]
        if not uninstall:
            cleaned.append({"command": cmd})
        if cleaned:
            hooks[ev] = cleaned
        elif ev in hooks:
            del hooks[ev]

    _write_json(hooks_path, data)
    return "uninstalled" if uninstall else "installed"


def _workspace_root(start: Path) -> Path:
    """Nearest parent holding .agents or .git (agy reads <workspace>/.agents/hooks.json); the start directory when none does."""
    for d in (start, *start.parents):
        if (d / ".agents").is_dir() or (d / ".git").exists():
            return d
    return start


# The Agent Plugins 1.1.0 shape, as the Antigravity CLI 1.6.1 reads it. From 1.6.1 a workspace hook file is loaded and
# then not executed unless it is a plugin carrying these two schemas: the host's own strings are "Ignoring hooks of plugin
# %s: hooks.json $schema is %q, want %q" and "fail-closed plugin hooks at %s require Agent Plugins spec v1.1", and its
# notes say workspace-local hooks load after trusting a folder. A plugin under <workspace>/.agents/plugins/ is the one
# route that stays inside the workspace: no global configuration is touched and removing the directory uninstalls it.
AGENT_PLUGINS_VERSION = "1.1.0"
AGENT_PLUGINS_HOOKS_SCHEMA = f"https://agent-plugins.org/schemas/{AGENT_PLUGINS_VERSION}/hooks.schema.json"
AGENT_PLUGINS_PLUGIN_SCHEMA = f"https://agent-plugins.org/schemas/{AGENT_PLUGINS_VERSION}/plugin.schema.json"
ANTIGRAVITY_PLUGIN_DIR = Path(".agents") / "plugins" / "hookbrake"


PLUGIN_LAUNCHER = "hookbrake-hook"


def _launcher_text() -> str:
    """A launcher inside the plugin directory, because the host's validator accepts only a bare executable name or a
    `./` path inside the plugin for a handler's command.

    It pins the interpreter that generated it and puts HookBrake's own package on the path, so the hook runs this
    installation rather than whatever a PATH lookup happens to find - the fault that once made a session answer
    "hookbrake: command not found".
    """
    package_root = str(Path(__file__).resolve().parents[1])
    return (f"#!{sys.executable or '/usr/bin/env python3'}\n"
            "import sys\n"
            f"sys.path.insert(0, {package_root!r})\n"
            "from hookbrake.cli import main\n"
            "sys.exit(main())\n")


WINDOWS_LAUNCHER = PLUGIN_LAUNCHER + ".cmd"


def _launcher_name() -> str:
    """The launcher file this platform can execute.

    The launcher is a Python script with a shebang, which Windows has no way to run: cmd.exe finds no executable
    there and the host's call fails with "The system cannot find the file specified", so on Windows the hook never
    ran at all - the guard was absent on that host, silently. Windows gets a .cmd wrapper beside the script, and the
    plugin's command names the wrapper.
    """
    return WINDOWS_LAUNCHER if os.name == "nt" else PLUGIN_LAUNCHER


def _windows_launcher_text() -> str:
    """A .cmd wrapper that runs the pinned interpreter on the script next to it, passing the host's arguments on."""
    return ('@echo off\r\n'
            f'"{sys.executable}" "%~dp0{PLUGIN_LAUNCHER}" %*\r\n')


def _hook_tokens(harness: str) -> tuple:
    """The hook entry point in the plugin schema's `command` and `args` form, with no shell quoting at all."""
    return (f"./{_launcher_name()}", ["hook", "--harness", harness])


def _plugin_manifest() -> Dict[str, Any]:
    from . import __version__ as version
    return {"$schema": AGENT_PLUGINS_PLUGIN_SCHEMA, "name": "hookbrake", "version": str(version),
            "displayName": "HookBrake", "description": "Compacts and guards the output of the commands an agent runs."}


def _plugin_hooks() -> Dict[str, Any]:
    """The 1.1.0 hooks document: no matchers, one handler per event.

    The legacy workspace file used {"matcher": ..., "hooks": [...]}, which the 1.1.0 schema does not allow: a handler is
    {command, args} and `additionalProperties` is false. The host reads the tool name and input from the event itself.
    """
    command, args = _hook_tokens("antigravity")
    handler = {"command": command, "args": list(args)}
    return {"$schema": AGENT_PLUGINS_HOOKS_SCHEMA,
            "hooks": {"PreToolUse": [dict(handler)], "PostToolUse": [dict(handler)]}}


def _plugin_readme() -> str:
    """What this directory is, and the one host fact a user would otherwise have to rediscover.

    Host 1.6.1 loads a workspace `.agents/hooks.json` and does not execute it; the plugin is what runs. It reads Agent
    Plugins plugins only while the `enable-agent-plugins-spec` and `enable-agent-plugins-spec-1-1` flags are on, and in
    1.6.1 both are on by default: its own defaults table carries `"enable-agent-plugins-spec": true` and
    `"enable-agent-plugins-spec-1-1": true` (read from the binary on 19 December 2026). So a user has nothing to enable.
    If a future host turns them off, this file is where to look first.
    """
    return (
        "# HookBrake hook for the Antigravity CLI\n\n"
        "This directory is an Agent Plugins 1.1.0 plugin. The Antigravity CLI 1.6.1 and later load hooks from a plugin\n"
        "like this one; a plain `.agents/hooks.json` is loaded and then not executed.\n\n"
        "What it needs from the host: the `enable-agent-plugins-spec` and `enable-agent-plugins-spec-1-1` flags.\n"
        "**Both are on by default in 1.6.1** - its defaults table sets both to true - so nothing has to be enabled.\n"
        "If a later host ships them off, set them for the session (`agy --settings`) or in the host's own settings.\n\n"
        "Uninstall: `hookbrake install --antigravity --uninstall` in this workspace, or delete this directory.\n"
        "Nothing outside the workspace is written, and no global host configuration is touched.\n")


ANTIGRAVITY_PLUGINS_INDEX = Path(".agents") / "plugins.json"


def _upsert_plugins_index(root: Path, uninstall: bool = False) -> str:
    """List the plugin directory in the workspace's own plugins.json.

    The host's notes say a workspace `plugins.json` "enable[s] specific plugins or inherit[s] them from shared", and its
    changelog describes an entry as a directory whose items are loaded directly, so the entry here is the directory
    `.agents/plugins` rather than the plugin inside it. Only this entry is touched: any other entry in the file is left
    exactly as it was, and on uninstall only this entry is removed.
    """
    index = Path(root) / ANTIGRAVITY_PLUGINS_INDEX
    entry = ".agents/plugins"
    data: Dict[str, Any] = {}
    if index.exists():
        try:
            data = json.loads(index.read_text(encoding="utf-8")) or {}
        except ValueError:
            return "not written: .agents/plugins.json is not valid JSON and was left alone"
    if not isinstance(data, dict):
        return "not written: .agents/plugins.json is not a JSON object and was left alone"
    entries = data.get("plugins")
    if entries is None:
        entries = []
    if not isinstance(entries, list):
        return "not written: the plugins list in .agents/plugins.json is not a list and was left alone"
    if uninstall:
        if entry not in entries:
            return "not installed"
        entries = [e for e in entries if e != entry]
    elif entry not in entries:
        entries = [*entries, entry]
    else:
        return "installed"
    if entries:
        data["plugins"] = entries
    else:
        data.pop("plugins", None)
    if data:
        _write_json(index, data)
    elif index.exists():
        index.unlink()
    # Two paths reach here: the entry was added, or the entry was removed. They are different outcomes and the report
    # says which one happened; returning "installed" for both told a user the index was installed after an uninstall
    # removed it, and a report nobody goes back to check is the sentence this project keeps finding.
    return "uninstalled" if uninstall else "installed"


def _upsert_antigravity_plugin(root: Path, uninstall: bool = False) -> str:
    """Write (or remove) the workspace plugin that carries HookBrake's hooks for Antigravity 1.6.1 and later."""
    plugin_dir = Path(root) / ANTIGRAVITY_PLUGIN_DIR
    if uninstall:
        if plugin_dir.is_dir():
            shutil.rmtree(plugin_dir)
            return "uninstalled"
        return "not installed"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "README.md").write_text(_plugin_readme(), encoding="utf-8")
    launcher = plugin_dir / PLUGIN_LAUNCHER
    launcher.write_text(_launcher_text(), encoding="utf-8")
    launcher.chmod(0o755)
    if os.name == "nt":
        wrapper = plugin_dir / WINDOWS_LAUNCHER
        wrapper.write_text(_windows_launcher_text(), encoding="utf-8", newline="")
        # The .py script is named without an extension for the POSIX host; the wrapper needs a path it can pass to
        # the interpreter, which is what "%~dp0hookbrake-hook" already is.

    _write_json(plugin_dir / "plugin.json", _plugin_manifest())
    _write_json(plugin_dir / "hooks.json", _plugin_hooks())
    return "installed"


def _upsert_antigravity(hooks_path: Path, uninstall: bool = False) -> str:
    """Antigravity CLI loads <project>/.agents/hooks.json (a map of hook name to events); hooks placed in its settings.json are not loaded.
    Only the "hookbrake" entry is touched. No permission rules are added."""
    _backup_file(hooks_path)
    data = _read_json(hooks_path)
    existing = data.get("hookbrake")
    if uninstall:
        if existing is not None:
            del data["hookbrake"]
            if data:
                _write_json(hooks_path, data)
            else:
                _write_json(hooks_path, {})
        return "uninstalled"
    hook = {"type": "command", "command": _hook_command("antigravity"), "timeout": 30}
    # One entry per tool keeps each matcher a plain tool name, which works whether or not a regex is allowed.
    data["hookbrake"] = {
        "PreToolUse": [{"matcher": tool, "hooks": [dict(hook)]} for tool in ("run_command", "write_file", "edit_file")]
    }
    _write_json(hooks_path, data)
    return "installed"


def _upsert_codex(hooks_path: Path, uninstall: bool = False) -> str:
    """Codex CLI loads <project>/.codex/hooks.json (trusted projects only). Only HookBrake's own Bash entry is touched."""
    _backup_file(hooks_path)
    data = _read_json(hooks_path)
    hooks = _hooks_object(data, hooks_path)
    entries = hooks.get("PreToolUse", [])
    if not isinstance(entries, list):
        raise ValueError(f"Expected hooks.PreToolUse in '{hooks_path}' to be a JSON list. File not changed; fix it first.")

    def _ours(e: object) -> bool:
        return isinstance(e, dict) and any(
            isinstance(h, dict) and _is_hookbrake_command(h.get("command", "")) for h in (e.get("hooks") or [])
        )

    cleaned = [e for e in entries if not _ours(e)]
    if not uninstall:
        mode = os.environ.get("HOOKBRAKE_CODEX_MODE", "")
        # onFailure: block, because Codex defaults it to continue. A PreToolUse handler that crashes, times out or
        # prints JSON the host cannot parse is recorded as FAILED, and a failed handler lets the tool run. With this
        # set, a failed check denies instead. The handler must stay synchronous - an async handler cannot apply
        # control effects on this host, so both the deny path and this setting would be inert.
        hook = {"type": "command", "command": _hook_command("codex"), "timeout": 30, "onFailure": "block"}
        if mode != "guard":
            cleaned.append({"matcher": "Bash", "hooks": [dict(hook)]})
        if mode in ("guard", "full"):
            cleaned.append({"matcher": "apply_patch", "hooks": [dict(hook)]})
    if cleaned:
        hooks["PreToolUse"] = cleaned
    elif "PreToolUse" in hooks:
        del hooks["PreToolUse"]
    # SessionStart: the liveness record. Codex loads hooks for trusted projects only, which is exactly the condition
    # that once failed silently; a session-start record is the earliest evidence that the file is being read at all.
    session_entries = hooks.get("SessionStart", [])
    if not isinstance(session_entries, list):
        raise ValueError(f"Expected hooks.SessionStart in '{hooks_path}' to be a JSON list. File not changed; fix it first.")
    session_cleaned = [e for e in session_entries if not _ours(e)]
    if not uninstall:
        session_cleaned.append({"hooks": [{"type": "command", "command": _session_command("codex"), "timeout": 30}]})
    if session_cleaned:
        hooks["SessionStart"] = session_cleaned
    elif "SessionStart" in hooks:
        del hooks["SessionStart"]
    _write_json(hooks_path, data)
    _exclude_from_git_status(hooks_path)
    return "uninstalled" if uninstall else "installed"


GROK_OPT_IN = "HOOKBRAKE_GROK_EXPERIMENTAL"


def grok_adapter_enabled() -> bool:
    """The Grok adapter is prepared, not verified. It runs only when the operator says so."""
    return os.environ.get(GROK_OPT_IN) == "1"


def _upsert_grok(hooks_path: Path, uninstall: bool = False) -> str:
    """Grok Build loads <project>/.grok/hooks; only HookBrake's own entries are touched.

    PREPARED, NOT VERIFIED. The file name and the post-tool field come from one live observation on 14 Dec 2026
    (a 15,982-character MCP result replaced with 5,372, and the model then read a path that exists only in the
    replacement's footer). The pre-tool shape and the file's own schema are assumed to match the Claude-style map
    used by the other project adapters; nothing here has been re-run against a live engine.
    """
    if not uninstall and not grok_adapter_enabled():
        return (f"not installed: the Grok adapter is experimental and disabled by default; set {GROK_OPT_IN}=1 "
                "to write it (prepared from one live observation, never re-verified)")
    _backup_file(hooks_path)
    data = _read_json(hooks_path)
    existing = data.get("hookbrake")
    if uninstall:
        if existing is not None:
            del data["hookbrake"]
            _write_json(hooks_path, data if data else {})
        return "uninstalled"
    hook = {"type": "command", "command": _hook_command("grok"), "timeout": 30}
    data["hookbrake"] = {
        "PreToolUse": [{"matcher": "Bash", "hooks": [dict(hook)]}],
        "PostToolUse": [{"matcher": "Bash", "hooks": [dict(hook)]},
                        {"matcher": "mcp__*", "hooks": [dict(hook)]}],
    }
    _write_json(hooks_path, data)
    return "installed (experimental, prepared from one live observation, not re-verified)"
def _exclude_from_git_status(hooks_path: Path) -> None:
    """Keep our own hook file out of `git status`.

    Codex requires the file at <project>/.codex/hooks.json, so it cannot be moved. The model reads
    `git status` and `ls` constantly, and an untracked file of ours in that output is a line it has
    to read on every run - and an invitation to go looking. A local exclude (`.git/info/exclude`)
    hides it without touching the tracked tree or the user's .gitignore.
    """
    project = hooks_path.parent.parent
    try:
        exclude = project / ".git" / "info" / "exclude"
        if not exclude.parent.is_dir():
            return                              # not a git checkout: nothing to exclude from
        line = ".codex/hooks.json"
        existing = exclude.read_text(encoding="utf-8", errors="replace") if exclude.exists() else ""
        if line in {l.strip() for l in existing.splitlines()}:
            return
        with exclude.open("a", encoding="utf-8") as fh:
            if existing and not existing.endswith("\n"):
                fh.write("\n")
            fh.write("# HookBrake: the Codex hook file is required here but is not part of the project\n")
            fh.write(line + "\n")
    except OSError:
        return                                  # fail open: a missing exclude never breaks an install


def install_hooks(
    claude: bool = False,
    gemini: bool = False,
    cursor: bool = False,
    uninstall: bool = False,
    home_override: Path | None = None,
    antigravity: bool = False,
    codex: bool = False,
    grok: bool = False,
    project_dir: Path | None = None,
) -> Dict[str, str]:
    """Install or remove HookBrake hooks across selected coding-agent harnesses."""
    home = home_override or Path.home()
    results: Dict[str, str] = {}
    if claude:
        status = _upsert_claude_or_gemini(
            home / ".claude" / "settings.json",
            "claude",
            ["PreToolUse", "PostToolUse", "SessionStart"],
            uninstall=uninstall,
        )
        results["claude"] = status
    if gemini:
        status = _upsert_claude_or_gemini(
            home / ".gemini" / "settings.json",
            "gemini",
            ["BeforeTool", "AfterTool"],
            uninstall=uninstall,
        )
        results["gemini"] = status
    if cursor:
        status = _upsert_cursor(home / ".cursor" / "hooks.json", uninstall=uninstall)
        results["cursor"] = status
    if antigravity:
        base = project_dir or _workspace_root(Path.cwd())
        # Both shapes are written, and each host version honours exactly one of them: 1.6.1 and later load the plugin and
        # ignore the legacy workspace file (fail-closed, because its $schema is not the plugin one), and earlier versions
        # load the workspace file and know nothing about plugins. Neither host runs both, so there is no double hook.
        results["antigravity"] = _upsert_antigravity(base / ".agents" / "hooks.json", uninstall=uninstall)
        results["antigravity_plugin"] = _upsert_antigravity_plugin(base, uninstall=uninstall)
        results["antigravity_plugin_index"] = _upsert_plugins_index(base, uninstall=uninstall)
        if project_dir is None and base != Path.cwd():
            results["antigravity"] += f" (workspace root {base}, not the current directory)"
    if codex:
        base = project_dir or _workspace_root(Path.cwd())
        results["codex"] = _upsert_codex(base / ".codex" / "hooks.json", uninstall=uninstall)
    if grok:
        base = project_dir or _workspace_root(Path.cwd())
        results["grok"] = _upsert_grok(base / ".grok" / "hooks", uninstall=uninstall)
    return results
