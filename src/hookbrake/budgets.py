"""Per-project token budgets with warn/block alerts.

Session caps (caps.py) count tool calls inside one session. Budgets watch cumulative
TOKENS per project across sessions, read from the same local session logs as
`hookbrake report --by project` (Codex rollout JSONL + Claude Code logs). Off by default.

A project is the working directory's folder name, matching the report. Scans are cached in
the HookBrake home for `budget_scan_interval_secs` so a PreToolUse check costs one file
read. The check reads completed log writes, so it trails the live session: it is a
tripwire, not a meter. Everything fails safe - a scan error skips the check and the
command still runs (features.run_feature).
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from .adapters import HookEvent
from .config import HookBrakeConfig
from .state import StateStore

WARN_FRACTION = 0.8
DEFAULT_SCAN_INTERVAL_SECS = 120
MIN_SCAN_INTERVAL_SECS = 15


@dataclass
class BudgetResult:
    deny: bool = False
    warn: str = ""
    reason: str = ""


def budgets_active(config: HookBrakeConfig) -> bool:
    return bool(getattr(config, "project_budget_enabled", False)) and int(
        getattr(config, "project_token_budget", 0) or 0
    ) > 0


def default_log_paths() -> List[Path]:
    return [
        p
        for p in (Path.home() / ".codex" / "sessions", Path.home() / ".claude" / "projects")
        if p.exists()
    ]


def _cache_path(store: StateStore) -> Path:
    return store.db_path.parent / "budget-cache.json"


def project_token_totals(store: StateStore, interval: int, log_paths: Optional[List[Path]] = None) -> Dict[str, int]:
    """Cumulative input+output tokens per project name, cached for `interval` seconds."""
    cache = _cache_path(store)
    now = time.time()
    try:
        blob = json.loads(cache.read_text(encoding="utf-8"))
        if now - float(blob.get("ts", 0)) < interval and isinstance(blob.get("projects"), dict):
            return {str(k): int(v) for k, v in blob["projects"].items()}
    except (OSError, ValueError, TypeError):
        pass
    from . import project_report

    rep = project_report.build(log_paths if log_paths is not None else default_log_paths())
    totals = {
        str(p["project"]): int(p["input_tokens"]) + int(p["output_tokens"])
        for p in rep["projects"]
    }
    try:
        tmp = cache.with_suffix(".tmp")
        tmp.write_text(json.dumps({"ts": now, "projects": totals}), encoding="utf-8")
        tmp.replace(cache)
        try:
            cache.chmod(0o600)
        except OSError:
            pass
    except OSError:
        pass  # a cache miss next call only costs a rescan; never fail the check over caching
    return totals


def check_budget(
    event: HookEvent,
    store: Optional[StateStore],
    config: HookBrakeConfig,
    log_paths: Optional[List[Path]] = None,
) -> BudgetResult:
    if store is None or not budgets_active(config):
        return BudgetResult()
    if not event.cwd:
        return BudgetResult()
    interval = int(getattr(config, "budget_scan_interval_secs", DEFAULT_SCAN_INTERVAL_SECS) or 0)
    totals = project_token_totals(store, max(MIN_SCAN_INTERVAL_SECS, interval), log_paths)
    name = Path(event.cwd).name or event.cwd
    used = totals.get(name)
    if used is None:
        return BudgetResult()
    limit = int(getattr(config, "project_token_budget", 0))
    warn_only = bool(getattr(config, "project_budget_warn_only", True))

    def _msg(tail: str) -> str:
        return f"[hookbrake:budget] Project '{name}' used {used:,} of {limit:,} budgeted tokens. {tail}"

    if used >= limit:
        if warn_only:
            return BudgetResult(warn=_msg("Budget reached (warn-only: not blocking)."), reason="project-budget")
        return BudgetResult(
            deny=True,
            reason=_msg("Budget reached. Raise or remove the budget in your HookBrake config to continue."),
        )
    if used >= int(limit * WARN_FRACTION):
        return BudgetResult(warn=_msg("Budget nearly reached (80%)."), reason="project-budget-warn")
    return BudgetResult()
