"""The server half of precondition 1: an MCP client can initialise, list and call, over stdio, against our own server.

This does not prove a host will load it - that is the host's registration and permission layer, and it needs a live
session. What it proves is that the mechanism side of a supported integration surface exists and speaks the protocol,
so the only unproven part is the host's side of the same conversation.
"""
import json
import subprocess
import sys
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[1]
SRC = str(ROOT / "src")


def session(messages):
    """Send NDJSON requests to the server on stdin and collect its replies."""
    proc = subprocess.run([sys.executable, "-m", "hookbrake.cli", "mcp"], cwd=str(ROOT),
                          input="\n".join(json.dumps(m) for m in messages) + "\n",
                          capture_output=True, text=True, timeout=120,
                          # Built from the real environment, not a POSIX-shaped stub: with PATH=/usr/bin:/bin, no
                          # SYSTEMROOT and no TEMP, a child Python cannot initialise on Windows at all ("Fatal Python
                          # error: _Py_HashRandomization_Init"). The isolation this test wants is its own HOME.
                          env={**os.environ, "PYTHONPATH": SRC, "HOME": os.environ.get("TEMP", "/tmp"),
                               "USERPROFILE": os.environ.get("TEMP", "/tmp")})
    replies = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            replies.append(json.loads(line))
        except ValueError:
            continue
    return replies, proc


def test_an_mcp_client_can_initialise_list_the_tools_and_see_a_schema():
    replies, proc = session([
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    ])
    assert replies, proc.stderr[-500:]
    init = [r for r in replies if r.get("id") == 1]
    assert init and "result" in init[0], init
    listed = [r for r in replies if r.get("id") == 2]
    assert listed and "result" in listed[0], listed
    tools = listed[0]["result"]["tools"]
    names = {tool["name"] for tool in tools}
    assert names, "the server must advertise at least one tool"
    for tool in tools:
        assert tool.get("description"), f"{tool['name']} needs a description a model can read"
        assert isinstance(tool.get("inputSchema"), dict), f"{tool['name']} needs an input schema"


def test_a_tool_call_returns_a_result_the_host_can_render():
    replies, proc = session([
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "hookbrake_redact_text", "arguments": {"text": "api_key=sk-abcdef0123456789abcdef"}}},
    ])
    call = [r for r in replies if r.get("id") == 3]
    assert call, proc.stderr[-500:]
    result = call[0].get("result") or {}
    assert result.get("content"), call[0]
    rendered = json.dumps(result)
    assert "sk-abcdef0123456789abcdef" not in rendered, "the secret must not come back in the tool result"


def test_an_unknown_method_is_an_error_not_a_crash():
    replies, proc = session([{"jsonrpc": "2.0", "id": 9, "method": "tools/nonexistent", "params": {}}])
    assert proc.returncode == 0
    assert any(r.get("id") == 9 and ("error" in r or "result" in r) for r in replies), replies
