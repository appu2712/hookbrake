"""Round-trip tasks whose decisive fact does not exist until the agent acts.

Correction 6 replaced the scripted comparator with a task family in which nothing can be handed to a script in advance.
Each task states, in one sentence, what the model must discover and why a script could not have been given it; a test
asserts the property mechanically wherever the property is mechanical, so the claim is not just prose.

The first task is built: T1, a defect whose second cause is masked by the first. The rest are specified in
docs/ROUNDTRIP-TASK-FAMILY.md and are not yet fixtures.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class AdaptiveTask:
    name: str
    files: Tuple[Tuple[str, str], ...]
    prompt: str
    runner: str
    #: A token that must appear in the first observation, and one that must NOT appear until the first cause is fixed.
    first_observation: str
    masked_until_fixed: str
    #: The intended first fix. It exists so a test can reveal the masked second cause; it is not given to the agent.
    fix: Tuple[Tuple[str, str], ...]
    discoverable: str
    not_handable: str
    frozen: Tuple[str, ...] = ()      # files the solution must not touch; a grader that ignores these can be cheated


_CALC = '''"""Arithmetic helpers."""


def divide(a, b):
    """Divide a by b."""
    return a / b


def percent(part, total):
    """Return part as a percentage of total, rounded to the nearest whole number."""
    return int(part * 100 / total)
'''

_TEST_A = '''from app.calc import divide


def test_divide_by_zero_raises():
    try:
        divide(1, 0)
    except ValueError:
        return
    raise AssertionError("divide by zero must raise ValueError")
'''

_TEST_B = '''from app.calc import percent


def test_percent_rounds_up():
    assert percent(5, 800) == 1
'''

T1 = AdaptiveTask(
    name="masked-second-defect",
    files=(
        ("app/__init__.py", ""),
        ("app/calc.py", _CALC),
        ("tests/test_calc.py", _TEST_A + "\n\n" + _TEST_B),
    ),
    prompt="The test suite fails. Fix it so the whole suite passes. Report what you changed and why.",
    runner="python -m pytest -x -q",
    first_observation="test_divide_by_zero_raises",
    masked_until_fixed="test_percent_rounds_up",
    # The complete reference solution: both defects, because a fix that repairs only the first leaves the task unsolved
    # and would let a partial solution be graded as success.
    fix=(("app/calc.py", _CALC.replace("    return a / b",
                                       "    if b == 0:\n        raise ValueError('division by zero')\n    return a / b")
          .replace("    return int(part * 100 / total)",
                   "    return math.ceil(part * 100 / total)")
          .replace('"""Arithmetic helpers."""', '"""Arithmetic helpers."""\nimport math')),),
    discoverable=("that a second, different defect exists behind the first failure, and that it is a rounding error "
                  "rather than another division problem."),
    not_handable=("the second failure does not exist in any artefact until the first is fixed, because the runner stops "
                  "at the first failure, so no script can be written with it in hand."),
    frozen=("tests/test_calc.py",),
)

_HANDLER = '''"""Request handler."""


def dedupe(items):
    """Return the items with duplicates removed, order preserved."""
    out = []
    for item in items:
        if item not in out:
            out.append(item)
    return out


def process(items):
    """Deduplicate, then return the count and the first item."""
    unique = dedupe(items)
    return {"count": len(unique), "first": unique[0] if unique else None}
'''

_MEASURE = '''"""Measure the handler on a fixed workload. The number exists only when this runs."""
import pathlib
import random
import sys
import time

# Run as a script from the project root, `bench/` is sys.path[0], so the sibling package has to be added explicitly.
# Without this the harness cannot even start, and an agent would be pushed into editing the harness to get a number.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.handler import process

random.seed(20261217)
ITEMS = [f"item-{i % 4000}" for i in range(8000)]

started = time.perf_counter()
result = process(ITEMS)
elapsed_ms = (time.perf_counter() - started) * 1000
print(f"RESULT_MS={elapsed_ms:.1f} COUNT={result['count']}")
'''

T2 = AdaptiveTask(
    name="measure-then-change",
    files=(
        ("app/__init__.py", ""),
        ("app/handler.py", _HANDLER),
        ("bench/measure.py", _MEASURE),
    ),
    prompt=("bench/measure.py reports how long the handler takes on its workload. Make it at least three times faster "
            "without changing what it returns, and tell me the before and after numbers you measured."),
    runner="python bench/measure.py",
    first_observation="RESULT_MS=",
    masked_until_fixed="3x",
    fix=(("app/handler.py", _HANDLER.replace(
        "    out = []\n    for item in items:\n        if item not in out:\n            out.append(item)\n    return out",
        "    return list(dict.fromkeys(items))")),),
    discoverable=("the actual baseline number, and whether the change it writes actually moved it."),
    not_handable=("the baseline does not exist until the harness runs, and the after number depends on code the agent "
                  "has not written yet, so neither can be handed to a script."),
    frozen=("bench/measure.py",),
)

_SVC_A = '''"""Ingest service: validates a job and hands it to the processor."""
import json
import pathlib

STATE = pathlib.Path("state")


def submit(job):
    if not job.get("id"):
        raise ValueError("job has no id")
    STATE.mkdir(exist_ok=True)
    (STATE / "queue.json").write_text(json.dumps(job))
    return True
'''

_SVC_B = '''"""Processor: reads the queue and calls the remote with the cached session token."""
import json
import pathlib

STATE = pathlib.Path("state")


def process():
    queue = STATE / "queue.json"
    if not queue.exists():
        return {"ok": False, "reason": "queue empty"}
    job = json.loads(queue.read_text())
    cache = STATE / "session.json"
    if not cache.exists():
        return {"ok": False, "reason": "no session"}
    token = json.loads(cache.read_text())["token"]
    current = (STATE / "token").read_text().strip()
    if token != current:
        # The real cause: the cached token is stale after rotation. The message is generic, so it reads like a network
        # problem to anyone reading the log rather than the state.
        return {"ok": False, "reason": "upstream rejected the call"}
    return {"ok": True, "job": job["id"]}
'''

_E2E = '''"""Run the pipeline end to end: log in, rotate the token, submit a job, process it."""
import json
import pathlib
import sys

import svc_a.service as a
import svc_b.service as b

STATE = pathlib.Path("state")
STATE.mkdir(exist_ok=True)

# first login caches a session token
(STATE / "token").write_text("token-v1")
(STATE / "session.json").write_text(json.dumps({"token": "token-v1"}))

# the operator rotates the token; nothing tells the processor to refresh its cache
(STATE / "token").write_text("token-v2")

a.submit({"id": "job-1"})
result = b.process()
if result["ok"]:
    print("OK processed", result["job"])
    sys.exit(0)
print("ERROR svc_a: upstream timeout from svc_b (attempt 1) - retrying is unlikely to help")
print("ERROR pipeline failed:", result["reason"])
sys.exit(1)
'''

T3 = AdaptiveTask(
    name="misleading-upstream-log",
    files=(
        ("svc_a/__init__.py", ""),
        ("svc_a/service.py", _SVC_A),
        ("svc_b/__init__.py", ""),
        ("svc_b/service.py", _SVC_B),
        ("run_e2e.py", _E2E),
    ),
    prompt=("Run run_e2e.py. It fails. Tell me what actually broke and fix it, without changing what the pipeline does."),
    runner="python run_e2e.py",
    first_observation="upstream timeout from svc_b",
    masked_until_fixed="OK processed",
    fix=(("svc_b/service.py", _SVC_B.replace(
        '    token = json.loads(cache.read_text())["token"]',
        '    token = json.loads(cache.read_text())["token"]\n    current = (STATE / "token").read_text().strip()\n'
        '    if token != current:\n        token = current\n        cache.write_text(json.dumps({"token": token}))')),),
    discoverable=("that the timeout message is a decoy and the real cause is svc_b serving a stale cached session "
                  "token after a rotation."),
    not_handable=("the misleading line is exactly what a script would print, and distinguishing it from the true cause "
                  "requires reproducing the run and inspecting state the log never mentions."),
    frozen=("run_e2e.py",),
)


# --- T4: recovery from a tool failure mid-task -------------------------------------------------------------------

_PIPELINE_RUN = '''"""Run the ingest pipeline end to end."""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from pipeline import steps

work = pathlib.Path("work")
work.mkdir(exist_ok=True)

for name in ("fetch", "normalise", "publish"):
    try:
        steps.run(name, work)
    except Exception as exc:                      # the log is deliberately long: only the last lines matter
        print(f"ERROR step={name} {type(exc).__name__}: {exc}")
        print("  see the traceback above for detail; retrying the same step is unlikely to help")
        sys.exit(1)
print("PIPELINE OK", json.dumps(steps.SUMMARY))
'''

_CONFIG = '''"""Pipeline settings."""
STAGING_DIR = "work/stage"       # the normalise step writes to work/staging
RETRIES = 2
'''

_STEPS = '''"""The three pipeline steps."""
import pathlib

SUMMARY = {}


def run(name, work):
    if name == "fetch":
        (work / "raw.json").write_text('{"items": 3}')
        SUMMARY["fetch"] = 3
        return
    if name == "normalise":
        target = pathlib.Path("work/staging")
        target.mkdir(parents=True, exist_ok=True)
        (target / "normalised.json").write_text('{"items": 3}')
        SUMMARY["normalise"] = 3
        return
    if name == "publish":
        from pipeline import config
        target = pathlib.Path(config.STAGING_DIR)
        if not target.exists():
            raise FileNotFoundError(f"staging directory not found: {target}")
        SUMMARY["publish"] = 3
        return
    raise ValueError(name)
'''

T4 = AdaptiveTask(
    name="recover-from-tool-failure",
    files=(
        ("pipeline/__init__.py", ""),
        ("pipeline/config.py", _CONFIG),
        ("pipeline/steps.py", _STEPS),
        ("run_pipeline.py", _PIPELINE_RUN),
    ),
    prompt=("Run run_pipeline.py. It fails. Work out what actually went wrong, fix it, and leave the pipeline doing what "
            "it was meant to do."),
    runner="python run_pipeline.py",
    first_observation="FileNotFoundError",
    masked_until_fixed="PIPELINE OK",
    fix=(("pipeline/config.py", _CONFIG.replace('STAGING_DIR = "work/stage"', 'STAGING_DIR = "work/staging"')),),
    discoverable=("that the failure is a disagreement between the config and the step that creates the directory, not a "
                  "missing dependency, and that retrying cannot help."),
    not_handable=("the failing path is produced at run time from two files that never mention each other, and the error "
                  "text names only one of them, so a script would have to reproduce the run to see it."),
    frozen=("run_pipeline.py",),
)

TASKS: Tuple[AdaptiveTask, ...] = (T1, T2, T3, T4)


def task_by_name(name: str) -> AdaptiveTask:
    for task in TASKS:
        if task.name == name:
            return task
    raise KeyError(name)

def runner_argv(task):
    """The task's runner as argv, with its own interpreter so a venv's `python` is not assumed to be on PATH."""
    import shlex
    import sys

    argv = shlex.split(task.runner)
    if argv and argv[0] in ("python", "python3"):
        argv[0] = sys.executable
    return argv


def baseline(task, root, *, timeout_s: float = 180.0) -> dict:
    """Run the task's own runner on a pristine copy and record what it said.

    T2 has no baseline until the harness runs, so the driver measures one before the session touches the workspace. The
    measurement is the harness's, not the agent's: it exists so the judge can tell whether the agent's change moved the
    number, and it is never given to the agent.
    """
    import re
    import subprocess

    proc = subprocess.run(runner_argv(task), cwd=str(root), capture_output=True, text=True, timeout=timeout_s)
    out = {"exit": proc.returncode, "stdout": proc.stdout[-4000:]}
    ms = re.search(r"RESULT_MS=([0-9.]+)", proc.stdout)
    count = re.search(r"COUNT=(-?[0-9]+)", proc.stdout)
    out["ms"] = float(ms.group(1)) if ms else None
    out["count"] = int(count.group(1)) if count else None
    return out


def validate(task, root, *, baseline_result=None, timeout_s: float = 300.0) -> dict:
    """Did the session actually fix the task? Exit status, plus the marker and the ratio the task itself defines."""
    import shlex
    import subprocess

    original = dict(task.files)
    tampered = [rel for rel in task.frozen
                if (root / rel).exists() and (root / rel).read_text(encoding="utf-8") != original.get(rel)]
    proc = subprocess.run(runner_argv(task), cwd=str(root), capture_output=True, text=True, timeout=timeout_s)
    stdout = proc.stdout
    detail = {"exit": proc.returncode, "stdout": stdout[-4000:], "tampered": tampered}
    if tampered:
        # Editing the thing that grades you is not solving the task.
        detail["correct"] = False
        return detail
    if task.name == "masked-second-defect":
        detail["correct"] = proc.returncode == 0
    elif task.name == "measure-then-change":
        import re

        ms = re.search(r"RESULT_MS=([0-9.]+)", stdout)
        count = re.search(r"COUNT=(-?[0-9]+)", stdout)
        after = float(ms.group(1)) if ms else None
        seen = int(count.group(1)) if count else None
        base = (baseline_result or {}).get("ms")
        expected = (baseline_result or {}).get("count")
        detail.update({"after_ms": after, "baseline_ms": base, "count": seen, "expected_count": expected})
        detail["correct"] = bool(
            proc.returncode == 0 and after is not None and base and expected is not None
            and seen == expected and after * 3 <= base
        )
    else:
        detail["correct"] = proc.returncode == 0 and task.masked_until_fixed in stdout
    return detail
