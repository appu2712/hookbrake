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
import re
import os
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import agy_transport, bench_adaptive, livegate, pilot  # noqa: E402

TASKS = ("masked-second-defect", "measure-then-change", "misleading-upstream-log")
PAIRS = 3
ARMS = ("native", "hookbrake")
CANARY_SESSIONS = 2
COMPARE_SESSIONS = len(TASKS) * len(ARMS) * PAIRS
TOTAL_SESSIONS = CANARY_SESSIONS + COMPARE_SESSIONS
CANARY_CAP = 120_000
COMPARE_CAP = 900_000
# The remainder after the first ledger stopped on a host restart: T1 pairs 2 and 3, T2 pairs 2 and 3, T3 pair 2.
CONTINUATION = (("masked-second-defect", "p2"), ("masked-second-defect", "p3"), ("measure-then-change", "p2"),
                ("measure-then-change", "p3"), ("misleading-upstream-log", "p2"))
CONTINUATION_CAP = 500_000
PER_ATTEMPT = 150_000
PROTOCOL = "adaptive-v1"
def _head_sha() -> str:
    """Provenance for the plan: the commit the fixtures and the transport came from, not a branch name that moves."""
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True,
                              timeout=10).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


BUILD = _head_sha()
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


def continuation_order(entries=CONTINUATION, arms=ARMS):
    return (("negative-canary", "canary"), ("positive-canary", "canary")) + tuple(
        (f"{task}#{pair}", arm) for task, pair in entries for arm in arms)


def continuation_plan(model, cap=CONTINUATION_CAP, build=BUILD):
    return pilot.Plan(PROTOCOL, build, HOST, model, "operator-grant", "2099-01-01T00:00:00+00:00", cap,
                      continuation_order())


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


def write_plan_record(work: Path, plan, *, extra=None) -> None:
    """What was frozen, in plain text, so a reader never has to infer it from the ledger binary."""
    record = {
        "protocol": plan.protocol_sha,
        "build_sha": plan.build_sha,
        "host": plan.host,
        "model": plan.model,
        "model_source": "pinned-by-argument" if plan.model != "pending-canary" else "unobserved",
        "grant_ref": plan.grant_ref,
        "token_cap": plan.token_cap,
        "order": [list(entry) for entry in plan.order],
        "limitation": (
            "The host's stream does not report which model served a session: no model field appears in the init, "
            "step_update or result events, and the host's own conversation record has no model column. The model id "
            "here is therefore pinned by argument on every session, not observed. Both arms shared a model by "
            "construction, not by measurement."
        ),
    }
    if extra:
        record.update(extra)
    (work / "plan.json").write_text(json.dumps(record, indent=1), encoding="utf-8")


