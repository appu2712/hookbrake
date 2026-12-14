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
import re
import shlex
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

# HookBrake passes an output through untouched below digest_min_chars (default 10,000 characters), so a
# pair whose largest output never reaches it cannot say anything about compaction. Those pairs are marked
# NO-CROSSING and kept out of the ratio table, the same way a contaminated pair is marked VOID.
DIGEST_FLOOR_CHARS = 10_000
_COMPACTION_MARKER = re.compile(r"compacted ([\d,]+) -> ([\d,]+) chars")
_RETRIEVAL_COMMAND = re.compile(r"\bhookbrake\s+(?:retrieve|artifact)\b")

# Pricing. OpenRouter publishes prompt and completion prices per model at its public models endpoint, no key
# needed, so the harness reads them at run start instead of carrying a table that goes stale. The fetched
# snapshot is written under benchmarks/pricing/ and committed, so a run is reproducible and works offline;
# when the fetch fails the newest committed snapshot is used and the run says which one.
PRICING_DIR = HERE / "pricing"  # committed snapshots: the offline fallback, never written to at run time
CACHE_DIR = Path(os.environ.get("HB_BENCH_CACHE", Path.home() / ".cache" / "hookbrake-bench"))
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"


class PriceBook:
    """Cost per model from a pricing snapshot, or an honest 'unknown' with the reason."""

    def __init__(self, models: dict[str, dict], note: str):
        self.models = models
        self.note = note

    @classmethod
    def load(cls, base_url: str, timeout: int = 20, override: Path | None = None) -> "PriceBook":
        if override is not None:
            data = json.loads(override.read_text())
            models = {k: {"prompt": float(v["prompt"]), "completion": float(v["completion"])} for k, v in data.items()}
            return cls(models, f"local price file {override}")
        if "openrouter.ai" not in base_url:
            return cls({}, f"unknown: {base_url} is not OpenRouter, so no price source is known for it")
        try:
            with urllib.request.urlopen(OPENROUTER_MODELS_URL, timeout=timeout) as resp:
                payload = json.loads(resp.read())
            models = {}
            for entry in payload.get("data", []):
                pricing = entry.get("pricing") or {}
                try:
                    models[entry["id"]] = {
                        "prompt": float(pricing.get("prompt", 0)) * 1e6,
                        "completion": float(pricing.get("completion", 0)) * 1e6,
                    }
                except (TypeError, ValueError):
                    continue
            stamp = time.strftime("%Y-%m-%d", time.gmtime())
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            cache = CACHE_DIR / f"openrouter-models-{stamp}.json"
            cache.write_text(json.dumps({"fetched_at": stamp, "source": OPENROUTER_MODELS_URL, "models": models},
                                        indent=0, sort_keys=True))
            return cls(models, f"OpenRouter live pricing snapshot {stamp} ({len(models)} models), cached at {cache}")
        except Exception as exc:  # offline, rate limited, endpoint moved: fall back to the newest snapshot
            caches = sorted(PRICING_DIR.glob("openrouter-models-*.json")) if PRICING_DIR.is_dir() else []
            if not caches:
                return cls({}, f"unknown: no price snapshot available and the live fetch failed ({exc})")
            data = json.loads(caches[-1].read_text())
            return cls(data.get("models", {}),
                       f"OpenRouter pricing cache {data.get('fetched_at', '?')} from {caches[-1].name} "
                       f"(live fetch failed: {exc})")

    def cost(self, model: str, prompt_tokens: int, completion_tokens: int) -> tuple[float | None, str]:
        if not self.models:
            return None, self.note  # the note already says why there is no price source
        prices = self.models.get(model)
        if prices is None:
            return None, f"unknown: {model} is not in {self.note}"
        return (prompt_tokens / 1e6 * prices["prompt"] + completion_tokens / 1e6 * prices["completion"],
                f"list-price equivalent from {self.note}")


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


def hookbrake_command(command: str) -> str:
    """The command as the hookbrake arm runs it.

    The command is passed to one more shell (`bash -lc`) than the bare arm, so it has to survive
    that layer: shlex.quote, never json.dumps. json.dumps escapes a newline as backslash-n, which
    reaches the inner bash as a literal backslash-n and corrupts every multi-line command
    ("pwd\n" ran as "pwdn"). See tests/test_command_passthrough.py.
    """
    return "hookbrake wrap -- bash -lc " + shlex.quote(command)


