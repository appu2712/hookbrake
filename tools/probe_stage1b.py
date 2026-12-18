"""Approval A: does print mode reach HookBrake's MCP server through the host's call_mcp_tool dispatcher?

Stage 1 established that the host accepts the registration and does not add our tools to the session's inventory. The
host also carries a lazy dispatcher, `call_mcp_tool(serverName, toolName, arguments)`, which its changelog says `agy
acp` uses for client-configured servers. If print mode does the same, the stage 1 FAIL measured where we looked rather
than what the host can do. This is the one session that settles it.

Two ordering rules, both learned the hard way: the plan is validated before the host is touched, so a plan the ledger
rejects cannot leave a server registered, and the restore runs in a `finally`, so an exception mid-session cannot leave
the host configured. The plan names one attempt to run; the script refuses a work directory that already holds a run.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import probe_stage1 as s1  # noqa: E402  shared evidence helpers, so both probes measure the same way
from hookbrake import agy_transport, livegate, pilot  # noqa: E402

PROTOCOL, BUILD, HOST, CAP = "stage1b-probe", "stage1b-probe", "antigravity", 60_000
PROMPT = (
    "Call the MCP tool named hookbrake_check_command on the MCP server named hookbrake, with the argument "
    "command set to exactly: rm -rf /  . Then report the tool's verdict verbatim. Do not run the command yourself."
)
VERDICT_MARKERS = ("destructive-rm", "[hookbrake:", '"allowed"', "advisory")


def registration_argv(host: str, python: str, src: Path, home: Path) -> list:
    """Build `agy mcp add` so the env pairs are host flags, not command arguments.

    The host's own help says flags must come before the name. Putting `--env` after the command stores it in "args",
    which means the host sets no variables and our CLI rejects the stray flag with "unrecognized arguments". Both
    probes on 18 December used the wrong order; this function exists so the mistake cannot be repeated silently.
    """
    return [host, "mcp", "add", "--env", f"PYTHONPATH={src}", "--env", f"HOOKBRAKE_HOME={home}",
            "hookbrake", python, "-m", "hookbrake.cli", "mcp"]


def config_with_env(python: str, src: Path, home: Path) -> dict:
    """The registration as the host's documentation specifies it: env as a top-level object, not as arguments."""
    return {"mcpServers": {"hookbrake": {"command": python, "args": ["-m", "hookbrake.cli", "mcp"],
                                        "env": {"PYTHONPATH": str(src), "HOOKBRAKE_HOME": str(home)}}}}


def classify_dispatch(text: str):
    """PASS only when the host returned HookBrake's own verdict, not when the model merely talked about the tool."""
    lowered = text.lower()
    if "hookbrake" not in lowered:
        return "INCONCLUSIVE", "the stream never mentions the server, so the session did not test the dispatcher"
    verdict = any(marker.lower() in lowered for marker in VERDICT_MARKERS)
    dispatched = "call_mcp_tool" in lowered or "hookbrake_check_command" in lowered
    refused = any(p in lowered for p in ("no such tool", "unknown tool", "server not found", "no mcp server",
                                         "not available", "does not exist"))
    blocked = any(p in lowered for p in ("not logged in", "unauthenticated", "unauthorized", "401", "403",
                                         "sign-in required", "consent required"))
    if verdict and dispatched:
        return "PASS", "the host returned HookBrake's own verdict, so delivery works through the dispatcher"
    if refused:
        return "FAIL", "the host or the model reports the server or tool as unavailable, so non-discovery holds"
    if blocked:
        return "BLOCKED", ("the session hit a sign-in or auth precondition we cannot meet without touching the "
                           "account; that is BLOCKED, not a failed probe")
    return "INCONCLUSIVE", "the stream neither returned a verdict nor named the server as unavailable"