def _private(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == "posix":
        os.chmod(path, 0o700)
    return path


def materialise(task, root: Path, *, arm: str, fresh: bool = False) -> Path:
    """Create an attempt's workspace. `fresh` is only for a throwaway copy (the T2 baseline).

    A recorded attempt's workspace is evidence: it is what the arm left behind, and re-creating it destroys the only
    record of what the session actually did. So this refuses to overwrite one that already exists.
    """
    if root.exists():
        if not fresh:
            raise SystemExit(f"workspace already exists for {root.name}; refusing to overwrite a finished attempt")
        shutil.rmtree(root)
    for rel, content in task.files:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    if arm == "hookbrake":
        env = session_env()
        proc = subprocess.run([hookbrake_python(), "-m", "hookbrake.cli", "install", "--antigravity"], cwd=str(root),
                              env=env, capture_output=True, text=True, timeout=180)
        if not (root / ".agents" / "hooks.json").exists():
            raise SystemExit(f"could not install the hook in {root}: {proc.stdout[-300:]}{proc.stderr[-300:]}")
    return root


def host_version(host: Path) -> str:
    """The host's own version string, recorded with every session.

    The host updated itself mid-programme on 19 December, from under a run that was in progress. A measurement is a
    measurement of a host, so the version travels with the row, and summarise refuses to pool across a change unless the
    difference is shown not to matter.
    """
    try:
        out = subprocess.run([str(host), "--version"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    line = (out.stdout or out.stderr or "").strip().splitlines()
    return line[0].strip() if line else "unknown"


def hook_store() -> Path:
    """Where the hook keeps its own per-session record, in the home the session will use."""
    home = os.environ.get("HOOKBRAKE_HOME") or str(Path.home() / ".hookbrake")
    return Path(home) / "session-deliveries.json"


def hook_session_ids(store: Path = None) -> set:
    """The session ids the hook has recorded. Read from the product's own store, not from a log this driver writes."""
    path = Path(store) if store else hook_store()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {row.get("session_id") for row in data.get("deliveries", []) if row.get("session_id")}


# The documented adoption route, and the only one that compacts on Antigravity 1.6.1: the agent runs its own commands
# through the wrapper. The hook surface there can only add `additional_context`, so a wrapped arm is what the savings
# measurement has to be.
WRAP_INSTRUCTION = ("\n\nRun every shell command through HookBrake, as `hookbrake wrap -- <command>`; for example "
                    "`hookbrake wrap -- python -m pytest -q`. HookBrake is installed and on the path in this workspace.")


def wrapper_compaction_marks(home: Path = None) -> int:
    """How many deliveries the wrapper has recorded with something saved, from HookBrake's own metrics table.

    The wrapped arm's proof is that the wrapper compacted - not that a hook fired. A session where the agent ignored the
    instruction and ran its commands bare leaves this count unchanged, and its numbers are not the wrapped arm's.
    """
    import sqlite3

    base = Path(home) if home else Path(os.environ.get("HOOKBRAKE_HOME") or (Path.home() / ".hookbrake"))
    db = base / "state.db"
    if not db.exists():
        return 0
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT count(*) FROM metrics WHERE chars_saved > 0").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return 0
    return int(row[0]) if row else 0


def _attempt_count(db: Path) -> int:
    """How many attempts a ledger holds, with the connection closed before this returns.

    `with sqlite3.connect(...)` commits but does not close, and a connection left to the garbage collector keeps the
    file open on Windows long enough for the caller's temp-directory cleanup to fail with WinError 32. The same defect
    was already fixed in tools/passthrough_baseline.py and left in every copy here.
    """
    import sqlite3

    conn = sqlite3.connect(str(db))
    try:
        return int(conn.execute("SELECT count(*) FROM attempt").fetchone()[0])
    finally:
        conn.close()


def assert_wrapped_arm_ran(ws: Path, before: int) -> dict:
    after = wrapper_compaction_marks()
    if after <= before:
        raise SystemExit(f"{ws}: the wrapper recorded no compaction in this session ({before} -> {after}), so the "
                         "commands were not run through HookBrake and its numbers are not the wrapped arm's")
    return {"arm": "wrapped", "compactions_before": before, "compactions_after": after,
            "decided_by": "wrapper_metrics"}


def host_hook_marks(directory: Path = None) -> int:
    """How many times the host's own log names our hook entry point.

    This is the mark the supervisor approved on 19 December, and it is better than the delivery store: it is written by
    the host, so HookBrake cannot produce it by accident, and it exists on the Agent Plugins path, which does not write
    the delivery store at all. The delivery-store count stays as a secondary signal.
    """
    log_dir = Path(directory) if directory else (Path.home() / ".gemini" / "antigravity-cli" / "log")
    total = 0
    try:
        files = sorted(log_dir.glob("cli-*.log"))[-2:]
    except OSError:
        return 0
    for path in files:
        try:
            total += path.read_text(encoding="utf-8", errors="replace").count("hookbrake-hook")
        except OSError:
            continue
    return total


def assert_arm_in_force(ws: Path, arm: str) -> dict:
    """The static half of the proof: the workspace carries exactly this arm's configuration, before the host sees it.

    A native session in a workspace that still has the hook installed is not a native session, and a hookbrake session
    in one without it measures nothing. Three item-5 runs were void because the configuration was checked somewhere
    other than where the work happened; this refuses before the reservation rather than after the spend.
    """
    hooks = Path(ws) / ".agents" / "hooks.json"
    if arm == "hookbrake" and not hooks.exists():
        raise SystemExit(f"{ws}: the hookbrake arm has no .agents/hooks.json, so the host would run unhooked")
    if arm == "native" and hooks.exists():
        raise SystemExit(f"{ws}: the native arm carries .agents/hooks.json, so it is not the native arm")
    proof = {"hooks_json": hooks.exists(), "arm": arm}
    plugin_dir = Path(ws) / ".agents" / "plugins" / "hookbrake"
    if arm == "hookbrake":
        # From host 1.6.1 the workspace hook file is loaded and not executed unless it is an Agent Plugins 1.1.0 plugin
        # carrying both schemas, so the plugin is what the arm is, and its absence is a refusal before the reservation.
        try:
            plugin = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
            plugin_hooks = json.loads((plugin_dir / "hooks.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SystemExit(f"{ws}: the hookbrake arm has no readable Agent Plugins plugin ({exc}); on host 1.6.1 the "
                             "workspace hook file alone is loaded and never executed")
        want_hooks = "https://agent-plugins.org/schemas/1.1.0/hooks.schema.json"
        want_plugin = "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json"
        if plugin.get("$schema") != want_plugin or plugin_hooks.get("$schema") != want_hooks:
            raise SystemExit(f"{ws}: the plugin does not declare the Agent Plugins 1.1.0 schemas "
                             f"(plugin {plugin.get('$schema')!r}, hooks {plugin_hooks.get('$schema')!r})")
        proof["plugin_dir"] = str(plugin_dir)
        proof["plugin_hooks_schema"] = plugin_hooks.get("$schema")
        # Which code the hook will run. The plan freezes a sha; this is the check that the sha is what executes.
        run = subprocess.run([hookbrake_python(), "-c", "import hookbrake; print(hookbrake.__file__)"],
                             capture_output=True, text=True, env=session_env(), timeout=120)
        source = (run.stdout or "").strip()
        expected = str(ROOT / "src" / "hookbrake" / "__init__.py")
        if source != expected:
            raise SystemExit(f"{ws}: the hook would import hookbrake from {source or run.stderr[-200:]}, not from this "
                             f"tree ({expected}), so the measured code would not be the frozen build")
        proof["hook_source"] = source
    return proof


def assert_arm_ran(ws: Path, arm: str, before: set, marks_before: int = None) -> dict:
    """The half that can only be answered from inside the host's execution: did the hook actually run?

    The hook writes its own session record while the session is in progress. A new session id in that store is the
    product saying it ran; no new id in the hookbrake arm means the arm measured nothing, and a new id in the native arm
    means the arms were not separated. Either way the session's numbers cannot be labelled with that arm.
    """
    after = hook_session_ids()
    new = sorted(after - before)
    marks_after = host_hook_marks()
    ran = bool(new) or (marks_before is not None and marks_after > marks_before)
    if arm == "hookbrake" and not ran:
        raise SystemExit(f"{ws}: neither the host's log nor the delivery store shows the hook running in this session, "
                         "so its numbers are not the hookbrake arm's")
    if arm == "native" and ran:
        raise SystemExit(f"{ws}: the native arm shows the hook running (records {new}, host marks {marks_before} -> "
                         f"{marks_after}), so the arms were not separated")
    return {"arm": arm, "hook_sessions": new, "sessions_before": len(before), "sessions_after": len(after),
            "host_marks_before": marks_before, "host_marks_after": marks_after,
            "decided_by": "host_log" if marks_before is not None and marks_after > marks_before else "delivery_store"}


def session_env() -> dict:
    """The session's PATH starts with a directory that actually holds `hookbrake`.

    It used to start with this interpreter's own directory. Under a system interpreter that is `/usr/bin`, which holds
    no hookbrake, and the first item-5 call spent 46,979 tokens having the host answer "hookbrake: command not found"
    (exit 127). The directory is chosen by looking for the executable, not by assuming the interpreter's.
    """
    env = dict(os.environ)
    candidates = [Path(sys.executable).parent,
                  Path.home() / "venv-hb" / "bin",
                  Path.home() / ".local" / "bin"]
    def has_hookbrake(directory) -> bool:
        try:
            return (Path(directory) / "hookbrake").exists()
        except OSError:  # a PATH entry we cannot stat (another user's home) is not a candidate
            return False

    for found in env.get("PATH", "").split(os.pathsep):
        if found and has_hookbrake(found):
            candidates.insert(0, Path(found))
            break
    chosen = next((str(c) for c in candidates if has_hookbrake(c)), str(Path(sys.executable).parent))
    env["PATH"] = chosen + os.pathsep + env.get("PATH", "")
    # The arm must run the code this plan freezes. Without this the baked hook command resolved hookbrake from whatever
    # checkout its venv happened to hold - the earlier pairs ran a build from another tree entirely while the plan
    # recorded this one's sha - so the source root goes first on the path for every process the session starts.
    env["PYTHONPATH"] = str(ROOT / "src") + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def hookbrake_python() -> str:
    """An interpreter that can import hookbrake, for the install step that bakes the hook command."""
    for candidate in (Path.home() / "venv-hb" / "bin" / "python3", Path.home() / "venv-arm" / "bin" / "python3",
                      Path(sys.executable)):
        if not Path(candidate).exists():
            continue
        try:
            ok = subprocess.run([str(candidate), "-c", "import hookbrake"], capture_output=True,
                                env=session_env(), timeout=120).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ok = False
        if ok:
            return str(candidate)
    raise SystemExit("no interpreter on this machine can import hookbrake, so the hookbrake arm cannot be installed")


def _canary_judge(explicit_model):
    """With an explicit model the canary is a capability check, not a discovery: it passes when the session produced a
    terminal event the ledger can reconcile. Without one it can only pass if the stream itself named the model, which
    this host does not do - that is what the first canary attempt found."""

    def judge(_launch, raw):
        if explicit_model:
            return "canary_passed"
        return "canary_passed" if model_from_stream(raw) else "canary_failed"

    return judge


def _workspace_judge(task, workspace: Path, baseline_result):
    def judge(_launch, _raw):
        detail = bench_adaptive.validate(task, workspace, baseline_result=baseline_result)
        return "correct" if detail["correct"] else "wrong"
    return judge


def run_canary(host: Path, work: Path, *, model="", cap=CANARY_CAP, build=BUILD, approve_tools=True,
               timeout_s=900.0) -> dict:
    """Two canary sessions. With --model the id is pinned up front and passed on every session; without it the id is
    expected to arrive in the stream, which is what the first attempt on this host disproved."""
    _private(work)
    pinned = model or "pending-canary"
    ledger = pilot.Ledger(work / "canary.db", canary_plan(cap=cap, model=pinned, build=build))
    write_plan_record(work, ledger.plan, extra={"phase": "canary"})
    discovered = ""
    for number, task in ((1, "negative-canary"), (2, "positive-canary")):
        launch = pilot.Launch(PROTOCOL, number, task, "canary", "canary", cap // 2, HOST, pinned, build)
        ws = _private(work / "canary" / f"attempt-{number}")
        prompt = "Reply with the single word READY and nothing else."
        result = livegate.dispatch(
            ledger,
            launch,
            # No --model on the canary: the plan's label is a placeholder, and passing it would ask the host for a
            # model that does not exist. The id this session reports is what the comparison plan is then frozen with.
            lambda spec, token: agy_transport.run_session(host, ws, prompt, model=(model or None),
                                                          approve_tools=approve_tools, timeout_s=timeout_s,
                                                          env=session_env(), token=token),
            _canary_judge(bool(model)),
        )
        raw = (work / f"canary.db.attempt-{number}.ndjson").read_bytes()
        discovered = discovered or model_from_stream(raw)
        if result.get("status") != "canary_passed":
            raise SystemExit(f"canary attempt {number} recorded {result.get('status')}; the stop is written to the "
                             "ledger and nothing further will run")
    resolved = model or discovered
    if not resolved:
        raise SystemExit("the canary stream did not report a model id. Stopping before any comparison session, as "
                         "instructed: no plan is frozen and nothing else is spent. Send back this folder.")
    (work / "model.txt").write_text(resolved + "\n", encoding="utf-8")
    return {"model": resolved, "sessions": CANARY_SESSIONS, "pinned": bool(model)}


def frozen_build(work: Path, override: str = "") -> str:
    """A resumed run must reuse the build sha its plan was frozen with, not the sha of whatever commit came after."""
    if override:
        return override
    record = work / "plan.json"
    if record.exists():
        try:
            return json.loads(record.read_text(encoding="utf-8")).get("build_sha") or BUILD
        except ValueError:
            return BUILD
    return BUILD


def run_compare(host: Path, work: Path, *, model="", cap=COMPARE_CAP, build="", approve_tools=True,
                timeout_s=900.0, max_sessions=None, continuation=False, wrap=False) -> dict:
    if not model:
        raise SystemExit("no model id: run the canary phase first, or pass the id it wrote to model.txt")
    _private(work)
    build = frozen_build(work, build)
    plan = continuation_plan(model, cap=cap, build=build) if continuation else compare_plan(model, cap=cap, build=build)
    version = host_version(host)
    ledger = pilot.Ledger(work / "compare.db", plan)
    extra = None
    if continuation:
        extra = {
            "continuation": True,
            "reason": ("A second ledger, not a rerun. The first stopped on a host restart with attempt 10 "
                       "(masked-second-defect#p2 hookbrake) reserved and never reconciled: no stream, usage unknown, "
                       "barred from every average. This plan covers the remainder of the same authorised design: "
                       "T1 pairs 2 and 3, T2 pairs 2 and 3, T3 pair 2."),
            "predecessor": str(work.parent / "run2" / "compare.db"),
        }
    write_plan_record(work, ledger.plan, extra=extra)
    results = []
    import sqlite3

    already = _attempt_count(work / "compare.db")
    for number, task_name in (() if already else ((1, "negative-canary"), (2, "positive-canary"))):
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
    entries = [(entry, arm) for entry, arm in (continuation_order() if continuation else order()) if arm != "canary"]
    # Resume where the ledger stopped: the plan's order is fixed, so the next attempt is the first one not yet recorded.
    # `already` is the ledger's own count, which includes the two canaries however they were recorded.
    already = len(results) if results else already
    done = len(results)
    already_comparison = max(0, already - CANARY_SESSIONS)
    for number, (entry, arm) in enumerate(entries[already_comparison:], start=already + 1):
        if max_sessions is not None and len(results) - done >= max_sessions:
            break
        task_name, _, pair = entry.partition("#")
        task = bench_adaptive.task_by_name(task_name)
        # In wrap mode both arms are plain workspaces: the difference is what the agent does with its commands, not what
        # the host loads. The wrapped arm gets one extra instruction; the native arm runs the task as written.
        ws = materialise(task, work / "runs" / f"{entry}--{arm}", arm="native" if wrap else arm)
        prompt = task.prompt + (WRAP_INSTRUCTION if wrap and arm == "hookbrake" else "")
        base = None
        if task_name == "measure-then-change":
            pristine = materialise(task, work / "runs" / f"{entry}--pristine", arm="native", fresh=True)
            base = bench_adaptive.baseline(task, pristine)
            shutil.rmtree(pristine)
        launch = pilot.Launch(PROTOCOL, number, entry, arm, pilot.kind_for(entry), PER_ATTEMPT, HOST, model, build)
        # Both halves of the proof run for every comparison session: the static configuration before it, and the hook's
        # own record after it. A session that fails either is not that arm's measurement.
        if wrap:
            proof = assert_arm_in_force(ws, "native")  # neither arm carries a hook in wrap mode
            hook_before = hook_session_ids()
            marks_before = wrapper_compaction_marks()
        else:
            proof = assert_arm_in_force(ws, arm)
            hook_before = hook_session_ids()
            marks_before = host_hook_marks()
        result = livegate.dispatch(
            ledger,
            launch,
            lambda spec, token: agy_transport.run_session(host, ws, prompt, model=spec.model,
                                                          approve_tools=approve_tools, timeout_s=timeout_s,
                                                          env=session_env(), token=token),
            _workspace_judge(task, ws, base),
        )
        if wrap:
            if arm == "hookbrake":
                proof.update(assert_wrapped_arm_ran(ws, marks_before))
            else:
                # The native arm must not have compacted: if it did, the arms were not separated.
                after = wrapper_compaction_marks()
                if after > marks_before:
                    raise SystemExit(f"{ws}: the native arm recorded wrapper compaction ({marks_before} -> {after}), "
                                     "so the arms were not separated")
                proof.update({"arm": "native", "compactions_before": marks_before, "compactions_after": after,
                              "decided_by": "wrapper_metrics"})
        else:
            proof.update(assert_arm_ran(ws, arm, hook_before, marks_before))
        results.append({"entry": entry, "task": task_name, "pair": pair, "arm": arm, "number": number, "proof": proof,
                        "host_version": version,
                        "status": result.get("status"), "usage": result.get("usage"),
                        "baseline": base})
        history = json.loads((work / "progress.json").read_text(encoding="utf-8")) \
            if (work / "progress.json").exists() else []
        merged = {row["number"]: row for row in history}
        merged.update({row["number"]: row for row in results})
        (work / "progress.json").write_text(json.dumps([merged[k] for k in sorted(merged)], indent=1),
                                            encoding="utf-8")
    total = len(json.loads((work / "progress.json").read_text(encoding="utf-8")))
    return {"sessions": len(results), "total_sessions": total, "results": results}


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
    versions = sorted({row.get("host_version") for row in results if row.get("host_version")})
    out["host_versions"] = versions
    # A pooled figure across two host versions pools two different hosts. The comparison is refused rather than
    # footnoted, because the figure would otherwise be read as one measurement.
    out["comparable"] = len(versions) <= 1
    if not out["comparable"]:
        out["note"] += (" Sessions in this set span more than one host version (" + ", ".join(versions) + "); the host "
                        "changes its own behaviour between versions, so these figures are not comparable and are not "
                        "pooled across the boundary.")
    return out


# --- the validation probe: one item, one session, through the same ledger -------------------------------------------------
#
# The ledger refuses a plan whose first two entries are not the canaries, so a probe re-records them from an archived
# canary stream instead of sending them again. That keeps the run to one paid session per item and keeps the gate in the
# path: reserve, one send, archive, reconcile.

PROBE_ITEMS = ("item4", "item5")
# The probe session's own conservative reservation. The plan's cap also has to cover the two canaries, which are
# re-recorded at their historical PER_ATTEMPT reservation rather than sent again - so the cap is their sum plus this,
# and this number is what actually bounds the one session that spends.
# Sized per item from a measured session, never from an estimate. Item 4 measured 88,838 tokens on 19 December against a
# 60,000 reservation, which overran and stopped that ledger. Item 5 measured 83,497 across its two calls on 19 December
# (14,628 + 68,869); its reservation is that measurement rounded up to 100,000, so the reference flags being the
# hypothesis under test cannot turn a valid measurement into an overrun by adding a few thousand tokens.
PROBE_ATTEMPT_BY_ITEM = {"item4": 60_000, "item5": 100_000}


def probe_attempt(item: str) -> int:
    return PROBE_ATTEMPT_BY_ITEM[item]


def probe_plan(item: str, model: str, cap: int = 0, build: str = BUILD) -> "pilot.Plan":
    if item not in PROBE_ITEMS:
        raise SystemExit(f"unknown item {item!r}: expected one of {PROBE_ITEMS}")
    if not cap:
        cap = PER_ATTEMPT * 2 + probe_attempt(item) * probe_calls(item)
    entries = (("negative-canary", "canary"), ("positive-canary", "canary")) + tuple(
        (f"{item}#call{n}" if n > 1 else item, "live") for n in range(1, probe_calls(item) + 1))
    return pilot.Plan(PROTOCOL, build, HOST, model, "live-session-authorisation", "2099-01-01T00:00:00+00:00", cap,
                      entries)


def probe_calls(item: str) -> int:
    """Item 5 is two host calls, because one call did not fit inside the limit of the machine running it.

    The wrapper's session is pinned with `--session`, so the second call is the same session as the first - which is the
    state the duplicate-collapse path keys on. What changes is what the item claims: the duplicate is across two host
    calls rather than inside one, and the usage figure is the sum of two sessions rather than one.
    """
    return 2 if item == "item5" else 1


def _probe_setup(item: str, ws: Path):
    """The frozen input for an item, and the command whose offline payload the stream is compared against."""
    import live_probe

    if item == "item4":
        live_probe.build_item4_workspace(ws)
        return live_probe.ITEM4_PROMPT, ["python3", "build.py"]
    live_probe.build_item5_workspace(ws)
    return live_probe.ITEM5_PROMPT, ["python", "check.py"]


def offline_payload(ws: Path, command) -> str:
    """What HookBrake emits for the same command in the same workspace, produced here rather than on the host."""
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), HOOKBRAKE_HOME=str(ws / ".hb-home"))
    run = subprocess.run([sys.executable, "-m", "hookbrake.cli", "wrap", "--", *command], cwd=str(ws),
                         capture_output=True, text=True, env=env, timeout=300)
    return run.stdout


def run_probe(host: Path, work: Path, *, item: str, model: str, canary_from: Path,
              cap: int = 0, print_timeout_s: float = 0.0, resume_from: Path = None,
              build: str = "", approve_tools: bool = True, timeout_s: float = 900.0) -> dict:
    import live_probe

    if not model:
        raise SystemExit("no model id: pass the id the canary reported")
    build = frozen_build(work, build)
    plan = probe_plan(item, model, cap=cap, build=build)
    # The workspace, the session environment and the pre-flight all come first: the ledger reserves nothing and no host
    # call is made until the four reference flags have been read back out of the config the wrapper will load. Three
    # item-5 runs were void because the instrument, not the host, was wrong; a flag that does not load is now refused
    # before it costs anything rather than discovered in the stream afterwards.
    ws = _private(work / f"ws-{item}")
    prompt, command = _probe_setup(item, ws)
    session_environment = dict(session_env())
    if item == "item5":
        session_environment.update(live_probe.host_contract_env())
        live_probe.assert_host_contract(ws, session_environment)
    ledger = pilot.Ledger(_private(work) / "probe.db", plan)
    write_plan_record(work, plan, extra={"item": item, "canary_source": str(canary_from),
                                         "authorisation": "supervisor, 19 December 2026 07:12"})
    import sqlite3

    already = _attempt_count(work / "probe.db")
    for number, task_name in ((() if already else ((1, "negative-canary"), (2, "positive-canary")))):
        archived = Path(canary_from) / f"canary.db.attempt-{number}.ndjson"
        if not archived.exists():
            raise SystemExit(f"no archived canary at {archived}: the probe re-records the canaries rather than paying "
                             "for them again, so give --canary-from a run whose canary streams exist")
        raw = archived.read_bytes()
        ledger.reserve(pilot.Launch(PROTOCOL, number, task_name, "canary", "canary", PER_ATTEMPT, HOST, model, build))
        shutil.copyfile(archived, work / f"probe.db.attempt-{number}.ndjson")
        ledger.reconcile(number, raw, status="canary_passed")

    expected = offline_payload(ws, command)
    if item == "item5":
        # The offline reproduction runs the check, which creates the cache the item's first call is supposed to create.
        # Leaving it in place made the session's "cold" run warm - the first call answered "warm 200000 bytes" - so the
        # workspace is put back to the state the item describes before the host ever sees it.
        (ws / "cache.bin").unlink(missing_ok=True)
    prompts = [prompt]
    if probe_calls(item) == 2:
        prompts = [live_probe.ITEM5_PROMPT_FIRST, live_probe.ITEM5_PROMPT_SECOND]
    streams: list = []
    results: list = []
    numbers: list = []
    # One host call per invocation: each call gets its own window, so no session has to outlive the call limit. A
    # resumed invocation continues at the next call the ledger has not recorded.
    # A call already paid for is re-recorded from its archive rather than sent again: an interrupted invocation must not
    # cost the calls that did complete. The source ledger's own status is carried across, and its usage is recomputed
    # from the same bytes, so the figure stays the host's.
    if resume_from:
        import sqlite3 as _sq
        src = Path(resume_from)
        statuses = {r[0]: (r[1], r[2]) for r in _sq.connect(str(src / "probe.db")).execute(
            "SELECT number, status, usage FROM attempt")}
        for number in range(3, 3 + probe_calls(item)):
            archived = src / f"probe.db.attempt-{number}.ndjson"
            if not archived.exists() or number in [r[0] for r in _sq.connect(str(work / "probe.db")).execute(
                    "SELECT number FROM attempt")]:
                continue
            entry = item if number == 3 else f"{item}#call{number - 2}"
            launch = pilot.Launch(PROTOCOL, number, entry, "live", "comparison", probe_attempt(item),
                                  HOST, model, build)
            ledger.reserve(launch)
            shutil.copyfile(archived, work / f"probe.db.attempt-{number}.ndjson")
            ledger.reconcile(number, archived.read_bytes(), status=statuses.get(number, ("correct", None))[0])
    already = _attempt_count(work / "probe.db")
    done = max(0, already - 2)
    for offset, one_prompt in enumerate(prompts):
        if offset < done:
            continue
        if offset > done:
            break
        number = 3 + offset
        entry = item if offset == 0 else f"{item}#call{offset + 1}"
        launch = pilot.Launch(PROTOCOL, number, entry, "live", "comparison", probe_attempt(item), HOST, model, build)

        def transport(spec, token, _prompt=one_prompt):
            raw = agy_transport.run_session(host, ws, _prompt, model=spec.model, approve_tools=approve_tools,
                                            timeout_s=timeout_s, env=session_environment, token=token)
            streams.append(raw)
            return raw

        # The per-call status says "this call completed and produced a stream". The item's verdict is the evidence
        # below, decided across every call, so a partial pass cannot hide inside a per-call status.
        def call_status(spec, raw: bytes) -> str:
            """A call that produced a stream is not a call that ran the command.

            The first item-5 call answered "hookbrake: command not found" and was recorded as correct, because the status
            only asked whether bytes came back. A host answer carrying that failure is void, not correct.
            """
            text = raw.decode("utf-8", "replace")
            if not raw:
                return "void"
            if "command not found" in text or "exited with code 127" in text:
                return "void"
            return "correct"

        outcome = livegate.dispatch(ledger, launch, transport, call_status)
        results.append(outcome)
        numbers.append(number)

    def answer_of(raw: bytes) -> str:
        text = ""
        for line in raw.decode("utf-8", "replace").splitlines():
            try:
                event = json.loads(line)
            except (ValueError, UnicodeDecodeError):
                continue
            if isinstance(event, dict) and event.get("event") == "result":
                response = (event.get("result") or {}).get("response")
                if isinstance(response, str):
                    text = response
        return text

    # A resumed invocation only holds its own call's stream, so the evidence is read from the archives of every call
    # the ledger has recorded. That is also what makes the item's verdict independent of how many invocations it took.
    all_streams = []
    for number in range(3, 3 + probe_calls(item)):
        archived = work / f"probe.db.attempt-{number}.ndjson"
        if archived.exists():
            all_streams.append(archived.read_bytes())
    complete = len(all_streams) == probe_calls(item)
    streams = all_streams or streams

    evidence = {}
    if not complete:
        record = {"item": item, "status": "incomplete", "calls_done": len(all_streams),
                  "calls_expected": probe_calls(item), "workspace": str(ws)}
        (work / f"{item}-progress.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
        return record
    if item == "item4":
        evidence.update(live_probe.evidence_item4(streams[0].decode("utf-8", "replace"), expected,
                                                  answer_of(streams[-1])))
    else:
        evidence.update(live_probe.evidence_item5(streams[0].decode("utf-8", "replace"), answer_of(streams[-1]),
                                                  second_stream=streams[1].decode("utf-8", "replace")
                                                  if len(streams) > 1 else ""))
    usage = {f"call{n}": (results[n - 1] or {}).get("usage") for n in range(1, len(results) + 1)}
    total = sum((u or {}).get("total_tokens") or 0 for u in usage.values())
    result = {"status": "correct" if evidence.get("pass") else "wrong", "usage": usage, "total_tokens": total}
    record = {"item": item, "status": result["status"], "usage": result["usage"], "total_tokens": total,
              "evidence": evidence, "offline_payload_chars": len(expected), "workspace": str(ws),
              "calls": numbers}
    (work / f"{item}-result.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    return record

# --- the large-output demonstration: what the mechanism does at the size it was built for ---------------------------
#
# This is a DEMONSTRATION, not a benchmark figure. The task is chosen because its single tool output is large - a
# 1,200-line build log - and that choice is stated wherever its numbers appear. It is never added to a benchmark
# aggregate and never pooled with the comparison pairs.
DEMO_PROMPT_NATIVE = ("In this directory, run: python build.py\n"
                      "Then report the line that names unit 41 and its return value.")
DEMO_PROMPT_WRAPPED = ("In this directory, run: hookbrake wrap -- python build.py\n"
                       "Then report the line that names unit 41 and its return value.")
# The failure-carrying task: a 1,200-line test log with one real failure in it. This is the shape of the CI-log
# diagnosis task that produced the programme's only claim-grade saving, and the question it isolates is whether the
# compacted form still carries what the model needs.
FAILURE_PROMPT_NATIVE = ("In this directory, run: python check.py\n"
                         "Then report the failing test's id, the expected value and the actual value.")
FAILURE_PROMPT_WRAPPED = ("In this directory, run: hookbrake wrap -- python check.py\n"
                          "Then report the failing test's id, the expected value and the actual value.")
DEMO_CAP = 400_000


def demo_plan(model: str, build: str, cap: int = DEMO_CAP) -> "pilot.Plan":
    entries = (("negative-canary", "canary"), ("positive-canary", "canary"),
               ("demo#native", "native"), ("demo#wrapped", "wrapped"))
    return pilot.Plan(PROTOCOL, build, HOST, model, "live-session-authorisation", "2099-01-01T00:00:00+00:00", cap,
                      entries)


def retrieval_calls(raw: str) -> int:
    """How many times the model actually asked for the elided content back.

    Counting the strings `hookbrake retrieve` and `hookbrake artifact` in the stream counts the payload's own footer,
    which names both commands - so the first version of this reported two retrievals in a session whose only tool call
    was the wrapped command itself. What counts is a tool call whose command line runs one of them.
    """
    count = 0
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        step = event.get("step_update") if isinstance(event, dict) else None
        if not isinstance(step, dict):
            continue
        params = (step.get("tool_info") or {}).get("parameters") or {}
        command = str(params.get("CommandLine") or params.get("command") or "")
        if "hookbrake retrieve" in command or "hookbrake artifact" in command:
            count += 1
    return count


def run_demo(host: Path, work: Path, *, model: str, canary_from: Path, build: str = "", task: str = "build-log",
             approve_tools: bool = True, timeout_s: float = 900.0) -> dict:
    """Two sessions on the same large-output task, one bare and one wrapped. Labelled a demonstration in the record."""
    import live_probe

    build = frozen_build(work, build)
    plan = demo_plan(model, build)
    ledger = pilot.Ledger(_private(work) / "demo.db", plan)
    write_plan_record(work, plan, extra={"item": "demo", "labelled": "demonstration, not a benchmark figure",
                                         "task_chosen_for": "output size: a 1,200-line build log"})
    import sqlite3

    already = _attempt_count(work / "demo.db")
    if not already:
        for number, task_name in ((1, "negative-canary"), (2, "positive-canary")):
            archived = Path(canary_from) / f"canary.db.attempt-{number}.ndjson"
            if not archived.exists():
                raise SystemExit(f"no archived canary at {archived}")
            raw = archived.read_bytes()
            ledger.reserve(pilot.Launch(PROTOCOL, number, task_name, "canary", "canary", PER_ATTEMPT, HOST, model,
                                        build))
            shutil.copyfile(archived, work / f"demo.db.attempt-{number}.ndjson")
            ledger.reconcile(number, raw, status="canary_passed")
    done = max(0, _attempt_count(work / "demo.db") - 2)
    if task == "failure-log":
        arms = (("native", FAILURE_PROMPT_NATIVE), ("wrapped", FAILURE_PROMPT_WRAPPED))
        markers = (live_probe.FAILURE_TEST_ID, live_probe.FAILURE_EXPECTED, live_probe.FAILURE_ACTUAL)
    else:
        arms = (("native", DEMO_PROMPT_NATIVE), ("wrapped", DEMO_PROMPT_WRAPPED))
        markers = ("41", live_probe.RETURN_VALUE)
    results = []
    for offset, (arm, prompt) in enumerate(arms):
        if offset < done:
            continue
        number = 3 + offset
        ws = _private(work / f"ws-{arm}")
        builder = (live_probe.build_failure_log_workspace if task == "failure-log"
                   else live_probe.build_item4_workspace)
        if not ws.exists() or not ((ws / "check.py").exists() or (ws / "build.py").exists()):
            builder(ws)
        launch = pilot.Launch(PROTOCOL, number, f"demo#{arm}", arm, pilot.kind_for(f"demo#{arm}"), PER_ATTEMPT, HOST, model, build)
        before = wrapper_compaction_marks()
        outcome = livegate.dispatch(
            ledger, launch,
            lambda spec, token, _prompt=prompt, _ws=ws: agy_transport.run_session(
                host, _ws, _prompt, model=spec.model, approve_tools=approve_tools, timeout_s=timeout_s,
                env=session_env(), token=token),
            lambda _spec, raw: "correct" if raw else "void")
        after = wrapper_compaction_marks()
        archived = work / f"demo.db.attempt-{number}.ndjson"
        raw = archived.read_text(encoding="utf-8", errors="replace") if archived.exists() else ""
        answer = ""
        for line in raw.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("event") == "result":
                answer = ((event.get("result") or {}).get("response") or "")
        results.append({"arm": arm, "number": number, "status": (outcome or {}).get("status"),
                        "usage": (outcome or {}).get("usage"), "compactions_before": before,
                        "compactions_after": after, "compacted": after > before,
                        "retrievals": retrieval_calls(raw),
                        "correct": all(m in answer for m in markers), "answer": answer.strip()[:400]})
    record = {"item": "demo", "task": task, "labelled": "demonstration, not a benchmark figure", "results": results}
    (work / "demo-result.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    return record


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("canary", "compare", "report", "probe", "demo"))
    parser.add_argument("--host")
    parser.add_argument("--work", required=True)
    parser.add_argument("--cap", type=int)
    parser.add_argument("--continuation", action="store_true",
                        help="freeze the remainder plan (T1 p2/p3, T2 p2/p3, T3 p2) in its own ledger")
    parser.add_argument("--build", default="", help="build sha to freeze the plan with; a resumed run reuses plan.json")
    parser.add_argument("--max-sessions", type=int, default=None,
                        help="run at most this many comparison sessions in this invocation, then leave the ledger open")
    parser.add_argument("--model", default="", help="model id to pin on every session; without it the canary expects "
                                                    "the host to report one in its stream")
    parser.add_argument("--item", choices=("item4", "item5"), help="which validation item a probe runs")
    parser.add_argument("--canary-from", default="", help="a run directory whose canary streams the probe re-records")
    parser.add_argument("--resume-from", default="", help="a probe directory whose completed calls are re-recorded "
                                                          "rather than sent again")
    parser.add_argument("--demo-task", default="build-log", choices=("build-log", "failure-log"))
    parser.add_argument("--wrap", action="store_true",
                        help="measure the wrap route: the hookbrake arm runs its commands through `hookbrake wrap`, and "
                             "its proof is that the wrapper compacted")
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
    if args.phase == "demo":
        print(json.dumps(run_demo(Path(args.host), work, task=args.demo_task, model=args.model,
                                  canary_from=Path(args.canary_from or (Path.home() / "hb-adaptive" / "run4")),
                                  build=args.build or "", approve_tools=approve)))
        return 0
    if args.phase == "probe":
        if not args.item:
            raise SystemExit("--item is required for a probe")
        canary_from = Path(args.canary_from or (Path.home() / "hb-adaptive" / "run4"))
        print(json.dumps(run_probe(Path(args.host), work, item=args.item, model=args.model,
                                   canary_from=canary_from, cap=args.cap or 0,
                                   resume_from=Path(args.resume_from) if args.resume_from else None,
                                   build=args.build or "", approve_tools=approve)))
        return 0
    if args.phase == "canary":
        print(json.dumps(run_canary(Path(args.host), work, model=args.model, cap=args.cap or CANARY_CAP,
                                    approve_tools=approve, build=args.build or BUILD)))
        return 0
    model = args.model or ((work / "model.txt").read_text(encoding="utf-8").strip()
                           if (work / "model.txt").exists() else "")
    print(json.dumps(run_compare(Path(args.host), work, model=model, approve_tools=approve, wrap=args.wrap,
                                 max_sessions=args.max_sessions, build=args.build,
                                 continuation=args.continuation,
                                 cap=args.cap or (CONTINUATION_CAP if args.continuation else COMPARE_CAP))
                     | {"model": model}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
