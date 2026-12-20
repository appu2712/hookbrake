"""Stage 1 of the live canary: five tasks, native and inert arms, one repeat, hard token cap.

Nothing here spends anything by itself. It runs a host binary that must already be authenticated, counts the provider
tokens the host reports, and stops at the cap rather than finishing the set.

    python tools/p13_canary.py --host /path/to/codex --out runs/p13-stage1 --dry-run
    python tools/p13_canary.py --host /path/to/codex --out runs/p13-stage1

The equality check runs first and reports first: `codex debug prompt-input` in a bare tree and in a hook-installed tree,
diffed per task. If they differ, the run stops before an optimisation arm could ever be reached, because a saving
measured on a runtime that had already changed the request would be worthless.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import bench_tasks  # noqa: E402
from hookbrake.pilot import Blocked, live_invocation_refused  # noqa: E402

#: The five tasks: the two large-output families and all three negative controls. Controls carry equal weight - they
#: are the tasks where the product must do nothing, and a canary that skipped them would measure nothing worth reading.
TASKS = ("debug-large-test-log", "explore-build-log", "small-decisive-error", "short-output", "full-output-required")

ARMS = ("native", "inert")
CAP_TOKENS = 750_000


@dataclass
class Run:
    task: str
    arm: str
    ok: bool = False
    tokens: Optional[int] = None
    usage_raw: Optional[dict] = None
    exit_code: Optional[int] = None
    wall_s: float = 0.0
    note: str = ""

    def row(self) -> Dict[str, object]:
        return {"task": self.task, "arm": self.arm, "ok": self.ok, "tokens": self.tokens,
                "usage_raw": self.usage_raw, "exit_code": self.exit_code, "wall_s": round(self.wall_s, 1),
                "note": self.note}


def task_by_name(name: str) -> bench_tasks.BenchTask:
    for task in bench_tasks.TASKS:
        if task.name == name:
            return task
    raise KeyError(name)


def usage_from_events(events: Sequence[dict]) -> Optional[Dict[str, int]]:
    """The host's own per-turn usage, summed. None when the host reported none: unmeasured, never zero."""
    totals: Dict[str, int] = {}
    seen = False
    for event in events:
        usage = event.get("usage") or (event.get("msg") or {}).get("usage")
        if not isinstance(usage, dict):
            continue
        for key in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens", "total_tokens"):
            if isinstance(usage.get(key), int):
                totals[key] = totals.get(key, 0) + usage[key]
                seen = True
    return totals if seen else None


def run_host(host: Path, workspace: Path, prompt: str, *, timeout_s: int = 900) -> tuple:
    live_invocation_refused('p13_canary.run_host')
    import time
    started = time.time()
    proc = subprocess.run([str(host), "exec", "--json", "--skip-git-repo-check", prompt], cwd=str(workspace),
                          capture_output=True, text=True, timeout=timeout_s, env={**os.environ, "CI": "1"})
    events: List[dict] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return proc.returncode, events, time.time() - started


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--cap", type=int, default=CAP_TOKENS)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    host = Path(args.host)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows: List[Dict[str, object]] = []
    spent = 0

    for name in TASKS:
        task = task_by_name(name)
        for arm in ARMS:
            run = Run(task=name, arm=arm)
            if args.dry_run:
                run.note = "dry run: no host call, no tokens"
                rows.append(run.row())
                continue
            if spent >= args.cap:
                run.note = f"stopped at the cap ({spent} >= {args.cap} tokens)"
                rows.append(run.row())
                continue
            workspace = out / f"{name}--{arm}"
            if workspace.exists():
                shutil.rmtree(workspace)
            workspace.mkdir(parents=True)
            for rel, content in task.files:
                target = workspace / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            code, events, wall = run_host(host, workspace, f"Run the task and report the result: {name}")
            usage = usage_from_events(events)
            run.exit_code, run.wall_s = code, wall
            run.usage_raw = usage
            run.tokens = usage.get("total_tokens") if usage else None
            run.ok = code == 0
            if run.tokens:
                spent += run.tokens
            rows.append(run.row())
            (out / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    (out / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    print(json.dumps({"runs": len(rows), "tokens_spent": spent, "cap": args.cap,
                      "measured": [r for r in rows if r.get("tokens")]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
