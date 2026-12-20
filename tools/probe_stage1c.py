"""A2: the same question as approval A, with a registration the host documents and the server proved startable first.

Approval A failed, but its registration was malformed: `--env` came after the server name, so the host stored the env
pairs as command arguments and our CLI would have rejected them. This script removes both ways that failure could have
been ours:

1. It writes `mcp_config.json` directly, with a top-level `env` object as the host's bundled documentation specifies,
   then parses the file back and asserts the shape before anything else happens.
2. It starts our own server with exactly the environment the host will provide and completes an `initialize` +
   `tools/list` exchange, so a server that cannot start is caught here rather than blamed on the host.
3. Plan and ledger are built before the host is touched, and register/session/remove/restore run in `try`/`finally`.

One session, no retry, and the script refuses a work directory that already holds a run.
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

import probe_stage1 as s1  # noqa: E402
import probe_stage1b as b1  # noqa: E402  same classification rule, so A and A2 are judged identically
from hookbrake import agy_transport, livegate, pilot  # noqa: E402

PROTOCOL, BUILD, HOST, CAP = "stage1c-probe", "stage1c-probe", "antigravity", 60_000


def assert_config_shape(path: Path) -> dict:
    """Parse the file we just wrote and prove it carries an env object, not arguments."""
    cfg = json.loads(path.read_text(encoding="utf-8"))
    server = (cfg.get("mcpServers") or {}).get("hookbrake")
    if not isinstance(server, dict):
        raise SystemExit(f"{path} has no hookbrake entry after writing it")
    env = server.get("env")
    if not isinstance(env, dict) or not env:
        raise SystemExit(f"{path} carries no top-level env object: {json.dumps(server)[:300]}")
    if any(str(a).startswith("--env") for a in server.get("args") or []):
        raise SystemExit(f"{path} still carries --env inside args: {server.get('args')}")
    if not server.get("command"):
        raise SystemExit(f"{path} carries no command")
    return server


def preflight_server(server: dict, timeout_s: int = 60):
    """Start our server exactly as the host would and complete a handshake, before blaming the host for anything."""
    if "mcpServers" in server:  # accept either the whole config or the single entry
        server = server["mcpServers"]["hookbrake"]
    # The real environment, with the server's own env layered on top. A POSIX-shaped stub has no SYSTEMROOT or TEMP on
    # Windows, where the server cannot start at all ("Fatal Python error: _Py_HashRandomization_Init") - and that
    # failure would then be blamed on the host rather than on this preflight.
    env = dict(os.environ)
    env.update({k: str(v) for k, v in (server.get("env") or {}).items()})
    argv = [server["command"], *[str(a) for a in server.get("args") or []]]
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "preflight", "version": "1"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    ]
    proc = subprocess.run(argv, input="\n".join(json.dumps(r) for r in requests) + "\n",
                          capture_output=True, text=True, env=env, timeout=timeout_s)
    names = []
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("id") == 2:
            names = [t["name"] for t in event["result"]["tools"]]
    return {"ok": bool(names), "tools": names, "stderr": (proc.stderr or "")[-500:], "exit": proc.returncode,
            "argv": argv}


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
    evidence = {"conditions": {}, "prompt": b1.PROMPT}

    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True).stdout.strip()
    host_version = subprocess.run([args.host, "--version"], capture_output=True, text=True).stdout.strip()
    before = s1.config_state()
    (work / "config-before.json").write_text(json.dumps(before, indent=1), encoding="utf-8")
    for name in before:
        shutil.copyfile(s1.CONFIG_DIR / name, work / f"config-before-{name.replace('/', '_')}")
    evidence["conditions"]["1_recorded"] = {"commit": commit, "host_version": host_version, "model": args.model,
                                            "cap": CAP, "mcp_config_files_before": sorted(before),
                                            "registration_route": "mcp_config.json written directly, env as an object"}
    evidence["conditions"]["2_rollback"] = {"preserved": sorted(before),
                                            "procedure": "byte copy back plus sha256 comparison"}

    cfg = b1.config_with_env(sys.executable, ROOT / "src", work / "probe-home")
    target = s1.CONFIG_DIR / "mcp_config.json"
    written = work / "config-written.json"
    written.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    server = assert_config_shape(written)
    evidence["conditions"]["3_exposure"] = {
        "server_entry": server,
        "one_line": ("Four tools; this probe asks for one call to check_command, which reads a command string and "
                     "returns a verdict without executing anything, opening no files and touching no host state."),
    }
    pre = preflight_server(server)
    evidence["conditions"]["preflight"] = pre
    if not pre["ok"]:
        (work / "evidence.json").write_text(json.dumps(evidence, indent=1), encoding="utf-8")
        print(json.dumps({"verdict": "BLOCKED",
                          "why": "our own server did not answer a handshake under the env the host would provide, so "
                                 "the host is not being tested", "preflight": pre}, indent=1))
        return 2

    plan = pilot.Plan(PROTOCOL, BUILD, HOST, args.model, "approval-a2", "2099-01-01T00:00:00+00:00", CAP,
                      (("negative-canary", "canary"), ("positive-canary", "canary")))
    ledger = pilot.Ledger(work / "probe.db", plan)
    launch = pilot.Launch(PROTOCOL, 1, "negative-canary", "canary", "canary", CAP, HOST, args.model, BUILD)
    ws = work / "workspace"
    ws.mkdir(exist_ok=True)

    result = None
    try:
        target.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        os.chmod(target, 0o600)
        stored = assert_config_shape(target)
        listed = subprocess.run([args.host, "mcp", "list"], capture_output=True, text=True, timeout=120)
        after = s1.config_state()
        evidence["conditions"]["7_changes"] = {
            "stored_entry": stored, "listed": (listed.stdout or "")[-600:],
            "changed": sorted(k for k in set(before) | set(after)
                              if before.get(k, {}).get("sha256") != after.get(k, {}).get("sha256")),
        }
        try:
            result = livegate.dispatch(
                ledger, launch,
                lambda spec, token: agy_transport.run_session(args.host, ws, b1.PROMPT, model=spec.model,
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
    text = b1.stream_text(stream)
    verdict, why = b1.classify_dispatch(text)
    inventory = s1.inventory_from(stream)
    evidence["conditions"]["5_result"] = {
        "ledger": result,
        "inventory_count": len(inventory) if inventory else None,
        "our_tools_present": sorted(set(s1.OUR_TOOLS) & set(inventory or [])),
        "mentions_hookbrake": text.lower().count("hookbrake"),
        "mentions_call_mcp_tool": text.lower().count("call_mcp_tool"),
        "excerpt": text[:4000],
    }
    evidence["conditions"]["11_host_log"] = s1.preserve_host_log(work)
    evidence["verdict"] = {"result": verdict, "why": why,
                           "does_not_establish": ["adoption", "model invocation by choice", "token reduction",
                                                  "cost savings"]}
    (work / "evidence.json").write_text(json.dumps(evidence, indent=1), encoding="utf-8")
    print(json.dumps({"verdict": verdict, "why": why, "restored": evidence["conditions"]["9_restored"],
                      "preflight_ok": pre["ok"], "preflight_tools": pre["tools"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
