#!/usr/bin/env python3
"""Run the five large-output tasks with and without HookBrake and print what each arm used.

One command, any OpenAI-compatible endpoint:

    export OPENROUTER_API_KEY=...          # or point --api-key-env at another variable
    python benchmarks/agent_bench.py --task all --arm both

What it does per task and arm:

1. copies the fixture from benchmarks/tasks/<name>/ into a fresh temp directory (a git repo),
2. runs the fixture's own check command once, so a broken fixture is caught before any tokens are spent,
3. gives a model the task prompt plus four tools (run_shell, read_file, write_file, done) and lets it work
   until it calls done, the turn budget runs out, or its check passes,
4. runs the check again, records the tool output tokens the agent saw, the model tokens the API billed,
   the wall time and whether the task passed.

The hookbrake arm runs every shell command through `hookbrake wrap --`, so the model sees exactly the
output HookBrake would have given it. The bare arm runs the command unchanged. Nothing else differs.

Costs are list-price equivalents from the price table below, not bills; pass --prices to override it.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS_DIR = HERE / "tasks"

# USD per million tokens, list prices. Override with --prices (a JSON file of the same shape).
PRICES = {
    "default": {"prompt": 0.0, "completion": 0.0},
    "openai/gpt-4o-mini": {"prompt": 0.15, "completion": 0.60},
    "openai/gpt-4.1-mini": {"prompt": 0.40, "completion": 1.60},
    "anthropic/claude-3.5-haiku": {"prompt": 0.80, "completion": 4.00},
    "google/gemini-2.0-flash-001": {"prompt": 0.10, "completion": 0.40},
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Run a shell command in the task directory and return its combined output.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string", "description": "The command to run."}},
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file from the task directory.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Path relative to the task directory."}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write a file in the task directory, replacing it if it exists.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "done",
            "description": "Finish the task. Call this when you believe the fix is complete.",
            "parameters": {
                "type": "object",
                "properties": {"summary": {"type": "string"}},
                "required": ["summary"],
            },
        },
    },
]


def load_task(name: str) -> dict:
    task_dir = TASKS_DIR / name
    spec = json.loads((task_dir / "task.json").read_text())
    spec["dir"] = task_dir
    spec["name"] = name
    return spec


def available_tasks() -> list[str]:
    if not TASKS_DIR.is_dir():
        return []
    return sorted(p.name for p in TASKS_DIR.iterdir() if (p / "task.json").is_file())


def run_command(command: str, cwd: Path, timeout: int = 300) -> tuple[int, str]:
    # errors="replace": a command that prints non-UTF-8 bytes must not kill the run (flask-wtf died on this)
    proc = subprocess.run(["bash", "-lc", command], cwd=cwd, capture_output=True, text=True,
                          errors="replace", timeout=timeout)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def prepare(task: dict, workdir: Path, arm: str) -> Path:
    dest = workdir / f"{task['name']}-{arm}"
    shutil.copytree(task["dir"], dest)
    for cmd in task.get("setup", []):
        run_command(cmd, dest)
    return dest


def check(task: dict, dest: Path) -> bool:
    code, _ = run_command(task["check"], dest)
    return code == 0


class Client:
    def __init__(self, base_url: str, api_key: str, model: str, timeout: int = 180):
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.key = api_key
        self.model = model
        self.timeout = timeout

    def chat(self, messages: list[dict], tools: list[dict]) -> tuple[dict, int]:
        """Return (response, attempts). attempts is how many requests this turn took, retries included."""
        body = json.dumps({"model": self.model, "messages": messages, "tools": tools, "tool_choice": "auto"}).encode()
        req = urllib.request.Request(
            self.url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.key}",
                "HTTP-Referer": "https://github.com/appu2712/hookbrake",
                "X-Title": "HookBrake agent benchmark",
            },
        )
        attempts = 0
        for attempt in range(3):
            attempts += 1
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read()), attempts
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:400]
                if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(5 * (attempt + 1))
                    continue
                raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
        raise RuntimeError("unreachable")


def call_tool(name: str, args: dict, dest: Path, wrap: bool) -> str:
    if name == "run_shell":
        command = args.get("command", "")
        if not command.strip():
            return "error: empty command"
        if wrap:
            command = "hookbrake wrap -- bash -lc " + json.dumps(command)
        try:
            code, out = run_command(command, dest)
        except subprocess.TimeoutExpired:
            return "error: command timed out after 300s"
        return f"exit code {code}\n{out}"
    if name == "read_file":
        path = dest / args.get("path", "")
        try:
            return path.read_text()[:40000]
        except OSError as exc:
            return f"error: {exc}"
    if name == "write_file":
        path = dest / args.get("path", "")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(args.get("content", ""))
        return f"wrote {len(args.get('content', ''))} chars to {args.get('path')}"
    if name == "done":
        return "done"
    return f"error: unknown tool {name}"


def run_arm(task: dict, arm: str, client: Client, max_turns: int, workdir: Path,
            transcript_dir: Path | None = None) -> dict:
    dest = prepare(task, workdir, arm)
    transcript_path = None
    if transcript_dir is not None:
        transcript_dir.mkdir(parents=True, exist_ok=True)
        transcript_path = transcript_dir / f"{task['name']}-{arm}-{int(time.time())}.log"
    transcript = open(transcript_path, "w", encoding="utf-8", errors="replace") if transcript_path else open(os.devnull, "w")
    if not check(task, dest) is False:
        raise SystemExit(f"fixture {task['name']} does not fail its own check before the run; fix the fixture")
    messages = [
        {"role": "system", "content": task.get("system", "You are a coding agent. Work in the current directory. "
                                                          "Use run_shell to inspect and test, and done when finished.")},
        {"role": "user", "content": task["prompt"]},
    ]
    prompt_tokens = completion_tokens = tool_chars = 0
    attempts_total = 0
    turns = 0
    started = time.time()
    finished = False
    while turns < max_turns:
        turns += 1
        resp, attempts = client.chat(messages, TOOLS)
        attempts_total += attempts
        transcript.write(f"turn {turns}: request attempts={attempts}\n")
        usage = resp.get("usage") or {}
        prompt_tokens += int(usage.get("prompt_tokens") or 0)
        completion_tokens += int(usage.get("completion_tokens") or 0)
        choice = (resp.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": msg.get("tool_calls") or []})
        calls = msg.get("tool_calls") or []
        if not calls:
            break
        for call in calls:
            fn = call.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            transcript.write(f"  call {fn.get('name')} {json.dumps(args)[:800]}\n")
            transcript.flush()
            result = call_tool(fn.get("name", ""), args, dest, wrap=(arm == "hookbrake"))
            transcript.write(f"  result exit/len={len(result)}\n{result[:4000]}\n")
            transcript.flush()
            tool_chars += len(result)
            if fn.get("name") == "done":
                finished = True
            messages.append({"role": "tool", "tool_call_id": call.get("id"), "content": result})
        if finished:
            break
    elapsed = time.time() - started
    passed = check(task, dest)
    transcript.write(f"finished: turns={turns} passed={passed} elapsed={elapsed:.1f}s\n")
    transcript.close()
    prices = PRICES.get(client.model)
    if prices is None:
        cost = None  # not in the price table: say unknown rather than print a confident 0.00
    else:
        cost = prompt_tokens / 1e6 * prices["prompt"] + completion_tokens / 1e6 * prices["completion"]
    return {
        "task": task["name"],
        "arm": arm,
        "model": client.model,
        "turns": turns,
        "finished": finished,
        "passed": passed,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "tool_output_chars": tool_chars,
        "seconds": round(elapsed, 1),
        "cost_usd": None if cost is None else round(cost, 6),
        "cost_note": "unknown: model not in the price table" if cost is None else "list-price equivalent",
        "request_attempts": attempts_total,
        "transcript": str(transcript_path) if transcript_path else None,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--task", default="all", help="task name, or 'all' (default)")
    ap.add_argument("--arm", default="both", choices=["bare", "hookbrake", "both"])
    ap.add_argument("--model", default=os.environ.get("BENCH_MODEL", "nvidia/nemotron-3-ultra-550b-a55b:free"),
                    help="model id; free ids come and go, list them with "
                         "curl -s https://openrouter.ai/api/v1/models | jq -r '.data[].id'")
    ap.add_argument("--base-url", default=os.environ.get("BENCH_BASE_URL", "https://openrouter.ai/api/v1"))
    ap.add_argument("--api-key-env", default="OPENROUTER_API_KEY")
    ap.add_argument("--max-turns", type=int, default=12)
    ap.add_argument("--prices", help="JSON file with {model: {prompt, completion}} per-million prices")
    ap.add_argument("--out", default="bench-results.json")
    ap.add_argument("--transcripts", default="bench-transcripts",
                    help="directory for a per-run transcript of every turn (written as the run goes)")
    ap.add_argument("--keep", action="store_true", help="keep the temp working directories")
    args = ap.parse_args(argv)

    if args.prices:
        PRICES.update(json.loads(Path(args.prices).read_text()))

    key = os.environ.get(args.api_key_env, "")
    if not key:
        print(f"error: set {args.api_key_env} (or pass --api-key-env) to your provider key", file=sys.stderr)
        return 2

    names = available_tasks() if args.task == "all" else [args.task]
    if not names:
        print("error: no fixtures found under benchmarks/tasks/", file=sys.stderr)
        return 2
    tasks = [load_task(n) for n in names]
    arms = ["bare", "hookbrake"] if args.arm == "both" else [args.arm]

    client = Client(args.base_url, key, args.model)
    results = []
    workdir = Path(tempfile.mkdtemp(prefix="hb-bench-"))
    transcripts = Path(args.transcripts)
    # Write after every row: a crash on the fifth task must not lose the four that finished.
    def flush() -> None:
        Path(args.out).write_text(json.dumps(results, indent=2))

    try:
        for task in tasks:
            for arm in arms:
                print(f"running {task['name']} [{arm}] ...", flush=True)
                row = run_arm(task, arm, client, args.max_turns, workdir, transcripts)
                results.append(row)
                flush()
                cost = "unknown" if row["cost_usd"] is None else f"${row['cost_usd']:.4f}"
                print(f"  {row['turns']} turns, {row['prompt_tokens']}+{row['completion_tokens']} tokens, "
                      f"{row['seconds']}s, cost {cost}, attempts {row['request_attempts']}, "
                      f"passed={row['passed']}", flush=True)
    finally:
        if not args.keep:
            shutil.rmtree(workdir, ignore_errors=True)

    flush()
    print(f"\nwrote {args.out}")
    by_task: dict[str, dict[str, dict]] = {}
    for row in results:
        by_task.setdefault(row["task"], {})[row["arm"]] = row
    print(f"{'task':<12}{'bare tok':>10}{'hook tok':>10}{'ratio':>8}{'bare s':>9}{'hook s':>9}  cost  passed")
    for name, arms_row in by_task.items():
        bare, hook = arms_row.get("bare"), arms_row.get("hookbrake")
        if bare and hook:
            bt = bare["prompt_tokens"] + bare["completion_tokens"]
            ht = hook["prompt_tokens"] + hook["completion_tokens"]
            ratio = (ht / bt) if bt else float("nan")
            cost = "unknown" if bare["cost_usd"] is None or hook["cost_usd"] is None else \
                f"${bare['cost_usd'] + hook['cost_usd']:.4f}"
            print(f"{name:<12}{bt:>10}{ht:>10}{ratio:>8.3f}{bare['seconds']:>9}{hook['seconds']:>9}  {cost:<7}"
                  f"  {bare['passed']}/{hook['passed']}")
        else:
            row = bare or hook
            total = row["prompt_tokens"] + row["completion_tokens"]
            cost = "unknown" if row["cost_usd"] is None else f"${row['cost_usd']:.4f}"
            print(f"{name:<12}{total:>10}{'-':>10}{'-':>8}{row['seconds']:>9}{'-':>9}  {cost:<7}  {row['passed']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
