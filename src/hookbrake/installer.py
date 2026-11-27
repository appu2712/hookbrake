"""Idempotent hook configuration installer for Claude Code, Gemini CLI, and Cursor."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List


def _hook_command(harness: str) -> str:
    exe = Path(sys.executable).name or "python"
    return f"{exe} -m hookbrake.cli hook --harness {harness}"


def _backup_file(path: Path) -> None:
    if path.is_file():
        bak = path.with_suffix(path.suffix + ".hookbrake.bak")
        if not bak.exists():
            shutil.copy2(path, bak)


def _read_json(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8").strip()
    return json.loads(raw) if raw else {}


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _upsert_claude_or_gemini(
    settings_path: Path,
    harness: str,
    event_names: List[str],
    uninstall: bool = False,
) -> str:
    _backup_file(settings_path)
    data = _read_json(settings_path)
    hooks = data.setdefault("hooks", {})
    cmd = _hook_command(harness)

    for ev in event_names:
        entries = hooks.get(ev, [])
        if not isinstance(entries, list):
            entries = []
        # Strip any prior hookbrake entries first (ensures idempotency + clean uninstall)
        cleaned = []
        for entry in entries:
            inner = entry.get("hooks", []) if isinstance(entry, dict) else []
            if any("hookbrake" in str(h.get("command", "")) for h in inner if isinstance(h, dict)):
                continue
            cleaned.append(entry)

        if not uninstall:
            cleaned.append(
                {
                    "matcher": ".*",
                    "hooks": [{"type": "command", "command": cmd, "timeout": 5}],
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
    hooks = data.setdefault("hooks", {})
    cmd = _hook_command("cursor")

    for ev in ("beforeShellExecution", "afterShellExecution", "beforeMCPExecution", "afterMCPExecution"):
        entries = hooks.get(ev, [])
        if not isinstance(entries, list):
            entries = []
        cleaned = [e for e in entries if not (isinstance(e, dict) and "hookbrake" in str(e.get("command", "")))]
        if not uninstall:
            cleaned.append({"command": cmd})
        if cleaned:
            hooks[ev] = cleaned
        elif ev in hooks:
            del hooks[ev]

    _write_json(hooks_path, data)
    return "uninstalled" if uninstall else "installed"


def install_hooks(
    claude: bool = False,
    gemini: bool = False,
    cursor: bool = False,
    uninstall: bool = False,
    home_override: Path | None = None,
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
    return results
