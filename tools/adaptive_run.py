"""Driver for the authorised twenty-session adaptive measurement, run on the machine where the host is signed in.

Two phases, because the model id is discovered rather than guessed:

  canary   two sessions (negative and positive canary). The model id is read out of the host's own stream and written to
           model.txt. If the stream does not report one, the run stops there and nothing else is spent.
  compare  eighteen sessions: T1, T2 and T3, three pairs each, native then hookbrake within each pair.

Every session goes through `hookbrake.pilot.Ledger.dispatch`: frozen plan, durable reservation before the transport is
reached, one send per attempt, the raw stream archived and hashed, then reconciliation against the host's own usage
numbers. The cap is the ledger's, and a stop persists and blocks every later attempt in that ledger.

    python tools/adaptive_run.py canary  --host <agy> --work <dir>
    python tools/adaptive_run.py compare --host <agy> --work <dir>      # reads model.txt
    python tools/adaptive_run.py report  --work <dir>

Arms: the native arm runs the host in a workspace with no HookBrake configuration at all. The hookbrake arm runs the same
host, with the same toolset, in a workspace where `hookbrake install --antigravity` has written .agents/hooks.json, so the
host's own tool output is what gets compacted. Nothing wraps the host binary in either arm.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import agy_transport, bench_adaptive, pilot  # noqa: E402

TASKS = ("masked-second-defect", "measure-then-change", "misleading-upstream-log")
PAIRS = 3
ARMS = ("native", "hookbrake")
CANARY_SESSIONS = 2
COMPARE_SESSIONS = len(TASKS) * len(ARMS) * PAIRS
TOTAL_SESSIONS = CANARY_SESSIONS + COMPARE_SESSIONS
CANARY_CAP = 120_000
COMPARE_CAP = 900_000
PER_ATTEMPT = 150_000
PROTOCOL = "adaptive-v1"
BUILD = "review/corrections-1217"
HOST = "antigravity"


def order(tasks=TASKS, arms=ARMS, pairs=PAIRS):
    plan = [("negative-canary", "canary"), ("positive-canary", "canary")]
    for index in range(pairs):
        for task in tasks:
            for arm in arms:
                plan.append((f"{task}#p{index + 1}", arm))
    return tuple(plan)


def canary_plan(cap=CANARY_CAP, model="pending-canary", build=BUILD):
    return pilot.Plan(PROTOCOL, build, HOST, model, "operator-grant", "2099-01-01T00:00:00+00:00", cap,
                      (("negative-canary", "canary"), ("positive-canary", "canary")))


def compare_plan(model, cap=COMPARE_CAP, build=BUILD):
    """One plan for the whole twenty, canaries included: the ledger refuses a plan whose first two entries are not the
    canaries, so the comparison ledger re-records the two canary attempts from the bytes already archived, rather than
    sending them again. The cap therefore covers all twenty sessions, not eighteen."""
    return pilot.Plan(PROTOCOL, build, HOST, model, "operator-grant", "2099-01-01T00:00:00+00:00", cap, order())


def model_from_stream(raw: bytes) -> str:
    """The model id the host itself reported in its stream. Never taken from a flag, a filename or a guess."""
    candidates = []
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            continue
        stack = [event]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                for key, value in node.items():
                    if key == "model" and isinstance(value, str) and value.strip():
                        candidates.append(value.strip())
                    elif isinstance(value, (dict, list)):
                        stack.append(value)
            elif isinstance(node, list):
                stack.extend(node)
    return candidates[0] if candidates else ""


def _private(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == "posix":
        os.chmod(path, 0o700)
    return path


def materialise(task, root: Path, *, arm: str) -> Path:
    if root.exists():
        shutil.rmtree(root)
    for rel, content in task.files:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    if arm == "hookbrake":
        env = session_env()
        proc = subprocess.run([sys.executable, "-m", "hookbrake.cli", "install", "--antigravity"], cwd=str(root),
                              env=env, capture_output=True, text=True, timeout=180)
        if not (root / ".agents" / "hooks.json").exists():
            raise SystemExit(f"could not install the hook in {root}: {proc.stdout[-300:]}{proc.stderr[-300:]}")
    return root


def session_env() -> dict:
    """The session's PATH starts with this interpreter's scripts directory, so a hook finds the same hookbrake."""
    env = dict(os.environ)
    scripts = str(Path(sys.executable).parent)
    env["PATH"] = scripts + os.pathsep + env.get("PATH", "")
    return env


def _canary_judge(_launch, raw):
    return "canary_passed" if model_from_stream(raw) else "canary_failed"


def _workspace_judge(task, workspace: Path, baseline_result):
    def judge(_launch, _raw):
        detail = bench_adaptive.validate(task, workspace, baseline_result=baseline_result)
        return "correct" if detail["correct"] else "wrong"
    return judge


def run_canary(host: Path, work: Path, *, cap=CANARY_CAP, build=BUILD, approve_tools=True, timeout_s=900.0) -> dict:
    _private(work)
    ledger = pilot.Ledger(work / "canary.db", canary_plan(cap=cap, build=build))
    model = ""
    for number, task in ((1, "negative-canary"), (2, "positive-canary")):
        launch = pilot.Launch(PROTOCOL, number, task, "canary", "canary", cap // 2, HOST, "pending-canary", build)
        ws = _private(work / "canary" / f"attempt-{number}")
        prompt = "Reply with the single word READY and nothing else."
        result = ledger.dispatch(
            launch,
            # No --model on the canary: the plan's label is a placeholder, and passing it would ask the host for a
            # model that does not exist. The id this session reports is what the comparison plan is then frozen with.
            lambda spec: agy_transport.run_session(host, ws, prompt, model=None, approve_tools=approve_tools,
                                                   timeout_s=timeout_s, env=session_env()),
            _canary_judge,
        )
        raw = (work / f"canary.db.attempt-{number}.ndjson").read_bytes()
        model = model or model_from_stream(raw)
        if result.get("status") != "canary_passed":
            raise SystemExit(f"canary attempt {number} recorded {result.get('status')}; the stop is written to the "
                             "ledger and nothing further will run")
    if not model:
        raise SystemExit("the canary stream did not report a model id. Stopping before any comparison session, as "
                         "instructed: no plan is frozen and nothing else is spent. Send back this folder.")
    (work / "model.txt").write_text(model + "\n", encoding="utf-8")
    return {"model": model, "sessions": CANARY_SESSIONS}


def run_compare(host: Path, work: Path, *, model="", cap=COMPARE_CAP, build=BUILD, approve_tools=True,
                timeout_s=900.0) -> dict:
    if not model:
        raise SystemExit("no model id: run the canary phase first, or pass the id it wrote to model.txt")
    _private(work)
    ledger = pilot.Ledger(work / "compare.db", compare_plan(model, cap=cap, build=build))
    results = []
    for number, task_name in ((1, "negative-canary"), (2, "positive-canary")):
        archived = work / f"canary.db.attempt-{number}.ndjson"
        if not archived.exists():
            raise SystemExit(f"the canary stream for attempt {number} is missing; run the canary phase first")
        raw = archived.read_bytes()
        launch = pilot.Launch(PROTOCOL, number, task_name, "canary", "canary", PER_ATTEMPT, HOST, model, build)
        ledger.reserve(launch)
        shutil.copyfile(archived, work / f"compare.db.attempt-{number}.ndjson")
        result = ledger.reconcile(number, raw, status="canary_passed")
        results.append({"entry": task_name, "task": task_name, "pair": "", "arm": "canary", "number": number,
                        "status": result.get("status"), "usage": result.get("usage"), "baseline": None})
    entries = [(entry, arm) for entry, arm in order() if arm != "canary"]
    for number, (entry, arm) in enumerate(entries, start=3):
        task_name, _, pair = entry.partition("#")
        task = bench_adaptive.task_by_name(task_name)
        ws = materialise(task, work / "runs" / f"{entry}--{arm}", arm=arm)
        base = None
        if task_name == "measure-then-change":
            pristine = materialise(task, work / "runs" / f"{entry}--pristine", arm="native")
            base = bench_adaptive.baseline(task, pristine)
            shutil.rmtree(pristine)
        launch = pilot.Launch(PROTOCOL, number, entry, arm, pilot.kind_for(entry), PER_ATTEMPT, HOST, model, build)
        result = ledger.dispatch(
            launch,
            lambda spec: agy_transport.run_session(host, ws, task.prompt, model=spec.model,
                                                   approve_tools=approve_tools, timeout_s=timeout_s,
                                                   env=session_env()),
            _workspace_judge(task, ws, base),
        )
        results.append({"entry": entry, "task": task_name, "pair": pair, "arm": arm, "number": number,
                        "status": result.get("status"), "usage": result.get("usage"),
                        "baseline": base})
        (work / "progress.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    return {"sessions": len(results), "results": results}


def summarise(results) -> dict:
    """Per-task ratios and a pooled figure. Descriptive only: three pairs is not a per-task estimate."""
    by_task = {}
    for row in results:
        slot = by_task.setdefault(row["task"], {}).setdefault(row["pair"], {})
        slot[row["arm"]] = row
    out = {"per_task": {}, "pairs": 0, "excluded": []}
    ratios = []
    for task, pairs in by_task.items():
        task_ratios = []
        for pair, arms in sorted(pairs.items()):
            native, hooked = arms.get("native"), arms.get("hookbrake")
            if not native or not hooked:
                continue
            n_tokens = (native.get("usage") or {}).get("total_tokens")
            h_tokens = (hooked.get("usage") or {}).get("total_tokens")
            if native.get("status") != "correct" or hooked.get("status") != "correct":
                out["excluded"].append({"task": task, "pair": pair,
                                        "native": native.get("status"), "hookbrake": hooked.get("status")})
                continue
            if isinstance(n_tokens, int) and isinstance(h_tokens, int) and n_tokens > 0:
                task_ratios.append(h_tokens / n_tokens)
        ratios.extend(task_ratios)
        out["per_task"][task] = {
            "pairs": len(task_ratios),
            "ratios": [round(r, 3) for r in task_ratios],
            "median": round(statistics.median(task_ratios), 3) if task_ratios else None,
            "range": [round(min(task_ratios), 3), round(max(task_ratios), 3)] if task_ratios else None,
        }
    out["pairs"] = len(ratios)
    if ratios:
        out["pooled_median"] = round(statistics.median(ratios), 3)
        out["pooled_range"] = [round(min(ratios), 3), round(max(ratios), 3)]
        out["sign_test"] = {"wins": sum(1 for r in ratios if r < 1.0), "of": len(ratios)}
    out["note"] = ("Descriptive only. Three pairs per task is not a per-task estimate, and a pooled median over nine "
                   "pairs cannot exclude a small effect. Nothing here is confirmatory, and no pair whose two arms did "
                   "not both solve the task is counted.")
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("canary", "compare", "report"))
    parser.add_argument("--host")
    parser.add_argument("--work", required=True)
    parser.add_argument("--cap", type=int)
    parser.add_argument("--model", default="")
    parser.add_argument("--no-auto-approve", action="store_true",
                        help="leave tool approval to the host, which then prompts and stalls an unattended run")
    args = parser.parse_args(argv)
    work = Path(args.work)
    approve = not args.no_auto_approve
    if args.phase == "report":
        progress = work / "progress.json"
        if not progress.exists():
            raise SystemExit("no progress.json: nothing has been measured yet")
        summary = summarise(json.loads(progress.read_text(encoding="utf-8")))
        (work / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
        print(json.dumps(summary, indent=1))
        return 0
    if not args.host:
        raise SystemExit("--host is required for a session phase: give the full path to the signed-in host binary")
    if args.phase == "canary":
        print(json.dumps(run_canary(Path(args.host), work, cap=args.cap or CANARY_CAP, approve_tools=approve)))
        return 0
    model = args.model or ((work / "model.txt").read_text(encoding="utf-8").strip()
                           if (work / "model.txt").exists() else "")
    print(json.dumps(run_compare(Path(args.host), work, model=model, cap=args.cap or COMPARE_CAP,
                                 approve_tools=approve) | {"model": model}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
