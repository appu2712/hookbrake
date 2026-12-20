"""`hookbrake mcp-cost`: measure what an MCP server's tool list costs in tokens before any work starts.

Every connected MCP tool is described to the model on each session (name, description, input schema).
This command reads tool lists (from a saved `tools/list` JSON file, or by asking the servers in an
MCP config file when --probe is given) and reports size per server and per tool.

Token numbers are ESTIMATES (characters / 4). They are not a tokenizer count and differ by model.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .units import CHARS_PER_TOKEN  # one definition, in units.py


def est_tokens(text: str) -> int:
    return (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def _tool_payload(tool: Dict[str, Any]) -> Dict[str, Any]:
    """The parts of a tool definition a model client sends: name, description, input schema."""
    out: Dict[str, Any] = {"name": tool.get("name", "")}
    if "description" in tool:
        out["description"] = tool.get("description")
    schema = tool.get("inputSchema", tool.get("input_schema", tool.get("parameters")))
    if schema is not None:
        out["input_schema"] = schema
    return out


def measure_tool(tool: Dict[str, Any]) -> Dict[str, Any]:
    payload = _tool_payload(tool)
    full = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    desc = payload.get("description") or ""
    schema = json.dumps(payload.get("input_schema", {}), separators=(",", ":"), ensure_ascii=False)
    name_only = json.dumps({"name": payload["name"]}, separators=(",", ":"))
    return {
        "name": payload["name"],
        "tokens": est_tokens(full),
        "description_tokens": est_tokens(str(desc)),
        "schema_tokens": est_tokens(schema),
        "name_only_tokens": est_tokens(name_only),
    }


def measure_servers(servers: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    out_servers = []
    total = 0
    total_names = 0
    for sname, tools in servers.items():
        rows = [measure_tool(t) for t in tools if isinstance(t, dict)]
        rows.sort(key=lambda r: r["tokens"], reverse=True)
        stotal = sum(r["tokens"] for r in rows)
        names = sum(r["name_only_tokens"] for r in rows)
        total += stotal
        total_names += names
        out_servers.append({
            "server": sname,
            "tool_count": len(rows),
            "tokens": stotal,
            "description_tokens": sum(r["description_tokens"] for r in rows),
            "schema_tokens": sum(r["schema_tokens"] for r in rows),
            "name_only_tokens": names,
            "tools": rows,
        })
    out_servers.sort(key=lambda s: s["tokens"], reverse=True)
    return {
        "estimate": "characters/4, not a tokenizer count",
        "total_tokens": total,
        "total_tools": sum(s["tool_count"] for s in out_servers),
        "name_only_floor_tokens": total_names,
        "servers": out_servers,
    }


def _tools_from_obj(obj: Any) -> List[Dict[str, Any]]:
    if isinstance(obj, list):
        return [t for t in obj if isinstance(t, dict)]
    if isinstance(obj, dict):
        if isinstance(obj.get("tools"), list):
            return [t for t in obj["tools"] if isinstance(t, dict)]
        if isinstance(obj.get("result"), dict):
            return _tools_from_obj(obj["result"])
    raise ValueError("expected a tools/list response, a {'tools': [...]} object, or a list of tools")


def load_tools_json(path: str) -> Dict[str, List[Dict[str, Any]]]:
    """A file with one tools/list result, or {server_name: tools/list result, ...}."""
    text = Path(path).read_text(encoding="utf-8", errors="replace") if path != "-" else __import__("sys").stdin.read()
    data = json.loads(text)
    if isinstance(data, dict) and "tools" not in data and "result" not in data and data and all(
        isinstance(v, (list, dict)) for v in data.values()
    ):
        return {k: _tools_from_obj(v) for k, v in data.items()}
    return {Path(path).stem if path != "-" else "stdin": _tools_from_obj(data)}


def load_server_config(path: str) -> Dict[str, Dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
    servers = data.get("mcpServers") or data.get("servers") or {}
    if not isinstance(servers, dict):
        raise ValueError("no mcpServers object in config")
    return {k: v for k, v in servers.items() if isinstance(v, dict)}


def _rpc_session(command: str, args: List[str], env: Dict[str, str], timeout: float) -> List[Dict[str, Any]]:
    """Ask one stdio MCP server for its tools. Raises on any failure."""
    proc = subprocess.Popen(
        [command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env={**os.environ, **env}, text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    try:
        def send(msg: Dict[str, Any]) -> None:
            assert proc.stdin is not None
            proc.stdin.write(json.dumps(msg) + "\n")
            proc.stdin.flush()

        def recv(want_id: int) -> Dict[str, Any]:
            result: List[Optional[Dict[str, Any]]] = [None]

            def reader() -> None:
                assert proc.stdout is not None
                for line in proc.stdout:
                    try:
                        m = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(m, dict) and m.get("id") == want_id:
                        result[0] = m
                        return

            t = threading.Thread(target=reader, daemon=True)
            t.start()
            t.join(timeout)
            if result[0] is None:
                raise TimeoutError(f"no reply to request {want_id} within {timeout:.0f}s")
            if "error" in result[0]:
                raise RuntimeError(f"server error: {result[0]['error']}")
            return result[0]

        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "hookbrake-mcp-cost", "version": "0"}}})
        recv(1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        tools: List[Dict[str, Any]] = []
        cursor = None
        for i in range(2, 22):
            params = {"cursor": cursor} if cursor else {}
            send({"jsonrpc": "2.0", "id": i, "method": "tools/list", "params": params})
            res = recv(i).get("result", {})
            tools.extend(_tools_from_obj(res))
            cursor = res.get("nextCursor") if isinstance(res, dict) else None
            if not cursor:
                break
        return tools
    finally:
        try:
            proc.kill()
        except Exception:
            pass


def probe_servers(cfg: Dict[str, Dict[str, Any]], timeout: float = 15.0,
                  trusted: bool = False) -> Tuple[Dict[str, List[Dict[str, Any]]], List[str]]:
    """Read each stdio server's tool list by starting it.

    Starting a program named in a config file is an effect, and a config is untrusted input until the user says
    otherwise, so nothing runs unless the caller passes trusted=True after an explicit opt-in (audit finding C4).
    """
    tools: Dict[str, List[Dict[str, Any]]] = {}
    notes: List[str] = []
    if not trusted:
        return tools, ["probe not run: starting the servers in a config file needs an explicit opt-in "
                       "(--trust-config on the command line, trusted=True in code)"]
    for name, spec in cfg.items():
        cmd = spec.get("command")
        if not cmd:
            notes.append(f"{name}: skipped (not a stdio server; save its tools/list and use --tools-json)")
            continue
        try:
            tools[name] = _rpc_session(str(cmd), [str(a) for a in spec.get("args", [])], {str(k): str(v) for k, v in (spec.get("env") or {}).items()}, timeout)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"{name}: could not be measured ({exc.__class__.__name__}: {exc})")
    return tools, notes


def format_report(rep: Dict[str, Any], top: int = 5) -> str:
    lines = ["", "=== HookBrake MCP tool-list cost (estimate: characters / 4) ==="]
    lines.append(f"  Total: ~{rep['total_tokens']:,} tokens across {rep['total_tools']} tools, sent to the model every session.")
    lines.append(f"  Names alone would be ~{rep['name_only_floor_tokens']:,} tokens (floor if a client loaded details only on demand; hypothesis, not measured).")
    for s in rep["servers"]:
        share = (100.0 * s["tokens"] / rep["total_tokens"]) if rep["total_tokens"] else 0.0
        lines.append(f"\n  {s['server']}: {s['tool_count']} tools, ~{s['tokens']:,} tokens ({share:.0f}%) "
                     f"[descriptions ~{s['description_tokens']:,}, schemas ~{s['schema_tokens']:,}]")
        for r in s["tools"][:top]:
            lines.append(f"      {r['tokens']:>6,}  {r['name']}")
        if len(s["tools"]) > top:
            lines.append(f"      ... {len(s['tools']) - top} more")
    lines.append("")
    return "\n".join(lines)
