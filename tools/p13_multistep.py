"""Harness for the multi-step comparison: plan, canary gate, then runs.

Two modes:
  --dry-run   materialise every fixture, print the plan, the canary pair and the token estimate. No host call, no spend.
  --run       execute, refusing to start unless the canary pair for that arm has passed (canary_guards.canary_gate) and
              the stage's RunBudget allows the run.

Nothing in this file spends anything by itself; `--run` is the only path that calls a host, and it will not start
without `--canary-passed` evidence for both arms.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from hookbrake import bench_multi, canary_guards as cg  # noqa: E402
from hookbrake.pilot import Blocked, live_invocation_refused  # noqa: E402
from hookbrake.runbudget import RunBudget  # noqa: E402

HOST = os.environ.get("HB_HOST", "/home/sandbox/opt/codex/node_modules/.bin/codex")
SRC = str(Path(__file__).resolve().parents[1] / "src")


def materialise(task: bench_multi.MultiStepTask, ws: Path) -> None:
    shutil.rmtree(ws, ignore_errors=True)
    ws.mkdir(parents=True)
    for rel, content in task.files:
        p = ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")


def plan(tasks, repeats: int, estimate_per_run: int) -> dict:
    runs = len(tasks) * 2 * repeats
    return {"tasks": [t.name for t in tasks], "arms": ["native", "A"], "repeats": repeats,
            "runs": runs, "estimate_per_run": estimate_per_run, "estimate_total": runs * estimate_per_run,
            "canary_runs": 4, "canary_estimate": 4 * estimate_per_run}


def dry_run(tasks, repeats: int, estimate_per_run: int) -> int:
    root = Path(tempfile.mkdtemp(prefix="hb-multi-plan-"))
    for task in tasks:
        ws = root / task.name
        materialise(task, ws)
        chars = sum(len(c) for _, c in task.files)
        print(f"{task.name}: {len(task.files)} files, {chars} chars, expect {list(task.expect)}")
        print(f"   follow-ups a native agent reaches for: {', '.join(task.follow_up_commands)}")
    p = plan(tasks, repeats, estimate_per_run)
    print(json.dumps(p, indent=1))
    print(f"fixtures materialised under {root} (nothing was run)")
    return 0


def run_one(task: bench_multi.MultiStepTask, arm: str, ws: Path, timeout_s: int = 900) -> dict:
    live_invocation_refused('p13_multistep.run_one')
    env = dict(os.environ)
    extra = []
    if arm == "A":
        env["HOOKBRAKE_HOME"] = str(ws / ".hb-home")
        (ws / ".hb-home").mkdir(parents=True, exist_ok=True)
        hint = os.environ.get("HB_AGENT_HINT", "0") == "1"
        (ws / ".hb-home" / "config.toml").write_text(f"agent_tools_hint = {'true' if hint else 'false'}\n")
        subprocess.run([sys.executable, "-m", "hookbrake.cli", "install", "--codex"], cwd=ws,
                       env={**env, "PYTHONPATH": SRC}, capture_output=True, text=True)
        extra = ["--trust", "--dangerously-bypass-hook-trust"]
        if os.environ.get("HB_MCP", "0") == "1":
            launcher = (f"import sys;sys.path.insert(0,{SRC!r});"
                        "from hookbrake.cli import main;sys.exit(main())")
            extra += ["-c", f'mcp_servers.hookbrake.command={sys.executable!r}',
                      "-c", f"mcp_servers.hookbrake.args=['-c', {launcher!r}, 'mcp']"]
    started = time.time()
    proc = subprocess.run([HOST, "exec", "--json", "-s", "workspace-write", "-c", 'approval_policy="never"',
                           "--skip-git-repo-check", *extra, task.prompt],
                          cwd=ws, capture_output=True, text=True, timeout=timeout_s, env=env)
    events = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    answer = " ".join(e["item"]["text"] for e in events
                      if e.get("item", {}).get("type") == "agent_message" and e.get("type") == "item.completed")
    usage = {}
    for e in events:
        if e.get("type") == "turn.completed":
            usage = e.get("usage") or {}
    tokens = (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0)
    acct = cg.call_accounting(events)
    commands = [str((e.get("item") or {}).get("command") or "") for e in events
                if (e.get("item") or {}).get("type") == "command_execution"]
    mechanism_seen = any("hookbrake" in c for c in commands)
    tool_outputs = [len(str((e.get("item") or {}).get("aggregated_output") or "")) for e in events
                    if e.get("type") == "item.completed" and (e.get("item") or {}).get("type") == "command_execution"]
    events_path = Path("runs/p13-multistep/events")
    events_path.mkdir(parents=True, exist_ok=True)
    (events_path / f"{task.name}--{arm}--{int(started)}.json").write_text(json.dumps(events))
    solved = all(x.lower() in answer.lower() for x in task.expect)
    return {"task": task.name, "arm": arm, "tokens": tokens, "cached_input_tokens": usage.get("cached_input_tokens"),
            "mechanism_seen": mechanism_seen, "commands": commands[:12], "largest_tool_output_chars": max(tool_outputs or [0]),
            "accounting": acct, "solved": solved, "answer": answer[:400], "wall_s": round(time.time() - started, 1),
            "rc": proc.returncode}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--tasks", default="multi-repo-orient,multi-build-log")
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--estimate-per-run", type=int, default=60_000)
    ap.add_argument("--max-runs", type=int, default=8)
    ap.add_argument("--max-tokens", type=int, default=600_000)
    ap.add_argument("--canary-passed", default="", help="comma list of arms whose canary pair passed")
    ap.add_argument("--out", default="runs/p13-multistep/runs.json")
    args = ap.parse_args(argv)

    tasks = [bench_multi.task_by_name(n) for n in args.tasks.split(",") if n]
    if args.dry_run or not args.run:
        return dry_run(tasks, args.repeats, args.estimate_per_run)

    passed = {a.strip() for a in args.canary_passed.split(",") if a.strip()}
    budget = RunBudget(name="p13-multistep", max_runs=args.max_runs, max_tokens=args.max_tokens)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = json.loads(out.read_text()) if out.exists() else []
    for task in tasks:
        for rep in range(1, args.repeats + 1):
            for arm in ("native", "A"):
                if arm not in passed:
                    print(f"BLOCKED: {arm} has no passing canary pair; nothing run", file=sys.stderr)
                    return 2
                gate = budget.can_start(args.estimate_per_run)
                if not gate.ok:
                    print(gate.reason, file=sys.stderr)
                    out.write_text(json.dumps(rows, indent=1))
                    return 3
                ws = Path(tempfile.mkdtemp(prefix=f"hb-multi-{task.name}-{arm}-r{rep}-"))
                materialise(task, ws)
                row = run_one(task, arm, ws)
                row["repeat"] = rep
                rows.append(row)
                budget.record(row["tokens"], "valid" if row["solved"] else "failed", f"{task.name} {arm} r{rep}")
                out.write_text(json.dumps(rows, indent=1))
                print(json.dumps({k: row[k] for k in ("task", "arm", "repeat", "tokens", "solved")}), flush=True)
    print(json.dumps(budget.summary(), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
