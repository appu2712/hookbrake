"""Read-only setup report. It never changes files and never claims containment it cannot verify."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List

from .config import HookBrakeConfig

_TOOLS = {
    "claude": ".claude/settings.json",
    "gemini": ".gemini/settings.json",
    "cursor": ".cursor/hooks.json",
}


def run_doctor(home: Path, config: HookBrakeConfig) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    for name, rel in _TOOLS.items():
        path = home / rel
        if not path.exists():
            status, note = "not installed", "settings file not found"
        else:
            try:
                text = path.read_text(encoding="utf-8")
                found = "hookbrake" in text
                status = "hook entry present" if found else "not installed"
                note = (
                    "file text mentions hookbrake; HookBrake did not run the tool to confirm the hook fires"
                    if found
                    else "settings file exists and does not mention hookbrake"
                )
            except OSError as exc:
                status, note = "unknown", f"unreadable: {exc.__class__.__name__}"
            except UnicodeDecodeError:
                status, note = "unknown", "unreadable: not valid UTF-8"
        rows.append({"check": f"{name} hook", "status": status, "detail": f"{path}: {note}"})
    rows.append({"check": "codex cli hook", "status": "unknown", "detail": "no installer; use `hookbrake wrap` and check Codex's own settings"})
    rows.append({"check": "strict_policy", "status": "on" if config.strict_policy else "off", "detail": "extra deny rules and generic secret redaction"})
    for tool in ("claude sandbox", "gemini sandbox", "codex sandbox", "container or VM"):
        rows.append({"check": tool, "status": "unknown", "detail": "HookBrake cannot verify a tool's own sandbox or your container; a config flag does not prove enforcement"})
    return rows


def format_report(rows: List[Dict[str, str]]) -> str:
    return "\n".join(f"{r['check']:<18} {r['status']:<20} {r['detail']}" for r in rows)