def run_command(command: str, cwd: Path, timeout: int = 300) -> tuple[int, str]:
    # errors="replace": a command that prints non-UTF-8 bytes must not kill the run (flask-wtf died on this)
    proc = subprocess.run(["bash", "-lc", command], cwd=cwd, capture_output=True, text=True,
                          errors="replace", timeout=timeout)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def arm_workspace() -> Path:
    """A fresh root for one arm, named after nothing.

    The two arms used to share one temp directory as <task>-bare and <task>-hookbrake. A sibling
    directory whose name contains the other arm's name is one `ls ..` away, and an agent doing
    environment archaeology finds it: on 2026-12-13 the hookbrake arm of jsbf read ../jsbf-bare/src
    and even ran the build inside it. Each arm now gets its own mkdtemp root with a name that says
    nothing about the task or the arm, and the project inside it is always called "proj".
    """
    return Path(tempfile.mkdtemp(prefix="ws-"))


def leaked(transcript_path: Path | None, other_root: Path | None) -> str:
    """Return a reason if this arm's transcript mentions the other arm's root, else "".

    A run that saw the other arm's files is not a measurement: a model that copies the other arm's
    solution would score as a pass. The pair is reported void rather than scored.
    """
    if transcript_path is None or other_root is None or not transcript_path.exists():
        return ""
    text = transcript_path.read_text(encoding="utf-8", errors="replace")
    # Either the absolute path or the root's own name: a model that walks up with `ls ../ws-ab12cd`
    # leaves the name in the transcript without the rest of the path.
    if str(other_root) in text:
        return f"transcript mentions the other arm's root {other_root}"
    if other_root.name and other_root.name in text:
        return f"transcript mentions the other arm's root name {other_root.name}"
    return ""


def prepare(task: dict, workdir: Path, arm: str) -> Path:
    dest = workdir / "proj"
    # check.py can hold the expected answer (report-scan's does), and task.json holds the prompt and the
    # setup, so neither belongs in the project the model works in.
    ignore = shutil.ignore_patterns("check.py", "task.json", "__pycache__", "*.pyc")
    shutil.copytree(task["dir"], dest, ignore=ignore)
    for cmd in task.get("setup", []):
        run_command(cmd, dest)
    return dest


