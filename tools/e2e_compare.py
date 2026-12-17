"""Compare a competent native path against the local path, offline, by actually running both.

The native arm is not assumed. It runs the commands a competent agent would run - search first, then read only what the
search pointed at, chained into as few shell calls as the agent can manage - and the characters counted are the ones the
model would have to read back. The local arm is one `ask` call. Both are executed here, so the comparison is a
measurement of this machine rather than an estimate.

Nothing in this tool calls a provider. "Call" means one tool invocation whose output a model would read; it is a count
of round trips, not of tokens, and it is not a wire observation of a live host.

    python tools/e2e_compare.py            # table
    python tools/e2e_compare.py --json     # machine-readable
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import agenttools, bench_multi  # noqa: E402

#: A competent agent chains what it can. The unchained variant is reported too, because the difference between the two
#: is the difference between an agent that batches and one that does not, and the fixture must beat the stronger one.
NATIVE_STEPS = {
    "wide-trace-cause": {
        "chained": ["grep -n 'upstream timeout after 0s' traces/run.log; "
                    "grep -n '/r17' svc/router.py; cat svc/m017.py"],
        "separate": ["grep -n 'upstream timeout after 0s' traces/run.log",
                     "grep -n '/r17' svc/router.py",
                     "cat svc/m017.py"],
    },
    "lockfile-contradiction": {
        "chained": ["grep -rn 'requests==' . ; cat requirements.txt"],
        "separate": ["grep -rn 'requests==' .", "cat requirements.txt"],
    },
}


def materialise(task: bench_multi.MultiStepTask, root: Path) -> Path:
    for rel, content in task.files:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


def _satisfied(token: str, output: str, commands) -> bool:
    """A fact counts as established if it is in the output, or if the agent read the file it names.

    The second clause matters for fairness: an agent that runs `cat svc/m017.py` knows the path it asked for even
    though the file's contents never repeat it. Without this the native arm would be marked wrong for being efficient.
    """
    if token in output:
        return True
    if "/" in token and any(token in command for command in commands):
        return True
    return False


def run_native(task: bench_multi.MultiStepTask, root: Path, variant: str) -> dict:
    commands = NATIVE_STEPS[task.name][variant]
    output = []
    for command in commands:
        proc = subprocess.run(["bash", "-lc", command], cwd=str(root), capture_output=True, text=True, timeout=120)
        output.append(proc.stdout + proc.stderr)
    joined = "\n".join(output)
    return {"calls": len(commands), "chars": len(joined),
            "answered": all(_satisfied(token, joined, commands) for token in task.expect),
            "commands": commands}


def run_local(task: bench_multi.MultiStepTask, root: Path) -> dict:
    answer = agenttools.answer(task.prompt, root)
    rendered = answer.render()
    return {"calls": 1, "chars": len(rendered), "answered": answer.found and all(t in rendered for t in task.expect),
            "intent": answer.intent, "answer": rendered}


def compare(task: bench_multi.MultiStepTask) -> dict:
    with tempfile.TemporaryDirectory(prefix=f"hb-e2e-{task.name}-") as tmp:
        root = materialise(task, Path(tmp) / "ws")
        os.environ.setdefault("HOOKBRAKE_HOME", str(Path(tmp) / "index"))
        local = run_local(task, root)
        chained = run_native(task, root, "chained")
        separate = run_native(task, root, "separate")
    return {"task": task.name, "local": local, "native_chained": chained, "native_separate": separate,
            "call_delta_chained": chained["calls"] - local["calls"],
            "char_delta_chained": chained["chars"] - local["chars"]}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    rows = [compare(bench_multi.task_by_name(name)) for name in NATIVE_STEPS]
    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    print(f"{'task':24} {'arm':18} {'calls':>5} {'chars':>7}  answered")
    for row in rows:
        for arm in ("native_chained", "native_separate", "local"):
            r = row[arm]
            print(f"{row['task']:24} {arm:18} {r['calls']:5} {r['chars']:7}  {r['answered']}")
        print(f"{'':24} {'delta (chained)':18} {row['call_delta_chained']:5} {row['char_delta_chained']:7}"
              f"  local={row['local']['intent']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
