"""Idempotent hook configuration installer for Claude Code, Gemini CLI, and Cursor."""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List


def _hook_command(harness: str) -> str:
    exe = sys.executable or "python"
    return f'"{exe}" -m hookbrake.cli hook --harness {harness}'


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
    raw = raw_bytes.decode("utf-8-sig", errors="replace").strip()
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