def check(task: dict, dest: Path) -> bool:
    cmd = task["check"]
    script = Path(task["dir"]) / "check.py"
    if script.exists():
        cmd = cmd.replace("check.py", shlex.quote(str(script)))
    code, _ = run_command(cmd, dest)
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
            command = hookbrake_command(command)
        try:
            code, out = run_command(command, dest)
        except subprocess.TimeoutExpired:
            return "error: command timed out after 300s"
        return f"exit code {code}\n{out}"
    if name == "read_file":
        path = dest / args.get("path", "")
        if wrap:
            # A real PostToolUse hook sees the Read tool's result, so the hook arm reads the file through
            # the compactor exactly as an installed hook would. Without this the hook arm could only ever
            # see files the model had already chosen to filter with a shell command, which is the one path
            # where compaction cannot help and a fixture cannot force it.
            try:
                if not path.is_file():
                    return f"error: not a file: {args.get('path', '')}"
            except OSError as exc:
                return f"error: {exc}"
            code, out = run_command(hookbrake_command(f"cat {shlex.quote(str(path))}"), dest)
            return f"exit code {code}\n{out}"
        try:
            # No truncation: the bare arm is the raw baseline, and a harness cap would hand it a
            # head-only view that mimics a digest without the recovery pointer.
            return path.read_text(errors="replace")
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
            transcript_dir: Path | None = None, prices: "PriceBook | None" = None) -> dict:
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
    max_raw_output_chars = 0
    compactions = 0
    chars_saved_by_compaction = 0
    retrievals = 0
    retrieval_chars = 0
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
            # What the model saw is not what the command produced once a digest is in play: the marker
            # carries the pre-compaction size, which is the number the floor applies to.
            raw_chars = len(result)
            marker = _COMPACTION_MARKER.search(result)
            if marker:
                compactions += 1
                raw_chars = int(marker.group(1).replace(",", ""))
                chars_saved_by_compaction += raw_chars - len(result)
            max_raw_output_chars = max(max_raw_output_chars, raw_chars)
            if _RETRIEVAL_COMMAND.search(str(args.get("command") or "")):
                retrievals += 1
                retrieval_chars += len(result)
            if fn.get("name") == "done":
                finished = True
            messages.append({"role": "tool", "tool_call_id": call.get("id"), "content": result})
        if finished:
            break
    elapsed = time.time() - started
    passed = check(task, dest)
    transcript.write(f"finished: turns={turns} passed={passed} elapsed={elapsed:.1f}s\n")
    transcript.close()
    if prices is None:
        cost, cost_note = None, "unknown: no price source was loaded"
    else:
        cost, cost_note = prices.cost(client.model, prompt_tokens, completion_tokens)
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
        "max_raw_output_chars": max_raw_output_chars,
        "crossed_floor": max_raw_output_chars >= DIGEST_FLOOR_CHARS,
        "compactions": compactions,
        "chars_saved_by_compaction": chars_saved_by_compaction,
        "retrievals": retrievals,
        "retrieval_chars": retrieval_chars,
        "truncated": bool(turns >= max_turns and not finished),
        "seconds": round(elapsed, 1),
        "cost_usd": None if cost is None else round(cost, 6),
        "cost_note": cost_note,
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

    price_book = PriceBook.load(args.base_url, override=Path(args.prices) if args.prices else None)
    print(f"pricing: {price_book.note}", flush=True)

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
    transcripts = Path(args.transcripts)
    roots: list[Path] = []
    # Write after every row: a crash on the fifth task must not lose the four that finished.
    def flush() -> None:
        Path(args.out).write_text(json.dumps(results, indent=2))

    try:
        for task in tasks:
            # One root per arm, created before either arm runs, so the second arm cannot inherit a
            # directory the first arm already used. Names are neutral: no task name, no arm name.
            task_roots = {arm: arm_workspace() for arm in arms}
            roots.extend(task_roots.values())
            rows_this_task: dict[str, dict] = {}
            for arm in arms:
                print(f"running {task['name']} [{arm}] ...", flush=True)
                row = run_arm(task, arm, client, args.max_turns, task_roots[arm], transcripts, price_book)
                rows_this_task[arm] = row
                results.append(row)
                flush()
                cost = "unknown" if row["cost_usd"] is None else f"${row['cost_usd']:.4f}"
                print(f"  {row['turns']} turns, {row['prompt_tokens']}+{row['completion_tokens']} tokens, "
                      f"{row['seconds']}s, cost {cost}, attempts {row['request_attempts']}, "
                      f"passed={row['passed']}", flush=True)
            # A pair where either arm saw the other arm's files is void, not scored.
            for arm, row in rows_this_task.items():
                for other_arm, other_root in task_roots.items():
                    if other_arm == arm:
                        continue
                    reason = leaked(Path(row["transcript"]) if row.get("transcript") else None, other_root)
                    if reason:
                        row["void"] = True
                        row["void_reason"] = reason
                        print(f"  VOID {task['name']} [{arm}]: {reason}", flush=True)
                        flush()
            # A pair where no output reached the digest floor is not evidence about compaction.
            if rows_this_task and not any(r.get("crossed_floor") for r in rows_this_task.values()):
                for row in rows_this_task.values():
                    row["no_crossing"] = True
                print(f"  NO-CROSSING {task['name']}: no output reached the {DIGEST_FLOOR_CHARS:,}-char floor, "
                      f"so this pair says nothing about compaction", flush=True)
                flush()
    finally:
        if not args.keep:
            for root in roots:
                shutil.rmtree(root, ignore_errors=True)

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
            if bare.get("truncated") or hook.get("truncated"):
                print(f"{name:<12}{bt:>10}{ht:>10}{'TRUNC':>8}{bare['seconds']:>9}{hook['seconds']:>9}"
                      f"  truncated: a run hit --max-turns, so the cap decided part of this")
                continue
            if bare.get("no_crossing") or hook.get("no_crossing"):
                print(f"{name:<12}{bt:>10}{ht:>10}{'NO-X':>8}{bare['seconds']:>9}{hook['seconds']:>9}"
                      f"  no output reached the {DIGEST_FLOOR_CHARS:,}-char floor: not a compaction measurement")
                continue
            if bare.get("void") or hook.get("void"):
                # A pair that saw the other arm's files is not a measurement; never show its ratio.
                print(f"{name:<12}{bt:>10}{ht:>10}{'VOID':>8}{bare['seconds']:>9}{hook['seconds']:>9}"
                      f"  void: one arm's transcript names the other arm's root")
                continue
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
