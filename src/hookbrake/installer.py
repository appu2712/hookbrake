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


def _hook_command(harness: str) -> str:
    exe = sys.executable or "python"
    return f'"{exe}" -c "{_LAUNCH_CODE}" hook --harness {harness}'


def _is_hookbrake_command(command: object) -> bool:
    """True only for commands that ARE HookBrake's hook entry point:
    `<python> -m hookbrake[.cli] hook ...` or `hookbrake[.exe] hook ...`.
    Not `hookbrake audit/stats`, not other programs or text that merely mention hookbrake."""
    import os
    import shlex

    text = str(command).strip()
    try:
        tokens = shlex.split(text, posix=(os.name != "nt"))
    except ValueError:
        return False
    tokens = [t.strip('"\'') for t in tokens]
    if len(tokens) >= 4 and tokens[1] == "-m" and tokens[2] in ("hookbrake", "hookbrake.cli") and tokens[3] == "hook":
        return True
    if len(tokens) >= 4 and tokens[1] == "-c" and "from hookbrake.cli import main" in tokens[2] and tokens[3] == "hook":
        return True
    if len(tokens) >= 2:
        base = re.split(r"[\\/]", tokens[0])[-1].lower()
        if base in ("hookbrake", "hookbrake.exe") and tokens[1] == "hook":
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
            cleaned.append(
                {
                    "matcher": ".*",
                    "hooks": [{"type": "command", "command": cmd, "timeout": _HOOK_TIMEOUT[harness]}],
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
        if mode != "guard":
            cleaned.append({"matcher": "Bash", "hooks": [{"type": "command", "command": _hook_command("codex"), "timeout": 30}]})
        if mode in ("guard", "full"):
            cleaned.append({"matcher": "apply_patch", "hooks": [{"type": "command", "command": _hook_command("codex"), "timeout": 30}]})
    if cleaned:
        hooks["PreToolUse"] = cleaned
    elif "PreToolUse" in hooks:
        del hooks["PreToolUse"]
    _write_json(hooks_path, data)
    _exclude_from_git_status(hooks_path)
    return "uninstalled" if uninstall else "installed"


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
    project_dir: Path | None = None,
) -> Dict[str, str]:
    """Install or remove HookBrake hooks across selected coding-agent harnesses."""
    home = home_override or Path.home()
    results: Dict[str, str] = {}
    if claude:
        status = _upsert_claude_or_gemini(
            home / ".claude" / "settings.json",
            "claude",
            ["PreToolUse", "PostToolUse"],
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
        results["antigravity"] = _upsert_antigravity(base / ".agents" / "hooks.json", uninstall=uninstall)
        if project_dir is None and base != Path.cwd():
            results["antigravity"] += f" (workspace root {base}, not the current directory)"
    if codex:
        base = project_dir or _workspace_root(Path.cwd())
        results["codex"] = _upsert_codex(base / ".codex" / "hooks.json", uninstall=uninstall)
    return results
