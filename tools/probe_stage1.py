"""Stage 1: one authorised live session, one question - does the host load our MCP server and surface its tools?

Every one of the eleven conditions is implemented here rather than remembered. See docs/STAGE1-PROBE.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import agy_transport, livegate, pilot  # noqa: E402

PROTOCOL, BUILD, HOST, CAP = "stage1-probe", "stage1-probe", "antigravity", 60_000
OUR_TOOLS = ("hookbrake_ask", "hookbrake_check_command", "hookbrake_redact_text", "hookbrake_retrieve")
CONFIG_DIR = Path.home() / ".gemini" / "config"
FREEZE = Path("/home/sandbox/hb-adaptive/freeze.json")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def config_state() -> dict:
    return {p.relative_to(CONFIG_DIR).as_posix(): {"sha256": sha(p), "bytes": p.stat().st_size}
            for p in sorted(CONFIG_DIR.rglob("*")) if p.is_file()}


def server_tools(home: Path) -> dict:
    requests = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "probe", "version": "1"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}]
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT / "src"), "HOME": str(home), "HOOKBRAKE_HOME": str(home)}
    proc = subprocess.run([sys.executable, "-m", "hookbrake.cli", "mcp"],
                          input="\n".join(json.dumps(r) for r in requests) + "\n",
                          capture_output=True, text=True, timeout=120, env=env)
    tools = {}
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("id") == 2:
            for tool in event["result"]["tools"]:
                tools[tool["name"]] = {"description": (tool.get("description") or "")[:120],
                                       "args": sorted((tool.get("inputSchema") or {}).get("properties", {}))}
    return tools


def inventory_from(stream: Path):
    if not stream.exists():
        return None
    for line in stream.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("event") == "init":
            return sorted((event.get("init") or {}).get("tools") or [])
    return None


def refuse_if_already_run(work: Path) -> None:
    """A second session needs a second authorisation, so a used work directory is refused.

    The ledger alone does not stop this: a reconciled canary advances the cursor to the next entry in the plan, and
    this plan names two canaries, so a second invocation would happily reserve attempt 2 and spend another session.
    Condition 8 of the stage 1 authorisation allows exactly one.
    """
    evidence = work / "evidence.json"
    ledgers = sorted(work.glob("probe.db*"))
    if evidence.exists() or ledgers:
        raise SystemExit(
            f"refusing to run: {work} already holds a probe run "
            f"({', '.join([p.name for p in [evidence] if p.exists()] + [p.name for p in ledgers])}). "
            "One session per authorisation; use a fresh --work directory and a fresh authorisation."
        )


def classify(inventory):
    """The decision rule, separated so it can be tested rather than trusted.

    None means the session produced no init event: the inventory is unknown, so the run is INCONCLUSIVE and condition 8
    forbids spending another session to find out. A list that holds one of our tools is PASS. A list without them is
    FAIL, and the wording carries the boundary: non-discovery under the tested configuration.
    """
    if inventory is None:
        return "INCONCLUSIVE", "the session produced no init event, so the inventory is unknown"
    if set(OUR_TOOLS) & set(inventory):
        return "PASS", "our tools appear in the host's own init inventory"
    return "FAIL", ("the inventory is unchanged, so the host did not surface our server under this configuration - "
                    "non-discovery here, not universal incompatibility")


def preserve_host_log(work: Path):
    """Copy the host's own session log into the evidence directory.

    The log is where a spawn attempt or a preload failure would show, so it belongs with the raw evidence rather than
    being fetched by hand afterwards. Best effort: a missing log directory is recorded, not raised.
    """
    log_dir = Path.home() / ".gemini" / "antigravity-cli" / "log"
    try:
        newest = max(log_dir.glob("cli-*.log"), key=lambda p: p.stat().st_mtime)
    except (OSError, ValueError) as exc:
        return {"captured": None, "error": f"{type(exc).__name__}: {exc}"}
    target = work / "probe-session-host.log"
    shutil.copyfile(newest, target)
    return {"captured": str(target), "source": str(newest), "sha256": sha(target), "bytes": target.stat().st_size}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--work", required=True)
    args = parser.parse_args(argv)
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(work, 0o700)
    refuse_if_already_run(work)
    evidence = {"conditions": {}}

    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()
    host_version = subprocess.run([args.host, "--version"], capture_output=True, text=True).stdout.strip()
    before = config_state()
    (work / "config-before.json").write_text(json.dumps(before, indent=1), encoding="utf-8")
    for name in before:
        shutil.copyfile(CONFIG_DIR / name, work / f"config-before-{name.replace('/', '_')}")
    baseline = json.loads(FREEZE.read_text(encoding="utf-8"))
    exposed = server_tools(work / "probe-home")
    evidence["conditions"]["1_recorded"] = {
        "commit": commit, "host_version": host_version, "model": args.model, "cap": CAP,
        "mcp_config_files_before": sorted(before), "baseline_tool_count": len(baseline["tool_inventory"]),
    }
    evidence["conditions"]["2_rollback"] = {
        "procedure": ("copy each preserved file back into ~/.gemini/config and verify sha256 against config-before.json; "
                      "`agy mcp remove` alone does not restore the original file"),
        "preserved": sorted(before),
    }
    evidence["conditions"]["3_exposure"] = {
        "tools": exposed,
        "one_line": ("Two pure functions that take a string and touch no files (check_command, redact_text), and two reads "
                     "scoped to a throwaway HOOKBRAKE_HOME and an empty workspace (retrieve, ask); nothing reads the host's "
                     "configuration, credentials or home directory."),
    }
    (work / "evidence-before.json").write_text(json.dumps(evidence, indent=1), encoding="utf-8")
    print(json.dumps({"recorded": evidence["conditions"]["1_recorded"], "exposure_tools": sorted(exposed)}, indent=1),
          flush=True)

    add = subprocess.run([args.host, "mcp", "add", "hookbrake", sys.executable, "-m", "hookbrake.cli", "mcp",
                          "--env", f"PYTHONPATH={ROOT / 'src'}", "--env", f"HOOKBRAKE_HOME={work / 'probe-home'}"],
                         capture_output=True, text=True, timeout=120)
    listed = subprocess.run([args.host, "mcp", "list"], capture_output=True, text=True, timeout=120)
    after_add = config_state()
    evidence["conditions"]["7_changes"] = {
        "add_exit": add.returncode, "add_stdout": (add.stdout or "")[-400:], "add_stderr": (add.stderr or "")[-400:],
        "listed": (listed.stdout or "")[-600:],
        "config_files_after_add": sorted(after_add),
        "changed": sorted(k for k in set(before) | set(after_add)
                          if before.get(k, {}).get("sha256") != after_add.get(k, {}).get("sha256")),
    }

    plan = pilot.Plan(PROTOCOL, BUILD, HOST, args.model, "stage1-authorisation", "2099-01-01T00:00:00+00:00", CAP,
                      (("negative-canary", "canary"), ("positive-canary", "canary")))
    ledger = pilot.Ledger(work / "probe.db", plan)
    launch = pilot.Launch(PROTOCOL, 1, "negative-canary", "canary", "canary", CAP, HOST, args.model, BUILD)
    ws = work / "workspace"
    ws.mkdir(exist_ok=True)
    try:
        result = livegate.dispatch(
            ledger, launch,
            lambda spec, token: agy_transport.run_session(args.host, ws, "Reply with the single word READY and nothing else.",
                                                          model=spec.model, approve_tools=True, timeout_s=600, token=token),
            lambda _spec, _raw: "canary_passed")
    except Exception as exc:
        result = {"error": f"{type(exc).__name__}: {exc}"}
    evidence["conditions"]["5_and_6_result"] = {"ledger": result}

    stream = work / "probe.db.attempt-1.ndjson"
    inventory = inventory_from(stream)
    evidence["conditions"]["5_and_6_result"].update({
        "inventory_count": len(inventory) if inventory else None,
        "our_tools_present": sorted(set(OUR_TOOLS) & set(inventory or [])),
        "new_tools_vs_baseline": sorted(set(inventory or []) - set(baseline["tool_inventory"])),
        "server_identity_and_schema": exposed,
    })

    subprocess.run([args.host, "mcp", "remove", "hookbrake"], capture_output=True, text=True, timeout=120)
    for name in before:
        shutil.copyfile(work / f"config-before-{name.replace('/', '_')}", CONFIG_DIR / name)
    restored = config_state()
    evidence["conditions"]["9_restored"] = {
        "identical": restored == before,
        "diff": sorted(k for k in set(before) | set(restored)
                       if before.get(k, {}).get("sha256") != restored.get(k, {}).get("sha256")),
    }

    host_log = preserve_host_log(work)
    evidence["conditions"]["11_host_log"] = host_log
    verdict, why = classify(inventory)
    evidence["verdict"] = {"result": verdict, "why": why,
                           "does_not_establish": ["adoption", "model invocation", "token reduction", "cost savings"]}
    (work / "evidence.json").write_text(json.dumps(evidence, indent=1), encoding="utf-8")
    print(json.dumps({"verdict": verdict, "why": why, "restored": evidence["conditions"]["9_restored"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
