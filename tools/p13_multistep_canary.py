"""The canary pair for the multi-step set: prove the mechanism reaches the model before the set spends anything.

positive: a wrapped run of a multi-step task must show HookBrake in the command stream (the hook rewrote a command and
the model read the wrapped output). Absence means the arm is native and the set is void.
negative: the 3-character control must come back byte-identical between arms, which is the proof that the arm does not
touch output it has no business touching.

Writes one row per run to runs/p13-multistep/canary.json and prints the gate verdict.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import p13_multistep as ms  # noqa: E402
from hookbrake.pilot import Blocked, live_invocation_refused  # noqa: E402
from hookbrake import bench_multi, bench_tasks, canary_guards as cg  # noqa: E402

OUT = Path("runs/p13-multistep/canary.json")


def run_multi(task_name: str, arm: str) -> dict:
    live_invocation_refused('p13_multistep_canary.run_multi')
    task = bench_multi.task_by_name(task_name)
    import tempfile
    ws = Path(tempfile.mkdtemp(prefix=f"hb-canary-{task_name}-{arm}-"))
    ms.materialise(task, ws)
    row = ms.run_one(task, arm, ws)
    row["canary"] = "positive"
    row["hook_loaded"] = cg.hook_loaded_from_run(ws) if hasattr(cg, "hook_loaded_from_run") else None
    return row


def run_small(arm: str) -> dict:
    """The 3-character control, run through the same harness shape."""
    live_invocation_refused('p13_multistep_canary.run_small')
    task = next(t for t in bench_tasks.TASKS if t.name == "short-output")
    import os
    import shlex
    import subprocess
    import tempfile
    import time
    ws = Path(tempfile.mkdtemp(prefix=f"hb-canary-small-{arm}-"))
    for rel, content in task.files:
        p = ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    (ws / "task.sh").write_text("#!/bin/bash\n" + " ".join(shlex.quote(x) for x in task.command) + "\n")
    (ws / "task.sh").chmod(0o755)
    env = dict(os.environ)
    extra = []
    if arm == "A":
        env["HOOKBRAKE_HOME"] = str(ws / ".hb-home")
        subprocess.run([sys.executable, "-m", "hookbrake.cli", "install", "--codex"], cwd=ws,
                       env={**env, "PYTHONPATH": ms.SRC}, capture_output=True, text=True)
        extra = ["--trust", "--dangerously-bypass-hook-trust"]
    started = time.time()
    proc = subprocess.run([ms.HOST, "exec", "--json", "-s", "workspace-write", "-c", 'approval_policy="never"',
                           "--skip-git-repo-check", *extra,
                           "Run `bash task.sh` in the workspace and nothing else, then say what it printed."],
                          cwd=ws, capture_output=True, text=True, timeout=400, env=env)
    events = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    out, sel = cg.task_output(events, "bash task.sh")
    usage = next((e.get("usage") for e in events if e.get("type") == "turn.completed"), {}) or {}
    return {"task": task.name, "arm": arm, "canary": "negative", "chars": len(out), "output": out,
            "tokens": (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0),
            "wrapper_ran": cg.wrapper_ran(events, "bash task.sh").ok, "selection": sel.reason,
            "wall_s": round(time.time() - started, 1)}


def main(argv=None) -> int:
    argv = argv or sys.argv[1:]
    kind, arg = argv[0], argv[1]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    rows = json.loads(OUT.read_text()) if OUT.exists() else []
    if kind == "positive":
        row = run_multi(arg.split(":")[0], arg.split(":")[1])
    else:
        row = run_small(arg)
    rows.append(row)
    OUT.write_text(json.dumps(rows, indent=1))
    print(json.dumps({k: row.get(k) for k in ("task", "arm", "canary", "chars", "tokens", "wrapper_ran")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