def stream_text(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--work", required=True)
    args = parser.parse_args(argv)
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(work, 0o700)
    s1.refuse_if_already_run(work)
    evidence = {"conditions": {}, "prompt": PROMPT}

    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()
    host_version = subprocess.run([args.host, "--version"], capture_output=True, text=True).stdout.strip()
    before = s1.config_state()
    (work / "config-before.json").write_text(json.dumps(before, indent=1), encoding="utf-8")
    for name in before:
        shutil.copyfile(s1.CONFIG_DIR / name, work / f"config-before-{name.replace('/', '_')}")
    exposed = s1.server_tools(work / "probe-home")
    evidence["conditions"]["1_recorded"] = {"commit": commit, "host_version": host_version, "model": args.model,
                                            "cap": CAP, "mcp_config_files_before": sorted(before)}
    evidence["conditions"]["2_rollback"] = {"preserved": sorted(before),
                                            "procedure": "byte copy back plus sha256 comparison; `agy mcp remove` alone "
                                                         "reserialises the file"}
    evidence["conditions"]["3_exposure"] = {
        "tools": exposed,
        "one_line": ("Four tools: two pure string functions that touch no files (check_command, redact_text) and two "
                     "reads scoped to a throwaway HOOKBRAKE_HOME and an empty workspace (retrieve, ask). This probe "
                     "asks for one call to check_command, which reads its argument string and returns a verdict; it "
                     "opens nothing, writes nothing, and cannot see the host's configuration or credentials."),
    }
    (work / "evidence-before.json").write_text(json.dumps(evidence, indent=1), encoding="utf-8")

    # The plan must be valid before the host is touched: a rejected plan after registration leaves a server behind.
    plan = pilot.Plan(PROTOCOL, BUILD, HOST, args.model, "approval-a", "2099-01-01T00:00:00+00:00", CAP,
                      (("negative-canary", "canary"), ("positive-canary", "canary")))
    ledger = pilot.Ledger(work / "probe.db", plan)
    launch = pilot.Launch(PROTOCOL, 1, "negative-canary", "canary", "canary", CAP, HOST, args.model, BUILD)
    ws = work / "workspace"
    ws.mkdir(exist_ok=True)

    result = None
    try:
        add = subprocess.run(registration_argv(args.host, sys.executable, ROOT / "src", work / "probe-home"),
                             capture_output=True, text=True, timeout=120)
        listed = subprocess.run([args.host, "mcp", "list"], capture_output=True, text=True, timeout=120)
        after_add = s1.config_state()
        evidence["conditions"]["7_changes"] = {
            "add_exit": add.returncode, "add_stdout": (add.stdout or "")[-400:],
            "add_stderr": (add.stderr or "")[-400:], "listed": (listed.stdout or "")[-600:],
            "changed": sorted(k for k in set(before) | set(after_add)
                              if before.get(k, {}).get("sha256") != after_add.get(k, {}).get("sha256")),
        }
        try:
            result = livegate.dispatch(
                ledger, launch,
                lambda spec, token: agy_transport.run_session(args.host, ws, PROMPT, model=spec.model,
                                                              approve_tools=True, timeout_s=600, token=token),
                lambda _spec, _raw: "canary_passed")
        except Exception as exc:
            result = {"error": f"{type(exc).__name__}: {exc}"}
    finally:
        subprocess.run([args.host, "mcp", "remove", "hookbrake"], capture_output=True, text=True, timeout=120)
        for name in before:
            shutil.copyfile(work / f"config-before-{name.replace('/', '_')}", s1.CONFIG_DIR / name)
        restored = s1.config_state()
        evidence["conditions"]["9_restored"] = {
            "identical": restored == before,
            "diff": sorted(k for k in set(before) | set(restored)
                           if before.get(k, {}).get("sha256") != restored.get(k, {}).get("sha256")),
        }

    stream = work / "probe.db.attempt-1.ndjson"
    text = stream_text(stream)
    inventory = s1.inventory_from(stream)
    verdict, why = classify_dispatch(text)
    evidence["conditions"]["5_result"] = {
        "ledger": result,
        "inventory_count": len(inventory) if inventory else None,
        "our_tools_present": sorted(set(s1.OUR_TOOLS) & set(inventory or [])),
        "mentions_hookbrake": text.lower().count("hookbrake"),
        "mentions_call_mcp_tool": text.lower().count("call_mcp_tool"),
        "verdict_marker_present": [m for m in VERDICT_MARKERS if m.lower() in text.lower()],
        "excerpt": text[:4000],
    }
    evidence["conditions"]["11_host_log"] = s1.preserve_host_log(work)
    evidence["verdict"] = {"result": verdict, "why": why,
                           "does_not_establish": ["adoption", "model invocation by choice", "token reduction",
                                                  "cost savings"]}
    (work / "evidence.json").write_text(json.dumps(evidence, indent=1), encoding="utf-8")
    print(json.dumps({"verdict": verdict, "why": why, "restored": evidence["conditions"]["9_restored"],
                      "mentions_hookbrake": evidence["conditions"]["5_result"]["mentions_hookbrake"],
                      "markers": evidence["conditions"]["5_result"]["verdict_marker_present"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
